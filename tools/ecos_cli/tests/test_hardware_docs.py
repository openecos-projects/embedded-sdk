"""Keep the hardware reference in sync without requiring any attached devices."""
import re
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from tools import hardware_matrix, hardware_record
from test_workflow import prepare_wlink_project

ROOT = Path(__file__).resolve().parents[3]
DOCS = ROOT / "docs/hardware"


class HardwareDocsTest(unittest.TestCase):
    def test_l5_verdict_matches_requested_run(self):
        runner = ROOT / "components/soc/ysyx-2611/tests/run_verilator.py"
        verify = runpy.run_path(str(runner))["verify_result"]
        line = "[TB][SDK2609] PASS core=0 pll=0"
        verify("boot\n" + line + "\n- Verilog $finish", 0, False)
        verify("[TB][SDK2609] PASS core=9 pll=1", 9, True)
        for output in ("", line.replace("core=0", "core=1"), line.replace("pll=0", "pll=1"),
                       line + "0", line + "\n" + line, "[TB][SDK2609] FAIL\n" + line):
            with self.subTest(output=output), self.assertRaises(SystemExit):
                verify(output, 0, False)

    def test_matrix_is_current_and_native_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            bsp = Path(tmp) / "user-bsp"
            (bsp / "invalid").mkdir(parents=True)
            (bsp / "invalid/ecos-board.yml").write_text("not: [valid", encoding="utf-8")
            with patch.dict("os.environ", ECOS_USER_BSP_ROOT=str(bsp)):
                reference = hardware_matrix.render()
        self.assertNotIn("`am-hello`", reference)
        self.assertEqual(reference, (DOCS / "matrix.md").read_text(encoding="utf-8"),
                         "Regenerate with python3 tools/hardware_matrix.py")

    def test_contribution_tasks_and_suite_matrix(self):
        guide = (DOCS / 'test-contributing.md').read_text(encoding='utf-8')
        matrix = (DOCS / 'matrix.md').read_text(encoding='utf-8')
        suites = matrix.split('## 自动化测试套件', 1)[1]
        manifests = {}
        for path in (ROOT / 'examples').rglob('ecos-example.yml'):
            example = yaml.safe_load(path.read_text(encoding='utf-8'))
            manifests[example['name']] = example
            if 'test' in example:
                cases = ' → '.join(f'`{case}`' for case in example['test']['cases'])
                backends = hardware_matrix.names(example['test']['backends'])
                self.assertIn(f"| `{example['name']}` | {cases} | {backends} |", suites)
        tasks = re.findall(r'^\| ([^ |]+) \| P[012] \| [^|]+ \| ([^|]+) \|', guide, re.MULTILINE)
        self.assertTrue(tasks)
        self.assertEqual(len(tasks), len({key for key, _ in tasks}))
        for key, source in tasks:
            with self.subTest(case=key):
                self.assertRegex(key, r'^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*$')
                if source == '待开发':
                    continue
                entry = re.fullmatch(r'(套件|示例) `([^`]+)`', source)
                self.assertIsNotNone(entry, source)
                self.assertIn(entry[2], manifests)
                self.assertEqual(entry[1] == '套件', 'test' in manifests[entry[2]])

    def test_local_references_ship_in_release(self):
        manifest = hardware_matrix.sdk_manifest.load_manifest(ROOT)
        included = hardware_matrix.sdk_manifest.release_paths(manifest)
        excluded = hardware_matrix.sdk_manifest.release_excludes(manifest)
        for page in DOCS.glob("*.md"):
            for link in re.findall(r"\]\(([^)#]+)(?:#[^)]*)?\)", page.read_text(encoding="utf-8")):
                if "://" in link:
                    continue
                with self.subTest(page=page.name, link=link):
                    path = (page.parent / link).resolve()
                    self.assertTrue(path.is_file(), path)
                    relative = path.relative_to(ROOT)
                    self.assertTrue(any(relative.is_relative_to(p) for p in included))
                    self.assertFalse(any(relative.is_relative_to(p) for p in excluded))

    def test_record_is_unmeasured_and_rejects_modified_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, app, _ = prepare_wlink_project(Path(tmp))
            record = hardware_record.draft(app, "BOOT-TX", "hex")
            self.assertEqual(record["status"], "BLOCKED")
            self.assertIsNone(record["evidence_level"])
            self.assertTrue(record["image"]["path"].endswith(".hex"))
            (app / record["image"]["path"]).write_bytes(b"invalid")
            with self.assertRaises(hardware_record.artifacts.ArtifactManifestError):
                hardware_record.draft(app, "BOOT-TX", "hex")
