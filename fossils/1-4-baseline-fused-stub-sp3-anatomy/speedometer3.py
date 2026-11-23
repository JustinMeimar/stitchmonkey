#!/usr/bin/env python3
"""Speedometer 3 score, total and per-workload totals of one launch. The
launches are instrumented, so the scores only compare launches of one mode."""
import json
import sys


def speedometer3(results):
    with open(results) as f:
        suite = next(s for s in json.load(f)['suites'] if s['name'] == 'speedometer3')
    subtests = {t['name']: t['value'] for t in suite['subtests']}
    return {
        'score': subtests['score'],
        'total_ms': subtests['total'],
        'workloads_ms': {name.removesuffix('/total'): value
                         for name, value in subtests.items() if name.endswith('/total')},
    }


def main():
    observation = json.load(sys.stdin)
    report = json.loads(observation['stdout'][-1])
    print(json.dumps(speedometer3(report['results'])))


if __name__ == '__main__':
    main()
