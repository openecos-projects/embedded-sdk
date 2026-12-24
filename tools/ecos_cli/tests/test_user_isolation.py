"""Safety checks for both CI and directly invoked installer tests."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ecos_cli import dependencies, installer, sdk_registry, toolchain, user_bsp  # noqa: E402
from tools import ci_host_smoke, run_cli_tests  # noqa: E402


class TestUserIsolation(unittest.TestCase):
    def test_refuses_real_home_as_a_test_workspace(self):
        with self.assertRaisesRegex(ValueError, "disposable"):
            run_cli_tests.run_tests(Path.home())

    def test_direct_calls_restore_parent_even_after_failed_setup(self):
        roots = []

        class FailingSetup(unittest.TestCase):
            def setUp(self):
                root = run_cli_tests.isolate_user(self)
                roots.append(root)
                self.assertEqual(Path.home(), root)
                for path in (
                    dependencies.default_host_prefix(), installer.default_install_base(),
                    sdk_registry.default_registry_path(), toolchain.default_cache_root(),
                    toolchain.default_prefix(), toolchain.legacy_prefix(), user_bsp.default_root(),
                ):
                    self.assertTrue(path.resolve().is_relative_to(root), path)
                self.assertNotIn("ECOS_SDK_HOME", os.environ)
                self.assertNotIn("ECOS_WLINK", os.environ)
                raise RuntimeError("simulated test setup failure")

            def runTest(self):
                self.fail("setup should have failed")

        with patch.dict(os.environ, {"ECOS_SDK_HOME": "outside", "ECOS_WLINK": "outside"}):
            before = dict(os.environ)
            result = FailingSetup().run()
            self.assertEqual(before, dict(os.environ))
        self.assertEqual(result.failures, [])
        self.assertEqual(len(result.errors), 1)
        self.assertIn("simulated test setup failure", result.errors[0][1])
        self.assertFalse(roots[0].exists())

    def test_installer_and_tests_share_only_disposable_tool_paths(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {
            "ECOS_SDK_HOME": "unexpected", "ECOS_HOST_PREFIX": "unexpected",
            "ECOS_SDK_REGISTRY": "unexpected", "ECOS_USER_BSP_ROOT": "unexpected",
            "ECOS_WLINK": "unexpected", "BASH_ENV": "unexpected",
        }), patch("subprocess.run") as run:
            before = dict(os.environ)
            root = Path(directory).resolve()
            run.return_value.returncode = 0
            run.return_value.stdout = json.dumps({"status": "ok", "data": {"prefix": str(root)}})
            ci_host_smoke._install(root / "host", root, run_cli_tests.suite_environment(root))
            run_cli_tests.run_tests(root)
            install, tests = run.call_args_list
            self.assertEqual(before, dict(os.environ))
            for key in (
                "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME",
                "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "ECOS_HOST_PREFIX",
                "ECOS_SDK_REGISTRY", "ECOS_USER_BSP_ROOT",
            ):
                path = tests.kwargs["env"][key]
                self.assertTrue(Path(path).is_relative_to(root), key)
                self.assertEqual(path, install.kwargs["env"][key])
            for key in ("ECOS_SDK_HOME", "ECOS_WLINK", "BASH_ENV"):
                self.assertNotIn(key, tests.kwargs["env"])
            self.assertIn(str(root / "host/lib/ecos/host/bin"), tests.kwargs["env"]["PATH"])
            self.assertIn(str(root / "host/lib/ecos/python"), tests.kwargs["env"]["PYTHONPATH"])
            self.assertIn("discover", tests.args[0])
            self.assertTrue(tests.kwargs["check"])


if __name__ == "__main__":
    unittest.main()
