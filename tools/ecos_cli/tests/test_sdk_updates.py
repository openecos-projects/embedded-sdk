"""SDK updates do not require network access in the regression suite."""

import hashlib
import json
import os
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from ecos_cli import dependencies, installer, release_source, sdk_updates  # noqa: E402
from ecos_cli.cli import ExitCode, main  # noqa: E402
from ecos_cli.sdk_registry import SdkRegistry, SdkRegistryError  # noqa: E402
from test_sdk_installer import create_sdk_fixture  # noqa: E402


class SdkUpdateTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.base = self.root / "SDKs"
        self.host = self.root / "host"
        self.registry = self.root / "sdks.json"
        env = patch.dict(os.environ, {
            "ECOS_SDK_REGISTRY": str(self.registry),
            "ECOS_HOST_PREFIX": str(self.host),
            "LOCALAPPDATA": str(self.root),
            "APPDATA": str(self.root / "roaming"),
            "XDG_CONFIG_HOME": str(self.root / "config"),
            "XDG_DATA_HOME": str(self.root / "data"),
            "HOME": str(self.root),
            "USERPROFILE": str(self.root),
            "ECOS_USER_BSP_ROOT": str(self.root / "bsp"),
        })
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("ECOS_SDK_HOME", None)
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
