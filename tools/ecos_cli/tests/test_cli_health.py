"""Exercise the installed launcher before committing a host update."""

import json
import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / "src"
sys.path[:0] = [str(SOURCE), str(SOURCE.parents[2])]

from ecos_cli import cli_health, host_cli, installer  # noqa: E402
from test_sdk_installer import create_sdk_fixture, fake_python_dependency_install  # noqa: E402
from tools.run_cli_tests import isolate_user  # noqa: E402


class CliHealthTest(unittest.TestCase):
    def setUp(self):
        self.root = isolate_user(self)
        self.host = self.root / "managed cli"
        old, self.source = self.root / "old", self.root / "next"
        create_sdk_fixture(old)
        create_sdk_fixture(self.source, "3.2.0")
        self.package = self.source / "tools/ecos_cli/src/ecos_cli"
        (self.package / "__init__.py").write_text(
            '__version__ = "3.2.0"\n__schema_version__ = "1.0"\n', encoding="utf-8",
        )
        installer.install_host_cli(old, self.host)

    def snapshot(self):
        return {
            p.relative_to(self.host): p.read_bytes()
            for p in self.host.rglob("*") if p.is_file()
        }

    def test_failed_launcher_rolls_back_before_caller_can_register(self):
        before = self.snapshot()
        for code in ('raise RuntimeError("broken import")', 'def main(): print("ecos 3.1.1")'):
            with self.subTest(code=code):
                (self.package / "cli.py").write_text(code, encoding="utf-8")
                plan = installer.plan_host_cli(self.source, self.host)
                with self.assertRaisesRegex(host_cli.InstallerError, "--cli-only"):
                    with installer._publish_cli(self.source, self.host, plan):
                        self.fail("caller observed an unhealthy CLI")
                self.assertEqual(self.snapshot(), before)

    def test_cli_only_restores_previous_private_dependencies_on_failed_launch(self):
        previous = self.host / installer.PYTHON_DEPENDENCY_RELATIVE_ROOT
        previous.mkdir(parents=True)
        (previous / "user.py").write_bytes(b"original")
        before = self.snapshot()
        (self.package / "cli.py").write_text("def main(): return 1\n", encoding="utf-8")
        output = StringIO()
        with patch.object(
            installer, "install_python_dependencies", side_effect=fake_python_dependency_install,
        ), redirect_stdout(output):
            result = installer.main([
                "--cli-only", "--host-prefix", str(self.host), "--format", "json",
            ], sdk_root=self.source)
        self.assertEqual(result, 3, output.getvalue())
        self.assertIn("launcher", json.loads(output.getvalue())["diagnostics"][0]["message"])
        self.assertEqual(self.snapshot(), before)

    def test_incompatible_self_update_requires_new_bundle_before_publication(self):
        before = self.snapshot()
        for module, code in (
            ("installer.py", "INSTALLED_ECOS_LAUNCHER = 'changed'"),
            ("dependencies.py", "PYTHON_DEPENDENCIES = ('new==1',)"),
            ("dependencies.py", "PYTHON_DEPENDENCIES = compute()"),
        ):
            with self.subTest(module=module, code=code):
                path = self.package / module
                path.write_text(code, encoding="utf-8")
                with patch.object(host_cli, "publish") as publish:
                    with self.assertRaisesRegex(host_cli.InstallerError, "tools/install.py --cli-only"):
                        installer.install_host_cli(self.source, self.host)
                    publish.assert_not_called()
                self.assertEqual(self.snapshot(), before)
                path.unlink()

    def test_private_dependency_marker_alone_is_insufficient(self):
        (self.package / "dependencies.py").write_text(
            f"PYTHON_DEPENDENCIES = {installer.PYTHON_DEPENDENCIES!r}\n", encoding="utf-8",
        )
        deps = self.host / installer.PYTHON_DEPENDENCY_RELATIVE_ROOT
        deps.mkdir(parents=True)
        (deps / installer.PYTHON_DEPENDENCY_MARKER).write_text(
            json.dumps(installer._python_dependency_identity()), encoding="utf-8",
        )
        before = self.snapshot()
        with self.assertRaisesRegex(host_cli.InstallerError, "private Python dependencies"):
            installer.install_host_cli(self.source, self.host)
        self.assertEqual(self.snapshot(), before)

    def test_probe_uses_actual_launcher_and_writes_no_bytecode(self):
        installer.install_host_cli(self.source, self.host)
        before = self.snapshot()
        cli_health.verify(self.host, "3.2.0")
        self.assertEqual(self.snapshot(), before)
        (self.host / "bin/ecos").write_text('print("ecos 3.0.0")\n', encoding="utf-8")
        with self.assertRaisesRegex(host_cli.InstallerError, "launcher"):
            cli_health.verify(self.host, "3.2.0")


if __name__ == "__main__":
    unittest.main()
