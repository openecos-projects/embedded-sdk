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
