"""Shared fixtures: temporary practice folders, in-process CLI runs, temp git repos."""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import List, Optional
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))

from lclib import cli  # noqa: E402

SOLUTION = '''class Solution:
    def twoSum(self, nums, target):
        seen = {}
        for i, n in enumerate(nums):
            if target - n in seen:
                return [seen[target - n], i]
            seen[n] = i
'''

TESTS = '''import unittest

from solution import Solution


class TestSolution(unittest.TestCase):
    def test_example(self):
        self.assertEqual(Solution().twoSum([2, 7, 11, 15], 9), [0, 1])
'''

FAILING_TESTS = TESTS.replace("[0, 1])", "[1, 0])")

FINISH_FLAGS = ["--minutes", "20", "--attempts", "1", "--assistance", "independent", "--confidence", "4",
                "--time", "O(n)", "--space", "O(n)", "--difficulty", "Easy", "--pattern", "arrays-hashing"]


class Result:
    def __init__(self, code: int, out: str, err: str):
        self.code, self.out, self.err = code, out, err

    def __repr__(self) -> str:
        return f"Result(code={self.code}, out={self.out!r}, err={self.err!r})"


class TempRootCase(unittest.TestCase):
    """Each test gets an empty practice folder and a fixed date."""

    today = "2026-12-20"

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="lc-test-"))
        self.root = self.tmp / "practice"
        self.root.mkdir()
        (self.root / "README.md").write_text("# Practice\n\nHand-written intro.\n", encoding="utf-8")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        patcher = mock.patch.dict(os.environ, {"LC_TODAY": self.today})
        patcher.start()
        self.addCleanup(patcher.stop)

    def lc(self, *args: str, stdin: str = "", today: Optional[str] = None) -> Result:
        out, err = io.StringIO(), io.StringIO()
        env = {"LC_TODAY": today} if today else {}
        with mock.patch.dict(os.environ, env), mock.patch("sys.stdin", io.StringIO(stdin)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["--root", str(self.root), *args])
        return Result(code, out.getvalue(), err.getvalue())

    def ok(self, *args: str, **kwargs) -> Result:
        result = self.lc(*args, **kwargs)
        self.assertEqual(result.code, 0, result)
        return result

    def problem_dir(self, name: str = "0001-two-sum") -> Path:
        return self.root / "problems" / name

    def meta(self, name: str = "0001-two-sum") -> dict:
        return json.loads((self.problem_dir(name) / "metadata.json").read_text(encoding="utf-8"))

    def write_meta(self, meta: dict, name: str = "0001-two-sum") -> None:
        (self.problem_dir(name) / "metadata.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    def solve(self, name: str = "0001-two-sum", tests: str = TESTS) -> None:
        (self.problem_dir(name) / "solution.py").write_text(SOLUTION, encoding="utf-8")
        (self.problem_dir(name) / "test_solution.py").write_text(tests, encoding="utf-8")

    def new_and_finish(self, pid: str = "1", slug: str = "two-sum", *extra: str, today: Optional[str] = None) -> None:
        self.ok("new", pid, slug, today=today)
        self.solve(f"{int(pid):04d}-{slug}")
        self.ok("finish", pid, *FINISH_FLAGS, *extra, today=today)


def git(cwd: Path, *args: str, check: bool = True) -> str:
    proc = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {proc.stderr}")
    return proc.stdout


class GitRootCase(TempRootCase):
    """A practice repo on branch main, pushed to a temporary local bare remote."""

    def setUp(self) -> None:
        if shutil.which("git") is None:
            self.skipTest("git not available")
        super().setUp()
        config = self.tmp / "gitconfig"
        config.write_text("", encoding="utf-8")
        env = {
            "GIT_CONFIG_GLOBAL": str(config),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.invalid",
        }
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.remote = self.tmp / "remote.git"
        git(self.tmp, "init", "--bare", "-b", "main", str(self.remote))
        git(self.root, "init", "-b", "main")
        (self.root / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
        self.ok("sync")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-m", "initial")
        git(self.root, "remote", "add", "origin", str(self.remote))
        git(self.root, "push", "-u", "origin", "main")

    def head(self, cwd: Optional[Path] = None) -> str:
        return git(cwd or self.root, "rev-parse", "HEAD").strip()

    def remote_head(self) -> str:
        return git(self.remote, "rev-parse", "refs/heads/main").strip()

    def committed_files(self, rev: str = "HEAD") -> List[str]:
        return sorted(git(self.root, "show", "--name-only", "--format=", rev).split())

    def staged(self) -> List[str]:
        return sorted(git(self.root, "diff", "--cached", "--name-only").split())

    def commit_all(self, message: str) -> None:
        git(self.root, "add", "-A")
        git(self.root, "commit", "-m", message)

    def started_problem(self) -> None:
        """Problem 1 scaffolded, solved and committed+pushed as in-progress."""
        self.ok("new", "1", "two-sum")
        self.solve()
        self.commit_all("start 0001")
        git(self.root, "push", "origin", "main")

    def clone_remote(self, name: str = "clone") -> Path:
        path = self.tmp / name
        git(self.tmp, "clone", "-q", str(self.remote), str(path))
        return path
