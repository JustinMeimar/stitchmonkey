#!/usr/bin/env python3
"""The StitchMonkey dashboard's compiler. `sync` reads the six fused-stub
fossils' records into the dashboard's data and `export` also writes the
standalone index.html, with data and fonts inlined so it can be copied
anywhere as a single file.

A sync has three stages:

  index     Each record becomes a Run: its fossil, machine and Firefox
            version, and what it ran with (fossils/common/variant.py), read
            from its output rather than its name.
  analyze   Each observation of the runs shown goes through its fossil's
            analysis script. Outputs are cached by the script, the common
            modules it imports and the observation.
  assemble  Per suite, one entry per version and configuration (what the
            runs turned off: Ion, JIT hints) that has default and StitchMonkey
            runs: the scores of its plain runs and the profile (anatomy) of
            its instrumented perf runs, each from its own fossil and the
            latest record of each engine.

A version is a build commit measured on one machine. A record is analyzed
only on the machine that took it, since its raw logs and perf data stay
there; another machine's records count only once their analyses are in the
cache (`just pull`). Versions are described by their commit's subject
unless versions.toml says otherwise."""
import argparse
import ast
import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys
import tomllib
import urllib.request
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
FIREFOX = Path(os.environ.get('FIREFOX_ROOT', HERE.parent.parent / 'firefox'))
FOSSILS = HERE.parent / 'fossils'
COMMON = FOSSILS / 'common'
sys.path.insert(0, str(COMMON))
from variant import config, name, ran_with  # noqa: E402

CACHE = Path.home() / '.cache/stitchmonkey-dashboard'
DATA = CACHE / 'data.json'
JOBS = 4
FONTS = HERE / 'fonts'
FONTS_CSS = ('https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+Condensed:wght@500;600'
             '&family=IBM+Plex+Sans:wght@400;500&family=IBM+Plex+Mono:wght@400;500&display=swap')
# The machines that take records, told apart by where their checkout is in
# the command that took the record. Records are stamped in their machine's
# local time, with no zone, and shown in ZONE.
MACHINES = {
    'zen': {'label': 'framework-zen', 'root': '/home/justin/spidermonkey/', 'zone': 'America/Edmonton',
            'about': 'Framework Laptop 13: AMD Ryzen 5 7640U, 6 cores, 12 threads, 30 GB, NixOS'},
    'buildmonkey': {'label': 'buildmonkey', 'root': '/home/justin/research/', 'zone': 'UTC',
                    'about': 'Intel Core i9-7940X: 14 cores, 28 threads, 62 GB, Ubuntu 24.04'},
}
ZONE = ZoneInfo('America/Edmonton')
HOST = next((key for key, machine in MACHINES.items() if str(HERE).startswith(machine['root'])), None)
# The six fossils: per suite, plain runs for scores and an anatomy fossil's
# perf runs for the profile. `rows` and `total` name the score analysis's
# per-benchmark scores and total time.
SUITES = {
    'octane': {'scores': '1-1-baseline-fused-stub-octane', 'anatomy': '1-5-baseline-fused-stub-octane-anatomy',
               'unit': 'score', 'lower': False, 'rows': 'benchmarks'},
    'js3': {'scores': '1-3-baseline-fused-stub-js3', 'anatomy': '1-6-baseline-fused-stub-js3-anatomy',
            'unit': 'score', 'lower': False, 'rows': 'benchmarks'},
    'sp3': {'scores': '1-2-baseline-fused-stub-speedometer3', 'anatomy': '1-4-baseline-fused-stub-sp3-anatomy',
            'unit': 'ms', 'lower': True, 'rows': 'workloads_ms', 'total': 'total_ms'},
}
FOSSIL_NAMES = [suite[part] for suite in SUITES.values() for part in ('scores', 'anatomy')]
# Each part: its analysis script and the instrumentation mode of its runs.
PARTS = {'scores': {'analysis': 'analyze.py', 'mode': None},
         'anatomy': {'analysis': 'anatomy.py', 'mode': 'perf'}}
# Configurations, as common/variant.py names them, the paper's first.
CONFIGS = {'no-ion-no-hints': 'Ion off · hints off', 'no-ion': 'Ion off',
           'no-hints': 'Hints off', 'as-configured': 'Ion · hints on'}
# The page's names for the engines.
ROLES = {'default': 'base', 'stitchmonkey': 'mono'}


