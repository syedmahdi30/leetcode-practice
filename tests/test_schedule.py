import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # lc_testutil also adds tools/

import datetime as dt
import unittest
from pathlib import Path

import lc_testutil  # noqa: F401  (puts tools/ on sys.path)
from lclib import model, schedule

D = dt.date.fromisoformat


def problem(pid, next_review, assistance="independent", confidence=5, completed="2026-12-01"):
    meta = model.new_metadata(pid, f"p{pid}", f"P{pid}", D("2026-12-01"), "Easy", ["stack"])
    meta.update(status="completed", completed=completed, minutes=10, attempts=1, assistance=assistance,
                confidence=confidence, time_complexity="O(1)", space_complexity="O(1)", next_review=next_review)
    assert model.validate_metadata(meta) == [], model.validate_metadata(meta)
    return model.Problem(pid, f"p{pid}", Path("."), meta)


class IntervalTests(unittest.TestCase):
    def test_first_review_is_next_day(self):
        self.assertEqual(schedule.schedule_after_solve(D("2026-12-31")), (0, D("2027-01-01")))

    def test_passes_advance_through_1_3_7_14_30_and_stay_at_30(self):
        meta = problem(1, "2026-12-02").meta
        day = D("2026-12-02")
        gaps = []
        for _ in range(6):
            schedule.record_review(meta, day, "pass", "independent", 5, None)
            nxt = D(meta["next_review"])
            gaps.append((nxt - day).days)
            day = nxt
        self.assertEqual(gaps, [3, 7, 14, 30, 30, 30])
        self.assertEqual(len(meta["reviews"]), 6)
        self.assertEqual(model.validate_metadata(meta), [])

    def test_failure_resets_to_one_day(self):
        meta = problem(1, "2026-12-02").meta
        schedule.record_review(meta, D("2026-12-02"), "pass", "independent", 5, None)
        schedule.record_review(meta, D("2026-12-05"), "pass", "independent", 5, None)
        self.assertEqual(meta["review_stage"], 2)
        schedule.record_review(meta, D("2026-12-12"), "fail", "hints", 2, 15)
        self.assertEqual(meta["review_stage"], 0)
        self.assertEqual(meta["next_review"], "2026-12-13")
        self.assertEqual(meta["reviews"][-1], {"date": "2026-12-12", "result": "fail", "assistance": "hints",
                                               "confidence": 2, "minutes": 15})

    def test_late_review_counts_from_review_date(self):
        meta = problem(1, "2026-12-02").meta
        schedule.record_review(meta, D("2026-12-10"), "pass", "independent", 4, None)
        self.assertEqual(meta["next_review"], "2026-12-13")


class DueListTests(unittest.TestCase):
    def test_only_due_items_are_listed(self):
        items = schedule.due_items([problem(1, "2026-12-20"), problem(2, "2026-12-21")], D("2026-12-20"))
        self.assertEqual([i.problem.id for i in items], [1])

    def test_priority_prefers_assisted_low_confidence_and_overdue(self):
        today = D("2026-12-20")
        strong = problem(1, "2026-12-20", "independent", 5)
        overdue = problem(2, "2026-12-15", "independent", 5)
        shaky = problem(3, "2026-12-20", "independent", 2)
        assisted = problem(4, "2026-12-20", "solution", 4)
        order = [i.problem.id for i in schedule.due_items([strong, overdue, shaky, assisted], today)]
        self.assertEqual(order, [4, 3, 2, 1])  # assisted 7 > shaky 6 > overdue 5 > strong 0
        scores = {i.problem.id: (i.score, i.overdue_days) for i in schedule.due_items([strong, overdue, shaky, assisted], today)}
        self.assertEqual(scores, {1: (0, 0), 2: (5, 5), 3: (6, 0), 4: (7, 0)})

    def test_latest_review_overrides_initial_signal(self):
        p = problem(1, "2026-12-02", "solution", 1)
        schedule.record_review(p.meta, D("2026-12-02"), "pass", "independent", 5, None)
        self.assertEqual(schedule.latest_signal(p.meta), ("independent", 5))

    def test_ties_are_deterministic(self):
        items = schedule.due_items([problem(2, "2026-12-20"), problem(1, "2026-12-20")], D("2026-12-20"))
        self.assertEqual([i.problem.id for i in items], [1, 2])

    def test_upcoming_window(self):
        ps = [problem(1, "2026-12-20"), problem(2, "2026-12-23"), problem(3, "2026-12-30")]
        self.assertEqual([p.id for p in schedule.upcoming(ps, D("2026-12-20"), 7)], [2])


if __name__ == "__main__":
    unittest.main()
