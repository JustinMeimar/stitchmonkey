#!/usr/bin/env python3
"""The SuperStub surface of one counted launch: Baseline IC runs by the static
pattern of the region they run in and by the stub variant of that pattern,
under several definitions of a region.

A region is a run of ops of one Baseline compile that one SuperStub would do.
Its pattern is its op sequence: the JSOp of each IC op, and the other ops it
takes in with their local and argument indices renumbered by first use in the
region and their constants by kind only, as a program reads those from its
stub data. Its variant is the CacheIR of the stub of each of its ICs, or of
each of their stubs for polymorphic ICs. A SuperStub is a region of two or
more ICs, with one pattern and one variant: fusing N ICs elides N - 1 IC
dispatches. Regions of one IC elide none and are only counted apart.
Patterns and SuperStubs are counted launch-wide.

The stubs of an IC are those attached to it from the time the previous
Baseline code of its script was freed until its own code was, as 3-2 takes
them, except that failed monomorphic code discarded for a compile with IC
chains leaves the script's stubs in place: monomorphic if exactly one specialized stub was attached, polymorphic
if more, all specialized, megamorphic otherwise, and empty if none. Whether a
region program can take in a stub is what monomorphic compiles of the launch
judged of its CacheIR (outlined, or chain-called for GC calls or an op it
can't take in; stubs it couldn't copy for holding nursery cells count as
fusable), or else, for CacheIR no compile judged, whether every op of it is
in some stub they judged fusable.

Definitions:

  engine          what the outlined engine plans (BaselineCodeGen.cpp,
                  monoRegionForm): frame ops, constants and IC ops of the
                  engine's forms with one fusable stub, ended by jump targets,
                  other ops and IC ops of other forms or stubs, and after a
                  test, at most 12 ICs. A test whose IC has no stub is taken to
                  test a boolean, without an IC. Operand and stub data limits
                  are not modelled, and GetArg, SetArg and FunctionThis are
                  taken in as if the script had no arguments object and was
                  strict.
  cheap-ops       engine, also taking in ops without an IC that need no VM
                  call (CHEAP), and with no limit on ICs.
  cheap-ops-poly  cheap-ops, also taking in polymorphic ICs whose stubs are
                  all fusable.
  block           the basic block: every op of it, with the IC ops cheap-ops
                  takes in as its ICs and the others as ops of its pattern.
  trace           cheap-ops over chains of blocks joined along the edge each
                  block leaves by most often, when it is also the edge its
                  successor is entered by most often and doesn't enter a loop
                  head: tests and gotos at the joins don't end the region and
                  are in its pattern with the way the chain went.

Weights are IC runs from the JS_MONO_COUNTS counters, which count an IC of a
region each time the region is entered. In a trace, the runs of an IC past a
join are capped by the runs of the edges the chain took to it. IC dispatches
elided are the runs of a SuperStub's ICs after its first, N - 1 per run of a
SuperStub of N ICs.

Workloads are those of common/workloads.py; a pattern or SuperStub is shared
when a region of another workload has it too."""
import bisect
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from flow import Script
from mono_anatomy import (IC_DISPOSITION, IC_ENTRY, IC_NO_INLINE, IC_OPS, Counters, Tables,
                          processes, read_events, stub_ops)
from outlined import BLOCK_STARTS, FRAME_OPS, IC_FORM_OPS, MAX_ICS, TEST_OPS
import workloads

KEEPS = {'GetLocal', 'SetLocal', 'GetArg', 'GetFrameArg', 'SetArg', 'FunctionThis', 'Pop',
         'PopN', 'Dup', 'Dup2', 'Swap'}
SKIPPED = {'Nop', 'NopDestructuring', 'NopIsAssignOp', 'Lineno'}
CONSTANTS = {'Undefined': 'Undefined', 'Null': 'Null', 'True': 'Bool', 'False': 'Bool',
             'Zero': 'Int32', 'One': 'Int32', 'Int8': 'Int32', 'Uint16': 'Int32',
             'Uint24': 'Int32', 'Int32': 'Int32', 'Double': 'Double', 'String': 'String'}
