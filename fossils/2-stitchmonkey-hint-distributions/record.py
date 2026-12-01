#!/usr/bin/env python3
"""One Speedometer 3 launch of the release browser as configured, with or
without monomorphic Baseline code, writing the JS_MONO_STATS events and
JS_MONO_COUNTS counters of every process."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(os.environ.get('FIREFOX_ROOT', '/home/justin/spidermonkey/firefox'))
OBJDIR = ROOT / 'build-browser-release'
BROWSER = OBJDIR / 'dist/bin/firefox'
MONO = {'JIT_OPTION_baselineMono': 'true'}
CAPPED = {**MONO, 'JIT_OPTION_baselineMonoCapScriptLength': 'true', 'JIT_OPTION_baselineMonoMinIonThreshold': '500', 'JIT_OPTION_baselineMonoMaxHintThreshold': '59'}
# Content processes write their files only outside the sandbox.
UNSANDBOXED = {'MOZ_DISABLE_CONTENT_SANDBOX': '1'}
VARIANTS = {
    'default-counted': {},
    'stitchmonkey-counted': MONO,
    'stitchmonkey-capped-counted': CAPPED,
}


def raptor_command(environment):
    return ['./mach', 'raptor', '-t', 'speedometer3', '--app', 'firefox',
            '--binary', str(BROWSER), '--browser-cycles', '1', '--page-cycles', '1',
            *(arg for key, value in {'MOZ_HEADLESS': '1', **environment}.items()
              for arg in ('--setenv', f'{key}={value}'))]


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
    directory = (ROOT / 'artifacts/stitchmonkey-hint-distributions' /
                 f'{time.time_ns()}-{args.variant}')
    stats = directory / 'stats'
    environment = {**VARIANTS[args.variant], **UNSANDBOXED,
                   'JS_MONO_STATS': str(stats), 'JS_MONO_COUNTS': '1'}
    command = raptor_command(environment)
    report = {'directory': str(directory), 'stats': str(stats), 'command': command,
              'firefox': firefox_version()}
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
