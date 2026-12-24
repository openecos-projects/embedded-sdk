import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SDK_ROOT = Path(__file__).parents[3]
sys.path.insert(0, str(SDK_ROOT / "tools/ecos_cli/src"))
from ecos_cli.configuration import _bsp_resources_header  # noqa: E402

CORE_ROOT = SDK_ROOT / "components" / "core"
HOST_CC = shutil.which("cc")


@unittest.skipUnless(HOST_CC, "a host C compiler is required")
class CoreRuntimeTest(unittest.TestCase):
    def compile_and_run(
        self, descriptions: int, source_location: int = 0, log_level: int = 1
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / "core-runtime-test"
            command = [
                HOST_CC,
                "-std=c11",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-pedantic",
                f"-DCONFIG_ECOS_LOG_LEVEL={log_level}",
                "-DCONFIG_ECOS_LOG_BUFFER_SIZE=256",
                "-DCONFIG_ECOS_LOG_COLOR=0",
                f"-DCONFIG_ECOS_LOG_SOURCE_LOCATION={source_location}",
                f"-DCONFIG_ECOS_ERROR_DESCRIPTIONS={descriptions}",
                "-I",
                str(CORE_ROOT / "include"),
                str(CORE_ROOT / "src" / "error.c"),
                str(CORE_ROOT / "src" / "log.c"),
                str(CORE_ROOT / "tests" / "test_core_runtime.c"),
                "-o",
                str(executable),
            ]
            subprocess.run(command, check=True, capture_output=True, text=True)
            subprocess.run(
                [str(executable)], check=True, capture_output=True, text=True
            )

    def test_error_descriptions_enabled(self):
        self.compile_and_run(1)

    def test_error_descriptions_disabled(self):
        self.compile_and_run(0)

    def test_source_location_enabled(self):
        self.compile_and_run(1, source_location=1, log_level=0)

    def test_stdio_without_console(self):
        libc = SDK_ROOT / "components" / "libc"
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / "stdio-test"
            subprocess.run([
                HOST_CC, "-std=c11", "-Wall", "-Wextra", "-Werror", "-fno-builtin",
                "-I", str(libc / "include"),
                str(libc / "src" / "stdio.c"), str(libc / "src" / "stdio_port.c"),
                str(libc / "src" / "string.c"), str(libc / "tests" / "test_stdio.c"),
                "-o", str(executable),
            ], check=True)
            subprocess.run([str(executable)], check=True)

    def test_bsp_console_installs_writers(self):
        workspace = SDK_ROOT / "testdir"
        workspace.mkdir(exist_ok=True)
        for port in (0, 1, 2):
            with self.subTest(port=port), tempfile.TemporaryDirectory(dir=workspace) as directory:
                board = {"resources": {"console": {"driver": "driver-uart", "instance": port}}}
                header = Path(directory) / "ecos/bsp_resources.h"
                header.parent.mkdir()
                header.write_text(_bsp_resources_header(board, {"console"}), encoding="utf-8")
                self.compile_console(directory, port)

    def compile_console(self, directory, port):
        console = SDK_ROOT / "boards/common/console.c"
        executable = Path(directory) / "console-integration-test"
        command = [
            HOST_CC, "-I", directory, f"-DEXPECTED_UART={port}",
            "-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic",
            "-DCONFIG_ECOS_LOG_LEVEL=0", "-DCONFIG_ECOS_LOG_SOURCE_LOCATION=0",
            "-I", str(CORE_ROOT / "include"),
            "-I", str(SDK_ROOT / "boards/include"),
            "-I", str(SDK_ROOT / "drivers/uart/include"),
            str(CORE_ROOT / "src/error.c"), str(CORE_ROOT / "src/log.c"),
            # Prefer the host's assert.h over the SDK's firmware assertions.
            "-iquote", str(SDK_ROOT / "components/libc/include"), "-fno-builtin",
            str(SDK_ROOT / "components/libc/src/stdio.c"),
            str(SDK_ROOT / "components/libc/src/stdio_port.c"),
            str(console), str(CORE_ROOT / "tests/test_console_integration.c"),
            "-o", str(executable),
        ]
        subprocess.run(command, check=True)
        subprocess.run([str(executable)], check=True, timeout=10)


if __name__ == "__main__":
    unittest.main()
