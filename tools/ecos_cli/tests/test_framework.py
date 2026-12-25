"""Opt-in test component and the console example, without a physical UART."""
import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_ch32v103_build import build_dependencies_ready
from ecos_cli.artifacts import inspect_elf

SDK = Path(__file__).resolve().parents[3]


def run_smoke(elf_path):
    from elftools.elf.elffile import ELFFile
    from unicorn import Uc, UC_ARCH_RISCV, UC_HOOK_CODE, UC_MODE_RISCV32, UC_MODE_RISCV64
    from unicorn.riscv_const import (UC_RISCV_REG_A0, UC_RISCV_REG_A1, UC_RISCV_REG_GP,
                                     UC_RISCV_REG_PC, UC_RISCV_REG_RA, UC_RISCV_REG_SP)

    symbols = inspect_elf(elf_path)["symbols"]
    with elf_path.open("rb") as stream:
        elf = ELFFile(stream)
        cpu = Uc(UC_ARCH_RISCV, UC_MODE_RISCV32 if elf.elfclass == 32 else UC_MODE_RISCV64)
        pages = set()
        for segment in elf.iter_segments(type="PT_LOAD"):
            start = segment["p_vaddr"]
            for page in range(start & ~4095, start + segment["p_memsz"], 4096):
                if page not in pages:
                    cpu.mem_map(page, 4096)
                    pages.add(page)
            if segment["p_filesz"]:
                cpu.mem_write(start, segment.data())

    # Enter main with initialized segments and a private stack. Exercise SDK printf,
    # replacing only console initialization and the final byte sink.
    output = bytearray()

    def intercept(cpu, address, size, user):
        count = 0
        if address == symbols["ecos_stdio_write"]:
            count = cpu.reg_read(UC_RISCV_REG_A1)
            output.extend(cpu.mem_read(cpu.reg_read(UC_RISCV_REG_A0), count))
        cpu.reg_write(UC_RISCV_REG_A0, count)
        cpu.reg_write(UC_RISCV_REG_PC, cpu.reg_read(UC_RISCV_REG_RA))

    for name in ("bsp_console_init", "ecos_stdio_write"):
        cpu.hook_add(UC_HOOK_CODE, intercept, begin=symbols[name], end=symbols[name])
    cpu.mem_map(0x50000000, 0x10000)
    cpu.reg_write(UC_RISCV_REG_SP, 0x50010000)
    cpu.reg_write(UC_RISCV_REG_GP, symbols.get("__global_pointer$", 0))
    cpu.reg_write(UC_RISCV_REG_RA, 0x50000000)
    cpu.emu_start(symbols["main"], 0x50000000, count=500000)
    if cpu.reg_read(UC_RISCV_REG_PC) != 0x50000000:
        raise AssertionError("test-smoke did not return")
    return cpu.reg_read(UC_RISCV_REG_A0), bytes(output)


@unittest.skipUnless(sys.platform == "linux" and build_dependencies_ready()
                     and importlib.util.find_spec("unicorn") and importlib.util.find_spec("elftools"),
                     "requires Unicorn, pyelftools and managed RISC-V tools")
class TestFrameworkTest(unittest.TestCase):
    def test_opt_in_firmware(self):
        workspace = SDK / "testdir"
        workspace.mkdir(exist_ok=True)
        cli = [sys.executable, str(SDK / "tools/ecos.py"), "--sdk", str(SDK)]
        with tempfile.TemporaryDirectory(dir=workspace) as tmp:
            for name in ("hello", "test-smoke"):
                app = Path(tmp) / name
                subprocess.run([*cli, "project", "create", name, "--board", "starrysky-t2-pico",
                                "--path", tmp], check=True, timeout=60)
                subprocess.run([*cli, "build", "--project", str(app)], check=True, timeout=120)
                elf = app / "build/retrosoc_fw.elf"
                self.assertEqual("ecos_test_run" in inspect_elf(elf)["symbols"], name == "test-smoke")
            self.assertEqual(run_smoke(elf), (0, b"ECOS_TEST CASE runtime_errors PASS\n"
                                                b"ECOS_TEST CASE overlapping_copy PASS\n"
                                                b"ECOS_TEST END passed=2 failed=0 skipped=0 result=0\n"))
