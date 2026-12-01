#!/usr/bin/env python3
"""How many JitScripts of one counted launch reached each warm-up count in
POINTS, by the tier they were in there: interpreter (no Baseline code yet),
baseline, mono (monomorphic Baseline code) or ion. A JitScript runs from its
creation to its release, or to the end of the launch, reaching the last
warm-up count an event showed. Warm-up stops counting in Ion code, so a
JitScript that linked Ion code counts as ion at every later point. Its tier
between Baseline compiles is that of its last compile. Also the total
lifetimes and those created with a monomorphic hint, the same counts for
hinted lifetimes alone (at_hinted), and the monomorphic hint events: hints
set and removed, ICs leaving a hint (misses) and clears of all hints.

Browsertime's scripts are left out."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from launch import per_process
from mono_anatomy import is_harness, read_events

POINTS = [0, 1, 2, 3, 5, 7, 10, 15, 20, 30, 50, 70, 100, 150, 200, 300, 500, 700, 1000,
          1500, 2000, 3000, 5000, 7000, 10000, 15000, 20000, 30000, 50000, 70000, 100000]


def new_lifetime(event):
    return {'wu': event['wu'], 'hinted': event['hint'] >= 0, 'compiles': [],
            'ion': False, 'released': False}


def tier_at(lifetime, wu):
    if lifetime['ion'] and wu >= lifetime['ion_wu']:
        return 'ion'
    if wu > lifetime['wu']:
        return None
    current = 'interpreter'
    for compile_wu, mono in lifetime['compiles']:
        if compile_wu > wu:
            break
        current = 'mono' if mono else 'baseline'
    return current


def lifetimes(path, benchmark):
    by_jit = {}
    by_script = {}
    done = []
    hints = Counter()
    for event in read_events(path):
        ev = event['ev']
        if ev == 'hint':
            hints['set' if event['hint'] >= 0 else 'removed'] += 1
        elif ev == 'hintmiss':
            hints['misses'] += 1
        elif ev == 'hintsclear':
            hints['clears'] += 1
        elif ev == 'jitscript':
            if is_harness(event['file']):
                continue
            lifetime = new_lifetime(event)
            by_jit[event['jit']] = lifetime
            by_script[event['s']] = lifetime
        elif ev == 'release':
            lifetime = by_jit.pop(event['jit'], None)
            if lifetime:
                lifetime['wu'] = max(lifetime['wu'], event['wu'])
                lifetime['released'] = True
                done.append(lifetime)
        elif ev in ('compile', 'ion', 'exit'):
            lifetime = by_script.get(event['s'])
            if not lifetime or lifetime['released']:
                continue
            lifetime['wu'] = max(lifetime['wu'], event['wu'])
            if ev == 'compile':
                lifetime['compiles'].append((event['wu'], event['why'] == 'mono'))
            elif ev == 'ion':
                if not lifetime['ion']:
                    lifetime['ion_wu'] = event['wu']
                lifetime['ion'] = True
    done.extend(by_jit.values())

    at = defaultdict(Counter)
    at_hinted = defaultdict(Counter)
    totals = Counter()
    for lifetime in done:
        totals['lifetimes'] += 1
        totals['hinted'] += lifetime['hinted']
        for point in POINTS:
            tier = tier_at(lifetime, point)
            if tier:
                at[point][tier] += 1
                if lifetime['hinted']:
                    at_hinted[point][tier] += 1
    return {'totals': dict(totals), 'hints': dict(hints),
            'at': {str(p): dict(c) for p, c in at.items()},
            'at_hinted': {str(p): dict(c) for p, c in at_hinted.items()}}


def main():
    observation = json.load(sys.stdin)
    report = json.loads(observation['stdout'][-1])
    result = per_process(report['stats'], lifetimes, 'speedometer3')
    for key in ('at', 'at_hinted'):
        result[key] = {str(p): result.get(key, {}).get(str(p), {}) for p in POINTS}
    print(json.dumps(result))


if __name__ == '__main__':
    main()
