"""Spaced repetition: review intervals, recording reviews, and the due list.

Stages index into REVIEW_INTERVALS (1, 3, 7, 14, 30 days):
  * finishing a problem puts it at stage 0, due the next day;
  * a passed review moves up one stage (staying at 30 days once there);
  * a failed review, including one that needed hints or the solution, resets
    to stage 0, due the next day.
Reviews are stored in metadata["reviews"] and never count as new solves.
"""
from __future__ import annotations

import datetime as dt
from typing import List, NamedTuple, Optional, Tuple

from .common import parse_date
from .constants import CONFIDENCE_MAX, REVIEW_INTERVALS
from .model import Problem

LAST_STAGE = len(REVIEW_INTERVALS) - 1


def schedule_after_solve(completed: dt.date) -> Tuple[int, dt.date]:
    return 0, completed + dt.timedelta(days=REVIEW_INTERVALS[0])


def next_stage(stage: int, passed: bool) -> int:
    return min(stage + 1, LAST_STAGE) if passed else 0


def record_review(
    meta: dict,
    when: dt.date,
    result: str,
    assistance: str,
    confidence: int,
    minutes: Optional[int],
) -> None:
    """Append a review to `meta` and move its schedule forward (or reset it)."""
    passed = result == "pass"
    stage = next_stage(meta["review_stage"], passed)
    meta["reviews"].append(
        {
            "date": when.isoformat(),
            "result": result,
            "assistance": assistance,
            "confidence": confidence,
            "minutes": minutes,
        }
    )
    meta["review_stage"] = stage
    meta["next_review"] = (when + dt.timedelta(days=REVIEW_INTERVALS[stage])).isoformat()


def latest_signal(meta: dict) -> Tuple[str, int]:
    """(assistance, confidence) from the last review, or from the first solve."""
    if meta["reviews"]:
        last = meta["reviews"][-1]
        return last["assistance"], last["confidence"]
    return meta["assistance"], meta["confidence"]


class DueItem(NamedTuple):
    problem: Problem
    score: int
    overdue_days: int


def priority(meta: dict, today: dt.date) -> Tuple[int, int]:
    """Return (score, overdue_days). Higher score = review sooner.

    score = 5 if the latest attempt was not independent
          + 2 per confidence point below 5
          + days overdue (capped at 14 so old items do not drown out weak ones)
    """
    assistance, confidence = latest_signal(meta)
    overdue = max(0, (today - parse_date(meta["next_review"])).days)
    score = (5 if assistance != "independent" else 0) + 2 * (CONFIDENCE_MAX - confidence) + min(overdue, 14)
    return score, overdue


def due_items(problems: List[Problem], today: dt.date) -> List[DueItem]:
    """Completed problems whose next review is today or earlier, best first."""
    items = []
    for problem in problems:
        if not problem.completed or parse_date(problem.meta["next_review"]) > today:
            continue
        score, overdue = priority(problem.meta, today)
        items.append(DueItem(problem, score, overdue))
    items.sort(key=lambda item: (-item.score, item.problem.meta["next_review"], item.problem.id))
    return items


def upcoming(problems: List[Problem], today: dt.date, days: int) -> List[Problem]:
    """Completed problems due after today and within `days` days, soonest first."""
    limit = today + dt.timedelta(days=days)
    result = [
        p for p in problems if p.completed and today < parse_date(p.meta["next_review"]) <= limit
    ]
    return sorted(result, key=lambda p: (p.meta["next_review"], p.id))
