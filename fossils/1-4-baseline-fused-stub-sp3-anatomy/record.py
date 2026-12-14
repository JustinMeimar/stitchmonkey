#!/usr/bin/env python3
"""One Speedometer 3 launch of the release browser, as configured or with Ion
and JIT hints off, with or without monomorphic Baseline code, or with Ion off,
with or without SuperStubs and the Baseline cache, writing the JS_MONO_STATS
events of every process, and either the JS_MONO_COUNTS counters of Baseline
code or a perf recording of the launch with the JS_MONO_CODEMAP code ranges."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from variant import STITCHMONKEY as MONO
from perf_events import perf_events

ROOT = Path(os.environ.get('FIREFOX_ROOT', '/home/justin/spidermonkey/firefox'))
OBJDIR = ROOT / 'build-browser-release'
BROWSER = OBJDIR / 'dist/bin/firefox'
ION_OFF = ['javascript.options.ion=false']
OFF = ION_OFF + ['javascript.options.jithints=false']
SUPERSTUBS = {'JIT_OPTION_superStubs': 'true'}
CACHE = {'JIT_OPTION_useBaselineCache': 'true'}
# Content processes write their files only outside the sandbox.
UNSANDBOXED = {'MOZ_DISABLE_CONTENT_SANDBOX': '1'}
VARIANTS = {
    'default-counted': ([], {}, 'counted'),
    'stitchmonkey-counted': ([], MONO, 'counted'),
    'default-perf': ([], {}, 'perf'),
    'stitchmonkey-perf': ([], MONO, 'perf'),
    'default-no-ion-no-hints-counted': (OFF, {}, 'counted'),
    'stitchmonkey-no-ion-no-hints-counted': (OFF, MONO, 'counted'),
    'default-no-ion-no-hints-perf': (OFF, {}, 'perf'),
    'stitchmonkey-no-ion-no-hints-perf': (OFF, MONO, 'perf'),
    'default-no-ion-perf': (ION_OFF, {}, 'perf'),
    'superstubs-no-ion-perf': (ION_OFF, SUPERSTUBS, 'perf'),
    'superstubs-cache-no-ion-perf': (ION_OFF, {**SUPERSTUBS, **CACHE}, 'perf'),
}
PERF_FREQUENCY = '999'


def raptor_command(prefs, environment):
    return ['./mach', 'raptor', '-t', 'speedometer3', '--app', 'firefox',
            '--binary', str(BROWSER), '--browser-cycles', '1', '--page-cycles', '1',
            *(arg for pref in prefs for arg in ('--setpref', pref)),
            *(arg for key, value in {'MOZ_HEADLESS': '1', **environment}.items()
              for arg in ('--setenv', f'{key}={value}'))]


def perf_command(data, command):
    # The perf wrapper puts its own Python first on PATH, which mach must not
    # see.
    return ['perf', 'record', '-k', 'mono', '-F', PERF_FREQUENCY, '-o', str(data),
            *(arg for event in perf_events() for arg in ('-e', event)), '--',
            'env', f'PATH={os.environ["PATH"]}', *command]


def run(command, directory):
    mozconfig = json.loads((OBJDIR / 'mozinfo.json').read_text())['mozconfig']
    env = {key: value for key, value in os.environ.items()
           if not key.startswith('JIT_OPTION_') and not key.startswith('JS_MONO_')}
    env['MOZCONFIG'] = mozconfig
    with (directory / 'harness.log').open('w') as log:
        return subprocess.run(command, cwd=ROOT, env=env, stdout=log,
                              stderr=subprocess.STDOUT).returncode


def extract_perfherder_data(directory):
    marker = 'PERFHERDER_DATA: '
    with (directory / 'harness.log').open() as log:
        line = next(line for line in log if marker in line)
    results = directory / 'perfherder-data.json'
    results.write_text(line.split(marker, 1)[1])
    return results


def firefox_version():
    def git(*args):
        return subprocess.run(['git', '-C', str(ROOT), *args], capture_output=True,
                              text=True, check=True).stdout.strip()
    return {'commit': git('rev-parse', '--short=12', 'HEAD'),
            'branch': git('branch', '--show-current')}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('variant', choices=VARIANTS)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    directory = (ROOT / 'artifacts/baseline-fused-stub-sp3-anatomy' /
                 f'{time.time_ns()}-{args.variant}')
    prefs, mono, mode = VARIANTS[args.variant]
    stats = directory / 'stats'
    environment = {**mono, **UNSANDBOXED, 'JS_MONO_STATS': str(stats)}
    report = {'directory': str(directory), 'stats': str(stats), 'mode': mode,
              'firefox': firefox_version()}
    if mode == 'counted':
        environment['JS_MONO_COUNTS'] = '1'
    environment['JS_MONO_CODEMAP'] = str(stats)
    command = raptor_command(prefs, environment)
    if mode == 'perf':
        report['perf'] = str(directory / 'perf.data')
        command = perf_command(report['perf'], command)
    report['command'] = command
    if args.dry_run:
        print(json.dumps(report, indent=2))
        return
    stats.mkdir(parents=True)
    if status := run(command, directory):
        sys.exit(f'raptor exited {status}; see {directory / "harness.log"}')
    report['results'] = str(extract_perfherder_data(directory))
    print(json.dumps(report))


if __name__ == '__main__':
    main()
