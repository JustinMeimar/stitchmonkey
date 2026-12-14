#!/usr/bin/env python3
"""Speedometer 3 score, total and per-workload totals of one launch. Only
plain launches have scores to read; perf launches are instrumented."""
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
    if report.get('mode') == 'perf':
        print(json.dumps({}))
        return
    print(json.dumps(speedometer3(report['results'])))


if __name__ == '__main__':
    main()
