"""One explicit, bounded station session. Never flash, reset or retry a device."""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import time
from datetime import datetime, timezone

from .. import monitoring
from . import coremark, protocol


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate key: {key}")
        result[key] = value
    return result


def _load(path):
    try:
        with path.open('rb') as stream:
            raw = stream.read(16 * 1024 * 1024 + 1)
        if len(raw) > 16 * 1024 * 1024:
            raise ValueError('station input exceeds 16 MiB')
        value = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique)
        if not isinstance(value, dict):
            raise ValueError('expected a JSON object')
        return value, hashlib.sha256(raw).hexdigest()
    except (OSError, ValueError, RecursionError) as exc:
        raise monitoring.MonitorConfigurationError(f'invalid station input {path}: {exc}') from exc


def prepare(args, data, board):
    config, digest = _load(args.station)
    required = {'board', 'asset', 'port'}
    if (not required <= config.keys() <= required | {'adapter_serial'}
            or not all(isinstance(v, str) and v.strip() == v and v.isprintable() and v for v in config.values())
            or config['board'] != data['board'] or config['port'] != args.port):
        raise monitoring.MonitorConfigurationError(
            'station requires matching board and port, an asset ID and optional adapter_serial')
    if not board or not board.get('monitor'):
        raise monitoring.MonitorConfigurationError('station requires Board monitor settings')
    data.update(station=config, station_sha256=digest, baudrate=board['monitor'].get('baudrate', 115200),
                port=args.port, evidence=str(args.evidence), device_identity_verified=False,
                adapter_serial_matched=False, build_id_matched=False)
    if args.retest_of:
        old, digest = _load(args.retest_of)
        setup = old.get('station')
        if (old.get('backend') != 'station' or old.get('suite') != data['suite']
                or old.get('board') != data['board'] or not isinstance(setup, dict)
                or setup.get('asset') != config['asset'] or old.get('outcome') not in ('PASS', 'FAIL', 'ERROR')
                or not isinstance(old.get('run_id'), str) or not re.fullmatch('[0-9a-f]{16}', old['run_id'])):
            raise monitoring.MonitorConfigurationError('retest requires prior evidence for the same asset, board and suite')
        data['retest_of'] = {'run_id': old['run_id'], 'outcome': old['outcome'], 'sha256': digest}


def exchange(port, data):
    """Validate control lines before writing, then observe the entire timeout window."""
    start = time.monotonic()
    deadline = start + data['timeout']
    raw = bytearray()
    events = data['events'] = []
    run = data['run_id']
    params = f"{data['suite']} {len(data['expected'])}"
    ready = f"ECOS_STATION READY 1 {data['build_id']} {params}"
    records = []
    benchmark = data.get('benchmark') == 'coremark'
    blocks = [[] for _ in data['expected']] if benchmark else []
    offset = 0
    phase = 'READY'

    def remaining():
        seconds = deadline - time.monotonic()
        if seconds <= 0:
            raise TimeoutError(f'station timeout waiting for {phase}')
        return seconds

    def event(direction, pos, size):
        events.append({'seconds': time.monotonic() - start, 'direction': direction,
                       'offset': pos, 'length': size})

    port.timeout = data['timeout']
    try:
        while time.monotonic() < deadline:
            # Changing pyserial's timeout may reconfigure the adapter. Only
            # change it when waiting for a byte, never while draining a burst.
            if not port.in_waiting:
                port.timeout = remaining()
            chunk = port.read(1)
            if not chunk:
                break
            raw.extend(chunk)
            if len(raw) > protocol.MAX_OUTPUT:
                raise ValueError('station capture exceeds 64 KiB')
            if chunk != b'\n':
                continue
            event('rx', offset, len(raw) - offset)
            line = bytes(raw[offset:-1]).removesuffix(b'\r').decode('utf-8')
            offset = len(raw)
            if line.endswith('\r') or ('\r' in line and 'ECOS_' in line):
                raise ValueError('invalid station line ending')
            if not any(tag in line for tag in ('ECOS_STATION', 'ECOS_TEST', 'ECOS_OBS', 'ECOS_ECHO')):
                if benchmark and phase == 'DATA':
                    blocks[len(records)].append(line)
                elif 'ECOS_BENCH' in line:
                    raise ValueError('unexpected benchmark record')
                continue
            if phase == 'READY' and line == ready:
                data['build_id_matched'] = True
                command = f'ECOS_STATION START {run} {params}\n'.encode('ascii')
                port.write_timeout = remaining()
                sent = port.write(command)
                data['tx_hex'] = command[:sent].hex()
                event('tx', 0, sent)
                if sent != len(command):
                    raise OSError('short station START write')
                phase = 'ACK'
            elif phase == 'ACK' and line == f'ECOS_STATION ACK {run} {params}':
                phase = 'DATA'
            elif phase == 'DATA' and line.startswith(f'ECOS_STATION DATA {run} {len(records) + 1} '):
                case = line.split(' ', 4)[4]
                name = data['expected'][len(records)]
                if case not in (f'{name} PASS', f'{name} FAIL', f'{name} SKIP'):
                    raise ValueError('station DATA case or status mismatch')
                records.append('ECOS_TEST CASE ' + case)
                if len(records) == len(data['expected']):
                    phase = 'END'
            elif phase == 'END' and line.startswith(f'ECOS_STATION END {run} '):
                records.append('ECOS_TEST END ' + line.split(' ', 3)[3])
                phase = 'complete'
            else:
                raise ValueError(f'unexpected station record during {phase} (check version, build ID and sequence)')
        if phase != 'complete' or offset != len(raw):
            raise TimeoutError(f'incomplete station capture during {phase}')
        data['output'] = '\n'.join(records) + '\n'
        summary = protocol.evaluate(data['expected'], data['output'], None)
        if benchmark and not summary['failed']:
            if summary['passed'] != 2:
                raise ValueError('both CoreMark runs are mandatory')
            data['measurement'] = coremark.evaluate(blocks, data['iterations'])
        data.update(summary)
    finally:
        data.update(rx_hex=raw.hex(), elapsed_seconds=time.monotonic() - start)


def capture(args, data):
    # Reserve evidence before touching the port, including when a competing run
    # creates the same path after dry-run or option validation.
    with args.evidence.open('x', encoding='utf-8') as stream:
        data.update(run_id=secrets.token_hex(8), started_utc=datetime.now(timezone.utc).isoformat(),
                    outcome='ERROR', tx_hex='', rx_hex='', events=[])
        try:
            serial, _ = monitoring._serial_modules()
            expected = data['station'].get('adapter_serial')
            if expected:
                matches = monitoring.discover_ports({'serial_number': expected})
                if len(matches) != 1 or matches[0]['device'] != args.port:
                    raise monitoring.MonitorPortError('station adapter missing, ambiguous or on wrong port')
                data['adapter_serial_matched'] = True
            with serial.Serial(port=args.port, baudrate=data['baudrate'], timeout=args.timeout) as port:
                exchange(port, data)
            data['outcome'] = 'FAIL' if data['result'] else 'PASS'
        except (ValueError, OSError, monitoring.MonitorError, KeyboardInterrupt) as exc:
            data['error'] = str(exc) or 'station interrupted'
            raise monitoring.MonitorError(data['error']) from exc
        finally:
            data['finished_utc'] = datetime.now(timezone.utc).isoformat()
            json.dump(data, stream, ensure_ascii=True, indent=2)
