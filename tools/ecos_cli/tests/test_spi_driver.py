import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from host_compile import compiler_flags, linker_flags


SDK_ROOT = Path(__file__).parents[3]
HOST_CC = shutil.which("cc")


@unittest.skipUnless(HOST_CC, "a host C compiler is required")
class SPIDriverTest(unittest.TestCase):
    def test_gpio_and_hal_failures_allow_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / "spi-driver-test"
            command = [
                HOST_CC,
                *compiler_flags("c11", strict=True),
                *linker_flags(),
                "-I",
                str(SDK_ROOT / "components/core/include"),
                "-I",
                str(SDK_ROOT / "hal/spi/include"),
                "-I",
                str(SDK_ROOT / "drivers/gpio/include"),
                "-I",
                str(SDK_ROOT / "drivers/spi/include"),
                str(SDK_ROOT / "drivers/spi/src/spi.c"),
                str(SDK_ROOT / "drivers/spi/tests/test_spi_driver.c"),
                "-o",
                str(executable),
            ]
            subprocess.run(command, check=True)
            subprocess.run([str(executable)], check=True)


if __name__ == "__main__":
    unittest.main()
