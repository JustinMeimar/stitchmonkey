"""The compiles of one counted launch as flow.Script objects, read one process
per worker, for analyses that count over them."""
import multiprocessing
import os

from flow import Script
from mono_anatomy import Counters, Tables, processes, read_events
import workloads

GROUPS = {'octane': workloads.octane, 'speedometer3': workloads.speedometer3}


def scripts(path, benchmark):
    """(labels, Script) of each compile of one process whose code ran, where
    labels are mono or baseline, and with the benchmark's workloads also
    WORKLOAD/mono or WORKLOAD/baseline."""
    group = GROUPS.get(benchmark)
    counters = Counters(path.with_suffix('.counters'))
    tables = None
    for event in read_events(path):
        if event['ev'] == 'init':
            tables = Tables(event)
        elif event['ev'] == 'compile':
            script = Script(tables, event, counters)
            if not script.entries and not (script.ic_runs and any(script.ic_runs)):
                continue
            label = 'mono' if event['why'] == 'mono' else 'baseline'
            name = group(event['file']) if group else None
            yield ([label, f'{name}/{label}'] if name else [label]), script


def _run(job):
    count, path, benchmark = job
    return count(path, benchmark)


def per_process(stats, count, benchmark):
    """Merges count(path, benchmark) over the processes of a launch, run in
    parallel: maps are summed and lists concatenated, at any depth."""
    jobs = [(count, path, benchmark) for _, path in processes(stats)]
    workers = max(1, min(len(jobs), (os.cpu_count() or 2) // 2))
    out = {}
    with multiprocessing.get_context('fork').Pool(workers) as pool:
        for part in pool.imap_unordered(_run, jobs):
            merge(out, part)
    return plain(out)


def merge(into, part):
    for key, value in part.items():
        if isinstance(value, list):
            into.setdefault(key, []).extend(value)
        elif isinstance(value, dict):
            merge(into.setdefault(key, {}), value)
        else:
            into[key] = into.get(key, 0) + value


def plain(value):
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    return value

