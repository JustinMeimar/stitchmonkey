#!/usr/bin/env python3
"""The regions of the Baseline compiles of one perf launch that SuperStubs
generic over the types and values of their inputs could cover, and how their
keys recur.

A region is a run of ops that monomorphic code with unboxed values keeps in
one region (see the SMDOC of MonoBaseline.h): ops that leave the slot
registers alone and can't collect garbage, and IC ops whose stub would be
inline, ended by jump targets and every other op. Here an IC op counts as
inline when its IC held exactly one stub, specialized, over the compile's
life (from its attaches since its JitScript was created) and that stub's
CacheIR is inlinable, as the monomorphic compiles of the launch judged it,
or else made only of ops they judged inlinable. Only regions with an IC
count. GetArg and FunctionThis are taken to keep the slot registers, as in
strict scripts without an arguments object.

The key of a region is its op sequence: the CacheIR of each IC op, and the
other ops with their local and argument indices renumbered by first use in
the region and their constants left out, as these would be read from the
site. Keys are counted per process, as a runtime-wide cache would hold them.

Per region, the CacheIR ops a later IC repeats on the same value as an
earlier IC (the same guard or load of the same region value, shape guards
of one value counting as equal, since a monomorphic site that passes both
guards has the same shape in both), the values entering it (operands below
it on the stack and locals, arguments and |this| read before being set
in it), and the values it leaves (its stack values when it ends, and the
locals and arguments it sets).

Each region is weighted by the runs of its ICs, from the JS_MONO_COUNTS
counters, and with a perf recording also by the cycles and L1i misses of
Baseline code in it: a sample counts for the region of the IC whose code
range holds it, or of the two ICs between whose code ranges it falls when
both are in the same region. The cycles of shared IC stub code that chain
calls run can't be given to a site and are left out.

Three region definitions are counted: the engine's, one that also takes in
the SetProp, SetElem, GetName and InitProp kinds of IC ops, and that one
with a conditional branch after a region taken in as its last op when its
IC is inlinable. Two more take the basic block as the region: every IC op
in it whose stub is single and inlinable, with the other ops, IC ops among
them, between, and that cut at those other IC ops. Facts about objects are
forgotten after ops that may change shapes or slots. Guards in a later IC
on a value an earlier IC produced, and IC operands an earlier IC produced,
are counted too. A region key is predicted when the previous compile of the
script (same filename, line and column) had a region with the same key at
the same pc. Bytes are the code from the start of a region's first IC to the
end of its last, in monomorphic compiles that emitted all of its ICs inline."""
import bisect
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from mono_anatomy import (HARNESS_SUFFIX, IC_DISPOSITION, IC_ENTRY, IC_END, IC_NO_INLINE, IC_OPS, IC_PC, IC_START,
                          Codemap, Counters, Tables, decode_bytecode, is_harness, parse, processes,
                          stack_uses, stub_ops)
from perf_events import PERF_EVENT_NAMES

CACHEIR_OPS = Path('/home/justin/spidermonkey/firefox/js/src/jit/CacheIROps.yaml')
WORD = 8
EVENTS = ('cycles', 'l1i-misses')
MAX_ICS = (1, 2, 3, 4, 6, 8, None)
TOP = (10, 100, 1000)

DEFER_SYNC = {'Add', 'Sub', 'Mul', 'Div', 'Mod', 'Pow', 'BitOr', 'BitXor', 'BitAnd', 'Lsh',
              'Rsh', 'Ursh', 'Pos', 'Neg', 'BitNot', 'Inc', 'Dec', 'ToNumeric', 'Lt', 'Le',
              'Gt', 'Ge', 'Eq', 'Ne', 'StrictEq', 'StrictNe', 'GetProp', 'GetElem', 'In',
              'HasOwn', 'Typeof', 'TypeofExpr', 'TypeofEq', 'ToPropertyKey', 'Instanceof',
              'Not'}
KEEPS = {'GetLocal', 'SetLocal', 'GetFrameArg', 'Pop', 'PopN', 'Dup', 'Dup2', 'Swap', 'Nop',
         'Undefined', 'Null', 'True', 'False', 'Zero', 'One', 'Int8', 'Uint16', 'Uint24',
         'Int32', 'Double', 'String', 'GetArg', 'SetArg', 'FunctionThis'}
