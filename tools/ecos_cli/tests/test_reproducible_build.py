"""Build the same source in relocated workspaces, without relying on wall-clock delays."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_ch32v103_build import build_dependencies_ready
from ecos_cli import sdk_manifest

SDK = Path(__file__).resolve().parents[3]


@unittest.skipUnless(sys.platform == "linux" and build_dependencies_ready(),
                     "requires Linux and managed RISC-V build tools")
class ReproducibleBuildTest(unittest.TestCase):
    def test_relocated_sdk_and_project(self):
        workspace = SDK / "testdir"
        workspace.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=workspace) as tmp:
            base = Path(tmp)
            other = base / "SDK 副本"
            # Only copy the inputs of this example, never a user's BSP or SDK caches.
            for relative in sdk_manifest.load_manifest(SDK)["layout"].values():
                (other / relative).mkdir(parents=True, exist_ok=True)
            shutil.copyfile(SDK / "tools/sdk-manifest.json", other / "tools/sdk-manifest.json")
            for relative in ("boards/StarrySkyL4_C1", "boards/include", "boards/common", "components/core",
                             "components/letter-shell", "components/libc", "components/libgcc",
                             "arch/riscv/startup", "components/soc/ysyx-2512-1", "components/soc/ysyx-2512-common",
                             "drivers/gpio", "drivers/uart", "hal", "tools/ecos_cli/src/ecos_cli/resources",
                             "examples/concurrency/letter-shell-smoke"):
                shutil.copytree(SDK / relative, other / relative, dirs_exist_ok=True)
            first = self.build(SDK, base / "a", "946684800")
            second = self.build(other, base / "different 工程", "1609459200")
            for suffix in ("bin", "hex", "elf"):
                with self.subTest(suffix=suffix):
                    self.assertEqual(first[suffix]["sha256"], second[suffix]["sha256"])

    def build(self, sdk, parent, epoch):
        parent.mkdir()
        app = parent / "letter-shell-smoke"
        env = dict(os.environ, SOURCE_DATE_EPOCH=epoch, ECOS_USER_BSP_ROOT=str(parent / "bsp"),
                   ECOS_SDK_REGISTRY=str(parent / "sdks.json"))

        def invoke(*args):
            result = subprocess.run([sys.executable, str(SDK / "tools/ecos.py"), "--sdk", str(sdk), *args],
                                    cwd=parent, env=env, capture_output=True, text=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

        invoke("project", "create", app.name, "--board", "starrysky-l4-c1", "--path", str(parent))
        # Cover arbitrary application uses of __FILE__ in addition to ECOS_LOG_FILE.
        main = app / "main.c"
        main.write_text(main.read_text(encoding="utf-8").replace(
            '"command parser completed"', '"command parser completed: %s", __FILE__'), encoding="utf-8")
        invoke("build", "--project", str(app))
        build = app / "build"
        files = json.loads((build / "artifacts.json").read_text(encoding="utf-8"))["files"]
        image = (app / files["bin"]["path"]).read_bytes()
        self.assertIn(b"/ecos/app/main.c\0", image)
        self.assertNotIn(str(sdk).encode(), image)
        self.assertNotIn(str(parent).encode(), image)
        commands = json.loads((build / "compile_commands.json").read_text(encoding="utf-8"))
        self.assertIn(main.resolve(), {Path(c["file"]).resolve() for c in commands})
        return files