@dataclass
class Run:
    """One record, indexed but not analyzed."""
    fossil: str
    path: Path
    time: datetime
    machine: str | None
    version: tuple[str, str] | None  # (commit, branch), None when unknown here
    engine: str
    config: str
    mode: str | None
    variant: str  # the variant of what it ran with
    # Named for more than it ran with (stitchmonkey-eager, -capped): a one-off
    # with options of its own, which mustn't stand in for its engine.
    experiment: bool
    setup: str  # how its machine was set up, in brief
    observations: list


# Index

def head_history():
    """(time, commit, branch) for each entry of the Firefox HEAD reflog, oldest
    first, for records taken before the runners reported their version."""
    out = subprocess.run(['git', '-C', str(FIREFOX), 'reflog', 'show', '--abbrev=12',
                          '--date=unix', '--format=%h%x00%gd%x00%gs', 'HEAD'],
                         capture_output=True, text=True, check=True).stdout
    history, branch = [], None
    for line in reversed(out.splitlines()):
        commit, selector, subject = line.split('\0')
        if subject.startswith('checkout: moving from '):
            branch = subject.rsplit(' to ', 1)[1]
        history.append((int(selector[selector.index('{') + 1:-1]), commit, branch))
    return history


def version_at(history, time):
    entries = [entry for entry in history if entry[0] <= time]
    return entries[-1][1:] if entries else None


def machine_of(manifest):
    return next((key for key, machine in MACHINES.items()
                 if machine['root'] in manifest['command']), None)


def setup(manifest):
    cpu = manifest.get('cpu', {})
    return ', '.join(filter(None, [
        f"Linux {manifest['kernel']}" if 'kernel' in manifest else '',
        f"pinned to core {cpu['pinned_core']}" if 'pinned_core' in cpu else '',
        f"{cpu['governor']} governor" if 'governor' in cpu else '',
        f"boost {'on' if cpu['boost'] else 'off'}" if 'boost' in cpu else '']))


def index(fossil, history):
    """The Runs of a fossil's records."""
    runs = []
    records = FOSSILS / fossil / 'records'
    for record in sorted(records.iterdir()) if records.exists() else []:
        manifest = json.loads((record / 'manifest.json').read_text())
        observations = json.loads((record / 'results.json').read_text())['observations']
        ran = ran_with(observations, manifest['variant'])
        reported = json.loads(observations[0]['stdout'][-1]).get('firefox')
        machine = machine_of(manifest)
        zone = ZoneInfo(MACHINES[machine]['zone']) if machine else ZONE
        time = datetime.fromisoformat(manifest['timestamp'][:26]).replace(tzinfo=zone).astimezone(ZONE)
        # Only this machine's reflog can date the records that didn't report.
        version = ((reported['commit'], reported['branch']) if reported
                   else version_at(history, time.timestamp()) if machine == HOST else None)
        runs.append(Run(fossil, record, time, machine, version, ran['engine'], config(ran),
                        ran['mode'], name(ran), manifest['variant'] != name(ran),
                        setup(manifest), observations))
    return runs


def pairs(runs, mode, hidden):
    """{(commit, branch, machine, config): {role: Run}} of the runs of a mode
    whose version is known and not hidden and that aren't experiments, the
    latest of each engine, where both engines ran."""
    found = {}
    for run in runs:
        if run.mode == mode and run.version and run.version not in hidden and not run.experiment:
            found.setdefault((*run.version, run.machine, run.config), {})[ROLES[run.engine]] = run
    return {key: roles for key, roles in found.items() if len(roles) == len(ROLES)}


# Analyze

