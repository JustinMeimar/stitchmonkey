"""How many of the CacheIR guards and property loads that the single-stub IC
ops of Baseline code ran in one counted launch a compiler could leave out,
with facts modelled after Maglev's known node aspects, at cumulative tiers:

  block: facts hold within a basic block.
  forward: facts flow along forward edges, intersected where blocks merge.
    Loop heads start without facts.
  loops: a loop head starts with the facts of its entry that its body can't
    undo: those on values the body can't rebind, minus what its ops can
    write.
  loads: a GetProp of a slot or length on the same value and name as an
    earlier one, with nothing in between that could write it, is left out
    with its guards, and its value is the earlier one's.
  stable-shapes: shape facts survive writes and transitions, as they do in
    Maglev for stable maps, which needs code to be invalidated when a shape it
    depends on transitions.

and, apart from them, at the hoist tier: as loops, and where a loop head
checks the types that type guards of its body check on every iteration. A type
guard checks on every iteration if it is in a block of the innermost loop
around it that dominates every block jumping back to its head, and on a value
of a local, argument or |this| at the head that the body doesn't set, or sets
only to values the walk knows to have that type when they jump back. Such a
guard is left out, as "type-hoisted", and the head checks its type each time
the loop is entered, counted as "hoisted_checks". This needs the counts of
loop entries, so launches without block counts have no hoist tier.

Guard runs, and those left out, are also counted by how many loops the IC op
is in. Launches whose compile events log the types the stack inputs of inline
stubs were known to have also count, as "omitted_now", the runs of the type
guards that the compiler left out of inline stubs for them, and as
"omitted_now_kept" those of them the tier doesn't leave out.

Facts are about values: which op produced each stack value and which value
each local holds are tracked through the bytecode, with a phi value where
blocks merge on different values. A value's type is known from a guard on
it, the IC or op that produced it, or the types of a phi's inputs, and is
never undone; a removed type guard counts by where its type came from (an
earlier guard, the IC or other op that produced the value, or a merge of
blocks that knew it on every edge). Other guards are facts on their value
too. Guards that depend on the value alone (class, identity, conversions)
are never undone; shape guards are undone by ops that can call or transition
shapes, slot value guards also by slot stores, element guards also by
element stores. Two guards of the same op on the same value count as the
same check, as both ran in monomorphic code; a compiler would compare their
stub fields.

Each IC op's effect comes from its stub's CacheIR ops: calls, proxies and
megamorphic stores write anything, AddAndStore ops transition shapes, slot
stores write a slot of a property name, element stores write elements. IC ops
with several stubs or none write anything. Ops without ICs write nothing,
rebind aliased variables, or write anything. Guards on operands that are not
IC inputs on the stack are unattributed. Scripts with a TableSwitch, whose
case targets are not in the bytecode, keep facts within blocks only."""
from collections import Counter, defaultdict
import itertools
import multiprocessing

from flow import Script as Flow
from mono_anatomy import (IC_DISPOSITION, IC_ENTRY, IC_INPUT_TYPES, IC_OPS, IC_PC, IC_STUBS, JOF_JUMP,
                          JOF_TYPEMASK, Counters, Tables, decode_bytecode, processes,
                          read_events, stack_uses, stub_ops)

TIERS = ['block', 'forward', 'loops', 'loads', 'stable-shapes']
HOIST = 'hoist'

STACK_INPUTS = {
    **{op: 1 for op in ('GetProp', 'Pos', 'Neg', 'BitNot', 'Inc', 'Dec', 'ToNumeric',
                        'Typeof', 'TypeofExpr', 'TypeofEq', 'ToPropertyKey', 'Not',
                        'JumpIfFalse', 'JumpIfTrue', 'And', 'Or')},
    **{op: 2 for op in ('GetElem', 'SetProp', 'StrictSetProp', 'Add', 'Sub', 'Mul', 'Div',
                        'Mod', 'Pow', 'BitOr', 'BitXor', 'BitAnd', 'Lsh', 'Rsh', 'Ursh',
                        'Lt', 'Le', 'Gt', 'Ge', 'Eq', 'Ne', 'StrictEq', 'StrictNe', 'In',
                        'HasOwn', 'Instanceof', 'InitProp', 'InitHiddenProp',
                        'InitLockedProp')},
    **{op: 3 for op in ('SetElem', 'StrictSetElem', 'InitElem', 'InitHiddenElem',
                        'InitLockedElem')},
}
NAMED_OPS = {'GetProp', 'SetProp', 'StrictSetProp', 'InitProp', 'InitHiddenProp',
             'InitLockedProp'}

