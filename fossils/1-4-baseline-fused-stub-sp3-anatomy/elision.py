#!/usr/bin/env python3
"""The guards a compiler keeping facts on values could leave out of one
counted launch, at the tiers of common/elision.py up to stable-shapes."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from elision import TIERS, elision


def main():
    observation = json.load(sys.stdin)
    report = json.loads(observation['stdout'][-1])
    print(json.dumps(elision(report['stats'], TIERS)))


if __name__ == '__main__':
    main()
