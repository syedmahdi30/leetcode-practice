#!/usr/bin/env python3
"""LeetCode practice CLI. Run `python tools/lc.py --help` for commands."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lclib.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