NO_EFFECT_OPS = {
    'GetLocal', 'GetArg', 'SetLocal', 'SetArg', 'Dup', 'Dup2', 'DupAt', 'Swap', 'Pick',
    'Unpick', 'Pop', 'PopN', 'Zero', 'One', 'Int8', 'Int32', 'Uint16', 'Uint24', 'Double',
    'String', 'Null', 'Undefined', 'True', 'False', 'Void', 'Nop', 'NopDestructuring',
    'NopIsAssignOp', 'LoopHead', 'JumpTarget', 'FunctionThis', 'GetAliasedVar',
    'CheckLexical', 'CheckAliasedLexical', 'InitLexical', 'GetRval', 'SetRval',
    'IsNullOrUndefined', 'Goto', 'Debugger', 'Lineno', 'BigInt', 'Symbol', 'Coalesce',
    'Case', 'Default', 'TableSwitch', 'Return', 'RetRval', 'CheckReturn', 'CheckThis',
    'CheckThisReinit', 'CheckIsObj', 'CheckObjCoercible', 'Throw', 'ThrowWithStack',
    'ThrowMsg', 'ThrowSetConst', 'Try', 'TryDestructuring', 'Exception',
    'ExceptionAndStack', 'Finally', 'Uninitialized', 'GetFrameArg', 'ArgumentsLength',
    'GetActualArg', 'Callee', 'EnvCallee', 'IsConstructing', 'NewTarget', 'GlobalThis',
    'ImplicitThis', 'Hole', 'MoreIter', 'IsNoIter', 'EndIter', 'Object', 'RegExp',
    'CallSiteObj', 'SetFunName', 'InitHomeObject', 'FunWithProto', 'ObjWithProto',
    'Arguments', 'SuperBase', 'SuperFun', 'StrictConstantEq', 'StrictConstantNe',
    'DebugCheckSelfHosted',
}
ENV_OPS = {'SetAliasedVar', 'InitAliasedLexical', 'PushLexicalEnv', 'PopLexicalEnv',
           'DebugLeaveLexicalEnv', 'RecreateLexicalEnv', 'FreshenLexicalEnv',
           'PushClassBodyEnv', 'PushVarEnv', 'EnterWith', 'LeaveWith'}
UNCONDITIONAL = {'Goto', 'Default', 'Return', 'RetRval', 'Throw', 'ThrowWithStack',
                 'ThrowMsg', 'ThrowSetConst', 'TableSwitch'}
BLOCK_STARTS = {'JumpTarget', 'LoopHead'}
UNKNOWN_ENTRY = {'AfterYield', 'Exception', 'ExceptionAndStack', 'Finally'}
OP_TYPES = {
    **{op: 'int32' for op in ('Zero', 'One', 'Int8', 'Int32', 'Uint16', 'Uint24')},
    'Double': 'double', 'String': 'string', 'True': 'boolean', 'False': 'boolean',
    'Null': 'null', 'Undefined': 'undefined', 'Void': 'undefined', 'Symbol': 'symbol',
    'BigInt': 'bigint', 'StrictConstantEq': 'boolean', 'StrictConstantNe': 'boolean',
    'ToString': 'string',
    **{op: 'object' for op in ('Object', 'NewObject', 'NewInit', 'NewArray', 'Lambda',
                               'FunWithProto', 'ObjWithProto', 'RegExp', 'CallSiteObj',
                               'Arguments', 'Rest', 'Callee', 'GlobalThis')},
}

TYPE_GUARDS = {
    'GuardToObject': 'object', 'GuardIsNumber': 'number', 'GuardToInt32': 'int32',
    'GuardToString': 'string', 'GuardToSymbol': 'symbol', 'GuardToBigInt': 'bigint',
    'GuardToBoolean': 'boolean', 'GuardIsNull': 'null', 'GuardIsUndefined': 'undefined',
    'GuardIsNullOrUndefined': 'nullish',
}
VALUE_TYPES = {0x00: 'double', 0x01: 'int32', 0x02: 'boolean', 0x03: 'undefined',
               0x04: 'null', 0x06: 'string', 0x07: 'symbol', 0x09: 'bigint',
               0x0c: 'object'}
