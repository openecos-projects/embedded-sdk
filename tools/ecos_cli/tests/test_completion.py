import os
import shutil
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path


SOURCE_ROOT = Path(__file__).parents[1] / "src"
sys.path.insert(0, str(SOURCE_ROOT))

from ecos_cli import completion  # noqa: E402
from ecos_cli.cli import ExitCode, main  # noqa: E402


class CompletionTest(unittest.TestCase):
    def test_generates_all_supported_shells(self):
        self.assertIn("list", completion.PROJECT_COMMANDS)
        for shell in completion.SUPPORTED_SHELLS:
            with self.subTest(shell=shell):
                generated = completion.generate(shell)
                self.assertTrue(generated.endswith("\n"))
                self.assertIn("toolchain", generated)
                self.assertIn("project", generated)
                self.assertIn("build", generated)
                self.assertIn("menuconfig", generated)
                self.assertIn("clean", generated)
                self.assertIn("doctor", generated)
                self.assertIn("create", generated)
                self.assertIn("set-board", generated)
                self.assertIn("set-target", generated)
                self.assertIn("set-profile", generated)
                self.assertIn("explain", generated)
                self.assertIn("info", generated)
                self.assertIn("board", generated)
                self.assertIn("target", generated)
                self.assertIn("component", generated)
                self.assertIn("driver", generated)
                self.assertIn("device", generated)
                self.assertIn("schema", generated)
                self.assertIn("describe", generated)
                self.assertIn("validate", generated)
                self.assertIn("uninstall", generated)
                for name in ("available", "update", "self", "migrate", "rollback", "sha256", "allow-pinned",
                             "details", "with-cli"):
                    self.assertIn(name, generated)
                self.assertIn("-l name" if shell == "fish" else "--name", generated)
                self.assertIn("-l example" if shell == "fish" else "--example", generated)
                self.assertIn("completion", generated)
                self.assertIn("powershell", generated)
                self.assertNotIn("init_project", generated)
                self.assertNotIn("set_board", generated)

    def test_cli_emits_sourceable_completion_without_log_prefix(self):
        output = StringIO()
        with redirect_stdout(output):
            result = main(["completion", "bash"])

        self.assertEqual(result, ExitCode.OK)
        self.assertIn("complete -F _ecos_complete ecos", output.getvalue())
        self.assertNotIn("ECOS-INFO", output.getvalue())

    @unittest.skipUnless(
        os.name != "nt" and shutil.which("bash"),
        "a POSIX bash is required",
    )
    def test_bash_completion_has_valid_syntax(self):
        result = subprocess.run(
            ["bash", "-n"],
            input=completion.generate("bash"),
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("zsh"), "zsh is not installed")
    def test_zsh_completion_has_valid_syntax(self):
        result = subprocess.run(
            ["zsh", "-n"],
            input=completion.generate("zsh"),
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
