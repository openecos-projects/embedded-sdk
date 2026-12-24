"""Check CL1 heap ownership from reset through main in a bounded RV32 model."""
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


@unittest.skipUnless(sys.platform == 'linux' and importlib.util.find_spec('unicorn')
                     and build_dependencies_ready() and (SDK / 'environments/abstract-machine/src/trm.c').is_file(),
                     'requires AM, Unicorn and RISC-V SDK tools')
class HeapStartupTest(unittest.TestCase):
    def test_cl1_ownership(self):
        workspace = SDK / 'testdir'
        workspace.mkdir(exist_ok=True)
        cli = [sys.executable, str(SDK / 'tools/ecos.py'), '--sdk', str(SDK)]
        for board in ('starrysky-t1-pico', 'starrysky-t2-pico'):
            for example in ('hello', 'am-hello'):
                with self.subTest(board=board, example=example), tempfile.TemporaryDirectory(dir=workspace) as tmp:
                    subprocess.run([*cli, 'project', 'create', example, '--board', board,
                                    '--path', tmp], check=True, timeout=60)
                    app = Path(tmp) / example
                    # Keep the APIs reachable without replacing either runtime entry.
                    with (app / 'main.c').open('a', encoding='utf-8') as stream:
                        stream.write('\n#include "ecos/heap.h"\n'
                                     '__attribute__((retain, used)) void *const probes[] = '
                                     '{ecos_heap_alloc, ecos_heap_add_pool};\n')
                    subprocess.run([*cli, 'build', '--project', str(app)], check=True, timeout=120)
                    self.check_image(app / 'build', example == 'am-hello', board == 'starrysky-t1-pico')

    def check_image(self, build, exclusive, external):
        from unicorn import Uc, UC_ARCH_RISCV, UC_MODE_RISCV32
        from unicorn.riscv_const import UC_RISCV_REG_A0, UC_RISCV_REG_PC, UC_RISCV_REG_RA

        symbols = inspect_elf(build / 'retrosoc_fw.elf')['symbols']
        cpu = Uc(UC_ARCH_RISCV, UC_MODE_RISCV32)
        for address, size in ((0x20000000, 0x10000), (0x01000000, 0x10000), (0x01800000, 0x10000),
                              (0x100B0000, 0x1000), (0x80000000, 0x40000)):
            cpu.mem_map(address, size)
        cpu.mem_write(0x20000000, (build / 'retrosoc_fw.bin').read_bytes())
        start, end = symbols['_heap_start'], symbols['_heap_end']
        sentinel = b'\xa5' * (end - start)
        cpu.mem_write(start, sentinel)
        stop = symbols['main']
        cpu.emu_start(symbols['_start'], stop, count=1_000_000)
        self.assertEqual(cpu.reg_read(UC_RISCV_REG_PC), stop)

        def call(name, *args):
            cpu.reg_write(UC_RISCV_REG_RA, stop)
            for index, arg in enumerate(args):
                cpu.reg_write(UC_RISCV_REG_A0 + index, arg)
            cpu.emu_start(symbols[name], stop, count=100_000)
            self.assertEqual(cpu.reg_read(UC_RISCV_REG_PC), stop)
            return cpu.reg_read(UC_RISCV_REG_A0)

        internal = call('ecos_heap_alloc', 0, 64)
        sdram = call('ecos_heap_alloc', 1, 64)
        if external:
            self.assertTrue(0x80000000 <= sdram < 0x82000000)
        else:
            self.assertEqual(sdram, 0)
        if exclusive:
            self.assertEqual(struct.unpack('<II', cpu.mem_read(symbols['heap'], 8)), (start, end))
            self.assertEqual(internal, 0)
            for zone in (0, 1):
                self.assertEqual(call('ecos_heap_add_pool', start + 16, 128, zone), 0xfffffffa)  # BUSY
            self.assertEqual(cpu.mem_read(start, len(sentinel)), sentinel)
        else:
            self.assertTrue(start <= internal < end)
