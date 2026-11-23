#!/usr/bin/env python3
"""Octane score and per-benchmark scores of one run. The runs are
instrumented, so the scores only compare runs of this fossil."""
import json
import sys
import math
from pathlib import Path


def score(log):
    lines = Path(log).read_text().splitlines()
    return int(lines[-1].rsplit(':', 1)[1])


def main():
    observation = json.load(sys.stdin)
    report = json.loads(observation['stdout'][-1])
    benchmarks = {name: score(log) for name, log in report['logs'].items()}
    metrics = {
        'score': math.exp(sum(map(math.log, benchmarks.values())) / len(benchmarks)),
        'benchmarks': benchmarks,
    }
    print(json.dumps(metrics))


if __name__ == '__main__':
    main()
