"""Run bare-metal heap and libc contracts without overriding the host's runtime."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from host_compile import compiler_flags


SDK_ROOT = Path(__file__).parents[3]
HOST_CC = shutil.which("cc")


@unittest.skipUnless(HOST_CC, "a host C compiler is required")
class RuntimeBoundsTest(unittest.TestCase):
    def compile_and_run(self, *args):
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / "runtime-bounds"
            command = [
                HOST_CC,
                *compiler_flags("c11", strict=True),
                "-fno-builtin",
                *args,
                "-o",
                str(executable),
            ]
            subprocess.run(command, cwd=SDK_ROOT, check=True)
            subprocess.run([str(executable)], cwd=directory, check=True, timeout=10)

    def test_pool_and_request_bounds(self):
        self.compile_and_run(
            "-Icomponents/core/include",
            "-Icomponents/heap/include",
            "components/heap/src/heap.c",
            "components/heap/tests/test_heap.c",
        )

    def test_libc_format_and_strings(self):
        symbols = (
            "printf vprintf puts snprintf vsnprintf memcpy memset memcmp memmove "
            "strlen strchr strcmp strcpy strncpy strncmp"
        )
        self.compile_and_run(
            "-Icomponents/libc/include",
            "-Ihal/sys_uart",
            *(f"-D{name}=sdk_{name}" for name in symbols.split()),
            "components/libc/src/stdio.c",
            "components/libc/src/string.c",
            "components/libc/tests/test_libc.c",
        )
