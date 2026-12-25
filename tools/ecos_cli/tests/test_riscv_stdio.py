"""Run freestanding runtime and shell ABI checks on RISC-V ELFs."""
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
    def compiler(self):
        status = toolchain.compatible_installation_status(
            toolchain.load_manifest(), toolchain.default_prefix(), toolchain.detect_host(),
            legacy_roots=(toolchain.legacy_prefix(),),
        )
        if status["state"] != "installed":
            self.skipTest("requires managed RISC-V GCC")
        return status["compiler"]["path"]

    def test_irq_state(self):
        compiler = self.compiler()
        workspace = SDK / "testdir"
        workspace.mkdir(exist_ok=True)
        for arch, abi in (("rv32e_zicsr", "ilp32e"), ("rv32imc_zicsr_zifencei", "ilp32"),
                          ("rv32imac_zicsr_zifencei", "ilp32"), ("rv64i_zicsr", "lp64")):
            with self.subTest(arch=arch), tempfile.TemporaryDirectory(dir=workspace) as tmp:
                elf = Path(tmp) / "irq.elf"
                flags = ["-DTEST_PFIC"] if arch.startswith("rv32imac") else []
                subprocess.run([
                    compiler, f"-march={arch}", f"-mabi={abi}", "-Os", "-Wall", "-Wextra", "-Werror",
                    "-ffreestanding", "-nostdlib", "-Wl,--no-relax,-e,main,-Ttext=0x10000,-z,separate-code",
                    "-Iarch/riscv/include", "-Icomponents/soc/ch32v103/include", *flags,
                    "arch/riscv/tests/test_irq.c", "-o", str(elf),
                ], cwd=SDK, check=True)
                self.run_elf(elf)

    def test_runtime_abis(self):
        compiler = self.compiler()
        workspace = SDK / "testdir"
        workspace.mkdir(exist_ok=True)
        tests = {
            "stdio": ["components/libc/tests/test_stdio.c", "components/libc/src/stdio.c",
                      "components/libc/src/stdio_port.c"],
            "string": ["components/libc/tests/test_string.c"],
            "math": ["components/libgcc/tests/test_math.c"],
            "heap": ["-Icomponents/heap/include", "components/heap/tests/test_heap.c",
                     "components/heap/src/heap.c"],
            "time": ["-DECOS_HAS_MONOTONIC_TIME=1", "-Ihal/time/include",
                     "components/time/src/time.c", "components/core/tests/test_time.c"],
            "runner": ["-Icomponents/test/include", "-Icomponents/heap/include",
                       "components/test/tests/test_runner.c", "components/test/src/test.c",
                       "components/heap/src/heap.c"],
            "dispatch": ["components/letter-shell/tests/test_dispatch.c",
                         "components/letter-shell/src/shell_ext.c"],
        }
        for arch, abi in (("rv32e", "ilp32e"), ("rv32i", "ilp32"), ("rv32imc", "ilp32"), ("rv64i", "lp64")):
            for name, sources in tests.items():
                with self.subTest(arch=arch, test=name), tempfile.TemporaryDirectory(dir=workspace) as tmp:
                    elf = Path(tmp) / f"{name}.elf"
                    subprocess.run([
                        compiler, f"-march={arch}", f"-mabi={abi}", "-Os",
                        "-Wall", "-Wextra", "-Werror", "-ffreestanding", "-nostdlib",
                        "-Wl,--no-relax,-e,main,-Ttext=0x10000,-Tdata=0x30000,-z,separate-code",
                        "-Icomponents/libc/include", "-Icomponents/core/include", "-Iboards/include",
                        "-Icomponents/letter-shell/include", *sources, "components/libc/src/string.c",
                        "components/libgcc/src/div.S", "components/libgcc/src/mulsi3.c",
                        "components/libgcc/src/muldi3.S", "components/libgcc/src/lshrdi3.c",
                        "-o", str(elf),
                    ], cwd=SDK, check=True)
                    self.run_elf(elf)

    def run_elf(self, path):
        from elftools.elf.elffile import ELFFile
        from unicorn import Uc, UC_ARCH_RISCV, UC_MODE_RISCV32, UC_MODE_RISCV64
        from unicorn.riscv_const import (
            UC_RISCV_REG_A0, UC_RISCV_REG_PC, UC_RISCV_REG_RA, UC_RISCV_REG_SP,
        )

        with path.open("rb") as stream:
            elf = ELFFile(stream)
            cpu = Uc(UC_ARCH_RISCV, UC_MODE_RISCV64 if elf.elfclass == 64 else UC_MODE_RISCV32)
            cpu.mem_map(0x1000, 0x7f000)
            for segment in elf.iter_segments(type="PT_LOAD"):
                if segment["p_filesz"]:
                    cpu.mem_write(segment["p_vaddr"], segment.data())
            # Enter main directly with a zeroed BSS and a sentinel return address.
            cpu.reg_write(UC_RISCV_REG_SP, 0x80000)
            cpu.reg_write(UC_RISCV_REG_RA, 0x1000)
            cpu.emu_start(elf["e_entry"], 0x1000, count=2_000_000)
        self.assertEqual(cpu.reg_read(UC_RISCV_REG_PC), 0x1000, "main did not return")
        line = cpu.reg_read(UC_RISCV_REG_A0)
        self.assertEqual(line, 0, f"test_{path.stem}.c failed at line {line}")
