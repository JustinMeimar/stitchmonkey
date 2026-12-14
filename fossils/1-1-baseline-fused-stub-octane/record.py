#!/usr/bin/env python3
"""One run of all Octane benchmarks on the release shell, each benchmark in
its own process, with or without monomorphic Baseline code, Ion and JIT
hints."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(os.environ.get('FIREFOX_ROOT', '/home/justin/spidermonkey/firefox'))
SHELL = ROOT / 'build-shell-release/dist/bin/js'
OCTANE = ROOT / 'js/src/octane'
BENCHMARKS = ['richards', 'deltablue', 'crypto', 'raytrace', 'earley-boyer',
              'regexp', 'splay', 'navier-stokes', 'pdfjs', 'mandreel', 'gbemu',
              'code-load', 'box2d', 'zlib', 'typescript']
ION_OFF = ['--no-ion']
HINTS_OFF = ['--disable-jithints']
MONO = ['--baseline-mono']
OUTLINED = ['--baseline-mono-outlined']
SUPERSTUBS = ['--super-stubs']
VARIANTS = {
    'default': [],
    'default-no-ion': ION_OFF,
    'default-no-hints': HINTS_OFF,
    'default-no-ion-no-hints': ION_OFF + HINTS_OFF,
    'stitchmonkey': MONO,
    'stitchmonkey-no-ion': ION_OFF + MONO,
    'stitchmonkey-no-hints': HINTS_OFF + MONO,
    'stitchmonkey-no-ion-no-hints': ION_OFF + HINTS_OFF + MONO,
    'stitchmonkey-outlined-no-ion-no-hints': ION_OFF + HINTS_OFF + MONO + OUTLINED,
    'superstubs-no-ion': ION_OFF + SUPERSTUBS,
}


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
    directory = ROOT / 'artifacts/baseline-fused-stub-octane' / f'{time.time_ns()}-{args.variant}'
    command = [str(SHELL), *VARIANTS[args.variant]]
    report = {'directory': str(directory), 'command': command, 'cwd': str(OCTANE),
              'firefox': firefox_version()}
    if args.dry_run:
        print(json.dumps(report, indent=2))
        return
    directory.mkdir(parents=True)
    env = {key: value for key, value in os.environ.items()
           if not key.startswith('JIT_OPTION_')}
    report['logs'] = {}
    for benchmark in BENCHMARKS:
        log = directory / f'{benchmark}.log'
        with log.open('w') as out:
            status = subprocess.run([*command, f'run-{benchmark}.js'], cwd=OCTANE,
                                    env=env, stdout=out,
                                    stderr=subprocess.STDOUT).returncode
        if status:
            sys.exit(f'{benchmark} exited {status}; see {log}')
        report['logs'][benchmark] = str(log)
    print(json.dumps(report))


if __name__ == '__main__':
    main()
