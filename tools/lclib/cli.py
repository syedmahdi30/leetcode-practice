"""Command-line interface: argument parsing, prompts and the commands."""
from __future__ import annotations

import argparse
import datetime as dt
import random
import sys
from pathlib import Path
from typing import Callable, List, Optional, Sequence, TypeVar

from . import dashboard, gitops, model, schedule, templates
from .common import LcError, parse_date, today, write_text
from .constants import (
    ASSISTANCE,
    CONFIDENCE_MAX,
    CONFIDENCE_MIN,
    DIFFICULTIES,
    METADATA_FILE,
    NOTES_FILE,
    PATTERNS,
    PATTERNS_DIR,
    PROBLEM_FILES,
    PROBLEMS_DIR,
    README,
    REVIEW_INTERVALS,
    REVIEW_RESULTS,
    SCAFFOLD_MARKER,
    SOLUTION_FILE,
    TEST_FILE,
)
from .runner import run_problem_tests

DEFAULT_ROOT = Path(__file__).resolve().parents[2]
T = TypeVar("T")


# ---------------------------------------------------------------------------- parsing
# Each parser turns user text into a value or raises LcError with a hint.

def choice_parser(options: Sequence[str]) -> Callable[[str], str]:
    def parse(text: str) -> str:
        value = text.strip().lower()
        matches = [o for o in options if o.lower() == value] or [
            o for o in options if value and o.lower().startswith(value)
        ]
        if len(matches) != 1:
            raise LcError(f"expected one of {', '.join(options)}, got {text!r}")
        return matches[0]

    return parse


def int_parser(low: int, high: Optional[int] = None) -> Callable[[str], int]:
    def parse(text: str) -> int:
        try:
            value = int(str(text).strip())
        except ValueError:
            raise LcError(f"expected a whole number, got {text!r}") from None
        if value < low or (high is not None and value > high):
            limit = f"{low}-{high}" if high is not None else f">= {low}"
            raise LcError(f"expected a number {limit}, got {value}")
        return value

    return parse


def date_parser(text: str) -> dt.date:
    try:
        return parse_date(str(text).strip())
    except ValueError as exc:
        raise LcError(str(exc)) from None


def patterns_parser(text: str) -> List[str]:
    result: List[str] = []
    for part in str(text).split(","):
        if part.strip():
            slug = model.normalize_pattern(part)
            if slug not in result:
                result.append(slug)
    if not result:
        raise LcError(f"give at least one pattern, comma-separated; choose from: {', '.join(PATTERNS)}")
    return result


def tags_parser(text: str) -> List[str]:
    tags: List[str] = []
    for part in str(text).split(","):
        tag = part.strip()
        if tag and tag not in tags:
            tags.append(tag)
    return tags


def text_parser(text: str) -> str:
    value = str(text).strip()
    if not value:
        raise LcError("a value is required")
    return value


def optional_minutes(text: str) -> Optional[int]:
    return int_parser(1)(text) if str(text).strip() else None


def resolve(
    name: str,
    given: Optional[str],
    parse: Callable[[str], T],
    default: Optional[str] = None,
    hint: str = "",
    flag: Optional[str] = None,
) -> T:
    """Use a command-line value if given, otherwise prompt (re-asking on bad input)."""
    flag = flag or "--" + name.replace("_", "-")
    if given is not None:
        try:
            return parse(given)
        except LcError as exc:
            raise LcError(f"{flag}: {exc}") from None
    label = name.replace("_", " ")
    prompt = f"{label}{f' ({hint})' if hint else ''}{f' [{default}]' if default else ''}: "
    while True:
        try:
            raw = input(prompt)
        except EOFError:
            if default is not None:  # non-interactive: accept the shown default
                print(default)
                raw = default
                return parse(raw)
            raise LcError(
                f"no answer for '{label}'. Run the command in a terminal, or pass {flag}."
            ) from None
        if not raw.strip() and default is not None:
            raw = default
        try:
            return parse(raw)
        except LcError as exc:
            print(f"  invalid: {exc}")