CONSTANTS = {'Undefined', 'Null', 'True', 'False', 'Zero', 'One', 'Int8', 'Uint16', 'Uint24',
             'Int32', 'Double', 'String'}
BRANCHES = {'JumpIfFalse', 'JumpIfTrue', 'And', 'Or', 'Coalesce'}
# IC ops whose inline stubs take their operands in other ways than the ICs
# that defer stack syncs, which the wider region definitions take in.
WIDER_ICS = {'SetProp', 'StrictSetProp', 'SetElem', 'StrictSetElem', 'GetName', 'GetGName',
             'InitProp', 'InitLockedProp', 'InitHiddenProp', 'InitElem'}
# Region definitions: the IC ops regions take in, and whether a conditional
# branch after a region ends it as its last op.
DEFINITIONS = {
    'engine': (DEFER_SYNC, False),
    'wider-ics': (DEFER_SYNC | WIDER_ICS, False),
    'wider-ics-branch': (DEFER_SYNC | WIDER_ICS, True),
    'block': ('block', False),
    'block-cut-at-ics': ('block', True),
}
BLOCK_STARTS = {'JumpTarget', 'LoopHead', 'AfterYield'}
BLOCK_ENDS = {'Goto', 'Coalesce', 'Case', 'Default', 'JumpIfFalse', 'JumpIfTrue', 'And', 'Or',
              'TableSwitch', 'Return', 'RetRval', 'Throw', 'ThrowMsg', 'ThrowWithStack',
              'InitialYield', 'Yield', 'Await', 'FinalYield', 'Try', 'TryDestructuring',
              'Exception', 'ExceptionAndStack', 'Finally', 'Retsub', 'Gosub'}
# Ops that leave shapes and slots alone, after which facts about objects hold.
PURE = KEEPS | CONSTANTS | {'GetAliasedVar', 'InitLexical', 'CheckLexical', 'CheckAliasedLexical',
                            'InitAliasedLexical', 'GetIntrinsic', 'Callee', 'EnvCallee',
                            'Lineno', 'NopDestructuring', 'NopIsAssignOp', 'DebugLeaveLexicalEnv',
                            'Pick', 'Unpick', 'DupAt', 'IsNullOrUndefined', 'Void',
                            'StrictConstantEq', 'StrictConstantNe', 'CheckIsObj', 'Not'}
# CacheIR ops about values, which no store or call can change.
VALUE_FACT = re.compile(r'Guard(To\w+|Is\w+|NonDoubleType|Type|BooleanToInt32|Specific\w+|'
                        r'StringToNumber|NumberToIntPtrIndex)$|Load(Int32|Double|Boolean)\w*$')
CHANGES_OBJECTS = re.compile(r'Store|Call|AddAndStore|Megamorphic|Proxy')
SHAPE_FIELDS = {'ShapeField', 'WeakShapeField'}


def read_cacheir_args():
    """{op name: [(arg name, arg type)]} from CacheIROps.yaml."""
    args = {}
    name = None
    in_args = False
    for line in CACHEIR_OPS.read_text().splitlines():
        if m := re.match(r'- name: (\w+)', line):
            name = m[1]
            args[name] = []
            in_args = False
        elif re.match(r'  args:', line):
            in_args = True
        elif in_args and (m := re.match(r'    (\w+): (\w+)', line)):
            args[name].append((m[1], m[2]))
        elif not line.startswith('    '):
            in_args = False
    return args


ARGS = read_cacheir_args()


def arg_length(kind):
    if kind in ('Int32Imm', 'UInt32Imm'):
        return 4
    if kind in ('JSNativeImm', 'StaticStringImm'):
        return WORD
    return 1


