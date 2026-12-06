#!/usr/bin/env python3
"""The cycles of the content main threads of one perf launch by code range,
and the cycles of Baseline code (with and without fused stubs) by the
compile whose code ran, grouped by how the script came to that compile:

- path: "mono:first" for monomorphic code compiled at the script's first
  Baseline compile, "mono:recompile" for monomorphic code that replaced IC
  chain code after a recompile event, and "chains:WHY" for IC chain code,
  with ":hinted" when the script's key had a monomorphic hint then and
  ":eager" when it compiled below the Baseline warm-up threshold.

For each path, the compiles, the compiles with samples and the cycles, and
the cycles split two ways:

- ic_state: the state of the script's ICs when the sample was taken, from
  its IC attaches since its JitScript was created: "no-stubs", "all-mono"
  (every IC with stubs has one stub), "mixed" or "no-mono".
- prediction: each IC with stubs during the compile's life takes an equal
  share of the compile's cycles, by whether the previous instance of the
  script (the last earlier compile with the same filename, line and column
  in the process) ended with that IC holding one stub with the same CacheIR
  as the stubs this instance attached there ("predicted"), this instance
  holds one stub there without that ("mono-unpredicted") or more than one
  ("poly"). Compiles without a previous instance count as "first-instance",
  and those without stubs as "no-stubs".

A JitScript is taken to start when the last earlier compile of its script
was destroyed other than by being replaced. Browsertime's scripts and its CPU
benchmark loop are left out."""
import bisect
from collections import Counter, defaultdict
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from anatomy import perf_range
from mono_anatomy import Codemap, category, parse, processes, read_events
from perf_events import PERF_EVENT_NAMES

BASELINE_WARMUP = 100


def read_process(path):
    compiles = {}
    attaches = defaultdict(list)
    timeline = []
    replaced = set()
    for event in read_events(path):
        ev = event['ev']
        if ev == 'attach':
            if not event['inlined']:
                attaches[event['s']].append(
                    (event['t'], event['pc'], event['n'], event['mode'], event['ops']))
        elif ev == 'compile':
            compiles[event['id']] = {
                't': event['t'], 's': event['s'],
                'key': (event['file'], event['line'], event['col']),
                'why': event['why'], 'wu': event['wu'], 'destroy': None,
                'cycles': 0, 'samples': []}
            timeline.append((event['t'], 'compile', event['id']))
        elif ev == 'destroy':
            if event['id'] in compiles:
                compiles[event['id']]['destroy'] = event['t']
        elif ev == 'replace':
            replaced.add(event['id'])
        elif ev in ('hint', 'exit', 'recompile'):
            timeline.append((event['t'], ev, event['s']))
    return compiles, attaches, timeline, replaced


def classify(compiles, timeline):
    key_of = {c['s']: c['key'] for c in compiles.values()}
    hinted = set()
    recompiling = set()
    for _, ev, x in sorted(timeline, key=lambda e: e[0]):
        if ev == 'hint':
            hinted.add(key_of.get(x, x))
        elif ev == 'exit':
            hinted.discard(key_of.get(x, x))
        elif ev == 'recompile':
            recompiling.add(x)
        else:
            c = compiles[x]
            if c['why'] == 'mono':
                c['path'] = 'mono:recompile' if c['s'] in recompiling else 'mono:first'
            else:
                c['path'] = (f"chains:{c['why']}" + (':hinted' if c['key'] in hinted else '') +
                             (':eager' if c['wu'] < BASELINE_WARMUP else ''))
            recompiling.discard(c['s'])


def read_samples(data, stats, by_pid):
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
    return samples


def ic_state(attaches, start, t):
    last = {}
    for at, pc, n, mode, _ in attaches[bisect.bisect_left(attaches, (start,)):]:
        if at > t:
            break
        last[pc] = (n, mode)
    if not last:
        return 'no-stubs'
    mono = sum(1 for n, mode in last.values() if n == 1 and mode == 0)
    if mono == len(last):
        return 'all-mono'
    return 'mixed' if mono else 'no-mono'


