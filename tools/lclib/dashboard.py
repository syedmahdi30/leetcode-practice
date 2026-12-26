"""Stats and the README dashboard, derived only from metadata.

Rendering is a pure function of (metadata, as_of date). Everything except the
"Reviews due" snapshot ignores the date. The as-of date is written into the
README (`<!-- lc:as-of YYYY-MM-DD -->`), and `sync --check` re-renders with that
recorded date, so a snapshot that is simply older is not reported as drift.
"""
from __future__ import annotations

import datetime as dt
import re
from collections import Counter
from pathlib import Path
from typing import List, Optional, Tuple

from .common import parse_date, write_text
from .constants import (
    ASSISTANCE,
    DIFFICULTIES,
    METADATA_FILE,
    NOTES_FILE,
    PATTERNS,
    PATTERNS_DIR,
    PROBLEMS_DIR,
    README,
    REVIEW_INTERVALS,
    SOLUTION_FILE,
)
from .model import Problem, format_id
from .schedule import due_items, latest_signal

START = "<!-- lc:dashboard:start -->"
END = "<!-- lc:dashboard:end -->"
AS_OF_RE = re.compile(r"<!-- lc:as-of (\d{4}-\d{2}-\d{2}) -->")
WEEKS_SHOWN = 12
MONTHS_SHOWN = 12
RECENT_SHOWN = 10
UPCOMING_SHOWN = 15


# ----------------------------------------------------------------------------- stats

def summary(problems: List[Problem]) -> dict:
    """Counts shared by the README and `lc.py stats`. Each problem counts once."""
    done = [p for p in problems if p.completed]
    assistance = Counter(p.meta["assistance"] for p in done)
    return {
        "solved": len(done),
        "in_progress": len(problems) - len(done),
        "by_difficulty": {d: sum(p.meta["difficulty"] == d for p in done) for d in DIFFICULTIES},
        "assistance": {a: assistance.get(a, 0) for a in ASSISTANCE},
        "reviews": sum(len(p.meta["reviews"]) for p in done),
        "review_passes": sum(r["result"] == "pass" for p in done for r in p.meta["reviews"]),
        "minutes": sum(p.meta["minutes"] for p in done),
    }


def pattern_rows(problems: List[Problem]) -> List[dict]:
    rows = []
    done = [p for p in problems if p.completed]
    for slug, title in PATTERNS.items():
        matched = [p for p in done if slug in p.meta["patterns"]]
        rows.append(
            {
                "slug": slug,
                "title": title,
                "solved": len(matched),
                "by_difficulty": {d: sum(p.meta["difficulty"] == d for p in matched) for d in DIFFICULTIES},
                "independent": sum(p.meta["assistance"] == "independent" for p in matched),
            }
        )
    return rows


def activity_events(problems: List[Problem]) -> Tuple[List[dt.date], List[dt.date]]:
    solves = [parse_date(p.meta["completed"]) for p in problems if p.completed]
    reviews = [parse_date(r["date"]) for p in problems if p.completed for r in p.meta["reviews"]]
    return solves, reviews


def weekly_activity(problems: List[Problem]) -> List[Tuple[str, int, int]]:
    """(label, new solves, reviews) for the 12 weeks ending at the last activity."""
    solves, reviews = activity_events(problems)
    if not solves:
        return []
    first = min(solves + reviews)
    last_monday = _monday(max(solves + reviews))
    weeks = []
    for back in range(WEEKS_SHOWN - 1, -1, -1):
        start = last_monday - dt.timedelta(weeks=back)
        if start + dt.timedelta(days=6) < first:
            continue
        end = start + dt.timedelta(days=7)
        year, week, _ = start.isocalendar()
        label = f"{year}-W{week:02d} (from {start.isoformat()})"
        weeks.append((label, _count(solves, start, end), _count(reviews, start, end)))
    return weeks


def monthly_activity(problems: List[Problem]) -> List[Tuple[str, int, int]]:
    """(YYYY-MM, new solves, reviews) for up to 12 months ending at the last activity."""
    solves, reviews = activity_events(problems)
    if not solves:
        return []
    events = solves + reviews
    first, last = min(events), max(events)
    months = []
    year, month = last.year, last.month
    while len(months) < MONTHS_SHOWN and (year, month) >= (first.year, first.month):
        key = f"{year:04d}-{month:02d}"
        months.append(
            (key, sum(d.strftime("%Y-%m") == key for d in solves), sum(d.strftime("%Y-%m") == key for d in reviews))
        )
        year, month = (year, month - 1) if month > 1 else (year - 1, 12)
    return list(reversed(months))