SATISFIES = {'int32': {'int32', 'number'}, 'double': {'double', 'number'},
             'number': {'number'}, 'boolean': {'boolean'}, 'object': {'object'},
             'string': {'string'}, 'symbol': {'symbol'}, 'bigint': {'bigint'},
             'null': {'null', 'nullish'}, 'undefined': {'undefined', 'nullish'},
             'nullish': {'nullish'}}
VALUE_GUARDS = {
    'GuardIsNotObject', 'GuardIsNotUninitializedLexical', 'GuardToNonGCThing',
    'GuardBooleanToInt32', 'GuardToInt32Index', 'GuardNumberToIntPtrIndex',
    'GuardToInt32ModUint32', 'GuardToUint8Clamped', 'GuardClass', 'GuardAnyClass',
    'GuardIsNativeObject', 'GuardIsProxy', 'GuardIsNotProxy', 'GuardToArrayBuffer',
    'GuardToSharedArrayBuffer', 'GuardIsNotArrayBufferMaybeShared',
    'GuardIsNonResizableTypedArray', 'GuardIsResizableTypedArray', 'GuardHasProxyHandler',
    'GuardIsNotDOMProxy', 'GuardSpecificObject', 'GuardObjectIdentity',
    'GuardSpecificFunction', 'GuardFunctionScript', 'GuardSpecificAtom',
    'GuardSpecificSymbol', 'GuardSpecificInt32', 'GuardSpecificValue',
    'GuardStringToIndex', 'GuardStringToInt32', 'GuardStringToNumber',
    'GuardInt32IsNonNegative', 'GuardIntPtrIsNonNegative', 'GuardFunctionHasJitEntry',
    'GuardFunctionHasNoJitEntry', 'GuardFunctionIsNonBuiltinCtor',
    'GuardFunctionIsConstructor', 'GuardNotClassConstructor', 'GuardObjectHasSameRealm',
    'GuardCompartment', 'GuardBoundFunctionIsConstructor',
}
SHAPE_GUARDS = {
    'GuardShape', 'GuardMultipleShapes', 'GuardMultipleShapesToOffset', 'GuardProto',
    'GuardNullProto', 'GuardHasGetterSetter', 'GuardDOMExpandoMissingOrGuardShape',
    'GuardXrayExpandoShapeAndDefaultProto', 'GuardXrayNoExpando', 'GuardIsExtensible',
    'GuardArgumentsObjectFlags',
}
SLOT_GUARDS = {'GuardFixedSlotValue', 'GuardDynamicSlotValue',
               'GuardDynamicSlotIsSpecificObject', 'GuardDynamicSlotIsNotObject'}
ELEMENT_GUARDS = {'GuardNoDenseElements', 'GuardArrayIsPacked',
                  'GuardHasAttachedArrayBuffer'}
# Guards with operands besides the value, which a value fact can't key.
NEVER_LEFT_OUT = {'GuardIndexIsValidUpdateOrAdd', 'GuardIndexIsNotDenseElement',
                  'GuardTagNotEqual', 'GuardResizableArrayBufferViewInBounds',
                  'GuardResizableArrayBufferViewInBoundsOrDetached'}

SLOT_STORES = {'StoreFixedSlot', 'StoreDynamicSlot', 'StoreFixedSlotFromOffset',
               'StoreDynamicSlotFromOffset', 'StoreFixedSlotUndefinedResult',
               'CallRegExpMatcherResult', 'CallRegExpSearcherResult',
               'RegExpBuiltinExecMatchResult', 'RegExpBuiltinExecTestResult'}
ELEMENT_STORES = {'StoreDenseElement', 'StoreDenseElementHole', 'ArrayPush',
                  'PackedArrayPopResult', 'PackedArrayShiftResult', 'StoreTypedArrayElement',
                  'StoreDataViewValueResult', 'TypedArrayFillResult', 'TypedArraySetResult',
                  'AtomicsCompareExchangeResult', 'AtomicsExchangeResult', 'AtomicsAddResult',
                  'AtomicsSubResult', 'AtomicsAndResult', 'AtomicsOrResult',
                  'AtomicsXorResult', 'AtomicsStoreResult'}