def imported(script, seen=None):
    """The script and the modules it imports from common/ or its own
    directory, as the scripts put common/ first on their path."""
    seen = seen if seen is not None else set()
    seen.add(script)
    names = set()
    for node in ast.walk(ast.parse(script.read_text())):
        if isinstance(node, ast.Import):
            names.update(alias.name.split('.')[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names.add(node.module.split('.')[0])
    for module in sorted(names):
        path = next((path for path in (COMMON / f'{module}.py', script.parent / f'{module}.py')
                     if path.exists() and path != script), None)
        if path and path not in seen:
            imported(path, seen)
    return seen


_digests = {}


def digest(script):
    """A hash of the script and every module it imports."""
    if script not in _digests:
        key = hashlib.sha256()
        for path in sorted(imported(script)):
            key.update(path.read_bytes())
        _digests[script] = key.hexdigest()
    return _digests[script]


def cached(script, stdin):
    key = hashlib.sha256((digest(script) + stdin).encode()).hexdigest()
    return CACHE / f'{key}.json'


def analyze_all(jobs):
    """{(script, observation index, Run path): output} of jobs of (script,
    Run, observation index), from the cache, or by running those of this
    machine's records that aren't, with progress on stderr. Jobs that can't
    be had here, or whose analysis fails, are left out; a failure is shown
    with the end of its stderr and isn't cached, so the next sync retries it."""
    results, todo = {}, []
    for script, run, i in jobs:
        stdin = json.dumps(run.observations[i])
        path = cached(script, stdin)
        if path.exists():
            results[script, i, run.path] = json.loads(path.read_text())
        elif run.machine == HOST:
            todo.append((script, run, i, stdin, path))

    def work(job):
        script, run, i, stdin, path = job
        proc = subprocess.run([str(script)], input=stdin, capture_output=True, text=True)
        if proc.returncode != 0:
            return job, None, proc.stderr.strip().splitlines()[-1:] or [f'exit {proc.returncode}']
        path.write_text(proc.stdout)
        return job, json.loads(proc.stdout), None

    if todo:
        CACHE.mkdir(parents=True, exist_ok=True)
        with ThreadPoolExecutor(JOBS) as pool:
            for done, future in enumerate(as_completed([pool.submit(work, job) for job in todo]), 1):
                (script, run, i, _, _), out, error = future.result()
                where = f'{done}/{len(todo)}: {run.fossil}/{run.path.name} #{i}'
                if error:
                    print(f'FAILED {where}: {error[0]}', file=sys.stderr, flush=True)
                    continue
                results[script, i, run.path] = out
                print(f'analyzed {where}', file=sys.stderr, flush=True)
    return results


# Assemble

def summarize(values):
    return [statistics.mean(values), statistics.stdev(values) if len(values) > 1 else 0.0]


def summarize_tree(trees):
    """One tree of [mean, sd] leaves from trees of numbers, a leaf missing
    from a tree counting as 0."""
    if not isinstance(trees[0], dict):
        mean, sd = summarize(trees)
        return [round(mean, 1), round(sd, 1)]
    result = {}
    for key in sorted({key for tree in trees for key in tree}):
        empty = {} if any(isinstance(tree.get(key), dict) for tree in trees) else 0
        result[key] = summarize_tree([tree.get(key, empty) for tree in trees])
    return result


def part(roles, outputs):
    """What every part has: where and when it was run, and how many runs."""
    latest = max(roles.values(), key=lambda run: run.time)
    return {'fossil': latest.fossil,
            'date': latest.time.strftime('%Y-%m-%d %H:%M'),
            'records': {role: run.path.name for role, run in roles.items()},
            'variants': {role: run.variant for role, run in roles.items()},
            'setup': latest.setup,
            'n': min(len(outs) for outs in outputs.values())}


def scores(spec, roles, outputs):
    names = sorted(outputs['base'][0][spec['rows']])
    entry = {**part(roles, outputs),
             'summary': {role: summarize([m['score'] for m in ms]) for role, ms in outputs.items()},
             'rows': [{'name': name, **{role: summarize([m[spec['rows']][name] for m in ms])
                                        for role, ms in outputs.items()}}
                      for name in names]}
    if 'total' in spec:
        entry['total'] = {role: summarize([m[spec['total']] for m in ms]) for role, ms in outputs.items()}
    return entry


def anatomy(spec, roles, outputs):
    return {**part(roles, outputs), **{role: summarize_tree(ms) for role, ms in outputs.items()}}


ASSEMBLE = {'scores': scores, 'anatomy': anatomy}


def subject(commit):
    out = subprocess.run(['git', '-C', str(FIREFOX), 'log', '-1', '--format=%s', commit],
                         capture_output=True, text=True)
    return out.stdout.strip()


def sync():
    """Reads the records into the dashboard's data, writes it to DATA and
    returns it."""
    listed = tomllib.loads((HERE / 'versions.toml').read_text()).get('version', [])
    versions = {(v['commit'], v['branch']): v for v in listed}
    hidden = {version for version, v in versions.items() if v.get('hide')}
    history = head_history()

    # Index, and pair each suite's runs by version and configuration.
    found = {}  # (suite, part, key) -> {role: Run}
    for suite, spec in SUITES.items():
        for kind, how in PARTS.items():
            for key, roles in pairs(index(spec[kind], history), how['mode'], hidden).items():
                found[suite, kind, key] = roles

    # Analyze every observation of the paired runs.
    jobs = [(FOSSILS / run.fossil / PARTS[kind]['analysis'], run, i)
            for (_, kind, _), roles in found.items() for run in roles.values()
            for i in range(len(run.observations))]
    results = analyze_all(jobs)

    # Assemble one entry per suite, version and configuration.
    data = {'machines': {key: {'label': machine['label'], 'about': machine['about']}
                         for key, machine in MACHINES.items()},
            'configs': CONFIGS}
    for suite, spec in SUITES.items():
        entries = {}
        for (s, kind, key), roles in found.items():
            if s != suite:
                continue
            script = FOSSILS / spec[kind] / PARTS[kind]['analysis']
            outputs = {role: [results.get((script, i, run.path)) for i in range(len(run.observations))]
                       for role, run in roles.items()}
            if any(out is None for outs in outputs.values() for out in outs):
                commit, branch, machine, cfg = key
                print(f'{spec[kind]}: skipped {branch}@{commit} {cfg} on {machine}, '
                      'no analysis here (failed above, or just pull)', file=sys.stderr)
                continue
            entries.setdefault(key, {})[kind] = ASSEMBLE[kind](spec, roles, outputs)
        data[suite] = {'fossil': spec['scores'], 'anatomy': spec['anatomy'],
                       'unit': spec['unit'], 'lower': spec['lower'],
                       'versions': sorted(
                           ({'commit': commit, 'branch': branch, 'machine': machine, 'config': cfg,
                             'description': (versions.get((commit, branch), {}).get('description')
                                             or subject(commit)),
                             'date': max(p['date'] for p in parts.values()), **parts}
                            for (commit, branch, machine, cfg), parts in entries.items()),
                           key=lambda entry: entry['date'], reverse=True)}
    CACHE.mkdir(parents=True, exist_ok=True)
    DATA.write_text(json.dumps(data))
    for suite in SUITES:
        print(suite, ', '.join(f"{v['branch']}@{v['commit']} {v['config']} on {v['machine']} ("
                               + ', '.join(f"{p} n={v[p]['n']}" for p in PARTS if p in v) + ')'
                               for v in data[suite]['versions']))
    return data


# Export

def fetch(url):
    # Google Fonts serves woff2 only to user agents it knows support it.
    request = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 Firefox/140.0'})
    with urllib.request.urlopen(request) as response:
        return response.read()


def font_faces():
    """The latin @font-face rules with each font inlined as a data URI. The
    fonts are fetched once into fonts/ and reused from there."""
    css = FONTS / 'fonts.css'
    if not css.exists():
        FONTS.mkdir(exist_ok=True)
        blocks = re.findall(r'/\* (\S+) \*/\s*(@font-face \{.*?\})', fetch(FONTS_CSS).decode(), re.S)
        rules = []
        for subset, rule in blocks:
            if subset != 'latin':
                continue
            family = re.search(r"font-family: '([^']+)'", rule)[1].replace(' ', '')
            weight = re.search(r'font-weight: (\d+)', rule)[1]
            url = re.search(r'url\((\S+?)\)', rule)[1]
            name = f'{family}-{weight}.woff2'
            (FONTS / name).write_bytes(fetch(url))
            rules.append(rule.replace(url, name))
        css.write_text('\n'.join(rules) + '\n')
    return re.sub(r'url\((\S+?\.woff2)\)', lambda m: 'url(data:font/woff2;base64,'
                  + base64.b64encode((FONTS / m[1]).read_bytes()).decode() + ')', css.read_text())


def render(data, extra=''):
    """The standalone page of data, with extra markup at the end of its body."""
    html = (HERE / 'template.html').read_text().replace('/*FONTS*/', font_faces())
    html = html.replace('/*DATA*/', json.dumps(data).replace('</', '<\\/'))
    return html.replace('</body>', extra + '</body>')


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', choices=['sync', 'export'], nargs='?', default='export')
    args = parser.parse_args()
    data = sync()
    if args.command == 'export':
        html = render(data)
        (HERE / 'index.html').write_text(html)
        print(f'index.html: {len(html.encode()) // 1024} KiB')


if __name__ == '__main__':
    main()