def _monday(day: dt.date) -> dt.date:
    return day - dt.timedelta(days=day.weekday())


def _count(days: List[dt.date], start: dt.date, end: dt.date) -> int:
    return sum(start <= d < end for d in days)


# ------------------------------------------------------------------------- rendering

def _cell(text: object) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def _pct(part: int, whole: int) -> str:
    return f"{round(100 * part / whole)}%" if whole else "-"


def _table(headers: List[str], rows: List[List[object]]) -> List[str]:
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join(" --- " for _ in headers) + "|"]
    lines += ["| " + " | ".join(_cell(c) for c in row) + " |" for row in rows]
    return lines


def _problem_link(p: Problem) -> str:
    return f"[{p.title}]({p.meta['url']})"  # escaped once, by _table


def _rel(p: Problem, name: str) -> str:
    return f"{PROBLEMS_DIR}/{p.path.name}/{name}"


def render_dashboard(problems: List[Problem], as_of: dt.date) -> str:
    problems = sorted(problems, key=lambda p: p.id)
    stats = summary(problems)
    solved = stats["solved"]
    out: List[str] = [
        START,
        f"<!-- Generated by tools/lc.py from {PROBLEMS_DIR}/*/{METADATA_FILE}. "
        "Do not edit by hand; run `python tools/lc.py sync`. -->",
        "",
        "## Dashboard",
        "",
    ]
    by_diff = stats["by_difficulty"]
    helped = stats["assistance"]
    out += _table(
        ["Metric", "Value"],
        [
            ["Unique problems solved", solved],
            ["In progress", stats["in_progress"]],
            ["Easy / Medium / Hard", " / ".join(str(by_diff[d]) for d in DIFFICULTIES)],
            ["Solved independently", f"{helped['independent']} ({_pct(helped['independent'], solved)})"],
            ["Solved with hints", f"{helped['hints']} ({_pct(helped['hints'], solved)})"],
            ["Solved after reading a solution", f"{helped['solution']} ({_pct(helped['solution'], solved)})"],
            ["Review sessions (not counted as solves)", stats["reviews"]],
            ["Review pass rate", _pct(stats["review_passes"], stats["reviews"])],
        ],
    )

    due = due_items(problems, as_of)
    out += ["", f"### Reviews due (as of {as_of.isoformat()})", "", f"<!-- lc:as-of {as_of.isoformat()} -->"]
    out.append(f"Snapshot from when this README was generated. Run `python tools/lc.py review` for today's list.")
    out.append("")
    if due:
        rows = []
        for item in due:
            assistance, confidence = latest_signal(item.problem.meta)
            rows.append([format_id(item.problem.id), _problem_link(item.problem), item.problem.meta["next_review"],
                         item.overdue_days, assistance, confidence, item.score])
        out += _table(["#", "Problem", "Due", "Days overdue", "Last help", "Confidence", "Priority"], rows)
    else:
        out.append(f"_No reviews due as of {as_of.isoformat()}._")

    out += ["", "### Progress by pattern", ""]
    out.append("A problem with several patterns counts once in each of them.")
    out.append("")
    out += _table(
        ["Pattern", "Solved", "Easy", "Medium", "Hard", "Independent", "Notes"],
        [
            [
                r["title"],
                r["solved"],
                *(r["by_difficulty"][d] for d in DIFFICULTIES),
                r["independent"],
                f"[{r['slug']}.md]({PATTERNS_DIR}/{r['slug']}.md)",
            ]
            for r in pattern_rows(problems)
        ],
    )

    weeks = weekly_activity(problems)
    out += ["", "### Weekly activity", ""]
    if weeks:
        out.append(f"Up to {WEEKS_SHOWN} weeks ending at the latest recorded activity.")
        out.append("")
        out += _table(["Week", "New solves", "Reviews"], [list(w) for w in weeks])
    else:
        out.append("_No activity yet._")

    months = monthly_activity(problems)
    out += ["", "### Monthly activity", ""]
    if months:
        out += _table(["Month", "New solves", "Reviews"], [list(m) for m in months])
    else:
        out.append("_No activity yet._")

    done = [p for p in problems if p.completed]
    queue = sorted(done, key=lambda p: (p.meta["next_review"], p.id))
    out += ["", "### Review schedule", ""]
    if queue:
        out.append(
            "Soonest first. Run `python tools/lc.py review` to see what is due today, in priority order."
        )
        out.append("")
        rows = []
        for p in queue[:UPCOMING_SHOWN]:
            last = p.meta["reviews"][-1] if p.meta["reviews"] else None
            rows.append(
                [
                    p.meta["next_review"],
                    format_id(p.id),
                    _problem_link(p),
                    f"{REVIEW_INTERVALS[p.meta['review_stage']]}d",
                    last["result"] if last else "not reviewed yet",
                    last["confidence"] if last else p.meta["confidence"],
                ]
            )
        out += _table(["Next review", "#", "Problem", "Interval", "Last review", "Confidence"], rows)
        if len(queue) > UPCOMING_SHOWN:
            out += ["", f"_{len(queue) - UPCOMING_SHOWN} more scheduled later._"]
    else:
        out.append("_Nothing scheduled yet._")

    recent = sorted(done, key=lambda p: (p.meta["completed"], p.id), reverse=True)[:RECENT_SHOWN]
    out += ["", "### Recent completions", ""]
    if recent:
        out += _table(
            ["Completed", "#", "Problem", "Difficulty", "Assistance", "Solution"],
            [
                [
                    p.meta["completed"],
                    format_id(p.id),
                    _problem_link(p),
                    p.meta["difficulty"],
                    p.meta["assistance"],
                    f"[solution]({_rel(p, SOLUTION_FILE)})",
                ]
                for p in recent
            ],
        )
    else:
        out.append("_No completed problems yet._")

    out += ["", "### All problems", ""]
    if problems:
        out.append("Use your browser's find (Ctrl+F / Cmd+F) to search this table.")
        out.append("")
        out += _table(
            ["#", "Problem", "Difficulty", "Patterns", "Status", "Assistance", "Confidence",
             "Time", "Space", "Completed", "Reviews", "Files"],
            [
                [
                    format_id(p.id),
                    _problem_link(p),
                    p.meta["difficulty"] or "-",
                    ", ".join(PATTERNS[s] for s in p.meta["patterns"]) or "-",
                    p.meta["status"],
                    p.meta["assistance"] or "-",
                    p.meta["confidence"] or "-",
                    p.meta["time_complexity"] or "-",
                    p.meta["space_complexity"] or "-",
                    p.meta["completed"] or "-",
                    len(p.meta["reviews"]),
                    f"[solution]({_rel(p, SOLUTION_FILE)}) / [notes]({_rel(p, NOTES_FILE)})",
                ]
                for p in problems
            ],
        )
    else:
        out.append("_No problems yet. Start one with `python tools/lc.py new <id> <slug>`._")
    out.append(END)
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------------- README file

