#!/usr/bin/env python3
"""Aggregate anatomy for the JetStream 3 browser workload."""
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from anatomy import anatomy


def jetstream3(filename):
    url = urlsplit(filename)
    if url.scheme in ('http', 'https') and url.hostname in ('127.0.0.1', 'localhost', '::1'):
        return 'jetstream3'
    return None


def main():
    observation = json.load(sys.stdin)
    report = json.loads(observation['stdout'][-1])
    print(json.dumps(anatomy(report['stats'], jetstream3, report['perf'])))


if __name__ == '__main__':
    main()
