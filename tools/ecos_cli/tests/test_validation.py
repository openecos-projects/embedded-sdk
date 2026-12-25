"""Drive the real validation images with synthetic public Driver events (V2)."""
import importlib.util
from pathlib import Path
import sys
import unittest

import yaml

from ecos_cli.artifacts import inspect_elf
from ecos_cli.testing import protocol, uart_echo
from test_ch32v103_build import build_dependencies_ready
from test_framework import CliCase


class EchoPort:
    def __init__(self, fault=None):
        self.queue = bytearray(b"ECOS_ECHO READY 1 16 256\r\n")
        self.fault = fault
        self.blocks = 0

    def write(self, data):
        if data.startswith(b"START "):
            self.queue.extend(b"ECOS_ECHO ACK " + (b"wrong" if self.fault == "ack" else data[6:]) + b"\n")
        else:
            assert data == bytes(range(256))
            if self.fault == "write":
                return 255
            if self.fault == "read":
                self.queue.extend(data[:9])
                return 256
            self.queue.extend(data)
            if self.fault == "pattern" and self.blocks == 1:
                self.queue[-246] = 0
            self.blocks += 1
            if self.blocks == 16:
                self.queue.extend(b"ECOS_ECHO DONE 4096\r\nECOS_TEST CASE uart_echo PASS\r\n"
                                  b"ECOS_TEST END passed=1 failed=0 skipped=0 result=0\r\n")
                if self.fault == "duplicate":
                    self.queue.extend(b"ECOS_ECHO DONE 4096\n")
        return len(data)

    def read(self, size):
        data = self.queue[:size]
        del self.queue[:size]
        return bytes(data)


class ValidationTest(CliCase):
    def test_board_filter_and_explicit_backend(self):
        suites = {x["name"]: x for x in self.cli("test", "list")["suites"]}
        t2 = "starrysky-t2-pico"
        self.assertIn(t2, suites["validate-gpio"]["supported_boards"])
        self.assertNotIn(t2, suites["validate-gpio-irq"]["supported_boards"])
        self.assertIn(t2, suites["validate-timer-irq"]["supported_boards"])
        self.assertEqual(suites["validate-uart-echo"]["backends"], ["uart-echo"])
        self.cli("test", "build", "validate-gpio-irq", "--board", t2, "--backend", "serial", code=3)
        self.assertFalse((self.tmp / "validate-gpio-irq").exists())
        self.cli("test", "run", "validate-uart-echo", "--backend", "uart-echo", code=2)
        self.cli("test", "build", "validate-uart-echo", "--board", t2, "--backend", "serial", code=3)

    def test_incomplete_observations_fail_even_with_pass_summary(self):
        expected = ["round-1.tick-1", "round-2.tick-1"]
        end = "ECOS_TEST CASE timer_irq PASS\nECOS_TEST END passed=1 failed=0 skipped=0 result=0\n"
        for events in ([], expected[:1], expected[::-1], expected * 2, [expected[0]] * 2):
            with self.assertRaises(ValueError):
                protocol.evaluate(["timer_irq"], "".join(f"ECOS_OBS {e}\n" for e in events) + end,
                                  None, expected)

    def test_binary_exchange(self):
        data = {}
        uart_echo.exchange(EchoPort(), 2, data)
        self.assertEqual(data["echo"]["bytes_received"], 4096)
        self.assertIn(bytes(range(256)) * 16, bytes.fromhex(data["echo"]["capture_hex"]))
        self.assertEqual(protocol.evaluate(["uart_echo"], data["output"], None)["passed"], 1)
        for fault, error in (("ack", ValueError), ("read", TimeoutError), ("write", OSError),
                             ("duplicate", ValueError), ("pattern", ValueError)):
            with self.subTest(fault=fault), self.assertRaises(error):
                uart_echo.exchange(EchoPort(fault), 2, data)
        self.assertEqual(data["echo"]["first_difference"], 266)
        port = EchoPort()
        port.queue.clear()
        with self.assertRaises(TimeoutError):
            uart_echo.exchange(port, 2, data)
        self.assertEqual(data["echo"]["bytes_sent"], 0)

    @unittest.skipUnless(sys.platform == "linux" and importlib.util.find_spec("unicorn")
                         and build_dependencies_ready(), "requires Unicorn and RISC-V tools")
    def test_validation_images(self):
        for name, fault in (("timer-irq", "stop"), ("gpio", "input"), ("gpio-irq", "extra"),
                            ("uart-echo", "corrupt")):
            with self.subTest(name=name):
                backend = "uart-echo" if name == "uart-echo" else "serial"
                plan = self.cli("test", "build", "validate-" + name, "--board", "starrysky-t1-pico",
                                "--backend", backend)
                app = Path(plan["path"])
                result = self.cli("test", "run", "--project", app, "--backend", backend,
                                  "--port", "nonexistent", "--dry-run")
                self.assertNotIn("echo", result)
                for failure in (None, fault):
                    run_image(app, name, 1, failure)
                if name == "timer-irq":
                    run_image(app, name, 1, "timeout")
                    run_image(app, name, 1, "unstable")


