#!/usr/bin/env python3
"""One Speedometer 3 launch of the release browser, with or without monomorphic
Baseline code, Ion and JIT hints."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from variant import STITCHMONKEY as MONO

ROOT = Path(os.environ.get('FIREFOX_ROOT', '/home/justin/spidermonkey/firefox'))
OBJDIR = ROOT / 'build-browser-release'
BROWSER = OBJDIR / 'dist/bin/firefox'
TEST = 'speedometer3'
ION_OFF = ['javascript.options.ion=false']
HINTS_OFF = ['javascript.options.jithints=false']
# SuperStubs reach scripts that JIT hints compile in later realms through the
# Baseline cache, which hands them a warm compile's code with its regions.
CACHE = {'JIT_OPTION_useBaselineCache': 'true'}
SUPERSTUBS = {'JIT_OPTION_superStubs': 'true', **CACHE}
VARIANTS = {
    'default': ([], {}),
    'default-no-ion': (ION_OFF, {}),
    'default-no-hints': (HINTS_OFF, {}),
    'default-no-ion-no-hints': (ION_OFF + HINTS_OFF, {}),
    'stitchmonkey': ([], MONO),
    'stitchmonkey-no-ion': (ION_OFF, MONO),
    'stitchmonkey-no-hints': (HINTS_OFF, MONO),
    'stitchmonkey-no-ion-no-hints': (ION_OFF + HINTS_OFF, MONO),
    'default-cache-no-ion': (ION_OFF, CACHE),
    'superstubs-no-ion': (ION_OFF, SUPERSTUBS),
}


def raptor_command(prefs, environment):
    return ['./mach', 'raptor', '-t', TEST, '--app', 'firefox',
            '--binary', str(BROWSER), '--browser-cycles', '1', '--page-cycles', '1',
            *(arg for pref in prefs for arg in ('--setpref', pref)),
            *(arg for key, value in {'MOZ_HEADLESS': '1', **environment}.items()
              for arg in ('--setenv', f'{key}={value}'))]


def run(command, directory):
    mozconfig = json.loads((OBJDIR / 'mozinfo.json').read_text())['mozconfig']
    env = {key: value for key, value in os.environ.items()
           if not key.startswith('JIT_OPTION_')}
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
    directory = (ROOT / 'artifacts/baseline-fused-stub-speedometer3' /
                 f'{time.time_ns()}-{args.variant}')
    command = raptor_command(*VARIANTS[args.variant])
    report = {'directory': str(directory), 'command': command,
              'firefox': firefox_version()}
    if args.dry_run:
        print(json.dumps(report, indent=2))
        return
    directory.mkdir(parents=True)
    if status := run(command, directory):
        sys.exit(f'raptor exited {status}; see {directory / "harness.log"}')
    report['results'] = str(extract_perfherder_data(directory))
    print(json.dumps(report))


if __name__ == '__main__':
    main()
