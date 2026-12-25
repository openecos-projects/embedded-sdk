"""Check L4 boot addresses, ELF permissions and the Flash image consumed by the loader."""

import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

SDK = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(SDK / "tools/ecos_cli/src"))
from ecos_cli import artifacts, toolchain  # noqa: E402

FLASH = 0x30000000
PSRAM = 0xC0000000
TARGETS = ("ysyx-2512-1", "ysyx-2512-2")


def check_layout(test, path):
    elf = artifacts.inspect_elf(path)
    image = path.with_suffix(".bin").read_bytes()
    symbols = elf["symbols"]
    test.assertEqual(elf["entry"], FLASH)
    test.assertEqual(symbols["_start"], FLASH)
    test.assertEqual(symbols["_ssbl_op"], PSRAM)
    test.assertEqual(symbols["_second_bootloader"], PSRAM)
    test.assertEqual(symbols["_text_op"], symbols["main"])
    test.assertEqual([seg["flags"] for seg in elf["segments"]], [5, 5, 4, 6])

    # inspect_elf returns only PT_LOAD. Also require an explicit non-executable GNU stack.
    raw = path.read_bytes()
    phoff = struct.unpack_from("<I", raw, 28)[0]
    stride, count = struct.unpack_from("<HH", raw, 42)
    headers = [struct.unpack_from("<8I", raw, phoff + i * stride) for i in range(count)]
    test.assertEqual([ph[6] for ph in headers if ph[0] == 0x6474E551], [6])
    test.assertTrue(any(s["name"] == ".riscv.attributes" for s in elf["sections"]))

    stack = next(s for s in elf["sections"] if s["name"] == ".stack")
    test.assertEqual(stack["type"], artifacts.SHT_NOBITS)
    test.assertEqual(stack["address"], (symbols["_bss_ed"] + 4095) & ~4095)
    test.assertEqual(stack["size"], 1024 * 1024)
    test.assertEqual(symbols["_stack_size"], stack["size"])
    test.assertEqual(symbols["_stack_bottom"], stack["address"])
    test.assertEqual(symbols["_stack_top"], stack["address"])
    test.assertEqual(symbols["_stack_pointer"], stack["address"] + stack["size"])
    test.assertEqual(symbols["_heap_start"], symbols["_stack_pointer"])
    test.assertEqual(symbols["_heap_end"], PSRAM + 8 * 1024 * 1024)
    test.assertEqual(symbols["_heap_size"], symbols["_heap_end"] - symbols["_heap_start"])
    for segment in elf["segments"]:
        test.assertLessEqual(segment["virtual_address"] + segment["memory_size"], stack["address"])

    owners = {".fsbl": 0, ".ssbl": 1, ".text": 1, ".rodata": 2, ".data": 3, ".bss": 3}
    end = FLASH
    for section in elf["sections"]:
        if not section["flags"] & artifacts.SHF_ALLOC or not section["size"]:
            continue
        name, address, size = section["name"], section["address"], section["size"]
        if name == ".stack":
            continue
        test.assertIn(name, owners)
        segment = elf["segments"][owners[name]]
        delta = address - segment["virtual_address"]
        test.assertGreaterEqual(delta, 0, name)
        test.assertLessEqual(delta + size, segment["memory_size"], name)
        if name != ".fsbl":
            test.assertEqual(symbols[f"_{name[1:]}_op"], address)
            test.assertEqual(symbols[f"_{name[1:]}_ed"], address + size)
        if name == ".bss":
            test.assertEqual(section["type"], artifacts.SHT_NOBITS)
            continue
        test.assertLessEqual(delta + size, segment["file_size"], name)
        lma = segment["physical_address"] + delta
        test.assertGreaterEqual(lma, end, name)
        if name != ".fsbl":
            test.assertEqual(symbols[f"_{name[1:]}_start"], lma)
        offset = section["offset"]
        test.assertEqual(image[lma - FLASH:lma - FLASH + size], raw[offset:offset + size], name)
        end = lma + size
    test.assertEqual(len(image), end - FLASH)


