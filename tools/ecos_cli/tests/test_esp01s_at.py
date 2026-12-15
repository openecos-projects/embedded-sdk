import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from host_compile import compiler_flags, linker_flags


SDK_ROOT = Path(__file__).parents[3]
HOST_CC = shutil.which("cc")


@unittest.skipUnless(HOST_CC, "a host C compiler is required")
class Esp01sAtTest(unittest.TestCase):
    def test_handshake_response_parsing_and_timeouts(self):
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / "esp01s-at-test"
            device = SDK_ROOT / "devices/esp01s_at"
            command = [
                HOST_CC,
                *compiler_flags("c11", strict=True),
                *linker_flags(),
                "-I",
                str(SDK_ROOT / "components/core/include"),
                "-I",
                str(SDK_ROOT / "drivers/uart/include"),
                "-I",
                str(SDK_ROOT / "drivers/timer/include"),
                "-I",
                str(device / "include"),
                str(device / "src/ecos_esp01s_at.c"),
                str(device / "tests/test_esp01s_at.c"),
                "-o",
                str(executable),
            ]
            subprocess.run(command, check=True, capture_output=True, text=True)
            subprocess.run(
                [str(executable)], check=True, capture_output=True, text=True, timeout=5
            )


if __name__ == "__main__":
    unittest.main()
