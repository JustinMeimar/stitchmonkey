#!/usr/bin/env python3
"""The ICScripts of self-hosted builtins on Speedometer 3 against other scripts, and
the Baseline code cycles of self-hosted scripts. See common/icscripts.py."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'common'))
from icscripts import main

if __name__ == '__main__':
    main()