PURE_CALLS = {'CallInt32ToString', 'CallNumberToString', 'CallSubstringKernelResult',
              'CallObjectHasSparseElementResult', 'CallGetSparseElementResult'}
WRITES = {'MegamorphicStoreSlot', 'MegamorphicSetElement', 'ArrayJoinResult',
          'CloseIterScriptedResult', 'Bailout'}
SLOT_LOADS = {'LoadFixedSlotResult', 'LoadDynamicSlotResult', 'LoadFixedSlotTypedResult'}
LENGTH_LOADS = {'LoadInt32ArrayLengthResult', 'LoadArgumentsObjectLengthResult'}
VALUE_LOADS = {'LoadStringLengthResult'}

WRITE, TRANSITION, SLOT, ELEMENTS, ENV = 'write', 'transition', 'slot', 'elements', 'env'


def cacheop_effect(name):
    if name.startswith(('AddAndStore', 'AllocateAndStore')):
        return TRANSITION
    if name in SLOT_STORES:
        return SLOT
    if name in ELEMENT_STORES:
        return ELEMENTS
    if name in WRITES or name.startswith('Proxy') or \
            ('Call' in name and name not in PURE_CALLS):
        return WRITE
    return None


def guard_type(name, args):
    if name == 'GuardNonDoubleType':
        return VALUE_TYPES.get(args[1] if len(args) > 1 else -1)
    return TYPE_GUARDS.get(name)


def guard_class(name):
    if name in VALUE_GUARDS:
        return 'value'
    if name in SHAPE_GUARDS:
        return 'shape'
    if name in SLOT_GUARDS:
        return 'slot'
    if name in ELEMENT_GUARDS:
        return 'elements'
    return 'state'


def result_type(tables, ops):
    for op, _ in reversed(ops):
        name = tables.cacheops[op]
        if not name.endswith('Result'):
            continue
        if name.startswith('Compare') or 'Boolean' in name or 'Truthy' in name:
            return 'boolean'
        if 'Int32' in name or name.endswith('LengthResult'):
            return 'int32'
        if 'Double' in name:
            return 'double'
        if name in ('LoadObjectResult', 'NewPlainObjectResult', 'NewArrayObjectResult'):
            return 'object'
        if name in ('LoadStringResult', 'ConcatStringsResult', 'CallInt32ToString',
                    'CallNumberToString', 'LoadTypeOfObjectResult'):
            return 'string'
        return None
    return None


def join(a, b):
    if a == b:
        return a
    if a in ('int32', 'double', 'number') and b in ('int32', 'double', 'number'):
        return 'number'
    return None


GUARD_CLASSES = ('value', 'shape', 'slot', 'elements', 'state')


class State:
    __slots__ = ('stack', 'locals', 'epoch', 'types', 'origins', 'facts', 'aliased',
                 'loads')

    def __init__(self, epoch):
        self.stack = []
        self.locals = {}
        self.epoch = epoch
        self.types = {}
        self.origins = {}
        self.facts = {c: set() for c in GUARD_CLASSES}
        self.aliased = set()
        self.loads = {}

    def copy(self):
        s = State(self.epoch)
        s.stack = list(self.stack)
        s.locals = dict(self.locals)
        s.types = dict(self.types)
        s.origins = dict(self.origins)
        s.facts = {c: set(f) for c, f in self.facts.items()}
        s.aliased = set(self.aliased)
        s.loads = dict(self.loads)
        return s

    def local(self, key):
        return self.locals.get(key, (key[0], key[1], self.epoch))

    def fact(self, fact):
        for c, facts in self.facts.items():
            if fact in facts:
                return c
        return None

    def add_fact(self, fact, c):
        self.facts[c].add(fact)
        if fact[0][0] == 'aliased':
            self.aliased.add(fact)

    def set_type(self, v, t, origin):
        self.types[v] = t
        self.origins[v] = origin
        if v[0] == 'aliased':
            self.aliased.add(v)

    def kill_aliased(self):
        for x in self.aliased:
            if x[0] == 'aliased':
                self.types.pop(x, None)
            else:
                for facts in self.facts.values():
                    facts.discard(x)
        self.aliased = set()

    def kill(self, effect, stable, key=None):
        if effect == WRITE:
            for c in ('shape', 'slot', 'elements', 'state'):
                if c != 'shape' or not stable:
                    self.facts[c] = set()
            self.kill_aliased()
            self.loads = {}
        elif effect == ENV:
            self.kill_aliased()
        elif effect == TRANSITION:
            if not stable:
                self.facts['shape'] = set()
            self.kill_loads(key)
        elif effect == SLOT:
            self.facts['slot'] = set()
            self.kill_loads(key)
        elif effect == ELEMENTS:
            self.facts['elements'] = set()
            if self.loads:
                self.loads = {k: v for k, v in self.loads.items() if v[1] != 'length'}

    def kill_loads(self, key):
        if self.loads:
            self.loads = {k: v for k, v in self.loads.items()
                          if v[1] != 'slot' or (key is not None and k[1] != key)}


