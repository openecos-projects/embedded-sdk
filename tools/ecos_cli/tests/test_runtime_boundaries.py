"""Host-side boundary cases also covered in freestanding RV32/RV64 runs."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from host_compile import compiler_flags

SDK = Path(__file__).resolve().parents[3]
CC = shutil.which("cc")


@unittest.skipUnless(CC, "requires host C compiler")
class RuntimeBoundaryTest(unittest.TestCase):
    def run_case(self, *flags):
        workspace = SDK / "testdir"
        workspace.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=workspace) as tmp:
            exe = Path(tmp) / "runtime-test"
            subprocess.run([CC, *compiler_flags("gnu11"), "-Wall", "-Wextra", "-fno-builtin",
                            *flags, "-o", str(exe)], cwd=SDK, check=True)
            subprocess.run([str(exe)], check=True, timeout=10)

    def test_scheduler(self):
        for idle in (0, 1):
            with self.subTest(idle=idle):
                self.run_case("-Icomponents/LightCoroutine/include", "-Icomponents/core/include",
                              "-DCONFIG_COMPONENT_COROUTINE=1", "-DCONFIG_COMPONENT_COROUTINE_MAX_TASK_NUM=3",
                              f"-DCONFIG_COMPONENT_COROUTINE_USE_IDLE_TASK={idle}",
                              "components/LightCoroutine/src/coroutine.c", "components/core/src/log.c",
                              "components/core/src/error.c", "components/LightCoroutine/tests/test_scheduler.c")

    def test_shell_dispatch(self):
        self.run_case("-Icomponents/letter-shell/include", "-Icomponents/core/include", "-Iboards/include",
                      "-DSHELL_PARAMETER_MAX_NUMBER=16", "components/letter-shell/src/shell_ext.c",
                      "components/letter-shell/tests/test_dispatch.c")

    def test_heap(self):
        self.run_case("-O2", "-DHEAP_STRESS_STEPS=100000", "-Icomponents/core/include",
                      "-Icomponents/heap/include", "components/heap/src/heap.c",
                      "components/heap/tests/test_heap.c")

    def test_time(self):
        for flags in ([], ["-DECOS_HAS_MONOTONIC_TIME=1"]):
            with self.subTest(flags=flags):
                self.run_case(*flags, "-Icomponents/core/include", "-Ihal/time/include",
                              "components/time/src/time.c", "components/core/tests/test_time.c")

    def test_runner(self):
        self.run_case("-Werror", "-Icomponents/test/include", "-Icomponents/heap/include",
                      "-Icomponents/core/include", "components/test/tests/test_runner.c",
                      "components/test/src/test.c", "components/heap/src/heap.c")

    def test_string(self):
        self.run_case("-Icomponents/libc/include", "components/libc/src/string.c",
                      "components/libc/tests/test_string.c")
