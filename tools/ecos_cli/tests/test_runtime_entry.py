"""Boot a native runtime probe from the BIN, including the L4 two-stage loader."""
import importlib.util
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_ch32v103_build import build_dependencies_ready
from ecos_cli.artifacts import inspect_elf

SDK = Path(__file__).resolve().parents[3]
BOARDS = ('starrysky-c1', 'starrysky-c2', 'starrysky-l3', 'starrysky-l3-1',
          'starrysky-l4-c1', 'starrysky-l4-c2', 'starrysky-l4-c3', 'starrysky-l5',
          'starrysky-t1-pico', 'starrysky-t2-pico', 'ch32v103c8t6')

PROBE = '''
#include "ecos/runtime.h"
volatile int mode, order, observed;
volatile int cookie = 1234;
ecos_err_t ecos_runtime_before_main(void)
{
    if (cookie != 1234 || order || ecos_runtime_result.reason || ecos_runtime_result.code)
        return ECOS_ERR_INVALID_STATE;
    order = 1;
    return mode == 1 ? ECOS_ERR_IO : ECOS_OK;
}
int main(void)
{
    if (order != 1) return ECOS_ERR_INTERNAL;
    order = 12;
    if (mode == 3) ecos_runtime_exit(37);
    return mode == 2 ? -7 : 0;
}
void ecos_runtime_on_exit(int code, ecos_runtime_reason_t reason)
{
    if (ecos_runtime_result.code != code || ecos_runtime_result.reason != reason) return;
    order = order * 10 + 3;
    ++observed;
}
'''


@unittest.skipUnless(sys.platform == 'linux' and importlib.util.find_spec('unicorn')
                     and build_dependencies_ready(), 'requires Unicorn and RISC-V SDK tools')
class RuntimeEntryTest(unittest.TestCase):
    def test_native_boot_and_exit(self):
        workspace = SDK / 'testdir'
        workspace.mkdir(exist_ok=True)
        cli = [sys.executable, str(SDK / 'tools/ecos.py'), '--sdk', str(SDK)]
        targets = [(board, None) for board in BOARDS]
        targets.extend((board, 'mem') for board in ('starrysky-l3', 'starrysky-l3-1'))
        for board, profile in targets:
            with self.subTest(board=board, profile=profile), tempfile.TemporaryDirectory(dir=workspace) as tmp:
                app = Path(tmp) / 'hello'
                options = ['--profile', profile] if profile else []
                subprocess.run([*cli, 'project', 'create', 'hello', '--board', board, '--path', tmp, *options],
                               check=True, timeout=60)
                (app / 'main.c').write_text(PROBE, encoding='utf-8')
                subprocess.run([*cli, 'build', '--project', app], check=True, timeout=120)
                self.check_image(app / 'build', board, profile == 'mem')

    def check_image(self, build, board, mem=False):
        from unicorn import Uc, UC_ARCH_RISCV, UC_MODE_RISCV32, UC_MODE_RISCV64, riscv_const as reg
        from unicorn import UC_PROT_EXEC, UC_PROT_READ
        boot = inspect_elf(build / 'retrosoc_fw.elf')
        image = inspect_elf(build / 'app.elf') if mem else boot
        binary = (build / 'retrosoc_fw.bin').read_bytes()
        symbols = image['symbols']
        start = boot['entry']
        pages = set()

        def reserve(base, length):
            pages.update(range(base & ~4095, base + length, 4096))

        reserve(start, len(binary))
        if mem:
            self.assertNotIn('ecos_runtime_entry', boot['symbols'])
            self.assertEqual(boot['symbols']['_loader_stack_pointer'], symbols['_stack_pointer'])
            reserve(0x10000000, 4096)
            reserve(image['entry'], (build / 'app.bin').stat().st_size)
        for segment in image['segments']:
            reserve(segment['virtual_address'], segment['memory_size'])
        reserve(symbols['_stack_pointer'] - 2048, 2048)
        if board.startswith(('starrysky-l4', 'starrysky-l5')):
            reserve(0x10100000, 0x3000)  # GPIO mux/pad registers
        if board == 'starrysky-t1-pico':
            reserve(0x100b0000, 4096)
            reserve(0x80000000, 0x40000)  # SDRAM mode access and heap header
        irq = board.startswith(('starrysky-t', 'ch32'))
        for mode, reason, code in [(0, 2, 0), (1, 1, -4), (2, 2, -7), (3, 3, 37)]:
            with self.subTest(mode=mode):
                cpu = Uc(UC_ARCH_RISCV, UC_MODE_RISCV32 if image['class'] == 'ELF32' else UC_MODE_RISCV64)
                for page in pages:
                    cpu.mem_map(page, 4096)
                cpu.mem_write(start, binary)
                cpu.mem_protect(start, (len(binary) + 4095) & ~4095, UC_PROT_READ | UC_PROT_EXEC)
                if mem and mode != 1:
                    cpu.mem_write(0x10000005, b'\x20')
                for section in image['sections']:
                    if section['name'] in ('.bss', '.data') and section['size']:
                        cpu.mem_write(section['address'], b'\xa5' * section['size'])
                if irq:
                    cpu.reg_write(reg.UC_RISCV_REG_MSTATUS, 0x88)
                budget = 20_000_000 if mem and mode == 1 else 1_000_000
                cpu.emu_start(start, symbols['ecos_runtime_before_main'], count=budget)
                self.assertEqual(cpu.reg_read(reg.UC_RISCV_REG_PC), symbols['ecos_runtime_before_main'])
                self.assertEqual(cpu.reg_read(reg.UC_RISCV_REG_SP) % 16, 0)
                if irq:
                    self.assertFalse(cpu.reg_read(reg.UC_RISCV_REG_MSTATUS) & 8)
                    cpu.reg_write(reg.UC_RISCV_REG_MSTATUS, 0x88)
                    cpu.reg_write(reg.UC_RISCV_REG_MIE, 0x800)
                cpu.mem_write(symbols['mode'], struct.pack('<i', mode))
                cpu.emu_start(symbols['ecos_runtime_before_main'], 0xffffffff, count=2000)
                pc = cpu.reg_read(reg.UC_RISCV_REG_PC)
                cpu.emu_start(pc, 0xffffffff, count=100)
                self.assertEqual(cpu.reg_read(reg.UC_RISCV_REG_PC), pc)
                self.assertEqual(cpu.mem_read(symbols['ecos_runtime_result'], 8), struct.pack('<ii', code, reason))
                self.assertEqual(cpu.mem_read(symbols['observed'], 4), struct.pack('<i', 1))
                self.assertEqual(cpu.mem_read(symbols['order'], 4), struct.pack('<i', 13 if mode == 1 else 123))
                if irq:
                    mask = 0x88 if board.startswith('ch32') else 8
                    self.assertFalse(cpu.reg_read(reg.UC_RISCV_REG_MSTATUS) & mask)
                    self.assertEqual(cpu.reg_read(reg.UC_RISCV_REG_MIE), 0)
