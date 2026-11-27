#!/usr/bin/env python3
"""Names every record of the 1-x fossils after the configuration it ran with
(common/variant.py), keeping the suite a fossil running several suites puts
first, like 1-7's "octane-". Renames the record directory and rewrites the
manifest's variant; records already named so are left alone. The dashboard
reads what a record ran with from its output, so this only keeps names
truthful, and the same on every machine for `just pull`."""
import json
from pathlib import Path
import sys

FOSSILS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(FOSSILS / 'common'))
from variant import name, ran_with

SUITES = ('octane', 'sp3', 'js3')


def variant(record, old):
    observations = json.loads((record / 'results.json').read_text())['observations']
    suite = next((f'{suite}-' for suite in SUITES if old.startswith(f'{suite}-')), '')
    return suite + name(ran_with(observations, old))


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