def merge(states, pc, epochs):
    if len(states) == 1:
        return states[0].copy()
    epoch = states[0].epoch if all(s.epoch == states[0].epoch for s in states) \
        else next(epochs)
    out = State(epoch)
    phis = {}
    depth = min(len(s.stack) for s in states)
    for i in range(depth):
        inputs = [s.stack[len(s.stack) - depth + i] for s in states]
        if all(v == inputs[0] for v in inputs):
            out.stack.append(inputs[0])
        else:
            phi = ('phi', pc, 'stack', i)
            phis[phi] = inputs
            out.stack.append(phi)
    keys = set()
    for s in states:
        keys.update(s.locals)
    for key in keys:
        inputs = [s.local(key) for s in states]
        if all(v == inputs[0] for v in inputs):
            out.locals[key] = inputs[0]
        else:
            phi = ('phi', pc, key)
            phis[phi] = inputs
            out.locals[key] = phi
    first, rest = states[0], states[1:]
    for v, t in first.types.items():
        for s in rest:
            if t is None:
                break
            t = join(t, s.types.get(v))
        if t is not None:
            out.types[v] = t
            origin = first.origins.get(v)
            same = all(s.types.get(v) == first.types[v] and s.origins.get(v) == origin
                       for s in rest)
            out.origins[v] = origin if same else 'phi'
    for c, facts in first.facts.items():
        out.facts[c] = facts.intersection(*(s.facts[c] for s in rest))
    out.aliased = {x for x in first.aliased
                   if x in out.types or any(x in f for f in out.facts.values())}
    out.loads = {k: v for k, v in first.loads.items()
                 if all(s.loads.get(k) == v for s in rest)}
    for phi, inputs in phis.items():
        t = states[0].types.get(inputs[0])
        for s, v in zip(rest, inputs[1:]):
            if t is None:
                break
            t = join(t, s.types.get(v))
        if t is not None:
            out.types[phi] = t
            out.origins[phi] = 'phi'
        for c, facts in first.facts.items():
            for v, name in facts:
                if v == inputs[0] and all((w, name) in s.facts[c]
                                          for s, w in zip(rest, inputs[1:])):
                    out.facts[c].add((phi, name))
    return out


