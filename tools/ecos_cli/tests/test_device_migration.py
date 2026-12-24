import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SDK = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(SDK / "tools/ecos_cli/src"))
from ecos_cli.configuration import _board_resources_header  # noqa: E402


class DeviceMigrationTest(unittest.TestCase):
    def test_led_does_not_require_i2c_driver(self):
        board = {"resources": {
            "led": {"active_level": "high", "instances": [{"controller": 0, "id": 0, "pin": 1}]},
            "i2c-bus": {"controller": 1, "clock_divider": 100},
        }}
        header = _board_resources_header(board, {"led", "i2c-bus"})
        self.assertIn("#define ECOS_BOARD_I2C_BUS_CONTROLLER 1u", header)
        self.assertNotIn("ecos/driver/i2c.h", header)

    def test_only_standard_device_files(self):
        for module, name in (("gy_sgp30", "sgp30"), ("pcf8563", "pcf8563"),
                             ("st7735", "st7735"), ("st7789", "st7789")):
            path = SDK / "devices" / module
            for old in (f"include/{name}.h", f"include/{name}_type.h", f"src/{name}.c"):
                self.assertFalse((path / old).exists(), old)
            self.assertTrue((path / f"include/ecos/device/{name}.h").exists())

    def run_host(self, *sources):
        if not sys.platform.startswith("linux") or not shutil.which("cc"):
            self.skipTest("requires Linux host cc with section garbage collection")
        includes = ["-Icomponents/core/include", "-Ihal/qspi/include"]
        for root in ("devices", "drivers"):
            includes.extend(f"-I{p}" for p in sorted((SDK / root).glob("*/include")))
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "device-test"
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            "-ffunction-sections", "-Wl,--gc-sections", *includes,
                            *sources, "-o", str(output)], cwd=SDK, check=True)
            subprocess.run([str(output)], check=True)

    def test_esp01s_at(self):
        self.run_host("devices/tests/test_esp01s_at.c", "devices/esp01s_at/src/ecos_esp01s_at.c")

    def test_i2c_devices(self):
        self.run_host("devices/tests/test_i2c_devices.c", "devices/gy_sgp30/src/ecos_sgp30.c",
                      "devices/pcf8563/src/ecos_pcf8563.c")

    def test_st7735_initialization_profiles(self):
        for minimal in (False, True):
            with self.subTest(minimal=minimal):
                flags = ["-DCONFIG_ST7735_INIT_MINIMAL=1"] if minimal else []
                self.run_host(*flags, "devices/tests/test_st7735_init.c",
                              "devices/st7735/src/ecos_st7735.c")

    def test_display_transfers(self):
        for panel in ("st7735", "st7789"):
            with self.subTest(panel=panel):
                self.run_host(f"-DTEST_{panel.upper()}", "devices/tests/test_display.c",
                              f"devices/{panel}/src/ecos_{panel}.c", "drivers/qspi/src/qspi.c",
                              "components/core/src/error.c")
