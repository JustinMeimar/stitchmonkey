#!/usr/bin/env python3
"""JitScript lifetimes of one counted launch, in bins of BIN: those that
never linked Ion code (no_ion) by the warm-up count their script reached,
and those that did (ion) by the warm-up count when they first linked it, as
warm-up stops counting in Ion code. A lifetime runs from the creation of a
JitScript to its release, or to the end of the launch, where its warm-up
count is the last one an event showed. Per bin:

- lifetimes, alive_at_end: all lifetimes, and those never released.
- hinted: created with a monomorphic hint.
- baseline, mono: compiled Baseline code, and monomorphic code.
- ion, mono_ion: linked Ion code, and while running monomorphic code.
- tier: lifetimes by the furthest tier they reached, each counted once:
  none, baseline, mono (compiled monomorphic code), and baseline_ion or
  mono_ion when they then linked Ion code.
- wu_at_baseline: summed warm-up counts at the first Baseline compile, the
  warm-ups spent before Baseline code.
- baseline_entries, baseline_ic_runs, mono_entries, mono_ic_runs: entries
  and IC runs of the lifetime's Baseline code that is not and is monomorphic.

Browsertime's scripts are left out."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from launch import per_process
from mono_anatomy import Counters, is_harness, read_events

BIN = 100
LAST_BIN = 3000


def bin_of(wu):
    low = min(wu // BIN * BIN, LAST_BIN)
    return f'{low}+' if low == LAST_BIN else f'{low}-{low + BIN - 1}'


def new_lifetime(event):
    return {'wu': event['wu'], 'hinted': event['hint'] >= 0, 'compiles': [],
            'wu_at_baseline': None, 'ion': False, 'mono_ion': False, 'released': False}


def tier(lifetime):
    if not lifetime['compiles']:
        return 'none'
    mono = any(mono for mono, _, _ in lifetime['compiles'])
    name = 'mono' if mono else 'baseline'
    return f'{name}_ion' if lifetime['ion'] else name


def lifetimes(path, benchmark):
    counters = Counters(path.with_suffix('.counters'))
    by_jit = {}
    by_script = {}
    done = []
    for event in read_events(path):
        ev = event['ev']
        if ev == 'jitscript':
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
                if lifetime['wu_at_baseline'] is None:
                    lifetime['wu_at_baseline'] = event['wu']
                lifetime['compiles'].append(
                    (event['why'] == 'mono', *counters.compile(event)))
            elif ev == 'ion':
                if not lifetime['ion']:
                    lifetime['ion_wu'] = event['wu']
                lifetime['ion'] = True
                lifetime['mono_ion'] |= bool(event['mono'])
    done.extend(by_jit.values())

    bins = {'no_ion': defaultdict(Counter), 'ion': defaultdict(Counter)}
    for lifetime in done:
        if lifetime['ion']:
            m = bins['ion'][bin_of(lifetime['ion_wu'])]
        else:
            m = bins['no_ion'][bin_of(lifetime['wu'])]
        m['lifetimes'] += 1
        m['alive_at_end'] += not lifetime['released']
        m['hinted'] += lifetime['hinted']
        m['baseline'] += bool(lifetime['compiles'])
        m['mono'] += any(mono for mono, _, _ in lifetime['compiles'])
        m['ion'] += lifetime['ion']
        m['mono_ion'] += lifetime['mono_ion']
        m['wu_at_baseline'] += lifetime['wu_at_baseline'] or 0
        m[f'tier_{tier(lifetime)}'] += 1
        for mono, entries, runs in lifetime['compiles']:
            kind = 'mono' if mono else 'baseline'
            m[f'{kind}_entries'] += entries or 0
            m[f'{kind}_ic_runs'] += sum(runs) if runs else 0
    return {group: {key: dict(value) for key, value in group_bins.items()}
            for group, group_bins in bins.items()}


def main():
    observation = json.load(sys.stdin)
    report = json.loads(observation['stdout'][-1])
    result = per_process(report['stats'], lifetimes, 'speedometer3')
    order = lambda key: int(key.split('-')[0].rstrip('+'))
    print(json.dumps({group: {key: result[group][key] for key in sorted(result[group], key=order)}
                      for group in ('no_ion', 'ion') if group in result}))


if __name__ == '__main__':
    main()
