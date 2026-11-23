#!/usr/bin/env python3
"""The anatomy of one run, in total and per Octane benchmark (see
common/anatomy.py for its shape)."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from anatomy import anatomy
from workloads import octane


def main():
    observation = json.load(sys.stdin)
    report = json.loads(observation['stdout'][-1])
    print(json.dumps(anatomy(report['stats'], octane, report['perf'])))


if __name__ == '__main__':
    main()
