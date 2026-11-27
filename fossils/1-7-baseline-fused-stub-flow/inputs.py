#!/usr/bin/env python3
"""Where the stack inputs of the single-stub IC ops of the Baseline code of
one counted launch come from, by label (mono or baseline, see
common/launch.py):

  stub_inputs: {"CONSUMER|PUSHER|PRODUCER|TYPE|PLACE": IC runs}

for each input of an IC op whose IC has one stub, where CONSUMER is how the IC
was emitted, PUSHER the JSOp that pushed the input on the stack (GetLocal for
a local the op reads, the producing op itself for a value it left there, or
"merge" if blocks merged it), PRODUCER the JSOp that produced the value and,
if it has an IC, how its IC was emitted ("phi", "local", "arg" or "this" if no
op in the script did), TYPE the type of the result of the producer's stub
where its CacheIR tells, else "-", and PLACE whether the pusher is in the
consumer's block ("block") or another ("other").

An input an inline stub produced and the next inline stub takes in the same
block is a value Baseline code boxes and unboxes between them."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from elision import STACK_INPUTS, result_type
from flow import Values
from launch import per_process, scripts
from mono_anatomy import IC_DISPOSITION, IC_STUBS

SOURCES = {'phi': 'phi', 'Local': 'local', 'Arg': 'arg', 'this': 'this'}


def count(path, benchmark):
    m = defaultdict(Counter)
    for labels, s in scripts(path, benchmark):
        values = None
        part = Counter()
        for i, name in enumerate(s.names):
            ic = s.ic(i)
            n = STACK_INPUTS.get(name, 0)
            if ic is None or not n or ic[IC_STUBS] != 1:
                continue
            runs = s.ic_op_runs(i)
            if not runs:
                continue
            if values is None:
                values = Values(s)
            operands = values.operands[i][-n:]
            pushers = values.pushers[i][-n:]
            for value, pusher in zip(operands, pushers):
                producer = values.producer(value)
                if producer is None:
                    source = SOURCES.get(value[0], 'other')
                    ptype = '-'
                else:
                    pic = s.ic(producer)
                    source = s.names[producer] + (f':{pic[IC_DISPOSITION]}' if pic else '')
                    ptype = '-'
                    if pic is not None and pic[IC_STUBS] == 1:
                        ptype = result_type(s.tables, s.stubs.get(s.ops[producer][0], [])) or '-'
                if pusher is None:
                    pname, place = 'merge', 'other'
                else:
                    pname = s.names[pusher]
                    place = 'block' if s.block_of[pusher] == s.block_of[i] else 'other'
                part[f'{ic[IC_DISPOSITION]}|{pname}|{source}|{ptype}|{place}'] += runs
        for label in labels:
            m[label].update(part)
    return {'stub_inputs': {label: dict(c) for label, c in m.items()}}


def main():
    observation = json.load(sys.stdin)
    report = json.loads(observation['stdout'][-1])
    print(json.dumps(per_process(report['stats'], count, report['benchmark'])))


if __name__ == '__main__':
    main()
