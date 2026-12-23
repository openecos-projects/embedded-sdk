"""Check that selecting the optional AM environment only affects AM firmware."""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

from test_ch32v103_build import build_dependencies_ready
from ecos_cli.artifacts import inspect_elf
from ecos_cli.cli import main
from ecos_cli import sdk_manifest


SDK = Path(__file__).resolve().parents[3]
AM = SDK / "environments/abstract-machine"


class EnvironmentTest(unittest.TestCase):
    def test_release_keeps_environment_root_without_am(self):
        manifest = sdk_manifest.load_manifest(SDK)
        self.assertIn("environments", sdk_manifest.release_paths(manifest))
        self.assertIn("environments/abstract-machine", sdk_manifest.release_excludes(manifest))
        self.assertTrue((SDK / "environments/README.md").is_file())

    def cli(self, *args, success=True):
        output = StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            result = main(["--sdk", str(SDK), *args, "--format", "json"])
        self.assertEqual(result == 0, success, output.getvalue())
        return json.loads(output.getvalue())

    def test_am_example_requires_submodule_and_compatible_board(self):
        present = (AM / "ecos-component.yml").is_file()
        result = self.cli("project", "create", "am-hello", "--dry-run",
                          "--board", "starrysky-l4-c2", success=present)
        if not present:
            self.assertEqual(result["diagnostics"][0]["code"], "ECOS_PROJECT_EXAMPLE_NOT_FOUND")
        else:
            error = self.cli("project", "create", "am-hello", "--dry-run",
                             "--board", "starrysky-c1", success=False)
            self.assertEqual(error["diagnostics"][0]["code"], "ECOS_PROJECT_CAPABILITY_MISMATCH")

    @unittest.skipUnless(sys.platform == "linux" and build_dependencies_ready(),
                         "requires Linux and managed RISC-V build tools")
    def test_native_and_am_entry_points(self):
        workspace = SDK / "testdir"
        workspace.mkdir(exist_ok=True)
        examples = ["hello"]
        if (AM / "ecos-component.yml").is_file():
            examples.append("am-hello")
        for example in examples:
            with self.subTest(example=example), tempfile.TemporaryDirectory(dir=workspace) as tmp:
                self.cli("project", "create", example, "--path", tmp, "--board", "starrysky-l4-c2")
                project = Path(tmp) / example
                self.cli("build", "--project", str(project))
                build = project / "build"
                symbols = inspect_elf(build / "retrosoc_fw.elf")["symbols"]
                self.assertEqual(symbols["main"], symbols["_text_op"])
                self.assertEqual("am_main" in symbols, example == "am-hello")
                if (example == "am-hello" and importlib.util.find_spec("unicorn")
                        and importlib.util.find_spec("elftools")):
                    subprocess.run([
                        sys.executable, str(AM / "tests/l4_elf.py"), str(build / "retrosoc_fw.elf"),
                    ], check=True, timeout=30)
                commands = json.loads((build / "compile_commands.json").read_text(encoding="utf-8"))
                for item in commands:
                    source = Path(item["file"]).resolve()
                    self.assertEqual("-Dmain=am_main" in item["command"],
                                     example == "am-hello" and source == project / "main.c")
                    if example == "hello":
                        self.assertFalse(source.is_relative_to(AM))
