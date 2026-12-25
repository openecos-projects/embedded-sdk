"""Check the pinned CoreMark port and both single-context 2K records."""
from __future__ import annotations

import re
from pathlib import Path

from .. import artifacts

REVISION = '96a71e474305e2ba177bcc5427a46f5429582bc8'
SOURCES = {
    'core_list_join.c': 'b45f6729eccd064f9b8c5b73e2f3edea174baaa6600ab62b6632860589d52c0c',
    'core_main.c': 'e2e217125801398631a3f9ff9d37c54b74117172fe266ca7dc5f7d51340a2365',
    'core_matrix.c': 'ecdff717b5a5c4907d221a606760e25499899cbf617582c05d40db71c91351e4',
    'core_state.c': 'f4b84bb0a3452c45a4daa664ab502bfdccbd31cb57d93e9ac490c60937717a4e',
    'core_util.c': '12844bc66b19597a0e028436c14cd40f8fda9bc022d9516d9f5d7f2354e34ad9',
    'coremark.h': '47c007642880608648eb69ff37b74c232440af1aae3e0e26deebb5db0a715497',
}
CRC = {'performance': ('e9f5', 'e714', '1fd7', '8e3a'),
       'validation': ('18f2', 'e3c1', '0747', '8d84')}
MEASUREMENT = re.compile(r'ECOS_BENCH (performance|validation) iterations=([0-9]{1,10}) '
                         r'ticks=([0-9]{1,20}) hz=([0-9]{1,10}) us=([0-9]{1,10})')


def verify_inputs(resolved):
    component = next(c for c in resolved['components'] if c['id'] == 'coremark')
    root = Path(component['manifest']).parent / 'upstream'
    for name, digest in SOURCES.items():
        path = root / name
        if (not path.is_file() or artifacts.sha256(path) != digest
                or (name.endswith('.c') and str(path) not in component['sources'])):
            raise artifacts.ArtifactManifestError(f'CoreMark reference source mismatch: {name}')
    values = [d.partition('=')[2] for d in resolved['example']['defines']
              if d.startswith('ECOS_COREMARK_ITERATIONS=')]
    if (len(values) != 1 or not re.fullmatch('[1-9][0-9]{0,9}', values[0]) or int(values[0]) > 0x7fffffff):
        raise artifacts.ArtifactManifestError('set ECOS_COREMARK_ITERATIONS to a positive signed 32-bit decimal')
    return int(values[0])


def _sample(mode, lines, iterations):
    measurement = MEASUREMENT.fullmatch(lines[-1]) if lines else None
    if not measurement or measurement[1] != mode:
        raise ValueError(f'missing CoreMark {mode} measurement')
    count, ticks, hz, us = map(int, measurement.groups()[1:])
    if (count != iterations or not 0 < hz <= 0xffffffff or ticks >= 1 << 63
            or not 10000000 <= us <= 0xffffffff or ticks * 1000000 // hz != us):
        raise ValueError(f'invalid CoreMark {mode} timing or iteration count')
    seed, linked, matrix, state = CRC[mode]
    expected = [f'2K {mode} run parameters for coremark.', 'CoreMark Size    : 666',
                f'Total ticks      : {us}', f'Total time (secs): {us // 1000000}',
                f'Iterations       : {count}']
    if (lines[:5] != expected or len(lines) != 15 or not lines[5].startswith('Compiler version : GCC ')
            or not lines[6].startswith('Compiler flags   : -O')
            or lines[7:12] != ['Memory location  : static 2000 B (see linker map)',
                               f'seedcrc          : 0x{seed}', f'[0]crclist       : 0x{linked}',
                               f'[0]crcmatrix     : 0x{matrix}', f'[0]crcstate      : 0x{state}']
            or not re.fullmatch(r'\[0\]crcfinal      : 0x[0-9a-f]{4}', lines[12])
            or lines[13] != 'Correct operation validated. See README.md for run and reporting rules.'):
        raise ValueError(f'CoreMark {mode} output or CRC mismatch')
    return dict(mode=mode, iterations=count, ticks=ticks, frequency_hz=hz, elapsed_us=us,
                seedcrc=seed, crclist=linked, crcmatrix=matrix, crcstate=state, crcfinal=lines[12][-4:])


def evaluate(blocks, iterations):
    if len(blocks) != 2:
        raise ValueError('CoreMark requires two runs')
    runs = [_sample(mode, block, iterations) for mode, block in zip(CRC, blocks)]
    first, second = runs
    if first['frequency_hz'] != second['frequency_hz'] or blocks[0][5:8] != blocks[1][5:8]:
        raise ValueError('CoreMark run conditions differ')
    return dict(revision=REVISION, contexts=1, data_bytes=2000, runs=runs,
                compiler=blocks[0][5].split(': ', 1)[1], flags=blocks[0][6].split(': ', 1)[1],
                iterations_per_second=iterations * first['frequency_hz'] / first['ticks'],
                requires_hardware_review=True)
