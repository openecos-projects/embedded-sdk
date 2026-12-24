"""Exercise the GPIO BSP against Board data and a host driver stub."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

SDK = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(SDK / 'tools/ecos_cli/src'))
from ecos_cli.configuration import _bsp_resources_header
from ecos_cli.project_model import ManifestValidationError, _gpio_instances
from host_compile import compiler_flags


class BspResourcesTest(unittest.TestCase):
    def test_invalid_gpio_instances(self):
        pin = {'id': 0, 'controller': 1, 'pin': 3}
        for name in ('led', 'button'):
            base = {'driver': 'driver-gpio', 'active_level': 'low', 'instances': [pin]}
            if name == 'button':
                base['idle_level'] = 'high'
            for entries in ([], [dict(pin, id=1)], [pin, dict(pin, id=1)],
                            [dict(pin, pin=256)], [dict(pin, controller=4)]):
                with self.subTest(name=name, entries=entries), self.assertRaises(ManifestValidationError):
                    _gpio_instances(dict(base, instances=entries), SDK, name)
            if name == 'button':
                with self.assertRaisesRegex(ManifestValidationError, 'idle_level'):
                    _gpio_instances(dict(base, idle_level='low'), SDK, name)

    def test_unrequested_bsp_resources(self):
        board = {'resources': {'console': {'driver': 'driver-uart', 'instance': 1},
                               'button': {}, 'led': {}}}
        header = _bsp_resources_header(board, set())
        self.assertNotIn('ECOS_BOARD_CONSOLE_UART', header)
        self.assertIn('#define ECOS_BOARD_HAS_BUTTON 0', header)
        self.assertIn('#define ECOS_BOARD_HAS_LED 0', header)

    @unittest.skipUnless(shutil.which('cc'), 'requires a host compiler')
    def test_board_gpio(self):
        for path in sorted((SDK / 'boards').glob('*/ecos-board.yml')):
            board = yaml.safe_load(path.read_text(encoding='utf-8'))
            resources = board['resources']
            if 'led' not in resources:
                continue
            with self.subTest(board=board['id']):
                self.run_board(board)
        # Pin and polarity changes should only need a new generated header.
        self.run_board({'resources': {
            'led': {'driver': 'driver-gpio', 'active_level': 'high',
                    'instances': [{'id': 0, 'controller': 2, 'pin': 11}]},
            'button': {'driver': 'driver-gpio', 'active_level': 'high', 'idle_level': 'low',
                       'instances': [{'id': 0, 'controller': 3, 'pin': 2}]},
        }})

    def run_board(self, board):
        workspace = SDK / 'testdir'
        workspace.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=workspace) as tmp:
            header = Path(tmp) / 'ecos/bsp_resources.h'
            header.parent.mkdir()
            header.write_text(_bsp_resources_header(board, {'led', 'button'}), encoding='utf-8')
            flags = []
            for name in ('led', 'button'):
                if name not in board['resources']:
                    continue
                resource = board['resources'][name]
                pins = ['{%d,%d}' % (p['controller'], p['pin']) for p in resource['instances']]
                flags.extend([f'boards/common/{name}.c', f'-D{name.upper()}_COUNT={len(pins)}',
                              f'-D{name.upper()}_ACTIVE={int(resource["active_level"] == "high")}',
                              f'-DEXPECT_{name.upper()}S={{' + ','.join(pins) + '}'])
            exe = Path(tmp) / 'bsp-test'
            subprocess.run(['cc', *compiler_flags('c11'), '-Wall', '-Wextra', '-Werror', '-I', tmp,
                            '-Iboards/include', '-Idrivers/gpio/include', '-Icomponents/core/include',
                            *flags, 'components/core/src/error.c', 'boards/tests/test_gpio_bsp.c',
                            '-o', str(exe)], check=True, cwd=SDK)
            subprocess.run([str(exe)], check=True, timeout=10)
