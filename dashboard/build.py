#!/usr/bin/env python3
"""The StitchMonkey dashboard's compiler. `sync` reads the fused-stub fossils'
records into one entry per suite and Firefox version that has runs: the
scores of its plain runs and, where a suite has an anatomy fossil, the
anatomy of its instrumented runs. `export` syncs and writes the standalone
index.html, with data and fonts inlined so it can be copied anywhere as a
single file. Versions are described by their commit's subject unless
versions.toml says otherwise. Analysis outputs are cached by the analysis
scripts and the observation they read.

A version is a build commit measured on one machine. A record is analyzed
only on the machine that took it, since its raw logs and perf data stay
there; another machine's records count only once their analyses are in the
cache (`just pull`)."""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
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
ROLES = {'default-no-ion-no-hints': 'base', 'stitchmonkey-no-ion-no-hints': 'mono'}
SUITES = {
    'octane': {'fossil': '1-1-baseline-fused-stub-octane', 'unit': 'score',
               'lower': False, 'rows': 'benchmarks',
               'anatomy': {'fossil': '1-5-baseline-fused-stub-octane-anatomy', 'analysis': 'anatomy.py',
                           'roles': {'default-no-ion-no-hints-perf': 'base', 'stitchmonkey-no-ion-no-hints-perf': 'mono'}}},
    'js3': {'fossil': '1-3-baseline-fused-stub-js3', 'unit': 'score',
            'lower': False, 'rows': 'benchmarks',
            'anatomy': {'fossil': '1-6-baseline-fused-stub-js3-anatomy', 'analysis': 'anatomy.py',
                        'roles': {'default-no-ion-no-hints-perf': 'base', 'stitchmonkey-no-ion-no-hints-perf': 'mono'}}},
    'sp3': {'fossil': '1-2-baseline-fused-stub-speedometer3', 'unit': 'ms',
            'lower': True, 'rows': 'workloads_ms', 'total': 'total_ms',
            'anatomy': {'fossil': '1-4-baseline-fused-stub-sp3-anatomy', 'analysis': 'anatomy.py',
                        'roles': {'default-no-ion-no-hints-perf': 'base', 'stitchmonkey-no-ion-no-hints-perf': 'mono'}}},
}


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


def subject(commit):
    out = subprocess.run(['git', '-C', str(FIREFOX), 'log', '-1', '--format=%s', commit],
                         capture_output=True, text=True)
    return out.stdout.strip()


def version_at(history, time):
    entries = [entry for entry in history if entry[0] <= time]
    return entries[-1][1:] if entries else None


def machine_of(manifest):
    return next((key for key, machine in MACHINES.items()
                 if machine['root'] in manifest['command']), None)


def config(manifest):
    """How the record's machine was set up for it, in brief."""
    cpu = manifest.get('cpu', {})
    return ', '.join(filter(None, [
        f"Linux {manifest['kernel']}" if 'kernel' in manifest else '',
        f"pinned to core {cpu['pinned_core']}" if 'pinned_core' in cpu else '',
        f"{cpu['governor']} governor" if 'governor' in cpu else '',
        f"boost {'on' if cpu['boost'] else 'off'}" if 'boost' in cpu else '']))


def analyze(spec, observation, local=True):
    """The analysis of an observation, from the cache, or by running it when
    the record is this machine's; None when it can't be had here."""
    script = FOSSILS / spec['fossil'] / spec.get('analysis', 'analyze.py')
    stdin = json.dumps(observation)
    key = hashlib.sha256(script.read_bytes())
    for module in sorted((FOSSILS / 'common').glob('*.py')):
        key.update(module.read_bytes())
    key.update(stdin.encode())
    cached = CACHE / f'{key.hexdigest()}.json'
    if cached.exists():
        return json.loads(cached.read_text())
    if not local:
        return None
    out = subprocess.run([str(script)], input=stdin,
                         capture_output=True, text=True, check=True).stdout
    CACHE.mkdir(parents=True, exist_ok=True)
    cached.write_text(out)
    return json.loads(out)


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


def version_runs(fossil, roles_of, hidden, history):
    """{(commit, branch, machine): {role: (time, record, observations,
    manifest)}} of a fossil's records of versions that aren't hidden, the
    latest record of each role."""
    runs = {}
    records = FOSSILS / fossil / 'records'
    for record in sorted(records.iterdir()) if records.exists() else []:
        manifest = json.loads((record / 'manifest.json').read_text())
        role = roles_of.get(manifest['variant'])
        if not role:
            continue
        observations = json.loads((record / 'results.json').read_text())['observations']
        reported = json.loads(observations[0]['stdout'][-1]).get('firefox')
        machine = machine_of(manifest)
        zone = ZoneInfo(MACHINES[machine]['zone']) if machine else ZONE
        timestamp = datetime.fromisoformat(manifest['timestamp'][:26]).replace(tzinfo=zone).astimezone(ZONE)
        # Only this machine's reflog can date the records that didn't report.
        version = ((reported['commit'], reported['branch']) if reported
                   else version_at(history, timestamp.timestamp()) if machine == HOST else None)
        if version and version not in hidden:
            runs.setdefault((*version, machine), {})[role] = (timestamp, record, observations, manifest)
    return {version: roles for version, roles in runs.items() if len(roles) == len(roles_of)}


