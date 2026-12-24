"""Size accounting for verified ECOS firmware artifacts, in bytes."""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Any


IDENTITY = ('board', 'example', 'target', 'profile', 'isa', 'abi')
METRICS = ('.text', '.rodata', '.data', '.bss', 'flash', 'ram')


def measure(artifact: dict[str, Any], payload_sections: list[dict[str, Any]] | None = None) -> dict[str, int]:
    elf = artifact['elf']
    regions = elf['memory_regions']
    sizes = dict.fromkeys(METRICS, 0)
    # Use the actual deployment image, including boot stages and alignment gaps.
    if any(s['type'] == 1 and s['file_size'] and r['name'] == 'flash'
           and r['origin'] <= s['physical_address'] < r['origin'] + r['size']
           for s in elf['segments'] for r in regions):
        sizes['flash'] = artifact['files']['bin']['size']
    for section in payload_sections if payload_sections is not None else elf['sections']:
        if not section['flags'] & 2 or not section['size']:  # SHF_ALLOC
            continue
        address, size = section['address'], section['size']
        for name in METRICS[:4]:
            if section['name'] == name or section['name'].startswith(name + '.'):
                sizes[name] += size
        # Count VMA storage, including NOLOAD reservations and code copied to RAM.
        if any(r['name'] != 'flash' and r['origin'] <= address
               and address + size <= r['origin'] + r['size'] for r in regions):
            sizes['ram'] += size
    return sizes


def write_baseline(path: Path, records: list[dict[str, Any]]) -> None:
    with path.open('w', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow((*IDENTITY, *METRICS))
        for row in sorted(records, key=lambda r: (r['board'], r['example'])):
            writer.writerow([*(row[k] for k in IDENTITY), *(row['sizes'][k] for k in METRICS)])


def compare_sizes(path: Path, records: list[dict[str, Any]]) -> dict[str, Any]:
    baseline = {}
    with path.open(encoding='utf-8', newline='') as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != [*IDENTITY, *METRICS]:
            raise RuntimeError(f'Invalid size baseline header in {path}')
        for old in reader:
            key = tuple(old[k] for k in IDENTITY)
            if key in baseline:
                raise RuntimeError(f'Duplicate size baseline case: {key}')
            baseline[key] = {k: int(old[k]) for k in METRICS}
    changed, added = 0, []
    for row in records:
        key = tuple(row[k] for k in IDENTITY)
        previous = baseline.pop(key, None)
        if previous is None:
            added.append(key)
            continue
        delta = {k: row['sizes'][k] - previous[k] for k in METRICS}
        row['size_delta'] = delta
        if any(delta.values()):
            changed += 1
    return {'baseline': path.name, 'matched': len(records) - len(added), 'changed': changed,
            'added': added, 'removed': sorted(baseline)}


def summary(stats: dict[str, Any], records: list[dict[str, Any]]) -> str:
    lines = ['## Firmware sizes (bytes)', '',
             f"Baseline `{stats['baseline']}` · {stats['matched']} matched · {stats['changed']} changed · "
             f"{len(stats['added'])} new · {len(stats['removed'])} absent", '']
    changed = [r for r in records if any(r.get('size_delta', {}).values())]
    if changed:
        lines.extend(['Largest changes (up to 20)', '', '| Board / Example | ' + ' | '.join(METRICS) + ' |',
                      '|---|' + '---:|' * len(METRICS)])
        changed.sort(key=lambda r: max(abs(v) for v in r['size_delta'].values()), reverse=True)
        for row in changed[:20]:
            values = ' | '.join(f'{row["size_delta"][k]:+d}' for k in METRICS)
            lines.append(f"| {row['board']} / {row['example']} | {values} |")
    return '\n'.join(lines) + '\n'
