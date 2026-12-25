"""Run CL1 startup and fault recovery in bounded RV32 register models."""
import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml
from test_ch32v103_build import build_dependencies_ready
from ecos_cli.artifacts import inspect_elf

SDK = Path(__file__).resolve().parents[3]
UART = 0x10010000
I2C = 0x10030000
SSI = 0x10040000
DMA_ENABLE = 0x110003A0
SDRAM = 0x100B0000
MSHC = 0x10090000
MTIME = 0x0200BFF8
DATA = 0x01801000
RETURN = 0x01001000


@unittest.skipUnless(sys.platform == "linux" and importlib.util.find_spec("unicorn")
                     and build_dependencies_ready(), "requires Unicorn and RISC-V SDK tools")
class Cl1Model:
    board = None
    @classmethod
    def setUpClass(cls):
        workspace = SDK / "testdir"
        workspace.mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=workspace)
        cls.addClassCleanup(temp.cleanup)
        cli = [sys.executable, str(SDK / "tools/ecos.py"), "--sdk", str(SDK)]
        subprocess.run([*cli, "project", "create", "sdram-init", "--board", cls.board,
                        "--path", temp.name], check=True, timeout=60)
        app = Path(temp.name) / "sdram-init"
        # Retain the public APIs in one linked image. Stop before entering main.
        manifest = app / "ecos-example.yml"
        example = yaml.safe_load(manifest.read_text(encoding="utf-8"))
        example["components"].extend(["driver-i2c", "driver-qspi", "driver-uart", "driver-timer"])
        if cls.board == "t2-pico":
            example["components"].extend(["cl1-2606-mshc", "cl1-2606-clock", "cl1-2606-i2s", "driver-dma"])
        manifest.write_text(yaml.safe_dump(example), encoding="utf-8")
        (app / "main.c").write_text('''
#include "ecos/driver/sdram.h"
#include "ecos/heap.h"
#include "ecos/driver/i2c.h"
#include "ecos/driver/qspi.h"
#include "ecos/driver/uart.h"
#include "ecos/driver/timer.h"
static const ecos_uart_config_t uart = ECOS_UART_CONFIG_DEFAULT;
static const void *volatile common[] = {
    ecos_timer_delay_us, ecos_timer_is_expired,
    ecos_sdram_init, ecos_heap_alloc, ecos_i2c_init, ecos_i2c_probe,
    ecos_qspi_init, ecos_qspi_send_cmd, ecos_uart_write, ecos_uart_init, &uart
};
int main(void) { return common[0] == 0; }
''' + ('''
#include "ecos/cl1_2606/mshc.h"
#include "ecos/cl1_2606/clock.h"
#include "ecos/cl1_2606/i2s.h"
#include "ecos/driver/dma.h"
static const ecos_dma_config_t probe_dma_config = {
    .direction = ECOS_DMA_DIRECTION_MEMORY_TO_MEMORY, .count = 4,
    .peripheral_address = 0x01802000, .memory_address = 0x01802100,
    .peripheral_width = ECOS_DMA_WIDTH_WORD, .memory_width = ECOS_DMA_WIDTH_WORD
};
__attribute__((retain, used)) static const void *const keep[] = {
    &probe_dma_config, ecos_dma_init, ecos_dma_start, ecos_dma_stop, ecos_dma_deinit,
    cl1_clock_measure, cl1_i2s_init, cl1_i2s_start, cl1_i2s_read, cl1_i2s_deinit,
    cl1_sd_init, cl1_sd_read, cl1_sd_write, cl1_sd_deinit,
    cl1_sdio_init, cl1_sdio_read, cl1_sdio_write, cl1_sdio_writeb
};
''' if cls.board == "t2-pico" else ''), encoding="utf-8")
        subprocess.run([*cli, "build", "--project", str(app)], check=True, timeout=120)
        cls.symbols = inspect_elf(app / "build/retrosoc_fw.elf")["symbols"]
        cls.binary = (app / "build/retrosoc_fw.bin").read_bytes()

    def setUp(self):
        from unicorn import Uc, UC_ARCH_RISCV, UC_MODE_RISCV32, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
        self.cpu = Uc(UC_ARCH_RISCV, UC_MODE_RISCV32)
        for address, size in ((0x20000000, 0x10000), (0x01000000, 0x10000),
                              (0x01800000, 0x10000), (0x80000000, 0x40000),
                              (0x10010000, 0x50000), (0x11000000, 0x1000),
                              (0x10080000, 0x40000), (0x0200B000, 0x1000)):
            self.cpu.mem_map(address, size)
        self.cpu.mem_write(0x20000000, self.binary)
        self.write(0x100A0050, 0x111111)  # CRU selects reference clocks
        self.write(SDRAM + 4, 0x0c)  # PL170 reset buffer bits
        self.write(SDRAM + 8, 0x80)
        self.ticks = 0
        self.tick_step = 100
        self.busy_reads = 0
        self.commands = []
        self.cpu.hook_add(UC_HOOK_MEM_READ, self.on_read, begin=MTIME, end=MTIME)
        self.cpu.hook_add(UC_HOOK_MEM_READ, self.on_read, begin=SDRAM + 4, end=SDRAM + 4)
        self.cpu.hook_add(UC_HOOK_MEM_WRITE, self.on_write, begin=SDRAM, end=SDRAM + 8)

    def write(self, address, value, size=4):
        self.cpu.mem_write(address, value.to_bytes(size, "little"))

    def on_read(self, cpu, access, address, size, value, user):
        if address == MTIME:
            self.ticks = (self.ticks + self.tick_step) & 0xffffffff
            self.write(MTIME, self.ticks)
        elif self.commands and self.commands[-1] == (4, 0):
            self.write(address, 0x20 if self.busy_reads else 0)
            if self.busy_reads > 0:
                self.busy_reads -= 1

    def on_write(self, cpu, access, address, size, value, user):
        self.commands.append((address - SDRAM, value))

    def call(self, name, *args, budget=1_000_000):
        from unicorn.riscv_const import UC_RISCV_REG_A0, UC_RISCV_REG_PC, UC_RISCV_REG_RA, UC_RISCV_REG_SP
        stop = self.symbols["main"] if name == "_start" else RETURN
        self.cpu.reg_write(UC_RISCV_REG_RA, RETURN)
        self.cpu.reg_write(UC_RISCV_REG_SP, self.symbols["_stack_pointer"])
        for index, arg in enumerate(args):
            self.cpu.reg_write(UC_RISCV_REG_A0 + index, arg)
        self.cpu.emu_start(self.symbols[name], stop, count=budget)
        self.assertEqual(self.cpu.reg_read(UC_RISCV_REG_PC), stop, name)
        result = self.cpu.reg_read(UC_RISCV_REG_A0)
        # The allocator returns an address, all other tested APIs return signed errors.
        if name != "ecos_heap_alloc" and result >= 1 << 31:
            result -= 1 << 32
        return result

    def test_timer_missing_expiry_deinitializes_and_retries(self):
        self.call("_start")
        status = 0x10080010 if self.board == "t1-pico" else 0x100800a8
        for step in (100, 0):
            self.tick_step = step
            self.ticks = 0xffffff00
            self.write(status, 0)
            self.assertEqual(self.call("ecos_timer_delay_us", 0, 100), -5)
            self.assertFalse(self.cpu.mem_read(0x10080008, 1)[0] & 1)
            self.assertEqual(self.call("ecos_timer_is_expired", 0), -3)
            self.write(status, 1)
            self.assertEqual(self.call("ecos_timer_delay_us", 0, 100), 0)

    def test_uart_partial_write_and_resume(self):
        from unicorn import UC_HOOK_MEM_WRITE
        self.call("_start")
        self.assertEqual(self.call("ecos_uart_init", 0, self.symbols["uart"]), 0)
        sent = []

        def tx(cpu, access, address, size, value, user):
            sent.append(value)
            self.write(UART + 0x14, 0)

        self.cpu.hook_add(UC_HOOK_MEM_WRITE, tx, begin=UART, end=UART)
        self.cpu.mem_write(DATA, b'ab')
        self.write(UART + 0x14, 0x20)
        self.assertEqual(self.call("ecos_uart_write", 0, DATA, 2, budget=12_000_000), 1)
        self.assertEqual(self.call("ecos_uart_write", 0, DATA + 1, 1, budget=12_000_000), -5)
        self.write(UART + 0x14, 0x20)
        self.assertEqual(self.call("ecos_uart_write", 0, DATA + 1, 1), 1)
        self.assertEqual(sent, [97, 98])

    def test_qspi_busy_releases_controller_before_retry(self):
        self.call("_start")
        self.write(DATA, 10)
        self.assertEqual(self.call("ecos_qspi_init", 0, DATA), 0)
        self.write(SSI + 0x28, 1)
        self.assertEqual(self.call("ecos_qspi_send_cmd", 0, 6, 8, 0, 0, budget=15_000_000), -5)
        for offset in (8, 16):
            self.assertEqual(self.cpu.mem_read(SSI + offset, 4), bytes(4))
        self.write(SSI + 0x28, 6)
        self.assertEqual(self.call("ecos_qspi_send_cmd", 0, 6, 8, 0, 0), 0)


