#!/usr/bin/env python3
"""How many CacheIR guards the IC stubs of Baseline code ran in one counted
launch, and how many of them a compiler that knew facts within a basic block
could have left out.

Each IC op's stub (its only stub when Baseline compiled it) runs its ops once
per run of the op. A guard is attributed to a bytecode value when it guards
one of the op's stack operands. The bytecode of each compiled script is walked
block by block, tracking which op produced each stack value and which value
each local holds, and a guard is counted as left out by the first of:

  repeated-type: the same type guard already ran on the same value earlier in
    the block. Calls don't undo it, except for aliased variables.
  repeated-object: the same object guard (shape, class, ...) with the same
    arguments already ran on the same value earlier in the block, with no op
    in between that could call or change shapes.
  known-type: the value was produced by an IC op of the block whose stub's
    result has the guarded type.

IC ops whose stub can call, IC ops with several stubs or none, and ops outside
a small set of stack and local ops count as ops that can call or change
shapes. Guards of IC ops with several stubs or none are not counted. Runs are
those of Baseline code only, as Baseline Interpreter ICs are not counted."""
from collections import Counter, defaultdict
import itertools
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from mono_anatomy import (IC_DISPOSITION, IC_ENTRY, IC_NO_INLINE, IC_OPS, IC_PC, IC_STUBS,
                          Counters, Tables, decode_bytecode,
                          processes, read_events, stack_uses, stub_ops)

# The stack operands of each IC op that are its CacheIR inputs, in input
# order from the deepest.
STACK_INPUTS = {
    **{op: 1 for op in ('GetProp', 'Pos', 'Neg', 'BitNot', 'Inc', 'Dec', 'ToNumeric',
                        'Typeof', 'TypeofExpr', 'TypeofEq', 'ToPropertyKey', 'Not',
                        'JumpIfFalse', 'JumpIfTrue', 'And', 'Or', 'Coalesce')},
    **{op: 2 for op in ('GetElem', 'SetProp', 'StrictSetProp', 'Add', 'Sub', 'Mul', 'Div',
                        'Mod', 'Pow', 'BitOr', 'BitXor', 'BitAnd', 'Lsh', 'Rsh', 'Ursh',
                        'Lt', 'Le', 'Gt', 'Ge', 'Eq', 'Ne', 'StrictEq', 'StrictNe', 'In',
                        'HasOwn', 'Instanceof')},
    **{op: 3 for op in ('SetElem', 'StrictSetElem')},
}
# Ops that read or shuffle stack values and locals without calling.
PURE_OPS = {
    'GetLocal', 'GetArg', 'SetLocal', 'SetArg', 'Dup', 'Dup2', 'DupAt', 'Swap', 'Pick',
    'Unpick', 'Pop', 'PopN', 'Zero', 'One', 'Int8', 'Int32', 'Uint16', 'Uint24', 'Double',
    'String', 'Null', 'Undefined', 'True', 'False', 'Void', 'Nop', 'NopDestructuring',
    'NopIsAssignOp', 'LoopHead', 'JumpTarget', 'FunctionThis', 'GetAliasedVar',
    'CheckLexical', 'CheckAliasedLexical', 'InitLexical', 'GetRval', 'SetRval',
    'IsNullOrUndefined', 'Goto', 'Debugger', 'Lineno', 'BigInt', 'Symbol', 'GetBoundName',
}
BLOCK_STARTS = {'JumpTarget', 'LoopHead', 'AfterYield'}
TYPE_GUARDS = {
    'GuardToObject': 'object', 'GuardIsNumber': 'number', 'GuardToInt32': 'int32',
    'GuardToString': 'string', 'GuardToSymbol': 'symbol', 'GuardToBigInt': 'bigint',
    'GuardToBoolean': 'boolean', 'GuardIsNull': 'null', 'GuardIsUndefined': 'undefined',
    'GuardIsNullOrUndefined': 'nullish', 'GuardNonDoubleType': None,
}
VALUE_TYPES = {0x00: 'double', 0x01: 'int32', 0x02: 'boolean', 0x03: 'undefined',
               0x04: 'null', 0x06: 'string', 0x07: 'symbol', 0x09: 'bigint',
               0x0c: 'object'}
SATISFIES = {'int32': {'int32', 'number'}, 'double': {'double', 'number'},
             'boolean': {'boolean'}, 'object': {'object'}, 'string': {'string'}}
SHAPE_CHANGING = ('Call', 'Add', 'Allocate', 'Megamorphic', 'Proxy', 'NewArray',
                  'NewPlainObject', 'MetaCreateThis')


def guard_type(name, args):
    if name == 'GuardNonDoubleType':
        return VALUE_TYPES.get(args[1] if len(args) > 1 else -1)
    return TYPE_GUARDS.get(name)


def result_type(tables, ops):
    for op, _ in reversed(ops):
        name = tables.cacheops[op]
        if not name.endswith('Result'):
            continue
        if name.startswith('Compare') or 'Boolean' in name:
            return 'boolean'
        if 'Int32' in name or name.endswith('LengthResult'):
            return 'int32'
        if 'Double' in name:
            return 'double'
        if name == 'LoadObjectResult':
            return 'object'
        return None
    return None


