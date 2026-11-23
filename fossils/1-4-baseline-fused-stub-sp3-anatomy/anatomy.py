#!/usr/bin/env python3
"""The anatomy of one launch, in total and per Speedometer 3 workload (see
common/anatomy.py for its shape). Perf counts are in perf launches only, and
counted launches' code bytes and compile times include their counters."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from anatomy import anatomy
from workloads import speedometer3


def main():
    observation = json.load(sys.stdin)
    report = json.loads(observation['stdout'][-1])
    print(json.dumps(anatomy(report['stats'], speedometer3, report.get('perf'))))


if __name__ == '__main__':
    main()