DEFAULT_HEADER = "# LeetCode Practice\n\n"


def split_readme(text: str) -> Tuple[str, Optional[str], str]:
    """(before, dashboard or None, after). Without markers, everything is 'before'."""
    start, end = text.find(START), text.find(END)
    if start == -1 or end == -1 or end < start:
        return text, None, ""
    end += len(END)
    if text[end:end + 1] == "\n":
        end += 1
    return text[:start], text[start:end], text[end:]


def recorded_as_of(text: Optional[str]) -> Optional[dt.date]:
    """The as-of date stored in an existing README's dashboard, if any."""
    if not text:
        return None
    _, section, _ = split_readme(text)
    match = AS_OF_RE.search(section or "")
    return dt.date.fromisoformat(match.group(1)) if match else None


def render_readme(existing: Optional[str], problems: List[Problem], as_of: dt.date) -> str:
    """Replace the dashboard section, keeping hand-written text around it."""
    section = render_dashboard(problems, as_of)
    if existing is None:
        return DEFAULT_HEADER + section
    before, current, after = split_readme(existing)
    if current is None:
        before = before.rstrip("\n") + "\n\n" if before.strip() else DEFAULT_HEADER
    return before + section + after


def read_readme(root: Path) -> Optional[str]:
    path = root / README
    return path.read_text(encoding="utf-8") if path.exists() else None


def update_readme(root: Path, problems: List[Problem], as_of: dt.date) -> bool:
    """Write README.md if it changed. Returns True when the file was written."""
    path = root / README
    existing = read_readme(root)
    new = render_readme(existing, problems, as_of)
    if new == existing:
        return False
    write_text(path, new)
    return True


def readme_is_current(root: Path, problems: List[Problem]) -> bool:
    """True if README.md matches the metadata at the as-of date it records."""
    existing = read_readme(root)
    as_of = recorded_as_of(existing)
    return as_of is not None and render_readme(existing, problems, as_of) == existing
