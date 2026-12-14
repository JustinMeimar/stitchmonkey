"""The regions of outlined monomorphic Baseline code in the JS_MONO_STATS
events of one process (see js/src/jit/MonoStats.h and MonoRegions.h).

read(path) gives a Process:

  tables        the Tables of the init event.
  compiles      {compile id: compile event}, without browsertime's scripts.
  regions       {compile id: [Region]} of the regions each compile planned.
  links         [(t, compile id, pc, region event)] in time order.
  fallbacks     [(t, compile id, pc, n, result)] in time order.
  exits         [(t, compile id, pc)] in time order.
  invalidates   {compile id: [t]}, when the stubs of its regions were discarded.
  attaches      {script: [(t, pc, n, CacheIR)]} of stubs attached to its own
                ICScript, in time order.
  discards      {compile id: t}, when its failed code was discarded.
  destroys      {compile id: t}.

A Region has its first and end pc offsets, its number of ICs, and with
counters, the entry index and runs of each of its ICs, from the IC arrays of
its compile event."""
from collections import defaultdict
from dataclasses import dataclass, field

from mono_anatomy import (IC_DISPOSITION, IC_ENTRY, IC_PC, Counters, Tables, decode_bytecode,
                          read_events)

REGION_START, REGION_END, REGION_ICS = range(3)

# What the engine takes into regions (BaselineCodeGen.cpp, monoRegionForm):
# ops that only move values between the frame and the stack or push
# constants, IC ops of its forms, and tests, which end a region.
FRAME_OPS = {'GetLocal', 'SetLocal', 'GetArg', 'GetFrameArg', 'SetArg', 'FunctionThis', 'Pop',
             'PopN', 'Dup', 'Dup2', 'Swap', 'Nop', 'NopDestructuring', 'NopIsAssignOp',
             'Lineno', 'Undefined', 'Null', 'True', 'False', 'Zero', 'One', 'Int8', 'Uint16',
             'Uint24', 'Int32', 'Double', 'String'}
IC_FORM_OPS = {'Add', 'Sub', 'Mul', 'Div', 'Mod', 'Pow', 'BitOr', 'BitXor', 'BitAnd', 'Lsh',
               'Rsh', 'Ursh', 'Pos', 'Neg', 'BitNot', 'Inc', 'Dec', 'ToNumeric', 'Lt', 'Le',
               'Gt', 'Ge', 'Eq', 'Ne', 'StrictEq', 'StrictNe', 'GetProp', 'GetElem', 'In',
               'HasOwn', 'Typeof', 'TypeofExpr', 'TypeofEq', 'ToPropertyKey', 'Instanceof',
               'Iter', 'OptimizeSpreadCall', 'OptimizeGetIterator', 'GetIntrinsic',
               'GetImport', 'BuiltinObject', 'ImportMeta', 'GetGName', 'BindUnqualifiedGName',
               'GetName', 'BindUnqualifiedName', 'BindName', 'SetProp', 'StrictSetProp',
               'SetName', 'StrictSetName', 'SetGName', 'StrictSetGName', 'SetElem',
               'StrictSetElem', 'Call', 'CallIgnoresRv', 'CallContent', 'CallIter',
               'CallContentIter', 'InitProp', 'InitHiddenProp', 'InitLockedProp', 'InitElem',
               'InitHiddenElem', 'InitLockedElem'}
TEST_OPS = {'Not', 'JumpIfFalse', 'JumpIfTrue', 'And', 'Or'}
BLOCK_STARTS = {'JumpTarget', 'LoopHead', 'AfterYield'}
MAX_ICS = 12


@dataclass
class Region:
    start: int
    end: int
    num_ics: int
    entries: list = field(default_factory=list)
    runs: list = field(default_factory=list)

    @property
    def ic_runs(self):
        return sum(self.runs)


@dataclass
class Process:
    tables: Tables = None
    compiles: dict = field(default_factory=dict)
    regions: dict = field(default_factory=dict)
    links: list = field(default_factory=list)
    fallbacks: list = field(default_factory=list)
    exits: list = field(default_factory=list)
    invalidates: dict = field(default_factory=lambda: defaultdict(list))
    attaches: dict = field(default_factory=lambda: defaultdict(list))
    discards: dict = field(default_factory=dict)
    destroys: dict = field(default_factory=dict)

    def code(self, compile_id):
        """[(pc, JSOp index, immediates)] of a compile's bytecode."""
        return decode_bytecode(self.tables, self.compiles[compile_id].get('bc', ''))

    def region_at(self, compile_id, pc):
        """The region of the compile whose ops include the pc, or None."""
        for region in self.regions.get(compile_id, ()):
            if region.start <= pc < region.end:
                return region
        return None


def read(path):
    process = Process()
    for event in read_events(path):
        ev = event['ev']
        if ev == 'init':
            process.tables = Tables(event)
        elif ev == 'compile':
            process.compiles[event['id']] = event
            process.regions[event['id']] = [
                Region(r[REGION_START], r[REGION_END], r[REGION_ICS])
                for r in event.get('regions', ())]
        elif ev == 'region':
            process.links.append((event['t'], event['id'], event['pc'], event))
        elif ev == 'fallback':
            process.fallbacks.append((event['t'], event['id'], event['pc'], event['n'],
                                      event['result']))
        elif ev == 'exit':
            process.exits.append((event['t'], event['id'], event['pc']))
        elif ev == 'attach':
            if not event['inlined']:
                process.attaches[event['s']].append(
                    (event['t'], event['pc'], event['n'], event['ops']))
        elif ev == 'invalidate':
            process.invalidates[event['id']].append(event['t'])
        elif ev == 'discard':
            process.discards[event['id']] = event['t']
        elif ev == 'destroy':
            process.destroys[event['id']] = event['t']
    counters = Counters(path.with_suffix('.counters'))
    for compile_id, regions in process.regions.items():
        if not regions:
            continue
        event = process.compiles[compile_id]
        _, runs = counters.compile(event) if counters.file else (None, None)
        outlined = sorted((ic[IC_PC], ic[IC_ENTRY]) for ic in event['ics']
                          if ic[IC_DISPOSITION] == 'outlined')
        for region in regions:
            region.entries = [entry for pc, entry in outlined if region.start <= pc < region.end]
            region.runs = [runs[entry] if runs else 0 for entry in region.entries]
    return process
