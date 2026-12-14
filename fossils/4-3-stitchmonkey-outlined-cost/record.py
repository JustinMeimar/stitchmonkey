#!/usr/bin/env python3
"""One Speedometer 3 launch of the release browser as configured, with IC
chains or with outlined monomorphic Baseline code; plain, or under perf with
the JS_MONO_STATS events and JS_MONO_CODEMAP code ranges of every process."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from perf_events import perf_events
from variant import STITCHMONKEY

ROOT = Path(os.environ.get('FIREFOX_ROOT', '/home/justin/spidermonkey/firefox'))
OBJDIR = ROOT / 'build-browser-release'
BROWSER = OBJDIR / 'dist/bin/firefox'
# Content processes write their files only outside the sandbox.
UNSANDBOXED = {'MOZ_DISABLE_CONTENT_SANDBOX': '1'}
ENGINES = {'default': {}, 'stitchmonkey': STITCHMONKEY}
VARIANTS = {f'{engine}{suffix}': (options, bool(suffix))
            for engine, options in ENGINES.items() for suffix in ('', '-perf')}
PERF_FREQUENCY = '999'


def raptor_command(environment):
    return ['./mach', 'raptor', '-t', 'speedometer3', '--app', 'firefox',
            '--binary', str(BROWSER), '--browser-cycles', '1', '--page-cycles', '1',
            *(arg for key, value in {'MOZ_HEADLESS': '1', **environment}.items()
              for arg in ('--setenv', f'{key}={value}'))]


def perf_command(data, command):
    # The perf wrapper puts its own Python first on PATH, which mach must not
    # see.
    return ['perf', 'record', '-k', 'mono', '-F', PERF_FREQUENCY, '-o', str(data),
            *(arg for event in perf_events() for arg in ('-e', event)), '--',
            'env', f'PATH={os.environ["PATH"]}', *command]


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
    options, perf = VARIANTS[args.variant]
    directory = (ROOT / 'artifacts/stitchmonkey-outlined-cost' /
                 f'{time.time_ns()}-{args.variant}')
    environment = {**options, **UNSANDBOXED}
    report = {'directory': str(directory), 'mode': 'perf' if perf else None,
              'firefox': firefox_version()}
    command = raptor_command(environment)
    if perf:
        stats = directory / 'stats'
        environment.update({'JS_MONO_STATS': str(stats), 'JS_MONO_CODEMAP': str(stats)})
        report['stats'] = str(stats)
        report['perf'] = str(directory / 'perf.data')
        command = perf_command(report['perf'], raptor_command(environment))
    report['command'] = command
    if args.dry_run:
        print(json.dumps(report, indent=2))
        return
    (directory / 'stats').mkdir(parents=True)
    env = {key: value for key, value in os.environ.items()
           if not key.startswith('JIT_OPTION_') and not key.startswith('JS_MONO_')}
    env['MOZCONFIG'] = json.loads((OBJDIR / 'mozinfo.json').read_text())['mozconfig']
    with (directory / 'harness.log').open('w') as log:
        status = subprocess.run(command, cwd=ROOT, env=env, stdout=log,
                                stderr=subprocess.STDOUT).returncode
    if status:
        sys.exit(f'raptor exited {status}; see {directory / "harness.log"}')
    report['results'] = str(extract_perfherder_data(directory))
    print(json.dumps(report))


if __name__ == '__main__':
    main()
