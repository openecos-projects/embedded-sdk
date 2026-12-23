"""Boardless CL1-2606 project contracts. Never execute the generated images."""
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SOC = ROOT / "components/soc/cl1-2606"
sys.path.insert(0, str(ROOT / "tools/ecos_cli/src"))
from ecos_cli.artifacts import inspect_elf  # noqa: E402
from ecos_cli.cli import main  # noqa: E402
from test_ch32v103_build import build_dependencies_ready  # noqa: E402


class Cl12606Test(unittest.TestCase):
    def cli(self, *args, success=True):
        output = StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            result = main(["--sdk", str(ROOT), *args, "--format", "json"])
        self.assertEqual(result == 0, success, output.getvalue())
        return output.getvalue()

    def test_clock_is_target_specific(self):
        with tempfile.TemporaryDirectory() as temp:
            app = Path(temp) / "sweep"
            shutil.copytree(SOC / "tests/pll_sweep", app)
            self.cli("validate", "--project", str(app))
            metadata = app / ".ecos/project.yml"
            metadata.write_text(metadata.read_text(encoding="utf-8").replace(
                "target: cl1-2606", "target: cl1-2512"), encoding="utf-8")
            error = json.loads(self.cli("validate", "--project", str(app), success=False))
            issue = error["diagnostics"][0]
            self.assertEqual(issue["code"], "ECOS_PROJECT_CAPABILITY_MISMATCH")
            self.assertIn("cl1-2606-clock", issue["message"])

    @unittest.skipUnless(sys.platform == "linux" and build_dependencies_ready(),
                         "requires Linux and the managed RISC-V build tools")
    def test_boardless_firmware(self):
        workspace = ROOT / "testdir"
        workspace.mkdir(exist_ok=True)
        for name in ("driver_smoke", "ip_smoke", "pll_smoke", "pll_sweep", "rtl_smoke"):
            with self.subTest(name=name), tempfile.TemporaryDirectory(dir=workspace) as temp:
                app = Path(temp) / name
                shutil.copytree(SOC / "tests" / name, app)
                self.cli("build", "--project", str(app))
                elf, = (app / "build").glob("*.elf")
                image = inspect_elf(elf)
                self.assertEqual(image["entry"], 0x20000000 if name == "driver_smoke" else 0x01000000)
                symbols = image["symbols"]
                self.assertGreaterEqual(symbols["_stack_top"] - symbols["_stack_bottom"], 4096)
                self.assertLessEqual(symbols["_bss_end"], symbols["_heap_start"])
                self.assertEqual(symbols["_heap_end"], 0x01803fe0 if name == "rtl_smoke" else 0x01810000)
                if name == "driver_smoke":
                    address = image["symbols"]["read_cookie"]
                    self.assertTrue(0x01000000 <= address < 0x01010000)
