"""YSYX-9 resource contracts and MMIO behavior independent of RTL tooling."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

SDK_ROOT = Path(__file__).parents[3]
SOC = SDK_ROOT / "components/soc/ysyx-2611"
sys.path.insert(0, str(SDK_ROOT / "tools/ecos_cli/src"))
from ecos_cli.cli import main  # noqa: E402


class Ysyx2611Test(unittest.TestCase):
    def test_smoke_resolves_and_interrupt_example_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            prefix = ["--sdk", str(SDK_ROOT)]
            self.assertEqual(main(prefix + ["project", "create", "ysyx-2611-smoke",
                "--board", "starrysky-l5", "--path", directory]), 0)
            self.assertEqual(main(prefix + ["validate", "--project",
                str(Path(directory) / "ysyx-2611-smoke")]), 0)
            # No fictitious interrupt capability on the polling target.
            # Capture the expected diagnostic so a passing negative test does
            # not print an ECOS-ERR line that looks like a suite failure.
            output = StringIO()
            with redirect_stdout(output), redirect_stderr(output):
                result = main(prefix + ["project", "create", "timer-interrupt",
                    "--board", "starrysky-l5", "--path", directory])
            self.assertNotEqual(result, 0, output.getvalue())
            self.assertIn("ECOS_PROJECT_CAPABILITY_MISMATCH", output.getvalue())
            self.assertIn("interrupt, timer-interrupt", output.getvalue())

    @unittest.skipUnless(sys.platform.startswith("linux") and shutil.which("cc"),
                         "Linux mmap and a host C compiler are required")
    def test_mmio_pin_guards_and_clock_domains(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "mmio-test"
            command = ["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                       "-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections",
                       "-I" + str(SOC / "include"),
                       "-I" + str(SDK_ROOT / "hal/pwm"),
                       "-I" + str(SDK_ROOT / "components/core/include")]
            for peripheral in ("gpio", "uart", "timer", "clint", "qspi", "pwm"):
                command += ["-I" + str(SDK_ROOT / "hal" / peripheral / "include"),
                            str(SOC / "hal" / peripheral / (peripheral + ".c"))]
            command += [str(SOC / "tests/test_mmio.c"), "-o", str(binary)]
            subprocess.run(command, check=True, capture_output=True, text=True)
            subprocess.run([str(binary)], check=True, timeout=10)


if __name__ == "__main__":
    unittest.main()
