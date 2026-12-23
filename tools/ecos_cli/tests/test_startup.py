"""Exercise boot copies from BIN, not ELF preloaded at the runtime addresses."""
import importlib.util
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_ch32v103_build import build_dependencies_ready
from ecos_cli.artifacts import inspect_elf

SDK = Path(__file__).resolve().parents[3]


@unittest.skipUnless(sys.platform == "linux" and importlib.util.find_spec("unicorn")
                     and build_dependencies_ready(), "requires Unicorn and RISC-V SDK tools")
class BootImageTest(unittest.TestCase):
    def test_boot_copies(self):
        workspace = SDK / "testdir"
        workspace.mkdir(exist_ok=True)
        for case in ("starrysky-l4-c1", "starrysky-l4-c2", "starrysky-l4-c3", "driver_smoke", "rtl_smoke"):
            with self.subTest(case=case), tempfile.TemporaryDirectory(dir=workspace) as tmp:
                app = Path(tmp) / "app"
                cli = [sys.executable, str(SDK / "tools/ecos.py"), "--sdk", str(SDK)]
                l4 = case.startswith("starrysky-")
                if l4:
                    subprocess.run([*cli, "project", "create", "hello", "--name", "app",
                                    "--board", case, "--path", tmp], check=True)
                else:
                    shutil.copytree(SDK / "components/soc/cl1-2606/tests" / case, app)
                subprocess.run([*cli, "build", "--project", str(app)], check=True, timeout=120)
                self.check_image(app / "build", l4)

    def check_image(self, build, l4):
        from unicorn import Uc, UC_ARCH_RISCV, UC_MODE_RISCV32
        from unicorn.riscv_const import UC_RISCV_REG_PC, UC_RISCV_REG_SP

        image = inspect_elf(build / "retrosoc_fw.elf")
        symbols = image["symbols"]
        start = image["entry"]
        cpu = Uc(UC_ARCH_RISCV, UC_MODE_RISCV32)
        if l4:
            cpu.mem_map(0x10100000, 0x3000)  # GPIO PADDIR, no peripheral behavior
            cpu.mem_map(0x30000000, 0x1000000)
            cpu.mem_map(0xc0000000, 0x800000)
            self.assertEqual(symbols["_text_op"], symbols["main"])
            self.assertEqual(symbols["_ssbl_op"], symbols["_second_bootloader"])
            self.assertLessEqual(symbols["_bss_ed"], symbols["_stack_bottom"])
            end = symbols["main"]
        else:
            cpu.mem_map(0x20000000, 0x1000000)
            cpu.mem_map(0x01000000, 0x10000)
            cpu.mem_map(0x01800000, 0x10000)
            self.assertGreaterEqual(symbols["_stack_top"] - symbols["_stack_bottom"], 4096)
            end = symbols["ecos_soc_early_init"]  # Never run boardless peripheral tests.
        binary = (build / "retrosoc_fw.bin").read_bytes()
        cpu.mem_write(start, binary)
        for section in image["sections"]:
            if section["name"] in (".bss", ".data") and section["size"]:
                cpu.mem_write(section["address"], b"\xa5" * section["size"])
        cpu.emu_start(start, end, count=1_000_000)
        self.assertEqual(cpu.reg_read(UC_RISCV_REG_PC), end)
        sp = cpu.reg_read(UC_RISCV_REG_SP)
        self.assertTrue(symbols["_stack_bottom"] <= sp <= symbols["_stack_pointer"])
        self.assertEqual(sp % 16, 0)
        for seg in image["segments"]:
            length = seg["file_size"]
            offset = seg["physical_address"] - start
            if length:
                self.assertGreaterEqual(offset, 0)
                self.assertLessEqual(offset + length, len(binary))
                self.assertEqual(cpu.mem_read(seg["virtual_address"], length), binary[offset:offset + length])
        bss = next(s for s in image["sections"] if s["name"] == ".bss")
        self.assertEqual(cpu.mem_read(bss["address"], bss["size"]), bytes(bss["size"]))
