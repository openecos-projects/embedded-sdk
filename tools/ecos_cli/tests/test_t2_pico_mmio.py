"""Run T2-Pico startup and SD transfers only in a bounded RV32 register model."""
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
SDRAM = 0x100B0000
MSHC = 0x10090000
MTIME = 0x0200BFF8
DATA = 0x01801000
RETURN = 0x01001000


@unittest.skipUnless(sys.platform == "linux" and importlib.util.find_spec("unicorn")
                     and build_dependencies_ready(), "requires Unicorn and RISC-V SDK tools")
class T2PicoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        workspace = SDK / "testdir"
        workspace.mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=workspace)
        cls.addClassCleanup(temp.cleanup)
        cli = [sys.executable, str(SDK / "tools/ecos.py"), "--sdk", str(SDK)]
        subprocess.run([*cli, "project", "create", "sdram-init", "--board", "t2-pico",
                        "--path", temp.name], check=True, timeout=60)
        app = Path(temp.name) / "sdram-init"
        # Retain the public APIs in one linked image. Stop before entering main.
        manifest = app / "ecos-example.yml"
        example = yaml.safe_load(manifest.read_text(encoding="utf-8"))
        example["components"].append("cl1-2606-mshc")
        manifest.write_text(yaml.safe_dump(example), encoding="utf-8")
        (app / "main.c").write_text('''
#include "ecos/driver/sdram.h"
#include "ecos/heap.h"
#include "ecos/cl1_2606/mshc.h"
static const void *volatile keep[] = {
    ecos_sdram_init, ecos_heap_alloc, cl1_sd_init, cl1_sd_read, cl1_sd_write,
    cl1_sdio_init, cl1_sdio_read, cl1_sdio_write, cl1_sdio_writeb
};
int main(void) { return keep[0] == 0; }
''', encoding="utf-8")
        subprocess.run([*cli, "build", "--project", str(app)], check=True, timeout=120)
        cls.symbols = inspect_elf(app / "build/retrosoc_fw.elf")["symbols"]
        cls.binary = (app / "build/retrosoc_fw.bin").read_bytes()

    def setUp(self):
        from unicorn import Uc, UC_ARCH_RISCV, UC_MODE_RISCV32, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
        self.cpu = Uc(UC_ARCH_RISCV, UC_MODE_RISCV32)
        for address, size in ((0x20000000, 0x10000), (0x01000000, 0x10000),
                              (0x01800000, 0x10000), (0x80000000, 0x40000),
                              (0x10090000, 0x30000), (0x0200B000, 0x1000)):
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
            self.ticks += self.tick_step
            self.write(MTIME, self.ticks)
        elif self.commands and self.commands[-1] == (4, 0):
            self.write(address, 0x20 if self.busy_reads else 0)
            if self.busy_reads > 0:
                self.busy_reads -= 1

    def on_write(self, cpu, access, address, size, value, user):
        self.commands.append((address - SDRAM, value))

    def call(self, name, *args):
        from unicorn.riscv_const import UC_RISCV_REG_A0, UC_RISCV_REG_PC, UC_RISCV_REG_RA, UC_RISCV_REG_SP
        stop = self.symbols["main"] if name == "_start" else RETURN
        self.cpu.reg_write(UC_RISCV_REG_RA, RETURN)
        self.cpu.reg_write(UC_RISCV_REG_SP, self.symbols["_stack_pointer"])
        for index, arg in enumerate(args):
            self.cpu.reg_write(UC_RISCV_REG_A0 + index, arg)
        self.cpu.emu_start(self.symbols[name], stop, count=1_000_000)
        self.assertEqual(self.cpu.reg_read(UC_RISCV_REG_PC), stop, name)
        result = self.cpu.reg_read(UC_RISCV_REG_A0)
        # The allocator returns an address, all other tested APIs return signed errors.
        if name != "ecos_heap_alloc" and result >= 1 << 31:
            result -= 1 << 32
        return result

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
