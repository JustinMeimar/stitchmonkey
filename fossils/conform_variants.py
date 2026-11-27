#!/usr/bin/env python3
"""Names every record of the 1-x fossils after the configuration it ran with,
read from the flags in its output: "default" or "stitchmonkey", then "-no-ion"
and "-no-hints" for what it turned off, then the instrumentation mode of
anatomy records. Renames the record directory and rewrites the manifest's
variant; records already named so are left alone."""
import json
from pathlib import Path
import sys

FOSSILS = Path(__file__).resolve().parent
ION_OFF = ('--no-ion', 'javascript.options.ion=false')
HINTS_OFF = ('--disable-jithints', 'javascript.options.jithints=false')
MONO = ('--baseline-mono', 'JIT_OPTION_baselineMono=true')
MODES = ('counted', 'perf')


def variant(record, old):
    output = json.dumps(json.loads((record / 'results.json').read_text())['observations'])
    name = 'stitchmonkey' if any(flag in output for flag in MONO) else 'default'
    if any(flag in output for flag in ION_OFF):
        name += '-no-ion'
    if any(flag in output for flag in HINTS_OFF):
        name += '-no-hints'
    mode = next((mode for mode in MODES if old.endswith(f'-{mode}')), None)
    return f'{name}-{mode}' if mode else name


def main():
    dry_run = '--dry-run' in sys.argv
    for record in sorted(FOSSILS.glob('1-*/records/*')):
        manifest_path = record / 'manifest.json'
        manifest = json.loads(manifest_path.read_text())
        old = manifest['variant']
        new = variant(record, old)
        prefix = f"{'_'.join(record.name.split('_')[:3])}_"
        suffix = record.name[len(prefix) + len(old):]
        if not record.name.startswith(prefix + old) or not suffix.startswith('_'):
            sys.exit(f'{record}: name does not hold its variant {old}')
        target = record.with_name(prefix + new + suffix)
        if new == old and target == record:
            continue
        print(f'{record.parent.parent.name}: {record.name} -> {target.name}')
        if dry_run:
            continue
        if target.exists():
            sys.exit(f'{target} exists')
        manifest['variant'] = new
        manifest_path.write_text(json.dumps(manifest, indent=2) + '\n')
        record.rename(target)


if __name__ == '__main__':
    main()
