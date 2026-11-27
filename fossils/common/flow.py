"""Control and value flow of the Baseline code of one compile, with what
JS_MONO_COUNTS counted of it (see js/src/jit/MonoStats.h).

Script(tables, event, counters) decodes the bytecode of a compile event into
basic blocks and gives:

  ops, names         (pc, JSOp, immediates) and the JSOp name of each op.
  ics, stubs         the IC array of the compile event and the decoded CacheIR
                     of its first stub, by pc.
  blocks             Block objects in pc order: first and end op indices,
                     successors, predecessors, and with counts the entries.
  block_of           the block index of each op.
  entries            how often the code was entered, or None.
  runs(i)            how often op i ran: the entries of its block. With no
                     block counts, the runs of its IC if it has one, else None.
  edges              {(block, successor): times taken, or None if the counts
                     don't determine it}.
  extra(b)           entries of block b that no edge explains: OSR into loop
                     heads, catch blocks, the script entry.
  idom               the immediate dominator of each block reachable from the
                     entry or a block no edge enters, or None.
  loops              Loop objects, outermost first: head block, body blocks,
                     latches, depth, iterations (entries of the head), back
                     edges taken, entries (the rest), and every_iteration, the
                     blocks of the body that dominate every latch.
  depth[i]           how many loops op i is in.
  complete           False if the script has a TableSwitch, whose case
                     targets are not in the bytecode, or a JSOp the tables
                     don't know; its edges are then incomplete.

Blocks start at the jump target ops (JumpTarget, LoopHead, AfterYield), after
jumps, and at the block starts the engine counted. Edge counts are solved
from the block counts: an edge is the only unknown edge out of a block it
leaves, or the only unknown edge into a block that only edges enter. Code that
exits monomorphic code, throws or is resumed mid-block makes the counts of
its blocks a little off; solved counts are clamped at zero.

Values(script) walks the stack and locals through the bytecode in pc order,
as elision does: each stack value is named by the op that pushed it, ('pc',
pc, i), a local or argument by the value it was set to, ('this',) for |this|,
and where blocks merge on different values, by ('phi', pc, slot). Loop heads
make phis of the stack and of the locals their bodies set. Values gives the
operands each op took off the stack and the values it pushed."""
from collections import defaultdict

from mono_anatomy import IC_ENTRY, IC_PC, IC_OPS, JOF_JUMP, JOF_TYPEMASK, \
    decode_bytecode, stack_uses, stub_ops

BLOCK_START_OPS = {'JumpTarget', 'LoopHead', 'AfterYield'}
# Ops after which the frame doesn't go on to the next op. Yields and awaits
# return; the frame resumes at the AfterYield after them.
NO_FALLTHROUGH = {'Goto', 'Default', 'Return', 'RetRval', 'Throw', 'ThrowWithStack',
                  'ThrowMsg', 'ThrowSetConst', 'TableSwitch', 'FinalYieldRval',
                  'InitialYield', 'Yield', 'Await'}
SLOT_OPS = {'GetLocal', 'SetLocal', 'GetArg', 'SetArg', 'GetAliasedVar',
            'SetAliasedVar', 'InitAliasedLexical', 'InitLexical', 'CheckLexical',
            'CheckAliasedLexical', 'FunctionThis'}


class Block:
    __slots__ = ('index', 'first', 'end', 'succs', 'preds', 'count')

    def __init__(self, index, first, end):
        self.index = index
        self.first = first
        self.end = end
        self.succs = []
        self.preds = []
        self.count = None


class Loop:
    __slots__ = ('head', 'body', 'latches', 'depth', 'parent', 'iterations',
                 'back_edges', 'entries', 'every_iteration')