class T1PicoTest(Cl1Model, unittest.TestCase):
    board = "t1-pico"

    def test_refresh_failure_excludes_external_heap(self):
        from unicorn import UC_HOOK_MEM_READ
        hook = self.cpu.hook_add(UC_HOOK_MEM_READ, lambda *args: self.write(SDRAM + 8, 0),
                                 begin=SDRAM + 8, end=SDRAM + 8)
        self.call("_start")
        self.assertEqual(self.call("ecos_heap_alloc", 1, 64), 0)
        self.assertNotEqual(self.call("ecos_heap_alloc", 0, 64), 0)
        self.assertEqual(self.call("ecos_sdram_init"), -9)
        self.assertEqual(self.commands, [(4, 11), (4, 11), (4, 9), (8, 10), (8, 800),
                                         (4, 10), (0, 0x01f8000a), (4, 0)])
        self.cpu.hook_del(hook)
        self.call("_start")
        self.assertEqual(self.call("ecos_sdram_init"), 0)
        self.assertGreaterEqual(self.call("ecos_heap_alloc", 1, 64), 0x80000000)

    def test_arbitration_loss_does_not_drive_stop(self):
        from unicorn import UC_HOOK_MEM_WRITE
        self.call("_start")
        self.write(DATA, 10)
        self.assertEqual(self.call("ecos_i2c_init", 0, DATA), 0)
        commands = []

        def command(cpu, access, address, size, value, user):
            commands.append(value)
            if value == 0x90:
                self.write(I2C + 0x14, 0x60)

        hook = self.cpu.hook_add(UC_HOOK_MEM_WRITE, command, begin=I2C + 16, end=I2C + 16)
        self.assertEqual(self.call("ecos_i2c_probe", 0, 0x42), -4)
        self.assertNotIn(0x40, commands)
        self.assertEqual(self.cpu.mem_read(I2C, 4), bytes(4))
        self.assertEqual(self.call("ecos_i2c_probe", 0, 0x42), -3)
        self.cpu.hook_del(hook)
        self.write(I2C + 0x14, 1)
        self.assertEqual(self.call("ecos_i2c_init", 0, DATA), 0)
        self.assertEqual(self.call("ecos_i2c_probe", 0, 0x42), 1)


