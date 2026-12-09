#!/usr/bin/env python3
"""How self-hosted builtins share their ICScripts on Octane, against
other scripts, from the inline and attach events and the perf recording of
one launch:

- ranges: main thread cycles by code range, as in 3-1.
- baseline_code: the cycles of Baseline code (with and without fused stubs)
  of self-hosted scripts and of the others. IC stubs and the Baseline
  Interpreter are shared by all scripts, so their cycles are in ranges only.
- callees: for "self-hosted" and "other" callees of trial inlining, counted
  over script instances (a script in one realm):
  - instances: instances that trial inlining considered as callee.
  - private_icscripts: private ICScripts it gave them, and callers, the
    distinct calling script and pc of those.
  - monomorphic_inlines: call sites it inlined with the callee's own
    ICScript, and monomorphic_inlines_mono of those while the callee ran
    monomorphic code.
  - own_ics, own_mono: ICs of the callee's own ICScript that got stubs, and
    those whose last attach left one stub in specialized mode.
  - private_ics, private_mono: the same over all private ICScripts.
  - own_poly_private_mono: ICs with more than one stub in the own ICScript
    that are monomorphic in every private ICScript where they got stubs.
- top_self_hosted: those counts for the self-hosted scripts with the most
  private ICScripts, by line in self-hosted code.

An IC's state is that left by its last attach; stubs discarded later without
an attach are not seen. An attach to a private ICScript belongs to the last
inline event that created an ICScript at its address before it."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from anatomy import perf_range
from mono_anatomy import Codemap, category, parse, processes, read_events
from perf_events import PERF_EVENT_NAMES

TOP = 30


def mono(n, mode):
    return n == 1 and mode == 0


class Process:
    def __init__(self, path):
        self.compile_file = {}
        self.lines = {}
        # (s, realm) -> own ICScript address -> pc -> (n, mode)
        self.own = defaultdict(lambda: defaultdict(dict))
        # (s, realm) -> [(caller s, pc)] and private ICScript states
        self.callers = defaultdict(set)
        self.private = defaultdict(list)
        self.self_hosted = {}
        self.decisions = defaultdict(Counter)
        live = {}
        for event in read_events(path):
            ev = event['ev']
            if ev == 'compile':
                self.compile_file[event['id']] = event['file']
                self.lines[event['s']] = event['line']
            elif ev == 'inline':
                key = (event['callee'], event['realm'])
                self.self_hosted[key] = event['sh']
                if event['private']:
                    state = {}
                    self.private[key].append(state)
                    self.callers[key].add((event['s'], event['pc']))
                    live[event['ic']] = state
                    self.decisions[key]['private_icscripts'] += 1
                else:
                    self.decisions[key]['monomorphic_inlines'] += 1
                    self.decisions[key]['monomorphic_inlines_mono'] += event['mono']
            elif ev == 'attach' and 'ic' in event:
                state = (live.get(event['ic']) if event['inlined']
                         else self.own[(event['s'], event['realm'])][event['ic']])
                if state is not None:
                    state[event['pc']] = (event['n'], event['mode'])

    def counts(self, key):
        out = Counter(self.decisions[key])
        out['instances'] = 1
        out['callers'] = len(self.callers[key])
        private_by_pc = defaultdict(list)
        for state in self.private[key]:
            for pc, (n, mode) in state.items():
                out['private_ics'] += 1
                out['private_mono'] += mono(n, mode)
                private_by_pc[pc].append(mono(n, mode))
        for state in self.own.get(key, {}).values():
            for pc, (n, mode) in state.items():
                out['own_ics'] += 1
                out['own_mono'] += mono(n, mode)
                if n > 1 and private_by_pc.get(pc) and all(private_by_pc[pc]):
                    out['own_poly_private_mono'] += 1
        return out


def baseline_cycles(data, stats, by_pid):
    command = ['perf', 'script', '-i', str(data), '-F', 'pid,tid,time,event,ip,period,sym,dso',
               '--ns']
    codemaps = {}
    samples = defaultdict(list)
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, errors='replace') as proc:
        for line in proc.stdout:
            try:
                pid, tid, ns, period, event, ip, sym, dso = parse(line.strip())
            except (ValueError, IndexError):
                continue
            if pid != tid or pid not in by_pid or PERF_EVENT_NAMES.get(event, event) != 'cycles':
                continue
            codemap = codemaps.get(pid)
            if codemap is None:
                codemap = codemaps[pid] = Codemap(Path(stats) / f'codemap-{pid}.txt')
            codemap.advance(ns)
            found = codemap.lookup(ip)
            compile_id = None
            if found and found[0] in ('baseline', 'mono'):
                compile_id = int(found[1].split(' ', 1)[0])
            samples[pid].append((ns, period, category(codemap, ip, dso, sym), compile_id))
        stderr = proc.stderr.read()
    if proc.returncode:
        raise RuntimeError(f'perf script -i {data} failed ({proc.returncode}): {stderr.strip()}')

    ranges = Counter()
    baseline = Counter()
    for pid, process_samples in samples.items():
        files = by_pid[pid].compile_file
        harness = [ns for ns, _, cat, _ in process_samples if cat == 'harness']
        first, last = (min(harness), max(harness)) if harness else (0, -1)
        for ns, period, cat, compile_id in process_samples:
            if first <= ns <= last:
                continue
            ranges[perf_range(cat)] += period
            ranges['total'] += period
            if compile_id is not None:
                kind = 'self-hosted' if files.get(compile_id) == 'self-hosted' else 'other'
                baseline[kind] += period
    return dict(ranges), dict(baseline)


def main():
    observation = json.load(sys.stdin)
    report = json.loads(observation['stdout'][-1])
    by_pid = {pid: Process(path) for pid, path in processes(report['stats'])}

    callees = defaultdict(Counter)
    top = {}
    for process in by_pid.values():
        for key, sh in process.self_hosted.items():
            counts = process.counts(key)
            callees['self-hosted' if sh else 'other'].update(counts)
            if sh:
                line = process.lines.get(key[0], key[0])
                top.setdefault(line, Counter()).update(counts)

    out = {
        'callees': {kind: dict(counts) for kind, counts in sorted(callees.items())},
        'top_self_hosted': {str(line): dict(counts) for line, counts in
                            sorted(top.items(), key=lambda kv: -kv[1]['private_icscripts'])[:TOP]},
    }
    if 'perf' in report:
        out['ranges'], out['baseline_code'] = baseline_cycles(
            report['perf'], report['stats'], by_pid)
    print(json.dumps(out))


if __name__ == '__main__':
    main()