assert KEEPS | SKIPPED | set(CONSTANTS) == FRAME_OPS
# Ops without an IC whose Baseline code needs no VM call on its fast path.
CHEAP = {'GetAliasedVar', 'SetAliasedVar', 'InitLexical', 'InitAliasedLexical', 'CheckLexical',
         'CheckAliasedLexical', 'Callee', 'EnvCallee', 'Pick', 'Unpick', 'DupAt',
         'IsNullOrUndefined', 'Void', 'StrictConstantEq', 'StrictConstantNe', 'CheckIsObj',
         'DebugLeaveLexicalEnv', 'Goto'}

DEFINITIONS = {
    'engine': {'cheap': False, 'poly': False, 'max_ics': MAX_ICS},
    'cheap-ops': {'cheap': True, 'poly': False, 'max_ics': None},
    'cheap-ops-poly': {'cheap': True, 'poly': True, 'max_ics': None},
    'block': {'block': True},
    'trace': {'cheap': True, 'poly': False, 'max_ics': None, 'trace': True},
}
TOP = (1, 10, 100, 1000, 10000)
SURFACE_PATTERNS = 100
SURFACE_VARIANTS = 20
VARIANT_BINS = (1, 2, 3, 4, 5, 10, 20)
ICS_BIN = 13


def short_hash(*parts):
    return hashlib.blake2b('\0'.join(parts).encode(), digest_size=6).hexdigest()


class Fusable:
    """Whether region programs take in a stub's CacheIR, as the monomorphic
    compiles of the process judged it, or else by its ops."""

    def __init__(self):
        self.verdicts = {}
        self.good = None
        self.judged = Counter()

    def judge(self, ic):
        ops = ic[IC_OPS]
        if not ops:
            return
        if ic[IC_DISPOSITION] in ('outlined', 'inline') or ic[IC_NO_INLINE] == 'nocopy':
            self.verdicts.setdefault(ops, True)
        elif ic[IC_NO_INLINE] in ('gc', 'op'):
            self.verdicts[ops] = False

    def __call__(self, ops):
        if ops in self.verdicts:
            self.judged['judged'] += 1
            return self.verdicts[ops]
        if self.good is None:
            self.good = {op for text, ok in self.verdicts.items() if ok
                         for op, _ in stub_ops(text)}
        self.judged['by-ops'] += 1
        return all(op in self.good for op, _ in stub_ops(ops))


def ic_stubs(attaches, start, end):
    """{pc: (class, [CacheIR])} of the ICs with stubs attached in [start, end]."""
    by_pc = defaultdict(list)
    for at, pc, n, mode, ops in attaches[bisect.bisect_left(attaches, (start,)):]:
        if end is not None and at > end:
            break
        by_pc[pc].append((n, mode, ops))
    stubs = {}
    for pc, attached in by_pc.items():
        if any(mode != 0 for _, mode, _ in attached):
            stubs[pc] = ('megamorphic', [])
        elif len(attached) == 1 and attached[0][0] == 1:
            stubs[pc] = ('monomorphic', [attached[0][2]])
        else:
            stubs[pc] = ('polymorphic', sorted({ops for _, _, ops in attached}))
    return stubs


class Ops:
    """Per op of a compile: its name, and for IC ops their entry, runs and
    stub class, with 'fusable' and 'poly-fusable' for those region programs
    take in."""

    def __init__(self, tables, script, stubs, fusable):
        self.script = script
        self.names = script.names
        self.ndefs = [tables.jsops[op]['ndefs'] for _, op, _ in script.ops]
        self.imm = [imm for _, _, imm in script.ops]
        self.ic = [None] * len(script.ops)
        self.classes = Counter()
        for i, (pc, op, _) in enumerate(script.ops):
            ic = script.ic(i)
            if ic is None:
                continue
            runs = script.ic_runs[ic[IC_ENTRY]] if script.ic_runs else 0
            cls, ops = stubs.get(pc, ('empty', []))
            if cls == 'monomorphic':
                cls = 'fusable' if fusable(ops[0]) else 'not-fusable'
            elif cls == 'polymorphic' and all(fusable(text) for text in ops):
                cls = 'poly-fusable'
            self.ic[i] = (cls, ops, runs)
            self.classes[cls] += runs


class Region:
    __slots__ = ('pattern', 'variant', 'runs', 'ics', 'first', 'last')

    def __init__(self, first):
        self.pattern = []
        self.variant = []
        self.runs = []
        self.ics = []
        self.first = first
        self.last = first


def renumbered(numbers, kind, index):
    return f'{kind}{numbers.setdefault((kind, index), len(numbers))}'