class Script:
    def __init__(self, tables, event, counters):
        self.flow = Flow(tables, event, counters)
        self.tables = tables
        self.ics = {ic[IC_PC]: ic for ic in event['ics']}
        self.runs = self.flow.ic_runs
        self.ops = decode_bytecode(tables, event['bc'])
        self.names = [tables.jsops[op]['name'] for _, op, _ in self.ops]
        self.switches = 'TableSwitch' in self.names
        self.stubs = {pc: stub_ops(ic[IC_OPS]) for pc, ic in self.ics.items()}
        self.effects = [self.effect(i) for i in range(len(self.ops))]
        self.loops = self.find_loops()

    def jump_target(self, i):
        pc, op, imm = self.ops[i]
        if self.tables.jsops[op]['format'] & JOF_TYPEMASK != JOF_JUMP:
            return None
        return pc + int.from_bytes(imm[:4], 'little', signed=True)

    def key(self, i):
        if self.names[i] in NAMED_OPS:
            return int.from_bytes(self.ops[i][2][:4], 'little')
        return None

    def effect(self, i):
        """(effects, property name key, written local) of op i."""
        pc, _, imm = self.ops[i]
        name = self.names[i]
        if name in ('SetLocal', 'SetArg'):
            return (), None, (name[3:], imm)
        if pc in self.ics and self.tables.jsops[self.ops[i][1]]['ic']:
            ic = self.ics[pc]
            ops = self.stubs[pc]
            if ic[IC_STUBS] != 1 or not ops:
                return (WRITE,), None, None
            effects = {cacheop_effect(self.tables.cacheops[op]) for op, _ in ops}
            effects.discard(None)
            return tuple(effects), self.key(i), None
        if name in NO_EFFECT_OPS or name in OP_TYPES:
            return (), None, None
        if name in ENV_OPS:
            return (ENV,), None, None
        if name == 'InitElemArray':
            return (ELEMENTS,), None, None
        return (WRITE,), None, None

    def find_loops(self):
        index = {pc: i for i, (pc, _, _) in enumerate(self.ops)}
        ends = {}
        for i, (pc, _, _) in enumerate(self.ops):
            target = self.jump_target(i)
            if target is not None and target <= pc and target in index and \
                    self.names[index[target]] == 'LoopHead':
                ends[index[target]] = max(ends.get(index[target], i), i)
        loops = {}
        for head, end in ends.items():
            effects, keys, written = set(), set(), set()
            for j in range(head, end + 1):
                e, key, local = self.effects[j]
                effects.update(e)
                if local:
                    written.add(local)
                if TRANSITION in e or SLOT in e:
                    keys.add(key)
            loops[head] = (effects, keys, written)
        return loops


def enter_loop(state, pc, loop, stable):
    effects, keys, written = loop
    state.stack = [('phi', pc, 'stack', i) for i in range(len(state.stack))]
    for key in written:
        state.locals[key] = ('phi', pc, key)
    if WRITE in effects:
        state.kill(WRITE, stable)
    else:
        for effect in (ENV, ELEMENTS):
            if effect in effects:
                state.kill(effect, stable)
        for effect in (TRANSITION, SLOT):
            if effect in effects:
                for key in keys:
                    state.kill(effect, stable, key)


def omitted_now(ic, operand, gtype):
    """Whether the compiler left the type guard on the input operand out of
    the inline stub of the IC, knowing the input's type."""
    if ic[IC_DISPOSITION] != 'inline' or len(ic) <= IC_INPUT_TYPES:
        return False
    types = bytes.fromhex(ic[IC_INPUT_TYPES])
    if operand >= len(types):
        return False
    return gtype in SATISFIES.get(VALUE_TYPES.get(types[operand]), ())


def slot_value(state, key):
    return ('this',) if key == ('this',) else state.local(key)


