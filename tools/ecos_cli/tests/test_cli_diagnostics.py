"""Verify command identity even when failures precede normal dispatch."""

import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from ecos_cli.cli import ExitCode, main  # noqa: E402
from test_project import create_sdk  # noqa: E402
from test_workflow import create_project  # noqa: E402


class CliDiagnosticsTest(unittest.TestCase):
    def check_error(self, args, command, exit_code, diagnostic):
        output = StringIO()
        with redirect_stdout(output), redirect_stderr(StringIO()):
            result = main(args)
        payload = json.loads(output.getvalue())
        self.assertEqual(result, exit_code)
        self.assertEqual(payload["command"], command)
        self.assertEqual(payload["status"], "error")
        self.assertIsNone(payload["data"])
        self.assertEqual(payload["diagnostics"][0]["code"], diagnostic)
        return payload["diagnostics"][0]

    def test_sdk_failure_preserves_requested_command(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = str(Path(directory) / "missing")
            for command in (
                "project.info", "project.set-board", "toolchain.status", "schema.list",
                "board.list", "target.describe", "component.list", "driver.describe",
                "device.list", "validate",
            ):
                with self.subTest(command=command):
                    self.check_error(
                        ["--sdk", missing, *command.split("."), "--format", "json"],
                        command, ExitCode.CONFIG, "ECOS_SDK_RESOLUTION_FAILED",
                    )

    def test_usage_failure_preserves_requested_command(self):
        sdk = str(Path(__file__).parents[3])
        for command in (
            "project.create", "board.describe", "schema.describe", "toolchain.status",
        ):
            with self.subTest(command=command):
                self.check_error(
                    ["--sdk", sdk, *command.split("."), "--unknown", "--format=json"],
                    command, ExitCode.USAGE, "ECOS_USAGE_INVALID_ARGUMENTS",
                )
        self.check_error(
            ["sdk", "--registry", "registry.json", "pin", "--format=json"],
            "sdk.pin", ExitCode.USAGE, "ECOS_USAGE_INVALID_ARGUMENTS",
        )

    def test_early_errors_honor_json_even_without_a_valid_parser(self):
        sdk = str(Path(__file__).parents[3])
        for args, command, code in (
            (["unknown"], "unknown", "ECOS_USAGE_UNKNOWN_COMMAND"),
            (["--sdk=", "project", "list"], "global", "ECOS_USAGE_INVALID_ARGUMENTS"),
            (["completion", "bad"], "completion", "ECOS_USAGE_INVALID_ARGUMENTS"),
            (["--sdk", sdk, "menuconfig", "--bad"], "menuconfig", "ECOS_USAGE_INVALID_ARGUMENTS"),
            (
                ["sdk", "--registry", "one", "--registry=two", "pin"],
                "sdk.pin", "ECOS_USAGE_INVALID_ARGUMENTS",
            ),
        ):
            with self.subTest(command=command):
                self.check_error([*args, "--format=json"], command, ExitCode.USAGE, code)

    def test_last_format_wins_before_dispatch_and_double_dash_ends_options(self):
        with tempfile.TemporaryDirectory() as directory:
            self.check_error(
                ["--sdk", str(Path(directory) / "missing"), "board", "list",
                 "--format", "text", "--format=json"],
                "board.list", ExitCode.CONFIG, "ECOS_SDK_RESOLUTION_FAILED",
            )
        for args in (["--format=json", "--format", "text"], ["--", "--format=json"]):
            output = StringIO()
            with redirect_stdout(output), redirect_stderr(output):
                result = main(["unknown", *args])
            self.assertEqual(result, ExitCode.USAGE)
            self.assertIn("[ECOS_USAGE_UNKNOWN_COMMAND]", output.getvalue())

    def test_invalid_metadata_is_a_configuration_error_in_build_and_validate(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory).resolve()
            sdk = create_sdk(workspace / "sdk")
            root = create_project(sdk, workspace)
            path = root / ".ecos/project.yml"
            path.write_bytes(path.read_bytes().replace(b'name: "hello_world"', b'name: "../bad"'))
            for command in ("build", "validate"):
                with self.subTest(command=command):
                    self.check_error(
                        ["--sdk", str(sdk), command, "--project", str(root), "--format=json"],
                        command, ExitCode.CONFIG, "ECOS_PROJECT_MODEL_INVALID",
                    )
            self.assertFalse((root / "build").exists())

    def test_command_specific_board_errors_and_exit_codes(self):
        with tempfile.TemporaryDirectory() as directory:
            sdk = create_sdk(Path(directory).resolve() / "sdk")
            for args, command, status, code in (
                (["project", "set-board", "missing"], "project.set-board",
                 ExitCode.CONFIG, "ECOS_PROJECT_BOARD_NOT_FOUND"),
                (["board", "describe", "missing"], "board.describe",
                 ExitCode.CONFIG, "ECOS_PROJECT_BOARD_INVALID"),
                (["project", "create", "../bad"], "project.create",
                 ExitCode.USAGE, "ECOS_PROJECT_INVALID_ARGUMENT"),
            ):
                with self.subTest(command=command):
                    self.check_error(
                        ["--sdk", str(sdk), *args, "--format=json"], command, status, code
                    )

    def test_clean_and_build_clean_preserve_different_error_codes(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory).resolve()
            sdk = create_sdk(workspace / "sdk")
            root = create_project(sdk, workspace)
            (root / "build").mkdir()
            marker = root / "build/keep.txt"
            marker.write_bytes(b"keep")
            for args, code in (
                (["clean"], "ECOS_CLEAN_UNRECOGNIZED_OUTPUT"),
                (["build", "--clean"], "ECOS_BUILD_CONFIG_INVALID"),
            ):
                with self.subTest(command=args[0]):
                    self.check_error(
                        ["--sdk", str(sdk), *args, "--project", str(root), "--format=json"],
                        args[0], ExitCode.CONFIG, code,
                    )
                    self.assertEqual(marker.read_bytes(), b"keep")

    def test_schema_decode_error_keeps_structured_diagnostic(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "invalid.yml"
            path.write_bytes(b"\xff")
            item = self.check_error(
                ["schema", "validate", "board", str(path), "--format", "json"],
                "schema.validate", ExitCode.CONFIG, "ECOS_SCHEMA_INVALID",
            )
            self.assertEqual(item["resource"], "board")
            self.assertEqual(item["field"], "/")
            self.assertIn("ecos schema describe", item["suggestion"])
