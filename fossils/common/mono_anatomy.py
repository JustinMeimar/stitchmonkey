"""Readers of the JS_MONO_STATS events, JS_MONO_COUNTS counters and
JS_MONO_CODEMAP code ranges that the browser processes of one launch wrote
(see js/src/jit/MonoStats.h), shared by the fused-stub anatomy fossils."""
import json
from pathlib import Path
import struct

# Fields of the per-IC arrays of compile events.
IC_ENTRY, IC_PC, IC_START, IC_END, IC_EXIT_BYTES, IC_STUBS, IC_MODE, IC_DISPOSITION, \
    IC_NO_INLINE, IC_NO_INLINE_OP, IC_FAILURES, IC_OPS = range(12)
MODES = ['specialized', 'megamorphic', 'generic']
CHAIN_DISPOSITIONS = ('chain', 'empty', 'polymorphic', 'pushed', 'operands', 'nocopy')

# JSOp format types (BytecodeFormatFlags.h).
JOF_TYPEMASK = 0xff
JOF_JUMP = 7


class Tables:
    """The JSOp, CacheKind and CacheOp tables of an init event."""

    def __init__(self, init):
        self.jsops = [{'name': name, 'length': length, 'nuses': nuses, 'ndefs': ndefs,
                       'format': fmt, 'ic': bool(ic)}
                      for name, length, nuses, ndefs, fmt, ic in init['jsops']]
        self.kinds = init['kinds']
        self.cacheops = init['cacheops']


def processes(stats):
    """(pid, events path) for each process of a launch."""
    for events in sorted(Path(stats).glob('mono-*.events')):
        yield int(events.stem.split('-')[1]), events


# Browsertime runs its scripts in the page with the page's URL plus this
# suffix as their filename. Its CPU benchmark script, a loop of 1e8 empty
# iterations timed while the page loads, is not part of the benchmark.
HARNESS_SUFFIX = '?raptor'


def is_harness(filename):
    return filename.endswith(HARNESS_SUFFIX) or HARNESS_SUFFIX + ' ' in filename


def read_events(path):
    """The events of one process, streamed, starting with its init event, and
    leaving out the compiles of browsertime's scripts."""
    with open(path, errors='replace') as f:
        for line in f:
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if event['ev'] == 'compile' and is_harness(event['file']):
                continue
            yield event


class Counters:
    """The JS_MONO_COUNTS counters of one process, or None if it has none."""

    def __init__(self, path):
        self.file = open(path, 'rb') if Path(path).exists() else None

    def read(self, index, count):
        if not self.file or index < 0:
            return None
        self.file.seek(index * 8)
        return struct.unpack(f'<{count}Q', self.file.read(8 * count))

    def compile(self, event):
        """(entries, runs by IC entry index) of a compile event's code."""
        count = 1 + max((ic[IC_ENTRY] for ic in event['ics']), default=-1) + 1
        values = self.read(event['ctr'], count)
        if values is None:
            return None, None
        return values[0], values[1:]


def stub_ops(text):
    """[(CacheOp index, argument bytes)] of a stub's CacheIR as logged."""
    if not text:
        return []
    ops = []
    for op in text.split('.'):
        index, _, args = op.partition(':')
        ops.append((int(index), bytes.fromhex(args)))
    return ops


def decode_bytecode(tables, hexcode):
    """[(pc, JSOp index, immediate bytes)] of a script's bytecode."""
    code = bytes.fromhex(hexcode)
    ops = []
    pc = 0
    while pc < len(code):
        op = code[pc]
        length = tables.jsops[op]['length']
        if length <= 0:
            break
        ops.append((pc, op, code[pc + 1:pc + length]))
        pc += length
    return ops


def stack_uses(tables, op, imm):
    nuses = tables.jsops[op]['nuses']
    if nuses >= 0:
        return nuses
    name = tables.jsops[op]['name']
    argc = int.from_bytes(imm[:2], 'little')
    if name == 'PopN':
        return argc
    if name in ('New', 'NewContent', 'SuperCall'):
        return 3 + argc
    return 2 + argc


class Codemap:
    """The JIT code ranges of one process, replayed in time order: a range
    replaces the ranges it overlaps, and sub-ranges of a code range go with
    it."""

    TOP = {'code', 'baseline', 'mono', 'stub', 'blinterp', 'trampolines'}
    PAGE = 12

    def __init__(self, path):
        lines = []
        with open(path, errors='replace') as f:
            for line in f:
                parts = line.rstrip('\n').split(' ', 4)
                if len(parts) < 4:
                    continue
                t, start, size, kind = parts[:4]
                name = parts[4] if len(parts) > 4 else ''
                lines.append((int(t), int(start, 16), int(size), kind, name))
        lines.sort(key=lambda line: line[0])
        self.lines = lines
        self.next = 0
        self.pages = {}

    def advance(self, t):
        """Applies the ranges logged up to time t, in ns."""
        while self.next < len(self.lines) and self.lines[self.next][0] <= t:
            _, start, size, kind, name = self.lines[self.next]
            self.next += 1
            end = start + max(size, 1)
            if kind in self.TOP:
                self._add_top(start, end, kind, name)
            else:
                top = self._top(start)
                if top is not None:
                    top[3].append((start, end, kind, name))

    def _pages(self, start, end):
        return range(start >> self.PAGE, ((end - 1) >> self.PAGE) + 1)

    def _add_top(self, start, end, kind, name):
        if kind != 'code':
            same = self._top(start)
            if same is not None and same[0] == start and same[1] == end:
                same[2] = kind
                same[4] = name
                same[3].clear()
                return
        for page in self._pages(start, end):
            entries = self.pages.get(page)
            if entries:
                entries[:] = [e for e in entries if e[1] <= start or e[0] >= end]
        entry = [start, end, kind, [], name]
        for page in self._pages(start, end):
            self.pages.setdefault(page, []).append(entry)

    def _top(self, ip):
        for entry in self.pages.get(ip >> self.PAGE, ()):
            if entry[0] <= ip < entry[1]:
                return entry
        return None

    def lookup(self, ip):
        """(top kind, top name, sub kind, sub name) of the code at ip, or
        None if ip is in no JIT code range."""
        top = self._top(ip)
        if top is None:
            return None
        for start, end, kind, name in top[3]:
            if start <= ip < end:
                return top[2], top[4], kind, name
        return top[2], top[4], None, None
