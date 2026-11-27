#!/usr/bin/env python3
"""One counted launch of Octane on the release shell, or of Speedometer 3 or
JetStream 3 on the release browser, with monomorphic Baseline code, as
configured or with Ion and JIT hints off, every process writing its
JS_MONO_STATS events and JS_MONO_COUNTS counters."""
import argparse
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from workloads import OCTANE as OCTANE_BENCHMARKS

ROOT = Path(os.environ.get('FIREFOX_ROOT', '/home/justin/spidermonkey/firefox'))
SHELL = ROOT / 'build-shell-release/dist/bin/js'
OCTANE = ROOT / 'js/src/octane'
OBJDIR = ROOT / 'build-browser-release'
BROWSER = OBJDIR / 'dist/bin/firefox'
BENCHMARKS = {'octane': 'octane', 'sp3': 'speedometer3', 'js3': 'jetstream3'}
CONFIGS = {'stitchmonkey-counted': False, 'stitchmonkey-no-ion-no-hints-counted': True}
VARIANTS = {f'{short}-{config}': (benchmark, off)
            for short, benchmark in BENCHMARKS.items() for config, off in CONFIGS.items()}


def octane_command(off, directory):
    shell = [str(SHELL), '--baseline-mono',
             *(['--no-ion', '--disable-jithints'] if off else [])]
    script = '; '.join(
        f'{shlex.join([*shell, f"run-{b}.js"])} > {shlex.quote(str(directory / f"{b}.log"))} 2>&1 || exit 1'
        for b in OCTANE_BENCHMARKS)
    return ['sh', '-c', script], OCTANE


def raptor_command(benchmark, off, environment):
    prefs = ['javascript.options.ion=false', 'javascript.options.jithints=false'] if off else []
    return ['./mach', 'raptor', '-t', benchmark, '--app', 'firefox',
            '--binary', str(BROWSER), '--browser-cycles', '1', '--page-cycles', '1',
            *(arg for pref in prefs for arg in ('--setpref', pref)),
            *(arg for key, value in {'MOZ_HEADLESS': '1', **environment}.items()
              for arg in ('--setenv', f'{key}={value}'))], ROOT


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
    benchmark, off = VARIANTS[args.variant]
    directory = ROOT / 'artifacts/baseline-fused-stub-flow' / f'{time.time_ns()}-{args.variant}'
    stats = directory / 'stats'
    environment = {'JS_MONO_STATS': str(stats), 'JS_MONO_COUNTS': '1'}
    if benchmark == 'octane':
        command, cwd = octane_command(off, directory)
    else:
        # Content processes write their files only outside the sandbox.
        environment.update({'JIT_OPTION_baselineMono': 'true',
                            'MOZ_DISABLE_CONTENT_SANDBOX': '1'})
        command, cwd = raptor_command(benchmark, off, environment)
    report = {'directory': str(directory), 'stats': str(stats), 'benchmark': benchmark,
              'command': command, 'cwd': str(cwd), 'firefox': firefox_version()}
    if args.dry_run:
        print(json.dumps(report, indent=2))
        return
    stats.mkdir(parents=True)
    env = {key: value for key, value in os.environ.items()
           if not key.startswith('JIT_OPTION_') and not key.startswith('JS_MONO_')}
    if benchmark == 'octane':
        env.update(environment)
    else:
        env['MOZCONFIG'] = json.loads((OBJDIR / 'mozinfo.json').read_text())['mozconfig']
    with (directory / 'harness.log').open('w') as log:
        status = subprocess.run(command, cwd=cwd, env=env, stdout=log,
                                stderr=subprocess.STDOUT).returncode
    if status:
        sys.exit(f'{benchmark} exited {status}; see {directory}')
    print(json.dumps(report))


if __name__ == '__main__':
    main()
