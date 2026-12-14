#!/usr/bin/env python3
"""How the programs of outlined monomorphic regions split into keys, and how
many fewer there would be if programs left out what ties them to one site.

Programs are taken from the region events, one per link. The engine caches
a program per zone by its CacheIR, which holds the index of every local and
argument it loads or stores and an AssumeValueType op per type the frame
model knew. The keys counted are:

  engine          the CacheIR as the engine keys it.
  no-types        without AssumeValueType ops.
  slots           with local and argument indices renumbered by first use in
                  the program, as if the program read them from stub data.
  slots-no-types  both.

Per key: the sites (distinct regions of a compile) and links that had it,
the IC runs of those sites, and the code bytes of its programs, taking the
largest program of a key as its one copy. Keys are counted per process, which
is no smaller than the zone the engine caches in. Code bytes of all Baseline
compiles, of the monomorphic ones and of region sites are given to compare
against."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from mono_anatomy import processes, stub_ops
from outlined import read

CACHEIR_OPS = Path('/home/justin/spidermonkey/firefox/js/src/jit/CacheIROps.yaml')
SLOT_OPS = {'LoadBaselineLocal': 'L', 'StoreBaselineLocal': 'L', 'LoadBaselineArg': 'A',
            'StoreBaselineArg': 'A'}
CANONICAL = {
    'engine': (False, False),
    'no-types': (True, False),
    'slots': (False, True),
    'slots-no-types': (True, True),
}
SHARED_BINS = (1, 2, 5, 10, 100)


def cacheir_args():
    """{op name: [(arg name, arg type)]} from CacheIROps.yaml."""
    args = {}
    name = None
    in_args = False
    for line in CACHEIR_OPS.read_text().splitlines():
        if m := re.match(r'- name: (\w+)', line):
            name = m[1]
            args[name] = []
            in_args = False
        elif re.match(r'  args:', line):
            in_args = True
        elif in_args and (m := re.match(r'    (\w+): (\w+)', line)):
            args[name].append((m[1], m[2]))
        elif not line.startswith('    '):
            in_args = False
    return args


def index_offset(args):
    """The byte offset of the index argument of a slot op."""
    offset = 0
    for arg, kind in args:
        if arg == 'index':
            return offset
        offset += 4 if kind in ('Int32Imm', 'UInt32Imm') else 1
    raise ValueError('slot op without an index')


def canonical(tables, args, ops, drop_types, renumber):
    numbers = {}
    parts = []
    for op, raw in stub_ops(ops):
        name = tables.cacheops[op]
        if drop_types and name == 'AssumeValueType':
            continue
        if renumber and name in SLOT_OPS:
            at = index_offset(args[name])
            index = int.from_bytes(raw[at:at + 4], 'little')
            number = numbers.setdefault((SLOT_OPS[name], index), len(numbers))
            raw = raw[:at] + number.to_bytes(4, 'little') + raw[at + 4:]
        parts.append(f'{op}:{raw.hex()}')
    return '.'.join(parts)


def analyze_process(path, args, result):
    process = read(path)
    if process.tables is None:
        return
    runs = {}
    for compile_id, regions in process.regions.items():
        for region in regions:
            runs[(compile_id, region.start)] = region.ic_runs
    baseline = result['baseline-bytes']
    for c in process.compiles.values():
        baseline['compiles'] += c['bytes']
        if c['why'] == 'mono':
            baseline['mono-compiles'] += c['bytes']
    sites = {}
    for _, compile_id, pc, event in process.links:
        sites.setdefault((compile_id, pc), event['site'])
        result['engine-links']['compiled' if event['compiled'] else 'cached'] += 1
        if event['compiled']:
            result['engine-links']['compiled-bytes'] += event['bytes']
    baseline['region-sites'] += sum(sites.values())

    for name, (drop_types, renumber) in CANONICAL.items():
        keys = defaultdict(lambda: {'sites': set(), 'links': 0, 'bytes': 0})
        hits = Counter()
        for _, compile_id, pc, event in process.links:
            key = canonical(process.tables, args, event['ops'], drop_types, renumber)
            entry = keys[key]
            hits['links'] += 1
            hits['links-on-earlier-key'] += bool(entry['links'])
            entry['links'] += 1
            entry['sites'].add((compile_id, pc))
            entry['bytes'] = max(entry['bytes'], event['bytes'])
        row = result['keys'][name]
        row['keys'] += len(keys)
        row['links'] += hits['links']
        row['links-on-earlier-key'] += hits['links-on-earlier-key']
        row['code-bytes-one-copy-per-key'] += sum(e['bytes'] for e in keys.values())
        for entry in keys.values():
            n = len(entry['sites'])
            ic_runs = sum(runs.get(site, 0) for site in entry['sites'])
            row['sites'] += n
            row['ic-runs'] += ic_runs
            shared = max(b for b in SHARED_BINS if b <= n)
            row['ic-runs-by-sites-per-key'][str(shared)] += ic_runs
            row['keys-by-sites-per-key'][str(shared)] += 1


def main():
    observation = json.load(sys.stdin)
    report = json.loads(observation['stdout'][-1])
    args = cacheir_args()
    result = {
        'processes': 0,
        'baseline-bytes': Counter(),
        'engine-links': Counter(),
        'keys': {name: defaultdict(int, {'ic-runs-by-sites-per-key': Counter(),
                                         'keys-by-sites-per-key': Counter()})
                 for name in CANONICAL},
    }
    for _, path in processes(report['stats']):
        result['processes'] += 1
        analyze_process(path, args, result)
    print(json.dumps(result))


if __name__ == '__main__':
    main()