def analyze(script, tier, m, label, speculated=None, found=None, broken=None):
    """Counts what tier leaves out of the script into m. At the hoist tier,
    loop heads check the types speculated, {head pc: {slot key: type}}, and
    the walk adds the types it could speculate to found and the speculations
    that don't hold where the body jumps back to broken."""
    hoist = tier == HOIST
    level = TIERS.index('loops') if hoist else TIERS.index(tier)
    speculated = speculated or {}
    heads = {}
    flow = level >= 1 and not script.switches
    loops = level >= 2
    loads = level >= 3
    stable = level >= 4
    tables = script.tables
    epochs = itertools.count(1)
    fresh = itertools.count()
    state = State(0)
    pending = defaultdict(list)
    counts = m[f'{label}/{tier}']

    def value():
        return ('v', next(fresh))

    def pop():
        return state.stack.pop() if state.stack else value()

    for i, (pc, op, imm) in enumerate(script.ops):
        info = tables.jsops[op]
        name = script.names[i]
        if name in BLOCK_STARTS or name in UNKNOWN_ENTRY:
            incoming = pending.pop(pc, [])
            if state is not None:
                incoming.append(state)
            depth = max((len(s.stack) for s in incoming), default=0)
            if not flow or name in UNKNOWN_ENTRY or not incoming or \
                    (name == 'LoopHead' and not loops):
                state = State(next(epochs))
                state.stack = [value() for _ in range(depth)]
            else:
                state = merge(incoming, pc, epochs)
                if name == 'LoopHead':
                    if i in script.loops:
                        enter_loop(state, pc, script.loops[i], stable)
                        if hoist:
                            heads[pc] = ({v: k for k, v in state.locals.items()},
                                         state.epoch)
                            loop = script.flow.loop_of[script.flow.block_of[i]]
                            for k, t in speculated.get(pc, {}).items():
                                state.set_type(slot_value(state, k), t, 'hoisted')
                                counts['hoisted_checks'] += loop.entries
                    else:
                        state = State(next(epochs))
                        state.stack = [value() for _ in range(depth)]
        elif state is None:
            state = State(next(epochs))

        ic = script.ics.get(pc) if info['ic'] else None
        ops = script.stubs.get(pc, []) if ic else []
        inputs = STACK_INPUTS.get(name, 0)
        operands = state.stack[len(state.stack) - inputs:] \
            if inputs and len(state.stack) >= inputs else []
        effects, key, _ = script.effects[i]
        forwarded = None

        if ic is not None and ic[IC_STUBS] == 1 and ops:
            runs = script.runs[ic[IC_ENTRY]] if script.runs else 0
            counts['ics'] += 1
            counts['ic_runs'] += runs
            counts['cacheir_ops_run'] += runs * len(ops)
            guards = [(tables.cacheops[cop], args) for cop, args in ops
                      if tables.cacheops[cop].startswith('Guard')]
            counts['guards_run'] += runs * len(guards)
            depth = script.flow.depth[i]
            m[f'{label}/{tier}/guards_run_by_depth'][depth] += runs * len(guards)
            load = None
            if loads and name == 'GetProp' and operands and not effects:
                result = tables.cacheops[ops[-1][0]]
                kind = ('slot' if result in SLOT_LOADS else
                        'length' if result in LENGTH_LOADS else
                        'value' if result in VALUE_LOADS else None)
                if kind:
                    load = (operands[0], key)
                    if load in state.loads:
                        forwarded = state.loads[load][0]
                        counts['getprops_left_out_runs'] += runs
                        counts['left_out:with-getprop'] += runs * len(guards)
                        m[f'{label}/{tier}/left_out_by_guard']['with-getprop'] += \
                            runs * len(guards)
                        m[f'{label}/{tier}/left_out_by_depth'][depth] += \
                            runs * len(guards)
            if forwarded is None:
                for cname, args in guards:
                    operand = args[0] if args else 255
                    if operand >= len(operands):
                        counts['unattributed_guards_run'] += runs
                        continue
                    if cname in NEVER_LEFT_OUT:
                        continue
                    source = operands[operand]
                    gtype = guard_type(cname, args)
                    reason = None
                    omitted = gtype is not None and omitted_now(ic, operand, gtype)
                    if gtype is not None:
                        known = state.types.get(source)
                        if known is not None and gtype in SATISFIES.get(known, ()):
                            reason = f"type-{state.origins.get(source, 'guard')}"
                        elif known is None or gtype in SATISFIES and \
                                known in SATISFIES[gtype]:
                            state.set_type(source, gtype, 'guard')
                            if found is not None:
                                speculate(script, i, source, gtype, heads, found)
                    else:
                        fact = (source, cname)
                        reason = state.fact(fact)
                        if reason is None:
                            state.add_fact(fact, guard_class(cname))
                    if omitted:
                        counts['omitted_now'] += runs
                        if not reason:
                            counts['omitted_now_kept'] += runs
                    if reason:
                        counts[f'left_out:{reason}'] += runs
                        m[f'{label}/{tier}/left_out_by_guard'][cname] += runs
                        m[f'{label}/{tier}/left_out_by_depth'][depth] += runs
            if load and forwarded is None:
                state.loads[load] = (('pc', pc, 0), kind)

        for effect in effects:
            state.kill(effect, stable, key)

        uses = stack_uses(tables, op, imm)
        stack = state.stack
        if name == 'Dup':
            stack.append(stack[-1] if stack else value())
        elif name == 'Dup2':
            a, b = (stack[-2], stack[-1]) if len(stack) >= 2 else (value(), value())
            stack.extend([a, b])
        elif name == 'DupAt':
            n = int.from_bytes(imm[:3], 'little')
            stack.append(stack[-1 - n] if len(stack) > n else value())
        elif name == 'Swap':
            if len(stack) >= 2:
                stack[-1], stack[-2] = stack[-2], stack[-1]
        elif name in ('Pick', 'Unpick'):
            n = imm[0]
            if len(stack) > n:
                if name == 'Pick':
                    stack.append(stack.pop(-1 - n))
                else:
                    stack.insert(len(stack) - n, stack.pop())
        elif name in ('SetLocal', 'SetArg'):
            state.locals[(name[3:], imm)] = stack[-1] if stack else value()
        else:
            for _ in range(uses):
                pop()
            defs = info['ndefs']
            if name in ('GetLocal', 'GetArg'):
                stack.append(state.local((name[3:], imm)))
            elif name == 'FunctionThis':
                stack.append(('this',))
            elif name == 'GetAliasedVar':
                stack.append(('aliased', imm))
            elif forwarded is not None:
                stack.append(forwarded)
            else:
                for d in range(defs):
                    stack.append(('pc', pc, d))
                if defs == 1:
                    rtype = OP_TYPES.get(name)
                    if ic is not None and ic[IC_STUBS] == 1:
                        rtype = result_type(tables, ops) or rtype
                    if rtype:
                        state.set_type(('pc', pc, 0), rtype,
                                       'producer' if ic is not None else 'op')

        target = script.jump_target(i)
        if broken is not None and target is not None and target <= pc and \
                target in speculated:
            for k, t in speculated[target].items():
                known = state.types.get(slot_value(state, k))
                if known is None or t not in SATISFIES.get(known, ()):
                    broken.add((target, k))
        if target is not None and target > pc and flow:
            edge = state.copy()
            if name == 'Case' and edge.stack:
                edge.stack.pop()
            pending[target].append(edge)
        if name in UNCONDITIONAL:
            state = None