def confirm(question: str, assume_yes: bool) -> bool:
    if assume_yes:
        return True
    try:
        return input(f"{question} [y/N]: ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


# ---------------------------------------------------------------------------- helpers

def load_all(root: Path, quiet: bool = False) -> List[model.Problem]:
    problems, errors = model.discover(root)
    if errors and not quiet:
        print(f"warning: {len(errors)} metadata problem(s) were skipped; run `python tools/lc.py sync`:",
              file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
    return problems


def refresh_readme(root: Path) -> None:
    if dashboard.update_readme(root, load_all(root), today()):
        print(f"Updated {README}.")


def run_tests_or_fail(problem: model.Problem) -> None:
    print(f"Running tests for {problem.label} ...")
    ok, output = run_problem_tests(problem.path)
    print(output)
    if not ok:
        raise LcError(f"tests failed for {problem.label}; fix them (python tools/lc.py test {problem.id})")


def has_marker(path: Path) -> bool:
    return path.exists() and SCAFFOLD_MARKER in path.read_text(encoding="utf-8")


def rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def target_paths(root: Path, problem: model.Problem) -> List[str]:
    return [rel(root, problem.path / name) for name in PROBLEM_FILES]


def push_preflight(root: Path, problem: model.Problem) -> gitops.PushContext:
    """All --push checks, run before anything is written."""
    config = gitops.load_config(root)
    targets = target_paths(root, problem)
    ctx = gitops.preflight(root, config, targets, [README])
    # The README dashboard is built from every problem's metadata. If another
    # problem's metadata differs from HEAD, the committed README would describe
    # work that is not in the commit, so refuse rather than leak it.
    others = sorted(
        path for path in gitops.dirty_paths(root, PROBLEMS_DIR)
        if path.endswith("/" + METADATA_FILE) and path not in targets
    )
    if others:
        raise LcError(
            "other problems have uncommitted metadata changes, which would leak into the README commit:\n  "
            + "\n  ".join(others)
            + "\nCommit or stash them first (or run without --push). Nothing was changed."
        )
    return ctx


def commit_and_push(root: Path, problem: model.Problem, message: str, ctx: gitops.PushContext) -> None:
    """Commit only this problem's files and the regenerated dashboard, then push.

    The committed README is the README at HEAD with only its dashboard section
    replaced, so hand-written README edits stay uncommitted in the working tree.
    """
    files = {}
    for path in target_paths(root, problem):
        if (root / path).is_file():
            files[path] = (root / path).read_bytes()
    readme_text = dashboard.render_readme(gitops.head_file(root, README), load_all(root, quiet=True), today())
    files[README] = readme_text.encode("utf-8")
    if dashboard.read_readme(root) != readme_text:
        print(f"note: your other edits to {README} are kept in the working tree and not committed.")
    extra = sorted(
        set(gitops.dirty_paths(root, rel(root, problem.path))) - set(files)
    )
    if extra:
        print(f"note: only {', '.join(PROBLEM_FILES)} are committed; not committing: {', '.join(extra)}")
    commit = gitops.commit_files(root, ctx, files, message)
    if commit is None:
        print("Nothing new to commit, so nothing was pushed.")
        return
    print(f"Committed {commit[:10]}: {message}")
    gitops.push(root, ctx, commit)
    print(f"Pushed {ctx.branch} to {ctx.remote}.")


def print_table(headers: List[str], rows: List[List[object]]) -> None:
    cells = [[str(c) for c in row] for row in rows]
    widths = [max([len(h)] + [len(r[i]) for r in cells]) for i, h in enumerate(headers)]
    print("  ".join(h.ljust(w) for h, w in zip(headers, widths)).rstrip())
    print("  ".join("-" * w for w in widths))
    for row in cells:
        print("  ".join(c.ljust(w) for c, w in zip(row, widths)).rstrip())


# --------------------------------------------------------------------------- commands

def cmd_new(args: argparse.Namespace) -> int:
    root: Path = args.root
    pid = model.parse_id(args.id)
    slug = model.normalize_slug(args.slug)
    existing = model.find_problem_dir(root, pid)
    if existing is not None:
        raise LcError(f"problem {pid} already exists at {rel(root, existing)}; nothing was changed")
    for path in model.problem_dirs(root):
        match = model.DIR_RE.match(path.name)
        if match and match.group(2) == slug:
            raise LcError(f"slug '{slug}' is already used by {rel(root, path)}; check the problem id")
    title = text_parser(args.title) if args.title is not None else model.default_title(slug)
    difficulty = choice_parser(DIFFICULTIES)(args.difficulty) if args.difficulty else None
    patterns = patterns_parser(",".join(args.pattern)) if args.pattern else []
    tags = tags_parser(",".join(args.tag)) if args.tag else []
    meta = model.new_metadata(pid, slug, title, today(), difficulty, patterns, tags)

    path = model.problems_root(root) / model.dir_name(pid, slug)
    label = f"{model.format_id(pid)}. {title}"
    files = {
        SOLUTION_FILE: templates.solution(label, meta["url"]),
        TEST_FILE: templates.tests(label),
        NOTES_FILE: templates.notes(label, title, meta["url"]),
        METADATA_FILE: model.dump_metadata(meta),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.mkdir()  # fails if it exists: never reuse a folder
    written: List[Path] = []
    try:
        for name, text in files.items():
            write_text(path / name, text, exclusive=True)
            written.append(path / name)
    except BaseException:
        for file in written:
            file.unlink()
        path.rmdir()
        raise
    print(f"Created {rel(root, path)}/")
    for name in files:
        print(f"  {name}")
    print(f"Problem: {meta['url']}")
    refresh_readme(root)
    print(f"Next: write tests and your solution, then `python tools/lc.py finish {pid}`.")
    return 0


def cmd_test(args: argparse.Namespace) -> int:
    root: Path = args.root
    if args.id is not None:
        problem = model.load_problem(root, model.parse_id(args.id))
        targets = [problem]
    else:
        targets = [p for p in load_all(root) if p.completed]
        if not targets:
            print("No completed problems to test.")
            return 0
    failures = []
    for problem in targets:
        ok, output = run_problem_tests(problem.path)
        if args.id is not None or not ok:
            print(output)
        print(f"{'PASS' if ok else 'FAIL'}  {problem.label}")
        if not ok:
            failures.append(problem.label)
    if failures:
        print(f"{len(failures)} of {len(targets)} problem(s) failed: {', '.join(failures)}", file=sys.stderr)
        return 1
    if len(targets) > 1:
        print(f"All {len(targets)} problems passed.")
    return 0


def cmd_finish(args: argparse.Namespace) -> int:
    root: Path = args.root
    problem = model.load_problem(root, model.parse_id(args.id))
    meta = problem.meta
    if problem.completed and not args.amend:
        raise LcError(
            f"{problem.label} was already completed on {meta['completed']}. Use `review {problem.id}` "
            f"to log a re-solve, or `finish {problem.id} --amend` to correct its details."
        )
    if args.amend and not problem.completed:
        raise LcError(f"{problem.label} is not completed yet; run `finish {problem.id}` without --amend")
    if args.push and args.skip_tests:
        raise LcError("--push always runs the tests; drop --skip-tests")

    ctx = push_preflight(root, problem) if args.push else None

    if has_marker(problem.path / SOLUTION_FILE):
        raise LcError(f"{rel(root, problem.path / SOLUTION_FILE)} still has the scaffold placeholder; "
                      f"write your solution and delete the '{SCAFFOLD_MARKER}' comment")
    if not args.skip_tests:
        if has_marker(problem.path / TEST_FILE):
            raise LcError(f"{rel(root, problem.path / TEST_FILE)} still has the scaffold placeholder; "
                          f"write real tests and delete the '{SCAFFOLD_MARKER}' comment")
        run_tests_or_fail(problem)
    if has_marker(problem.path / NOTES_FILE):
        print(f"reminder: {rel(root, problem.path / NOTES_FILE)} still has the template marker; "
              "fill in your notes while the problem is fresh.")

    print(f"\nRecording {problem.label}. Press Enter to keep the value in [brackets].")
    previous_completed = meta["completed"]
    meta["title"] = resolve("title", args.title, text_parser, meta["title"])
    meta["difficulty"] = resolve("difficulty", args.difficulty, choice_parser(DIFFICULTIES),
                                 meta["difficulty"], "/".join(DIFFICULTIES))
    meta["patterns"] = resolve("patterns", ",".join(args.pattern) if args.pattern else None, patterns_parser,
                               ", ".join(meta["patterns"]) or None, "comma-separated; e.g. two-pointers, dp",
                               flag="--pattern")
    meta["tags"] = resolve("tags", ",".join(args.tag) if args.tag else None, tags_parser,
                           ", ".join(meta["tags"]) or "", "optional, comma-separated", flag="--tag")
    meta["completed"] = resolve("completed", args.completed, date_parser,
                                meta["completed"] or today().isoformat(), "YYYY-MM-DD").isoformat()
    meta["minutes"] = resolve("minutes", args.minutes, int_parser(1),
                              str(meta["minutes"]) if meta["minutes"] else None, "total time spent")
    meta["attempts"] = resolve("attempts", args.attempts, int_parser(1),
                               str(meta["attempts"] or 1), "submissions until accepted")
    meta["assistance"] = resolve("assistance", args.assistance, choice_parser(ASSISTANCE),
                                 meta["assistance"], "/".join(ASSISTANCE))
    meta["confidence"] = resolve("confidence", args.confidence, int_parser(CONFIDENCE_MIN, CONFIDENCE_MAX),
                                 str(meta["confidence"]) if meta["confidence"] else None,
                                 f"{CONFIDENCE_MIN}=shaky .. {CONFIDENCE_MAX}=could teach it")
    meta["time_complexity"] = resolve("time_complexity", args.time, text_parser,
                                      meta["time_complexity"] or None, "e.g. O(n)", flag="--time")
    meta["space_complexity"] = resolve("space_complexity", args.space, text_parser,
                                       meta["space_complexity"] or None, "e.g. O(1)", flag="--space")
    meta["status"] = "completed"
    if not args.amend or (meta["completed"] != previous_completed and not meta["reviews"]):
        stage, due = schedule.schedule_after_solve(parse_date(meta["completed"]))
        meta["review_stage"], meta["next_review"], meta["reviews"] = stage, due.isoformat(), []

    errors = model.validate_metadata(meta, problem.id, problem.slug)
    if errors:
        raise LcError("not saved; the details are inconsistent:\n  - " + "\n  - ".join(errors))
    model.save_metadata(problem.path / METADATA_FILE, meta)
    print(f"Saved {rel(root, problem.path / METADATA_FILE)}. First review: {meta['next_review']}.")
    refresh_readme(root)

    if ctx is not None:
        verb = "update" if args.amend else "solve"
        commit_and_push(root, problem, f"{verb}: {model.format_id(problem.id)} {meta['title']}", ctx)
    return 0


def cmd_review(args: argparse.Namespace) -> int:
    root: Path = args.root
    if args.id is None:
        return show_due(root, args.upcoming)
    problem = model.load_problem(root, model.parse_id(args.id))
    meta = problem.meta
    if not problem.completed:
        raise LcError(f"{problem.label} is not completed yet; run `finish {problem.id}` first")
    when = today()
    last = parse_date(meta["reviews"][-1]["date"]) if meta["reviews"] else parse_date(meta["completed"])
    if when < last:
        raise LcError(f"today ({when}) is before the last recorded activity ({last}); check LC_TODAY")
    if any(r["date"] == when.isoformat() for r in meta["reviews"]) and not args.yes:
        if not confirm(f"A review of {problem.label} is already recorded today. Record another?", False):
            print("Nothing recorded.")
            return 0

    ctx = push_preflight(root, problem) if args.push else None

    if parse_date(meta["next_review"]) > when:
        print(f"note: {problem.label} is not due until {meta['next_review']}; recording an early review.")
    print(f"\nReviewing {problem.label}: {meta['url']}")
    print("A pass means you solved it correctly without hints or looking at a solution.")
    result = resolve("result", args.result, choice_parser(REVIEW_RESULTS), None, "pass/fail")
    if result == "pass":
        assistance = "independent"
        if args.assistance and choice_parser(ASSISTANCE)(args.assistance) != "independent":
            raise LcError("a pass must be independent; record a review with hints or a solution as 'fail'")
    else:
        assistance = resolve("assistance", args.assistance, choice_parser(ASSISTANCE), None, "/".join(ASSISTANCE))
    confidence = resolve("confidence", args.confidence, int_parser(CONFIDENCE_MIN, CONFIDENCE_MAX), None,
                         f"{CONFIDENCE_MIN}-{CONFIDENCE_MAX}")
    minutes = resolve("minutes", args.minutes, optional_minutes, "", "optional")

    if args.push:
        run_tests_or_fail(problem)
    schedule.record_review(meta, when, result, assistance, confidence, minutes)
    errors = model.validate_metadata(meta, problem.id, problem.slug)
    if errors:
        raise LcError("not saved; the review is inconsistent:\n  - " + "\n  - ".join(errors))
    model.save_metadata(problem.path / METADATA_FILE, meta)
    interval = REVIEW_INTERVALS[meta["review_stage"]]
    print(f"Recorded a {result}. Next review in {interval} day(s): {meta['next_review']}.")
    refresh_readme(root)
    if ctx is not None:
        commit_and_push(root, problem, f"review: {model.format_id(problem.id)} {meta['title']} ({result})", ctx)
    return 0


def show_due(root: Path, upcoming_days: int) -> int:
    problems = load_all(root)
    now = today()
    items = schedule.due_items(problems, now)
    if items:
        print(f"{len(items)} review(s) due on {now} (highest priority first):\n")
        rows = []
        for item in items:
            assistance, confidence = schedule.latest_signal(item.problem.meta)
            rows.append([model.format_id(item.problem.id), item.problem.title, item.problem.meta["difficulty"],
                         item.overdue_days, assistance, confidence, item.score])
        print_table(["ID", "Title", "Difficulty", "Overdue", "Last help", "Conf", "Priority"], rows)
        print("\nRecord one with `python tools/lc.py review <id>`.")
    else:
        print(f"Nothing due on {now}.")
    later = schedule.upcoming(problems, now, upcoming_days)
    if later:
        print(f"\nComing up in the next {upcoming_days} day(s):")
        for p in later:
            print(f"  {p.meta['next_review']}  {p.label}")
    return 0


def cmd_stats(args: argparse.Namespace) -> int:
    problems = load_all(args.root)
    stats = dashboard.summary(problems)
    solved = stats["solved"]
    now = today()
    due = schedule.due_items(problems, now)
    by_diff = stats["by_difficulty"]
    helped = stats["assistance"]
    print(f"Unique problems solved: {solved}   (in progress: {stats['in_progress']})")
    print("By difficulty:          " + ", ".join(f"{d} {by_diff[d]}" for d in DIFFICULTIES))
    print(f"Independent / hints / solution: {helped['independent']} / {helped['hints']} / {helped['solution']}")
    print(f"Time on first solves:   {stats['minutes']} min")
    print(f"Review sessions:        {stats['reviews']} ({stats['review_passes']} passed)")
    print(f"Due today:              {len(due)} ({sum(i.overdue_days > 0 for i in due)} overdue)")
    rows = [r for r in dashboard.pattern_rows(problems) if r["solved"]]
    if rows:
        print("\nBy pattern:")
        print_table(["Pattern", "Solved", "Independent"], [[r["title"], r["solved"], r["independent"]] for r in rows])
    return 0


def filter_problems(problems: List[model.Problem], args: argparse.Namespace) -> List[model.Problem]:
    result = problems
    if getattr(args, "difficulty", None):
        level = choice_parser(DIFFICULTIES)(args.difficulty)
        result = [p for p in result if p.meta["difficulty"] == level]
    if getattr(args, "pattern", None):
        slug = model.normalize_pattern(args.pattern)
        result = [p for p in result if slug in p.meta["patterns"]]
    status = getattr(args, "status", None)
    if status == "due":
        due_ids = {i.problem.id for i in schedule.due_items(result, today())}
        result = [p for p in result if p.id in due_ids]
    elif status:
        result = [p for p in result if p.meta["status"] == status]
    return result


def cmd_list(args: argparse.Namespace) -> int:
    problems = filter_problems(load_all(args.root), args)
    if not problems:
        print("No problems match.")
        return 0
    print_table(
        ["ID", "Title", "Difficulty", "Status", "Patterns", "Next review"],
        [[model.format_id(p.id), p.title, p.meta["difficulty"] or "-", p.meta["status"],
          ", ".join(p.meta["patterns"]) or "-", p.meta["next_review"] or "-"] for p in problems],
    )
    print(f"\n{len(problems)} problem(s).")
    return 0


def cmd_random(args: argparse.Namespace) -> int:
    root: Path = args.root
    pool = [p for p in filter_problems(load_all(root), args) if p.completed]
    if not pool:
        print("No completed problems match; finish some first or loosen the filters.")
        return 1
    pick = random.Random(args.seed).choice(pool)
    print(f"{pick.label} ({pick.meta['difficulty']}; {', '.join(pick.meta['patterns'])})")
    print(f"  Problem:  {pick.meta['url']}")
    print(f"  Solution: {rel(root, pick.path / SOLUTION_FILE)}")
    print(f"After re-solving, log it with `python tools/lc.py review {pick.id}`.")
    return 0


def cmd_sync(args: argparse.Namespace) -> int:
    """Validate everything, add missing scaffold files (never overwriting), refresh README."""
    root: Path = args.root
    actions: List[str] = []
    for slug, title in PATTERNS.items():
        path = root / PATTERNS_DIR / f"{slug}.md"
        if not path.exists():
            actions.append(f"create {PATTERNS_DIR}/{slug}.md")
            if not args.check:
                path.parent.mkdir(parents=True, exist_ok=True)
                write_text(path, templates.pattern_note(title), exclusive=True)
    for path in model.problem_dirs(root):
        match = model.DIR_RE.match(path.name)
        if not match:
            continue
        pid, slug = int(match.group(1)), match.group(2)
        meta_path = path / METADATA_FILE
        if meta_path.exists():
            try:
                meta = model.load_metadata(meta_path)
                title = meta.get("title") or model.default_title(slug)
                url = meta.get("url") or model.problem_url(slug)
            except LcError:
                continue  # reported by discover() below
        else:
            meta = model.new_metadata(pid, slug, model.default_title(slug), today())
            title, url = meta["title"], meta["url"]
        label = f"{model.format_id(pid)}. {title}"
        missing = {
            METADATA_FILE: model.dump_metadata(meta),
            SOLUTION_FILE: templates.solution(label, url),
            TEST_FILE: templates.tests(label),
            NOTES_FILE: templates.notes(label, title, url),
        }
        for name, text in missing.items():
            if not (path / name).exists():
                actions.append(f"create {rel(root, path / name)}")
                if not args.check:
                    write_text(path / name, text, exclusive=True)

    problems, errors = model.discover(root)
    # --check compares at the README's recorded as-of date, so an older snapshot is
    # not drift; a normal sync refreshes the snapshot to today.
    readme_ok = dashboard.readme_is_current(root, problems)
    if not args.check:
        readme_ok = readme_ok and dashboard.recorded_as_of(dashboard.read_readme(root)) == today()
    if args.check:
        for action in actions:
            print(f"missing: {action}")
        if not readme_ok:
            print(f"{README} is out of date; run `python tools/lc.py sync` and commit it.")
    else:
        for action in actions:
            print(action.capitalize())
        if not readme_ok:
            dashboard.update_readme(root, problems, today())
            print(f"Updated {README}.")
    for error in errors:
        print(f"error: {error}", file=sys.stderr)
    print(f"{len(problems)} valid problem(s), {len(errors)} error(s).")
    if errors or (args.check and (actions or not readme_ok)):
        return 1
    return 0


# ----------------------------------------------------------------------------- parser

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lc.py",
        description="LeetCode practice tracker: scaffold, test, finish, review and report.",
        epilog="Dates use your local calendar; set LC_TODAY=YYYY-MM-DD to override.",
    )
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT, help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="command", metavar="<command>")
    sub.required = True

    def add_fields(p: argparse.ArgumentParser) -> None:
        p.add_argument("--title", help="problem title (default: from the slug)")
        p.add_argument("--difficulty", help="/".join(DIFFICULTIES))
        p.add_argument("--pattern", action="append", help="pattern (repeat or comma-separate)")
        p.add_argument("--tag", action="append", help="free-form tag (repeat or comma-separate)")

    p = sub.add_parser("new", help="scaffold problems/<id>-<slug>/ (never overwrites)")
    p.add_argument("id", help="LeetCode problem number")
    p.add_argument("slug", help="slug or URL, e.g. two-sum")
    add_fields(p)
    p.set_defaults(func=cmd_new)

    p = sub.add_parser("test", help="run one problem's tests, or all completed problems' tests")
    p.add_argument("id", nargs="?", help="problem number (omit to test every completed problem)")
    p.set_defaults(func=cmd_test)

    p = sub.add_parser("finish", help="run tests, record the solve, schedule reviews, refresh README")
    p.add_argument("id")
    add_fields(p)
    p.add_argument("--completed", help="completion date YYYY-MM-DD (default: today)")
    p.add_argument("--minutes", help="total minutes spent")
    p.add_argument("--attempts", help="submissions until accepted")
    p.add_argument("--assistance", help="/".join(ASSISTANCE))
    p.add_argument("--confidence", help=f"{CONFIDENCE_MIN}-{CONFIDENCE_MAX}")
    p.add_argument("--time", help="time complexity, e.g. O(n)")
    p.add_argument("--space", help="space complexity, e.g. O(1)")
    p.add_argument("--amend", action="store_true", help="correct the details of a completed problem")
    p.add_argument("--skip-tests", action="store_true", help="do not run tests (not allowed with --push)")
    p.add_argument("--push", action="store_true",
                   help="then commit only this problem's files + README.md and push to the configured remote")
    p.set_defaults(func=cmd_finish)

    p = sub.add_parser("review", help="list due reviews, or record a review of <id>")
    p.add_argument("id", nargs="?")
    p.add_argument("--result", help="pass/fail")
    p.add_argument("--assistance", help="/".join(ASSISTANCE))
    p.add_argument("--confidence", help=f"{CONFIDENCE_MIN}-{CONFIDENCE_MAX}")
    p.add_argument("--minutes", help="minutes spent (optional)")
    p.add_argument("--upcoming", type=int, default=7, metavar="DAYS",
                   help="also list reviews due within DAYS days (default 7)")
    p.add_argument("--yes", action="store_true", help="do not ask before recording a second review today")
    p.add_argument("--push", action="store_true", help="then run tests, commit this problem + README.md and push")
    p.set_defaults(func=cmd_review)

    p = sub.add_parser("stats", help="print progress numbers")
    p.set_defaults(func=cmd_stats)

    p = sub.add_parser("random", help="pick a random completed problem to re-solve")
    p.add_argument("--difficulty")
    p.add_argument("--pattern")
    p.add_argument("--seed", type=int, help="make the pick repeatable")
    p.set_defaults(func=cmd_random)

    p = sub.add_parser("list", help="list problems with optional filters")
    p.add_argument("--difficulty")
    p.add_argument("--pattern")
    p.add_argument("--status", choices=["in-progress", "completed", "due"])
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("sync", help="validate metadata, add missing template files, regenerate README")
    p.add_argument("--check", action="store_true", help="change nothing; exit 1 if anything is invalid or stale")
    p.set_defaults(func=cmd_sync)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    args.root = args.root.resolve()
    if not args.root.is_dir():
        print(f"error: {args.root} is not a directory", file=sys.stderr)
        return 2
    try:
        return args.func(args)
    except LcError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\naborted; nothing more was changed.", file=sys.stderr)
        return 130