def read_process(path):
    tables = None
    compiles = {}
    attaches = defaultdict(list)
    replaced = set()
    verdicts = {}
    with open(path, errors='replace') as f:
        for line in f:
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            ev = event['ev']
            if ev == 'attach':
                if not event['inlined']:
                    attaches[event['s']].append(
                        (event['t'], event['pc'], event['n'], event['mode'], event['ops']))
            elif ev == 'compile':
                if is_harness(event['file']):
                    continue
                if event['why'] == 'mono':
                    for ic in event['ics']:
                        if ic[IC_DISPOSITION] == 'inline':
                            verdicts[ic[IC_OPS]] = True
                        elif ic[IC_NO_INLINE]:
                            verdicts[ic[IC_OPS]] = False
                compiles[event['id']] = {
                    't': event['t'], 's': event['s'], 'why': event['why'],
                    'key': (event['file'], event['line'], event['col']),
                    'bc': event.get('bc', ''), 'destroy': None, 'ctr': event.get('ctr', -1),
                    'ics': sorted((ic[IC_START], ic[IC_END], ic[IC_PC], ic[IC_DISPOSITION],
                                   ic[IC_ENTRY]) for ic in event['ics'])}
            elif ev == 'destroy':
                if event['id'] in compiles:
                    compiles[event['id']]['destroy'] = event['t']
            elif ev == 'replace':
                replaced.add(event['id'])
            elif ev == 'init':
                tables = Tables(event)
    for stubs in attaches.values():
        stubs.sort(key=lambda a: a[0])
    return tables, compiles, attaches, replaced, verdicts


class Inlinable:
    """Whether a stub's CacheIR is inlinable, as monomorphic compiles judged
    it, or else by whether they judged each of its ops inlinable."""

    def __init__(self, verdicts):
        self.verdicts = verdicts
        good = set()
        for ops, ok in verdicts.items():
            if ok:
                good.update(op for op, _ in stub_ops(ops))
        self.good = good
        self.judged = Counter()

    def __call__(self, ops):
        if ops in self.verdicts:
            self.judged['seen'] += 1
            return self.verdicts[ops]
        self.judged['by-ops'] += 1
        return all(op in self.good for op, _ in stub_ops(ops))


def mono_stubs(attaches, start, end):
    """{pc: CacheIR} of the ICs that held exactly one specialized stub over
    [start, end]."""
    by_pc = defaultdict(list)
    for at, pc, n, mode, ops in attaches[bisect.bisect_left(attaches, (start,)):]:
        if end is not None and at > end:
            break
        by_pc[pc].append((n, mode, ops))
    return {pc: stubs[0][2] for pc, stubs in by_pc.items()
            if len(stubs) == 1 and stubs[0][0] == 1 and stubs[0][1] == 0}


def find_blocks(tables, code, stubs, inlinable, cut_at_ics, ends):
    """[(first index, end index, IC pcs)] of the basic blocks of the ops with
    an IC whose stub is single and inlinable, each cut at the other IC ops
    when cut_at_ics."""
    regions = []
    current = None

    def close(end, why):
        if current and current[2]:
            regions.append((current[0], end, current[2]))
            ends[why] += 1

    for index, (pc, op, imm) in enumerate(code):
        name = tables.jsops[op]['name']
        if name in BLOCK_STARTS:
            close(index, 'jump-target')
            current = None
            continue
        ops = stubs.get(pc)
        inside = tables.jsops[op]['ic'] and ops is not None and inlinable(ops)
        if cut_at_ics and tables.jsops[op]['ic'] and not inside:
            close(index, name + (':not-mono' if ops is None else ':not-inlinable'))
            current = None
            if name not in BLOCK_ENDS:
                continue
        if current is None:
            current = [index, None, []]
        if inside:
            current[2].append(pc)
        if name in BLOCK_ENDS:
            close(index + 1, name)
            current = None
    close(len(code), 'end-of-script')
    return regions


def find_regions(tables, code, stubs, inlinable, ic_ops, branch, ends):
    """[(first index, end index, IC pcs)] of the regions of the ops, counting
    in ends what ended each region with an IC."""
    regions = []
    current = None
    for index, (pc, op, imm) in enumerate(code):
        name = tables.jsops[op]['name']
        if name in ic_ops:
            ops = stubs.get(pc)
            keeps = ops is not None and inlinable(ops)
            why = name + (':not-mono' if ops is None else ':not-inlinable')
        else:
            keeps = name in KEEPS
            why = 'jump-target' if name in ('JumpTarget', 'LoopHead') else name
        if not keeps:
            if current and current[2]:
                ops = stubs.get(pc)
                fused = branch and name in BRANCHES and ops is not None and inlinable(ops)
                end = index + 1 if fused else index
                if fused:
                    current[2].append(pc)
                regions.append((current[0], end, current[2]))
                ends[why] += 1
            current = None
            continue
        if current is None:
            current = [index, None, []]
        if name in ic_ops:
            current[2].append(pc)
    if current and current[2]:
        regions.append((current[0], len(code), current[2]))
        ends['end-of-script'] += 1
    return regions


