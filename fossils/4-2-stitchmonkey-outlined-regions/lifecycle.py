#!/usr/bin/env python3
"""The life of each region of outlined monomorphic Baseline code, from its
plan to its link or failure, and what failing the whole script costs.

A site is a region a monomorphic compile planned. Its first outcome is:

  linked-at-creation   linked when its code was created, its ICs having
                       their stubs.
  linked-after-N       linked by its fallback after it switched the frame to
                       the Baseline Interpreter N times to wait for stubs.
  failed-after-N       failed by its fallback after N such switches.
  script-failed        its fallback first ran after the script had failed.
  waiting-N            switched N times, its code freed before a link.
  never-ran            its fallback never ran and it never linked.

Per outcome: sites and the IC runs of their ICs. Also the switches to the
Baseline Interpreter of all fallbacks, and the links after the first, which
follow discarded stubs.

A monomorphic compile fails at its first exit or failed region:

  program-guard        a guard of a region program failed.
  loop-head-type       a type check where OSR enters a loop head failed.
  fallback:waits       a region failed after waiting MonoRegionMaxFallbacks
                       times.
  fallback:not-mono    a region failed as an IC can't come to have one stub
                       its program takes in, split by the stubs attached to
                       its ICs by then: :poly if one has two, :not-fusable if
                       one has a stub monomorphic compiles judged programs
                       can't take in (gc, op), else :other. not-fusable-ops
                       counts the JSOps of the ICs with such stubs.
  other                an exit at another pc.

For each failed compile, the IC runs of the next compile of its script are
split by where their ICs were in the failed compile: in the region that
failed it, in its other regions, or in no region. The next compile runs IC
chains, so runs in other regions are what keeping those regions would have
kept in regions, if they would have stayed monomorphic."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from mono_anatomy import IC_DISPOSITION, IC_ENTRY, IC_NO_INLINE, IC_OPS, IC_PC, Counters, \
    processes
from outlined import read

MAX_FALLBACKS = 3


def outcome(links, fallbacks):
    first_link = links[0] if links else None
    waits = 0
    for t, n, result in fallbacks:
        if first_link is not None and t > first_link:
            break
        if result == 'linked':
            return f'linked-after-{waits}'
        if result == 'failed':
            return f'failed-after-{waits}'
        if result == 'script-failed' and not waits:
            return 'script-failed'
        if result == 'interpreter':
            waits += 1
    if first_link is not None:
        return 'linked-at-creation' if not waits else f'linked-after-{waits}'
    return f'waiting-{waits}' if waits else 'never-ran'


def not_mono_cause(process, compile_id, pc, t, unfusable):
    """Why the region of the compile starting at pc couldn't link by time t."""
    c = process.compiles[compile_id]
    region = process.region_at(compile_id, pc)
    pcs = {ic[IC_PC] for ic in c['ics'] if ic[IC_DISPOSITION] == 'outlined'
           and region is not None and region.start <= ic[IC_PC] < region.end}
    stubs = defaultdict(list)
    for at, ic_pc, n, ops in process.attaches.get(c['s'], ()):
        if at > t:
            break
        if ic_pc in pcs:
            stubs[ic_pc].append((n, ops))
    if any(len(attached) > 1 or attached[-1][0] > 1 for attached in stubs.values()):
        return 'fallback:not-mono:poly', []
    culprits = [ic_pc for ic_pc, attached in stubs.items()
                if any(ops in unfusable for _, ops in attached)]
    if culprits:
        names = {p: process.tables.jsops[op]['name'] for p, op, _ in process.code(compile_id)}
        return 'fallback:not-mono:not-fusable', [names.get(p, '?') for p in culprits]
    return 'fallback:not-mono:other', []


def analyze_process(path, result):
    process = read(path)
    if process.tables is None:
        return
    unfusable = {ic[IC_OPS] for c in process.compiles.values() if c['why'] == 'mono'
                 for ic in c['ics'] if ic[IC_NO_INLINE] in ('gc', 'op')}
    tables = process.tables
    counters = Counters(path.with_suffix('.counters'))
    links = defaultdict(list)
    for t, compile_id, pc, _ in process.links:
        links[(compile_id, pc)].append(t)
    fallbacks = defaultdict(list)
    for t, compile_id, pc, n, outcome_ in process.fallbacks:
        fallbacks[(compile_id, pc)].append((t, n, outcome_))
        result['fallbacks'][outcome_] += 1
    causes = defaultdict(list)
    for t, compile_id, pc, n, outcome_ in process.fallbacks:
        if outcome_ == 'failed':
            ops = []
            if n > MAX_FALLBACKS:
                why = 'fallback:waits'
            else:
                why, ops = not_mono_cause(process, compile_id, pc, t, unfusable)
            causes[compile_id].append((t, why, pc, ops))
    for t, compile_id, pc in process.exits:
        causes[compile_id].append((t, None, pc, []))

    by_script = defaultdict(list)
    for compile_id, c in process.compiles.items():
        by_script[c['s']].append((c['t'], compile_id))
    for compiles in by_script.values():
        compiles.sort()

    for compile_id, regions in process.regions.items():
        c = process.compiles[compile_id]
        if c['why'] != 'mono':
            continue
        result['counts']['mono-compiles'] += 1
        for region in regions:
            site = (compile_id, region.start)
            row = result['sites'][outcome(links.get(site, []), fallbacks.get(site, []))]
            row['sites'] += 1
            row['ic-runs'] += region.ic_runs
            result['counts']['sites'] += 1
            result['counts']['relinks'] += max(0, len(links.get(site, [])) - 1)

        if compile_id not in causes:
            continue
        t, why, pc, ops = min(causes[compile_id])
        failing = process.region_at(compile_id, pc)
        if why is None:
            code = process.code(compile_id)
            names = {p: tables.jsops[op]['name'] for p, op, _ in code}
            ic_pcs = {ic[IC_PC] for ic in c['ics']}
            why = ('program-guard' if failing is not None and pc in ic_pcs else
                   'loop-head-type' if names.get(pc) == 'LoopHead' else 'other')
        row = result['failures'][why]
        row['compiles'] += 1
        row['region-ic-runs'] += sum(region.ic_runs for region in regions)
        for name in ops:
            result['not-fusable-ops'][name] += 1

        later = [other for at, other in by_script[c['s']] if at > c['t']]
        if not later:
            row['no-next-compile'] += 1
            continue
        nxt = process.compiles[later[0]]
        _, runs = counters.compile(nxt) if counters.file else (None, None)
        if not runs:
            continue
        for ic in nxt['ics']:
            n = runs[ic[IC_ENTRY]]
            region = process.region_at(compile_id, ic[IC_PC])
            where = ('failing-region' if region is not None and region is failing else
                     'other-regions' if region is not None else 'no-region')
            row[f'next-compile-ic-runs:{where}'] += n


def main():
    observation = json.load(sys.stdin)
    report = json.loads(observation['stdout'][-1])
    result = {'processes': 0, 'counts': Counter(), 'fallbacks': Counter(),
              'sites': defaultdict(Counter), 'failures': defaultdict(Counter),
              'not-fusable-ops': Counter()}
    for _, path in processes(report['stats']):
        result['processes'] += 1
        analyze_process(path, result)
    print(json.dumps(result))


if __name__ == '__main__':
    main()