class T2PicoTest(Cl1Model, unittest.TestCase):
    board = "t2-pico"

    def test_stalled_clock_blocks_sd_commands_until_reinit(self):
        self.call("_start")
        card = Card(self.cpu, self.symbols)
        self.tick_step = 0
        self.assertEqual(self.call("cl1_sd_init", 20000000, 4), -5)
        self.assertEqual(card.trace, [])
        self.assertEqual(self.call("cl1_sd_read", 0, DATA, 1, 1), -3)
        self.tick_step = 100
        self.ticks = 0xfffff800
        self.assertEqual(self.call("cl1_sd_init", 20000000, 4), 0)
        self.tick_step = 0
        card.dat0_ready = False
        self.assertEqual(self.call("cl1_sd_write", 0, DATA, 1, 1), -5)
        self.assertEqual([cmd for cmd, _, _ in card.trace].count(24), 1)
        self.assertEqual(self.call("cl1_sd_read", 0, DATA, 1, 1), -3)

    def test_stalled_clock_dma_stop_retains_channel(self):
        from unicorn import UC_HOOK_MEM_READ
        self.call("_start")
        config = self.symbols["probe_dma_config"]
        self.assertEqual(self.call("ecos_dma_init", 0, config), 0)
        self.assertEqual(self.call("ecos_dma_start", 0), 0)
        self.tick_step = 0
        hook = self.cpu.hook_add(UC_HOOK_MEM_READ, lambda *args: self.write(DMA_ENABLE, 1),
                                 begin=DMA_ENABLE, end=DMA_ENABLE)
        self.assertEqual(self.call("ecos_dma_deinit", 0), -5)
        self.assertEqual(self.call("ecos_dma_start", 0), -6)
        self.cpu.hook_del(hook)
        self.assertEqual(self.call("ecos_dma_deinit", 0), 0)
        self.assertEqual(self.call("ecos_dma_start", 0), -3)
        self.assertEqual(self.call("ecos_dma_init", 0, config), 0)

    def test_stalled_measurement_restores_mask(self):
        self.call("_start")
        self.tick_step = 0
        self.write(0x100A000C, 0x1111)
        self.write(DATA, 0xabcdef)
        self.assertEqual(self.call("cl1_clock_measure", DATA), -4)
        self.assertEqual(self.cpu.mem_read(0x100A000C, 4), (0x1111).to_bytes(4, 'little'))
        self.assertEqual(self.cpu.mem_read(DATA, 4), (0xabcdef).to_bytes(4, 'little'))

    def test_i2s_stall_then_resume(self):
        self.call("_start")
        Card(self.cpu, self.symbols)  # stub the shared auxiliary clock
        self.assertEqual(self.call("cl1_i2s_init", 2, 48000, DATA), 0)
        self.assertEqual(self.call("cl1_i2s_start"), 0)
        self.tick_step = 0
        self.assertEqual(self.call("cl1_i2s_read", DATA, 1), -5)
        self.write(0x10050038, 1)
        self.assertEqual(self.call("cl1_i2s_read", DATA, 1), 1)
        self.assertEqual(self.call("cl1_i2s_deinit"), 0)

    def test_i2c_mixed_abort_is_not_absence(self):
        from unicorn import UC_HOOK_MEM_WRITE
        self.call("_start")
        self.write(DATA, 10)
        self.cpu.hook_add(UC_HOOK_MEM_WRITE, lambda cpu, access, address, size, value, user:
                          self.write(I2C + 0x9c, value), begin=I2C + 0x6c, end=I2C + 0x6c)
        self.assertEqual(self.call("ecos_i2c_init", 0, DATA), 0)
        self.write(I2C + 0x34, 0x40)
        for causes, expected in ((0x1001, -4), (1, 0)):
            self.write(I2C + 0x80, causes)
            self.assertEqual(self.call("ecos_i2c_probe", 0, 0x42), expected)
            self.assertEqual(self.cpu.mem_read(I2C + 0x6c, 4), bytes(4))

    def test_retained_busy_controller_never_registers_heap(self):
        self.busy_reads = -1
        self.call("_start")
        self.assertEqual(self.call("ecos_heap_alloc", 1, 4096), 0)
        self.assertNotEqual(self.call("ecos_heap_alloc", 0, 16), 0)
        self.assertEqual(self.call("ecos_sdram_init"), -5)  # ECOS_ERR_TIMEOUT
        self.call("_start")  # software restart with the controller still busy
        self.assertEqual(self.call("ecos_heap_alloc", 1, 4096), 0)
        self.assertEqual(len(self.commands), 7)
        self.busy_reads = 3
        self.assertEqual(self.call("ecos_sdram_init"), 0)
        self.assertEqual(self.busy_reads, 0)
        self.assertEqual(len(self.commands), 7)

    def test_refresh_and_repeated_init(self):
        self.call("_start")
        self.assertEqual(self.commands, [(0, 0x01f8000a), (4, 3), (4, 1), (8, 40),
                                         (8, 120), (4, 2), (4, 0)])
        address = self.call("ecos_heap_alloc", 1, 4096)
        self.assertTrue(0x80000000 <= address < 0x82000000)
        self.assertEqual(self.call("ecos_sdram_init"), 0)
        self.write(SDRAM + 8, 119)
        self.assertEqual(self.call("ecos_sdram_init"), -9)  # ECOS_ERR_INVALID_STATE
        self.assertEqual(len(self.commands), 7)

    def test_card_width_and_write_completion(self):
        self.call("_start")
        card = Card(self.cpu, self.symbols)
        self.assertEqual(self.call("cl1_sd_init", 20000000, 4), 0)
        self.assertEqual(card.clocks, [333334, 20000000])
        for mode, blocks, write_cmd, read_cmd in ((0, 1, 24, 17), (1, 2, 25, 18)):
            card.trace.clear()
            self.assertEqual(self.call("cl1_sd_write", 0, DATA, blocks, mode), 0)
            self.assertEqual(self.call("cl1_sd_read", 0, DATA, blocks, mode), 0)
            self.assertEqual([cmd for cmd, _, _ in card.trace], [55, 6, write_cmd, 13, 55, 6, read_cmd])
            self.assertEqual(card.trace[2][1:], (1, 1))
            self.assertEqual(card.trace[-1][1:], (4, 4))

    def test_sd_timeout_never_replays_the_write(self):
        self.call("_start")
        card = Card(self.cpu, self.symbols)
        self.assertEqual(self.call("cl1_sd_init", 20000000, 4), 0)
        self.tick_step = 50000
        card.dat0_ready = False
        self.assertEqual(self.call("cl1_sd_write", 0, DATA, 1, 1), -5)
        self.assertEqual(self.call("cl1_sd_read", 0, DATA, 1, 1), -3)
        self.assertEqual([cmd for cmd, _, _ in card.trace].count(24), 1)

    def test_sdio_width_owned_by_driver(self):
        self.call("_start")
        card = Card(self.cpu, self.symbols)
        self.assertEqual(self.call("cl1_sdio_init", 20000000, 4), 0)
        self.assertEqual(self.call("cl1_sdio_writeb", 0, 7, 0x82), 0)
        self.assertEqual(self.call("cl1_sdio_write", 1, 10, 1, DATA, 1), 0)
        self.assertEqual(card.control, 0x80)
        count = len(card.trace)
        for args in ((0, 7, 2), (0, 7, 3)):
            self.assertEqual(self.call("cl1_sdio_writeb", *args), -1)
        for addr, inc in ((7, 0), (6, 1)):
            self.assertEqual(self.call("cl1_sdio_write", 0, addr, inc, DATA, 2), -1)
        self.assertEqual(len(card.trace), count)
        self.assertEqual(self.call("cl1_sdio_read", 1, 10, 1, DATA, 1), 0)
        self.assertEqual(card.control, 0x82)
        self.assertEqual([x for x in card.trace if x[0] == 53], [(53, 1, 1), (53, 4, 4)])


