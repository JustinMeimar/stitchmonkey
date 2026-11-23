#!/usr/bin/env python3
"""What happens to Baseline compiles in one launch: why scripts were or weren't
compiled monomorphic, how each IC op was emitted and why stubs weren't
inline, which monomorphic code exited and at which IC, what the IC attached
next at that op, and, in counted launches, how often Baseline code ran each
kind of IC."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from mono_anatomy import (CHAIN_DISPOSITIONS, IC_DISPOSITION, IC_ENTRY, IC_FAILURES,
                          IC_MODE, IC_NO_INLINE, IC_NO_INLINE_OP, IC_OPS, IC_PC,
                          IC_STUBS, MODES, Counters, Tables, processes, read_events,
                          stub_ops)


def ops_text(ops):
    return '.'.join(str(op) for op, _ in stub_ops(ops))


def lifecycle(stats):
    m = defaultdict(Counter)
    for pid, path in processes(stats):
        m['processes']['count'] += 1
        counters = Counters(path.with_suffix('.counters'))
        tables = None
        compiles = {}
        exited = {}
        for event in read_events(path):
            ev = event['ev']
            if ev == 'init':
                tables = Tables(event)
                continue
            m['events'][ev] += 1
            if ev == 'compile':
                compile_lifecycle(m, tables, counters, event)
                bytecode = event['bc']
                compiles[event['id']] = {
                    ic[IC_PC]: (ic, tables.jsops[int(bytecode[2 * ic[IC_PC]:2 * ic[IC_PC] + 2], 16)]['name'])
                    for ic in event['ics']}
            elif ev == 'exit':
                ic, jsop = compiles.get(event['id'], {}).get(event['pc'], (None, '?'))
                if event['id'] not in exited:
                    m['mono_code']['exited'] += 1
                exited.setdefault(event['id'], set()).add(event['pc'])
                disposition = ic[IC_DISPOSITION] if ic else '?'
                m['exits']['count'] += 1
                m['exits_by_disposition'][disposition] += 1
                m['exits_by_op'][f'{jsop}/{disposition}'] += 1
                if ic:
                    pending = m.setdefault('_pending', {})
                    pending[(event['s'], event['pc'])] = ops_text(ic[IC_OPS])
            elif ev == 'attach':
                pending = m.get('_pending', {})
                key = (event['s'], event['pc'])
                if key in pending:
                    old = pending.pop(key)
                    same = old == ops_text(event['ops'])
                    kind = tables.kinds[event['kind']]
                    label = 'same_cacheir' if same else 'different_cacheir'
                    m['attach_after_exit'][label] += 1
                    m['attach_after_exit_by_kind'][f'{kind}/{label}'] += 1
                m['attaches_by_stubs'][min(event['n'], 5)] += 1
                m['attaches_by_mode'][MODES[event['mode']]] += 1
            elif ev in ('invalidate', 'discard'):
                m['mono_code'][ev] += 1
        for key in m.pop('_pending', {}):
            m['attach_after_exit']['none'] += 1
    scripts = m.pop('_scripts', Counter())
    m['scripts']['compiled'] = len(scripts)
    for compiles in scripts.values():
        m['compiles_per_script'][min(compiles, 10)] += 1
    script_runs = m.pop('_script_runs', Counter())
    if script_runs:
        m['top_scripts_by_ic_runs'] = dict(script_runs.most_common(TOP_SCRIPTS))
    return {key: dict(value) for key, value in m.items()}


TOP_SCRIPTS = 25


def compile_lifecycle(m, tables, counters, event):
    why = event['why']
    m['compiles'][why] += 1
    location = f"{event['file']}:{event['line']}:{event['col']}"
    m['_scripts'][location] += 1
    entries, runs = counters.compile(event)
    if entries is not None:
        m['entries'][why] += entries
        m['_script_runs'][f'{location} {why}'] += sum(runs)
    breakers = 0
    bytecode = event['bc']
    for ic in event['ics']:
        jsop = tables.jsops[int(bytecode[2 * ic[IC_PC]:2 * ic[IC_PC] + 2], 16)]['name']
        disposition = ic[IC_DISPOSITION]
        mode = 'mono' if why == 'mono' else 'baseline'
        m['ics'][f'{mode}/{disposition}'] += 1
        ic_runs = runs[ic[IC_ENTRY]] if runs else 0
        m['ics_by_op'][f'{mode}/{jsop}/{disposition}'] += 1
        if runs:
            m['ic_runs'][f'{mode}/{disposition}'] += ic_runs
            m['ic_runs_by_op'][f'{mode}/{jsop}/{disposition}'] += ic_runs
        if why == 'mono' and ic[IC_NO_INLINE]:
            reason = ic[IC_NO_INLINE]
            if reason == 'op':
                reason = f'op:{tables.cacheops[ic[IC_NO_INLINE_OP]]}'
            m['no_inline'][reason] += 1
            m['no_inline_by_op'][f'{jsop}/{ic[IC_NO_INLINE]}'] += 1
            if runs:
                m['no_inline_runs'][reason] += ic_runs
        if why == 'not-mono':
            stubs = ic[IC_STUBS]
            broken = []
            if stubs > 1:
                broken.append('stubs')
            if ic[IC_MODE]:
                broken.append(MODES[ic[IC_MODE]])
            if ic[IC_FAILURES]:
                broken.append('failures')
            if broken:
                breakers += 1
                m['not_mono_ics'][','.join(broken)] += 1
                m['not_mono_ics_by_op'][jsop] += 1
                if runs:
                    m['not_mono_ic_runs'][','.join(broken)] += ic_runs
    if why == 'not-mono':
        m['not_mono_scripts_by_breakers'][min(breakers, 10)] += 1
    if why == 'mono':
        m['mono_code']['compiled'] += 1


def main():
    observation = json.load(sys.stdin)
    report = json.loads(observation['stdout'][-1])
    print(json.dumps(lifecycle(report['stats'])))


if __name__ == '__main__':
    main()