def skipped(fossil, version):
    print(f'{fossil}: skipped {version[1]}@{version[0]} on {version[2]}, '
          'not analyzed here (just pull)', file=sys.stderr)


def part(fossil, roles):
    """What a version's part has whichever its kind: where and when it was run."""
    manifest = max(roles.values(), key=lambda run: run[0])[3]
    return {'fossil': fossil,
            'date': max(run[0] for run in roles.values()).strftime('%Y-%m-%d %H:%M'),
            'records': {role: run[1].name for role, run in roles.items()},
            'config': config(manifest)}


def anatomies(spec, runs):
    """{version: anatomy entry} of an anatomy fossil's runs."""
    jobs = [(version, role, observation) for version, roles in runs.items()
            for role, (_, _, observations, _) in roles.items() for observation in observations]
    with ThreadPoolExecutor(JOBS) as pool:
        trees = list(pool.map(lambda job: analyze(spec, job[2], job[0][2] == HOST), jobs))
    result = {}
    for version, roles in runs.items():
        if any(tree is None for (v, _, _), tree in zip(jobs, trees) if v == version):
            skipped(spec['fossil'], version)
            continue
        entry = {**part(spec['fossil'], roles),
                 'variants': {role: variant for variant, role in spec['roles'].items()}}
        for role in roles:
            mine = [tree for (v, r, _), tree in zip(jobs, trees) if (v, r) == (version, role)]
            entry['n'] = min(entry.get('n', len(mine)), len(mine))
            entry[role] = summarize_tree(mine)
        result[version] = entry
    return result


def scores(spec, version, roles, roles_of):
    metrics = {role: [analyze(spec, o, version[2] == HOST) for o in observations]
               for role, (_, _, observations, _) in roles.items()}
    if any(m is None for ms in metrics.values() for m in ms):
        skipped(spec['fossil'], version)
        return None
    names = sorted(metrics['base'][0][spec['rows']])
    entry = {
        **part(spec['fossil'], roles),
        'n': min(len(m) for m in metrics.values()),
        'variants': {role: variant for variant, role in roles_of.items()},
        'summary': {role: summarize([m['score'] for m in ms]) for role, ms in metrics.items()},
        'rows': [{'name': name, **{role: summarize([m[spec['rows']][name] for m in ms])
                                   for role, ms in metrics.items()}}
                 for name in names],
    }
    if 'total' in spec:
        entry['total'] = {role: summarize([m[spec['total']] for m in ms])
                          for role, ms in metrics.items()}
    return entry


def suite_versions(spec, versions, history):
    """The suite's entries, newest first: each listed version with plain runs
    or an anatomy, with the scores of its plain runs and the anatomy of its
    instrumented runs, each from its own fossil."""
    roles_of = spec.get('roles', ROLES)
    hidden = {version for version, listed in versions.items() if listed.get('hide')}
    found = {}
    for version, roles in version_runs(spec['fossil'], roles_of, hidden, history).items():
        entry = scores(spec, version, roles, roles_of)
        if entry:
            found[version] = {'scores': entry}
    if 'anatomy' in spec:
        anatomy = spec['anatomy']
        runs = version_runs(anatomy['fossil'], anatomy['roles'], hidden, history)
        for version, entry in anatomies(anatomy, runs).items():
            found.setdefault(version, {})['anatomy'] = entry
    entries = [{'commit': version[0], 'branch': version[1], 'machine': version[2],
                'description': (versions.get(version[:2], {}).get('description')
                                or subject(version[0])),
                'date': max(part['date'] for part in parts.values()), **parts}
               for version, parts in found.items()]
    return sorted(entries, key=lambda entry: entry['date'], reverse=True)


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


def sync():
    """Reads the records into the dashboard's data, writes it to DATA and
    returns it."""
    listed = tomllib.loads((HERE / 'versions.toml').read_text()).get('version', [])
    versions = {(v['commit'], v['branch']): v for v in listed}
    history = head_history()
    data = {'machines': {key: {'label': machine['label'], 'about': machine['about']}
                         for key, machine in MACHINES.items()}}
    for key, spec in SUITES.items():
        entries = suite_versions(spec, versions, history)
        data[key] = {'fossil': spec['fossil'], 'unit': spec['unit'], 'lower': spec['lower'],
                     'versions': entries}
        if 'anatomy' in spec:
            data[key]['anatomy'] = spec['anatomy']['fossil']
    CACHE.mkdir(parents=True, exist_ok=True)
    DATA.write_text(json.dumps(data))
    for key, suite in data.items():
        if key == 'machines':
            continue
        print(key, ', '.join(f"{v['branch']}@{v['commit']} on {v['machine']} ("
                             + ', '.join(f"{part} n={v[part]['n']}" for part in ('scores', 'anatomy')
                                         if part in v) + ')'
                             for v in suite['versions']))
    return data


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
