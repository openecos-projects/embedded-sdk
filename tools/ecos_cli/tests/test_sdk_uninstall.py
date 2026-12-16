"""Live uninstall checks with synthetic SDKs and a private user registry."""

import json
import shutil
import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from tools.run_cli_tests import isolate_user  # noqa: E402
from ecos_cli import installer, project  # noqa: E402
from ecos_cli.cli import ExitCode, main  # noqa: E402
from ecos_cli.sdk_registry import SdkRegistry  # noqa: E402
from ecos_cli.sdk_resolver import SdkResolutionError, SdkResolver, write_project_pin  # noqa: E402
from test_project import create_sdk  # noqa: E402
from test_sdk_installer import create_sdk_fixture  # noqa: E402


class UninstallProtectionTest(unittest.TestCase):
    def setUp(self):
        self.root = isolate_user(self)
        self.registry = SdkRegistry()
        self.assertEqual(self.registry.path.parent, self.root)
        self.index = self.root / "sdks.json.projects.json"
        self.release = self.root / "SDKs" / "3.0.0"
        self.dev = create_sdk(self.root / "development")
        source = self.root / "source"
        create_sdk_fixture(source)
        for folder in ("examples", "components", "boards"):
            shutil.copytree(self.dev / folder, source / folder, dirs_exist_ok=True)
        installer.install_sdk_core(source, self.release, host_prefix=self.root / "host")
        self.registry.register(self.release, kind="release", name="stable")
        self.registry.register(self.dev, name="dev", activate=True)
        self.context = SdkResolver().resolve_registered("stable")
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()

    def invoke(self, *arguments, expected=ExitCode.OK):
        output = StringIO()
        with redirect_stdout(output):
            code = main([str(arg) for arg in arguments] + ["--format", "json"])
        self.assertEqual(code, expected, output.getvalue())
        result = json.loads(output.getvalue())
        if code == ExitCode.OK:
            return result["data"]
        self.assertEqual(result["status"], "error")
        return result["diagnostics"][0]["message"]

    def preview(self, *args):
        return self.invoke("sdk", "uninstall", "stable", "--dry-run", *args)

    def test_active_cannot_be_removed_even_with_pin_override(self):
        self.registry.use("stable")
        before = self.registry.path.read_bytes()
        self.assertTrue(self.preview("--allow-pinned")["blocked"])
        error = self.invoke("sdk", "uninstall", "stable", "--allow-pinned", expected=ExitCode.CONFIG)
        self.assertIn("sdk use", error)
        self.assertEqual(before, self.registry.path.read_bytes())
        self.assertFalse(self.index.exists())
        self.assertTrue(self.release.is_dir())

    def test_uninstall_rechecks_current_pin_and_does_not_match_alias_by_version(self):
        self.assertFalse(self.preview()["blocked"])
        self.invoke("sdk", "pin", "stable", "--project", self.workspace)
        before = self.index.read_bytes()
        result = self.preview()
        self.assertEqual(result["pinned_projects"], [str(self.workspace)])
        self.assertTrue(result["blocked"])
        self.assertEqual(before, self.index.read_bytes())
        self.invoke("sdk", "uninstall", "stable", expected=ExitCode.CONFIG)
        self.assertTrue(self.release.exists())
        self.invoke("sdk", "pin", "dev", "--project", self.workspace)
        self.assertFalse(self.preview()["blocked"])
        self.invoke("sdk", "uninstall", "stable")
        self.assertFalse(self.release.exists())
        self.assertEqual(self.registry.active_name(), "dev")

    def test_create_tracks_final_project_and_valid_rollback_pin(self):
        args = ("--sdk", "stable", "project", "create", "hello_world",
                "--board", "l4", "--path", self.workspace)
        self.invoke(*args, "--dry-run")
        self.assertFalse(self.index.exists())
        root = self.invoke(*args)["path"]
        self.assertEqual(json.loads(self.index.read_bytes())["projects"], [root])
        self.assertEqual(self.preview()["pinned_projects"], [root])
        self.index.unlink()  # Simulate a project from before tracking was available.
        self.invoke("project", "migrate", "dev", "--project", root, "--dry-run")
        self.assertFalse(self.index.exists())
        self.invoke("project", "migrate", "dev", "--project", root)
        result = self.preview()
        self.assertEqual(result["pinned_projects"], [])
        self.assertEqual(result["rollback_projects"], [root])
        self.invoke("sdk", "uninstall", "stable", expected=ExitCode.CONFIG)
        self.invoke("project", "migrate", "--rollback", "--project", root)
        self.assertEqual(self.preview()["pinned_projects"], [root])

    def test_moved_project_checks_cwd_and_explicit_paths_without_index_writes(self):
        write_project_pin(self.workspace, self.context)
        moved = self.root / "moved"
        self.workspace.rename(moved)
        nested = moved / "nested"
        nested.mkdir()
        before = self.index.read_bytes()
        self.assertFalse(self.preview()["blocked"])
        with patch.object(Path, "cwd", return_value=nested):
            self.assertEqual(self.preview()["pinned_projects"], [str(moved)])
        self.assertTrue(self.preview("--project", nested, "--project", moved)["blocked"])
        self.invoke("sdk", "uninstall", "stable", "--project", moved, expected=ExitCode.CONFIG)
        self.assertEqual(before, self.index.read_bytes())

    def test_pin_override_preserves_integrity_guard_and_does_not_delete_project(self):
        write_project_pin(self.workspace, self.context)
        pin = self.workspace / ".ecos/sdk.json"
        original = pin.read_bytes()
        self.assertFalse(self.preview("--allow-pinned")["blocked"])
        marker = self.release / installer.INSTALL_MARKER
        record = marker.read_bytes()
        marker.write_bytes(b"{}")
        self.invoke("sdk", "uninstall", "stable", "--allow-pinned", expected=ExitCode.CONFIG)
        self.assertTrue(self.release.exists())
        marker.write_bytes(record)
        self.invoke("sdk", "uninstall", "stable", "--allow-pinned")
        self.assertEqual(pin.read_bytes(), original)

    def test_unknown_or_invalid_index_is_not_ignored_or_rewritten(self):
        write_project_pin(self.workspace, self.context)
        pin = self.workspace / ".ecos/sdk.json"
        pin.write_bytes(b"invalid")
        self.assertEqual(self.preview()["unverified_projects"], [str(self.workspace)])
        self.invoke("sdk", "uninstall", "stable", expected=ExitCode.CONFIG)
        self.index.write_bytes(b"invalid")
        self.invoke("sdk", "uninstall", "stable", "--allow-pinned", expected=ExitCode.CONFIG)
        self.invoke("sdk", "pin", "stable", "--project", self.workspace, expected=ExitCode.CONFIG)
        self.assertEqual(self.index.read_bytes(), b"invalid")
        self.assertEqual(pin.read_bytes(), b"invalid")

    def test_pin_or_create_failure_rolls_back_project_index(self):
        replace = Path.replace

        def fail_publish(source, target):
            if Path(target).name in ("sdk.json", "hello_world"):
                raise OSError("failed to publish")
            return replace(source, target)

        with patch.object(Path, "replace", fail_publish):
            with self.assertRaisesRegex(SdkResolutionError, "failed to publish"):
                write_project_pin(self.workspace, self.context)
            self.assertFalse(self.index.exists())
            with self.assertRaisesRegex(project.ProjectWriteError, "failed to publish"):
                project.create_project(self.context, "hello_world", board="l4", parent=self.workspace)
        self.assertFalse(self.index.exists())
        self.assertFalse((self.workspace / "hello_world").exists())

    def test_interrupted_uninstall_restores_staged_release(self):
        state = self.registry.path.read_bytes()
        with patch.object(self.registry, "_write", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                installer.uninstall_sdk_release(self.registry, "stable")
        self.assertTrue(self.release.is_dir())
        self.assertEqual(self.registry.path.read_bytes(), state)
        self.assertFalse(self.preview()["blocked"])

    def test_corrupt_marker_and_unknown_project_fail_without_removing_files(self):
        self.invoke(
            "sdk", "uninstall", "stable", "--project", self.workspace, expected=ExitCode.CONFIG
        )
        (self.release / installer.INSTALL_MARKER).write_bytes(b"\xff")
        self.invoke("sdk", "uninstall", "stable", "--allow-pinned", expected=ExitCode.CONFIG)
        self.assertTrue(self.release.is_dir())

    def test_removed_registration_cannot_gain_a_new_pin(self):
        self.registry.unregister("stable")
        with self.assertRaisesRegex(SdkResolutionError, "registration changed"):
            write_project_pin(self.workspace, self.context)
        self.assertFalse(self.index.exists())
        self.assertFalse((self.workspace / ".ecos").exists())

    def test_list_and_doctor_share_read_only_status_and_repair_suggestions(self):
        self.dev.rename(self.root / "moved")
        state = self.registry.path.read_bytes()
        listing = self.invoke("sdk", "list")
        report = self.invoke("sdk", "doctor")
        self.assertEqual(listing["entries"], report["entries"])
        self.assertFalse(report["valid"])
        dev, stable = listing["entries"]
        self.assertEqual(dev["state"], "invalid")
        self.assertTrue(dev["active"])
        self.assertIn("--name dev", dev["suggestion"])
        self.assertTrue(dev["error"])
        self.assertEqual(stable["kind"], "release")
        self.assertEqual(stable["state"], "valid")
        self.assertIsNone(stable["suggestion"])
        self.assertIn("digest", stable)
        self.assertEqual(state, self.registry.path.read_bytes())
        self.assertFalse(self.index.exists())
