"""Project SDK migration is independent of the previously selected SDK."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock


SOURCE_ROOT = Path(__file__).parents[1] / "src"
sys.path.insert(0, str(SOURCE_ROOT))

from ecos_cli import project, project_model  # noqa: E402
from ecos_cli.cli import ExitCode, main  # noqa: E402
from ecos_cli.project_migration import BACKUP_NAME  # noqa: E402
from ecos_cli.sdk_registry import SdkRegistry  # noqa: E402
from ecos_cli.sdk_resolver import SdkResolutionError, SdkResolver, write_project_pin  # noqa: E402
from test_project import create_sdk  # noqa: E402


class ProjectMigrationTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        environment = mock.patch.dict(os.environ, {
            "ECOS_SDK_REGISTRY": str(root / "registry.json"),
            "ECOS_USER_BSP_ROOT": str(root / "user-bsp"),
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.registry = SdkRegistry()
        self.registry.register(create_sdk(root / "old"), name="old")
        self.sdk = create_sdk(root / "next")
        manifest = self.sdk / "tools/sdk-manifest.json"
        value = json.loads(manifest.read_text(encoding="utf-8"))
        value["sdk_version"] = "3.2.0-dev.0"
        manifest.write_text(json.dumps(value), encoding="utf-8")
        self.registry.register(self.sdk, name="new")
        data = project.create_project(
            SdkResolver().resolve(explicit="old"), "hello_world", board="l4", parent=root,
        )
        self.root = Path(data["path"])
        self.metadata = Path(data["metadata"])
        self.pin = self.root / ".ecos/sdk.json"
        self.backup = self.root / ".ecos" / BACKUP_NAME

    def snapshot(self):
        return {
            path.relative_to(self.root): path.read_bytes()
            for path in self.root.rglob("*") if path.is_file()
        }

    def migrate(self, *arguments, sdk=None, expected=ExitCode.OK):
        output = StringIO()
        with redirect_stdout(output):
            code = main([
                *(["--sdk", sdk] if sdk else []),
                "project", "migrate", *arguments, "--project", str(self.root),
                "--format", "json",
            ])
        self.assertEqual(code, expected, output.getvalue())
        payload = json.loads(output.getvalue())
        self.assertEqual(payload["command"], "project.migrate")
        if code != ExitCode.OK:
            self.assertEqual(payload["status"], "error")
            return payload["diagnostics"][0]
        return payload["data"]

    def test_preview_shows_target_requirements_and_config_changes_without_writes(self):
        for sdk, profile, optimize in (
            (self.root.parent / "old", "debug", "n"), (self.sdk, "release", "y"),
        ):
            board = sdk / "boards/StarrySkyL4"
            (board / "ecos-board.yml").write_text(
                "schema: 2\nid: starrysky-l4\ntarget: ysyx-2512\n"
                "kconfig:\n  board: Kconfig\nbuild:\n  components: [bsp]\n"
                f"  default_profile: {profile}\n  profiles:\n    {profile}:\n"
                f"      kconfig:\n        OPT_SIZE: {optimize}\n",
                encoding="utf-8",
            )
            (board / "Kconfig").write_text(
                f"config OPT_SIZE\n    bool\n    default {optimize}\n", encoding="utf-8"
            )
            (board / "ecos-component.yml").write_text(
                "schema: 1\nid: bsp\ncmake_target: ecos::bsp::test\nsources: [bsp.c]\n",
                encoding="utf-8",
            )
            (board / "bsp.c").write_text("void bsp(void) {}\n", encoding="utf-8")

        (self.metadata.parent / "project.config").write_text(
            'CONFIG_PASSWORD="secret-value"\n', encoding="utf-8"
        )
        before = self.snapshot()
        registry = self.registry.path.read_bytes()
        preview = self.migrate("new", "--dry-run")["preview"]
        self.assertEqual(preview["component_check"], "passed")
        self.assertEqual(preview["components"], ["bsp"])
        self.assertEqual(preview["toolchain"]["release"], "15.2.0-1")
        self.assertEqual(preview["toolchain"]["isa"], "rv32e")
        self.assertEqual(preview["toolchain"]["abi"], "ilp32e")
        self.assertEqual(preview["rollback_sdk"]["state"], "available")
        self.assertEqual(preview["build_cleanup"], "not-required")
        self.assertNotIn("secret-value", json.dumps(preview))
        self.assertEqual(preview["configuration"], {
            "previous_profile": "debug", "profile": "release", "state": "changed",
            "user_config_present": True, "changed_profile_symbols": ["OPT_SIZE"],
            "kconfig_sources_changed": True,
        })
        output = StringIO()
        with redirect_stderr(output):
            result = main(["project", "migrate", "new", "--project", str(self.root), "--dry-run"])
        self.assertEqual(result, ExitCode.OK, output.getvalue())
        for text in ("bsp", "rv32e/ilp32e", "debug -> release", "OPT_SIZE", "Rollback SDK"):
            self.assertIn(text, output.getvalue())
        self.assertNotIn("secret-value", output.getvalue())
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.registry.path.read_bytes(), registry)
        self.assertNotIn("preview", self.migrate("new"))
        rollback = self.migrate("--rollback", "--dry-run")["preview"]
        self.assertEqual(rollback["configuration"]["profile"], "debug")

    def test_preview_does_not_substitute_a_similarly_versioned_sdk_for_an_old_pin(self):
        self.registry.unregister("old")
        self.registry.register(create_sdk(self.root.parent / "other"), name="replacement")
        before = self.snapshot()
        forward = self.migrate("new", "--dry-run")["preview"]
        self.assertEqual(forward["rollback_sdk"]["state"], "unavailable")
        self.assertIn("old", forward["rollback_sdk"]["reason"])
        self.assertEqual(forward["configuration"]["state"], "unknown")
        self.assertEqual(forward["component_check"], "passed")
        self.assertEqual(before, self.snapshot())
        self.migrate("new")
        migrated = self.snapshot()
        back = self.migrate("--rollback", "--dry-run")["preview"]
        self.assertEqual(back["rollback_sdk"]["state"], "unavailable")
        self.assertEqual(back["component_check"], "unverified")
        self.assertIsNone(back["toolchain"])
        self.assertEqual(migrated, self.snapshot())
        self.migrate("--rollback")
        self.assertEqual(before, self.snapshot())

    def test_preview_compares_kconfig_content_and_keeps_unknown_build_output(self):
        for sdk in (self.root.parent / "old", self.sdk):
            board = sdk / "boards/StarrySkyL4"
            with (board / "ecos-board.yml").open("a", encoding="utf-8") as stream:
                stream.write("kconfig:\n  board: Kconfig\n")
            (board / "Kconfig").write_text("config TEST\n    bool\n", encoding="utf-8")
        cache = self.write_cmake_cache()
        cache.write_bytes(b"unrelated\xff")
        before = self.snapshot()
        preview = self.migrate("new", "--dry-run")["preview"]
        self.assertEqual(preview["configuration"]["state"], "unchanged")
        self.assertEqual(preview["build_cleanup"], "unverified")
        self.assertEqual(before, self.snapshot())
        self.pin.unlink()
        unpinned = self.migrate("new", "--dry-run")["preview"]
        self.assertEqual(unpinned["rollback_sdk"]["state"], "unverified")
        self.assertEqual(unpinned["configuration"]["state"], "unknown")

    def test_invalid_old_board_and_no_op_preview(self):
        before = self.snapshot()
        same = self.migrate("old", "--dry-run")
        self.assertFalse(same["changed"])
        self.assertEqual(same["preview"]["rollback_sdk"]["state"], "no-new-backup")
        old_board = self.root.parent / "old/boards/StarrySkyL4/ecos-board.yml"
        old_board.unlink()
        impact = self.migrate("new", "--dry-run")["preview"]
        self.assertEqual(impact["component_check"], "passed")
        self.assertEqual(impact["rollback_sdk"]["state"], "unavailable")
        self.assertEqual(impact["configuration"]["state"], "unknown")
        self.assertEqual(before, self.snapshot())

    def test_migrates_unregistered_old_pin_and_restores_exact_files(self):
        self.registry.unregister("old")
        registry = self.registry.path.read_bytes()
        self.metadata.write_bytes(b"# original\r\n" + self.metadata.read_bytes().replace(b"\n", b"\r\n"))
        for relative in ("build/keep", ".ecos/generated/keep", ".ecos/project.config"):
            path = self.root / relative
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b"# existing\n")
        before = self.snapshot()
        preview = self.migrate("3.2.0-dev.0", "--dry-run")
        self.assertTrue(preview["changed"])
        self.assertEqual(preview["previous"]["version"], "3.0.0")
        self.assertEqual(preview["sdk"]["registration"], "new")
        self.assertEqual(before, self.snapshot())

        result = self.migrate("new")
        self.assertEqual(project.load_project_metadata(self.root)[1]["sdk"], result["sdk"])
        self.assertEqual(SdkResolver().resolve(project=self.root).version, "3.2.0-dev.0")
        self.assertTrue(self.backup.is_file())
        migrated = self.snapshot()
        for relative, content in before.items():
            if self.root / relative not in (self.metadata, self.pin):
                self.assertEqual(migrated[relative], content)
        self.assertFalse(self.migrate("new")["changed"])
        self.assertTrue(self.migrate("--rollback", "--dry-run")["rollback"])
        self.assertEqual(migrated, self.snapshot())
        self.migrate("--rollback")
        self.assertEqual(before, self.snapshot())
        self.migrate("--rollback", expected=ExitCode.CONFIG)
        self.assertEqual(self.registry.path.read_bytes(), registry)

    def write_cmake_cache(self, *, project_entry=False):
        context = SdkResolver().resolve(project=self.root)
        target = context.resource("components") / "soc/ysyx-2512"
        source = self.root if project_entry else target
        config = self.root / ".ecos/generated/resolved-project.cmake"
        cache = self.root / "build/CMakeCache.txt"
        cache.parent.mkdir(exist_ok=True)
        cache.write_text(
            f"ECOS_TARGET_DIR:UNINITIALIZED={target.as_posix()}\n"
            f"ECOS_PROJECT_CONFIG:UNINITIALIZED={config.as_posix()}\n"
            f"CMAKE_CACHEFILE_DIR:INTERNAL={cache.parent.as_posix()}\n"
            f"CMAKE_HOME_DIRECTORY:INTERNAL={source.as_posix()}\n",
            encoding="utf-8",
        )
        return cache

    def test_target_build_requires_clean_before_migration_and_rollback(self):
        for current, action in (("old", "new"), ("new", "--rollback")):
            cache = self.write_cmake_cache()
            before = self.snapshot()
            self.assertFalse(self.migrate(current)["changed"])
            for options in (("--dry-run",), ()):
                with self.subTest(action=action, options=options):
                    failure = self.migrate(action, *options, expected=ExitCode.CONFIG)
                    self.assertIn("ecos clean", failure["message"])
                    self.assertEqual(self.snapshot(), before)
            cache.unlink()
            cache.parent.rmdir()
            self.assertTrue(self.migrate(action)["changed"])

    def test_unrelated_build_cache_does_not_block_metadata_recovery(self):
        cache = self.write_cmake_cache()
        cache.write_bytes(b"foreign cache\xff")
        before = self.snapshot()
        self.migrate("new")
        self.migrate("--rollback")
        self.assertEqual(self.snapshot(), before)

    def test_project_root_build_allows_migration_and_rollback(self):
        (self.root / "CMakeLists.txt").write_text("project(test C)\n", encoding="utf-8")
        self.write_cmake_cache(project_entry=True)
        before = self.snapshot()
        self.assertTrue(self.migrate("new")["changed"])
        self.assertTrue(self.migrate("--rollback")["changed"])
        self.assertEqual(self.snapshot(), before)

    def test_rollback_removes_pin_absent_before_migration(self):
        self.pin.unlink()
        self.metadata.write_bytes(self.metadata.read_bytes().replace(b'"old"', b"null"))
        before = self.snapshot()
        self.migrate(sdk="new")
        self.assertTrue(self.pin.is_file())
        self.migrate("--rollback")
        self.assertEqual(before, self.snapshot())

    def interrupt(self, step, *, rollback=False):
        script = """
