#!/usr/bin/env python3
"""What maximal SuperStubs would do inside, below the IC dispatches they
elide, what code they would keep hot, and how often a runtime-wide cache
would already have them.

SuperStubs are the `cheap-ops` regions of surface.py with two or more ICs.
Over the IC runs of their ICs:

  inputs        stack inputs of their ICs by where the value comes from: an
                earlier IC of the SuperStub (ic), a local, argument, |this|
                or aliased variable read inside it (frame), a constant inside
                it (constant), another op inside it (op), or the stack the
                SuperStub is entered with (entry). Calls count the callee,
                |this| and arguments.
  results       results of their ICs: used only inside the SuperStub
                (inside), or also after it, left on the stack or read back
                from a local (escapes).
  guards        CacheIR guard runs of their stubs, and those left out by
                what earlier ICs and ops of the same SuperStub established,
                with the facts of 1-7's block tier (common/elision.py) reset
                at each SuperStub's entry: types from an earlier guard
                (type:guard), an earlier IC's result (type:producer) or a
                constant (type:op), and other guards repeated on the same
                value (value, shape, slot, elements, state). Guards of ops
                whose CacheIR operands are not known stack inputs (calls,
                SetGName) are guards-unattributed. cacheir-ops-run counts all
                their CacheIR ops.

footprint: in the process with the most such IC runs, the code that runs the IC runs of all `cheap-ops`
regions, one or more ICs. Today each IC run runs its stub, one per distinct
CacheIR; with SuperStubs, runs of SuperStubs run the SuperStub and runs of
one-IC regions their stub. Per share of those IC runs, the code objects
needed, most run first, and their bytes by the size model of region programs
by number of ICs that 4-2's link events gave on Sp3 (a stub as a one-IC
program). by-workload has the same per workload (Speedometer 3 workloads,
Octane benchmarks) over all processes.

cache: SuperStub instances in compile order per process, as hits when an
earlier compile of the process had the same SuperStub, else misses, with
their IC runs."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from elision import (ENV, ENV_OPS, NAMED_OPS, NEVER_LEFT_OUT, OP_TYPES, SATISFIES,
                     STACK_INPUTS, State, cacheop_effect, guard_class, guard_type,
                     result_type)
from flow import Values
from mono_anatomy import processes, stub_ops
from surface import CONSTANTS, DEFINITIONS, compiles, find_regions, workload_of

FRAME_READS = {'GetLocal', 'GetArg', 'GetFrameArg', 'FunctionThis', 'GetAliasedVar'}
PROGRAM_BYTES = {1: 166, 2: 227, 3: 330, 4: 469, 5: 590, 6: 765, 7: 838, 8: 1168, 9: 1248,
                 10: 1377, 11: 1839, 12: 1792}
COVER = (50, 80, 90, 95)


def program_bytes(ics):
    return PROGRAM_BYTES.get(ics, PROGRAM_BYTES[12] + 150 * (ics - 12))


class Uses:
    """Per compile: the ops consuming each op's pushes, and the ops taking
    each value as an operand."""

    def __init__(self, values):
        self.values = values
        self.consumers = defaultdict(list)
        self.users = defaultdict(list)
        for j, pushers in enumerate(values.pushers):
            for p in pushers:
                if p is not None:
                    self.consumers[p].append(j)
        for j, operands in enumerate(values.operands):
            for v in operands:
                self.users[v].append(j)

    def escapes(self, v, first, last):
        if any(j < first or j > last for j in self.users[v]):
            return True
        for p in range(first, last + 1):
            if v in self.values.defs[p] and \
                    not any(first <= j <= last for j in self.consumers[p]):
                return True
        return False


def analyze_superstub(script, ops, values, uses, region, result):
    tables = script.tables
    first, last = region.first, region.last
    in_region = set(region.ics)
    index = script.index
    state = State(0)
    inside = result['inside']
    for i in range(first, last + 1):
        pc, op, imm = script.ops[i]
        name = script.names[i]
        if i not in in_region:
            if name in OP_TYPES and name not in FRAME_READS:
                state.set_type(('pc', pc, 0), OP_TYPES[name], 'op')
            if name in ENV_OPS:
                state.kill(ENV, False)
            continue

        runs = ops.ic[i][2]
        stub = stub_ops(ops.ic[i][1][0])
        operands = values.operands[i]
        pushers = values.pushers[i]
        n = min(STACK_INPUTS.get(name, len(operands)), len(operands))
        operands = operands[len(operands) - n:]
        inside['ic-runs'] += runs
        inside['cacheir-ops-run'] += runs * len(stub)
        for v, p in zip(operands, pushers[len(pushers) - n:]):
            j = index.get(v[1]) if v[0] == 'pc' else None
            if j is not None and first <= j < i:
                where = ('ic' if j in in_region else
                         'constant' if script.names[j] in CONSTANTS else
                         'frame' if script.names[j] in FRAME_READS else 'op')
            elif p is not None and first <= p < i and script.names[p] in FRAME_READS:
                where = 'frame'
            else:
                where = 'entry'
            inside[f'inputs:{where}'] += runs
        if name not in STACK_INPUTS:
            operands = ()
        for op_index, args in stub:
            cname = tables.cacheops[op_index]
            if not cname.startswith('Guard'):
                continue
            inside['guards-run'] += runs
            operand = args[0] if args else 255
            if operand >= len(operands):
                inside['guards-unattributed'] += runs
                continue
            if cname in NEVER_LEFT_OUT:
                continue
            source = operands[operand]
            gtype = guard_type(cname, args)
            reason = None
            if gtype is not None:
                known = state.types.get(source)
                if known is not None and gtype in SATISFIES.get(known, ()):
                    reason = f"type:{state.origins.get(source, 'guard')}"
                elif known is None or gtype in SATISFIES and known in SATISFIES[gtype]:
                    state.set_type(source, gtype, 'guard')
            else:
                fact = (source, cname)
                reason = state.fact(fact)
                if reason is None:
                    state.add_fact(fact, guard_class(cname))
            if reason:
                inside[f'guards-left-out:{reason}'] += runs
                result['guards-left-out-by-guard'][cname] += runs

        key = int.from_bytes(imm[:4], 'little') if name in NAMED_OPS else None
        for effect in {cacheop_effect(tables.cacheops[o]) for o, _ in stub} - {None}:
            state.kill(effect, False, key)
        rtype = result_type(tables, stub)
        if rtype:
            state.set_type(('pc', pc, 0), rtype, 'producer')
        if tables.jsops[op]['ndefs'] == 1:
            escapes = uses.escapes(('pc', pc, 0), first, last)
            inside[f"results:{'escapes' if escapes else 'inside'}"] += runs


class Footprint:
    def __init__(self):
        self.today = Counter()
        self.superstubs = Counter()
        self.sizes = {}

    def add(self, region):
        for runs, text in zip(region.runs, region.variant):
            self.today[('stub', text)] += runs
        if len(region.runs) < 2:
            self.superstubs[('stub', region.variant[0])] += region.runs[0]
            return
        key = ('superstub', ' '.join(region.pattern), tuple(region.variant))
        self.superstubs[key] += sum(region.runs)
        self.sizes[key] = len(region.runs)

    def cover(self, units):
        total = sum(units.values()) or 1
        out = {}
        acc = count = size = 0
        need = list(COVER)
        for key, runs in units.most_common():
            acc += runs
            count += 1
            size += program_bytes(self.sizes.get(key, 1))
            while need and acc * 100 >= need[0] * total:
                out[str(need.pop(0))] = {'code-objects': count, 'bytes': size}
        all_bytes = sum(program_bytes(self.sizes.get(k, 1)) for k in units)
        out['all'] = {'code-objects': len(units), 'bytes': all_bytes}
        return out

    def result(self):
        return {'ic-runs': sum(self.today.values()), 'today': self.cover(self.today),
                'superstubs': self.cover(self.superstubs)}


def analyze_process(path, result, workloads, workload):
    footprint = Footprint()
    seen = set()
    cache = result['cache']
    config = DEFINITIONS['cheap-ops']
    for _, c, script, ops in compiles(path):
        if c is None:
            break
        regions = find_regions(ops, range(len(script.ops)), {}, config)
        if not regions:
            continue
        values = Values(script)
        uses = Uses(values)
        owner = workload(c['file'])
        for region in regions:
            footprint.add(region)
            if owner is not None:
                workloads[owner].add(region)
            if len(region.runs) < 2:
                continue
            analyze_superstub(script, ops, values, uses, region, result)
            key = (' '.join(region.pattern), tuple(region.variant))
            outcome = 'hits' if key in seen else 'misses'
            seen.add(key)
            cache[outcome] += 1
            cache[f'{outcome}-ic-runs'] += sum(region.runs)
    if footprint.today:
        fp = footprint.result()
        if fp['ic-runs'] > result['footprint'].get('ic-runs', 0):
            result['footprint'] = fp
        result['processes-with-regions'] += 1


def main():
    observation = json.load(sys.stdin)
    report = json.loads(observation['stdout'][-1])
    result = {'inside': Counter(), 'guards-left-out-by-guard': Counter(), 'cache': Counter(),
              'footprint': {}, 'processes-with-regions': 0}
    workload = workload_of(report.get('benchmark'))
    workloads = defaultdict(Footprint)
    for _, path in processes(report['stats']):
        analyze_process(path, result, workloads, workload)
    result['footprint']['by-workload'] = {name: f.result() for name, f in workloads.items()}
    result['guards-left-out-by-guard'] = dict(
        result['guards-left-out-by-guard'].most_common(20))
    print(json.dumps(result))


if __name__ == '__main__':
    main()