def sites(attaches, start, end):
    """{pc: [(n, mode, ops)]} of the attaches in [start, end]."""
    out = defaultdict(list)
    for at, pc, n, mode, ops in attaches[bisect.bisect_left(attaches, (start,)):]:
        if end is not None and at > end:
            break
        out[pc].append((n, mode, ops))
    return out


def predicted_ops(previous):
    return {pc: stubs[0][2] for pc, stubs in previous.items()
            if len(stubs) == 1 and stubs[0][0] == 1 and stubs[0][1] == 0}


def main():
    observation = json.load(sys.stdin)
    report = json.loads(observation['stdout'][-1])
    if 'perf' not in report:
        print(json.dumps({}))
        return
    by_pid = {}
    for pid, path in processes(report['stats']):
        process = read_process(path)
        if process[0]:
            by_pid[pid] = process
    samples = read_samples(report['perf'], report['stats'], by_pid)

    ranges = Counter()
    paths = defaultdict(Counter)
    states = defaultdict(Counter)
    predictions = defaultdict(Counter)
    for pid, (compiles, attaches, timeline, replaced) in by_pid.items():
        classify(compiles, timeline)
        process_samples = samples.get(pid, [])
        harness = [ns for ns, _, cat, _ in process_samples if cat == 'harness']
        first, last = (min(harness), max(harness)) if harness else (0, -1)
        for ns, period, cat, compile_id in process_samples:
            if first <= ns <= last:
                continue
            ranges[perf_range(cat)] += period
            ranges['total'] += period
            c = compiles.get(compile_id)
            if c:
                c['cycles'] += period
                c['samples'].append((ns, period))

        for stubs in attaches.values():
            stubs.sort(key=lambda a: a[0])
        by_script = defaultdict(list)
        by_key = defaultdict(list)
        for compile_id, c in compiles.items():
            by_script[c['s']].append(compile_id)
            by_key[c['key']].append((c['t'], c['s']))
        previous_instance = {}
        for instances in by_key.values():
            starts = sorted({s: t for t, s in sorted(instances, reverse=True)}.items(),
                            key=lambda kv: kv[1])
            for (s0, _), (s1, _) in zip(starts, starts[1:]):
                previous_instance[s1] = s0

        for compile_id, c in compiles.items():
            path = c['path']
            paths[path]['compiles'] += 1
            if not c['cycles']:
                continue
            paths[path]['sampled'] += 1
            paths[path]['cycles'] += c['cycles']
            start = max((compiles[other]['destroy'] for other in by_script[c['s']]
                         if other not in replaced and compiles[other]['destroy'] is not None
                         and compiles[other]['destroy'] <= c['t']), default=0)
            script_attaches = attaches.get(c['s'], [])
            for ns, period in c['samples']:
                states[path][ic_state(script_attaches, start, ns)] += period

            if c['s'] not in previous_instance:
                predictions[path]['first-instance'] += c['cycles']
                continue
            own = sites(script_attaches, start, c['destroy'])
            if not own:
                predictions[path]['no-stubs'] += c['cycles']
                continue
            prior = predicted_ops(sites(attaches.get(previous_instance[c['s']], []), 0, None))
            share = c['cycles'] / len(own)
            for pc, stubs in own.items():
                if len(stubs) > 1 or stubs[0][0] != 1 or stubs[0][1] != 0:
                    predictions[path]['poly'] += share
                elif prior.get(pc) == stubs[0][2]:
                    predictions[path]['predicted'] += share
                else:
                    predictions[path]['mono-unpredicted'] += share

    print(json.dumps({
        'ranges': dict(ranges),
        'paths': {path: dict(counts) for path, counts in sorted(paths.items())},
        'ic_state': {path: dict(counts) for path, counts in sorted(states.items())},
        'prediction': {path: {k: round(v) for k, v in counts.items()}
                       for path, counts in sorted(predictions.items())},
    }))


if __name__ == '__main__':
    main()
