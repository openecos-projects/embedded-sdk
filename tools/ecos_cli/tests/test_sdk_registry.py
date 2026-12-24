import json
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock


SOURCE_ROOT = Path(__file__).parents[1] / "src"
sys.path.insert(0, str(SOURCE_ROOT))

from ecos_cli.cli import ExitCode, main  # noqa: E402
from ecos_cli.sdk_manifest import (  # noqa: E402
    SdkManifestError,
    load_manifest,
    validate_sdk_root,
)
from ecos_cli.sdk_registry import (  # noqa: E402
    SdkRegistrationConflict,
    SdkRegistry,
    SdkRegistryError,
    default_registry_path,
)
from ecos_cli.sdk_resolver import (  # noqa: E402
    SdkResolutionError,
    SdkResolver,
    write_project_pin,
)


REPOSITORY_ROOT = Path(__file__).parents[3]


def create_sdk(root: Path, version: str) -> Path:
    layout = {
        "boards": "boards",
        "components": "components",
        "drivers": "drivers",
        "devices": "devices",
        "docs": "docs",
        "examples": "examples",
        "hal": "hal",
        "cli": "tools/ecos_cli/src",
    }
    for relative in layout.values():
        (root / relative).mkdir(parents=True, exist_ok=True)
    manifest = {
        "schema_version": 1,
        "sdk_id": "ecos-embedded-sdk",
        "sdk_version": version,
        "channel": "development",
        "cli_compatibility": {"major": 3, "schema_version": "1.0"},
        "layout": layout,
        "toolchain": {
            "id": "xpack-riscv-none-elf-gcc",
            "release": "15.2.0-1",
        },
    }
    manifest_path = root / "tools" / "sdk-manifest.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    return root


class SdkSelectionTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.sdk = create_sdk(self.root / "sdk", "3.0.0")
        self.registry = SdkRegistry(self.root / "sdks.json")
        self.resolver = SdkResolver(self.registry, environ={})
        self.project = self.root / "project"
        self.project.mkdir()

    def run_writer(self, operation):
        script = """
import os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from ecos_cli.sdk_registry import SdkRegistry, SdkRegistryError
registry = SdkRegistry(Path(sys.argv[2]))
assert registry.path.parent == Path.cwd()
if sys.argv[3] == 'crash':
    with registry._lock():
        os._exit(73)
if sys.argv[3] == 'contend':
    try:
        with registry._lock(timeout=0.1):
            sys.exit('unexpected lock acquisition')
    except SdkRegistryError as exc:
        assert 'timed out' in str(exc)
else:
    registry.register(Path.cwd() / 'sdk', name=sys.argv[3])
"""
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-c", script, str(SOURCE_ROOT.resolve()),
             str(self.registry.path), operation],
            cwd=self.root, timeout=20, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 73 if operation == "crash" else 0, result.stderr)

    def test_old_lock_is_held_until_owner_exits(self):
        self.registry.register(self.sdk, name="alpha")
        with self.registry._lock():
            path = self.registry.lock_path
            stale = path.stat().st_mtime - 61
            os.utime(path, (stale, stale))
            self.run_writer("contend")
        self.run_writer("beta")
        self.assertEqual(set(self.registry.load()["sdks"]), {"alpha", "beta"})

    def test_concurrent_processes_do_not_lose_registrations(self):
        names = {f"worker{i}" for i in range(4)}
        with ThreadPoolExecutor(max_workers=len(names)) as workers:
            list(workers.map(self.run_writer, names))
        self.assertEqual(set(self.registry.load()["sdks"]), names)
        self.assertFalse(self.registry.lock_path.exists())

    def test_preserves_legacy_pid_lock_even_past_old_expiration(self):
        path = self.registry.lock_path
        marker = f"{os.getpid()}\n".encode("ascii")
        path.write_bytes(marker)
        stale = path.stat().st_mtime - 61
        os.utime(path, (stale, stale))
        with self.assertRaisesRegex(SdkRegistryError, "timed out"):
            with self.registry._lock(timeout=0):
                self.fail("overrode a legacy lock")
        self.assertEqual(path.read_bytes(), marker)

    def test_process_exit_releases_registry_lock_immediately(self):
        self.run_writer("crash")
        with self.registry._lock(timeout=0):
            self.assertEqual(self.registry.load()["sdks"], {})

    def test_changed_manifest_rejected_before_activation_and_pin(self):
        self.registry.register(self.sdk, name="dev")
        self.registry.register(
            create_sdk(self.root / "other", "3.1.0"), name="other", activate=True
        )
        before = self.registry.path.read_bytes()
        path = self.sdk / "tools/sdk-manifest.json"
        original = json.loads(path.read_text(encoding="utf-8"))
        release_paths = [
            "LICENSE", "tools/install.py", "tools/sdk-manifest.json",
            *original["layout"].values(),
        ]
        for changes in (
            {"sdk_id": "other-sdk"},
            {"sdk_version": "3.2.0"},
            {"channel": "release", "release": {"paths": release_paths}},
        ):
            with self.subTest(changes=changes):
                path.write_text(json.dumps({**original, **changes}), encoding="utf-8")
                with self.assertRaisesRegex(SdkRegistryError, "no longer matches"):
                    self.registry.use("dev")
                self.assertEqual(self.registry.path.read_bytes(), before)
                with self.assertRaisesRegex(SdkResolutionError, "no longer matches"):
                    self.resolver.resolve_registered("dev", source="pin-command")
                with self.assertRaisesRegex(SdkResolutionError, "no longer matches"):
                    self.resolver.resolve(explicit=str(self.sdk))
                status = self.registry.doctor()
                self.assertFalse(status["valid"])
                self.assertEqual(status["entries"][0]["state"], "invalid")

    def test_cli_pin_rejects_stale_registration_and_keeps_previous_pin(self):
        self.registry.register(self.sdk, name="dev")
        write_project_pin(self.project, self.resolver.resolve_registered("dev"))
        pin = self.project / ".ecos/sdk.json"
        before = pin.read_bytes()
        create_sdk(self.sdk, "3.1.0")

        output = StringIO()
        with redirect_stdout(output):
            result = main([
                "sdk", "--registry", str(self.registry.path),
                "pin", "dev", "--project", str(self.project), "--format", "json",
            ])
        self.assertEqual(result, ExitCode.CONFIG, output.getvalue())
        error = json.loads(output.getvalue())["diagnostics"][0]
        self.assertEqual(error["code"], "ECOS_SDK_CONFIG_INVALID")
        self.assertIn("no longer matches", error["message"])
        self.assertEqual(pin.read_bytes(), before)

    def test_removed_pin_name_cannot_resolve_to_another_sdk_of_same_version(self):
        self.registry.register(self.sdk)
        write_project_pin(self.project, self.resolver.resolve_registered("3.0.0"))
        self.registry.register(
            create_sdk(self.root / "other", "3.0.0"), name="other", activate=True
        )
        self.registry.unregister("3.0.0")

        # A user-entered version is a selector, but the stored name is exact.
        context = self.resolver.resolve_registered("3.0.0", source="pin-command")
        self.assertEqual(context.registration_name, "other")
        self.assertEqual(context.source, "pin-command")
        with self.assertRaisesRegex(SdkResolutionError, "unavailable"):
            self.resolver.resolve(project=self.project)
        with self.assertRaisesRegex(SdkResolutionError, "not registered"):
            self.resolver.resolve_registered(str(self.sdk))

    def test_explicit_path_skips_stale_registration_of_same_checkout(self):
        self.registry.register(self.sdk, name="first", activate=True)
        create_sdk(self.sdk, "3.1.0")
        self.registry.register(self.sdk, name="second", kind="release")
        context = self.resolver.resolve(explicit=str(self.sdk))
        self.assertEqual(context.registration_name, "second")
        self.assertEqual(context.kind, "release")
        self.assertEqual(context.source, "explicit-path")
        with self.assertRaisesRegex(SdkResolutionError, "no longer matches"):
            self.resolver.resolve(project=self.project)
        self.registry.unregister("second")
        with self.assertRaisesRegex(SdkResolutionError, "no longer matches"):
            self.resolver.resolve(explicit=str(self.sdk))

    def test_project_pin_rejects_incompatible_or_invalid_metadata_before_writing(self):
        self.registry.register(self.sdk, name="dev")
        self.registry.register(create_sdk(self.root / "new", "3.1.0"), name="new")
        context = self.resolver.resolve_registered("dev")
        result = write_project_pin(self.project, context)
        path = Path(result["path"])
        old_pin = path.read_bytes()
        metadata = path.with_name("project.yml")
        legacy = {
            "schema": 1, "name": "app", "example": "hello", "board": None,
            "profile": None, "sdk": {
                "id": context.sdk_id, "version": context.version, "registration": None,
            },
        }
        metadata.write_text(json.dumps(legacy), encoding="utf-8")
        self.assertFalse(write_project_pin(self.project, context)["changed"])
        with self.assertRaisesRegex(SdkResolutionError, "ecos project migrate"):
            write_project_pin(self.project, self.resolver.resolve_registered("new"))
        legacy["sdk"]["id"] = "other-sdk"
        metadata.write_text(json.dumps(legacy), encoding="utf-8")
        with self.assertRaisesRegex(SdkResolutionError, "ecos project migrate"):
            write_project_pin(self.project, context)
        metadata.write_text("sdk: [", encoding="utf-8")
        with self.assertRaises(SdkResolutionError):
            write_project_pin(self.project, self.resolver.resolve_registered("new"))
        self.assertEqual(path.read_bytes(), old_pin)

    def test_register_uses_complete_expected_state_before_writing(self):
        initial = self.registry.load()
        self.registry.register(self.sdk, name="dev", expected_state=initial)
        preview = self.registry.load()
        self.registry.register(self.sdk, name="other")
        before = self.registry.path.read_bytes()
        with self.assertRaisesRegex(SdkRegistryError, "registry changed"):
            self.registry.register(
                self.sdk, name="dev", activate=True, expected_state=preview
            )
        self.assertEqual(self.registry.path.read_bytes(), before)

    def test_checkout_revision_is_informational_for_selection(self):
        self.registry.register(self.sdk, name="dev")
        state = self.registry.load()
        state["sdks"]["dev"]["revision"] = "a" * 40
        self.registry.path.write_text(json.dumps(state), encoding="utf-8")
        self.registry.use("dev")
        self.assertTrue(self.registry.doctor()["valid"])
        self.assertEqual(self.resolver.resolve(project=self.project).root, self.sdk)


