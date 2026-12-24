import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from host_compile import compiler_flags, linker_flags


SDK_ROOT = Path(__file__).parents[3]
HOST_CC = shutil.which("cc")


@unittest.skipUnless(HOST_CC, "a host C compiler is required")
class I2CDeviceTest(unittest.TestCase):
    def test_eeprom_bounds_and_sensor_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / "i2c-devices-test"
            command = [
                HOST_CC,
                *compiler_flags("c11", strict=True),
                *linker_flags(),
                "-I", str(SDK_ROOT / "components/core/include"),
                "-I", str(SDK_ROOT / "drivers/i2c/include"),
                "-I", str(SDK_ROOT / "drivers/timer/include"),
                "-I", str(SDK_ROOT / "devices/at24c64/include"),
                "-I", str(SDK_ROOT / "devices/gy_sgp30/include"),
                str(SDK_ROOT / "devices/at24c64/src/ecos_at24c64.c"),
                str(SDK_ROOT / "devices/gy_sgp30/src/ecos_sgp30.c"),
                str(Path(__file__).with_suffix(".c")),
                "-o", str(executable),
            ]
            subprocess.run(command, check=True)
            subprocess.run([str(executable)], check=True, cwd=directory)


if __name__ == "__main__":
    unittest.main()
