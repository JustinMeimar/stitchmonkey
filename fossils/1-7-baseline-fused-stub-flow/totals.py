#!/usr/bin/env python3
"""What the Baseline code of one counted launch ran, in total and per
workload, by label (mono or baseline, see common/launch.py):

  compiles, entries: compiles whose code ran, and their entries.
  op_runs: {JSOp: runs}, from the block counts.
  ic_runs: {disposition: runs of IC ops emitted that way}.
  inline_cacheir_runs: {CacheIR op: runs in inline stubs}.
  inline_guard_runs: {type, value, shape, slot, elements, state: runs of the
    guards of inline stubs, by the classes of common/elision.py, and
    type-omitted: runs of the type guards the compiler left out, knowing the
    types of their inputs}.

Comparing the launches as configured with those with Ion off shows how much
of each Ion leaves to Baseline code."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from elision import guard_class, guard_type, omitted_now
from launch import per_process, scripts
from mono_anatomy import IC_DISPOSITION


def count(path, benchmark):
    m = defaultdict(lambda: defaultdict(Counter))
    for labels, s in scripts(path, benchmark):
        cacheops = s.tables.cacheops
        rows = Counter()
        op_runs = Counter()
        ic_runs = Counter()
        cacheir = Counter()
        guards = Counter()
        rows['compiles'] += 1
        rows['entries'] += s.entries or 0
        for i, name in enumerate(s.names):
            runs = s.runs(i) if s.blocks[0].count is not None else None
            if runs:
                op_runs[name] += runs
            ic = s.ic(i)
            if ic is None:
                continue
            ic_run = s.ic_op_runs(i) or 0
            ic_runs[ic[IC_DISPOSITION]] += ic_run
            if ic[IC_DISPOSITION] == 'inline' and ic_run:
                for op, args in s.stubs.get(s.ops[i][0], ()):
                    cname = cacheops[op]
                    cacheir[cname] += ic_run
                    if cname.startswith('Guard'):
                        gtype = guard_type(cname, args)
                        guards['type' if gtype else guard_class(cname)] += ic_run
                        if gtype and args and omitted_now(ic, args[0], gtype):
                            guards['type-omitted'] += ic_run
        for label in labels:
            m[label]['totals'].update(rows)
            m[label]['op_runs'].update(op_runs)
            m[label]['ic_runs'].update(ic_runs)
            m[label]['inline_cacheir_runs'].update(cacheir)
            m[label]['inline_guard_runs'].update(guards)
    return {label: {k: dict(v) for k, v in parts.items()} for label, parts in m.items()}


def main():
    observation = json.load(sys.stdin)
    report = json.loads(observation['stdout'][-1])
    print(json.dumps(per_process(report['stats'], count, report['benchmark'])))


if __name__ == '__main__':
    main()
