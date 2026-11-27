#!/usr/bin/env python3
"""The loops of the Baseline code of one counted launch and what their bodies
ran, by label (mono or baseline, see common/launch.py):

  op_runs_by_depth: {depth: {JSOp: runs}}, depth being how many loops the op
    is in, 0 outside loops.
  summary: loops compiled, loops whose head ran, iterations (head entries),
    entries from outside (iterations less back edges taken), OSR entries
    (head entries no edge explains), and loops whose entries the counts don't
    determine.
  loops: a row per loop whose head ran, summed over the compiles of its
    script, with the fields of ROW.

The local and argument fields count the GetLocal, GetArg, SetLocal and SetArg
ops of the body, which Baseline code loads from and stores to the frame."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from elision import guard_type
from launch import per_process, scripts
from mono_anatomy import IC_DISPOSITION

ROW = ['label', 'file', 'line', 'column', 'head_pc', 'depth', 'body_ops', 'compiles',
       'iterations', 'entries', 'osr_entries', 'slots_read', 'slots_set',
       'slot_reads_run', 'slot_sets_run', 'ic_runs', 'inline_ic_runs',
       'inline_guard_runs', 'inline_type_guard_runs']
SUMS = ROW.index('compiles')
READS = {'GetLocal', 'GetArg'}
SETS = {'SetLocal', 'SetArg'}


def loop_row(s, loop):
    reads, sets = set(), set()
    row = Counter()
    ops = 0
    for b in loop.body:
        blk = s.blocks[b]
        for i in range(blk.first, blk.end):
            ops += 1
            name, imm = s.names[i], s.ops[i][2]
            runs = s.runs(i) or 0
            if name in READS:
                reads.add((name, imm))
                row['slot_reads_run'] += runs
            elif name in SETS:
                sets.add((name, imm))
                row['slot_sets_run'] += runs
            ic = s.ic(i)
            if ic is None:
                continue
            ic_run = s.ic_op_runs(i) or 0
            row['ic_runs'] += ic_run
            if ic[IC_DISPOSITION] == 'inline':
                row['inline_ic_runs'] += ic_run
                for op, args in s.stubs.get(s.ops[i][0], ()):
                    cname = s.tables.cacheops[op]
                    if cname.startswith('Guard'):
                        row['inline_guard_runs'] += ic_run
                        if guard_type(cname, args):
                            row['inline_type_guard_runs'] += ic_run
    row.update(compiles=1, iterations=loop.iterations or 0, entries=loop.entries or 0,
               osr_entries=s.extra(loop.head) or 0)
    return ops, len(reads), len(sets), row


def count(path, benchmark):
    by_depth = defaultdict(lambda: defaultdict(Counter))
    summary = defaultdict(Counter)
    rows = {}
    for labels, s in scripts(path, benchmark):
        if s.blocks[0].count is None:
            continue
        depth_runs = defaultdict(Counter)
        for i, name in enumerate(s.names):
            if runs := s.runs(i):
                depth_runs[s.depth[i]][name] += runs
        sm = Counter(loops=len(s.loops))
        for loop in s.loops:
            if loop.entries is None:
                sm['unknown_entries'] += 1
            if not loop.iterations:
                continue
            sm['run'] += 1
            sm['iterations'] += loop.iterations
            sm['entries'] += loop.entries or 0
            sm['osr_entries'] += s.extra(loop.head) or 0
            ops, nreads, nsets, counts = loop_row(s, loop)
            e = s.event
            key = (labels[0], e['file'], e['line'], e['col'], s.ops[s.blocks[loop.head].first][0])
            if key not in rows:
                rows[key] = [*key, loop.depth, ops, *([0] * (len(ROW) - SUMS))]
                rows[key][ROW.index('slots_read')] = nreads
                rows[key][ROW.index('slots_set')] = nsets
            row = rows[key]
            for field, value in counts.items():
                row[ROW.index(field)] += value
        for label in labels:
            for depth, runs in depth_runs.items():
                by_depth[label][depth].update(runs)
            summary[label].update(sm)
    return {'op_runs_by_depth': {l: {d: dict(r) for d, r in v.items()}
                                 for l, v in by_depth.items()},
            'summary': {l: dict(v) for l, v in summary.items()},
            'loops': [dict(zip(ROW, row)) for row in rows.values()]}


def main():
    observation = json.load(sys.stdin)
    report = json.loads(observation['stdout'][-1])
    print(json.dumps(per_process(report['stats'], count, report['benchmark'])))


if __name__ == '__main__':
    main()