def op_element(name, imm, numbers):
    """The pattern element of an op without an IC, or None if it has none."""
    if name in SKIPPED or name in BLOCK_STARTS:
        return None
    if name in CONSTANTS:
        return CONSTANTS[name]
    index = int.from_bytes(imm[:2] if name in ('GetArg', 'SetArg', 'GetFrameArg') else imm[:3],
                           'little') if imm else 0
    if name in ('GetLocal', 'SetLocal'):
        return name[:3] + renumbered(numbers, 'L', index)
    if name in ('GetArg', 'GetFrameArg', 'SetArg'):
        return name[:3] + renumbered(numbers, 'A', index)
    if name in ('GetAliasedVar', 'SetAliasedVar', 'InitAliasedLexical',
                'CheckAliasedLexical'):
        return f'{name}:h{imm[0]}'
    if name == 'PopN':
        return f'PopN{index & 0xffff}'
    return name


def find_regions(ops, path, joins, config):
    """The regions of the ops at the indices of path, in order. joins maps
    the indices of ops at the joins of a chain of blocks to the way the chain
    went, or to None for jump targets it went through."""
    regions = []
    current = None
    numbers = {}
    through = None

    def close():
        nonlocal current
        if current is not None and current.runs:
            regions.append(current)
        current = None

    for i in path:
        name = ops.names[i]
        if name in BLOCK_STARTS:
            if i in joins:
                through = joins[i] if through is None else min(through, joins[i])
                continue
            close()
            through = None
            continue
        ic = ops.ic[i]
        cls = ic[0] if ic else None
        takes = cls == 'fusable' or (cls == 'poly-fusable' and config.get('poly'))
        if config.get('block'):
            if current is None:
                current, numbers = Region(i), {}
            if takes:
                add_ic(current, i, name, ic, through)
            else:
                element = op_element(name, ops.imm[i], numbers)
                if element is not None:
                    current.pattern.append(element)
            continue

        if name in TEST_OPS:
            if takes or cls == 'empty':
                if current is None:
                    current, numbers = Region(i), {}
                if takes:
                    add_ic(current, i, name, ic, through)
                else:
                    current.pattern.append(name)
                if i in joins:
                    current.pattern[-1] += f'>{joins[i][1]}'
                    through = joins[i][0] if through is None else min(through, joins[i][0])
                    continue
            close()
            continue
        if ic is not None:
            if not takes or name not in IC_FORM_OPS or ops.ndefs[i] != 1:
                close()
                continue
            if config['max_ics'] and current is not None and \
                    len(current.runs) == config['max_ics']:
                close()
            if current is None:
                current, numbers = Region(i), {}
            add_ic(current, i, name, ic, through)
            continue
        if name in KEEPS or name in CONSTANTS or name in SKIPPED or (
                config.get('cheap') and name in CHEAP):
            if name == 'Goto' and i in joins:
                through = joins[i][0] if through is None else min(through, joins[i][0])
                continue
            if current is None:
                current, numbers = Region(i), {}
            current.last = i
            element = op_element(name, ops.imm[i], numbers)
            if element is not None:
                current.pattern.append(element)
            continue
        close()
    close()
    return regions


def add_ic(region, i, name, ic, through):
    cls, stubs, runs = ic
    region.ics.append(i)
    region.last = i
    region.pattern.append(name)
    region.variant.append('|'.join(stubs))
    region.runs.append(runs if through is None else min(runs, through))


def chains(script):
    """Lists of block indices joined along the edges that are the most taken
    out of their source and into their target, never into a loop head."""
    def best(pairs):
        known = [(count, other) for other, count in pairs if count]
        return max(known)[1] if known else None

    nexts = {}
    for b in script.blocks:
        succ = best((s, script.edges.get((b.index, s))) for s in b.succs)
        if succ is None or succ == b.index or \
                script.names[script.blocks[succ].first] == 'LoopHead':
            continue
        pred = best((p, script.edges.get((p, succ))) for p in script.blocks[succ].preds)
        if pred == b.index:
            nexts[b.index] = succ
    joined = set(nexts.values())
    result = []
    for b in script.blocks:
        if b.index in joined:
            continue
        chain = [b.index]
        while chain[-1] in nexts and nexts[chain[-1]] not in chain:
            chain.append(nexts[chain[-1]])
        result.append(chain)
    return result