class Script:
    def __init__(self, tables, event, counters=None):
        self.tables = tables
        self.event = event
        self.ops = decode_bytecode(tables, event['bc'])
        self.names = [tables.jsops[op]['name'] for _, op, _ in self.ops]
        self.index = {pc: i for i, (pc, _, _) in enumerate(self.ops)}
        self.ics = {ic[IC_PC]: ic for ic in event['ics']}
        self.stubs = {pc: stub_ops(ic[IC_OPS]) for pc, ic in self.ics.items()}
        self.complete = 'TableSwitch' not in self.names and \
            sum(tables.jsops[op]['length'] for _, op, _ in self.ops) == len(event['bc']) // 2

        values = None
        nic = event.get('nic')
        logged = event.get('blocks')
        if counters is not None and nic is not None and logged is not None:
            values = counters.read(event['ctr'], 1 + nic + len(logged))
        self.entries = values[0] if values else None
        self.ic_runs = values[1:1 + nic] if values else None
        if self.ic_runs is None and counters is not None:
            _, self.ic_runs = counters.compile(event)
        logged_counts = dict(zip(logged, values[1 + nic:])) if values else None

        self._build_blocks(logged or [])
        if logged_counts is not None:
            for b in self.blocks:
                pc = self.ops[b.first][0]
                b.count = logged_counts.get(pc, self.entries if b.first == 0 else 0)
        self._solve_edges()
        self._dominators()
        self._loops()

    def jump_target(self, i):
        pc, op, imm = self.ops[i]
        if self.tables.jsops[op]['format'] & JOF_TYPEMASK != JOF_JUMP:
            return None
        return pc + int.from_bytes(imm[:4], 'little', signed=True)

    def _build_blocks(self, logged):
        starts = {0} | {self.index[pc] for pc in logged if pc in self.index}
        for i, name in enumerate(self.names):
            if name in BLOCK_START_OPS:
                starts.add(i)
            if (self.jump_target(i) is not None or name in NO_FALLTHROUGH) and \
                    i + 1 < len(self.ops):
                starts.add(i + 1)
        starts = sorted(starts)
        self.blocks = [Block(n, first, end) for n, (first, end) in
                       enumerate(zip(starts, starts[1:] + [len(self.ops)]))]
        self.block_of = [0] * len(self.ops)
        for b in self.blocks:
            for i in range(b.first, b.end):
                self.block_of[i] = b.index
        for b in self.blocks:
            last = b.end - 1
            target = self.jump_target(last)
            if target is not None and target in self.index:
                b.succs.append(self.block_of[self.index[target]])
            if self.names[last] not in NO_FALLTHROUGH and b.end < len(self.ops):
                if b.index + 1 not in b.succs:
                    b.succs.append(b.index + 1)
            for s in b.succs:
                self.blocks[s].preds.append(b.index)

    def _solve_edges(self):
        self.edges = {(b.index, s): None for b in self.blocks for s in b.succs}
        if self.blocks[0].count is None:
            return
        # Blocks that something other than an edge can enter.
        self.open = {0} | {b.index for b in self.blocks
                           if self.names[b.first] in ('LoopHead', 'AfterYield') or
                           not b.preds}
        changed = True
        while changed:
            changed = False
            for b in self.blocks:
                unknown = [s for s in b.succs if self.edges[(b.index, s)] is None]
                if len(unknown) == 1:
                    known = sum(self.edges[(b.index, s)] for s in b.succs
                                if s != unknown[0])
                    self.edges[(b.index, unknown[0])] = max(0, b.count - known)
                    changed = True
                if b.index in self.open:
                    continue
                unknown = [p for p in b.preds if self.edges[(p, b.index)] is None]
                if len(unknown) == 1:
                    known = sum(self.edges[(p, b.index)] for p in b.preds
                                if p != unknown[0])
                    self.edges[(unknown[0], b.index)] = max(0, b.count - known)
                    changed = True

    def extra(self, b):
        """Entries of block b no edge explains, or None if unknown."""
        block = self.blocks[b]
        if block.count is None:
            return None
        ins = [self.edges[(p, b)] for p in block.preds]
        if any(e is None for e in ins):
            return None
        return max(0, block.count - sum(ins))

    def _dominators(self):
        n = len(self.blocks)
        roots = [0] + [b.index for b in self.blocks if b.index and not b.preds]
        order = []
        seen = set()
        for root in roots:
            stack = [(root, iter(self.blocks[root].succs))]
            seen.add(root)
            while stack:
                node, it = stack[-1]
                for s in it:
                    if s not in seen:
                        seen.add(s)
                        stack.append((s, iter(self.blocks[s].succs)))
                        break
                else:
                    order.append(node)
                    stack.pop()
        rpo = list(reversed(order))
        # A virtual root above the roots.
        top = n
        number = {b: k for k, b in enumerate(rpo)}
        number[top] = -1
        idom = [None] * (n + 1)
        idom[top] = top
        for root in roots:
            idom[root] = top

        def intersect(a, b):
            while a != b:
                while number[a] > number[b]:
                    a = idom[a]
                while number[b] > number[a]:
                    b = idom[b]
            return a

        changed = True
        while changed:
            changed = False
            for b in rpo:
                if b in roots:
                    continue
                new = None
                for p in self.blocks[b].preds:
                    if p in number and idom[p] is not None:
                        new = p if new is None else intersect(p, new)
                if new is not None and idom[b] != new:
                    idom[b] = new
                    changed = True
        self.idom = idom[:n]
        self.top = top
        self.roots = set(roots)

    def dominates(self, a, b):
        while True:
            if a == b:
                return True
            b = self.idom[b]
            if b is None or b == self.top:
                return False

    def _loops(self):
        latches = defaultdict(list)
        for b in self.blocks:
            for s in b.succs:
                if self.names[self.blocks[s].first] == 'LoopHead' and \
                        self.idom[b.index] is not None and self.dominates(s, b.index):
                    latches[s].append(b.index)
        loops = []
        for head, ls in latches.items():
            body = {head}
            work = [l for l in ls if l != head]
            body.update(work)
            while work:
                for p in self.blocks[work.pop()].preds:
                    if p not in body:
                        body.add(p)
                        work.append(p)
            loop = Loop()
            loop.head, loop.body, loop.latches = head, body, ls
            loop.every_iteration = {b for b in body
                                    if all(self.dominates(b, l) for l in ls)}
            count = self.blocks[head].count
            back = [self.edges.get((l, head)) for l in ls]
            loop.iterations = count
            loop.back_edges = sum(back) if count is not None and \
                all(e is not None for e in back) else None
            loop.entries = count - loop.back_edges if loop.back_edges is not None \
                else None
            loops.append(loop)
        loops.sort(key=lambda l: -len(l.body))
        for loop in loops:
            parents = [o for o in loops if o is not loop and loop.head in o.body and
                       len(o.body) > len(loop.body)]
            loop.parent = min(parents, key=lambda o: len(o.body)) if parents else None
            depth, up = 1, loop.parent
            while up is not None:
                depth, up = depth + 1, up.parent
            loop.depth = depth
        loops.sort(key=lambda l: (l.depth, self.blocks[l.head].first))
        self.loops = loops
        block_depth = [0] * len(self.blocks)
        self.loop_of = [None] * len(self.blocks)
        for loop in loops:
            for b in loop.body:
                if loop.depth > block_depth[b]:
                    block_depth[b] = loop.depth
                    self.loop_of[b] = loop
        self.depth = [block_depth[self.block_of[i]] for i in range(len(self.ops))]

    def runs(self, i):
        count = self.blocks[self.block_of[i]].count
        if count is not None:
            return count
        pc, op, _ = self.ops[i]
        if self.ic_runs is not None and pc in self.ics and self.tables.jsops[op]['ic']:
            return self.ic_runs[self.ics[pc][IC_ENTRY]]
        return None

    def ic(self, i):
        """The IC array of op i if it has an IC."""
        pc, op, _ = self.ops[i]
        return self.ics.get(pc) if self.tables.jsops[op]['ic'] else None

    def ic_op_runs(self, i):
        """How often the IC of op i ran, by its own counter."""
        ic = self.ic(i)
        if ic is None or self.ic_runs is None:
            return None
        return self.ic_runs[ic[IC_ENTRY]]


