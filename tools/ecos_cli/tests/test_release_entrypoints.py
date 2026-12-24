"""Packaged SDK entry points must leave the managed tree byte-for-byte intact."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SDK_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(SDK_ROOT / "tools/ecos_cli/src"))

from ecos_cli import __version__, installer  # noqa: E402


class ReleaseEntrypointTest(unittest.TestCase):
    def test_read_only_commands_leave_the_installation_inventory_unchanged(self):
        for script, option, expected in (
            ("ecos.py", "--version", f"ecos {__version__}"),
            ("install.py", "--help", "--dry-run"),
        ):
            with self.subTest(script=script), tempfile.TemporaryDirectory() as directory:
                home = Path(directory).resolve()
                root = home / "sdk"
                tools = root / "tools"
                shutil.copytree(
                    SDK_ROOT / "tools/ecos_cli/src", tools / "ecos_cli/src",
                    ignore=installer.PYTHON_PACKAGE_IGNORE,
                )
                shutil.copy2(SDK_ROOT / "tools" / script, tools / script)
                before = installer._tree_inventory(root)
                env = {k: v for k, v in os.environ.items() if not k.startswith("ECOS_")}
                for key in (
                    "HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "XDG_DATA_HOME",
                    "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "TMPDIR", "TEMP", "TMP",
                ):
                    env[key] = str(home)
                env["ECOS_SDK_REGISTRY"] = str(home / "sdks.json")
                # -I ignores the test runner's PYTHONDONTWRITEBYTECODE and PYTHONPATH.
                result = subprocess.run(
                    [sys.executable, "-I", "-S", str(tools / script), option],
                    cwd=home, env=env, capture_output=True, text=True, timeout=30,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(expected, result.stdout)
                self.assertFalse(list(root.rglob("__pycache__")))
                self.assertEqual(installer._tree_inventory(root), before)


if __name__ == "__main__":
    unittest.main()
