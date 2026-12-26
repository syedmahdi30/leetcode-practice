"""The git side of `--push`: preflight checks, an isolated commit, a verified push.

Safety rules:
  * never force push and never rewrite history;
  * the remote branch tip is read with `git ls-remote` (not a possibly stale
    tracking ref) and must equal HEAD before anything is committed, and must
    equal the new commit's parent right before pushing. A missing, unreadable
    or different tip aborts, so a push can only ever publish the one new commit;
  * the commit is built in a temporary index from explicit file contents, so
    the user's index and working tree are never committed by accident. Anything
    else that is staged or modified stays exactly as it was;
  * a target file whose staged version differs from both HEAD and the working
    tree (partial staging) aborts, as does README.md with staged changes;
  * the new commit's file list is checked against the allowed paths, and the
    branch is moved with a compare-and-swap `update-ref`.
Commits are made with `git commit-tree`, so git commit hooks do not run.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from .common import LcError
from .constants import CONFIG_FILE

DEFAULT_CONFIG = {"remote": "origin", "branch": None}


def load_config(root: Path) -> dict:
    path = root / CONFIG_FILE
    config = dict(DEFAULT_CONFIG)
    if not path.exists():
        return config
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise LcError(f"{CONFIG_FILE} is not valid JSON: {exc.msg} (line {exc.lineno})") from None
    if not isinstance(data, dict) or set(data) - set(DEFAULT_CONFIG):
        raise LcError(f"{CONFIG_FILE} may only contain the keys {sorted(DEFAULT_CONFIG)}")
    config.update(data)
    if not isinstance(config["remote"], str) or not config["remote"].strip():
        raise LcError(f"{CONFIG_FILE}: 'remote' must be a remote name such as \"origin\"")
    if config["branch"] is not None and (not isinstance(config["branch"], str) or not config["branch"]):
        raise LcError(f"{CONFIG_FILE}: 'branch' must be a branch name or null (null = current branch)")
    return config


def git(
    root: Path,
    *args: str,
    check: bool = True,
    env: Optional[Dict[str, str]] = None,
    stdin: Optional[bytes] = None,
) -> subprocess.CompletedProcess:
    """Run git in `root`. stdout/stderr are decoded as UTF-8 on every platform."""
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(root),
            input=stdin,
            capture_output=True,
            env=dict(os.environ, **env) if env else None,
        )
    except FileNotFoundError:
        raise LcError("git is not installed or not on PATH") from None
    proc.stdout = proc.stdout.decode("utf-8", "replace")
    proc.stderr = proc.stderr.decode("utf-8", "replace")
    if check and proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        raise LcError(f"`git {' '.join(args)}` failed:\n{detail}")
    return proc


def _names(output: str) -> List[str]:
    return [name for name in output.split("\0") if name]


# ------------------------------------------------------------------ remote checking

def remote_tip(root: Path, remote: str, branch: str) -> str:
    """The commit the remote branch points at, read live from the remote."""
    ref = f"refs/heads/{branch}"
    proc = git(root, "ls-remote", "--heads", remote, ref, check=False)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        raise LcError(f"could not read '{branch}' on remote '{remote}' (git ls-remote failed), so the push "
                      f"cannot be verified:\n{detail}")
    for line in proc.stdout.splitlines():
        sha, _, name = line.partition("\t")
        if name == ref:
            return sha
    raise LcError(
        f"branch '{branch}' does not exist on remote '{remote}'. --push only adds to an existing branch; "
        f"publish the branch once yourself (git push -u {remote} {branch}) and retry."
    )


def _is_ancestor(root: Path, older: str, newer: str) -> bool:
    return git(root, "merge-base", "--is-ancestor", older, newer, check=False).returncode == 0


def verify_remote_tip(root: Path, remote: str, branch: str, expected: str, stage: str) -> None:
    """Abort unless remote/branch points exactly at `expected`."""
    tip = remote_tip(root, remote, branch)
    if tip == expected:
        return
    known = git(root, "cat-file", "-e", f"{tip}^{{commit}}", check=False).returncode == 0
    if known and _is_ancestor(root, tip, expected):
        reason = (f"your local '{branch}' has commits that are not on {remote}. Push or drop them first "
                  f"(`git log --oneline {tip[:10]}..{expected[:10]}` lists them) so --push publishes only "
                  "this problem")
    elif known and _is_ancestor(root, expected, tip):
        reason = f"{remote} has newer commits; run `git pull --rebase {remote} {branch}` and retry"
    else:
        reason = f"the branches have diverged or {remote} has commits you have not fetched; run " \
                 f"`git fetch {remote}` and reconcile them first"
    raise LcError(f"{stage}: {remote}/{branch} is at {tip[:10]}, expected {expected[:10]}. {reason}.")


# ------------------------------------------------------------------- index checking

def _index_entry(root: Path, path: str, env: Optional[Dict[str, str]] = None) -> Optional[tuple]:
    out = git(root, "ls-files", "-s", "-z", "--", path, env=env).stdout
    entries = _names(out)
    if not entries:
        return None
    if len(entries) > 1:
        raise LcError(f"{path} has unresolved merge conflicts; resolve them first")
    meta, _, _ = entries[0].partition("\t")
    mode, sha, _stage = meta.split()
    return mode, sha


def _head_entry(root: Path, path: str) -> Optional[tuple]:
    out = git(root, "ls-tree", "-z", "HEAD", "--", path).stdout
    entries = _names(out)
    if not entries:
        return None
    meta, _, _ = entries[0].partition("\t")
    mode, _type, sha = meta.split()
    return mode, sha


def _worktree_sha(root: Path, path: str) -> Optional[str]:
    if not (root / path).is_file():
        return None
    return git(root, "hash-object", "--", path).stdout.strip()


def _staged_sha(entry: Optional[tuple]) -> Optional[str]:
    return entry[1] if entry else None


def check_staging(root: Path, paths: List[str], no_staged: List[str]) -> Dict[str, Optional[str]]:
    """Refuse partial staging. Returns {path: staged sha} for later comparison.

    `paths` may be fully staged (index == working tree) or unstaged (index ==
    HEAD). Paths in `no_staged` must have no staged changes at all.
    """
    snapshot: Dict[str, Optional[str]] = {}
    for path in paths + no_staged:
        staged = _staged_sha(_index_entry(root, path))
        head = _staged_sha(_head_entry(root, path))
        snapshot[path] = staged
        if staged == head:
            continue
        if path in no_staged:
            raise LcError(f"{path} has staged changes. Commit them or unstage them "
                          f"(`git restore --staged {path}`) before using --push.")
        if staged != _worktree_sha(root, path):
            raise LcError(
                f"{path} is partially staged (the staged version differs from both HEAD and the file). "
                f"Stage all of it (`git add {path}`) or unstage it (`git restore --staged {path}`), then retry."
            )
    return snapshot


# ------------------------------------------------------------------------ preflight

@dataclass
class PushContext:
    remote: str
    branch: str
    head: str
    staged: Dict[str, Optional[str]] = field(default_factory=dict)


def preflight(root: Path, config: dict, paths: List[str], no_staged: List[str]) -> PushContext:
    """Check that a commit + push can be made safely, before anything is written."""
    if git(root, "rev-parse", "--is-inside-work-tree", check=False).returncode != 0:
        raise LcError(f"{root} is not a git repository; --push needs one")
    top = Path(git(root, "rev-parse", "--show-toplevel").stdout.strip())
    if top.resolve() != root.resolve():
        raise LcError(f"--push expects the practice folder to be the repository root ({top})")
    proc = git(root, "symbolic-ref", "--quiet", "--short", "HEAD", check=False)
    if proc.returncode != 0:
        raise LcError("HEAD is detached; check out a branch (e.g. `git switch main`) before using --push")
    branch = proc.stdout.strip()
    if config.get("branch") and config["branch"] != branch:
        raise LcError(f"you are on '{branch}' but {CONFIG_FILE} says to push '{config['branch']}'; "
                      "switch branches or update the config")
    for state in ("MERGE_HEAD", "rebase-merge", "rebase-apply", "CHERRY_PICK_HEAD", "REVERT_HEAD"):
        marker = git(root, "rev-parse", "--git-path", state).stdout.strip()
        if (root / marker).exists():
            raise LcError(f"a git operation is in progress ({state}); finish or abort it first")
    remote = config["remote"]
    if remote not in git(root, "remote").stdout.split():
        raise LcError(f"git remote '{remote}' is not configured; add it with `git remote add {remote} <url>` "
                      f"or set \"remote\" in {CONFIG_FILE}")
    head_proc = git(root, "rev-parse", "--verify", "--quiet", "HEAD^{commit}", check=False)
    if head_proc.returncode != 0:
        raise LcError("the repository has no commits yet; make and push a first commit yourself")
    head = head_proc.stdout.strip()
    if git(root, "var", "GIT_COMMITTER_IDENT", check=False).returncode != 0:
        raise LcError('git does not know who you are; run `git config user.name "Your Name"` and '
                      '`git config user.email you@example.com`')
    staged = check_staging(root, paths, no_staged)
    verify_remote_tip(root, remote, branch, head, "before committing")
    return PushContext(remote, branch, head, staged)


# --------------------------------------------------------------------------- commit

def head_file(root: Path, rel_path: str, rev: str = "HEAD") -> Optional[str]:
    """Contents of a file at `rev`, or None if it is not committed."""
    try:
        proc = subprocess.run(["git", "show", f"{rev}:{rel_path}"], cwd=str(root), capture_output=True)
    except FileNotFoundError:
        raise LcError("git is not installed or not on PATH") from None
    return proc.stdout.decode("utf-8") if proc.returncode == 0 else None


def commit_files(root: Path, ctx: PushContext, files: Dict[str, bytes], message: str) -> Optional[str]:
    """Commit exactly `files` ({repo-relative POSIX path: content}) on top of ctx.head.

    Returns the new commit sha, or None if the contents match HEAD already.
    The user's index is only touched for these paths, and only where its
    entry was unchanged or fully staged, so no staged work is lost.
    """
    current = git(root, "rev-parse", "HEAD").stdout.strip()
    if current != ctx.head:
        raise LcError("HEAD moved while lc.py was running; nothing was committed")
    for path, staged in ctx.staged.items():
        if path in files and _staged_sha(_index_entry(root, path)) != staged:
            raise LcError(f"the staging of {path} changed while lc.py was running; nothing was committed")

    tmp = tempfile.mkdtemp(prefix="lc-index-")
    env = {"GIT_INDEX_FILE": os.path.join(tmp, "index")}
    try:
        git(root, "read-tree", ctx.head, env=env)
        blobs: Dict[str, tuple] = {}
        for path in sorted(files):
            sha = git(root, "hash-object", "-w", "--stdin", f"--path={path}", stdin=files[path]).stdout.strip()
            head = _head_entry(root, path)
            mode = head[0] if head else "100644"
            git(root, "update-index", "--add", "--cacheinfo", f"{mode},{sha},{path}", env=env)
            blobs[path] = (mode, sha)
        tree = git(root, "write-tree", env=env).stdout.strip()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    if tree == git(root, "rev-parse", f"{ctx.head}^{{tree}}").stdout.strip():
        return None
    commit = git(root, "commit-tree", tree, "-p", ctx.head, "-m", message).stdout.strip()
    changed = _names(git(root, "diff-tree", "--no-commit-id", "--name-only", "-r", "-z", ctx.head, commit).stdout)
    unexpected = sorted(set(changed) - set(files))
    if unexpected:
        raise LcError(f"safety check failed: the commit would contain {unexpected}; nothing was committed")
    # Compare-and-swap: only move the branch if it still points at ctx.head.
    git(root, "update-ref", "-m", f"lc.py: {message}", f"refs/heads/{ctx.branch}", commit, ctx.head)

    # Point the user's index at the committed blobs for these paths, but only
    # where the entry was unstaged (== old HEAD) or is the same full snapshot
    # recorded at preflight. Anything else the user staged is left alone.
    for path, (mode, sha) in blobs.items():
        staged = _staged_sha(_index_entry(root, path))
        if staged in (None, sha) or staged == ctx.staged.get(path):
            git(root, "update-index", "--add", "--cacheinfo", f"{mode},{sha},{path}")
    return commit


def dirty_paths(root: Path, pathspec: str) -> List[str]:
    """Paths under pathspec that differ from HEAD: modified, staged, deleted or untracked."""
    out = git(root, "status", "--porcelain", "-z", "--untracked-files=all", "--", pathspec).stdout
    paths: List[str] = []
    entries = _names(out)
    index = 0
    while index < len(entries):
        entry = entries[index]
        status, name = entry[:2], entry[3:]
        paths.append(name)
        if status[0] in "RC":  # the next entry is the original name
            index += 1
            if index < len(entries):
                paths.append(entries[index])
        index += 1
    return paths


def push(root: Path, ctx: PushContext, commit: str) -> None:
    """Push `commit` after re-checking that it sits directly on the remote tip."""
    parent = git(root, "rev-parse", f"{commit}^").stdout.strip()
    if parent != ctx.head:
        raise LcError(f"the new commit's parent {parent[:10]} is not the verified base {ctx.head[:10]}; not pushing")
    try:
        verify_remote_tip(root, ctx.remote, ctx.branch, parent, "before pushing")
    except LcError as exc:
        raise LcError(f"{exc}\nThe commit {commit[:10]} is kept locally and was not pushed.") from None
    proc = git(root, "push", ctx.remote, f"{commit}:refs/heads/{ctx.branch}", check=False)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        raise LcError(
            f"push to {ctx.remote}/{ctx.branch} failed; the commit is kept locally.\n{detail}\n"
            f"If the remote has new commits, run `git pull --rebase {ctx.remote} {ctx.branch}`, then "
            f"`git push {ctx.remote} {ctx.branch}`."
        )
