"""Station v1 wire contract, actual RV32 firmware and a virtual serial bench."""
import hashlib
import importlib.util
import io
import json
import os
import sys
import unittest
import xml.etree.ElementTree as ET
from types import SimpleNamespace
from unittest.mock import patch

from ecos_cli.testing import station
from test_ch32v103_build import build_dependencies_ready
from test_framework import CliCase
from test_validation import run_image

RUN = '0123456789abcdef'
READY = f'ECOS_STATION READY 1 {"b" * 64} demo 1\r\n'
ACK = f'ECOS_STATION ACK {RUN} demo 1\n'
CASE = f'ECOS_STATION DATA {RUN} 1 probe PASS\n'
END = f'ECOS_STATION END {RUN} passed=1 failed=0 skipped=0 result=0\n'


class Port(io.BytesIO):
    sent = b''
    in_waiting = 0

    def write(self, payload):
        self.sent += payload
        return len(payload)


def session():
    return dict(timeout=1, suite='demo', expected=['probe'], run_id=RUN, build_id='b' * 64)


class StationProtocolTest(unittest.TestCase):
    def test_one_session(self):
        frame = READY + ACK + CASE + END
        for prefix in ('', 'boot\n'):
            port = Port((prefix + frame).encode())
            data = session()
            station.exchange(port, data)
            self.assertEqual(port.sent, f'ECOS_STATION START {RUN} demo 1\n'.encode())
            self.assertEqual(data['passed'], 1)
            self.assertEqual(bytes.fromhex(data['rx_hex']), port.getvalue())
        failed = frame.replace('PASS', 'FAIL').replace('passed=1 failed=0', 'passed=0 failed=1').replace('result=0', 'result=1')
        data = session()
        station.exchange(Port(failed.encode()), data)
        self.assertEqual(data['result'], 1)

    def test_wrong_identity_never_transmits(self):
        for line in (READY.replace('1 ', '2 '), READY.replace('b', 'a'), READY.replace('demo', 'old'),
                     'log ' + READY, ACK, 'ECOS_TEST CASE old PASS\n', 'incomplete', 'x' * 65537):
            port = Port(line.encode())
            with self.assertRaises((ValueError, TimeoutError)):
                station.exchange(port, session())
            self.assertFalse(port.sent)

    def test_stale_reordered_incomplete_or_contradictory(self):
        for body in (ACK + CASE, ACK + END, READY, ACK * 2, ACK + CASE * 2 + END, ACK + CASE + END * 2,
                     ACK + CASE + END + 'partial', ACK + CASE + END + READY, ACK + CASE + END + 'ECOS_TEST\n',
                     ACK.replace(RUN, '0' * 16), ACK + CASE.replace('1 probe', '2 probe') + END,
                     ACK + CASE.replace('probe', 'other') + END, ACK + CASE + END.replace('passed=1', 'passed=2')):
            with self.subTest(body=body), self.assertRaises((ValueError, TimeoutError)):
                station.exchange(Port((READY + body).encode()), session())
        port = Port(READY.encode())
        port.write = lambda block: 2
        with self.assertRaises(OSError):
            station.exchange(port, session())


