import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path


SDK_ROOT = Path(__file__).parents[3]
sys.path.insert(0, str(SDK_ROOT / "tools/ecos_cli/src"))
from ecos_cli.cli import main  # noqa: E402


class Uart1Test(unittest.TestCase):
    def project(self, *args):
        output = StringIO()
        with redirect_stdout(output):
            main(["--sdk", str(SDK_ROOT), "project", *args, "--format", "json"])
        return json.loads(output.getvalue())

    def test_esp01s_requires_uart1(self):
        catalog = self.project("list")["data"]
        example = next(e for e in catalog["examples"] if e["name"] == "uart-esp01s")
        supported = {
            "starrysky-c2", "starrysky-l3-1", "starrysky-l4-c1",
            "starrysky-l4-c2", "starrysky-l4-c3",
        }
        self.assertIn("uart-1", example["requires"])
        self.assertEqual(set(example["supported_boards"]), supported)
        with tempfile.TemporaryDirectory() as directory:
            for board in catalog["boards"]:
                name = board["id"]
                with self.subTest(board=name):
                    result = self.project("create", "uart-esp01s", "--path", directory,
                                          "--board", name, "--name", name)
                    if name in supported:
                        self.assertEqual(result["status"], "ok", result)
                    else:
                        diagnostic = result["diagnostics"][0]
                        self.assertEqual(diagnostic["code"], "ECOS_PROJECT_CAPABILITY_MISMATCH")
                        self.assertIn("uart-1", diagnostic["message"])

    @unittest.skipUnless(shutil.which("cc"), "a host C compiler is required")
    def test_2512_uart_registers(self):
        uart = SDK_ROOT / "hal/uart"
        for target in ("ysyx-2512-1", "ysyx-2512-2"):
            with self.subTest(target=target), tempfile.TemporaryDirectory() as directory:
                path = Path(directory)
                # Only substitute the MMIO definitions. Compile the production backend.
                header = path / (target.replace("-", "_") + "_soc.h")
                shutil.copyfile(uart / "tests/uart_2512_registers.h", header)
                executable = path / "uart-test"
                subprocess.run([
                    "cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic",
                    "-DCONFIG_CPU_FREQ_MHZ=50", "-I", str(path),
                    "-I", str(uart / "include"), "-I", str(SDK_ROOT / "components/core/include"),
                    str(SDK_ROOT / "components/soc" / target / "hal/uart/uart.c"),
                    str(uart / "tests/test_uart_2512.c"), "-o", str(executable),
                ], check=True)
                subprocess.run([str(executable)], check=True, timeout=5)
