import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock


sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from ecos_cli import artifacts, configuration, project, project_model  # noqa: E402
from ecos_cli.build_contract import BuildLayout  # noqa: E402
from ecos_cli.cli import ExitCode, main  # noqa: E402
from test_project import create_sdk  # noqa: E402
from test_workflow import create_project, fake_elf, sdk_context, write_fake_outputs  # noqa: E402


class ProjectServiceTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        environment = mock.patch.dict(os.environ, {"ECOS_USER_BSP_ROOT": str(root / "bsp")})
        environment.start()
        self.addCleanup(environment.stop)
        self.sdk = create_sdk(root / "sdk")
        self.context = sdk_context(self.sdk)
        self.workspace = root / "workspace"
        self.workspace.mkdir()

    def test_create_rechecks_components_after_validation_callbacks(self):
        example = self.sdk / "examples/hello_world/ecos-example.yml"
        with example.open("a", encoding="utf-8") as manifest:
            manifest.write("components: [demo]\n")
        component = self.sdk / "components/ecos-component.yml"
        original = "schema: 1\nid: demo\n"
        destination = self.workspace / "hello_world"
        destination.mkdir()
        marker = destination / "keep.txt"
        marker.write_bytes(b"original")

        def change_dependency(*args):
            component.write_text(original + "dependencies: [missing]\n", encoding="utf-8")

        for dry_run in (True, False):
            with self.subTest(dry_run=dry_run):
                component.write_text(original, encoding="utf-8")
                with self.assertRaisesRegex(project_model.ComponentResolutionError, "missing"):
                    project.create_project(
                        self.context, "hello_world", parent=self.workspace, board="l4",
                        force=True, dry_run=dry_run, plan_validator=change_dependency,
                        validator=change_dependency,
                    )
                self.assertEqual(marker.read_bytes(), b"original")
                self.assertEqual(list(self.workspace.iterdir()), [destination])

    def test_force_publish_failure_restores_previous_project(self):
        destination = create_project(self.sdk, self.workspace)
        marker = destination / "keep.txt"
        marker.write_bytes(b"original")
        replace = Path.replace

        def fail_publish(path, target):
            if target == destination and ".ecos-create-" in path.name:
                raise OSError("publish failed")
            return replace(path, target)

        with mock.patch.object(Path, "replace", fail_publish):
            with self.assertRaisesRegex(project.ProjectWriteError, "publish failed"):
                project.create_project(
                    self.context, "hello_world", parent=self.workspace, board="l4", force=True
                )
        self.assertEqual(marker.read_bytes(), b"original")
        self.assertEqual(list(self.workspace.iterdir()), [destination])

    def test_unchanged_selection_validates_before_schema_upgrade(self):
        root = create_project(self.sdk, self.workspace)
        path = root / ".ecos/project.yml"
        original = path.read_bytes()
        legacy = original.replace(b"schema: 2", b"schema: 1")
        path.write_bytes(legacy)
        preview = project.set_board(self.context, "l4", project_root=root, dry_run=True)
        self.assertFalse(preview["changed"])
        self.assertEqual(preview["previous"], {"board": "starrysky-l4", "target": "ysyx-2512"})
        self.assertEqual(path.read_bytes(), legacy)
        main_c = root / "main.c"
        source = main_c.read_bytes()
        main_c.unlink()
        for dry_run in (True, False):
            with self.assertRaises(project_model.ProjectModelError):
                project.set_board(self.context, "l4", project_root=root, dry_run=dry_run)
            self.assertEqual(path.read_bytes(), legacy)
        main_c.write_bytes(source)
        result = project.set_board(self.context, "l4", project_root=root)
        self.assertFalse(result["changed"])
        self.assertEqual(path.read_bytes(), original)

    def test_info_verifies_configuration_and_artifacts_for_cli_and_python(self):
        root = create_project(self.sdk, self.workspace)
        layout = BuildLayout(root)
        resolved = configuration.configure_project(self.context, project_root=root).resolved
        self.assertEqual(resolved["configuration"]["generated"], layout.generated_paths())
        write_fake_outputs(root)
        with mock.patch.object(artifacts, "inspect_elf", return_value=fake_elf()):
            artifacts.create_manifest(root, resolved)

        def check_info(configured, built):
            data = project.project_info(self.context, root)
            output = StringIO()
            with redirect_stdout(output):
                status = main([
                    "--sdk", str(self.sdk), "project", "info",
                    "--project", str(root), "--format", "json",
                ])
            self.assertEqual(status, ExitCode.OK, output.getvalue())
            self.assertEqual(json.loads(output.getvalue())["data"], data)
            self.assertEqual(data["configured"], configured)
            self.assertEqual(data["built"], built)
            self.assertEqual(bool(data["outputs"]), built)

        check_info(True, True)
        saved = layout.resolved_project.read_bytes()
        resolved["configuration"]["fingerprint"] = "0" * 64
        layout.resolved_project.write_text(json.dumps(resolved), encoding="utf-8")
        check_info(False, False)
        layout.resolved_project.write_bytes(saved)
        (layout.build_dir / "retrosoc_fw.bin").write_bytes(b"corrupt")
        check_info(True, False)
        layout.fingerprint_file.unlink()
        check_info(False, False)
        layout.artifact_manifest.write_bytes(b"{")
        with self.assertRaisesRegex(project.ProjectMetadataError, "cannot read"):
            project.project_info(self.context, root)

    def test_build_outputs_keep_default_order_and_optional_text(self):
        root = create_project(self.sdk, self.workspace)
        resolved = configuration.configure_project(self.context, project_root=root).resolved
        outputs = resolved["build"]["outputs"]
        self.assertEqual(outputs, ["elf", "bin", "txt", "hex", "map", "size", "compile_commands"])
        outputs.remove("txt")
        write_fake_outputs(root, firmware_name="sensor-v2.1")
        (root / "build/sensor-v2.1.txt").unlink()
        with mock.patch.object(artifacts, "inspect_elf", return_value=fake_elf()):
            artifacts.create_manifest(root, resolved, firmware_name="sensor-v2.1")
        files = artifacts.load_manifest(root)["files"]
        self.assertEqual(set(files), set(outputs))
        self.assertEqual(files["elf"]["path"], "build/sensor-v2.1.elf")
        self.assertEqual(files["compile_commands"]["path"], "build/compile_commands.json")


if __name__ == "__main__":
    unittest.main()
