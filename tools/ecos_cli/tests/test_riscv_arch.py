"""Check architecture instruction gates using the SDK compiler and real Target ISAs."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

SDK = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(SDK / "tools/ecos_cli/src"))
from ecos_cli import toolchain  # noqa: E402


class RiscVArchitectureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        status = toolchain.compatible_installation_status(
            toolchain.load_manifest(), toolchain.default_prefix(), toolchain.detect_host(),
            legacy_roots=(toolchain.legacy_prefix(),),
        )
        if status["state"] != "installed":
            raise unittest.SkipTest("requires managed RISC-V GCC")
        cls.cc = status["compiler"]["path"]
        (SDK / "testdir").mkdir(exist_ok=True)

    def compile(self, march, abi, source, opt="-Os", reject=None):
        with tempfile.TemporaryDirectory(dir=SDK / "testdir") as tmp:
            output = Path(tmp) / "probe.s"
            result = subprocess.run([
                self.cc, f"-march={march}", f"-mabi={abi}", opt, "-std=c11", "-ffreestanding",
                "-Wall", "-Wextra", "-Werror", "-Iarch/riscv/include", "-S", "-x", "c", "-", "-o", output,
            ], cwd=SDK, text=True, input='#include "ecos/arch/riscv.h"\n' + source, capture_output=True)
            if reject:
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(reject, result.stderr)
                return
            self.assertEqual(result.returncode, 0, result.stderr)
            return output.read_text(encoding="utf-8")

    def test_isa_matrix(self):
        # F/D implies Zicsr under the pinned compiler, even without an explicit suffix.
        features = {
            "rv32e": (1, 0, 0, 0), "rv32im": (0, 0, 0, 0),
            "rv64ifd_zifencei": (0, 1, 1, 0), "rv32imc_zicsr_zifencei": (0, 1, 1, 0),
            "rv32imac_zicsr_zifencei": (0, 1, 1, 1),
            "rv32i_zifencei": (0, 0, 1, 0), "rv64i_zicsr": (0, 1, 0, 0),
        }
        targets = {("rv32i_zifencei", "ilp32"), ("rv64i_zicsr", "lp64")}
        for path in (SDK / "components/soc").glob("*/ecos-soc.yml"):
            cpu = yaml.safe_load(path.read_text(encoding="utf-8"))["cpu"]
            targets.add((cpu["march"], cpu["abi"]))
        for march, abi in sorted(targets):
            embedded, csr, fence_i, atomic = features[march]
            source = f'''
_Static_assert(ECOS_RISCV_XLEN == {march[2:4]}, "XLEN");
_Static_assert(ECOS_RISCV_EMBEDDED == {embedded}, "base");
_Static_assert(ECOS_RISCV_HAS_ZICSR == {csr}, "Zicsr");
_Static_assert(ECOS_RISCV_HAS_ZIFENCEI == {fence_i}, "Zifencei");
_Static_assert(ECOS_RISCV_HAS_ATOMIC == {atomic}, "A");
void probe(void) {{
    ecos_riscv_compiler_barrier();
    ecos_riscv_memory_fence();
    ecos_riscv_io_fence();
#if ECOS_RISCV_HAS_ZIFENCEI
    ecos_riscv_fence_i();
#endif
#if ECOS_RISCV_HAS_ZICSR
    ecos_riscv_irq_state_t state = ecos_riscv_irq_save();
    ecos_riscv_irq_restore(state);
#endif
}}
'''
            for opt in ("-O0", "-Os"):
                with self.subTest(march=march, opt=opt):
                    assembly = self.compile(march, abi, source, opt)
                    self.assertIn("fence rw, rw", assembly)
                    self.assertIn("fence iorw, iorw", assembly)
                    self.assertEqual("fence.i" in assembly, bool(fence_i))
                    self.assertEqual("mstatus" in assembly, bool(csr))
                    self.assertNotIn("ecos_riscv_", assembly)

    def test_unavailable_instructions_are_not_exposed(self):
        for march, abi, function in (("rv32e", "ilp32e", "ecos_riscv_irq_save"),
                                     ("rv32im", "ilp32", "ecos_riscv_fence_i"),
                                     ("rv32i_zifencei", "ilp32", "ecos_riscv_mstatus_read"),
                                     ("rv64i_zicsr", "lp64", "ecos_riscv_fence_i")):
            with self.subTest(march=march):
                self.compile(march, abi, f"void probe(void) {{ {function}(); }}", reject=function)
