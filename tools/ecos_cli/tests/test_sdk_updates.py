"""SDK updates do not require network access in the regression suite."""

import hashlib
import json
import sys
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parents[3]))
sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from ecos_cli import dependencies, installer, release_source, sdk_updates  # noqa: E402
from ecos_cli.cli import ExitCode, main  # noqa: E402
from ecos_cli.sdk_registry import SdkRegistry, SdkRegistryError  # noqa: E402
from test_sdk_installer import create_sdk_fixture  # noqa: E402
from tools.run_cli_tests import isolate_user  # noqa: E402


class SdkUpdateTest(unittest.TestCase):
    def setUp(self):
        self.root = isolate_user(self)
        self.base = self.root / "SDKs"
        self.host = self.root / "host"
        self.registry = self.root / "sdks.json"
        default_host = patch.object(dependencies, "default_host_prefix", return_value=self.host)
        default_host.start()
        self.addCleanup(default_host.stop)
        # Test fixtures can only be deployed to this test's own temporary directory.
        original_install = installer.install_host_cli

        def isolated_install(source, host, **kwargs):
            self.assertEqual(host.resolve(), self.root / "host")
            self.assertTrue(source.resolve().is_relative_to(self.root))
            return original_install(source, host, **kwargs)

        guard = patch.object(installer, "install_host_cli", side_effect=isolated_install)
        guard.start()
        self.addCleanup(guard.stop)
        self.sources = {}
        for version in ("3.0.0", "3.1.1"):
            source = self.root / f"ecos-embedded-sdk-{version}"
            create_sdk_fixture(source, version)
            init = source / "tools/ecos_cli/src/ecos_cli/__init__.py"
            init.write_text(
                f'__version__ = "{version}"\n__schema_version__ = "1.0"\n', encoding="utf-8"
            )
            self.sources[version] = source
        catalog = patch.object(release_source, "available_releases", return_value=[
            {"version": v, "tag": f"v{v}", "prerelease": False}
            for v in ("3.1.1", "3.0.0")
        ])
        self.catalog = catalog.start()
        self.addCleanup(catalog.stop)
        download = patch.object(
            release_source, "unpack_release",
            side_effect=lambda item, directory: self.sources[item["version"]],
        )
        self.download = download.start()
        self.addCleanup(download.stop)

    def invoke(self, *args, status=ExitCode.OK):
        output = StringIO()
        with redirect_stdout(output), redirect_stderr(StringIO()):
            result = main([str(a) for a in args] + ["--format", "json"])
        payload = json.loads(output.getvalue())
        self.assertEqual(result, status, payload)
        self.assertEqual(payload["command"], ".".join(args[:2]))
        self.assertEqual(payload["status"], "ok" if status == ExitCode.OK else "error")
        return payload["data"] if status == ExitCode.OK else payload["diagnostics"][0]

    def managed(self, version="3.0.0"):
        installer.install_host_cli(self.sources[version], self.host)
        return patch.object(
            sdk_updates, "__file__", str(self.host / "lib/ecos/cli/ecos_cli/sdk_updates.py")
        )

    def test_joint_update_downloads_once_and_rollback_is_cli_only(self):
        self.invoke("sdk", "install", "3.0.0", "--prefix", self.base)
        self.download.reset_mock()
        with self.managed(), patch.object(
            release_source, "cli_metadata", return_value=("3.1.1", "1.0")
        ):
            plan = self.invoke("sdk", "update", "--with-cli", "--dry-run")
            self.assertEqual(plan["cli"]["action"], "upgrade")
            self.assertEqual(plan["cli"]["compatibility"], "identity-checked")
            self.assertFalse(plan["cli"]["rollback_available"])
            self.assertFalse(plan["cli"]["changed"])
            self.download.assert_not_called()
            result = self.invoke("sdk", "update", "--with-cli")
            self.assertEqual(result["active"], "3.1.1")
            self.assertTrue(result["cli"]["changed"])
            self.download.assert_called_once()
            self.assertEqual(installer.installed_cli_version(self.host), "3.1.1")
            registry = self.registry.read_bytes()
            self.catalog.reset_mock()
            self.catalog.side_effect = AssertionError("rollback must be local")
            preview = self.invoke("self", "update", "--rollback", "--dry-run")
            self.assertEqual(preview["version"], "3.0.0")
            self.assertFalse(preview["changed"])
            self.assertEqual(installer.installed_cli_version(self.host), "3.1.1")
            self.assertTrue(self.invoke("self", "update", "--rollback")["changed"])
            self.assertEqual(installer.installed_cli_version(self.host), "3.0.0")
            self.assertEqual(self.registry.read_bytes(), registry)
            self.invoke("self", "update", "--rollback", status=ExitCode.CONFIG)
            self.catalog.assert_not_called()

    def test_failed_launcher_check_leaves_no_new_sdk_or_cli(self):
        self.invoke("sdk", "install", "3.0.0", "--prefix", self.base)
        before = self.registry.read_bytes()
        with self.managed():
            entry = self.sources["3.1.1"] / "tools/ecos_cli/src/ecos_cli/cli.py"
            entry.write_text("def main(): return 4\n", encoding="utf-8")
            error = self.invoke("sdk", "update", "--with-cli", status=ExitCode.CONFIG)
            self.assertIn("--cli-only", error["message"])
        self.assertEqual(installer.installed_cli_version(self.host), "3.0.0")
        self.assertEqual(self.registry.read_bytes(), before)
        self.assertFalse((self.base / "3.1.1").exists())

    def test_joint_update_rolls_back_both_when_registry_commit_fails(self):
        self.invoke("sdk", "install", "3.0.0", "--prefix", self.base)
        before = self.registry.read_bytes()
        with self.managed(), patch.object(SdkRegistry, "_write", side_effect=OSError("disk full")):
            self.invoke("sdk", "update", "--with-cli", status=ExitCode.CONFIG)
        self.assertEqual(installer.installed_cli_version(self.host), "3.0.0")
        self.assertEqual(self.registry.read_bytes(), before)
        self.assertFalse((self.host / ".ecos-cli-rollback").exists())
        self.assertFalse((self.base / "3.1.1").exists())

    def test_joint_update_rejects_unmanaged_before_network_and_never_downgrades(self):
        self.invoke("sdk", "update", "--with-cli", status=ExitCode.CONFIG)
        self.catalog.assert_not_called()
        with self.managed("3.1.1"):
            self.catalog.return_value = self.catalog.return_value[1:]
            data = self.invoke("sdk", "update", "--prefix", self.base, "--with-cli", "--no-activate")
            self.assertIsNone(data["active"])
            self.assertEqual(data["cli"]["action"], "keep")
            self.assertEqual(installer.installed_cli_version(self.host), "3.1.1")

    def test_joint_update_can_upgrade_cli_alone_when_sdk_is_current(self):
        self.invoke("sdk", "install", "3.1.1", "--prefix", self.base)
        self.download.reset_mock()
        before = self.registry.read_bytes()
        with self.managed():
            data = self.invoke("sdk", "update", "--with-cli")
        self.assertFalse(data["update_available"])
        self.assertTrue(data["cli"]["changed"])
        self.assertTrue(data["changed"])
        self.assertEqual(self.registry.read_bytes(), before)
        self.download.assert_called_once()

    def test_pending_recovery_takes_priority_over_offline_feed(self):
        from ecos_cli import host_cli

        with self.managed(), patch.object(
            host_cli, "previous_files", return_value={host_cli.PACKAGE: self.host / host_cli.PACKAGE}
        ):
            for option in ("--check", "--dry-run"):
                result = self.invoke("self", "update", option)
                self.assertTrue(result["recovery_pending"])
                self.assertEqual(result["state"], "recovery-pending")
                self.assertIn("--cli-only", result["suggestion"])
                self.assertFalse(result["changed"])
            self.invoke("self", "update", status=ExitCode.CONFIG)
            self.invoke("sdk", "update", "--with-cli", status=ExitCode.CONFIG)
        self.catalog.assert_not_called()
        self.download.assert_not_called()

    def test_preview_distinguishes_pins_global_and_unavailable_projects(self):
        self.invoke("sdk", "install", "3.0.0", "--prefix", self.base)
        self.download.reset_mock()
        root = self.root / "project"
        (root / ".ecos").mkdir(parents=True)
        (root / ".ecos/project.yml").write_text("{}", encoding="utf-8")
        args = ("sdk", "update", "--check", "--project", root)
        data = self.invoke(*args)
        self.assertFalse(data["project"]["pinned"])
        self.assertEqual(data["project"]["version_after"], "3.1.1")
        self.assertEqual(data["cli"]["action"], "keep")
        pin = root / ".ecos/sdk.json"
        pin.write_text(json.dumps({
            "schema_version": 1, "registration": "3.0.0", "sdk_id": "ecos-embedded-sdk",
            "sdk_version": "3.0.0",
        }), encoding="utf-8")
        before = pin.read_bytes()
        data = self.invoke(*args)
        self.assertTrue(data["project"]["pinned"])
        self.assertEqual(data["project"]["version_after"], "3.0.0")
        self.assertEqual(data["active_after"], "3.1.1")
        self.assertEqual(pin.read_bytes(), before)
        pin.write_bytes(b"invalid")
        self.assertEqual(self.invoke(*args)["project"]["state"], "unavailable")
        self.download.assert_not_called()

    def test_invalid_update_combinations_do_not_contact_network(self):
        for args in (
            ("sdk", "update", "--project", self.root),
            ("sdk", "list", "--project", self.root),
            ("self", "update", "--rollback", "--check"),
            ("self", "update", "--rollback", "--prerelease"),
        ):
            self.invoke(*args, status=ExitCode.USAGE)
        self.catalog.assert_not_called()

    def test_side_by_side_and_global_update_preserve_host_and_existing_releases(self):
        available = self.invoke("sdk", "available")
        self.assertEqual([v["version"] for v in available["releases"]], ["3.1.1", "3.0.0"])
        self.invoke("sdk", "install", "v3.0.0", "--prefix", self.base, "--dry-run")
        self.download.assert_not_called()
        self.assertFalse(self.base.exists())
        self.assertFalse(self.registry.exists())
        self.invoke("sdk", "install", "3.0.0", "--prefix", self.base)
        before = self.registry.read_bytes()
        self.assertTrue(self.invoke("sdk", "update", "--check")["update_available"])
        self.assertFalse(self.invoke("sdk", "update", "--dry-run")["changed"])
        self.assertEqual(self.registry.read_bytes(), before)
        self.assertEqual(self.download.call_count, 1)
        data = self.invoke("sdk", "update", "--no-activate")
        self.assertEqual(data["active"], "3.0.0")
        self.assertEqual(data["state"], "installed")
        data = self.invoke("sdk", "update")
        self.assertEqual(data["active"], "3.1.1")
        self.assertEqual(data["state"], "reused")
        self.assertTrue(data["changed"])
        self.assertFalse(self.invoke("sdk", "update")["changed"])
        self.assertEqual(set(SdkRegistry(self.registry).registrations()), set(self.sources))
        self.assertFalse(self.host.exists())
        self.invoke("sdk", "use", "3.0.0")
        self.assertEqual(self.invoke("sdk", "list")["active"], "3.0.0")

    def test_preview_detects_conflicts_before_fetching_archive(self):
        target = self.base / "3.1.1"
        target.mkdir(parents=True)
        marker = target / installer.INSTALL_MARKER
        for content in (None, "[]", "{}", "invalid"):
            if content is not None:
                marker.write_text(content, encoding="utf-8")
            self.invoke("sdk", "update", "--prefix", self.base, "--dry-run", status=ExitCode.CONFIG)
        self.assertFalse(self.registry.exists())
        SdkRegistry(self.registry).register(self.sources["3.1.1"], kind="checkout", name="3.1.1")
        before = self.registry.read_bytes()
        self.invoke(
            "sdk", "install", "3.1.1", "--prefix", self.root / "other", "--dry-run",
            status=ExitCode.CONFIG,
        )
        self.assertEqual(self.registry.read_bytes(), before)
        self.download.assert_not_called()

    def test_update_reports_impact_and_size_without_downloading_in_preview(self):
        self.invoke("sdk", "install", "3.0.0", "--prefix", self.base)
        self.download.reset_mock()
        self.catalog.return_value[0]["archive_size"] = 2048
        plan = self.invoke("sdk", "update", "--dry-run")
        self.assertEqual(plan["source"], "github")
        self.assertEqual(plan["archive_size"], 2048)
        self.assertEqual((plan["active_before"], plan["active_after"]), ("3.0.0", "3.1.1"))
        keep = self.invoke("sdk", "update", "--no-activate", "--dry-run")
        self.assertEqual(keep["active_before"], keep["active_after"])
        self.download.assert_not_called()

        def download(item, directory, *, progress):
            progress(0, 2048)
            progress(2048, 2048)
            return self.sources[item["version"]]

        self.download.side_effect = download
        stream = StringIO()
        with redirect_stderr(stream):
            self.assertEqual(main(["sdk", "update"]), ExitCode.OK)
        self.assertIn("Downloading", stream.getvalue())
        self.assertIn("2.0 KiB", stream.getvalue())
        self.assertIn("3.1.1", stream.getvalue())
        self.assertEqual(self.invoke("sdk", "update", "--check")["active_after"], "3.1.1")

    def test_interrupted_registration_restores_existing_selection_and_retry_succeeds(self):
        self.invoke("sdk", "install", "3.0.0", "--prefix", self.base)
        before = self.registry.read_bytes()
        with patch.object(SdkRegistry, "register", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                sdk_updates.install(SdkRegistry(self.registry))
        self.assertEqual(self.registry.read_bytes(), before)
        self.assertFalse((self.base / "3.1.1").exists())
        self.assertEqual(self.invoke("sdk", "update")["active"], "3.1.1")

    def test_disk_full_at_registry_commit_rolls_back_staged_release(self):
        import errno

        self.invoke("sdk", "install", "3.0.0", "--prefix", self.base)
        before = self.registry.read_bytes()
        replace = Path.replace

        def fail_on_commit(source, target):
            if target == self.registry:
                raise OSError(errno.ENOSPC, "no space left on device")
            return replace(source, target)

        with patch.object(Path, "replace", fail_on_commit):
            self.invoke("sdk", "update", status=ExitCode.CONFIG)
        self.assertEqual(self.registry.read_bytes(), before)
        self.assertEqual(list(self.root.glob(".sdks.json.*")), [])
        self.assertEqual([p.name for p in self.base.iterdir()], ["3.0.0"])

    def test_offline_zip_requires_external_digest_and_matching_version(self):
        source = self.sources["3.1.1"]
        archive = self.root / "offline.zip"
        with zipfile.ZipFile(archive, "w") as bundle:
            for path in source.rglob("*"):
                bundle.write(path, path.relative_to(self.root).as_posix())
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        args = ("--archive", archive, "--prefix", self.base)
        self.invoke("sdk", "install", "3.1.1", *args, status=ExitCode.USAGE)
        self.invoke("sdk", "install", "3.1.1", *args, "--sha256", "0" * 64, status=ExitCode.CONFIG)
        self.invoke("sdk", "install", "3.0.0", *args, "--sha256", digest, status=ExitCode.CONFIG)
        self.assertFalse(self.registry.exists())
        self.assertFalse(self.base.exists())
        self.invoke("sdk", "install", "3.1.1", *args, "--sha256", digest)
        self.assertEqual(SdkRegistry(self.registry).active_name(), "3.1.1")
        self.catalog.assert_not_called()
        self.download.assert_not_called()

    def test_failed_registration_only_rolls_back_new_files(self):
        self.invoke("sdk", "install", "3.0.0", "--prefix", self.base)
        old = self.registry.read_bytes()
        with patch.object(SdkRegistry, "register", side_effect=SdkRegistryError("conflict")):
            self.invoke("sdk", "update", status=ExitCode.CONFIG)
            self.invoke("sdk", "install", "3.0.0", "--prefix", self.base, status=ExitCode.CONFIG)
        self.assertEqual(self.registry.read_bytes(), old)
        self.assertFalse((self.base / "3.1.1").exists())
        self.assertTrue((self.base / "3.0.0/tools/sdk-manifest.json").is_file())

    def test_update_does_not_overwrite_an_intervening_selection(self):
        self.invoke("sdk", "install", "3.0.0", "--prefix", self.base)

        def change_selection(item, directory):
            SdkRegistry(self.registry).register(
                self.sources["3.0.0"], name="dev", kind="checkout", activate=True,
            )
            return self.sources[item["version"]]

        self.download.side_effect = change_selection
        self.invoke("sdk", "update", status=ExitCode.CONFIG)
        self.assertEqual(SdkRegistry(self.registry).active_name(), "dev")
        self.assertFalse((self.base / "3.1.1").exists())

    def test_update_rejects_bad_metadata_and_reports_network_errors(self):
        self.download.side_effect = None
        self.download.return_value = self.sources["3.0.0"]
        self.invoke("sdk", "update", "--prefix", self.base, status=ExitCode.CONFIG)
        self.catalog.side_effect = release_source.ReleaseNetworkError("offline")
        item = self.invoke("sdk", "available", status=ExitCode.NETWORK)
        self.assertEqual(item["code"], "ECOS_RELEASE_NETWORK_FAILED")
        self.assertFalse(self.registry.exists())
        self.assertFalse(self.base.exists())

    def test_previews_verify_reused_release_and_incoming_offline_contents(self):
        self.invoke("sdk", "install", "3.1.1", "--prefix", self.base)
        self.download.reset_mock()
        before = self.registry.read_bytes()
        source = self.sources["3.1.1"]
        archive = self.root / "offline.zip"

        def preview(status):
            with zipfile.ZipFile(archive, "w") as bundle:
                for path in source.rglob("*"):
                    bundle.write(path, path.relative_to(self.root).as_posix())
            return self.invoke(
                "sdk", "install", "3.1.1", "--prefix", self.base, "--dry-run",
                "--archive", archive, "--sha256", hashlib.sha256(archive.read_bytes()).hexdigest(),
                status=status,
            )

        self.assertEqual(preview(ExitCode.OK)["state"], "planned")
        extra = self.base / "3.1.1/local.txt"
        extra.write_text("local")
        self.assertIn("different content", preview(ExitCode.CONFIG)["message"])
        self.invoke("sdk", "install", "3.1.1", "--prefix", self.base, "--dry-run",
                    status=ExitCode.CONFIG)
        self.assertEqual(extra.read_text(), "local")
        extra.unlink()
        (source / "tools/ecos_cli/src/ecos_cli/cli.py").write_text("# changed")
        self.assertIn("different content", preview(ExitCode.CONFIG)["message"])
        self.assertEqual(self.registry.read_bytes(), before)
        self.download.assert_not_called()

    def test_metadata_previews_use_the_same_plan_but_install_still_checks_archive(self):
        installer.install_host_cli(self.sources["3.0.0"], self.host)
        managed = self.host / "lib/ecos/cli/ecos_cli/sdk_updates.py"
        with patch.object(sdk_updates, "__file__", str(managed)), patch.object(
            release_source, "cli_metadata", return_value=("3.1.1", "1.0")
        ) as quick:
            self.assertTrue(self.invoke("self", "update", "--check")["update_available"])
            self.assertFalse(self.invoke("self", "update", "--dry-run")["changed"])
            quick.return_value = ("3.0.0", "1.0")
            self.assertFalse(self.invoke("self", "update", "--check")["update_available"])
            self.download.assert_not_called()
            self.assertTrue(self.invoke("self", "update")["changed"])
            self.download.assert_called_once()
            self.assertEqual(quick.call_count, 3)
            self.assertFalse(self.invoke("self", "update", "--check")["update_available"])
        self.assertEqual(installer.installed_cli_version(self.host), "3.1.1")

    def test_self_update_is_independent_and_never_downgrades(self):
        installer.install_host_cli(self.sources["3.0.0"], self.host)
        with patch.object(sdk_updates, "__file__", str(self.root / "source/src/sdk_updates.py")):
            self.invoke("self", "update", status=ExitCode.CONFIG)
        self.download.assert_not_called()
        managed_file = self.host / "lib/ecos/cli/ecos_cli/sdk_updates.py"
        origin = patch.object(sdk_updates, "__file__", str(managed_file))
        origin.start()
        self.addCleanup(origin.stop)
        self.assertTrue(self.invoke("self", "update", "--check")["update_available"])
        self.assertFalse(self.invoke("self", "update", "--dry-run")["changed"])
        self.assertEqual(installer.installed_cli_version(self.host), "3.0.0")
        self.assertTrue(self.invoke("self", "update")["changed"])
        self.catalog.return_value = self.catalog.return_value[1:]
        self.assertFalse(self.invoke("self", "update")["changed"])
        self.assertEqual(installer.installed_cli_version(self.host), "3.1.1")
        self.assertFalse(self.registry.exists())


if __name__ == "__main__":
    unittest.main()