class Region:
    """The key, redundant CacheIR ops and live values of a run of ops."""

    def __init__(self, tables, code, stubs):
        self.key = []
        self.ics = 0
        self.cacheops = 0
        self.redundant = Counter()
        self.by_ic = defaultdict(Counter)
        self.live_in = 0
        self.stores = 0
        self.constants = 0
        self.intervening = Counter()
        renumbered = {}
        stack = []
        slots = {}
        seen = {}
        values = iter(range(1 << 62))

        def pop():
            if stack:
                return stack.pop()
            self.live_in += 1
            return ('in', next(values))

        def slot(ref):
            if ref not in slots:
                self.live_in += 1
                slots[ref] = ('slot', next(values))
            return slots[ref]

        def renumber(kind, index):
            return renumbered.setdefault((kind, index), len(renumbered))

        def forget_objects():
            for gvn in [g for g in seen if not VALUE_FACT.match(g[0])]:
                del seen[gvn]

        for pc, op, imm in code:
            name = tables.jsops[op]['name']
            index = int.from_bytes(imm[:3], 'little') if imm else 0
            if pc in stubs and name not in KEEPS:
                ops = stubs[pc]
                self.key.append(f'{name}|{ops}')
                nuses = stack_uses(tables, op, imm)
                inputs = [pop() for _ in range(nuses)][::-1]
                self.by_ic[self.ics + 1]['stack-inputs'] += nuses
                self.by_ic[self.ics + 1]['stack-inputs-from-region'] += sum(
                    1 for value in inputs if value[0] == 'ic')
                self.ics += 1
                if self.number(tables, self.ics, ops, inputs, seen, values):
                    forget_objects()
                stack += [('ic', next(values))] * tables.jsops[op]['ndefs']
            elif name in ('GetLocal', 'GetArg', 'GetFrameArg'):
                kind = 'L' if name == 'GetLocal' else 'A'
                self.key.append(f'Get{kind}{renumber(kind, index)}')
                stack.append(slot((kind, index)))
            elif name in ('SetLocal', 'SetArg'):
                kind = 'L' if name == 'SetLocal' else 'A'
                self.key.append(f'Set{kind}{renumber(kind, index)}')
                value = pop()
                slots[(kind, index)] = value
                stack.append(value)
                self.stores += 1
            elif name == 'FunctionThis':
                self.key.append(name)
                stack.append(slot(('this', 0)))
            elif name in BRANCHES:
                self.key.append(name)
                pop()
            elif name in CONSTANTS:
                self.key.append(name)
                stack.append(('const', next(values)))
                self.constants += 1
            elif name == 'Dup':
                self.key.append(name)
                value = pop()
                stack += [value, value]
            elif name == 'Dup2':
                self.key.append(name)
                b, a = pop(), pop()
                stack += [a, b, a, b]
            elif name == 'Swap':
                self.key.append(name)
                b, a = pop(), pop()
                stack += [b, a]
            elif name == 'Pop':
                self.key.append(name)
                pop()
            elif name == 'PopN':
                self.key.append(f'PopN{index & 0xffff}')
                for _ in range(index & 0xffff):
                    pop()
            else:
                self.key.append(name)
                if tables.jsops[op]['ic']:
                    self.intervening['ic'] += 1
                elif name not in PURE:
                    self.intervening['op'] += 1
                if name not in PURE:
                    forget_objects()
                for _ in range(stack_uses(tables, op, imm)):
                    pop()
                stack += [('op', next(values))] * tables.jsops[op]['ndefs']
        self.live_out = len(stack) + self.stores
        self.key = tuple(self.key)

    def number(self, tables, ic, ops, inputs, seen, values):
        """Numbers the values of the CacheIR ops of an IC, counting the ops an
        earlier IC of the region ran on the same values."""
        ids = dict(enumerate(inputs))
        changes = False
        for op, args in stub_ops(ops):
            name = tables.cacheops[op]
            changes = changes or bool(CHANGES_OBJECTS.search(name))
            self.cacheops += 1
            self.by_ic[ic]['cacheops'] += 1
            parts = []
            outputs = []
            at = 0
            for arg, kind in ARGS.get(name, []):
                length = arg_length(kind)
                raw = args[at:at + length]
                at += length
                if kind.endswith('Id'):
                    if arg == 'result':
                        outputs.append(raw[0])
                    else:
                        parts.append(ids.get(raw[0], ('ic', ic, raw[0])))
                elif kind in SHAPE_FIELDS:
                    parts.append('shape')
                elif kind.endswith('Field'):
                    parts.append(('field', ic, raw[0]))
                else:
                    parts.append(raw)
            gvn = (name, tuple(parts))
            if gvn in seen and seen[gvn][0] != ic and not name.endswith('Result'):
                kind = ('shape-guard' if name == 'GuardShape' else
                        'guard' if name.startswith('Guard') else 'other')
                self.redundant[kind] += 1
                self.by_ic[ic][kind] += 1
                for output in outputs:
                    ids[output] = seen[gvn][1]
                continue
            if name.startswith('Guard') and any(isinstance(part, tuple) and part[0] == 'ic' and
                                                len(part) == 2 for part in parts):
                self.redundant['guard-on-region-value'] += 1
                self.by_ic[ic]['guard-on-region-value'] += 1
            value = ('cacheir', next(values))
            seen.setdefault(gvn, (ic, value))
            for output in outputs:
                ids[output] = value
        return changes


