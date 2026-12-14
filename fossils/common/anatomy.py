"""The anatomy of one launch, in one shape for every benchmark, for the whole
launch and for each of its workloads (sub-benchmarks):

    {"total": PART, "workloads": {NAME: PART}}

    PART = {
      "compiles":   {WHY: Baseline compiles, by why they were or weren't monomorphic},
      "mono_exits": monomorphic exits,
      "code_bytes": {PIECE: bytes of the Baseline code compiled, and "ic-stubs"},
      "compile_ns": {PIECE: Baseline codegen time, and "link"},
      "compile_main_ns": Baseline compile time on the main thread,
      "perf":       {EVENT: {RANGE: count of the main thread, and "total"}},
      "compiling":  {EVENT: count of the main thread while it compiles},
      "superstubs": {WHAT: SuperStub region events, such as "fallback"},
    }

PIECE is what the codegen emitted: "inline-stubs", "exits" (out-of-line exit
paths of inline stubs), "copy-calls", "chain-calls", "superstub-calls" (calls
of a SuperStub region's chain) and "other". The pieces
of "code_bytes" and "compile_ns" add up to all Baseline code bytes and all
codegen time. "ic-stubs" is the IC stub code attached, "superstubs" the SuperStub code,
"link" the time spent
linking compiled code. Launches from before the engine timed codegen have no
"compile_ns". Codegen of a compile off thread runs on a helper thread, but
every compile links on the main thread, so "compile_main_ns" is the codegen
of the compiles on the main thread and all of the link time, and
"compiling" counts the main thread's samples in those spans. EVENT is "cycles", "instructions", "l1i-misses",
"itlb-l2-hits" or "itlb-l2-misses", counted only in launches recorded under
perf, and RANGE is one of RANGES.

Only processes that compile some workload's scripts count. A workload owns a
process's main thread from the first IC attach or Baseline compile in one of
its scripts until one in another workload's, so the self-hosted code, shared
scripts and native code that run in between count for it. Time before the
first one counts only for the total, except for browsertime's CPU benchmark
loop, which counts for neither."""
import bisect
from collections import Counter, defaultdict
from pathlib import Path
import subprocess
import tempfile

from perf_events import PERF_EVENT_NAMES
from mono_anatomy import (IC_DISPOSITION, IC_EMIT_NS, IC_END, IC_EXIT_NS, IC_START,
                          Codemap, category, parse, processes, read_events)

RANGES = {
    'mono:inline-stubs': 'mono:inline-stubs',
    'mono:exits': 'mono:exits',
    'mono-exit-trampolines': 'mono:exits',
    'mono:copy-calls': 'mono:copy-calls',
    'mono:chain-calls': 'mono:chain-calls',
    'mono:ops': 'mono:ops',
    'baseline:chain-calls': 'baseline:chain-calls',
    'baseline:ops': 'baseline:ops',
    'baseline:superstub-calls': 'baseline:superstub-calls',
    'ic-stubs': 'ic-stubs',
    'superstubs': 'superstubs',
    'blinterp': 'blinterp',
    'trampolines': 'trampolines',
    'native:libxul.so:js': 'js',
    'native:libxul.so:js-gc': 'js-gc',
    'native:libxul.so:dom-bindings': 'dom-bindings',
    'native:libxul.so:other': 'libxul-other',
}


def main_thread_ns(event):
    """How long a timed compile held the main thread: its link, which ends
    when it is logged, and its codegen before that unless it ran off thread."""
    codegen, link = event['ns']
    return link + (0 if event.get('offthread') else codegen)


def piece(disposition):
    if disposition == 'inline':
        return 'inline-stubs'
    if disposition == 'copy':
        return 'copy-calls'
    if disposition == 'superstub':
        return 'superstub-calls'
    return 'chain-calls'


def perf_range(cat):
    if cat in RANGES:
        return RANGES[cat]
    return 'jit-other' if cat.startswith('jit:') else 'native-other'


class Part:
    def __init__(self):
        self.compiles = Counter()
        self.mono_exits = 0
        self.code_bytes = Counter()
        self.compile_ns = Counter()
        self.compile_main_ns = 0
        self.perf = defaultdict(Counter)
        self.compiling = Counter()
        self.superstubs = Counter()

    def add_compile(self, event):
        self.compiles[event['why']] += 1
        timed = 'ns' in event and all(len(ic) > IC_EXIT_NS for ic in event['ics'])
        emitted = 0
        for ic in event['ics']:
            name = piece(ic[IC_DISPOSITION])
            self.code_bytes[name] += ic[IC_END] - ic[IC_START]
            emitted += ic[IC_END] - ic[IC_START]
            if timed:
                self.compile_ns[name] += ic[IC_EMIT_NS]
                self.compile_ns['exits'] += ic[IC_EXIT_NS]
        start, end = event['exits']
        self.code_bytes['exits'] += end - start
        self.code_bytes['other'] += event['bytes'] - emitted - (end - start)
        if timed:
            codegen, link = event['ns']
            self.compile_ns['other'] += codegen - sum(
                ic[IC_EMIT_NS] + ic[IC_EXIT_NS] for ic in event['ics'])
            self.compile_ns['link'] += link
            self.compile_main_ns += main_thread_ns(event)

    def add(self, other):
        self.compiles.update(other.compiles)
        self.mono_exits += other.mono_exits
        self.code_bytes.update(other.code_bytes)
        self.compile_ns.update(other.compile_ns)
        self.compile_main_ns += other.compile_main_ns
        for event, counts in other.perf.items():
            self.perf[event].update(counts)
        self.compiling.update(other.compiling)
        self.superstubs.update(other.superstubs)

    def json(self):
        result = {'compiles': dict(self.compiles), 'mono_exits': self.mono_exits,
                  'code_bytes': dict(self.code_bytes)}
        if self.compile_ns:
            result['compile_ns'] = dict(self.compile_ns)
            result['compile_main_ns'] = self.compile_main_ns
        if self.perf:
            result['perf'] = {event: dict(counts) for event, counts in self.perf.items()}
            result['compiling'] = {event: self.compiling[event] for event in self.perf}
        if self.superstubs:
            result['superstubs'] = dict(self.superstubs)
        return result


