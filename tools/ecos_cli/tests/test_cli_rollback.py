"""Exercise one-step host CLI rollback without touching the user's installation."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SOURCE))
sys.path.insert(0, str(SOURCE.parents[2]))

from ecos_cli import cli_rollback, host_cli, installer  # noqa: E402
from test_sdk_installer import create_sdk_fixture, fake_python_dependency_install  # noqa: E402
from tools.run_cli_tests import isolate_user  # noqa: E402


class CliRollbackTest(unittest.TestCase):
    def setUp(self):
        self.root = isolate_user(self)
        self.host = self.root / "host"
        self.backup = self.host / host_cli.ROLLBACK
        self.registry = self.root / "sdks.json"
        self.registry.write_bytes(b"do not consult or change this registry")
        self.old = self.source("3.1.1")
        self.new = self.source("3.2.0rc1")
        installer.install_host_cli(self.old, self.host)

    def source(self, version):
        sdk = self.root / version
        create_sdk_fixture(sdk)
        (sdk / "tools/ecos_cli/src/ecos_cli/__init__.py").write_text(
            f'__version__ = "{version}"\n__schema_version__ = "1.0"\n', encoding="utf-8"
        )
        return sdk

    def snapshot(self):
        return {
            path.relative_to(self.host): path.read_bytes()
            for path in self.host.rglob("*") if path.is_file()
        }

    def test_preview_refresh_and_one_shot_rollback(self):
        extra = self.host / "lib/ecos/cli/user.txt"
        extra.write_bytes(b"unrelated")
        self.assertFalse(cli_rollback.available(self.host))
        original = self.snapshot()
        installer.install_host_cli(self.new, self.host)
        self.assertTrue(cli_rollback.available(self.host))
        installer.install_host_cli(self.new, self.host)
        upgraded = self.snapshot()
        plan = cli_rollback.rollback(self.host, dry_run=True)
        self.assertFalse(plan["changed"])
        self.assertEqual((plan["current_version"], plan["version"]), ("3.2.0rc1", "3.1.1"))
        self.assertEqual(self.snapshot(), upgraded)
        result = cli_rollback.rollback(self.host, dry_run=False)
        self.assertTrue(result["changed"])
        self.assertEqual(self.snapshot(), original)
        self.assertEqual(self.registry.read_bytes(), b"do not consult or change this registry")
        self.assertFalse(cli_rollback.available(self.host))
        with self.assertRaises(installer.InstallerError):
            cli_rollback.rollback(self.host, dry_run=False)

    def test_only_successful_upgrade_replaces_previous_backup(self):
        installer.install_host_cli(self.new, self.host)
        upgraded = self.snapshot()
        third = self.source("3.2.0")
        plan = installer.plan_host_cli(third, self.host)
        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            with installer._publish_cli(third, self.host, plan):
                raise RuntimeError("interrupted")
        self.assertEqual(self.snapshot(), upgraded)
        installer.install_host_cli(third, self.host)
        self.assertEqual(cli_rollback.rollback(self.host, dry_run=False)["version"], "3.2.0rc1")
        self.assertFalse(self.backup.exists())

    def test_private_dependencies_and_originally_missing_files_are_reversible(self):
        (self.host / "bin/ecos.cmd").unlink()
        private = self.host / installer.PYTHON_DEPENDENCY_RELATIVE_ROOT
        private.mkdir(parents=True)
        (private / "previous.py").write_bytes(b"# original")
        original = self.snapshot()
        plan = installer.plan_host_cli(self.new, self.host)
        with patch.object(installer, "install_python_dependencies", fake_python_dependency_install):
            with installer._publish_cli(self.new, self.host, plan, install_python=True):
                self.assertFalse((private / "previous.py").exists())
        cli_rollback.rollback(self.host, dry_run=False)
        self.assertEqual(self.snapshot(), original)

    def test_failed_verification_or_busy_lock_keeps_both_versions(self):
        installer.install_host_cli(self.new, self.host)
        upgraded = self.snapshot()
        with host_cli.installation_lock(self.host), self.assertRaisesRegex(
            installer.InstallerError, "already in progress"
        ):
            cli_rollback.rollback(self.host, dry_run=False)
        with patch("ecos_cli.cli_health.verify", side_effect=installer.InstallerError("unhealthy")):
            with self.assertRaisesRegex(installer.InstallerError, "unhealthy"):
                cli_rollback.rollback(self.host, dry_run=False)
        self.assertEqual(self.snapshot(), upgraded)
        self.assertTrue(cli_rollback.available(self.host))

    def test_commit_failure_restores_both_versions(self):
        installer.install_host_cli(self.new, self.host)
        upgraded = self.snapshot()
        replace = Path.replace

        def fail_commit(source, destination):
            if source == self.host / host_cli._PENDING and destination.parent.name.startswith(
                ".ecos-cli-revert-"
            ):
                # A transient commit error still permits restoring the transaction.
                if self.backup.exists():
                    return replace(source, destination)
                raise OSError("commit interrupted")
            return replace(source, destination)

        with patch.object(Path, "replace", fail_commit), self.assertRaisesRegex(
            OSError, "commit interrupted"
        ):
            cli_rollback.rollback(self.host, dry_run=False)
        self.assertEqual(self.snapshot(), upgraded)

    def test_interrupted_rollback_can_recover_the_upgrade_and_its_backup(self):
        installer.install_host_cli(self.new, self.host)
        upgraded = self.snapshot()
        code = """
