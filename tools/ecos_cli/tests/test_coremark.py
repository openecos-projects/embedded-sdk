"""Run both 2K algorithms under simulated clocks. Never measure simulator speed."""
import hashlib
import importlib.util
import json
import sys
import unittest
from pathlib import Path

from ecos_cli.testing import coremark, station
from test_ch32v103_build import build_dependencies_ready
from test_framework import CliCase
from test_station import Port, RUN
from test_validation import run_image

SDK = Path(__file__).resolve().parents[3]
BOARDS = ('starrysky-t1-pico', 'starrysky-t2-pico', 'starrysky-l5')


def check_session(raw, build_id, iterations):
    session = dict(suite='coremark', benchmark='coremark', expected=['performance', 'validation'],
                   build_id=build_id, run_id=RUN, timeout=1, iterations=iterations)
    station.exchange(Port(raw), session)
    return session


class CoreMarkTest(CliCase):
    def test_reference_files(self):
        root = SDK / 'components/coremark/upstream'
        for name, digest in coremark.SOURCES.items():
            self.assertEqual(hashlib.sha256((root / name).read_bytes()).hexdigest(), digest, name)

    def test_capability_and_contract(self):
        suites = self.cli('test', 'list', '--backend', 'station')['suites']
        suite = next(item for item in suites if item['name'] == 'coremark')
        self.assertCountEqual(suite['supported_boards'], BOARDS)
        self.assertEqual(suite['benchmark'], 'coremark')
        self.cli('test', 'build', 'coremark', '--board', 'starrysky-c1', '--backend', 'station', '--dry-run', code=3)
        self.cli('test', 'build', 'coremark', '--board', 't2-pico', '--backend', 'serial', '--dry-run', code=3)
        plan = self.cli('test', 'build', 'coremark', '--board', 't2-pico', '--backend', 'station', '--dry-run')
        self.assertEqual(plan['iterations'], 2000)
        self.assertFalse((self.tmp / 'coremark').exists())
        self.cli('project', 'create', 'coremark', '--board', 't2-pico')
        manifest = self.tmp / 'coremark/ecos-example.yml'
        original = manifest.read_text()
        for old, new in [('performance, validation', 'validation, performance'), ('=2000', '=0'),
                         ('=2000', '=2147483648'), ('=2000', '=0123')]:
            manifest.write_text(original.replace(old, new))
            self.cli('test', 'build', '--project', manifest.parent, '--backend', 'station', '--dry-run', code=3)

    @unittest.skipUnless(sys.platform == 'linux' and importlib.util.find_spec('unicorn')
                         and build_dependencies_ready(), 'requires Unicorn and RISC-V SDK tools')
    def test_firmware(self):
        for board in BOARDS:
            with self.subTest(board=board):
                parent = self.tmp / board
                parent.mkdir()
                self.cli('project', 'create', 'coremark', '--board', board, '--path', parent)
                app = parent / 'coremark'
                manifest = app / 'ecos-example.yml'
                manifest.write_text(manifest.read_text().replace('ITERATIONS=2000', 'ITERATIONS=1'))
                built = self.cli('test', 'build', '--project', app, '--backend', 'station')
                bench = parent / 'bench.json'
                bench.write_text(json.dumps(dict(board=board, asset='virtual', port='unused')))
                plan = self.cli('test', 'run', '--project', app, '--backend', 'station', '--station', bench,
                                '--port', 'unused', '--evidence', parent / 'unused.json', '--dry-run')
                self.assertEqual(plan['timeout'], 120)
                self.assertEqual(plan['iterations'], 1)
                build_id = built['build_id']
                raw = run_image(app, 'coremark', 0)
                result = check_session(raw, build_id, 1)
                self.assertEqual(result['passed'], 2)
                self.assertEqual(result['measurement']['iterations_per_second'], 1 / 12.5)
                self.assertNotIn(b'Iterations/Sec', raw)
                for fault in ('short', 'stalled', 'crc'):
                    failed = check_session(run_image(app, 'coremark', 0, fault), build_id, 1)
                    self.assertEqual(failed['result'], 1)
                    self.assertNotIn('measurement', failed)
                for old, new in [(b'e714', b'e710'), (b'0747', b'0748'), (b'12500000', b'12500001'),
                                 (b'iterations=1', b'iterations=2'), (b'ECOS_BENCH', b'LOG'),
                                 (b'Correct operation', b'Incorrect operation'), (b'hz=', b'hz=9')]:
                    self.assertIn(old, raw)
                    with self.assertRaises(ValueError):
                        check_session(raw.replace(old, new, 1), build_id, 1)
                with self.assertRaises(ValueError):
                    check_session(raw, build_id, 2)
