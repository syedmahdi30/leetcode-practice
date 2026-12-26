"""--push regression tests against a temporary local bare remote (no network)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # lc_testutil also adds tools/

import contextlib
import io
import unittest
from pathlib import Path
from unittest import mock

from lc_testutil import FINISH_FLAGS, GitRootCase, git

from lclib import cli, gitops
from lclib.common import LcError

TARGET = "problems/0001-two-sum"


class PushTestCase(GitRootCase):
    def finish_push(self, *extra: str):
        return self.lc("finish", "1", *FINISH_FLAGS, "--push", *extra)

    def assert_nothing_happened(self, result, fragment: str, head: str, remote: str):
        self.assertEqual(result.code, 1, result)
        self.assertIn(fragment, result.err)
        self.assertEqual(self.meta()["status"], "in-progress")
        self.assertEqual(self.head(), head)
        self.assertEqual(self.remote_head(), remote)
        self.assertEqual(git(self.root, "status", "--porcelain", "--", f"{TARGET}/metadata.json"), "")

    def run_cli_at(self, root: Path, *args: str) -> int:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return cli.main(["--root", str(root), *args])


class HappyPathTests(PushTestCase):
    def test_commits_only_targets_and_preserves_unrelated_work(self):
        self.started_problem()
        with open(self.problem_dir() / "solution.py", "a", encoding="utf-8") as f:
            f.write("# tidy\n")
        (self.root / "scratch.txt").write_text("staged, unrelated\n", encoding="utf-8")
        git(self.root, "add", "scratch.txt")
        with open(self.root / ".gitignore", "a", encoding="utf-8") as f:
            f.write("*.log\n")
        (self.root / "untracked.txt").write_text("x\n", encoding="utf-8")
        (self.problem_dir() / "scratch.py").write_text("# not a problem file\n", encoding="utf-8")
        before = self.head()

        calls = []
        real_git = gitops.git

        def spy(root, *args, **kwargs):
            calls.append(args)
            return real_git(root, *args, **kwargs)

        with mock.patch.object(gitops, "git", side_effect=spy):
            result = self.finish_push()
        self.assertEqual(result.code, 0, result)

        self.assertEqual(git(self.root, "log", "-1", "--format=%s").strip(), "solve: 0001 Two Sum")
        self.assertEqual(git(self.root, "rev-parse", "HEAD^").strip(), before)
        self.assertEqual(self.committed_files(), ["README.md", f"{TARGET}/metadata.json", f"{TARGET}/solution.py"])
        self.assertEqual(self.remote_head(), self.head())
        # Unrelated work is exactly as it was.
        self.assertEqual(self.staged(), ["scratch.txt"])
        status = git(self.root, "status", "--porcelain")
        self.assertIn(" M .gitignore", status)
        self.assertIn("?? untracked.txt", status)
        self.assertIn(f"?? {TARGET}/scratch.py", status)
        self.assertIn("scratch.py", result.out)
        self.assertEqual(git(self.root, "status", "--porcelain", "--", f"{TARGET}/metadata.json",
                             f"{TARGET}/solution.py", "README.md"), "")
        # Never forced.
        pushes = [c for c in calls if c and c[0] == "push"]
        self.assertEqual(len(pushes), 1)
        self.assertFalse(any(a.startswith("-f") or a.startswith("--force") or a.startswith("+")
                             for a in pushes[0]), pushes)
        # A fresh clone of the remote passes the CI consistency check.
        self.assertEqual(self.run_cli_at(self.clone_remote(), "sync", "--check"), 0)

    def test_review_push(self):
        self.started_problem()
        self.assertEqual(self.finish_push().code, 0)
        result = self.lc("review", "1", "--result", "pass", "--confidence", "5", "--push", today="2026-12-21")
        self.assertEqual(result.code, 0, result)
        self.assertEqual(git(self.root, "log", "-1", "--format=%s").strip(), "review: 0001 Two Sum (pass)")
        self.assertEqual(self.committed_files(), ["README.md", f"{TARGET}/metadata.json"])
        self.assertEqual(self.remote_head(), self.head())

    def test_fully_staged_target_is_committed_and_index_left_clean(self):
        self.started_problem()
        with open(self.problem_dir() / "solution.py", "a", encoding="utf-8") as f:
            f.write("# staged\n")
        git(self.root, "add", f"{TARGET}/solution.py")
        self.assertEqual(self.finish_push().code, 0)
        self.assertIn(f"{TARGET}/solution.py", self.committed_files())
        self.assertEqual(git(self.root, "status", "--porcelain"), "")


class RemoteVerificationTests(PushTestCase):
    def test_missing_remote_branch_aborts(self):
        self.started_problem()
        git(self.remote, "update-ref", "-d", "refs/heads/main")
        head = self.head()
        result = self.finish_push()
        self.assertEqual(result.code, 1)
        self.assertIn("does not exist on remote 'origin'", result.err)
        self.assertEqual(self.meta()["status"], "in-progress")
        self.assertEqual(self.head(), head)

    def test_unpushed_commit_without_tracking_ref_aborts(self):
        self.started_problem()
        (self.root / "old.txt").write_text("old unrelated work\n", encoding="utf-8")
        self.commit_all("old unrelated commit")
        git(self.root, "update-ref", "-d", "refs/remotes/origin/main")  # no tracking ref to rely on
        remote, head = self.remote_head(), self.head()
        self.assert_nothing_happened(self.finish_push(), "commits that are not on origin", head, remote)

    def test_remote_ahead_aborts(self):
        self.started_problem()
        clone = self.clone_remote()
        (clone / "other.txt").write_text("from elsewhere\n", encoding="utf-8")
        git(clone, "add", "other.txt")
        git(clone, "commit", "-m", "elsewhere")
        git(clone, "push", "origin", "main")
        remote, head = self.remote_head(), self.head()
        self.assert_nothing_happened(self.finish_push(), f"expected {head[:10]}", head, remote)

    def test_unreachable_remote_aborts(self):
        self.started_problem()
        git(self.root, "remote", "set-url", "origin", str(self.tmp / "missing.git"))
        head = self.head()
        result = self.finish_push()
        self.assertEqual(result.code, 1)
        self.assertIn("could not read 'main' on remote 'origin'", result.err)
        self.assertEqual(self.head(), head)
        self.assertEqual(self.meta()["status"], "in-progress")

    def test_unknown_remote_and_detached_head(self):
        self.started_problem()
        (self.root / "lc.config.json").write_text('{"remote": "upstream"}', encoding="utf-8")
        self.assertIn("remote 'upstream' is not configured", self.finish_push().err)
        (self.root / "lc.config.json").unlink()
        git(self.root, "checkout", "-q", "--detach")
        self.assertIn("HEAD is detached", self.finish_push().err)

    def test_remote_moving_between_commit_and_push_is_not_pushed(self):
        self.started_problem()
        config = gitops.load_config(self.root)
        targets = [f"{TARGET}/solution.py"]
        ctx = gitops.preflight(self.root, config, targets, ["README.md"])
        clone = self.clone_remote()
        (clone / "race.txt").write_text("race\n", encoding="utf-8")
        git(clone, "add", "race.txt")
        git(clone, "commit", "-m", "race")
        git(clone, "push", "origin", "main")
        raced = self.remote_head()
        commit = gitops.commit_files(self.root, ctx, {f"{TARGET}/solution.py": b"# changed\n"}, "solve: test")
        with self.assertRaises(LcError) as caught:
            gitops.push(self.root, ctx, commit)
        self.assertIn("before pushing", str(caught.exception))
        self.assertIn("kept locally", str(caught.exception))
        self.assertEqual(self.remote_head(), raced)
        self.assertEqual(self.head(), commit)

    def test_commit_not_on_verified_base_is_not_pushed(self):
        self.started_problem()
        ctx = gitops.preflight(self.root, gitops.load_config(self.root), [], ["README.md"])
        first = gitops.commit_files(self.root, ctx, {f"{TARGET}/solution.py": b"# one\n"}, "one")
        (self.root / "extra.txt").write_text("x\n", encoding="utf-8")
        self.commit_all("extra")
        with self.assertRaises(LcError) as caught:
            gitops.push(self.root, ctx, self.head())
        self.assertIn("is not the verified base", str(caught.exception))
        self.assertEqual(self.remote_head(), ctx.head)
        self.assertNotEqual(first, None)

    def test_head_moving_after_preflight_aborts_commit(self):
        self.started_problem()
        ctx = gitops.preflight(self.root, gitops.load_config(self.root), [], ["README.md"])
        (self.root / "extra.txt").write_text("x\n", encoding="utf-8")
        self.commit_all("extra")
        with self.assertRaises(LcError):
            gitops.commit_files(self.root, ctx, {f"{TARGET}/solution.py": b"# x\n"}, "x")


class WorkingTreeProtectionTests(PushTestCase):
    def test_hand_written_readme_edits_stay_uncommitted(self):
        self.started_problem()
        readme = self.root / "README.md"
        readme.write_text(readme.read_text(encoding="utf-8").replace(
            "Hand-written intro.\n", "Hand-written intro.\nMy private draft line.\n"), encoding="utf-8")
        result = self.finish_push()
        self.assertEqual(result.code, 0, result)
        committed = git(self.root, "show", "HEAD:README.md")
        self.assertNotIn("My private draft line.", committed)
        self.assertIn("| Unique problems solved | 1 |", committed)
        working = readme.read_text(encoding="utf-8")
        self.assertIn("My private draft line.", working)
        self.assertIn("| Unique problems solved | 1 |", working)
        diff = [line for line in git(self.root, "diff", "--", "README.md").splitlines()
                if line[:1] in "+-" and not line.startswith(("+++", "---"))]
        self.assertEqual(diff, ["+My private draft line."])
        self.assertEqual(self.staged(), [])

    def test_staged_readme_aborts(self):
        self.started_problem()
        readme = self.root / "README.md"
        readme.write_text("# staged edit\n" + readme.read_text(encoding="utf-8"), encoding="utf-8")
        git(self.root, "add", "README.md")
        head, remote = self.head(), self.remote_head()
        self.assert_nothing_happened(self.finish_push(), "README.md has staged changes", head, remote)
        self.assertEqual(self.staged(), ["README.md"])

    def test_partially_staged_target_aborts_and_is_preserved(self):
        self.started_problem()
        path = self.problem_dir() / "solution.py"
        with open(path, "a", encoding="utf-8") as f:
            f.write("# part A (staged)\n")
        git(self.root, "add", f"{TARGET}/solution.py")
        with open(path, "a", encoding="utf-8") as f:
            f.write("# part B (unstaged)\n")
        head, remote = self.head(), self.remote_head()
        self.assert_nothing_happened(self.finish_push(), "partially staged", head, remote)
        staged = git(self.root, "show", f":{TARGET}/solution.py")
        self.assertIn("part A", staged)
        self.assertNotIn("part B", staged)
        self.assertIn("part B", path.read_text(encoding="utf-8"))

    def test_other_problem_metadata_changes_abort(self):
        self.started_problem()
        self.ok("new", "2", "add-two-numbers")
        self.commit_all("start 0002")
        git(self.root, "push", "origin", "main")
        other = self.problem_dir("0002-add-two-numbers") / "metadata.json"
        other.write_text(other.read_text(encoding="utf-8").replace('"Add Two Numbers"', '"Renamed"'),
                         encoding="utf-8")
        head, remote = self.head(), self.remote_head()
        result = self.finish_push()
        self.assert_nothing_happened(result, "problems/0002-add-two-numbers/metadata.json", head, remote)
        self.assertIn("leak into the README commit", result.err)
        git(self.root, "checkout", "--", "problems/0002-add-two-numbers/metadata.json")
        # An untracked new problem also changes the dashboard.
        self.ok("new", "3", "longest-substring-without-repeating-characters")
        git(self.root, "checkout", "--", "README.md")
        result = self.finish_push()
        self.assert_nothing_happened(result, "problems/0003-longest-substring", head, remote)


if __name__ == "__main__":
    unittest.main()
