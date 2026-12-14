#!/usr/bin/env python3
"""What a basic block SuperStub holds, what it elides beyond regions of
cheap ops, and how often its code would be shared.

Regions are those of surface.py's definitions; SuperStubs have two or more
ICs. For `block` SuperStubs:

  inside        the ops of the block that are not fused ICs, by class:
                ic:not-fusable, ic:polymorphic, ic:poly-fusable,
                ic:megamorphic, ic:empty, ic:form (a fusable stub of an IC op
                whose form regions don't take), cheap, frame (locals,
                arguments, stack shuffles, constants) and op (any other op),
                as entries of SuperStubs with at least one and as ops per
                entry. A SuperStub must call out for every ic: op but ic:form
                and for each op: op that needs a VM call. call-outs counts
                entries by how many ic: ops (but ic:form) they hold.
  bridged       IC dispatches the block elides beyond the cheap-ops regions of
                the same block, by the first op between two of its fused ICs
                that ended a cheap-ops region, ranked ic:not-fusable >
                ic:polymorphic > ic:poly-fusable > ic:megamorphic > ic:empty >
                ic:form > op.

For `engine`, `cheap-ops`, `cheap-ops-poly` and `block`, sharing:

  sites         SuperStub instances per compile, and distinct source sites
                (file, line, column of the script, pc of the region's first
                op) across compiles.
  by-sources    IC runs by how many distinct source sites have the
                SuperStub.
  by-workloads  IC runs by how many workloads (Speedometer 3 workloads,
                Octane benchmarks) have the SuperStub, 0 when unknown.
  top-k-variants IC runs covered when each pattern keeps only its K most run
                variants, and the SuperStubs that takes.
  superstubs-for SuperStubs, most run first, needed to cover a share of the
                definition's SuperStub IC runs."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from mono_anatomy import processes
from outlined import BLOCK_STARTS, IC_FORM_OPS, TEST_OPS
from surface import CHEAP, CONSTANTS, DEFINITIONS, KEEPS, SKIPPED, compiles, find_regions, \
    workload_of

SHARED = ('engine', 'cheap-ops', 'cheap-ops-poly', 'block')
RANK = ('ic:not-fusable', 'ic:polymorphic', 'ic:poly-fusable', 'ic:megamorphic', 'ic:empty',
        'ic:form', 'op')
TOP_K = (1, 2, 4, 8)
COVER = (50, 80, 90, 95)
SOURCE_BINS = (1, 2, 5, 10, 100)


def op_class(ops, i):
    name = ops.names[i]
    ic = ops.ic[i]
    if ic is not None:
        cls = ic[0]
        if cls == 'fusable':
            return 'fused'
        return f'ic:{cls}'
    if name in SKIPPED or name in BLOCK_STARTS:
        return None
    if name in KEEPS or name in CONSTANTS:
        return 'frame'
    if name in CHEAP:
        return 'cheap'
    return 'op'


def cheap_takes(ops, i):
    """Whether cheap-ops takes the op at i into a region."""
    name = ops.names[i]
    ic = ops.ic[i]
    if ic is not None:
        return ic[0] == 'fusable' and (name in TEST_OPS or (name in IC_FORM_OPS and
                                                            ops.ndefs[i] == 1))
    return name in KEEPS or name in CONSTANTS or name in SKIPPED or name in CHEAP


def elided(regions):
    return sum(sum(r.runs) - r.runs[0] for r in regions if len(r.runs) >= 2)


class Sharing:
    def __init__(self):
        self.stubs = {}

    def add(self, region, source, workload):
        key = (' '.join(region.pattern), tuple(region.variant))
        entry = self.stubs.setdefault(key, [0, 0, set(), set()])
        entry[0] += sum(region.runs)
        entry[1] += 1
        entry[2].add(source)
        if workload is not None:
            entry[3].add(workload)

    def result(self):
        total = sum(e[0] for e in self.stubs.values()) or 1
        by_sources = Counter()
        by_workloads = Counter()
        for runs, _, sources, owners in self.stubs.values():
            by_sources[max(b for b in SOURCE_BINS if b <= len(sources))] += runs
            by_workloads[min(len(owners), 3)] += runs
        patterns = defaultdict(list)
        for (pattern, _), (runs, _, _, _) in self.stubs.items():
            patterns[pattern].append(runs)
        top_k = {}
        for k in TOP_K:
            kept = [r for runs in patterns.values() for r in sorted(runs, reverse=True)[:k]]
            top_k[str(k)] = {'ic-runs': sum(kept), 'superstubs': len(kept)}
        ranked = sorted((e[0] for e in self.stubs.values()), reverse=True)
        cover = {}
        acc = 0
        need = list(COVER)
        for n, runs in enumerate(ranked, 1):
            acc += runs
            while need and acc * 100 >= need[0] * total:
                cover[str(need.pop(0))] = n
        return {
            'superstubs': len(self.stubs), 'patterns': len(patterns), 'ic-runs': total,
            'compile-sites': sum(e[1] for e in self.stubs.values()),
            'source-sites': len({s for e in self.stubs.values() for s in e[2]}),
            'by-sources': {(f'{b}+' if b == SOURCE_BINS[-1] else str(b)): v
                           for b, v in sorted(by_sources.items())},
            'by-workloads': {(f'{k}+' if k == 3 else str(k)): v
                             for k, v in sorted(by_workloads.items())},
            'top-k-variants': top_k, 'superstubs-for': cover}


def block_region(ops, first, end):
    regions = find_regions(ops, range(first, end), {}, DEFINITIONS['block'])
    return regions[0] if regions else None


def analyze_block(ops, first, end, result):
    region = block_region(ops, first, end)
    if region is None or len(region.runs) < 2:
        return
    entries = region.runs[0]
    fused = [i for i in range(first, end) if op_class(ops, i) == 'fused']
    inside = result['inside']
    held = set()
    callouts = 0
    for i in range(first, end):
        cls = op_class(ops, i)
        if cls is None or cls == 'fused':
            continue
        inside[f'ops-per-entry:{cls}'] += entries
        held.add(cls)
        if cls.startswith('ic:') and cls != 'ic:form':
            callouts += 1
            if cls == 'ic:not-fusable':
                result['inside-not-fusable-ops'][ops.names[i]] += entries
        if cls == 'op':
            result['inside-ops'][ops.names[i]] += entries
    inside['entries'] += entries
    inside['ic-runs'] += sum(region.runs)
    for cls in held:
        inside[f'entries-with:{cls}'] += entries
    result['call-outs'][min(callouts, 4)] += entries

    cheap = find_regions(ops, range(first, end), {}, DEFINITIONS['cheap-ops'])
    delta = elided([region]) - elided(cheap)
    if delta <= 0:
        return
    between = [i for i in range(fused[0], fused[-1]) if not cheap_takes(ops, i)
               and ops.names[i] not in BLOCK_STARTS]
    classes = {}
    for i in between:
        cls = op_class(ops, i)
        if cls == 'fused':
            cls = 'ic:form'
        classes.setdefault(cls, i)
    cause = next((c for c in RANK if c in classes), 'other')
    result['bridged'][cause] += delta
    if cause in classes:
        result['bridged-ops'][f'{cause}:{ops.names[classes[cause]]}'] += delta


def analyze_process(path, result, sharing, workload):
    for tables, c, script, ops in compiles(path):
        if c is None:
            break
        result['counts']['ic-runs'] += sum(script.ic_runs)
        where = (c['file'], c['line'], c['col'])
        owner = workload(c['file'])
        for b in script.blocks:
            analyze_block(ops, b.first, b.end, result)
        for name in SHARED:
            config = DEFINITIONS[name]
            if config.get('block'):
                spans = [(b.first, b.end) for b in script.blocks]
            else:
                spans = [(0, len(script.ops))]
            for first, end in spans:
                for region in find_regions(ops, range(first, end), {}, config):
                    if len(region.runs) < 2:
                        continue
                    sharing[name].add(region, (*where, script.ops[region.first][0]), owner)


def main():
    observation = json.load(sys.stdin)
    report = json.loads(observation['stdout'][-1])
    result = {'counts': Counter(), 'inside': Counter(), 'inside-not-fusable-ops': Counter(),
              'inside-ops': Counter(), 'call-outs': Counter(), 'bridged': Counter(),
              'bridged-ops': Counter()}
    sharing = {name: Sharing() for name in SHARED}
    workload = workload_of(report.get('benchmark'))
    for _, path in processes(report['stats']):
        analyze_process(path, result, sharing, workload)
    for key in ('inside-not-fusable-ops', 'inside-ops', 'bridged-ops'):
        result[key] = dict(result[key].most_common(20))
    result['sharing'] = {name: s.result() for name, s in sharing.items()}
    print(json.dumps(result))


if __name__ == '__main__':
    main()
