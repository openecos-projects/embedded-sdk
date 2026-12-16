"""Local CLI bootstrap must never register, activate or build an SDK."""

import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch


SDK_ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(SDK_ROOT), str(SDK_ROOT / "tools/ecos_cli/src")]

from ecos_cli import installer  # noqa: E402
from test_sdk_installer import create_sdk_fixture, fake_python_dependency_install  # noqa: E402
from tools.run_cli_tests import isolate_user  # noqa: E402


class CliBootstrapTest(unittest.TestCase):
    def setUp(self):
        self.root = isolate_user(self)
        self.host = self.root / "managed cli"
        self.source = self.root / "new"
        create_sdk_fixture(self.source, "3.2.0-rc.1")
        self._set_version(self.source, "3.2.0rc1")
        self.registry = Path(os.environ["ECOS_SDK_REGISTRY"])
        self.assertTrue(self.registry.resolve().is_relative_to(self.root))
        self.assertTrue(installer.dependencies.default_host_prefix().is_relative_to(self.root))
        self.registry.write_bytes(b"must not even read this registry")

    def _set_version(self, source, version):
        (source / "tools/ecos_cli/src/ecos_cli/__init__.py").write_text(
            f'__version__ = "{version}"\n__schema_version__ = "1.0"\n', encoding="utf-8",
        )

    def _install(self, *options, status=0, host=None):
        host = host or self.host
        self.assertTrue(host.resolve().is_relative_to(self.root))
        output = StringIO()
        with redirect_stdout(output), redirect_stderr(StringIO()):
            result = installer.main([
                "--cli-only", "--host-prefix", str(host), "--format", "json", *options,
            ], sdk_root=self.source)
        payload = json.loads(output.getvalue())
        self.assertEqual(result, status, payload)
        self.assertEqual(payload["command"], "sdk.install")
        if status:
            self.assertEqual(payload["status"], "error")
            return payload["diagnostics"][0]
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["mode"], "cli-only")
        return payload["data"]

    def _install_old(self, version="3.1.1"):
        source = self.root / "old"
        create_sdk_fixture(source, "3.1.1")
        self._set_version(source, version)
        installer.install_host_cli(source, self.host)

    def test_preview_works_without_site_packages_or_host_writes(self):
        result = subprocess.run([
            sys.executable, "-I", "-S", "-B", str(SDK_ROOT / "tools/install.py"),
            "--cli-only", "--host-prefix", str(self.host), "--dry-run", "--format", "json",
        ], check=True, capture_output=True, text=True, cwd=self.root)
        data = json.loads(result.stdout)["data"]
        self.assertEqual(data["host_cli"]["action"], "install")
        self.assertTrue(data["dry_run"])
        self.assertFalse(self.host.exists())
        self.assertEqual(self.registry.read_bytes(), b"must not even read this registry")

    def test_upgrade_reuses_python_and_preserves_other_state(self):
        self._install_old()
        sentinels = [
            self.root / ".bashrc", self.host / "lib/ecos/host/bin/ninja",
            self.host / "toolchains/compiler", self.host / "bin/wlink",
            self.root / "app/.ecos/sdk.json", self.host / "lib/ecos/python/existing.py",
        ]
        for path in sentinels:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"unchanged")
        before = {p: p.read_bytes() for p in sentinels + [self.registry]}
        with patch.object(installer, "_validate_python_dependencies", return_value=True), \
                patch.object(installer, "install_python_dependencies") as pip, \
                patch.object(installer, "install_host_dependencies") as build_tools, \
                patch.object(installer, "detect_shell") as shell:
            preview = self._install("--dry-run")
            self.assertEqual(installer.installed_cli_version(self.host), "3.1.1")
            result = self._install()
        self.assertEqual(preview["host_cli"], result["host_cli"])
        self.assertEqual(result["host_cli"]["action"], "upgrade")
        self.assertEqual(result["python_dependencies"]["installation"]["state"], "reused")
        self.assertEqual(installer.installed_cli_version(self.host), "3.2.0rc1")
        self.assertEqual(before, {p: p.read_bytes() for p in before})
        self.assertFalse(installer.dependencies.default_host_prefix().exists())
        pip.assert_not_called()
        build_tools.assert_not_called()
        shell.assert_not_called()

    def test_missing_dependencies_are_staged_and_failure_preserves_the_old_cli(self):
        self._install_old()
        with patch.object(
            installer, "install_python_dependencies", side_effect=installer.PythonDependencyError("offline"),
        ):
            error = self._install(status=6)
        self.assertEqual(error["code"], "ECOS_PYTHON_DEPENDENCY_INSTALL_FAILED")
        self.assertEqual(installer.installed_cli_version(self.host), "3.1.1")
        with patch.object(
            installer, "install_python_dependencies", side_effect=fake_python_dependency_install,
        ) as pip:
            actual = self._install()
        staged = pip.call_args.args[0]
        self.assertEqual(staged.parent, self.host)
        self.assertFalse(staged.exists())
        self.assertEqual(actual["python_dependencies"]["installation"]["state"], "installed")
        self.assertTrue((self.host / "lib/ecos/python" / installer.PYTHON_DEPENDENCY_MARKER).is_file())

    def test_downgrade_needs_explicit_consent(self):
        self._install_old("3.3.0")
        with patch.object(installer, "_validate_python_dependencies", return_value=True):
            self.assertEqual(self._install()["host_cli"]["action"], "keep")
            self.assertEqual(installer.installed_cli_version(self.host), "3.3.0")
            result = self._install("--allow-cli-downgrade")
            self.assertEqual(result["host_cli"]["action"], "downgrade")
            self.assertEqual(installer.installed_cli_version(self.host), "3.2.0rc1")

    def test_rejects_sdk_options_and_unsafe_destinations_before_writes(self):
        for options in (
            ("--mode", "auto"), ("--prefix", "versions"), ("--registry", "other"),
            ("--shell", "none"), ("--no-activate",), ("--skip-toolchain",),
            ("--force",), ("--registration-name", "other"), ("--cache-dir", "cache"),
        ):
            with self.subTest(options=options):
                error = self._install(*options, status=3)
                self.assertIn(options[0], error["message"])
        project = self.root / "app"
        (project / ".ecos").mkdir(parents=True)
        (project / ".ecos/project.yml").write_bytes(b"must be preserved")
        for host in (self.source / "host", project / "host"):
            self._install(status=3, host=host)
            self.assertFalse(host.exists())
        self.assertFalse(self.host.exists())