class SdkRegistryTest(unittest.TestCase):
    def test_repository_manifest_identifies_sdk_version(self):
        manifest = load_manifest(REPOSITORY_ROOT)
        self.assertTrue(manifest["sdk_version"])
        self.assertEqual(manifest["sdk_id"], "ecos-embedded-sdk")

    def test_checkout_registration_records_git_revision_when_available(self):
        with tempfile.TemporaryDirectory() as directory:
            registry = SdkRegistry(Path(directory) / "sdks.json")
            entry = registry.register(
                REPOSITORY_ROOT, name="current", kind="checkout"
            )["entry"]

            self.assertRegex(entry["revision"], r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")

    def test_checkout_revision_refresh_does_not_require_replace(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sdk = create_sdk(root / "sdk", "3.0.0")
            subprocess.run(["git", "init", "-q", str(sdk)], check=True)
            for key, value in (
                ("user.name", "SDK Test"),
                ("user.email", "sdk-test@example.com"),
            ):
                subprocess.run(
                    ["git", "-C", str(sdk), "config", key, value], check=True
                )
            subprocess.run(["git", "-C", str(sdk), "add", "."], check=True)
            subprocess.run(
                ["git", "-C", str(sdk), "commit", "-qm", "initial"], check=True
            )
            registry = SdkRegistry(root / "sdks.json")
            first = registry.register(sdk, name="dev", kind="checkout")

            (sdk / "README.md").write_text("updated\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(sdk), "add", "README.md"], check=True)
            subprocess.run(
                ["git", "-C", str(sdk), "commit", "-qm", "updated"], check=True
            )
            refreshed = registry.register(sdk, name="dev", kind="checkout")

            self.assertTrue(refreshed["changed"])
            self.assertNotEqual(first["entry"]["revision"], refreshed["entry"]["revision"])

    def test_checkout_version_migration_requires_explicit_refresh_and_repin(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sdk = create_sdk(root / "checkout", "3.0.0")
            project = root / "application"
            project.mkdir()
            registry = SdkRegistry(root / "sdks.json")
            registry.register(sdk, name="dev", activate=True)
            resolver = SdkResolver(registry, environ={})
            write_project_pin(project, resolver.resolve(explicit="dev"))
            pin_path = project / ".ecos/sdk.json"
            old_pin = pin_path.read_bytes()

            manifest_path = sdk / "tools/sdk-manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["sdk_version"] = "3.1.0-dev.0"
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            old_registry = registry.path.read_bytes()
            # Even an explicit path cannot silently bypass a stale registration.
            with self.assertRaisesRegex(SdkResolutionError, "no longer matches registration"):
                resolver.resolve(explicit=str(sdk))
            with self.assertRaises(SdkRegistrationConflict):
                registry.register(sdk, name="dev", activate=True)
            self.assertEqual(registry.path.read_bytes(), old_registry)
            self.assertEqual(pin_path.read_bytes(), old_pin)

            registry.register(sdk, name="dev", replace=True, activate=True)
            context = resolver.resolve(explicit="dev")
            self.assertEqual(context.version, "3.1.0-dev.0")
            with self.assertRaisesRegex(SdkResolutionError, "recorded identity"):
                resolver.resolve(project=project)
            self.assertEqual(pin_path.read_bytes(), old_pin)
            write_project_pin(project, context)
            self.assertEqual(resolver.resolve(project=project).version, "3.1.0-dev.0")

    def test_rejects_sdk_with_incompatible_cli_schema(self):
        with tempfile.TemporaryDirectory() as directory:
            sdk = create_sdk(Path(directory) / "sdk", "3.0.0")
            manifest_path = sdk / "tools/sdk-manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["cli_compatibility"]["schema_version"] = "2.0"
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

            with self.assertRaisesRegex(SdkManifestError, "requires ECOS CLI schema"):
                load_manifest(sdk)

    def test_runtime_rejects_sdk_manifest_outside_formal_schema(self):
        with tempfile.TemporaryDirectory() as directory:
            sdk = create_sdk(Path(directory) / "sdk", "3.0.0")
            manifest_path = sdk / "tools/sdk-manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["unexpected"] = "value"
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

            with self.assertRaisesRegex(SdkManifestError, "Additional properties"):
                load_manifest(sdk)

    def test_declared_build_kconfig_must_exist_in_sdk(self):
        with tempfile.TemporaryDirectory() as directory:
            sdk = create_sdk(Path(directory) / "sdk", "3.0.0")
            manifest_path = sdk / "tools/sdk-manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["build"] = {"kconfig": "tools/ecos_cli/src/ecos_cli/resources/Kconfig.build"}
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

            with self.assertRaisesRegex(SdkManifestError, "missing build Kconfig"):
                validate_sdk_root(sdk)

            kconfig = sdk / manifest["build"]["kconfig"]
            kconfig.parent.mkdir(parents=True)
            kconfig.write_text("config SDK_TEST\n    bool\n", encoding="utf-8")
            self.assertEqual(validate_sdk_root(sdk)[0], sdk.resolve())

    def test_registry_default_paths_are_platform_specific(self):
        home = Path("/users/test")
        self.assertEqual(
            default_registry_path(environ={}, home=home, platform_name="linux"),
            home / ".config/ecos/sdks.json",
        )
        self.assertEqual(
            default_registry_path(environ={}, home=home, platform_name="darwin"),
            home / "Library/Application Support/ECOS/sdks.json",
        )
        self.assertEqual(
            default_registry_path(
                environ={"APPDATA": "C:/Users/test/AppData/Roaming"},
                home=home,
                platform_name="win32",
            ),
            Path("C:/Users/test/AppData/Roaming/ECOS/sdks.json"),
        )

    def test_register_switch_and_unregister_are_persistent(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = create_sdk(root / "SDK one", "3.0.0")
            second = create_sdk(root / "SDK-测试", "3.1.0")
            registry = SdkRegistry(root / "config/sdks.json")

            initial = registry.register(first, name="stable", activate=True)
            repeated = registry.register(first, name="stable", activate=True)
            registry.register(second, name="next")
            switched = registry.use("3.1.0")

            self.assertTrue(initial["changed"])
            self.assertFalse(repeated["changed"])
            self.assertEqual(switched["active"], "next")
            self.assertEqual(SdkRegistry(registry.path).active_name(), "next")

            removed = registry.unregister("stable")
            self.assertEqual(removed["entry"]["root"], str(first.resolve()))
            self.assertTrue(first.is_dir())

    def test_conflicting_name_requires_replace(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = create_sdk(root / "first", "3.0.0")
            second = create_sdk(root / "second", "3.1.0")
            registry = SdkRegistry(root / "sdks.json")
            registry.register(first, name="default")

            with self.assertRaises(SdkRegistrationConflict):
                registry.register(second, name="default")
            replaced = registry.register(second, name="default", replace=True)
            self.assertEqual(replaced["entry"]["sdk_version"], "3.1.0")

    def test_register_without_activate_preserves_empty_active_selection(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sdk = create_sdk(root / "sdk", "3.0.0")
            registry = SdkRegistry(root / "sdks.json")

            result = registry.register(sdk, name="available")

            self.assertIsNone(result["active"])
            self.assertIsNone(registry.active_name())

    def test_resolver_uses_fixed_priority(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            explicit = create_sdk(root / "explicit", "3.4.0")
            project_sdk = create_sdk(root / "project-sdk", "3.3.0")
            environment = create_sdk(root / "environment", "3.2.0")
            active = create_sdk(root / "active", "3.1.0")
            checkout = create_sdk(root / "checkout", "3.0.0")
            project = root / "project"
            project.mkdir()
            registry = SdkRegistry(root / "sdks.json")
            registry.register(active, name="active", activate=True)
            project_entry = registry.register(project_sdk, name="project")
            registry.register(explicit, name="explicit")
            project_context = SdkResolver(registry, environ={}).resolve(explicit="project")
            write_project_pin(project, project_context)

            resolver = SdkResolver(
                registry,
                environ={"ECOS_SDK_HOME": str(environment)},
                checkout_hint=checkout,
            )
            self.assertEqual(
                resolver.resolve(explicit="explicit", project=project).version, "3.4.0"
            )
            self.assertEqual(resolver.resolve(project=project).version, "3.3.0")

            (project / ".ecos/sdk.json").unlink()
            self.assertEqual(resolver.resolve(project=project).version, "3.2.0")
            self.assertEqual(
                SdkResolver(registry, environ={}, checkout_hint=checkout).resolve(
                    project=project
                ).version,
                "3.1.0",
            )

            empty = SdkRegistry(root / "empty.json")
            self.assertEqual(
                SdkResolver(empty, environ={}, checkout_hint=checkout).resolve(
                    project=project
                ).version,
                "3.0.0",
            )
            self.assertTrue(project_entry["entry"]["root"].endswith("project-sdk"))

    def test_explicit_registered_release_path_preserves_release_context(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            release = create_sdk(root / "release", "3.0.0")
            registry = SdkRegistry(root / "sdks.json")
            registry.register(release, name="release", kind="release")

            context = SdkResolver(registry, environ={}).resolve(
                explicit=str(release)
            )

            self.assertEqual(context.kind, "release")
            self.assertEqual(context.registration_name, "release")
            self.assertEqual(context.root, release.resolve())

    def test_resolver_does_not_promote_project_checkout_above_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            checkout = create_sdk(root / "checkout", "3.1.0")
            environment = create_sdk(root / "legacy-environment", "2.0.0")
            project = checkout / "work" / "project"
            project.mkdir(parents=True)

            context = SdkResolver(
                SdkRegistry(root / "sdks.json"),
                environ={"ECOS_SDK_HOME": str(environment)},
                checkout_hint=checkout,
            ).resolve(project=project)

            self.assertEqual(context.root, environment.resolve())
            self.assertEqual(context.source, "environment:ECOS_SDK_HOME")

    def test_invalid_high_priority_environment_does_not_fall_back(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            active = create_sdk(root / "active", "3.0.0")
            registry = SdkRegistry(root / "sdks.json")
            registry.register(active, activate=True)
            resolver = SdkResolver(
                registry,
                environ={"ECOS_SDK_HOME": str(root / "missing")},
                checkout_hint=active,
            )
            with self.assertRaisesRegex(SdkResolutionError, "ECOS_SDK_HOME"):
                resolver.resolve(project=root)

    def test_doctor_reports_moved_sdk(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sdk = create_sdk(root / "sdk", "3.0.0")
            registry = SdkRegistry(root / "sdks.json")
            registry.register(sdk)
            sdk.rename(root / "moved")

            with self.assertRaises(SdkRegistryError):
                registry.use("3.0.0")
            self.assertIsNone(registry.active_name())
            status = registry.doctor()
            self.assertFalse(status["valid"])
            self.assertEqual(status["entries"][0]["state"], "invalid")

    def test_cli_sdk_commands_have_json_contract(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sdk = create_sdk(root / "sdk", "3.0.0")
            registry = root / "sdks.json"
            output = StringIO()
            with redirect_stdout(output):
                result = main(
                    [
                        "sdk",
                        "--registry",
                        str(registry),
                        "register",
                        str(sdk),
                        "--name",
                        "dev",
                        "--activate",
                        "--format",
                        "json",
                    ]
                )

            payload = json.loads(output.getvalue())
            self.assertEqual(result, ExitCode.OK)
            self.assertEqual(payload["command"], "sdk.register")
            self.assertEqual(payload["data"]["name"], "dev")
            self.assertEqual(payload["data"]["entry"]["sdk_version"], "3.0.0")

    def test_release_sdk_uses_shared_toolchain_prefix(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sdk = create_sdk(root / "sdk", "3.0.0")
            registry_path = root / "sdks.json"
            SdkRegistry(registry_path).register(
                sdk, name="release", kind="release", activate=True
            )
            toolchain_manifest = (
                REPOSITORY_ROOT
                / "tools/ecos_cli/src/ecos_cli/resources/toolchains"
                / "xpack-riscv-none-elf-gcc.json"
            )
            shared_prefix = root / "shared-toolchains"
            output = StringIO()
            with mock.patch.dict(
                os.environ,
                {
                    "ECOS_SDK_HOME": "",
                    "ECOS_SDK_REGISTRY": str(registry_path),
                },
            ), mock.patch(
                "ecos_cli.sdk_resolver.Path.cwd", return_value=root
            ), mock.patch(
                "ecos_cli.cli.toolchain.default_prefix", return_value=shared_prefix
            ), redirect_stdout(output):
                result = main(
                    [
                        "toolchain",
                        "install",
                        "--manifest",
                        str(toolchain_manifest),
                        "--host",
                        "linux-x86_64",
                        "--dry-run",
                        "--format",
                        "json",
                    ]
                )

            payload = json.loads(output.getvalue())
            self.assertEqual(result, ExitCode.OK)
            self.assertEqual(payload["data"]["prefix"], str(shared_prefix.resolve()))
            self.assertEqual(
                payload["data"]["install_root"],
                str(
                    (
                        shared_prefix
                        / "xpack-riscv-none-elf-gcc"
                        / "15.2.0-1"
                        / "linux-x86_64"
                    ).resolve()
                ),
            )


if __name__ == "__main__":
    unittest.main()
