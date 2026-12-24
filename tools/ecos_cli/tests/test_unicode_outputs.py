"""Keep project paths out of binutils artifact arguments, including on Windows."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_ch32v103_build import build_dependencies_ready
from ecos_cli.artifacts import inspect_elf, load_manifest


SDK = Path(__file__).resolve().parents[3]


@unittest.skipUnless(build_dependencies_ready(), "requires the managed RISC-V build tools")
class UnicodeOutputTest(unittest.TestCase):
    def cli(self, *args):
        result = subprocess.run(
            [sys.executable, str(SDK / "tools/ecos.py"), "--sdk", str(SDK), *args, "--format", "json"],
            cwd=SDK, capture_output=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_relative_output_names_in_unicode_workspace(self):
        workspace = SDK / "testdir"
        workspace.mkdir(exist_ok=True)
        for board, example, profile in (
            ("starrysky-t1-pico", "mini-os", "flash_xip"),
            ("starrysky-t2-pico", "sdram-init", "flash_xip"),
            ("starrysky-l3-1", "hello", "flash-xip"),
            ("starrysky-l3-1", "hello", "mem"),
            ("starrysky-l3", "hello", "mem"),
            ("ch32v103c8t6", "hello", "flash"),
            (None, "driver_smoke", None),
        ):
            with self.subTest(board=board, example=example), tempfile.TemporaryDirectory(dir=workspace) as tmp:
                parent = Path(tmp) / "ECOS 工程 with spaces"
                parent.mkdir()
                app = parent / example
                if board is None:
                    shutil.copytree(SDK / "components/soc/cl1-2606/tests" / example, app)
                else:
                    self.cli("project", "create", example, "--path", str(parent),
                             "--board", board, "--profile", profile)
                self.cli("build", "--project", str(app))
                manifest = load_manifest(app)
                self.assertTrue({"elf", "map", "bin", "hex", "txt", "size"} <= manifest["files"].keys())
                build = app / "build"
                # Linux accepts absolute Unicode paths too, so also check the actual
                # generated link and post-build arguments on every host.
                ninja = (build / "build.ninja").read_text(encoding="utf-8")
                # GNU as on Windows cannot encode Unicode parent names embedded
                # in the relative object path for an out-of-tree application.
                if example == "sdram-init":
                    self.assertIn("build CMakeFiles/firmware.dir/main.c.obj:", ninja)
                self.assertIn("-Wl,-Map,retrosoc_fw.map", ninja)
                self.assertIn("-DINPUT_ELF=retrosoc_fw.elf", ninja)
                self.assertIn("-DOUTPUT_DIR=.", ninja)
                if profile == "mem":
                    elf = inspect_elf(build / "app.elf")
                    flags = {s["flags"] for s in elf["segments"] if s["type"] == 1}
                    self.assertEqual(flags, {5, 6}, "MEM payload must have separate RX and RW loads")
                    self.assertIn("-Wl,-Map,app.map", ninja)
                    self.assertIn("-O binary app.elf app.bin", ninja)
                    source = (build / "legacy_mem_payload.S").read_text(encoding="utf-8")
                    self.assertIn('.incbin "app.bin"', source)
                    self.assertGreater((build / "app.map").stat().st_size, 0)
                    payload = (build / "app.bin").read_bytes()
                    self.assertTrue(payload)
                    self.assertIn(payload, (build / "retrosoc_fw.bin").read_bytes())
                    (build / "app.bin").unlink()
                    self.cli("build", "--project", str(app))
                    self.assertEqual((build / "app.bin").read_bytes(), payload)
                    self.assertEqual(load_manifest(app)["files"]["bin"], manifest["files"]["bin"])
