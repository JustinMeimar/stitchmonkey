#!/usr/bin/env python3
"""Bytes of the Baseline code compiled in one launch and of the code still
alive at its end, for monomorphic and other Baseline code, split into inline
stubs, stub copy calls, IC chain calls, out-of-line exits and other code, and
the bytes of IC stub code. In counted launches each IC op and each script
also has a counter increment outside these IC ranges, in other code."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from mono_anatomy import (CHAIN_DISPOSITIONS, IC_DISPOSITION, IC_END, IC_EXIT_BYTES,
                          IC_START, processes, read_events)


def compile_bytes(event):
    split = Counter()
    for ic in event['ics']:
        disposition = ic[IC_DISPOSITION]
        size = ic[IC_END] - ic[IC_START]
        if disposition == 'inline':
            split['inline_stubs'] += size
            split['inline_stub_exits'] += ic[IC_EXIT_BYTES]
        elif disposition == 'copy':
            split['copy_calls'] += size
        else:
            split['chain_calls'] += size
    start, end = event['exits']
    split['exits'] = end - start
    split['other'] = event['bytes'] - split['inline_stubs'] - split['copy_calls'] - \
        split['chain_calls'] - split['exits']
    split['total'] = event['bytes']
    split['ics'] = len(event['ics'])
    split['scripts'] = 1
    return split


def codesize(stats):
    compiled = defaultdict(Counter)
    alive = defaultdict(Counter)
    stub_bytes = Counter()
    for pid, path in processes(stats):
        live = {}
        for event in read_events(path):
            ev = event['ev']
            if ev == 'compile':
                mode = 'mono' if event['why'] == 'mono' else 'baseline'
                split = compile_bytes(event)
                compiled[mode].update(split)
                live[event['id']] = (mode, split)
            elif ev == 'destroy':
                live.pop(event['id'], None)
        for mode, split in live.values():
            alive[mode].update(split)
        codemap = path.with_name(f'codemap-{pid}.txt')
        if codemap.exists():
            with open(codemap, errors='replace') as f:
                for line in f:
                    parts = line.split(' ', 4)
                    if len(parts) > 3 and parts[3] == 'stub':
                        stub_bytes['stubs'] += 1
                        stub_bytes['bytes'] += int(parts[2])
    return {'compiled': {k: dict(v) for k, v in compiled.items()},
            'alive_at_end': {k: dict(v) for k, v in alive.items()},
            'ic_stub_code': dict(stub_bytes)}


def main():
    observation = json.load(sys.stdin)
    report = json.loads(observation['stdout'][-1])
    print(json.dumps(codesize(report['stats'])))


if __name__ == '__main__':
    main()
