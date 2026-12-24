"""Interrupt a disposable CLI publisher outside the test runner process."""

import errno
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

from ecos_cli import host_cli, installer  # noqa: E402
from test_sdk_installer import create_sdk_fixture  # noqa: E402
from tools.run_cli_tests import isolate_user  # noqa: E402


_INTERRUPT = """
import os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from ecos_cli import installer

source, host = Path(sys.argv[2]), Path(sys.argv[3])
assert host == Path(os.environ["ECOS_HOST_PREFIX"]) == Path.home() / "host"
point = sys.argv[4]
rename = Path.replace

def interrupt(path, destination):
    result = rename(path, destination)
    if point == "launcher" and path == host / "bin/ecos":
        os._exit(71)
    return result

Path.replace = interrupt
def fake_python(stage, **kwargs):
    assert host == stage.parent
    root = stage / installer.PYTHON_DEPENDENCY_RELATIVE_ROOT
    root.mkdir(parents=True)
    (root / "private.py").write_bytes(b"new")
    return {}

installer.install_python_dependencies = fake_python
plan = installer.plan_host_cli(source, host)
with installer._publish_cli(source, host, plan, install_python=point == "python", force=True):
    if point in ("published", "python"):
        os._exit(71)
"""


class HostRecoveryTest(unittest.TestCase):
    def setUp(self):
        self.root = isolate_user(self)
        self.host = self.root / "host"
        self.old = self.root / "previous"
        self.new = self.root / "incoming"
        self.pending = self.host / host_cli._PENDING
        for source, version in ((self.old, "3.1.1"), (self.new, "3.2.0rc1")):
            create_sdk_fixture(source)
            (source / "tools/ecos_cli/src/ecos_cli/__init__.py").write_text(
                f'__version__ = "{version}"\n__schema_version__ = "1.0"\n',
                encoding="utf-8",
            )

    def interrupt(self, point="launcher"):
        process = subprocess.run(
            [sys.executable, "-I", "-B", "-c", _INTERRUPT, str(SOURCE),
             str(self.new), str(self.host), point],
            cwd=self.root, timeout=30, capture_output=True, text=True,
        )
        self.assertEqual(process.returncode, 71, process.stderr)
        self.assertTrue(self.pending.is_dir())

    def snapshot(self):
        return {
            p.relative_to(self.host): p.read_bytes()
            for p in self.host.rglob("*") if p.is_file()
        }

    def test_process_exit_during_swap_preserves_previous_version_for_preview(self):
        installer.install_host_cli(self.old, self.host)
        launcher = self.host / "bin/ecos"
        original = launcher.read_bytes()
        self.interrupt()
        self.assertFalse(launcher.exists())
        partial = self.snapshot()
        plan = installer.plan_host_cli(self.new, self.host, no_activate=True)
        self.assertTrue(plan["recovery_pending"])
        self.assertEqual(plan["installed_version"], "3.1.1")
        self.assertEqual(plan["action"], "keep")
        self.assertEqual(self.snapshot(), partial)
        with installer._publish_cli(self.new, self.host, plan, no_activate=True):
            self.assertEqual(installer.installed_cli_version(self.host), "3.1.1")
            self.assertEqual(launcher.read_bytes(), original)
        self.assertFalse(self.pending.exists())
        self.assertEqual(installer.install_host_cli(self.new, self.host)["action"], "upgrade")

    def test_cli_only_preview_and_recovery_include_private_dependencies(self):
        installer.install_host_cli(self.old, self.host)
        dep = self.host / installer.PYTHON_DEPENDENCY_RELATIVE_ROOT / "private.py"
        dep.parent.mkdir(parents=True)
        dep.write_bytes(b"old")
        self.interrupt("python")
        self.assertEqual(dep.read_bytes(), b"new")
        script = SOURCE.parents[1] / "install.py"
        result = subprocess.run(
            [sys.executable, "-I", "-S", "-B", str(script), "--cli-only", "--host-prefix",
             str(self.host), "--dry-run", "--format", "json"],
            cwd=self.root, check=True, timeout=30, capture_output=True, text=True,
        )
        self.assertTrue(json.loads(result.stdout)["data"]["host_cli"]["recovery_pending"])
        self.assertTrue(self.pending.exists())
        self.assertEqual(dep.read_bytes(), b"new")
        installer.install_host_cli(self.new, self.host)
        self.assertEqual(dep.read_bytes(), b"old")
        self.assertFalse(self.pending.exists())

    def test_normal_launch_between_publication_and_recovery(self):
        installer.install_host_cli(self.old, self.host)
        self.interrupt("published")
        self.assertTrue(installer.plan_host_cli(self.new, self.host)["recovery_pending"])
        # -I ignores the test runner's PYTHONDONTWRITEBYTECODE. A normal
        # invocation must not change anything covered by the recovery digest.
        before = self.snapshot()
        result = subprocess.run(
            [sys.executable, "-I", str(self.host / "bin/ecos"), "--version"],
            cwd=self.root, timeout=30, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(any((self.host / host_cli.PACKAGE).rglob("*.pyc")))
        self.assertEqual(before, self.snapshot())
        self.assertEqual(installer.install_host_cli(self.new, self.host)["action"], "upgrade")
        self.assertFalse(self.pending.exists())

    def test_disrupted_first_install_can_be_retried(self):
        self.interrupt("published")
        plan = installer.install_host_cli(self.new, self.host)
        self.assertEqual(plan["action"], "install")
        self.assertFalse(self.pending.exists())
        self.assertEqual(installer.installed_cli_version(self.host), "3.2.0rc1")

    def test_failed_rollback_remains_retryable(self):
        installer.install_host_cli(self.old, self.host)
        self.interrupt()
        rename = Path.replace

        def disk_full(path, destination):
            if path.parent == self.pending and destination == self.host / host_cli.PACKAGE:
                raise OSError(errno.ENOSPC, "no space")
            return rename(path, destination)

        with patch.object(Path, "replace", disk_full), self.assertRaises(OSError):
            installer.install_host_cli(self.new, self.host)
        self.assertTrue(self.pending.is_dir())
        installer.install_host_cli(self.new, self.host)
        self.assertEqual(installer.installed_cli_version(self.host), "3.2.0rc1")

    def test_disk_full_before_swap_and_busy_lock_preserve_old_cli(self):
        installer.install_host_cli(self.old, self.host)
        before = self.snapshot()
        with patch.object(os, "fsync", side_effect=OSError(errno.ENOSPC, "no space")):
            with self.assertRaises(OSError):
                installer.install_host_cli(self.new, self.host)
        with host_cli.installation_lock(self.host):
            for _ in range(2):
                with self.assertRaisesRegex(installer.InstallerError, "already in progress"):
                    installer.install_host_cli(self.new, self.host)
        self.assertEqual(self.snapshot(), before)

    def test_foreign_record_or_changed_files_stop_recovery_before_writes(self):
        installer.install_host_cli(self.old, self.host)
        self.interrupt()
        for path in (
            self.pending / "journal",
            self.pending / "0/cli.py",
            self.host / host_cli.PACKAGE / "cli.py",
        ):
            data = path.read_bytes()
            path.write_bytes(b"manual changes")
            before = self.snapshot()
            with self.assertRaises(installer.InstallerError):
                installer.install_host_cli(self.new, self.host)
            self.assertEqual(self.snapshot(), before)
            path.write_bytes(data)

    def test_linked_recovery_directory_is_not_accepted(self):
        installer.install_host_cli(self.old, self.host)
        outside = self.root / "unmanaged"
        outside.mkdir()
        try:
            self.pending.symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("symlinks unavailable")
        with self.assertRaises(installer.InstallerError):
            installer.install_host_cli(self.new, self.host)
        self.assertEqual(list(outside.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
