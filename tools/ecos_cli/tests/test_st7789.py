import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from host_compile import compiler_flags, linker_flags


SDK_ROOT = Path(__file__).parents[3]
HOST_CC = shutil.which("cc")


@unittest.skipUnless(HOST_CC, "a host C compiler is required")
class ST7789Test(unittest.TestCase):
    def test_fill_batches_pixels_and_propagates_errors(self):
        for panel in ("st7789", "st7735"):
            with self.subTest(panel=panel), tempfile.TemporaryDirectory() as directory:
                executable = Path(directory) / f"{panel}-test"
                device = SDK_ROOT / "devices" / panel
                command = [
                    HOST_CC,
                    *compiler_flags("c11", strict=True),
                    *linker_flags(),
                    f"-DTEST_{panel.upper()}",
                    "-I", str(SDK_ROOT / "components/core/include"),
                    "-I", str(SDK_ROOT / "drivers/gpio/include"),
                    "-I", str(SDK_ROOT / "drivers/qspi/include"),
                    "-I", str(SDK_ROOT / "drivers/timer/include"),
                    "-I", str(SDK_ROOT / "devices/common/include"),
                    "-I", str(device / "include"),
                    str(device / f"src/ecos_{panel}.c"),
                    str(SDK_ROOT / "devices/st7789/tests/test_st7789.c"),
                    "-o", str(executable),
                ]
                subprocess.run(command, check=True)
                subprocess.run([str(executable)], check=True, cwd=directory)


if __name__ == "__main__":
    unittest.main()