class L4LinkerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            manifest = toolchain.load_manifest()
            host = toolchain.detect_host()
            status = toolchain.compatible_installation_status(
                manifest, toolchain.default_prefix(), host, legacy_roots=(toolchain.legacy_prefix(),)
            )
        except toolchain.ToolchainError as exc:
            raise unittest.SkipTest(str(exc)) from exc
        if status["state"] != "installed":
            raise unittest.SkipTest("SDK RISC-V toolchain is not installed")
        cls.cc = toolchain.compiler_path(Path(status["root"]), manifest, host)
        cls.objcopy = cls.cc.with_name(cls.cc.name.replace("gcc", "objcopy"))

    def link(self, target, source, *, expected_error=None):
        root = SDK / "components/soc" / target
        build = yaml.safe_load((root / "ecos-soc.yml").read_text(encoding="utf-8"))["build"]
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        work = Path(temporary.name)
        (work / "main.c").write_text(source, encoding="utf-8")
        elf = work / "test.elf"
        result = subprocess.run([
            self.cc, "-march=rv32e", "-mabi=ilp32e", "-nostdlib", "-ffreestanding",
            "-ffunction-sections", "-fdata-sections", "-O0", "-Wl,-z,noexecstack",
            "-Wl,--gc-sections", "-T", root / build["linker_script"],
            "-I", SDK / "components/core/include", SDK / "components/core/src/runtime.c",
            SDK / "arch/riscv/startup/runtime.S",
            root / build["startup"], root / build["loader"], "main.c", "-o", elf,
        ], cwd=work, text=True, capture_output=True)
        if expected_error:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(expected_error, result.stderr)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("RWX", result.stderr)
        subprocess.run([self.objcopy, "-S", "-O", "binary", elf, elf.with_suffix(".bin")],
                       cwd=work, check=True)
        check_layout(self, elf)

    def test_empty_sections(self):
        for variables, expression in [("", "0"), ("volatile int b;", "b"),
                                      ("volatile int d = 1;", "d")]:
            with self.subTest(variables=variables):
                self.link(TARGETS[0], variables + "int main(void) {return " + expression + ";}")

    def test_aligned_data(self):
        self.link(TARGETS[1], '''
const char text[] __attribute__((aligned(32))) = "1234567";
volatile int index __attribute__((aligned(16))) = 1;
volatile char buffer[4097] __attribute__((aligned(32)));
int main(void) { buffer[index] = text[index]; return buffer[index]; }
''')

    def test_aligned_entry_and_flash_capacity(self):
        for target in TARGETS:
            with self.subTest(target=target):
                self.link(target, "int __attribute__((aligned(32))) main(void) { return 0; }")
                # Fill the retained Flash-only boot section, leaving no room for the image.
                self.link(target, r'''
__asm__(".pushsection entry.boot,\"ax\"\n.space 16777216\n.popsection");
int main(void) { return 0; }
''', expected_error="Flash image exceeds Flash capacity")

    def test_stack_overflow_rejected(self):
        self.link(TARGETS[0], '''
volatile char buffer[7 * 1024 * 1024];
int main(void) { return buffer[0]; }
''', expected_error="Data and stack exceed PSRAM capacity")

    def test_near_capacity(self):
        self.link(TARGETS[1], '''
volatile char buffer[7 * 1024 * 1024 - 4096];
int main(void) { return buffer[0]; }
''')

    def test_unexpected_allocated_section(self):
        with self.assertRaisesRegex(AssertionError, r"\.unexpected"):
            self.link(TARGETS[0], '''
volatile int extra __attribute__((section(".unexpected"))) = 1;
int main(void) { return extra; }
''')

    def test_flash_image_and_permissions(self):
        for target in TARGETS:
            for padding in (0, 4):
                with self.subTest(target=target, padding=padding):
                    self.link(target, f'''
const char message[] __attribute__((aligned(8))) = "abcde";
volatile const char * volatile pointer = message;
volatile int value;
int main(void) {{
    __asm__ volatile (".space {padding}");
    value = *pointer;
    return value;
}}
''')
