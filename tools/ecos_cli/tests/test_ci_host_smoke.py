"""Board selection for the CI firmware build matrix."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import ci_host_smoke


class CiBoardSelectionTest(unittest.TestCase):
    def test_cross_host_comparison_requires_matching_images_and_cases(self):
        rows = [dict(board=b, example=e, target="demo", sdk="4", toolchain="gcc",
                     profile="default", isa="rv32im", abi="ilp32",
                     bin={"sha256": "a" * 64}, hex={"sha256": "b" * 64})
                for b, e in ci_host_smoke.REPRO_CASES]
        with tempfile.TemporaryDirectory() as tmp:
            left, right = Path(tmp) / "linux.json", Path(tmp) / "windows.json"

            def write(path, records):
                path.write_text(json.dumps({"reproducibility": records}), encoding="utf-8")

            write(left, rows)
            write(right, rows[::-1])
            ci_host_smoke.compare_reports([left, right])
            for key in ("bin", "hex", "abi"):
                value = "lp64" if key == "abi" else {"sha256": "c" * 64}
                write(right, [{**rows[0], key: value}, *rows[1:]])
                with self.subTest(key=key), self.assertRaisesRegex(RuntimeError, f"{key} differs"):
                    ci_host_smoke.compare_reports([left, right])
            for invalid in (rows[:-1], rows + [rows[0]]):
                write(right, invalid)
                with self.assertRaisesRegex(RuntimeError, "unexpected reproducibility cases"):
                    ci_host_smoke.compare_reports([left, right])

    def test_warnings_only_allow_reviewed_fcc_segment(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            (project / "build").mkdir()
            artifact = project / "build/artifacts.json"
            warning = "ld: warning: fw.elf has a LOAD segment with RWX permissions"
            for target, flags in (("ysyx-c2", 7), ("ysyx-c2", 5), ("other", 7)):
                artifact.write_text(json.dumps({"project": {"target": target},
                                                "elf": {"segments": [{"flags": flags}]}}))
                if target == "ysyx-c2" and flags == 7:
                    ci_host_smoke._check_warnings(warning, project)
                else:
                    with self.assertRaises(RuntimeError):
                        ci_host_smoke._check_warnings(warning, project)
                with self.assertRaises(RuntimeError):
                    ci_host_smoke._check_warnings(warning + "\nfile.c: warning: unexpected", project)

    def test_builds_only_selected_boards_and_compatible_examples(self):
        boards = ["starrysky-l4-c1", "starrysky-t1-pico", "starrysky-c2"]
        builds = []

        def command(cli, sdk, args, environment):
            if args == ["board", "list"]:
                return {"boards": [{"id": board} for board in [*boards, "starrysky-l3"]]}
            if args == ["project", "list"]:
                return {"examples": [
                    {"name": "hello", "supported_boards": [*boards, "starrysky-l3"]},
                    {"name": "c2-only", "supported_boards": ["starrysky-c2"]},
                ]}
            if args[:2] == ["board", "describe"]:
                return {"target": "demo", "cpu": {"march": "rv32im", "abi": "ilp32"}}
            if args[:2] == ["project", "create"]:
                project = Path(args[args.index("--path") + 1]) / args[args.index("--name") + 1]
                board = args[args.index("--board") + 1]
                builds.append((board, args[2]))
                (project / "build").mkdir(parents=True)
                (project / "build/artifacts.json").write_text(json.dumps({
                    "project": {"board": board, "target": "demo"},
                    "firmware": {"isa": "rv32im", "abi": "ilp32"},
                    "elf": {"class": "ELF32"},
                }))
            return {}

        with tempfile.TemporaryDirectory() as directory, patch.object(
            ci_host_smoke, "_json_command", side_effect=command
        ), patch.object(ci_host_smoke, "_build_record", return_value={"built": True}):
            root = Path(directory)
            records = ci_host_smoke._build_matrix(
                root / "ecos", root, {}, root, [*boards, boards[0]]
            )
        self.assertEqual(len(records), 4)
        self.assertCountEqual(builds, [
            ("starrysky-l4-c1", "hello"),
            ("starrysky-t1-pico", "hello"),
            ("starrysky-c2", "hello"),
            ("starrysky-c2", "c2-only"),
        ])

    def test_rejects_unknown_board_before_building(self):
        with patch.object(ci_host_smoke, "_json_command", side_effect=[
            {"boards": [{"id": "starrysky-c2"}]}, {"examples": []},
        ]):
            with self.assertRaisesRegex(RuntimeError, "unknown Board.*missing"):
                ci_host_smoke._build_matrix(
                    Path("ecos"), Path("."), {}, Path("."), ["missing"]
                )


if __name__ == "__main__":
    unittest.main()
