"""Guard the public HAL layout and prevent legacy dependencies."""

import re
import shutil
import subprocess
import unittest
from pathlib import Path

import yaml


SDK = Path(__file__).resolve().parents[3]
HAL = SDK / "hal"
C_COMPILER = shutil.which("cc") or shutil.which("riscv-none-elf-gcc")
CPP_COMPILER = shutil.which("c++") or shutil.which("riscv-none-elf-g++")


class HalContractTest(unittest.TestCase):
    def test_no_module_root_headers(self):
        self.assertEqual(sorted(HAL.glob("*/*.h")), [])

    def test_no_legacy_timer_wrappers(self):
        legacy = re.compile(r"\b(?:hal_delay_(?:us|ms|s)|hal_sys_tick_init|hal_get_sys_tick|delay_ms)\s*\(")
        for path in (SDK / "components/soc").glob("*/hal/timer/timer.c"):
            self.assertNotRegex(path.read_text(encoding="utf-8"), legacy, str(path))

    def test_target_include_paths_do_not_expose_hal_roots(self):
        for manifest in (SDK / "components/soc").glob("*/ecos-soc.yml"):
            build = yaml.safe_load(manifest.read_text(encoding="utf-8"))["build"]
            paths = list(build.get("include_dirs", []))
            for group in build.get("capability_include_dirs", {}).values():
                paths.extend(group)
            for entry in paths:
                directory = (manifest.parent / entry).resolve()
                self.assertNotEqual(directory.parent, HAL, f"{manifest}: {entry}")

    def test_no_legacy_hal_includes(self):
        legacy = re.compile(r'^\s*#\s*include\s*[<"](?:[^">]*/)?hal_\w+\.h[">]', re.M)
        for folder in ("components", "drivers", "examples", "devices", "boards", "hal"):
            for path in (SDK / folder).rglob("*.[ch]"):
                relative = path.relative_to(SDK).as_posix()
                self.assertNotRegex(path.read_text(encoding="utf-8"), legacy, relative)

    def check_headers(self, compiler, language, standard):
        headers = sorted(HAL.glob("*/include/ecos/hal/*.h"))
        self.assertTrue(headers)
        includes = [f"-I{SDK / 'components/core/include'}"]
        includes.extend(f"-I{path}" for path in sorted(HAL.glob("*/include")))
        for group in [[header] for header in headers] + [headers]:
            with self.subTest(header=group[0].name if len(group) == 1 else "all"):
                source = ''.join(f'#include <ecos/hal/{h.name}>\n' for h in group)
                subprocess.run([compiler, "-x", language, f"-std={standard}", "-fsyntax-only",
                                "-Wall", "-Wextra", "-Werror", *includes, "-"],
                               input=source, text=True, check=True)

    @unittest.skipUnless(C_COMPILER, "a C compiler is required")
    def test_c_headers(self):
        self.check_headers(C_COMPILER, "c", "c11")

    @unittest.skipUnless(CPP_COMPILER, "a C++ compiler is required")
    def test_cpp_headers(self):
        self.check_headers(CPP_COMPILER, "c++", "c++17")
