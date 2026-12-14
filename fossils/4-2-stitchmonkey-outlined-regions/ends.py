#!/usr/bin/env python3
"""What ends the regions of outlined monomorphic Baseline code, and where the
IC runs of monomorphic compiles go that no region takes in.

A region the compile planned (the regions of its compile event) ends:

  test             with a test, the last op it takes in.
  end-of-script    at the end of the bytecode.
  jump-target      before a jump target.
  op:NAME          before an op without an IC it can't take in.
  ic-op:NAME       before an IC op of no form it takes in.
  ic:DISPOSITION   before an IC op whose IC it can't take in, by how the
                   compile emitted it, with for stubs it can't take in why
                   (gc, nocopy, or op and the CacheOp).
  limit            before an op it could take in, whose region starts there:
                   the plan's operand or stub data limit, or MAX_ICS ICs.

Weights are the regions, the IC runs of their ICs and the runs of the IC op
the region ended before, if it has an IC. IC runs outside regions in
monomorphic compiles are given by disposition the same way."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from mono_anatomy import (IC_DISPOSITION, IC_ENTRY, IC_NO_INLINE, IC_NO_INLINE_OP, IC_PC,
                          Counters, processes)
from outlined import BLOCK_STARTS, FRAME_OPS, IC_FORM_OPS, MAX_ICS, TEST_OPS, read

TOP = 60
ICS_BIN = 13


def ic_reason(tables, ic):
    disposition = ic[IC_DISPOSITION]
    why = ic[IC_NO_INLINE]
    if not why:
        return f'ic:{disposition}'
    if why == 'op':
        return f'ic:{disposition}:op:{tables.cacheops[ic[IC_NO_INLINE_OP]]}'
    return f'ic:{disposition}:{why}'


def end_reason(tables, code, index, ics, region, starts):
    """Why the region ends before op index, the first op after it."""
    last = tables.jsops[code[index - 1][1]]['name']
    if last in TEST_OPS:
        return 'test'
    if index == len(code):
        return 'end-of-script'
    pc, op, _ = code[index]
    name = tables.jsops[op]['name']
    if name in BLOCK_STARTS:
        return 'jump-target'
    if pc in starts:
        return 'limit:max-ics' if region.num_ics == MAX_ICS else 'limit'
    ic = ics.get(pc) if tables.jsops[op]['ic'] else None
    if ic is None:
        return 'limit' if name in FRAME_OPS else f'op:{name}'
    if name not in IC_FORM_OPS and name not in TEST_OPS:
        return f'ic-op:{name}'
    return ic_reason(tables, ic)


def analyze_process(path, result):
    process = read(path)
    if process.tables is None:
        return
    tables = process.tables
    counters = Counters(path.with_suffix('.counters'))
    ends = result['ends']
    for compile_id, regions in process.regions.items():
        c = process.compiles[compile_id]
        if c['why'] != 'mono':
            continue
        code = process.code(compile_id)
        index = {pc: i for i, (pc, _, _) in enumerate(code)}
        ics = {ic[IC_PC]: ic for ic in c['ics']}
        _, runs = counters.compile(c) if counters.file else (None, None)
        starts = {region.start for region in regions}
        inside = set()
        result['counts']['mono-compiles'] += 1
        for region in regions:
            inside.update(region.entries)
            end = index.get(region.end, len(code))
            reason = end_reason(tables, code, end, ics, region, starts)
            row = ends[reason]
            row['regions'] += 1
            row['region-ic-runs'] += region.ic_runs
            if end < len(code) and runs and code[end][0] in ics:
                row['ic-runs-at-end'] += runs[ics[code[end][0]][IC_ENTRY]]
            result['ic-runs-by-region-ics'][str(min(region.num_ics, ICS_BIN))] += \
                region.ic_runs
            result['counts']['regions'] += 1
            result['counts']['region-ic-runs'] += region.ic_runs
        for ic in c['ics']:
            n = runs[ic[IC_ENTRY]] if runs else 0
            result['counts']['mono-ic-runs'] += n
            if ic[IC_ENTRY] not in inside:
                result['outside'][ic_reason(tables, ic)] += n


def main():
    observation = json.load(sys.stdin)
    report = json.loads(observation['stdout'][-1])
    result = {'processes': 0, 'counts': Counter(), 'ends': defaultdict(Counter),
              'ic-runs-by-region-ics': Counter(), 'outside': Counter()}
    for _, path in processes(report['stats']):
        result['processes'] += 1
        analyze_process(path, result)
    result['ends'] = dict(sorted(result['ends'].items(),
                                 key=lambda e: -e[1]['region-ic-runs'] - e[1]['ic-runs-at-end'])[:TOP])
    result['outside'] = dict(result['outside'].most_common(TOP))
    result['ic-runs-by-region-ics'] = {(f'{k}+' if k == str(ICS_BIN) else k): v for k, v in
                                       sorted(result['ic-runs-by-region-ics'].items(),
                                              key=lambda e: int(e[0]))}
    print(json.dumps(result))


if __name__ == '__main__':
    main()
