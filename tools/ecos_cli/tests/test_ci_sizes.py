"""Regression contracts for size accounting and non-default CI configurations."""
import json
import tempfile
import unittest
from pathlib import Path

from tools import ci_host_smoke, ci_sizes


class FirmwareSizeTest(unittest.TestCase):
    def test_flash_image_and_allocated_vmas(self):
        artifact = {
            "files": {"bin": {"size": 128}},
            "elf": {
                "memory_regions": [{"name": "flash", "origin": 0, "size": 256},
                                   {"name": "ram", "origin": 1024, "size": 256}],
                "segments": [{"type": 1, "physical_address": 0, "file_size": 120}],
                "sections": [
                    {"name": ".fsbl", "address": 0, "size": 8, "flags": 6},
                    {"name": ".text", "address": 1024, "size": 64, "flags": 6},
                    {"name": ".rodata.str", "address": 103, "size": 16, "flags": 2},
                    {"name": ".data", "address": 1088, "size": 8, "flags": 3},
                    {"name": ".bss", "address": 1096, "size": 16, "flags": 3},
                    {"name": ".fcc_exec", "address": 1112, "size": 32, "flags": 7},
                    {"name": ".debug_info", "address": 0, "size": 300, "flags": 0},
                ],
            },
        }
        self.assertEqual(ci_sizes.measure(artifact), {
            ".text": 64, ".rodata": 16, ".data": 8, ".bss": 16, "flash": 128, "ram": 120,
        })
        payload = [{"name": ".text", "address": 1024, "size": 88, "flags": 6}]
        sizes = ci_sizes.measure(artifact, payload)
        self.assertEqual((sizes["flash"], sizes["ram"], sizes[".rodata"]), (128, 88, 0))
        artifact["elf"]["segments"][0]["physical_address"] = 1024
        self.assertEqual(ci_sizes.measure(artifact)["flash"], 0)

    def test_baseline_matches_by_identity_and_reports_deltas(self):
        row = dict(board="b", example="hello", target="soc", profile="flash", isa="rv32i",
                   abi="ilp32", sizes=dict.fromkeys(ci_sizes.METRICS, 12))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sizes.csv"
            ci_sizes.write_baseline(path, [row, dict(row, example="old")])
            current = [dict(row, sizes=dict(row["sizes"], flash=15, ram=10)), dict(row, profile="mem")]
            stats = ci_sizes.compare_sizes(path, current)
            self.assertEqual((stats["matched"], stats["changed"]), (1, 1))
            self.assertEqual(stats["added"][0][3], "mem")
            self.assertEqual(stats["removed"][0][1], "old")
            self.assertNotIn("size_delta", current[1])
            self.assertIn("+3 | -2", ci_sizes.summary(stats, current))
            ci_sizes.write_baseline(path, [row, row])
            with self.assertRaisesRegex(RuntimeError, "Duplicate"):
                ci_sizes.compare_sizes(path, current)

    def test_variant_rejects_ignored_settings_and_wrong_linkage(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            resolved = project / ".ecos/generated/resolved-project.json"
            resolved.parent.mkdir(parents=True)
            config = {"BOARD_SDRAM_HEAP": "y"}
            resolved.write_text(json.dumps({"configuration": {"values": config},
                                            "build": {"exclusive_heap_owner": None}}))
            record = {"profile": "flash_xip", "example": "hello"}
            artifact = project / "build/artifacts.json"
            artifact.parent.mkdir()
            artifact.write_text(json.dumps({"elf": {"sections": [], "symbols": []}}))
            with self.assertRaisesRegex(RuntimeError, "expected BOARD_SDRAM_HEAP"):
                ci_host_smoke._check_variant(project, record, {"BOARD_SDRAM_HEAP": "n"})
            for symbols, error in (([], "SDRAM"), (["am_main"], "AM entry")):
                artifact.write_text(json.dumps({"elf": {"symbols": symbols}}))
                with self.assertRaisesRegex(RuntimeError, error):
                    ci_host_smoke._check_variant(project, record, config)
