#!/usr/bin/env python3
"""JetStream 3 score and per-benchmark scores of one launch."""
import json
import sys


def jetstream3(results):
    with open(results) as f:
        suite = next(s for s in json.load(f)['suites'] if s['name'].startswith('jetstream3'))
    subtests = {t['name']: t['value'] for t in suite['subtests']}
    return {
        'score': subtests['score'],
        'benchmarks': {name.removesuffix('-Geometric'): value
                       for name, value in subtests.items() if name.endswith('-Geometric')},
    }


def main():
    observation = json.load(sys.stdin)
    report = json.loads(observation['stdout'][-1])
    print(json.dumps(jetstream3(report['results'])))


if __name__ == '__main__':
    main()
