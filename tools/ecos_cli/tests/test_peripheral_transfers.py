"""Run real peripherals and BSP code against host register/serial models."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from host_compile import compiler_flags


ROOT = Path(__file__).resolve().parents[3]
CC = shutil.which("cc") or shutil.which("gcc") or shutil.which("cl")


@unittest.skipUnless(CC, "a host C compiler is required")
class PeripheralClockAndTransferTest(unittest.TestCase):
    def run_model(self, includes, sources, defines=(), mock_soc=None):
        with tempfile.TemporaryDirectory(prefix="ecos-peripheral-") as work:
            folder = Path(work)
            executable = folder / "test.exe"
            if mock_soc:
                shutil.copyfile(ROOT / "drivers/i2c/tests/mock_i2c_soc.h", folder / mock_soc)
            include_dirs = [folder, ROOT / "components/core/include", *(ROOT / i for i in includes)]
            flags = [f"-I{path}" for path in include_dirs] + [f"-D{flag}" for flag in defines]
            inputs = [ROOT / "components/core/src/error.c", *(ROOT / s for s in sources)]
            if Path(CC).stem.lower() == "cl":
                # Each driver and its HAL share a basename. Keep distinct object files.
                objects = []
                for i, source in enumerate(inputs):
                    obj = f"model{i}.obj"
                    subprocess.run(
                        [CC, "/nologo", "/utf-8", "/std:c11", "/O2", *flags,
                         "/c", str(source), f"/Fo{obj}"], cwd=folder, check=True,
                    )
                    objects.append(obj)
                command = [CC, "/nologo", *objects, f"/Fe{executable}"]
            else:
                command = [CC, *compiler_flags("c11", strict=True), *flags,
                           *(str(p) for p in inputs), "-o", str(executable)]
            subprocess.run(command, cwd=folder, check=True)
            subprocess.run([str(executable)], cwd=folder, check=True, timeout=15)

    def test_ch32v103_clock_ownership_and_bounds(self):
        peripherals = ("rcu", "uart", "spi", "i2c")
        self.run_model(
            ["components/soc/ch32v103/include", "drivers/gpio/include",
             *(f"drivers/{p}/include" for p in peripherals),
             *(f"hal/{p}/include" for p in peripherals)],
            [*(f"drivers/{p}/src/{p}.c" for p in peripherals),
             *(f"components/soc/ch32v103/hal/{p}/{p}.c" for p in peripherals),
             "components/soc/ch32v103/tests/test_clock.c"],
            defines=["ECOS_CH32V103_CLOCK_TEST"],
        )

    def test_i2c_arbitration_edges(self):
        for target, header, flags in (
            ("ysyx-2512-1", "ysyx_2512_1_soc.h", []),
            ("ysyx-2512-2", "ysyx_2512_2_soc.h", []),
            ("legacy-common", "legacy_soc.h", []),
            ("ysyx-2611", "ysyx_2611_soc.h", ["TEST_I2C_DONE"]),
            ("cl1-2512", "cl1_2512_soc.h", ["TEST_I2C_DONE_TIP"]),
        ):
            with self.subTest(target=target):
                source = "i2c.c" if target == "legacy-common" else "i2c/i2c.c"
                self.run_model(
                    ["drivers/i2c/include", "hal/i2c/include"],
                    ["drivers/i2c/src/i2c.c", f"components/soc/{target}/hal/{source}",
                     "drivers/i2c/tests/test_i2c_status.c"],
                    defines=flags, mock_soc=header,
                )

    def test_bsp_console_writes_spans_and_retries(self):
        self.run_model(
            ["boards/include", "drivers/uart/include", "hal/uart/include"],
            ["drivers/uart/src/uart.c", "boards/StarrySkyL4_C1/bsp/console.c",
             "drivers/uart/tests/test_console_write.c"],
        )