def read_samples(data, stats, pids):
    """{pid: [(ns, event, period, ip)]} of the main thread samples in JIT code."""
    command = ['perf', 'script', '-i', str(data), '-F', 'pid,tid,time,event,ip,period,sym,dso',
               '--ns']
    samples = defaultdict(list)
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, errors='replace') as proc:
        for line in proc.stdout:
            try:
                pid, tid, ns, period, event, ip, sym, dso = parse(line.strip())
            except (ValueError, IndexError):
                continue
            event = PERF_EVENT_NAMES.get(event, event)
            if pid != tid or pid not in pids or event not in EVENTS:
                continue
            samples[pid].append((ns, event, period, ip))
        stderr = proc.stderr.read()
    if proc.returncode:
        raise RuntimeError(f'perf script -i {data} failed ({proc.returncode}): {stderr.strip()}')
    return samples


def attribute(compiles, samples, codemap):
    """Adds each sample in Baseline code to its compile, by code offset, and
    returns the cycles of the main thread outside browsertime's CPU loop."""
    harness = []
    for ns, event, period, ip in samples:
        codemap.advance(ns)
        top = codemap._top(ip)
        if top is None:
            continue
        if HARNESS_SUFFIX in top[4]:
            harness.append(ns)
    first, last = (min(harness), max(harness)) if harness else (0, -1)
    codemap.next = 0
    codemap.pages = {}
    total = Counter()
    for ns, event, period, ip in samples:
        codemap.advance(ns)
        if first <= ns <= last:
            continue
        total[event] += period
        top = codemap._top(ip)
        if top is None or top[2] not in ('baseline', 'mono'):
            continue
        try:
            compile_id = int(top[4].split(' ', 1)[0])
        except ValueError:
            continue
        c = compiles.get(compile_id)
        if c is not None:
            c.setdefault('samples', []).append((ip - top[0], event, period))
    return total