def run_image(app, name, idle, fault=None):
    from unicorn import Uc, UC_ARCH_RISCV, UC_MODE_RISCV32, UC_MODE_RISCV64, UC_HOOK_CODE, UC_HOOK_MEM_READ
    from unicorn.riscv_const import (UC_RISCV_REG_A0 as A0, UC_RISCV_REG_A1 as A1,
                                     UC_RISCV_REG_A2 as A2, UC_RISCV_REG_PC as PC,
                                     UC_RISCV_REG_RA as RA, UC_RISCV_REG_GP, UC_RISCV_REG_SP)
    path = app / "build/retrosoc_fw.elf"
    elf = inspect_elf(path)
    symbols = elf["symbols"]
    cpu = Uc(UC_ARCH_RISCV, UC_MODE_RISCV32 if elf["class"] == "ELF32" else UC_MODE_RISCV64)
    raw = path.read_bytes()
    pages = set()
    for segment in elf["segments"]:
        start, offset = segment["virtual_address"], segment["offset"]
        for page in range(start & ~4095, start + segment["memory_size"], 4096):
            if page not in pages:
                cpu.mem_map(page, 4096)
                pages.add(page)
        if segment["file_size"]:
            cpu.mem_write(start, raw[offset:offset + segment["file_size"]])
    stop = 0x50000000
    cpu.mem_map(stop, 65536)
    cpu.reg_write(UC_RISCV_REG_SP, stop + 65536)
    cpu.reg_write(UC_RISCV_REG_GP, symbols.get("__global_pointer$", 0))
    cpu.reg_write(RA, stop)
    # Exercise the linked clock backend including its split MMIO read retries.
    clock_reads = 0
    target = yaml.safe_load((app / ".ecos/project.yml").read_text(encoding="utf-8"))["target"]
    assert ("hal_time_read" in symbols) == (target in ("cl1-2512", "cl1-2606", "ysyx-2611"))
    if "hal_time_read" in symbols:
        l5 = target == "ysyx-2611"
        mtime = 0x0201bff8 if l5 else 0x0200bff8
        cpu.mem_map(mtime & ~4095, 4096)
        if l5:
            cpu.mem_map(0x10002000, 4096)

        def sample(cpu, access, address, size, value, user):
            nonlocal clock_reads
            clock_reads += 1
            if fault == "unstable":
                cpu.mem_write(mtime + 4, clock_reads.to_bytes(4, "little"))
            elif address == mtime:
                ticks = clock_reads * (5000000 if fault == "timeout" else 1)
                cpu.mem_write(mtime, ticks.to_bytes(8, "little"))

        if name == 'coremark':
            # Simulated elapsed time only. Execute all benchmark instructions,
            # advancing the MMIO clock just before the real stop_time sample.
            def advance(cpu, address, size, user):
                hz = 25000000 if l5 else 5000000
                duration = 0 if fault == 'stalled' else (hz * 10 - 1 if fault == 'short' else hz * 12 + hz // 2)
                now = int.from_bytes(cpu.mem_read(mtime, 8), 'little')
                cpu.mem_write(mtime, (now + duration).to_bytes(8, 'little'))

            if fault == 'crc':
                # Corrupt only the emulator's 2K performance reference entry.
                cpu.mem_write(symbols['list_known_crc'] + 3 * 2, b'\x00\x00')
            cpu.hook_add(UC_HOOK_CODE, advance, begin=symbols['stop_time'], end=symbols['stop_time'])
        else:
            cpu.hook_add(UC_HOOK_MEM_READ, sample, begin=mtime, end=mtime + 7)
    output, echo = bytearray(), bytearray()
    rx = bytearray(b"START deadbeef" + bytes(range(256)) * 16)
    if name == 'coremark':
        rx = bytearray(b'ECOS_STATION START 0123456789abcdef coremark 2\n')
    if name == "station":
        rx = bytearray(b"ECOS_STATION START 0123456789abcdef station-smoke 3\n")
        if fault == "id":
            rx[19] = ord('G')
    if fault == "corrupt":
        rx[-1] = 0
    samples = iter([idle] * 32 + [1 - idle] * 32 + [idle] * 32)
    calls, levels = [], []
    active, callback, fired = False, None, 0

    def intercept(cpu, address, size, fn):
        nonlocal active, callback
        value = 0
        if fn == "ecos_stdio_write":
            value = cpu.reg_read(A1)
            output.extend(cpu.mem_read(cpu.reg_read(A0), value))
        elif fn == "ecos_uart_try_read":
            cpu.mem_write(cpu.reg_read(A1), bytes([rx.pop(0)]))
            value = 1
        elif fn == "ecos_uart_write":
            value = cpu.reg_read(A2)
            echo.extend(cpu.mem_read(cpu.reg_read(A1), value))
        elif fn == "ecos_gpio_get_level":
            value = -1 if fault == "input" else next(samples)
        else:
            calls.append(fn)
            if fn == "ecos_gpio_set_level":
                levels.append(cpu.reg_read(A2))
            elif fn == "ecos_timer_register_callback":
                callback = cpu.reg_read(A1)
            elif fn == "ecos_gpio_interrupt_handler_add":
                callback = cpu.reg_read(A2)
            elif fn == "ecos_interrupt_global_enable":
                active = True
            elif fn == "ecos_interrupt_global_disable":
                active = False
            elif fn == "ecos_timer_stop" and fault == "stop":
                value = -1
        cpu.reg_write(A0, value)
        cpu.reg_write(PC, cpu.reg_read(RA))

    for fn, address in symbols.items():
        if fn in ("bsp_console_init", "ecos_stdio_write") or fn.startswith(
                ("ecos_uart_", "ecos_gpio_", "ecos_timer_", "ecos_interrupt_")):
            cpu.hook_add(UC_HOOK_CODE, intercept, fn, begin=address, end=address)
    cpu.reg_write(PC, symbols["main"])
    for _ in range(600):
        cpu.emu_start(cpu.reg_read(PC), stop, count=20000)
        if cpu.reg_read(PC) == stop:
            break
        if (active and fault not in ("timeout", "unstable")
                and (name == "timer-irq" or fired < (21 if fault == "extra" else 20))):
            state = cpu.context_save()
            cpu.reg_write(RA, stop)
            cpu.reg_write(A0, 0)
            cpu.emu_start(callback, stop, count=100)
            assert cpu.reg_read(PC) == stop
            cpu.context_restore(state)
            fired += 1
    else:
        raise AssertionError((name, fault, output, calls))
    if name in ('station', 'coremark'):
        if fault == 'id':
            assert rx == b'123456789abcdef station-smoke 3\n'
        else:
            assert not rx
        assert bool(cpu.reg_read(A0)) == bool(fault), output
        return bytes(output)
    case = {"gpio": "gpio_cycle", "gpio-irq": "gpio_edges", "uart-echo": "uart_echo",
            "timer-irq": "timer_irq"}[name]
    contract = yaml.safe_load((app / "ecos-example.yml").read_text(encoding="utf-8"))["test"]
    result = protocol.evaluate([case], output.decode(), cpu.reg_read(A0), contract.get("observations"))
    assert result["failed"] == int(bool(fault)), (name, fault, output)
    assert bool(clock_reads) == (b"wait clock=monotonic+poll" in output)
    if fault == "unstable":
        assert clock_reads == 12  # four high/low/high attempts
    if name == "timer-irq":
        assert calls[-1] == "ecos_timer_deinit" and not active
        assert calls.count("ecos_timer_unregister_callback") == (1 if fault else 2)
        assert fired == (0 if fault in ("timeout", "unstable") else 3 if fault else 6)
    elif name == "gpio-irq":
        assert calls[-2:] == ["ecos_gpio_interrupt_disable", "ecos_gpio_interrupt_handler_remove"]
        assert not active
    elif name == "gpio":
        assert levels[-1] == levels[0]
        if not fault:
            assert levels[1:4] == [levels[0], 1 - levels[0], levels[0]]
    else:
        assert not rx and echo[:8] == b"deadbeef" and len(echo) == 4104
        if not fault:
            assert echo[8:] == bytes(range(256)) * 16
    return output.decode()