class StationCliTest(CliCase):
    def test_explicit_only(self):
        suites = self.cli('test', 'list', '--backend', 'station')['suites']
        self.assertIn('station-smoke', [s['name'] for s in suites])
        self.cli('test', 'run', 'test-smoke', '--station', 'x', code=2, diagnostic='ECOS_USAGE_INVALID_ARGUMENTS')
        self.cli('test', 'run', '--project', self.tmp, '--backend', 'station', '--port', 'fake', code=2)
        self.cli('test', 'build', 'station-smoke', '--board', 't2-pico', '--dry-run', code=3)
        self.cli('project', 'create', 'station-smoke', '--board', 't2-pico')
        app = self.tmp / 'station-smoke'
        with (app / 'ecos-example.yml').open('a', encoding='utf-8') as stream:
            stream.write('  observations: [tick]\n')
        self.cli('test', 'build', '--project', app, '--backend', 'station', '--dry-run', code=3)

    def test_adapter_mismatch_preserves_evidence(self):
        args = SimpleNamespace(evidence=self.tmp / 'attempt.json', port='fake')
        data = {'station': {'adapter_serial': 'A'}, 'baudrate': 115200, 'timeout': 1}
        with patch.object(station.monitoring, '_serial_modules', return_value=(None, None)), \
                patch.object(station.monitoring, 'discover_ports', return_value=[{'device': 'other'}]), \
                self.assertRaises(station.monitoring.MonitorError):
            station.capture(args, data)
        saved = json.loads(args.evidence.read_text())
        self.assertEqual(saved['outcome'], 'ERROR')
        self.assertEqual(saved['tx_hex'], '')
        with self.assertRaises(FileExistsError):
            station.capture(args, data)

    @unittest.skipUnless(sys.platform == 'linux' and importlib.util.find_spec('unicorn')
                         and build_dependencies_ready(), 'requires Linux PTY, Unicorn and SDK tools')
    def test_firmware_and_virtual_bench(self):
        import pty
        import select
        import termios
        import threading
        import time

        built = self.cli('test', 'build', 'station-smoke', '--board', 't2-pico', '--backend', 'station')
        app = self.tmp / 'station-smoke'
        ready, trailer = run_image(app, 'station', 0).split(b'\n', 1)
        self.assertIn(built['build_id'].encode(), ready)
        self.assertEqual(run_image(app, 'station', 0, 'id'), ready + b'\n')
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        initial = termios.tcgetattr(slave)
        port = os.ttyname(slave)
        setup = self.tmp / 'bench.json'
        first, retry = self.tmp / 'first.json', self.tmp / 'retry.json'
        args = ['test', 'run', '--project', app, '--backend', 'station', '--port', port,
                '--timeout', '1', '--station', setup, '--evidence']
        config = dict(board=built['board'], asset='lab-1', port=port)
        setup.write_text(json.dumps(dict(config, port='other')))
        self.cli(*args, first, '--dry-run', code=3, diagnostic='ECOS_TEST_INVALID')
        setup.write_text(json.dumps(config))
        self.cli(*args, first, '--dry-run')
        self.assertFalse(first.exists())
        error = self.cli(*args, first, code=5, diagnostic='ECOS_TEST_EXECUTION_FAILED')
        self.assertEqual(error['outcome'], 'ERROR')
        self.assertFalse(error['tx_hex'])
        original = first.read_bytes()
        self.cli(*args, first, code=2)
        setup.write_text(json.dumps(dict(config, asset='lab-2')))
        self.cli(*args, retry, '--retest-of', first, '--dry-run', code=3)
        setup.write_text(json.dumps(config))
        termios.tcsetattr(slave, termios.TCSANOW, initial)

        def serve():
            while not stop.wait(0.01):
                if termios.tcgetattr(slave)[3] & termios.ICANON:
                    continue
                time.sleep(0.05)
                os.write(master, ready + b'\r\n')
                command = bytearray()
                while select.select([master], [], [], 2)[0]:
                    command.extend(os.read(master, 128))
                    if command.endswith(b'\n'):
                        os.write(master, trailer.replace(RUN.encode(), command.split()[2]))
                        return
                return

        stop = threading.Event()
        thread = threading.Thread(target=serve)
        thread.start()
        xml = self.tmp / 'station.xml'
        try:
            result = self.cli(*args, retry, '--retest-of', first, '--junit', xml)
        finally:
            stop.set()
            thread.join()
        self.assertEqual(result['passed'], 3)
        self.assertEqual(ET.parse(xml).getroot().get('tests'), '3')
        self.assertFalse(result['device_identity_verified'])
        self.assertTrue(result['build_id_matched'])
        self.assertNotEqual(error['run_id'], result['run_id'])
        self.assertEqual(first.read_bytes(), original)
        self.assertEqual(result['retest_of']['sha256'], hashlib.sha256(original).hexdigest())
        self.assertEqual(json.loads(retry.read_text())['outcome'], 'PASS')
        self.assertEqual(bytes.fromhex(result['tx_hex']),
                         f"ECOS_STATION START {result['run_id']} station-smoke 3\n".encode())