class Values:
    """operands[i] and defs[i]: the values op i took off the stack and pushed.
    pushers[i]: for each operand, the index of the op that pushed it, or None
    if blocks merged it. slot[i]: the (kind, index) key of the local or
    argument a GetLocal, GetArg, SetLocal or SetArg op i reads or sets."""

    def __init__(self, script):
        self.script = script
        n = len(script.ops)
        self.operands = [()] * n
        self.pushers = [()] * n
        self.defs = [()] * n
        self.slot = [None] * n
        self._walk()

    def _walk(self):
        s = self.script
        tables = s.tables
        fresh = iter(range(1 << 62))
        written = defaultdict(set)
        for loop in s.loops:
            for b in loop.body:
                blk = s.blocks[b]
                for i in range(blk.first, blk.end):
                    if s.names[i] in ('SetLocal', 'SetArg'):
                        written[loop.head].add((s.names[i][3:], s.ops[i][2]))

        def merge_locals(ins, pc):
            keys = set().union(*(l.keys() for _, l in ins))
            out = {}
            for k in keys:
                vs = [l.get(k, k) for _, l in ins]
                out[k] = vs[0] if all(v == vs[0] for v in vs) else ('phi', pc, k)
            return out

        exits = {}
        for b in s.blocks:
            pc0 = s.ops[b.first][0]
            ins = [exits[(p, b.index)] for p in b.preds if (p, b.index) in exits]
            if s.names[b.first] == 'LoopHead' or not ins:
                depth = len(ins[0][0]) if ins else 0
                local = merge_locals(ins, pc0) if ins else {}
                for k in written.get(b.index, ()):
                    local[k] = ('phi', pc0, k)
                stack = [(('phi', pc0, 'stack', d), None) for d in range(depth)]
            else:
                depth = min(len(st) for st, _ in ins)
                stack = []
                for d in range(depth):
                    es = [st[len(st) - depth + d] for st, _ in ins]
                    if all(e == es[0] for e in es):
                        stack.append(es[0])
                    elif all(e[0] == es[0][0] for e in es):
                        stack.append((es[0][0], None))
                    else:
                        stack.append((('phi', pc0, 'stack', d), None))
                local = merge_locals(ins, pc0)

            for i in range(b.first, b.end):
                pc, op, imm = s.ops[i]
                name = s.names[i]

                def pop():
                    return stack.pop() if stack else (('v', next(fresh)), None)

                def push(v):
                    stack.append((v, i))
                    return v

                if name in ('Dup', 'Dup2', 'DupAt'):
                    n = 2 if name == 'Dup2' else 1
                    at = int.from_bytes(imm[:3], 'little') if name == 'DupAt' else 0
                    while len(stack) < n + at:
                        stack.insert(0, (('v', next(fresh)), None))
                    copied = stack[len(stack) - n - at:len(stack) - at]
                    self.operands[i] = tuple(v for v, _ in copied)
                    self.pushers[i] = tuple(p for _, p in copied)
                    self.defs[i] = tuple(push(v) for v, _ in copied)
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
                    key = (name[3:], imm)
                    v, pusher = stack[-1] if stack else (('v', next(fresh)), None)
                    local[key] = v
                    self.operands[i] = (v,)
                    self.pushers[i] = (pusher,)
                    self.slot[i] = key
                else:
                    taken = [pop() for _ in range(stack_uses(tables, op, imm))]
                    taken.reverse()
                    self.operands[i] = tuple(v for v, _ in taken)
                    self.pushers[i] = tuple(p for _, p in taken)
                    if name in ('GetLocal', 'GetArg'):
                        key = (name[3:], imm)
                        self.slot[i] = key
                        self.defs[i] = (push(local.get(key, key)),)
                    elif name == 'FunctionThis':
                        self.defs[i] = (push(('this',)),)
                    else:
                        self.defs[i] = tuple(push(('pc', pc, d))
                                             for d in range(tables.jsops[op]['ndefs']))
            last = b.end - 1
            target = s.jump_target(last)
            for succ in b.succs:
                out = list(stack)
                # Case pops the switch value when it jumps.
                if s.names[last] == 'Case' and out and target in s.index and \
                        succ == s.block_of[s.index[target]]:
                    out.pop()
                exits[(b.index, succ)] = (out, dict(local))

    def producer(self, value):
        """The index of the op that produced the value, or None for phis,
        initial locals, arguments and |this|."""
        if value[0] == 'pc':
            return self.script.index.get(value[1])
        return None
