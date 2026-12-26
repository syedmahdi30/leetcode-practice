"""Run one problem's unittest suite in its own interpreter.

Every problem has modules named `solution` and `test_solution`, so each runs in a
separate subprocess to keep them from shadowing each other.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Tuple

TIMEOUT_SECONDS = 300


def run_problem_tests(path: Path) -> Tuple[bool, str]:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    command = [sys.executable, "-m", "unittest", "discover", "-s", ".", "-t", ".", "-p", "test*.py"]
    try:
        proc = subprocess.run(
            command, cwd=str(path), capture_output=True, text=True, env=env, timeout=TIMEOUT_SECONDS
        )
    except subprocess.TimeoutExpired:
        return False, f"tests timed out after {TIMEOUT_SECONDS}s (infinite loop?)"
    output = (proc.stdout + proc.stderr).strip()
    if proc.returncode == 5 or re.search(r"^Ran 0 tests", output, re.MULTILINE):
        return False, output + "\nNo tests ran: add test methods to test_solution.py."
    return proc.returncode == 0, output
