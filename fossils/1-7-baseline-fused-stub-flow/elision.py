#!/usr/bin/env python3
"""The guards a compiler keeping facts on values could leave out of one
counted launch, at every tier of common/elision.py and the hoist tier, in
total and per workload."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from elision import HOIST, TIERS, elision
from launch import GROUPS


def main():
    observation = json.load(sys.stdin)
    report = json.loads(observation['stdout'][-1])
    print(json.dumps(elision(report['stats'], [*TIERS, HOIST],
                             GROUPS.get(report['benchmark']))))


if __name__ == '__main__':
    main()
