"""Opt-in ECOS test CLI, protocol, bounded execution and firmware integration."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from test_ch32v103_build import build_dependencies_ready
from ecos_cli import completion, schema_contract
from ecos_cli.artifacts import inspect_elf
from ecos_cli.testing import backends, protocol, runner

SDK = Path(__file__).resolve().parents[3]
OUTPUT = ("ECOS_TEST CASE runtime_errors PASS\n"
          "ECOS_TEST CASE overlapping_copy PASS\n"
          "ECOS_TEST END passed=2 failed=0 skipped=0 result=0\n")
CASES = ["runtime_errors", "overlapping_copy"]


class ProtocolTest(unittest.TestCase):
    def test_strict_session(self):
        self.assertEqual(protocol.evaluate(CASES, "boot\r\n" + OUTPUT.replace("\n", "\r\n"), None)["passed"], 2)
        for text, code in (("", 0), (OUTPUT, 1), (OUTPUT + OUTPUT, None),
                           (OUTPUT.split("END")[0], 0), (OUTPUT.split("\n", 1)[1], 0),
                           (OUTPUT.replace("passed=2", "passed=3"), 0),
                           (OUTPUT.replace("runtime_errors", "overlapping_copy"), 0),
                           (OUTPUT.replace("PASS", "PASS extra"), None),
                           (OUTPUT.replace("result=0", "result=1"), 0),
                           (OUTPUT.replace("ECOS_TEST CASE", "noise ECOS_TEST CASE"), None)):
            with self.subTest(output=text, code=code), self.assertRaises(ValueError):
                protocol.evaluate(CASES, text, code)

    def test_assertion_skip_and_junit(self):
        log = ("ECOS_TEST CASE a FAIL\nmain.c:10 x < y & \x1b\nECOS_TEST CASE b SKIP\n"
               "ECOS_TEST END passed=0 failed=1 skipped=1 result=1\n")
        data = protocol.evaluate(["a", "b"], log, 1)
        self.assertEqual(data["result"], 1)
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "report.xml"
            protocol.write_junit(file, dict(data, suite="demo", output=log))
            xml = ET.parse(file).getroot()
            self.assertEqual(xml.get("failures"), "1")
            self.assertIn("x < y &", xml.findtext("system-out"))
            self.assertIsNotNone(xml.find("testcase/skipped"))
            with self.assertRaises(FileExistsError):
                protocol.write_junit(file, dict(data, suite="demo", output=log))
        skipped = "ECOS_TEST CASE a SKIP\nECOS_TEST END passed=0 failed=0 skipped=1 result=0\n"
        self.assertNotEqual(protocol.evaluate(["a"], skipped, 0)["result"], 0)

    def test_interrupted_and_truncated_capture(self):
        args = type("Args", (), {"port": "fake", "timeout": 1})
        for interrupted, size, output in [(True, 20, OUTPUT), (False, 65537, OUTPUT),
                                           (False, 0, ""), (False, 20, OUTPUT.rstrip())]:
            sample = dict(interrupted=interrupted, bytes_received=size, output=output,
                          port="fake", baudrate=115200, elapsed_seconds=1)
            with patch.object(runner.monitoring, "monitor_project", return_value=sample), \
                    self.assertRaises((TimeoutError, ValueError)):
                runner._capture(None, None, args, {})

    def test_schema_and_completions(self):
        for cases, backends_ in (([], ["host"]), (["a", "a"], ["host"]), (["a"], ["unknown"])):
            manifest = {"schema": 1, "name": "suite", "sources": ["main.c"], "components": ["test"],
                        "test": {"cases": cases, "backends": backends_}}
            with self.assertRaises(schema_contract.SchemaValidationError):
                schema_contract.validate_manifest("example", manifest, Path("ecos-example.yml"))
        for shell in completion.SUPPORTED_SHELLS:
            text = completion.generate(shell)
            for option in ("test", "backend", "unicorn", "uart-echo", "junit", "station", "evidence", "retest-of"):
                self.assertIn(option, text)

    def test_host_timeout(self):
        with patch.object(backends.subprocess, "run", side_effect=subprocess.TimeoutExpired("demo", 1)) as run:
            with self.assertRaises(subprocess.TimeoutExpired):
                backends.run_host(Path("demo"), 1)
            self.assertEqual(run.call_args.kwargs["timeout"], 1)


class CliCase(unittest.TestCase):
    def setUp(self):
        workspace = SDK / "testdir"
        workspace.mkdir(exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=workspace)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def cli(self, *args, code=0, diagnostic=None):
        result = subprocess.run([sys.executable, str(SDK / "tools/ecos.py"), "--sdk", str(SDK),
                                 *map(str, args), "--format", "json"], cwd=self.tmp,
                                env=dict(os.environ, ECOS_USER_BSP_ROOT=str(self.tmp / "bsp"),
                                         ECOS_SDK_REGISTRY=str(self.tmp / "registry.json")),
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        response = json.loads(result.stdout)
        self.assertEqual(response["status"], "error" if code else "ok")
        if diagnostic:
            self.assertEqual(response["diagnostics"][0]["code"], diagnostic)
        return response["data"]


class TestFrameworkTest(CliCase):
    def test_dry_run_leaves_no_outputs(self):
        plan = self.cli("test", "build", "test-smoke", "--board", "t2-pico", "--dry-run")
        self.assertTrue(plan["dry_run"])
        self.assertEqual(plan["target"], "cl1-2606")
        self.assertFalse((self.tmp / "test-smoke").exists())
        report = self.tmp / "dry.xml"
        data = self.cli("test", "run", "test-smoke", "--dry-run", "--junit", report)
        self.assertTrue(data["dry_run"])
        self.assertNotIn("returncode", data)
        self.assertFalse(report.exists())

    def test_discovery_and_no_implicit_serial(self):
        data = self.cli("test", "list", "--board", "t2-pico", "--backend", "serial")
        self.assertEqual(data["board"], "starrysky-t2-pico")
        self.assertEqual(next(s["cases"] for s in data["suites"] if s["name"] == "test-smoke"), CASES)
        self.assertNotIn("hello", [s["name"] for s in data["suites"]])
        for args in (("--backend", "serial"), ("--port", "fake"), ("--timeout", "nan"),
                     ("--timeout", "0"), ("--backend", "unicorn"), ("--project", self.tmp)):
            self.cli("test", "run", "test-smoke", *args, code=2)
        self.cli("test", "run", "hello", code=3)
        self.assertFalse((self.tmp / "test-smoke").exists())

    @unittest.skipUnless(shutil.which("cc") or shutil.which("gcc") or shutil.which("clang"), "requires host C")
    def test_host_and_edited_project(self):
        xml = self.tmp / "host.xml"
        data = self.cli("test", "run", "test-smoke", "--backend", "host", "--junit", xml)
        self.assertEqual(data["output"].splitlines(), OUTPUT.splitlines())
        self.assertEqual(ET.parse(xml).getroot().get("tests"), "2")
        self.cli("test", "run", "test-smoke", "--junit", xml, code=2)
        self.cli("project", "create", "test-smoke", "--board", "t2-pico", "--path", self.tmp)
        app = self.tmp / "test-smoke"
        main = app / "main.c"
        main.write_text(main.read_text(encoding="utf-8").replace('"ECOS_ERR_TIMEOUT"', '"wrong"'), encoding="utf-8")
        data = self.cli("test", "run", "--project", app, "--backend", "host", code=1)
        self.assertEqual((data["failed"], data["passed"]), (1, 1))
        self.assertIn("main.c:", data["output"])

    @unittest.skipUnless(sys.platform == "linux" and build_dependencies_ready()
                         and importlib.util.find_spec("unicorn"), "requires Unicorn and RISC-V tools")
    def test_opt_in_firmware(self):
        self.cli("project", "create", "hello", "--board", "t2-pico", "--path", self.tmp)
        hello = self.tmp / "hello"
        self.cli("build", "--project", hello)
        self.assertNotIn("ecos_test_run", inspect_elf(hello / "build/retrosoc_fw.elf")["symbols"])
        built = self.cli("test", "build", "test-smoke", "--board", "t2-pico", "--path", self.tmp)
        app = Path(built["path"])
        elf = app / "build/retrosoc_fw.elf"
        self.assertIn("ecos_test_run", inspect_elf(elf)["symbols"])
        data = self.cli("test", "run", "--project", app, "--backend", "unicorn")
        self.assertEqual(data["output"], OUTPUT)
        self.assertEqual(data["images"], built["images"])
        plan = self.cli("test", "run", "--project", app, "--backend", "serial", "--port", "nonexistent",
                        "--dry-run")
        self.assertNotIn("capture", plan)
        self.check_serial(app)
        source = app / "main.c"
        original = source.read_bytes()
        source.write_bytes(original + b"\n")
        self.cli("test", "run", "--project", app, code=3)
        source.write_bytes(original)
        elf.write_bytes(b"changed")
        self.cli("test", "run", "--project", app, code=3)

    def check_serial(self, app):
        import pty
        import termios
        import threading
        import time

        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        port = os.ttyname(slave)
        stop = threading.Event()

        def send_when_open():
            while not stop.wait(0.01):
                if not termios.tcgetattr(slave)[3] & termios.ICANON:
                    time.sleep(0.05)
                    os.write(master, OUTPUT.replace("\n", "\r\n").encode())
                    return

        thread = threading.Thread(target=send_when_open)
        thread.start()
        try:
            data = self.cli("test", "run", "--project", app, "--backend", "serial",
                            "--port", port, "--timeout", "1")
        finally:
            stop.set()
            thread.join()
        self.assertEqual(data["passed"], 2)
        self.assertFalse(data["device_identity_verified"])
        report = self.tmp / "timeout.xml"
        self.cli("test", "run", "--project", app, "--backend", "serial", "--port", port,
                 "--timeout", "0.2", "--junit", report, code=5)
        self.assertEqual(ET.parse(report).getroot().get("errors"), "1")
