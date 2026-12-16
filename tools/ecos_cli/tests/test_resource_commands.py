import json
import os
import sys
import tempfile
import unittest
from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock


SOURCE_ROOT = Path(__file__).parents[1] / "src"
SDK_ROOT = Path(__file__).parents[3]
sys.path.insert(0, str(SOURCE_ROOT))

from ecos_cli import project_model  # noqa: E402
from ecos_cli.cli import ExitCode, main  # noqa: E402
from test_project import create_sdk  # noqa: E402


class ResourceCommandTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.user_bsp = self.root / "user-boards"

    def run_json(self, *args: str, sdk: Path = SDK_ROOT) -> tuple[int, dict]:
        output = StringIO()
        env = {"ECOS_USER_BSP_ROOT": str(self.user_bsp)}
        with mock.patch.dict(os.environ, env), redirect_stdout(output):
            result = main(["--sdk", str(sdk), *args, "--format", "json"])
        return result, json.loads(output.getvalue())

    def test_lists_validated_boards_targets_and_components(self):
        expectations = (
            ("board", "starrysky-l3-1"),
            ("target", "ysyx-l3-1"),
            ("component", "driver-ps2"),
            ("driver", "driver-ps2"),
            ("device", "device-st7735"),
        )
        for resource, expected_id in expectations:
            with self.subTest(resource=resource):
                with mock.patch.object(
                    project_model, "_component_candidates", wraps=project_model._component_candidates
                ) as discover:
                    result, payload = self.run_json(resource, "list")
                if resource in {"component", "driver", "device"}:
                    discover.assert_called_once()
                self.assertEqual(result, ExitCode.OK, payload)
                self.assertEqual(payload["command"], f"{resource}.list")
                self.assertEqual(payload["diagnostics"], [])
                items = payload["data"][f"{resource}s"]
                self.assertIn(expected_id, {item["id"] for item in items})

    def test_board_list_bounds_manifest_reads_and_refreshes_aliases(self):
        sdk = create_sdk(self.root / "sdk")
        extra = self.user_bsp / "Custom" / "ecos-board.yml"
        extra.parent.mkdir(parents=True)
        manifest = "schema: 2\nid: custom\ntarget: ysyx-l3\n"
        extra.write_text(manifest, encoding="utf-8")

        with mock.patch.object(
            Path, "read_text", autospec=True, side_effect=Path.read_text
        ) as read_text:
            result, payload = self.run_json("board", "list", sdk=sdk)
        self.assertEqual(result, ExitCode.OK, payload)
        self.assertCountEqual(
            [board["id"] for board in payload["data"]["boards"]],
            ["starrysky-l3-1", "starrysky-l4", "custom"],
        )
        reads = Counter(
            call.args[0] for call in read_text.call_args_list
            if call.args[0].name == "ecos-board.yml"
        )
        self.assertEqual(set(reads), {extra, *(sdk / "boards").glob("*/ecos-board.yml")})
        self.assertEqual(set(reads.values()), {1}, reads)
        targets = Counter(
            call.args[0] for call in read_text.call_args_list
            if call.args[0].name == "ecos-soc.yml"
        )
        self.assertEqual(
            targets, Counter((sdk / "components/soc").glob("*/ecos-soc.yml"))
        )

        extra.write_text(manifest + "aliases: [starrysky-l4]\n", encoding="utf-8")
        result, payload = self.run_json("board", "list", sdk=sdk)
        self.assertEqual(result, ExitCode.CONFIG, payload)
        diagnostic = payload["diagnostics"][0]
        self.assertEqual(diagnostic["code"], "ECOS_PROJECT_BOARD_INVALID")
        self.assertIn("ambiguous", diagnostic["message"])
        self.assertIn("starrysky-l4", diagnostic["message"])

    def test_describes_board_alias_and_target_abi(self):
        result, payload = self.run_json("board", "describe", "l3-1")
        self.assertEqual(result, ExitCode.OK, payload)
        board = payload["data"]
        self.assertEqual(board["id"], "starrysky-l3-1")
        self.assertEqual(board["target"], "ysyx-l3-1")
        self.assertIn("mem", board["profiles"])
        self.assertIn("display", board["resources"])

        result, payload = self.run_json("target", "describe", "ysyx-l3-1")
        self.assertEqual(result, ExitCode.OK, payload)
        self.assertEqual(payload["data"]["cpu"]["abi"], "lp64")
        self.assertIn("ps2", payload["data"]["capabilities"])

    def test_describes_component_dependencies_and_rejects_missing_id(self):
        result, payload = self.run_json("component", "describe", "driver-ps2")
        self.assertEqual(result, ExitCode.OK, payload)
        self.assertIn("hal-ps2", payload["data"]["private_dependencies"])
        self.assertTrue(payload["data"]["include_dirs"])

        result, payload = self.run_json("driver", "describe", "driver-ps2")
        self.assertEqual(result, ExitCode.OK, payload)
        self.assertEqual(payload["data"]["cmake_target"], "ecos::driver::ps2")

        result, payload = self.run_json("device", "describe", "device-st7735")
        self.assertEqual(result, ExitCode.OK, payload)
        self.assertIn("driver-qspi", payload["data"]["dependencies"])

        result, payload = self.run_json("driver", "describe", "device-st7735")
        self.assertEqual(result, ExitCode.CONFIG)

        result, payload = self.run_json("board", "describe", "missing-board")
        self.assertEqual(result, ExitCode.CONFIG)
        self.assertEqual(payload["status"], "error")
        self.assertTrue(payload["diagnostics"][0]["code"])


if __name__ == "__main__":
    unittest.main()