class Card:
    """Minimal SDHCI model for width and command sequencing, not media contents."""
    def __init__(self, cpu, symbols):
        from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
        self.control = self.events = 0
        self.dat0_ready = True
        self.trace = []
        self.clocks = []
        self.clock = symbols["cl1_aux_clock"]
        for pc in (self.clock, symbols["cl1_aux_release"]):
            cpu.hook_add(UC_HOOK_CODE, self.clock_stub, begin=pc, end=pc)
        cpu.hook_add(UC_HOOK_MEM_READ, self.read, begin=MSHC, end=MSHC + 0x32)
        cpu.hook_add(UC_HOOK_MEM_WRITE, self.write, begin=MSHC, end=MSHC + 0x32)

    def clock_stub(self, cpu, pc, size, user):
        from unicorn.riscv_const import UC_RISCV_REG_A0, UC_RISCV_REG_A1, UC_RISCV_REG_A2, UC_RISCV_REG_PC, UC_RISCV_REG_RA
        if pc == self.clock:
            limit = cpu.reg_read(UC_RISCV_REG_A1)
            self.clocks.append(limit)
            cpu.mem_write(cpu.reg_read(UC_RISCV_REG_A2), limit.to_bytes(4, "little"))
        cpu.reg_write(UC_RISCV_REG_A0, 0)
        cpu.reg_write(UC_RISCV_REG_PC, cpu.reg_read(UC_RISCV_REG_RA))

    def read(self, cpu, access, address, size, value, user):
        # DAT0 ready, clock stable, reset and block count cleared on completion.
        regs = {0x24: int(self.dat0_ready) << 20, 0x2c: 3, 0x2f: 0, 0x30: self.events, 0x32: 0, 6: 0}
        if address - MSHC in regs:
            cpu.mem_write(address, regs[address - MSHC].to_bytes(size, "little"))

    def write(self, cpu, access, address, size, value, user):
        if address == MSHC + 0x30:
            self.events &= ~value  # write one to clear
        if address != MSHC + 14:
            return
        cmd = value >> 8
        arg = int.from_bytes(cpu.mem_read(MSHC + 8, 4), "little")
        host = cpu.mem_read(MSHC + 0x28, 1)[0]
        self.trace.append((cmd, 4 if host & 2 else 1, 4 if self.control & 2 else 1))
        self.events = 1 | (0x32 if cmd in (7, 17, 18, 24, 25, 53) else 0)
        response = {8: 0x1aa, 41: 0xc0ff8000, 3: 1 << 16, 55: 32, 13: 0x900, 5: 0x90ff8000}.get(cmd, 0)
        if cmd == 6:
            self.control = arg
        if cmd == 52 and ((arg >> 9) & 0x1ffff) == 7:
            if arg >> 31:
                self.control = arg & 0xff
            response = self.control
        cpu.mem_write(MSHC + 16, response.to_bytes(4, "little"))