class Script:
    def __init__(self, tables, event, runs):
        self.tables = tables
        self.ics = {ic[IC_PC]: ic for ic in event['ics']}
        self.runs = runs
        self.why = event['why']
        self.ops = decode_bytecode(tables, event['bc'])

    def ic_effectful(self, ic, ops):
        if ic[IC_STUBS] != 1 or not ops:
            return True
        if ic[IC_DISPOSITION] in ('copy', 'nocopy') or ic[IC_NO_INLINE] == 'gc':
            return True
        return any(self.tables.cacheops[op].startswith(SHAPE_CHANGING) for op, _ in ops)


def analyze(script, m, label):
    tables = script.tables
    fresh = itertools.count()
    stack = []
    locals_ = {}
    type_facts = set()
    object_facts = set()
    produced = {}

    def pop():
        return stack.pop() if stack else ('unknown', next(fresh))

    def reset():
        nonlocal stack
        stack = [('unknown', next(fresh)) for _ in stack]
        locals_.clear()
        type_facts.clear()
        object_facts.clear()
        produced.clear()

    for pc, op, imm in script.ops:
        info = tables.jsops[op]
        name = info['name']
        if name in BLOCK_STARTS:
            reset()
        ic = script.ics.get(pc) if info['ic'] else None
        ops = stub_ops(ic[IC_OPS]) if ic else []
        inputs = STACK_INPUTS.get(name, 0)
        operands = stack[len(stack) - inputs:] if inputs and len(stack) >= inputs else []

        if ic is not None and ic[IC_STUBS] == 1 and ops:
            runs = script.runs[ic[IC_ENTRY]] if script.runs else 0
            kind = 'inline' if ic[IC_DISPOSITION] == 'inline' else 'other'
            key = f'{label}/{kind}'
            m[key]['ics'] += 1
            m[key]['ic_runs'] += runs
            m[key]['cacheir_ops_run'] += runs * len(ops)
            for cop, args in ops:
                cname = tables.cacheops[cop]
                if not cname.startswith('Guard'):
                    continue
                m[key]['guards_run'] += runs
                operand = args[0] if args else 255
                if operand >= len(operands):
                    m[key]['unattributed_guards_run'] += runs
                    continue
                source = operands[operand]
                gtype = guard_type(cname, args)
                fact = (source, cname, args[1:])
                eliminated = None
                if gtype is not None:
                    if fact in type_facts:
                        eliminated = 'repeated-type'
                    elif source in produced and gtype in SATISFIES.get(produced[source], ()):
                        eliminated = 'known-type'
                    type_facts.add(fact)
                else:
                    if fact in object_facts:
                        eliminated = 'repeated-object'
                    object_facts.add(fact)
                if eliminated:
                    m[key][f'left_out:{eliminated}'] += runs
                    m[f'{label}/left_out_by_guard'][f'{eliminated}:{cname}'] += runs

        effectful = (script.ic_effectful(ic, ops) if ic is not None
                     else name not in PURE_OPS)
        if effectful:
            object_facts.clear()
            type_facts.difference_update({f for f in type_facts if f[0][0] == 'aliased'})

        uses = stack_uses(tables, op, imm)
        if name == 'Dup':
            stack.append(stack[-1] if stack else ('unknown', next(fresh)))
            continue
        if name == 'Dup2':
            a, b = (stack[-2], stack[-1]) if len(stack) >= 2 else (pop(), pop())
            stack.extend([a, b])
            continue
        if name == 'DupAt':
            n = int.from_bytes(imm[:3], 'little')
            stack.append(stack[-1 - n] if len(stack) > n else ('unknown', next(fresh)))
            continue
        if name == 'Swap':
            if len(stack) >= 2:
                stack[-1], stack[-2] = stack[-2], stack[-1]
            continue
        if name in ('Pick', 'Unpick'):
            n = imm[0]
            if len(stack) > n:
                if name == 'Pick':
                    stack.append(stack.pop(-1 - n))
                else:
                    stack.insert(len(stack) - n, stack.pop())
            continue
        if name in ('SetLocal', 'SetArg'):
            value = stack[-1] if stack else ('unknown', next(fresh))
            locals_[(name[3:], imm)] = value
            continue
        if name in ('SetAliasedVar', 'SetGName', 'SetName', 'StrictSetGName',
                    'StrictSetName', 'InitAliasedLexical'):
            type_facts.difference_update({f for f in type_facts if f[0][0] == 'aliased'})
        for _ in range(uses):
            pop()
        defs = info['ndefs']
        if name in ('GetLocal', 'GetArg'):
            kind = name[3:]
            stack.append(locals_.get((kind, imm), (kind.lower(), imm)))
        elif name == 'FunctionThis':
            stack.append(('this',))
        elif name == 'GetAliasedVar':
            stack.append(('aliased', imm))
        else:
            for i in range(defs):
                value = ('pc', pc, i)
                stack.append(value)
            if ic is not None and defs == 1 and ic[IC_STUBS] == 1:
                rtype = result_type(tables, ops)
                if rtype:
                    produced[('pc', pc, 0)] = rtype


def guards(stats):
    m = defaultdict(Counter)
    for pid, path in processes(stats):
        counters = Counters(path.with_suffix('.counters'))
        tables = None
        for event in read_events(path):
            if event['ev'] == 'init':
                tables = Tables(event)
            elif event['ev'] == 'compile':
                _, runs = counters.compile(event)
                label = 'mono' if event['why'] == 'mono' else 'baseline'
                analyze(Script(tables, event, runs), m, label)
    return {key: dict(value) for key, value in m.items()}


def main():
    observation = json.load(sys.stdin)
    report = json.loads(observation['stdout'][-1])
    print(json.dumps(guards(report['stats'])))


if __name__ == '__main__':
    main()
