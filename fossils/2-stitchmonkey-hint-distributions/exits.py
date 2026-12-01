#!/usr/bin/env python3
"""Monomorphic compiles of one launch by properties of their script seen at
compile time, and how many of them exited to the Baseline Interpreter and
were discarded. Numeric properties are binned by deciles of the monomorphic
compiles, or by value when they have at most 10 values; a bin has its lowest
and highest value, its compiles, exited and discarded compiles, and the
fraction that exited. Properties:

- bytecode: bytes of bytecode.
- ics, inline, empty, polymorphic, unhinted, failures: IC ops, those emitted
  inline, without a stub, with more than one stub, monomorphic but left out
  by the script's monomorphic hint, and whose IC had failures.
- loops: loop heads.
- wu: warm-up count at compile.
- attaches: IC stubs attached to the script before the compile.
- quiet_ms: time from the script's last attach to the compile.
- compile: the how-manyth monomorphic compile of the script this was.
- offthread: compiled off thread.
- hinted: its JitScript was created with a monomorphic hint, or -1 when the
  launch has no JitScript events.
- workload: the Speedometer 3 workload of the script, by value.

Browsertime's scripts are left out."""
from collections import defaultdict
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from launch import per_process
from mono_anatomy import IC_DISPOSITION, IC_FAILURES, IC_STUBS, Tables, decode_bytecode, \
    is_harness
import workloads

ATTACH = re.compile(r'"ev":"attach","t":(\d+),"s":"([^"]+)"')
DECILES = 10


def compiles(path, benchmark):
    tables = None
    attaches = defaultdict(int)
    last_attach = {}
    mono_compiles = defaultdict(int)
    hinted = {}
    rows = {}
    with open(path, errors='replace') as f:
        for line in f:
            if match := ATTACH.search(line, 0, 80):
                t, s = match.groups()
                attaches[s] += 1
                last_attach[s] = int(t)
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            ev = event['ev']
            if ev == 'init':
                tables = Tables(event)
            elif ev == 'jitscript':
                hinted[event['s']] = int(event['hint'] >= 0)
            elif ev == 'compile' and event['why'] == 'mono' and not is_harness(event['file']):
                s = event['s']
                mono_compiles[s] += 1
                ics = event['ics']
                ops = decode_bytecode(tables, event['bc'])
                quiet = (event['t'] - last_attach[s]) / 1e6 if s in last_attach else -1
                rows[event['id']] = {
                    'bytecode': len(event['bc']) // 2,
                    'ics': len(ics),
                    'inline': sum(ic[IC_DISPOSITION] == 'inline' for ic in ics),
                    'empty': sum(ic[IC_DISPOSITION] == 'empty' for ic in ics),
                    'polymorphic': sum(ic[IC_STUBS] > 1 for ic in ics),
                    'unhinted': sum(ic[IC_DISPOSITION] == 'unhinted' for ic in ics),
                    'failures': sum(bool(ic[IC_FAILURES]) for ic in ics),
                    'loops': sum(tables.jsops[op]['name'] == 'LoopHead' for _, op, _ in ops),
                    'wu': event['wu'],
                    'attaches': attaches[s],
                    'quiet_ms': quiet,
                    'compile': mono_compiles[s],
                    'offthread': event.get('offthread', 0),
                    'hinted': hinted.get(s, -1),
                    'workload': workloads.speedometer3(event['file']) or 'none',
                    'exited': 0, 'discarded': 0,
                }
            elif ev == 'exit' and event['id'] in rows:
                rows[event['id']]['exited'] = 1
            elif ev == 'discard' and event['id'] in rows:
                rows[event['id']]['discarded'] = 1
    return {'rows': list(rows.values())}


def outcome(rows):
    n = len(rows)
    exited = sum(r['exited'] for r in rows)
    return {'compiles': n, 'exited': exited, 'discarded': sum(r['discarded'] for r in rows),
            'exited_fraction': exited / n if n else 0}


def bins(rows, key):
    rows = sorted(rows, key=lambda r: r[key])
    values = sorted({r[key] for r in rows})
    if len(values) <= DECILES:
        groups = [[r for r in rows if r[key] == v] for v in values]
    else:
        groups = []
        start = 0
        for i in range(1, DECILES + 1):
            end = len(rows) * i // DECILES
            # Equal values stay in one bin.
            while 0 < end < len(rows) and rows[end][key] == rows[end - 1][key]:
                end += 1
            if end > start:
                groups.append(rows[start:end])
                start = end
    return [{'low': g[0][key], 'high': g[-1][key], **outcome(g)} for g in groups]


def main():
    observation = json.load(sys.stdin)
    report = json.loads(observation['stdout'][-1])
    rows = per_process(report['stats'], compiles, 'speedometer3').get('rows', [])
    out = {'total': outcome(rows)}
    keys = [k for k in (rows[0] if rows else {}) if k not in ('exited', 'discarded', 'workload')]
    for key in keys:
        out[key] = bins(rows, key)
    by_workload = defaultdict(list)
    for r in rows:
        by_workload[r['workload']].append(r)
    out['workload'] = {name: outcome(g) for name, g in sorted(by_workload.items())}
    print(json.dumps(out))


if __name__ == '__main__':
    main()