import os, sys
from pathlib import Path
from ecos_cli import project_migration as migration
root, step, rollback = Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
assert root.parent == Path(os.environ["ECOS_SDK_REGISTRY"]).parent == Path.cwd()
install = migration._install
def interrupted(path, temporary):
    global step
    install(path, temporary)
    step -= 1
    if step == 0:
        os._exit(72)
migration._install = interrupted
if step == 0:
    migration._apply = lambda *args: os._exit(72)
migration.migrate_project(None if rollback else 'new', project_root=root, rollback=bool(rollback))
"""
        env = os.environ.copy()
        env["PYTHONPATH"] = os.pathsep.join([str(SOURCE_ROOT.resolve()), env.get("PYTHONPATH", "")])
        result = subprocess.run(
            [sys.executable, "-B", "-c", script, str(self.root), str(step), str(int(rollback))],
            env=env, cwd=self.root.parent, timeout=30, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 72, result.stderr)

    def test_process_exit_at_each_replacement_allows_retry_and_rollback(self):
        before = self.snapshot()
        for step in (0, 1, 2, 3):
            with self.subTest(step=step):
                self.interrupt(step)
                partial = self.snapshot()
                self.assertTrue(self.migrate("new", "--dry-run")["changed"])
                self.assertEqual(self.snapshot(), partial)
                result = self.migrate("new")
                self.assertEqual(result["previous"]["registration"], "old")
                self.assertEqual(SdkResolver().resolve(project=self.root).registration_name, "new")
                self.interrupt(step, rollback=True)
                self.migrate("--rollback")
                self.assertEqual(self.snapshot(), before)

    def test_pending_migration_blocks_pin_and_uninstall_until_recovery(self):
        from ecos_cli.project_index import project_references

        self.interrupt(2)
        partial = self.snapshot()
        for name in ("old", "new"):
            resolver = SdkResolver()
            with self.assertRaisesRegex(SdkResolutionError, "unfinished SDK migration"):
                resolver.resolve(project=self.root)
            with self.assertRaisesRegex(SdkResolutionError, "unfinished SDK migration"):
                write_project_pin(self.root, resolver.resolve_registered(name))
            entry = self.registry.load()["sdks"][name]
            self.assertIn(str(self.root), project_references(self.registry, name, entry, [])[2])
        self.assertEqual(self.snapshot(), partial)
        self.migrate("--rollback")

    def test_journal_write_failure_preserves_original_files(self):
        before = self.snapshot()
        with mock.patch.object(os, "fsync", side_effect=OSError("disk full")):
            self.migrate("new", expected=ExitCode.CONFIG)
        self.assertEqual(self.snapshot(), before)

    def test_aborting_an_interruption_keeps_the_older_rollback(self):
        self.migrate("new")
        self.migrate("old")
        before = self.snapshot()
        self.interrupt(1)
        partial = self.snapshot()
        self.assertEqual(self.migrate("--rollback", "--dry-run")["sdk"]["registration"], "old")
        self.assertEqual(self.snapshot(), partial)
        self.migrate("--rollback")
        self.assertEqual(self.snapshot(), before)
        self.migrate("--rollback")
        self.assertEqual(SdkResolver().resolve(project=self.root).registration_name, "new")

    def test_recovery_rejects_foreign_edits_and_bad_journal_before_writing(self):
        self.interrupt(1)
        for path in (self.pin, self.metadata, self.metadata.parent / ".migration-pending.json"):
            with self.subTest(path=path):
                data = path.read_bytes()
                path.write_bytes(data + b"\n")
                partial = self.snapshot()
                self.migrate("new", expected=ExitCode.CONFIG)
                self.migrate("--rollback", expected=ExitCode.CONFIG)
                self.assertEqual(self.snapshot(), partial)
                path.write_bytes(data)
        self.migrate("new")
        self.migrate("--rollback")

    def test_failed_validation_never_publishes_a_partial_migration(self):
        board = self.sdk / "boards/StarrySkyL4/ecos-board.yml"
        board.write_text("schema: 2\nid: starrysky-l4\ntarget: ysyx-l3\n", encoding="utf-8")
        before = self.snapshot()
        for options in ([], ["--dry-run"]):
            failure = self.migrate("new", *options, expected=ExitCode.CONFIG)
            self.assertEqual(failure["code"], "ECOS_PROJECT_CAPABILITY_MISMATCH")
            self.assertEqual(before, self.snapshot())

    def test_rejects_different_sdk_family_or_major(self):
        original = self.metadata.read_bytes()
        for field, value in ((b"3.0.0", b"2.9.9"), (b"ecos-embedded-sdk", b"other-sdk")):
            self.metadata.write_bytes(original.replace(field, value))
            before = self.snapshot()
            self.migrate("new", expected=ExitCode.CONFIG)
            self.assertEqual(before, self.snapshot())

    def test_rollback_refuses_manual_changes_to_either_file_or_backup(self):
        self.migrate("new")
        for path in (self.metadata, self.pin, self.backup):
            with self.subTest(path=path):
                original = path.read_bytes()
                path.write_bytes(original + b"\n")
                edited = self.snapshot()
                self.migrate("--rollback", expected=ExitCode.CONFIG)
                self.assertEqual(edited, self.snapshot())
                path.write_bytes(original)

    def test_later_migration_retains_only_the_latest_step_after_board_change(self):
        self.migrate("new")
        context = SdkResolver().resolve(project=self.root)
        project.set_board(context, "l3_1", project_root=self.root)
        self.migrate("--rollback", expected=ExitCode.CONFIG)
        previous = (self.metadata.read_bytes(), self.pin.read_bytes())
        self.migrate("old")
        self.migrate("--rollback")
        self.assertEqual((self.metadata.read_bytes(), self.pin.read_bytes()), previous)
        self.assertFalse(self.backup.exists())

    def test_declines_to_overwrite_unknown_pin_or_unrelated_backup(self):
        original = self.pin.read_bytes()
        for path in (self.pin, self.backup):
            path.write_bytes(b'{"unexpected": true}\n')
            before = self.snapshot()
            self.migrate("new", expected=ExitCode.CONFIG)
            self.assertEqual(before, self.snapshot())
            self.pin.write_bytes(original)

    def test_replace_failure_restores_both_files_and_previous_backup(self):
        self.migrate("new")
        before = self.snapshot()
        replace = Path.replace
        for destination in (self.pin, self.backup):
            def fail_replace(source, target):
                if target == destination:
                    raise OSError("cannot replace file")
                return replace(source, target)

            with mock.patch.object(Path, "replace", fail_replace):
                self.migrate("old", expected=ExitCode.CONFIG)
                if destination == self.pin:
                    self.migrate("--rollback", expected=ExitCode.CONFIG)
            self.assertEqual(before, self.snapshot())
        self.migrate("--rollback")
        self.assertFalse(self.backup.exists())

    def test_rechecks_for_edits_after_validation(self):
        resolve = project_model.resolve_project
        original = self.metadata.read_bytes()
        edited = self.pin.read_bytes() + b"\n"

        def concurrent_change(*args, **kwargs):
            result = resolve(*args, **kwargs)
            self.pin.write_bytes(edited)
            return result

        with mock.patch.object(project_model, "resolve_project", concurrent_change):
            self.migrate("new", expected=ExitCode.CONFIG)
        self.assertEqual(self.pin.read_bytes(), edited)
        self.assertEqual(self.metadata.read_bytes(), original)
        self.assertFalse(self.backup.exists())

    def test_rejects_linked_project_files_and_directory(self):
        self.migrate("new")
        for path in (self.metadata, self.pin, self.backup, self.metadata.parent):
            with self.subTest(path=path):
                outside = path.rename(self.root.parent / path.name)
                try:
                    path.symlink_to(outside, target_is_directory=outside.is_dir())
                except OSError as exc:
                    outside.rename(path)
                    self.skipTest(f"symlinks unavailable: {exc}")
                try:
                    self.migrate("--rollback", expected=ExitCode.CONFIG)
                    self.assertTrue(path.is_symlink())
                    self.assertTrue(outside.exists())
                finally:
                    path.unlink()
                    outside.rename(path)

    def test_requires_unambiguous_registered_destination_or_rollback(self):
        before = self.snapshot()
        self.migrate(expected=ExitCode.USAGE)
        self.migrate("new", "--rollback", expected=ExitCode.USAGE)
        self.migrate("old", sdk="new", expected=ExitCode.USAGE)
        self.migrate(str(self.sdk), expected=ExitCode.CONFIG)
        self.migrate("missing", expected=ExitCode.CONFIG)
        self.assertEqual(before, self.snapshot())
