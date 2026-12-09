#!/usr/bin/env python3
"""One run of all Octane benchmarks on the release shell as configured, each
benchmark in its own process, with or without monomorphic Baseline code,
under one perf recording, every process writing its JS_MONO_STATS events, with
the ICScript of each IC attach and trial inlining's inline events, and its
JS_MONO_CODEMAP code ranges."""
import argparse
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from variant import STITCHMONKEY as MONO
from perf_events import perf_events
from workloads import OCTANE as BENCHMARKS

ROOT = Path(os.environ.get('FIREFOX_ROOT', '/home/justin/spidermonkey/firefox'))
SHELL = ROOT / 'build-shell-release/dist/bin/js'
OCTANE = ROOT / 'js/src/octane'
VARIANTS = {
    'default-perf': {},
    'stitchmonkey-perf': MONO,
}
PERF_FREQUENCY = '999'


def benchmarks_script(command, directory):
    """A shell loop running each benchmark in its own process, stopping at
    the first that fails."""
    return '; '.join(f'{shlex.join([*command, f"run-{b}.js"])} > {shlex.quote(str(directory / f"{b}.log"))} 2>&1 || exit 1'
                     for b in BENCHMARKS)


def perf_command(data, script):
    return ['perf', 'record', '-k', 'mono', '-F', PERF_FREQUENCY, '-o', str(data),
            *(arg for event in perf_events() for arg in ('-e', event)), '--',
            'sh', '-c', script]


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
    directory = (ROOT / 'artifacts/stitchmonkey-octane-builtins' /
                 f'{time.time_ns()}-{args.variant}')
    stats = directory / 'stats'
    environment = {**VARIANTS[args.variant], 'JS_MONO_STATS': str(stats),
                   'JS_MONO_CODEMAP': str(stats)}
    command = perf_command(directory / 'perf.data',
                           benchmarks_script([str(SHELL)], directory))
    report = {'directory': str(directory), 'stats': str(stats), 'perf': str(directory / 'perf.data'),
              'mode': 'perf', 'command': command, 'cwd': str(OCTANE),
              'environment': [f'{key}={value}' for key, value in environment.items()],
              'firefox': firefox_version(),
              'logs': {b: str(directory / f'{b}.log') for b in BENCHMARKS}}
    if args.dry_run:
        print(json.dumps(report, indent=2))
        return
    stats.mkdir(parents=True)
    env = {key: value for key, value in os.environ.items()
           if not key.startswith('JIT_OPTION_') and not key.startswith('JS_MONO_')}
    env.update(environment)
    with (directory / 'perf.log').open('w') as log:
        status = subprocess.run(command, cwd=OCTANE, env=env, stdout=log,
                                stderr=subprocess.STDOUT).returncode
    if status:
        sys.exit(f'a benchmark or perf exited {status}; see {directory}')
    print(json.dumps(report))


if __name__ == '__main__':
    main()