def trace_paths(script):
    """(op indices, joins) of each chain of blocks."""
    for chain in chains(script):
        path = []
        joins = {}
        for k, b in enumerate(chain):
            block = script.blocks[b]
            path.extend(range(block.first, block.end))
            if k + 1 == len(chain):
                continue
            succ = chain[k + 1]
            count = script.edges[(b, succ)]
            last = block.end - 1
            target = script.jump_target(last)
            taken = target is not None and target in script.index and \
                script.block_of[script.index[target]] == succ
            joins[last] = (count, 'taken' if taken else 'fall')
            joins[script.blocks[succ].first] = count
        yield path, joins


def variant_label(tables, variant):
    """The last CacheOp of the stub of each IC of a variant, by name."""
    def last(text):
        ops = stub_ops(text)
        return tables.cacheops[ops[-1][0]] if ops else '-'
    return ','.join('/'.join(last(text) for text in stubs.split('|')) if stubs else '-'
                    for stubs in variant)


class Tally:
    def __init__(self):
        self.patterns = {}
        self.counts = Counter()
        self.runs_by_ics = Counter()
        self.workload_runs = defaultdict(Counter)
        self.pattern_workloads = defaultdict(set)
        self.stub_workloads = defaultdict(set)
        self.labels = {}

    def add(self, tables, region, workload):
        runs = sum(region.runs)
        if len(region.runs) < 2:
            self.counts['single-ic-regions'] += 1
            self.counts['single-ic-runs'] += runs
            return
        pattern = ' '.join(region.pattern)
        variant = tuple(region.variant)
        elided = runs - region.runs[0]
        entry = self.patterns.setdefault(pattern, [0, 0, {}])
        entry[0] += runs
        entry[1] += 1
        stub = entry[2].setdefault(variant, [0, 0])
        stub[0] += runs
        stub[1] += 1
        if variant not in self.labels:
            self.labels[variant] = variant_label(tables, variant)
        self.counts['superstub-sites'] += 1
        self.counts['superstub-ic-runs'] += runs
        self.counts['ic-dispatches-elided'] += elided
        self.runs_by_ics[min(len(region.runs), ICS_BIN)] += runs
        if workload is not None:
            key = (pattern, variant)
            self.workload_runs[workload][('pattern', pattern)] += runs
            self.workload_runs[workload][('stub', key)] += runs
            self.pattern_workloads[pattern].add(workload)
            self.stub_workloads[key].add(workload)

    def result(self):
        patterns = sorted(self.patterns.items(), key=lambda p: -p[1][0])
        stubs = sorted(((runs, sites, pattern, variant)
                        for pattern, (_, _, variants) in self.patterns.items()
                        for variant, (runs, sites) in variants.items()),
                       key=lambda s: -s[0])
        variants_per_pattern = Counter()
        top_variant = 0
        for _, (_, _, variants) in patterns:
            runs = [r for r, _ in variants.values()]
            n = len(runs)
            bin_ = max(b for b in VARIANT_BINS if b <= n)
            variants_per_pattern[bin_] += sum(runs)
            top_variant += max(runs)
        surface = []
        for pattern, (runs, sites, variants) in patterns[:SURFACE_PATTERNS]:
            ranked = sorted(variants.items(), key=lambda v: -v[1][0])
            surface.append({
                'pattern': pattern, 'ic-runs': runs, 'sites': sites,
                'variants': len(variants),
                'top-variants': [{'ic-runs': r, 'sites': s, 'stubs': self.labels[v],
                                  'hash': short_hash(pattern, *v)}
                                 for v, (r, s) in ranked[:SURFACE_VARIANTS]],
                'other-variants-ic-runs': sum(r for _, (r, _) in ranked[SURFACE_VARIANTS:])})
        shared = {}
        for workload, runs in self.workload_runs.items():
            row = Counter()
            for (kind, key), n in runs.items():
                row[f'{kind}-ic-runs'] += n
                owners = self.pattern_workloads[key] if kind == 'pattern' else \
                    self.stub_workloads[key]
                if len(owners) > 1:
                    row[f'{kind}-ic-runs-shared'] += n
            shared[workload] = {'ic-runs': row['stub-ic-runs'],
                                'ic-runs-on-shared-patterns': row['pattern-ic-runs-shared'],
                                'ic-runs-on-shared-superstubs': row['stub-ic-runs-shared']}
        return {
            'counts': {**self.counts, 'patterns': len(patterns), 'superstubs': len(stubs)},
            'ic-runs-by-region-ics': {(f'{k}+' if k == ICS_BIN else str(k)): v
                                      for k, v in sorted(self.runs_by_ics.items())},
            'top-patterns-ic-runs': {str(n): sum(p[1][0] for p in patterns[:n]) for n in TOP},
            'top-superstubs-ic-runs': {str(n): sum(s[0] for s in stubs[:n]) for n in TOP},
            'ic-runs-by-variants-per-pattern': {
                (f'{b}+' if b == VARIANT_BINS[-1] else str(b)): v
                for b, v in sorted(variants_per_pattern.items())},
            'top-variant-ic-runs': top_variant,
            'workloads': shared,
            'surface': surface,
            'superstub-ic-runs': {short_hash(pattern, *variant): runs
                                  for runs, _, pattern, variant in stubs if runs},
        }


