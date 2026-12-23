"""Exercise the freestanding formatter with both RISC-V variadic calling conventions."""
import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SDK = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(SDK / "tools/ecos_cli/src"))
from ecos_cli import toolchain


@unittest.skipUnless(importlib.util.find_spec("unicorn") and importlib.util.find_spec("elftools"),
                     "requires Unicorn and pyelftools")
class RiscVStdioTest(unittest.TestCase):
    def test_stdio_on_rv32(self):
        status = toolchain.compatible_installation_status(
            toolchain.load_manifest(), toolchain.default_prefix(), toolchain.detect_host(),
            legacy_roots=(toolchain.legacy_prefix(),),
        )
        if status["state"] != "installed":
            self.skipTest("requires managed RISC-V GCC")
        workspace = SDK / "testdir"
        workspace.mkdir(exist_ok=True)
        for arch, abi in (("rv32e", "ilp32e"), ("rv32imc", "ilp32")):
            with self.subTest(arch=arch), tempfile.TemporaryDirectory(dir=workspace) as tmp:
                elf = Path(tmp) / "stdio.elf"
                subprocess.run([
                    status["compiler"]["path"], f"-march={arch}", f"-mabi={abi}", "-Os",
                    "-Wall", "-Wextra", "-Werror", "-ffreestanding", "-nostdlib",
                    "-Wl,--no-relax,-e,main,-Ttext=0x10000,-Tdata=0x30000,-z,separate-code",
                    "-Icomponents/libc/include", "components/libc/src/stdio.c",
                    "components/libc/src/stdio_port.c", "components/libc/src/string.c",
                    "components/libc/tests/test_stdio.c", "components/libgcc/src/div.S",
                    "components/libgcc/src/mulsi3.c", "-o", str(elf),
                ], cwd=SDK, check=True)
                self.run_elf(elf)

    def run_elf(self, path):
        from elftools.elf.elffile import ELFFile
        from unicorn import Uc, UC_ARCH_RISCV, UC_MODE_RISCV32
        from unicorn.riscv_const import (
            UC_RISCV_REG_A0, UC_RISCV_REG_PC, UC_RISCV_REG_RA, UC_RISCV_REG_SP,
        )

        cpu = Uc(UC_ARCH_RISCV, UC_MODE_RISCV32)
        cpu.mem_map(0x1000, 0x7f000)
        with path.open("rb") as stream:
            elf = ELFFile(stream)
            for segment in elf.iter_segments(type="PT_LOAD"):
                if segment["p_filesz"]:
                    cpu.mem_write(segment["p_vaddr"], segment.data())
            # Enter main directly with a zeroed BSS and a sentinel return address.
            cpu.reg_write(UC_RISCV_REG_SP, 0x80000)
            cpu.reg_write(UC_RISCV_REG_RA, 0x1000)
            cpu.emu_start(elf["e_entry"], 0x1000, count=2_000_000)
        self.assertEqual(cpu.reg_read(UC_RISCV_REG_PC), 0x1000, "main did not return")
        line = cpu.reg_read(UC_RISCV_REG_A0)
        self.assertEqual(line, 0, f"test_stdio.c failed at line {line}")
