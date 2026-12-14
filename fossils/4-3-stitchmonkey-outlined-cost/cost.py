#!/usr/bin/env python3
"""Where the main thread's cycles and L1i misses go in the JIT code of one
perf launch, splitting out what outlined monomorphic Baseline code adds.

Ranges, from the JS_MONO_CODEMAP code ranges:

  baseline:ops, mono:ops          Baseline code of compiles with IC chains and
                                  of monomorphic compiles, but for:
  baseline:chain-calls,
  mono:chain-calls                their calls of IC chains,
  mono:region-sites               the code of regions around the call of their
                                  program,
  ic-stubs                        IC stub code,
  region-programs                 the code of region programs, also by how many
                                  ICs the program takes in,
  mono-exit-trampolines           exits of monomorphic code and region
                                  fallbacks,
  trampolines, blinterp           other trampolines, the Baseline Interpreter,
  other-jit                       other JIT code (Ion, wasm, ...),
  native                          the rest.

Samples of browsertime's CPU benchmark loop are left out. The ICs of a
program come from the region events that link it, by its code address.
Code bytes are those compiled over the launch, per kind of range."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from mono_anatomy import HARNESS_SUFFIX, Codemap, parse, processes, read_events
from perf_events import PERF_EVENT_NAMES

EVENTS = ('cycles', 'instructions', 'l1i-misses')
ICS_BIN = 8
SUB_RANGES = {
    ('baseline', 'ic-chain'): 'baseline:chain-calls',
    ('mono', 'ic-chain'): 'mono:chain-calls',
    ('mono', 'region'): 'mono:region-sites',
    ('mono', 'mono-exits'): 'mono-exit-trampolines',
    ('trampolines', 'mono-exit-trampolines'): 'mono-exit-trampolines',
}
TOP_RANGES = {'baseline': 'baseline:ops', 'mono': 'mono:ops', 'trampolines': 'trampolines',
              'blinterp': 'blinterp', 'code': 'other-jit'}


def read_samples(data, pids):
    """{pid: [(ns, event, period, ip)]} of the main thread samples."""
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


def program_ics(path):
    """{code address: ICs} of the region programs the process linked."""
    ics = {}
    for event in read_events(path):
        if event['ev'] == 'region':
            ics[int(event['code'], 16)] = event['ics']
    return ics


def range_of(codemap, ip, programs):
    """(range, program ICs or None) of the code at ip."""
    top = codemap._top(ip)
    if top is None:
        return 'native', None
    start, _, kind, subs, name = top
    if HARNESS_SUFFIX in name:
        return 'harness', None
    if kind == 'stub':
        if name == 'MonoRegion':
            return 'region-programs', programs.get(start)
        return 'ic-stubs', None
    for sub_start, sub_end, sub_kind, _ in subs:
        if sub_start <= ip < sub_end and (kind, sub_kind) in SUB_RANGES:
            return SUB_RANGES[(kind, sub_kind)], None
    return TOP_RANGES.get(kind, kind), None


def code_bytes(codemap):
    """Bytes of the code ranges logged, by range kind."""
    compiled = Counter()
    for _, start, size, kind, name in codemap.lines:
        if kind == 'stub':
            kind = 'region-programs' if name == 'MonoRegion' else 'ic-stubs'
        compiled[kind] += size
    return compiled


def analyze_process(path, samples, result):
    codemap = Codemap(path.parent / f'codemap-{path.stem.split("-")[1]}.txt')
    programs = program_ics(path)
    result['code-bytes'].update(code_bytes(codemap))
    harness = []
    for ns, event, period, ip in samples:
        codemap.advance(ns)
        top = codemap._top(ip)
        if top is not None and HARNESS_SUFFIX in top[4]:
            harness.append(ns)
    first, last = (min(harness), max(harness)) if harness else (0, -1)
    codemap.next = 0
    codemap.pages = {}
    for ns, event, period, ip in samples:
        codemap.advance(ns)
        if first <= ns <= last:
            continue
        name, ics = range_of(codemap, ip, programs)
        result['main-thread'][event] += period
        result['ranges'][name][event] += period
        if name == 'region-programs':
            key = 'unknown' if ics is None else \
                (f'{ICS_BIN}+' if ics >= ICS_BIN else str(ics))
            result['programs-by-ics'][key][event] += period


def main():
    observation = json.load(sys.stdin)
    report = json.loads(observation['stdout'][-1])
    if 'perf' not in report:
        print(json.dumps({}))
        return
    paths = dict(processes(report['stats']))
    samples = read_samples(report['perf'], set(paths))
    result = {'processes': 0, 'main-thread': Counter(), 'ranges': defaultdict(Counter),
              'programs-by-ics': defaultdict(Counter), 'code-bytes': Counter()}
    for pid, path in paths.items():
        if not samples.get(pid):
            continue
        result['processes'] += 1
        analyze_process(path, samples[pid], result)
    print(json.dumps(result))


if __name__ == '__main__':
    main()