def workload_of(benchmark):
    if benchmark == 'speedometer3':
        return workloads.speedometer3
    if benchmark == 'octane':
        return workloads.octane
    return lambda filename: None


def compiles(path):
    """(tables, compile event, Script, Ops) of each Baseline compile of the
    process with IC runs, in compile order, and last the Fusable it judged
    with, as (None, None, None, fusable)."""
    tables = None
    events = []
    attaches = defaultdict(list)
    destroyed = {}
    replaced = set()
    discarded = set()
    fusable = Fusable()
    for event in read_events(path):
        ev = event['ev']
        if ev == 'init':
            tables = Tables(event)
        elif ev == 'attach':
            if not event['inlined']:
                attaches[event['s']].append(
                    (event['t'], event['pc'], event['n'], event['mode'], event['ops']))
        elif ev == 'compile':
            if event['why'] == 'mono':
                for ic in event['ics']:
                    fusable.judge(ic)
            if event.get('bc'):
                events.append(event)
        elif ev == 'destroy':
            destroyed[event['id']] = event['t']
        elif ev == 'replace':
            replaced.add(event['id'])
        elif ev == 'discard':
            discarded.add(event['id'])
    if tables is None:
        return
    for stubs in attaches.values():
        stubs.sort(key=lambda a: a[0])
    counters = Counters(path.with_suffix('.counters'))
    frees = defaultdict(list)
    for c in events:
        if c['id'] in destroyed and c['id'] not in replaced | discarded:
            frees[c['s']].append(destroyed[c['id']])

    for c in sorted(events, key=lambda c: c['t']):
        script = Script(tables, c, counters)
        if not script.ic_runs:
            continue
        start = max((t for t in frees[c['s']] if t <= c['t']), default=0)
        stubs = ic_stubs(attaches.get(c['s'], []), start, destroyed.get(c['id']))
        yield tables, c, script, Ops(tables, script, stubs, fusable)
    yield None, None, None, fusable


def analyze_process(path, tallies, counts, fusable_judged, workload):
    for tables, c, script, ops in compiles(path):
        if c is None:
            fusable_judged.update(ops.judged)
            break
        counts['compiles'] += 1
        counts['ic-runs'] += sum(script.ic_runs)
        for cls, runs in ops.classes.items():
            counts[f'ic-runs:{cls}'] += runs
        owner = workload(c['file'])
        everything = range(len(script.ops))
        for name, config in DEFINITIONS.items():
            if config.get('trace') and script.blocks[0].count is not None:
                regions = [r for path, joins in trace_paths(script)
                           for r in find_regions(ops, path, joins, config)]
            elif config.get('block'):
                regions = [r for b in script.blocks
                           for r in find_regions(ops, range(b.first, b.end), {}, config)]
            else:
                regions = find_regions(ops, everything, {}, config)
            for region in regions:
                tallies[name].add(tables, region, owner)


def main():
    observation = json.load(sys.stdin)
    report = json.loads(observation['stdout'][-1])
    workload = workload_of(report.get('benchmark'))
    tallies = {name: Tally() for name in DEFINITIONS}
    counts = Counter()
    judged = Counter()
    for _, path in processes(report['stats']):
        analyze_process(path, tallies, counts, judged, workload)
    print(json.dumps({'counts': dict(counts), 'fusable-judged': dict(judged),
                      'definitions': {name: t.result() for name, t in tallies.items()}}))


if __name__ == '__main__':
    main()