def speculate(script, i, source, gtype, heads, found):
    """Adds the type a guard of op i checks to found if its loop head could
    check it instead."""
    f = script.flow
    loop = f.loop_of[f.block_of[i]]
    if loop is None or loop.entries is None or f.block_of[i] not in loop.every_iteration:
        return
    head = f.ops[f.blocks[loop.head].first][0]
    if head not in heads:
        return
    values, epoch = heads[head]
    if source == ('this',):
        key = source
    elif source[0] == 'phi' and source[1] == head and len(source) == 3:
        key = source[2]
    elif source in values:
        key = values[source]
    elif len(source) == 3 and source[0] in ('Local', 'Arg') and source[2] == epoch:
        key = (source[0], source[1])
    else:
        return
    found[head].setdefault(key, gtype)


def analyze_hoist(script, m, label):
    found = defaultdict(dict)
    analyze(script, HOIST, defaultdict(Counter), label, found=found)
    speculated = {head: dict(keys) for head, keys in found.items()}
    while True:
        broken = set()
        out = defaultdict(Counter)
        analyze(script, HOIST, out, label, speculated=speculated, broken=broken)
        if not broken:
            break
        for head, key in broken:
            speculated[head].pop(key, None)
    for k, v in out.items():
        m[k].update(v)


def read_scripts(stats, group=None):
    """[(label, group, Script)] of the compiles whose code ran in a launch,
    labelled mono or baseline, and grouped by group(filename) if given."""
    scripts = []
    for pid, path in processes(stats):
        counters = Counters(path.with_suffix('.counters'))
        tables = None
        for event in read_events(path):
            if event['ev'] == 'init':
                tables = Tables(event)
            elif event['ev'] == 'compile':
                script = Script(tables, event, counters)
                if script.runs and any(script.runs):
                    label = 'mono' if event['why'] == 'mono' else 'baseline'
                    scripts.append((label, group(event['file']) if group else None,
                                    script))
    return scripts


SCRIPTS = []


def analyze_tier(tier):
    m = defaultdict(Counter)
    for label, group, script in SCRIPTS:
        labels = [label] if group is None else [label, f'{group}/{label}']
        for l in labels:
            if tier == HOIST:
                analyze_hoist(script, m, l)
            else:
                analyze(script, tier, m, l)
    return m


def elision(stats, tiers=TIERS, group=None):
    """{"LABEL/TIER": counts, "LABEL/TIER/left_out_by_guard": ..., ...} of a
    launch, where LABEL is mono or baseline, or GROUP/mono or GROUP/baseline
    for the compiles of each group."""
    SCRIPTS[:] = read_scripts(stats, group)
    m = {}
    with multiprocessing.get_context('fork').Pool(len(tiers)) as pool:
        for tier_m in pool.map(analyze_tier, tiers):
            m.update(tier_m)
    return {key: dict(value) for key, value in m.items()}