import os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from ecos_cli import cli_health, cli_rollback
host = Path(sys.argv[2])
assert host == Path(os.environ["ECOS_HOST_PREFIX"]) == Path.home() / "host"
cli_health.verify = lambda *args: os._exit(72)
cli_rollback.rollback(host, dry_run=False)
"""
        p = subprocess.run(
            [sys.executable, "-I", "-B", "-c", code, str(SOURCE), str(self.host)],
            capture_output=True, text=True, cwd=self.root, timeout=30,
        )
        self.assertEqual(p.returncode, 72, p.stderr)
        self.assertFalse(cli_rollback.available(self.host))
        with self.assertRaisesRegex(installer.InstallerError, "interrupted"):
            cli_rollback.rollback(self.host, dry_run=True)
        with host_cli.installation_lock(self.host):
            host_cli.recover(self.host, installer._cli_paths())
        # A crash may leave a temporary staging directory. Compare managed files.
        current = self.snapshot()
        self.assertEqual({path: current[path] for path in upgraded}, upgraded)
        self.assertTrue(cli_rollback.rollback(self.host, dry_run=False)["changed"])

    def test_tampered_backup_journal_or_active_files_stop_before_swap(self):
        installer.install_host_cli(self.new, self.host)
        for path in (self.backup / "journal", self.backup / "0/cli.py", self.host / "bin/ecos"):
            original = path.read_bytes()
            path.write_bytes(b"changed")
            before = self.snapshot()
            self.assertFalse(cli_rollback.available(self.host))
            for preview in (True, False):
                with self.assertRaises(installer.InstallerError):
                    cli_rollback.rollback(self.host, dry_run=preview)
            self.assertEqual(before, self.snapshot())
            path.write_bytes(original)
        # Even a correctly digested record cannot supply an extra destination.
        _, record = (self.backup / "journal").read_bytes().split(b"\n")
        entries = json.loads(record)[2]
        entries["../sdks.json"] = entries["bin/ecos"]
        (self.backup / "journal").unlink()
        host_cli._write_record(self.backup, self.host, entries, snapshot=True)
        with self.assertRaises(installer.InstallerError):
            cli_rollback.rollback(self.host, dry_run=False)
        self.assertEqual(self.registry.read_bytes(), b"do not consult or change this registry")

    def test_unmanaged_backup_path_is_never_replaced(self):
        self.backup.mkdir()
        (self.backup / "personal.txt").write_bytes(b"keep")
        before = self.snapshot()
        with self.assertRaises(installer.InstallerError):
            installer.install_host_cli(self.new, self.host)
        self.assertEqual(self.snapshot(), before)

    def test_hard_link_to_backup_is_rejected(self):
        installer.install_host_cli(self.new, self.host)
        try:
            os.link(self.backup / "0/cli.py", self.root / "outside.py")
        except OSError as exc:
            self.skipTest(f"cannot make hard link: {exc}")
        before = self.snapshot()
        with self.assertRaisesRegex(installer.InstallerError, "unsafe"):
            cli_rollback.rollback(self.host, dry_run=False)
        self.assertEqual(before, self.snapshot())


if __name__ == "__main__":
    unittest.main()
