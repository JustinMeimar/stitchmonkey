#!/usr/bin/env python3
"""Where the cycles, instructions, L1i misses and iTLB misses of the main
thread of the benchmark's content process (the process whose main thread
spent the most cycles in JIT code) went in one perf launch, by code range: monomorphic Baseline code by its inline stubs, stub copy calls, IC
chain calls, out-of-line exits and other ops, other Baseline code by its IC
chain calls and other ops, IC stub code, the Baseline Interpreter,
trampolines, other JIT code, and native code by library, with libxul split
by symbol into the JS engine's garbage collector, the rest of the JS engine,
DOM bindings and other code. The 40 hottest
symbols of libxul by cycles are listed too.

Samples from the first to the last one in the code of browsertime's scripts
(its CPU benchmark loop) are counted as harness, apart from the totals."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from mono_anatomy import Codemap, category, parse

TOP_SYMBOLS = 40


def perf_categories(data, stats):
    codemaps = {int(p.stem.split('-')[1]): p for p in Path(stats).glob('codemap-*.txt')}
    loaded = {}
    samples = defaultdict(list)
    other_threads = defaultdict(Counter)
    command = ['perf', 'script', '-i', str(data), '-F', 'pid,tid,time,event,ip,period,sym,dso',
               '--ns']
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          text=True, errors='replace') as proc:
        for line in proc.stdout:
            try:
                pid, tid, ns, period, event, ip, sym, dso = parse(line.strip())
            except (ValueError, IndexError):
                continue
            if pid not in codemaps:
                continue
            if tid != pid:
                other_threads[pid][event] += period
                continue
            codemap = loaded.get(pid)
            if codemap is None:
                codemap = loaded[pid] = Codemap(codemaps[pid])
            codemap.advance(ns)
            cat = category(codemap, ip, dso, sym)
            samples[pid].append((ns, event, period, cat,
                                 sym if cat.startswith('native:libxul.so') else None))
    if not samples:
        return {}

    def jit_cycles(pid):
        return sum(period for _, event, period, cat, _ in samples[pid]
                   if event == 'cycles' and not cat.startswith('native:'))

    benchmark = max(samples, key=jit_cycles)
    harness = [ns for ns, _, _, cat, _ in samples[benchmark] if cat == 'harness']
    first, last = (min(harness), max(harness)) if harness else (0, -1)
    by_event = defaultdict(Counter)
    harness_counts = Counter()
    symbols = Counter()
    for ns, event, period, cat, sym in samples[benchmark]:
        if first <= ns <= last:
            harness_counts[event] += period
            continue
        by_event[event][cat] += period
        by_event[event]['total'] += period
        if event == 'cycles' and sym is not None:
            symbols[sym] += period
    return {
        'main_thread': {event: dict(counts) for event, counts in by_event.items()},
        'harness': dict(harness_counts),
        'other_threads': dict(other_threads[benchmark]),
        'libxul_symbols_cycles': dict(symbols.most_common(TOP_SYMBOLS)),
    }


def main():
    observation = json.load(sys.stdin)
    report = json.loads(observation['stdout'][-1])
    if 'perf' not in report:
        print(json.dumps({}))
        return
    print(json.dumps(perf_categories(report['perf'], report['stats'])))


if __name__ == '__main__':
    main()