class Tally:
    """The regions of one region definition across the compiles of a process."""

    def __init__(self):
        self.counts = Counter()
        self.ends = Counter()
        self.perf = defaultdict(Counter)
        self.ics_per_region = Counter()
        self.runs_per_region_size = Counter()
        self.live_in = Counter()
        self.live_out = Counter()
        self.redundant = Counter()
        self.redundant_runs = Counter()
        self.keys = {}
        self.keys_by_max = {m: set() for m in MAX_ICS}
        self.hits = Counter()
        self.region_bytes = {}
        self.inline_bytes = Counter()
        self.previous = {}
        self.predicted = Counter()

    def add(self, tables, c, code, stubs, located, runs, regions):
        why = 'mono' if c['why'] == 'mono' else 'chains'
        ic_index = {ic[2]: i for i, ic in enumerate(c['ics'])}
        region_of = {}
        for r, (first, end, pcs) in enumerate(regions):
            for pc in pcs:
                if pc in ic_index:
                    region_of[ic_index[pc]] = r
        cycles = defaultdict(Counter)
        for k, inside, event, period in located:
            r = region_of.get(k)
            if not inside and (region_of.get(k + 1) != r):
                r = None
            if r is not None:
                cycles[r][event] += period
        for k, n in enumerate(runs):
            if k in region_of:
                cycles[region_of[k]]['ic-runs'] += n

        previous = self.previous.get(c['key'])
        mine = {}
        for r, (first, end, pcs) in enumerate(regions):
            region = Region(tables, code[first:end], {pc: stubs[pc] for pc in pcs if pc in stubs})
            if region.ics > 1:
                mine[code[first][0]] = region.key
                outcome = ('first-instance' if previous is None else
                           'predicted' if previous.get(code[first][0]) == region.key else
                           'unpredicted')
                self.predicted[outcome] += 1
                self.predicted[f'{outcome}:ic-runs'] += cycles[r]['ic-runs']
            self.counts['regions'] += 1
            self.counts['region-ics'] += region.ics
            self.ics_per_region[min(region.ics, 9)] += 1
            self.runs_per_region_size[min(region.ics, 9)] += cycles[r]['ic-runs']
            size = 'fused' if region.ics > 1 else 'single'
            for event, n in cycles[r].items():
                self.perf[f'{size}:{why}'][event] += n
            if region.ics < 2:
                continue
            self.counts['fused-regions'] += 1
            self.counts['fused-ics'] += region.ics
            self.counts['cacheops'] += region.cacheops
            self.counts['constants'] += region.constants
            for kind, n in region.intervening.items():
                self.counts[f'intervening-{kind}'] += n
                self.counts[f'regions-with-intervening-{kind}'] += 1
            self.redundant.update(region.redundant)
            if runs:
                for ordinal, ops in region.by_ic.items():
                    n = runs[ic_index[pcs[ordinal - 1]]] if pcs[ordinal - 1] in ic_index else 0
                    for kind, count in ops.items():
                        self.redundant_runs[kind] += count * n
            self.live_in[min(region.live_in, 9)] += 1
            self.live_out[min(region.live_out, 9)] += 1
            hit = 'hit' if region.key in self.keys else 'miss'
            entry = self.keys.setdefault(region.key, Counter())
            entry['sites'] += 1
            self.hits[hit] += 1
            for event, n in cycles[r].items():
                entry[event] += n
                self.hits[f'{hit}:{event}'] += n
            for max_ics in MAX_ICS:
                for chunk in chunks(region.key, max_ics):
                    self.keys_by_max[max_ics].add(chunk)
            if why == 'mono':
                own = [ic for ic in c['ics'] if ic[2] in pcs and ic[3] != 'empty']
                if len(own) == len(pcs) and all(ic[3] == 'inline' for ic in own):
                    size = own[-1][1] - own[0][0]
                    self.region_bytes[region.key] = max(self.region_bytes.get(region.key, 0),
                                                        size)
                    self.inline_bytes['instances'] += 1
                    self.inline_bytes['bytes'] += size
        self.previous[c['key']] = mine

    def result(self):
        ranked = sorted(self.keys.values(), key=lambda e: -e['cycles'])
        return {
            'counts': dict(self.counts),
            'ends': dict(self.ends.most_common(40)),
            'perf': {k: dict(v) for k, v in self.perf.items()},
            'ics-per-region': {str(k): v for k, v in sorted(self.ics_per_region.items())},
            'ic-runs-by-region-ics': {str(k): v for k, v in
                                      sorted(self.runs_per_region_size.items())},
            'fused': {
                'keys': len(self.keys),
                'sampled-keys': sum(1 for e in ranked if e['cycles']),
                'top-keys': {event: {str(n): sum(e[event] for e in
                                                 sorted(ranked, key=lambda e: -e[event])[:n])
                                     for n in TOP} for event in ('cycles', 'ic-runs')},
                'instances-hit-miss': dict(self.hits),
                'keys-by-max-ics': {str(m): len(v) for m, v in self.keys_by_max.items()},
                'redundant-cacheops': dict(self.redundant),
                'cacheop-runs': dict(self.redundant_runs),
                'previous-instance': dict(self.predicted),
                'live-in': {str(k): v for k, v in sorted(self.live_in.items())},
                'live-out': {str(k): v for k, v in sorted(self.live_out.items())},
                'inline-bytes': dict(self.inline_bytes),
                'distinct-key-bytes': sum(self.region_bytes.values()),
            },
        }


