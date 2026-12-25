"""CL1-2606 project contracts. Never execute the generated images."""
import hashlib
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
from tools import hardware_record  # noqa: E402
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
                if name == "rtl_smoke":
                    draft = hardware_record.draft(app, "CL1-RTL", "bin")
                    path = Path(temp) / "app.mem"
                    info = hardware_record.cl1_preload(app, draft, path)
                    raw = (app / draft["image"]["path"]).read_bytes()
                    self.assertEqual(draft["status"], "BLOCKED")
                    self.assertEqual(info["words"] * 4, len(raw))
                    self.assertEqual(info["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
                    self.assertEqual(b"".join(int(line, 16).to_bytes(4, "little")
                                              for line in path.read_bytes().splitlines()), raw)
                    with self.assertRaises(FileExistsError):
                        hardware_record.cl1_preload(app, draft, path)
                    with self.assertRaisesRegex(ValueError, "matching rtl_smoke"):
                        hardware_record.cl1_preload(app, dict(draft, configuration_fingerprint="stale"), path)
                if name == "driver_smoke":
                    with self.assertRaisesRegex(ValueError, "boardless CL1"):
                        hardware_record.cl1_preload(app, hardware_record.draft(app, "CL1-RTL", "bin"),
                                                    Path(temp) / "invalid.mem")
                    address = image["symbols"]["read_cookie"]
                    self.assertTrue(0x01000000 <= address < 0x01010000)

    def test_t2_pico_resources(self):
        board = json.loads(self.cli("board", "describe", "t2-pico"))["data"]
        self.assertEqual(board["id"], "starrysky-t2-pico")
        self.assertEqual(board["target"], "cl1-2606")
        self.assertEqual(board["profiles"], ["flash_xip"])
        self.assertEqual(board["flash"]["volume_label"], "YSYX-HFPLNK")
        self.assertEqual(board["flash"]["copy_count"], 1)
        self.assertEqual(board["monitor"]["baudrate"], 115200)
        resources = board["resources"]
        self.assertEqual(resources["console"]["instance"], 0)
        for name, signal, pin in (("button", "input", 6), ("led", "output", 7)):
            self.assertEqual(resources[name]["active_level"], "low")
            for item in (resources[name]["instances"][0], resources["gpio-demo"][signal]):
                self.assertEqual((item["controller"], item["pin"]), (1, pin))
        self.assertEqual(resources["qspi-bus"]["clock_divider"], 20)
        display = resources["display"]
        self.assertEqual(display["dc_gpio"], {"controller": 0, "pin": 0})
        self.assertEqual(display["reset_gpio"], {"controller": 0, "pin": 1})
        self.assertEqual((display["width"], display["height"]), (128, 128))
        self.assertEqual((display["horizontal_offset"], display["vertical_offset"]), (2, 3))

    def test_t2_pico_example_defaults(self):
        with tempfile.TemporaryDirectory() as temp:
            self.cli("project", "create", "sdram-init", "--board", "t2-pico", "--path", temp)
            config = Path(temp) / "sdram-init/.ecos/project.config"
            self.assertIn("CONFIG_BOARD_SDRAM_HEAP=y", config.read_text(encoding="utf-8"))
            for name in ("gpio-interrupt", "llm-chat"):
                with self.subTest(example=name):
                    self.cli("project", "create", name, "--board", "t2-pico",
                             "--path", temp, success=False)

    @unittest.skipUnless(sys.platform == "linux" and build_dependencies_ready(),
                         "requires Linux and the managed RISC-V build tools")
    def test_t2_pico_flash_and_external_heap(self):
        workspace = ROOT / "testdir"
        workspace.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=workspace) as temp:
            self.cli("project", "create", "hello", "--board", "t2-pico", "--path", temp)
            app = Path(temp) / "hello"
            for setting in (None, "y", "n"):
                with self.subTest(external_heap=setting):
                    if setting:
                        (app / ".ecos/project.config").write_text(
                            f"CONFIG_BOARD_SDRAM_HEAP={setting}\n", encoding="utf-8")
                    self.cli("build", "--project", str(app))
                    config = (app / ".ecos/generated/sdkconfig.h").read_text(encoding="utf-8")
                    self.assertIn("#define CONFIG_CL1_2606_OSC_HZ 20000000\n", config)
                    self.assertIn("#define CONFIG_ST7735_INIT_MINIMAL 1\n", config)
                    self.assertIn("#define CONFIG_BOARD_SD_WRITE_1BIT 1\n", config)
                    self.assertIn("#define CONFIG_BOARD_SD_IDENT_HZ 333334\n", config)
                    self.assertNotIn("#define CONFIG_CL1_2606_ISRAM_BOOT ", config)
                    self.assertNotIn("#define CONFIG_CL1_2606_SIM_PLL_PASSTHROUGH ", config)
                    elf, = (app / "build").glob("*.elf")
                    image = inspect_elf(elf)
                    self.assertEqual(image["entry"], 0x20000000)
                    symbols = image["symbols"]
                    self.assertEqual(symbols["_stack_top"], 0x01010000)
                    self.assertEqual(symbols["_heap_end"], 0x01810000)
                    self.assertEqual("hal_sdram_init" in symbols, setting == "y")
