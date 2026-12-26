"""Problem directories and metadata.json: naming, loading, validation, saving.

metadata.json is the single source of truth. Every count in the README and in
`lc.py stats` is derived from it; nothing else stores counters.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .common import LcError, parse_date, write_text
from .constants import (
    ASSISTANCE,
    CONFIDENCE_MAX,
    CONFIDENCE_MIN,
    DIFFICULTIES,
    ID_WIDTH,
    METADATA_FILE,
    PATTERN_ALIASES,
    PATTERNS,
    PROBLEMS_DIR,
    REVIEW_INTERVALS,
    REVIEW_RESULTS,
    SCHEMA_VERSION,
    STATUSES,
)

SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
DIR_RE = re.compile(r"^(\d+)-([a-z0-9]+(?:-[a-z0-9]+)*)$")
URL_SLUG_RE = re.compile(r"leetcode\.(?:com|cn)/problems/([A-Za-z0-9-]+)")
URL_PREFIXES = ("https://leetcode.com/problems/", "https://leetcode.cn/problems/")

# Field order used when saving, so diffs stay small and readable.
METADATA_KEYS = (
    "schema_version",
    "id",
    "slug",
    "title",
    "url",
    "difficulty",
    "patterns",
    "tags",
    "status",
    "started",
    "completed",
    "minutes",
    "attempts",
    "assistance",
    "confidence",
    "time_complexity",
    "space_complexity",
    "review_stage",
    "next_review",
    "reviews",
)
REVIEW_KEYS = ("date", "result", "assistance", "confidence", "minutes")


# --------------------------------------------------------------------------- naming

def parse_id(text: object) -> int:
    try:
        value = int(str(text).strip())
    except ValueError:
        raise LcError(f"problem id must be a positive whole number, got {text!r}") from None
    if value <= 0:
        raise LcError(f"problem id must be positive, got {value}")
    return value


def normalize_slug(text: str) -> str:
    """Accept 'two-sum', 'Two-Sum' or a LeetCode URL; return 'two-sum'."""
    raw = text.strip()
    match = URL_SLUG_RE.search(raw)
    if match:
        raw = match.group(1)
    slug = raw.strip("/").lower()
    if not SLUG_RE.match(slug):
        raise LcError(
            f"invalid slug {text!r}: use the lowercase words from the problem URL joined by "
            "hyphens, e.g. 'two-sum' for https://leetcode.com/problems/two-sum/"
        )
    return slug


def normalize_pattern(text: str) -> str:
    key = re.sub(r"[\s_/&]+", "-", text.strip().lower()).strip("-")
    key = re.sub(r"-+", "-", key)
    key = PATTERN_ALIASES.get(key, key)
    if key not in PATTERNS:
        raise LcError(f"unknown pattern {text!r}; choose from: {', '.join(PATTERNS)}")
    return key


def dir_name(problem_id: int, slug: str) -> str:
    return f"{problem_id:0{ID_WIDTH}d}-{slug}"


def format_id(problem_id: int) -> str:
    return f"{problem_id:0{ID_WIDTH}d}"


def default_title(slug: str) -> str:
    return " ".join(word[:1].upper() + word[1:] for word in slug.split("-"))


def problem_url(slug: str) -> str:
    return f"https://leetcode.com/problems/{slug}/"


def new_metadata(
    problem_id: int,
    slug: str,
    title: str,
    started: dt.date,
    difficulty: Optional[str] = None,
    patterns: Optional[List[str]] = None,
    tags: Optional[List[str]] = None,
) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "id": problem_id,
        "slug": slug,
        "title": title,
        "url": problem_url(slug),
        "difficulty": difficulty,
        "patterns": list(patterns or []),
        "tags": list(tags or []),
        "status": "in-progress",
        "started": started.isoformat(),
        "completed": None,
        "minutes": None,
        "attempts": 0,
        "assistance": None,
        "confidence": None,
        "time_complexity": "",
        "space_complexity": "",
        "review_stage": 0,
        "next_review": None,
        "reviews": [],
    }


# ------------------------------------------------------------------------ validation

def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _date_or_error(meta: dict, key: str, errors: List[str], required: bool) -> Optional[dt.date]:
    value = meta.get(key)
    if value is None:
        if required:
            errors.append(f"'{key}' is required (YYYY-MM-DD)")
        return None
    try:
        return parse_date(value)
    except ValueError as exc:
        errors.append(f"'{key}': {exc}")
        return None


def validate_metadata(
    meta: object, expected_id: Optional[int] = None, expected_slug: Optional[str] = None
) -> List[str]:
    """Return a list of human-readable problems with `meta` (empty = valid)."""
    if not isinstance(meta, dict):
        return ["metadata must be a JSON object"]
    errors: List[str] = []

    unknown = sorted(set(meta) - set(METADATA_KEYS))
    if unknown:
        errors.append(f"unknown key(s) {unknown}; allowed keys: {', '.join(METADATA_KEYS)}")
    missing = [key for key in METADATA_KEYS if key not in meta]
    if missing:
        errors.append(f"missing key(s) {missing}")

    if meta.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"'schema_version' must be {SCHEMA_VERSION}")

    pid = meta.get("id")
    if not _is_int(pid) or pid <= 0:
        errors.append("'id' must be a positive integer")
    elif expected_id is not None and pid != expected_id:
        errors.append(f"'id' is {pid} but the directory name says {expected_id}")

    slug = meta.get("slug")
    if not isinstance(slug, str) or not SLUG_RE.match(slug):
        errors.append("'slug' must be lowercase words joined by hyphens")
    elif expected_slug is not None and slug != expected_slug:
        errors.append(f"'slug' is {slug!r} but the directory name says {expected_slug!r}")

    if not isinstance(meta.get("title"), str) or not meta.get("title", "").strip():
        errors.append("'title' must be a non-empty string")

    url = meta.get("url")
    if not isinstance(url, str) or not url.startswith(URL_PREFIXES):
        errors.append(f"'url' must start with {URL_PREFIXES[0]}")

    status = meta.get("status")
    if status not in STATUSES:
        errors.append(f"'status' must be one of {', '.join(STATUSES)}")
    done = status == "completed"

    difficulty = meta.get("difficulty")
    if difficulty is None:
        if done:
            errors.append("'difficulty' is required for completed problems")
    elif difficulty not in DIFFICULTIES:
        errors.append(f"'difficulty' must be one of {', '.join(DIFFICULTIES)}")

    patterns = meta.get("patterns")
    if not isinstance(patterns, list) or not all(isinstance(p, str) for p in patterns):
        errors.append("'patterns' must be a list of pattern names")
    else:
        bad = [p for p in patterns if p not in PATTERNS]
        if bad:
            errors.append(f"unknown pattern(s) {bad}; choose from: {', '.join(PATTERNS)}")
        if len(set(patterns)) != len(patterns):
            errors.append("'patterns' contains duplicates")
        if done and not patterns:
            errors.append("completed problems need at least one pattern")

    tags = meta.get("tags")
    if not isinstance(tags, list) or not all(isinstance(t, str) and t.strip() for t in tags):
        errors.append("'tags' must be a list of non-empty strings")

    started = _date_or_error(meta, "started", errors, required=True)
    completed = _date_or_error(meta, "completed", errors, required=done)
    if not done and meta.get("completed") is not None:
        errors.append("'completed' must be null while the problem is in progress")
    if started and completed and completed < started:
        errors.append("'completed' is earlier than 'started'")

    minutes = meta.get("minutes")
    if minutes is None:
        if done:
            errors.append("'minutes' is required for completed problems")
    elif not _is_int(minutes) or minutes <= 0:
        errors.append("'minutes' must be a positive integer")

    attempts = meta.get("attempts")
    if not _is_int(attempts) or attempts < 0:
        errors.append("'attempts' must be a non-negative integer")
    elif done and attempts < 1:
        errors.append("'attempts' must be at least 1 for completed problems")

    assistance = meta.get("assistance")
    if assistance is None:
        if done:
            errors.append("'assistance' is required for completed problems")
    elif assistance not in ASSISTANCE:
        errors.append(f"'assistance' must be one of {', '.join(ASSISTANCE)}")

    confidence = meta.get("confidence")
    if confidence is None:
        if done:
            errors.append("'confidence' is required for completed problems")
    elif not _is_int(confidence) or not CONFIDENCE_MIN <= confidence <= CONFIDENCE_MAX:
        errors.append(f"'confidence' must be an integer {CONFIDENCE_MIN}-{CONFIDENCE_MAX}")

    for key in ("time_complexity", "space_complexity"):
        value = meta.get(key)
        if not isinstance(value, str):
            errors.append(f"'{key}' must be a string")
        elif done and not value.strip():
            errors.append(f"'{key}' is required for completed problems, e.g. O(n)")

    stage = meta.get("review_stage")
    if not _is_int(stage) or not 0 <= stage < len(REVIEW_INTERVALS):
        errors.append(f"'review_stage' must be an integer 0-{len(REVIEW_INTERVALS) - 1}")

    next_review = _date_or_error(meta, "next_review", errors, required=done)
    if not done and meta.get("next_review") is not None:
        errors.append("'next_review' must be null while the problem is in progress")
    if completed and next_review and next_review <= completed:
        errors.append("'next_review' must be after 'completed'")

    reviews = meta.get("reviews")
    if not isinstance(reviews, list):
        errors.append("'reviews' must be a list")
    else:
        if reviews and not done:
            errors.append("'reviews' must be empty while the problem is in progress")
        previous = completed
        for index, review in enumerate(reviews, 1):
            prefix = f"reviews[{index}]"
            review_errors = validate_review(review)
            errors.extend(f"{prefix}: {e}" for e in review_errors)
            if review_errors:
                continue
            when = parse_date(review["date"])
            if previous and when < previous:
                errors.append(f"{prefix}: date is before the completion date or the previous review")
            previous = when
        if previous and next_review and next_review <= previous and reviews:
            errors.append("'next_review' must be after the last review")
    return errors


def validate_review(review: object) -> List[str]:
    if not isinstance(review, dict):
        return ["must be an object"]
    errors = []
    unknown = sorted(set(review) - set(REVIEW_KEYS))
    if unknown:
        errors.append(f"unknown key(s) {unknown}")
    try:
        parse_date(review.get("date"))
    except ValueError as exc:
        errors.append(f"'date': {exc}")
    if review.get("result") not in REVIEW_RESULTS:
        errors.append(f"'result' must be one of {', '.join(REVIEW_RESULTS)}")
    if review.get("assistance") not in ASSISTANCE:
        errors.append(f"'assistance' must be one of {', '.join(ASSISTANCE)}")
    if review.get("result") == "pass" and review.get("assistance") not in (None, "independent"):
        errors.append("a 'pass' must be independent; reviews with hints or a solution are 'fail'")
    conf = review.get("confidence")
    if not _is_int(conf) or not CONFIDENCE_MIN <= conf <= CONFIDENCE_MAX:
        errors.append(f"'confidence' must be an integer {CONFIDENCE_MIN}-{CONFIDENCE_MAX}")
    minutes = review.get("minutes")
    if minutes is not None and (not _is_int(minutes) or minutes <= 0):
        errors.append("'minutes' must be a positive integer or null")
    return errors


# ------------------------------------------------------------------- load and save

@dataclass
class Problem:
    id: int
    slug: str
    path: Path
    meta: dict

    @property
    def title(self) -> str:
        return self.meta["title"]

    @property
    def completed(self) -> bool:
        return self.meta["status"] == "completed"

    @property
    def label(self) -> str:
        return f"{format_id(self.id)} {self.title}"


def ordered(meta: dict) -> dict:
    result = {key: meta[key] for key in METADATA_KEYS if key in meta}
    for key in sorted(set(meta) - set(METADATA_KEYS)):
        result[key] = meta[key]
    result["reviews"] = [
        {k: r[k] for k in REVIEW_KEYS if k in r} if isinstance(r, dict) else r
        for r in meta.get("reviews") or []
    ]
    return result


def load_metadata(path: Path) -> dict:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise LcError(f"{path} is missing; run `python tools/lc.py sync` to recreate it") from None
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise LcError(f"{path} is not valid JSON (line {exc.lineno}, column {exc.colno}): {exc.msg}") from None


def dump_metadata(meta: dict) -> str:
    return json.dumps(ordered(meta), indent=2, ensure_ascii=False) + "\n"


def save_metadata(path: Path, meta: dict) -> None:
    write_text(path, dump_metadata(meta))


def problems_root(root: Path) -> Path:
    return root / PROBLEMS_DIR


def problem_dirs(root: Path) -> List[Path]:
    base = problems_root(root)
    if not base.is_dir():
        return []
    return sorted(p for p in base.iterdir() if p.is_dir() and not p.name.startswith((".", "_")))


def discover(root: Path) -> Tuple[List[Problem], List[str]]:
    """Load every problem. Returns (valid problems sorted by id, error messages).

    Problems with invalid metadata are reported and left out so that one broken
    file does not block the dashboard for everything else.
    """
    problems: List[Problem] = []
    errors: List[str] = []
    candidates: Dict[int, List[Tuple[Path, str]]] = {}
    for path in problem_dirs(root):
        rel = f"{PROBLEMS_DIR}/{path.name}"
        match = DIR_RE.match(path.name)
        if not match:
            errors.append(f"{rel}: directory name must look like 0001-two-sum")
            continue
        pid, slug = int(match.group(1)), match.group(2)
        if path.name != dir_name(pid, slug):
            errors.append(f"{rel}: expected the id zero-padded to {ID_WIDTH} digits ({dir_name(pid, slug)})")
            continue
        candidates.setdefault(pid, []).append((path, slug))
    # Duplicate ids are detected from directory names alone, before any metadata
    # is read, so a folder with missing or broken metadata cannot hide one.
    for pid in sorted(candidates):
        entries = candidates[pid]
        if len(entries) > 1:
            names = ", ".join(f"{PROBLEMS_DIR}/{p.name}" for p, _ in entries)
            errors.append(f"duplicate id {pid}: {names}; rename or remove all but one")
            continue
        path, slug = entries[0]
        rel = f"{PROBLEMS_DIR}/{path.name}"
        try:
            meta = load_metadata(path / METADATA_FILE)
        except LcError as exc:
            errors.append(str(exc))
            continue
        problem_errors = validate_metadata(meta, pid, slug)
        if problem_errors:
            errors.extend(f"{rel}/{METADATA_FILE}: {e}" for e in problem_errors)
            continue
        problems.append(Problem(pid, slug, path, meta))
    return problems, errors


def find_problem_dir(root: Path, problem_id: int) -> Optional[Path]:
    prefix = f"{format_id(problem_id)}-"
    matches = [p for p in problem_dirs(root) if p.name.startswith(prefix)]
    if len(matches) > 1:
        names = ", ".join(p.name for p in matches)
        raise LcError(f"more than one directory for problem {problem_id}: {names}; remove or rename one")
    return matches[0] if matches else None


def load_problem(root: Path, problem_id: int) -> Problem:
    """Load one problem, raising LcError with every validation issue listed."""
    path = find_problem_dir(root, problem_id)
    if path is None:
        raise LcError(
            f"no problem {problem_id} in {PROBLEMS_DIR}/; create it with "
            f"`python tools/lc.py new {problem_id} <slug>`"
        )
    match = DIR_RE.match(path.name)
    assert match is not None
    slug = match.group(2)
    meta = load_metadata(path / METADATA_FILE)
    errors = validate_metadata(meta, problem_id, slug)
    if errors:
        details = "\n  - ".join(errors)
        raise LcError(f"{path / METADATA_FILE} is invalid; fix these first:\n  - {details}")
    return Problem(problem_id, slug, path, meta)
