"""Build portable C suites or execute an existing firmware without flashing it."""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .. import artifacts
from .protocol import MAX_OUTPUT


def compile_host(context, example: dict, directory: Path) -> Path:
    compiler = os.environ.get("CC") or shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    if not compiler:
        raise OSError("host tests need a C11 compiler (cc, gcc or clang)")
    components = context.resource("components")
    exe = directory / ("runner.exe" if os.name == "nt" else "runner")
    command = [compiler, "-std=c11", "-Wall", "-Wextra", "-DECOS_TEST_HOST=1",
               f"-I{components}/test/include", f"-I{components}/core/include",
               *(f"-I{path}" for path in example["include_dirs"]),
               *(f"-D{define}" for define in example["defines"]),
               str(components / "test/src/test.c"), str(components / "core/src/error.c"),
               *example["sources"], "-o", str(exe)]
    subprocess.run(command, check=True, stdout=2, timeout=120)
    return exe


def run_host(exe: Path, timeout: float) -> tuple[int, bytes]:
    with tempfile.TemporaryFile() as output:
        proc = subprocess.run([str(exe)], cwd=exe.parent, stdin=subprocess.DEVNULL,
                              stdout=output, stderr=subprocess.STDOUT, timeout=timeout)
        output.seek(0)
        return proc.returncode, output.read(MAX_OUTPUT + 1)


def run_unicorn(elf_path: Path, timeout: float) -> tuple[int, bytes]:
    """Enter main at runtime addresses. Replace console init and the final byte sink."""
    try:
        from unicorn import Uc, UcError, UC_ARCH_RISCV, UC_HOOK_CODE, UC_MODE_RISCV32, UC_MODE_RISCV64
        from unicorn.riscv_const import (UC_RISCV_REG_A0, UC_RISCV_REG_A1, UC_RISCV_REG_GP,
                                         UC_RISCV_REG_PC, UC_RISCV_REG_RA, UC_RISCV_REG_SP)
    except ImportError as exc:
        raise OSError("Unicorn backend requires the optional unicorn Python package") from exc

    elf = artifacts.inspect_elf(elf_path)
    symbols = elf["symbols"]
    for name in ("main", "bsp_console_init", "ecos_stdio_write"):
        if name not in symbols:
            raise ValueError(f"missing Unicorn entry or console symbol: {name}")
    output = bytearray()
    stop = 0x50000000

    def intercept(cpu, address, size, user):
        count = 0
        if address == symbols["ecos_stdio_write"]:
            count = cpu.reg_read(UC_RISCV_REG_A1)
            if count > MAX_OUTPUT - len(output):
                raise ValueError("emulated output exceeds 64 KiB")
            if count:
                output.extend(cpu.mem_read(cpu.reg_read(UC_RISCV_REG_A0), count))
        cpu.reg_write(UC_RISCV_REG_A0, count)
        cpu.reg_write(UC_RISCV_REG_PC, cpu.reg_read(UC_RISCV_REG_RA))

    try:
        cpu = Uc(UC_ARCH_RISCV, UC_MODE_RISCV32 if elf["class"] == "ELF32" else UC_MODE_RISCV64)
        raw = elf_path.read_bytes()
        pages = set()
        for segment in elf["segments"]:
            start, offset = segment["virtual_address"], segment["offset"]
            end = start + segment["memory_size"]
            for page in range(start & ~4095, end, 4096):
                if page not in pages:
                    if len(pages) >= 16384:
                        raise ValueError("emulated image exceeds 64 MiB")
                    cpu.mem_map(page, 4096)
                    pages.add(page)
            if segment["file_size"]:
                cpu.mem_write(start, raw[offset:offset + segment["file_size"]])
        for name in ("bsp_console_init", "ecos_stdio_write"):
            cpu.hook_add(UC_HOOK_CODE, intercept, begin=symbols[name], end=symbols[name])
        cpu.mem_map(stop, 0x10000)
        cpu.reg_write(UC_RISCV_REG_SP, stop + 0x10000)
        cpu.reg_write(UC_RISCV_REG_GP, symbols.get("__global_pointer$", 0))
        cpu.reg_write(UC_RISCV_REG_RA, stop)
        cpu.emu_start(symbols["main"], stop, timeout=max(1, int(timeout * 1000000)), count=10000000)
        if cpu.reg_read(UC_RISCV_REG_PC) != stop:
            raise TimeoutError("main did not return within Unicorn time or instruction limit")
        return cpu.reg_read(UC_RISCV_REG_A0), bytes(output)
    except UcError as exc:
        raise OSError(f"Unicorn execution failed: {exc}") from exc