def analyze_process(path, samples, codemap):
    tables, compiles, attaches, replaced, verdicts = read_process(path)
    inlinable = Inlinable(verdicts)
    total = attribute(compiles, samples, codemap) if samples else Counter()
    counters = Counters(path.with_suffix('.counters'))
    by_script = defaultdict(list)
    for compile_id, c in compiles.items():
        by_script[c['s']].append(compile_id)

    counts = Counter()
    baseline = defaultdict(Counter)
    tallies = {name: Tally() for name in DEFINITIONS}
    for compile_id in sorted(compiles, key=lambda i: compiles[i]['t']):
        c = compiles[compile_id]
        if not c['bc']:
            continue
        code = decode_bytecode(tables, c['bc'])
        start = max((compiles[other]['destroy'] for other in by_script[c['s']]
                     if other not in replaced and compiles[other]['destroy'] is not None
                     and compiles[other]['destroy'] <= c['t']), default=0)
        stubs = mono_stubs(attaches.get(c['s'], []), start, c['destroy'])
        counts['compiles'] += 1
        counts['ics'] += len(c['ics'])
        counts['mono-ics'] += len(stubs)
        why = 'mono' if c['why'] == 'mono' else 'chains'
        starts = [ic[0] for ic in c['ics']]
        located = []
        for offset, event, period in c.get('samples', ()):
            k = bisect.bisect_right(starts, offset) - 1
            inside = k >= 0 and offset < c['ics'][k][1]
            baseline[f'{why}:{"ic" if inside else "ops"}'][event] += period
            if k >= 0:
                located.append((k, inside, event, period))
        runs = []
        if counters.file and c['ctr'] >= 0 and c['ics']:
            values = counters.read(c['ctr'] + 1, 1 + max(ic[4] for ic in c['ics']))
            runs = [values[ic[4]] for ic in c['ics']]
            counts['ic-runs'] += sum(runs)
            counts['mono-ic-runs'] += sum(n for ic, n in zip(c['ics'], runs) if ic[2] in stubs)
        for name, (ic_ops, branch) in DEFINITIONS.items():
            tally = tallies[name]
            if ic_ops == 'block':
                regions = find_blocks(tables, code, stubs, inlinable, branch, tally.ends)
            else:
                regions = find_regions(tables, code, stubs, inlinable, ic_ops, branch, tally.ends)
            tally.add(tables, c, code, stubs, located, runs, regions)
    return {
        'counts': dict(counts),
        'inlinable-judged': dict(inlinable.judged),
        'main-thread': dict(total),
        'baseline': {k: dict(v) for k, v in baseline.items()},
        'definitions': {name: tally.result() for name, tally in tallies.items()},
    }


def chunks(key, max_ics):
    if max_ics is None:
        yield key
        return
    chunk = []
    ics = 0
    for element in key:
        if '|' in element and ics == max_ics:
            yield tuple(chunk)
            chunk = []
            ics = 0
        chunk.append(element)
        ics += '|' in element
    if chunk:
        yield tuple(chunk)


def merge(into, part):
    for key, value in part.items():
        if isinstance(value, dict):
            merge(into.setdefault(key, {}), value)
        else:
            into[key] = into.get(key, 0) + value


def main():
    observation = json.load(sys.stdin)
    report = json.loads(observation['stdout'][-1])
    paths = dict(processes(report['stats']))
    samples = (read_samples(report['perf'], report['stats'], set(paths)) if 'perf' in report
               else {})
    result = {'processes': 0}
    for pid, path in paths.items():
        if 'perf' in report and not samples.get(pid):
            continue
        part = analyze_process(path, samples.get(pid),
                               Codemap(Path(report['stats']) / f'codemap-{pid}.txt'))
        if not part['counts'].get('compiles'):
            continue
        result['processes'] += 1
        merge(result, part)
    print(json.dumps(result))


if __name__ == '__main__':
    main()
