"""Read-only version inventory and parity with uninstall checks."""

import json
import shutil
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from tools.run_cli_tests import isolate_user  # noqa: E402
from ecos_cli import installer, project_index, sdk_inventory  # noqa: E402
from ecos_cli.cli import ExitCode, main  # noqa: E402
from ecos_cli.sdk_registry import SdkRegistry  # noqa: E402
from test_project import create_sdk  # noqa: E402
from test_sdk_installer import create_sdk_fixture  # noqa: E402


class InventoryTest(unittest.TestCase):
    def setUp(self):
        self.root = isolate_user(self)
        self.registry = SdkRegistry()
        self.index = self.root / "sdks.json.projects.json"
        self.dev = create_sdk(self.root / "checkout")
        source = self.root / "source"
        create_sdk_fixture(source)
        for folder in ("examples", "components", "boards"):
            shutil.copytree(self.dev / folder, source / folder, dirs_exist_ok=True)
        self.release = self.root / "SDKs/3.0.0"
        installer.install_sdk_core(source, self.release, host_prefix=self.root / "host")
        self.registry.register(self.release, kind="release", name="stable")
        self.registry.register(self.dev, name="dev", activate=True)

    def invoke(self, *args, expected=ExitCode.OK):
        text = StringIO()
        with redirect_stdout(text):
            result = main([*map(str, args), "--format", "json"])
        self.assertEqual(result, expected, text.getvalue())
        return json.loads(text.getvalue())["data"]

    def details(self, *args):
        data = self.invoke("sdk", "list", "--details", *args)
        return {entry["name"]: entry for entry in data["entries"]}

    def test_size_is_logical_payload_and_marker_only_and_query_is_read_only(self):
        def snapshot():
            return {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

        before = snapshot()
        expected = sum(len(raw) for path, raw in before.items() if self.release in path.parents)
        with patch.object(sdk_inventory, "measure_tree", wraps=sdk_inventory.measure_tree) as walk:
            ordinary = self.invoke("sdk", "list")
            self.assertNotIn("size_bytes", ordinary["entries"][0])
            walk.assert_not_called()
            info = self.details()
            walk.assert_called_once_with(self.release)
        self.assertEqual(info["stable"]["size_bytes"], expected)
        self.assertFalse(info["stable"]["blocked"])
        self.assertIsNone(info["dev"]["size_bytes"])
        self.assertTrue(info["dev"]["blocked"])
        self.assertEqual(snapshot(), before)
        self.assertFalse(self.index.exists())
        output = StringIO()
        with redirect_stderr(output):
            self.assertEqual(main(["sdk", "list", "--details"]), ExitCode.OK)
        self.assertIn("Uninstall: eligible", output.getvalue())
        self.assertIn("Uninstall: blocked", output.getvalue())

    def test_migration_reports_pin_and_rollback_from_a_single_project_scan(self):
        result = self.invoke("--sdk", "stable", "project", "create", "hello_world",
                             "--board", "l4", "--path", self.root)
        project = result["path"]
        self.invoke("project", "migrate", "dev", "--project", project)
        before = self.index.read_bytes()
        count_loads = patch.object(project_index, "_load", wraps=project_index._load)
        count_reads = patch.object(project_index, "read_project_pin", wraps=project_index.read_project_pin)
        with count_loads as load, count_reads as read:
            data = self.details("--project", project, "--project", project)
            load.assert_called_once_with(self.index)
            read.assert_called_once_with(Path(project) / ".ecos/sdk.json")
        self.assertEqual(data["dev"]["pinned_projects"], [project])
        self.assertEqual(data["stable"]["rollback_projects"], [project])
        preview = self.invoke("sdk", "uninstall", "stable", "--dry-run")
        for key in ("blocked", "blockers", "pinned_projects", "rollback_projects", "unverified_projects"):
            self.assertEqual(data["stable"][key], preview[key])
        self.assertEqual(self.index.read_bytes(), before)
        self.invoke("project", "migrate", "--rollback", "--project", project)
        self.assertEqual(self.details()["stable"]["pinned_projects"], [project])

    def test_explicit_paths_are_checked_and_unreadable_projects_block_removal(self):
        work = self.root / "work"
        work.mkdir()
        self.invoke("sdk", "pin", "stable", "--project", work)
        moved = self.root / "moved"
        work.rename(moved)
        self.assertFalse(self.details()["stable"]["blocked"])
        self.invoke("sdk", "list", "--project", moved, expected=ExitCode.USAGE)
        info = self.details("--project", moved)
        self.assertEqual(info["stable"]["pinned_projects"], [str(moved)])
        self.assertTrue(info["stable"]["blocked"])
        (moved / ".ecos/sdk.json").write_bytes(b"bad")
        for entry in self.details("--project", moved).values():
            self.assertTrue(entry["blocked"])
            self.assertEqual(entry["unverified_projects"], [str(moved)])

    def test_stale_registration_and_modified_release_stay_visible(self):
        self.dev.rename(self.root / "elsewhere")
        info = self.details()
        self.assertEqual(info["dev"]["state"], "invalid")
        self.assertTrue(info["dev"]["blocked"])
        self.assertFalse(info["stable"]["blocked"])
        self.assertGreater(info["stable"]["size_bytes"], 0)
        (self.release / "LICENSE").write_bytes(b"modified")
        changed = self.details()["stable"]
        self.assertTrue(changed["blocked"])
        self.assertIsNone(changed["size_bytes"])
        self.assertIn("content has changed", " ".join(changed["blockers"]))

    def test_active_and_duplicate_registration_cannot_be_uninstalled(self):
        self.registry.use("stable")
        info = self.details()["stable"]
        self.assertTrue(info["blocked"])
        self.assertIn("sdk use", " ".join(info["blockers"]))
        self.registry.use("dev")
        self.registry.register(self.release, kind="release", name="alias")
        with patch.object(sdk_inventory, "measure_tree") as walk:
            data = self.details()
            walk.assert_not_called()
        for name in ("stable", "alias"):
            self.assertTrue(data[name]["blocked"])
            self.assertIn("also registered", " ".join(data[name]["blockers"]))

    def test_internal_link_keeps_digest_and_never_counts_the_target_twice(self):
        source = self.root / "source"
        self.registry.unregister("stable")
        try:
            (source / "docs/link").symlink_to("../LICENSE")
        except OSError as exc:
            self.skipTest(f"links unavailable: {exc}")
        second = self.root / "alternate/3.0.0"
        installer.install_sdk_core(source, second, host_prefix=self.root / "host")
        self.registry.register(second, kind="release", name="linked")
        info = self.details()["linked"]
        expected = sum(p.stat().st_size for p in second.rglob("*")
                       if not p.is_symlink() and p.is_file())
        self.assertEqual(info["size_bytes"], expected)
        self.assertFalse(info["blocked"])
        self.assertFalse(self.invoke("sdk", "uninstall", "linked", "--dry-run")["blocked"])

    def test_escaping_link_never_counts_external_files(self):
        link = self.release / "external"
        try:
            link.symlink_to(self.dev, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"links unavailable: {exc}")
        stable = self.details()["stable"]
        self.assertIsNone(stable["size_bytes"])
        self.assertTrue(stable["blocked"])
        self.assertIn("escaping symlink", " ".join(stable["blockers"]))


if __name__ == "__main__":
    unittest.main()