class Process:
    """The parts of one process, and when each workload took its main thread."""

    def __init__(self):
        self.total = Part()
        self.workloads = defaultdict(Part)
        self.times = []
        self.names = []
        self.compile_spans = []

    def mark(self, t, name):
        if not self.names or self.names[-1] != name:
            self.times.append(t)
            self.names.append(name)

    def at(self, t):
        i = bisect.bisect_right(self.times, t) - 1
        return self.workloads[self.names[i]] if i >= 0 else None

    def parts(self, t):
        part = self.at(t)
        return (self.total, part) if part else (self.total,)

    def compiling(self, t):
        i = bisect.bisect_right(self.compile_spans, (t, float('inf'))) - 1
        return i >= 0 and t <= self.compile_spans[i][1]


def source(event):
    return event['s'].split(':', 1)[0]


def read_process(path, workload_of):
    workloads = {}
    for event in read_events(path):
        if event['ev'] == 'compile':
            workloads[source(event)] = workload_of(event['file'])
    process = Process()
    for event in read_events(path):
        ev = event['ev']
        if ev in ('compile', 'attach'):
            name = workloads.get(source(event))
            if name:
                process.mark(event['t'], name)
        if ev == 'compile':
            for part in process.parts(event['t']):
                part.add_compile(event)
            if 'ns' in event:
                process.compile_spans.append((event['t'] - main_thread_ns(event), event['t']))
        elif ev == 'exit':
            for part in process.parts(event['t']):
                part.mono_exits += 1
        elif ev == 'superstub':
            for part in process.parts(event['t']):
                part.superstubs[event['what']] += 1
    codemap = path.with_name(f'codemap-{path.stem.split("-")[1]}.txt')
    if codemap.exists():
        with open(codemap, errors='replace') as f:
            for line in f:
                fields = line.split(' ', 4)
                if len(fields) > 3 and fields[3] in ('stub', 'superstub'):
                    for part in process.parts(int(fields[0])):
                        part.code_bytes['ic-stubs' if fields[3] == 'stub' else 'superstubs'] += int(fields[2])
    process.compile_spans.sort()
    return process


def read_perf(data, stats, processes_by_pid):
    samples = defaultdict(list)
    codemaps = {}
    command = ['perf', 'script', '-i', str(data), '-F', 'pid,tid,time,event,ip,period,sym,dso',
               '--ns']
    # A perf that can't read the data must fail the analysis, not leave a
    # profile without perf counts.
    with tempfile.TemporaryFile('w+') as errors, \
            subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors,
                             text=True, errors='replace') as proc:
        for line in proc.stdout:
            try:
                pid, tid, ns, period, event, ip, sym, dso = parse(line.strip())
            except (ValueError, IndexError):
                continue
            if pid != tid or pid not in processes_by_pid:
                continue
            codemap = codemaps.get(pid)
            if codemap is None:
                codemap = codemaps[pid] = Codemap(Path(stats) / f'codemap-{pid}.txt')
            codemap.advance(ns)
            samples[pid].append((ns, PERF_EVENT_NAMES.get(event, event), period,
                                 category(codemap, ip, dso, sym)))
        if proc.wait() != 0:
            errors.seek(0)
            raise RuntimeError(f'perf script -i {data} failed ({proc.returncode}): {errors.read().strip()}')
    for pid, process_samples in samples.items():
        harness = [ns for ns, _, _, cat in process_samples if cat == 'harness']
        first, last = (min(harness), max(harness)) if harness else (0, -1)
        process = processes_by_pid[pid]
        for ns, event, period, cat in process_samples:
            if first <= ns <= last:
                continue
            name = perf_range(cat)
            compiling = process.compiling(ns)
            for part in process.parts(ns):
                part.perf[event][name] += period
                part.perf[event]['total'] += period
                if compiling:
                    part.compiling[event] += period


def anatomy(stats, workload_of, perf=None):
    """The anatomy of the launch whose JS_MONO_STATS and JS_MONO_CODEMAP files
    are in stats, with the workload of each script given by workload_of(its
    filename), None for scripts of no single workload, and perf, if given,
    the perf.data recorded of the launch."""
    by_pid = {}
    for pid, path in processes(stats):
        process = read_process(path, workload_of)
        if process.names:
            by_pid[pid] = process
    if perf:
        read_perf(perf, stats, by_pid)
    total = Part()
    workloads = defaultdict(Part)
    for process in by_pid.values():
        total.add(process.total)
        for name, part in process.workloads.items():
            workloads[name].add(part)
    return {'total': total.json(),
            'workloads': {name: part.json() for name, part in sorted(workloads.items())}}
