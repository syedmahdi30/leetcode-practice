import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # lc_testutil also adds tools/

import datetime as dt
import unittest
from pathlib import Path

from lc_testutil import TempRootCase

from lclib import dashboard, model, schedule

D = dt.date.fromisoformat


def problem(pid, slug, difficulty, patterns, assistance, completed, confidence=4):
    meta = model.new_metadata(pid, slug, model.default_title(slug), D("2026-11-01"), difficulty, patterns)
    if completed:
        meta.update(status="completed", completed=completed, minutes=30, attempts=1, assistance=assistance,
                    confidence=confidence, time_complexity="O(n)", space_complexity="O(1)",
                    next_review=(D(completed) + dt.timedelta(days=1)).isoformat())
    assert model.validate_metadata(meta) == [], model.validate_metadata(meta)
    return model.Problem(pid, slug, Path("problems") / model.dir_name(pid, slug), meta)


def fixture():
    a = problem(1, "two-sum", "Easy", ["arrays-hashing"], "independent", "2026-11-03")
    b = problem(15, "3sum", "Medium", ["two-pointers", "arrays-hashing"], "hints", "2026-11-20", confidence=2)
    c = problem(42, "trapping-rain-water", "Hard", ["two-pointers"], "solution", "2026-12-01")
    d = problem(70, "climbing-stairs", None, [], None, None)
    # Two reviews of problem 1: they must not count as extra solves.
    schedule.record_review(a.meta, D("2026-11-04"), "pass", "independent", 5, None)
    schedule.record_review(a.meta, D("2026-11-07"), "fail", "hints", 3, 12)
    return [c, a, d, b]


class RenderTests(unittest.TestCase):
    AS_OF = D("2026-12-05")

    def test_deterministic_for_fixed_date_and_input_order(self):
        first = dashboard.render_dashboard(fixture(), self.AS_OF)
        again = dashboard.render_dashboard(list(reversed(fixture())), self.AS_OF)
        self.assertEqual(first, again)

    def test_reviews_due_snapshot_is_filtered_and_labelled_as_of(self):
        text = dashboard.render_dashboard(fixture(), self.AS_OF)
        section = text.split("### Reviews due (as of 2026-12-05)")[1].split("###")[0]
        self.assertIn("<!-- lc:as-of 2026-12-05 -->", section)
        # Due on/before 2026-12-05: #1 (next 11-08), #15 (11-21), #42 (12-02). Priority scores:
        # #15 hints+conf2 = 5+6+14 = 25, #1 hints+conf3 = 5+4+14 = 23, #42 solution+conf4 = 5+2+3 = 10.
        rows = [line for line in section.splitlines() if line.startswith("| 0")]
        self.assertEqual([r.split("|")[1].strip() for r in rows], ["0015", "0001", "0042"])
        early = dashboard.render_dashboard(fixture(), D("2026-11-05"))
        early_section = early.split("### Reviews due (as of 2026-11-05)")[1].split("###")[0]
        self.assertIn("_No reviews due as of 2026-11-05._", early_section)
        # Only that section depends on the date.
        strip = lambda t: t.split("### Reviews due")[0] + t.split("### Progress by pattern")[1]
        self.assertEqual(strip(text), strip(early))

    def test_counts_are_unique_and_reviews_are_separate(self):
        text = dashboard.render_dashboard(fixture(), self.AS_OF)
        self.assertIn("| Unique problems solved | 3 |", text)
        self.assertIn("| In progress | 1 |", text)
        self.assertIn("| Easy / Medium / Hard | 1 / 1 / 1 |", text)
        self.assertIn("| Solved independently | 1 (33%) |", text)
        self.assertIn("| Solved with hints | 1 (33%) |", text)
        self.assertIn("| Review sessions (not counted as solves) | 2 |", text)
        self.assertIn("| Review pass rate | 50% |", text)
        self.assertIn("| Arrays & Hashing | 2 | 1 | 1 | 0 | 1 |", text)
        self.assertIn("| Two Pointers | 2 | 0 | 1 | 1 | 0 |", text)

    def test_activity_tables(self):
        text = dashboard.render_dashboard(fixture(), self.AS_OF)
        self.assertIn("| 2026-11 | 2 | 2 |", text)
        self.assertIn("| 2026-12 | 1 | 0 |", text)
        self.assertIn("| 2026-W45 (from 2026-11-02) | 1 | 2 |", text)
        self.assertIn("| 2026-W49 (from 2026-11-30) | 1 | 0 |", text)
        self.assertNotIn("2026-W44", text)  # nothing before the first activity

    def test_tables_link_problems_and_solutions(self):
        text = dashboard.render_dashboard(fixture(), self.AS_OF)
        self.assertIn("[3sum](https://leetcode.com/problems/3sum/)", text)
        self.assertIn("[solution](problems/0015-3sum/solution.py) / [notes](problems/0015-3sum/notes.md)", text)
        self.assertIn("| 0070 | [Climbing Stairs](https://leetcode.com/problems/climbing-stairs/) | - |", text)
        recent = text.split("### Recent completions")[1].split("###")[0]
        self.assertLess(recent.index("0042"), recent.index("0015"))

    def test_empty_state(self):
        text = dashboard.render_dashboard([], self.AS_OF)
        self.assertIn("| Unique problems solved | 0 |", text)
        self.assertIn("_No problems yet.", text)
        self.assertIn("_No reviews due as of 2026-12-05._", text)

    def test_pipe_in_title_is_escaped(self):
        p = problem(1, "two-sum", "Easy", ["stack"], "independent", "2026-11-03")
        p.meta["title"] = "A | B"
        self.assertIn("[A \\| B]", dashboard.render_dashboard([p], self.AS_OF))


class ReadmeFileTests(unittest.TestCase):
    def test_keeps_hand_written_text_around_markers(self):
        existing = "# Mine\n\nIntro.\n\n" + dashboard.START + "\nold\n" + dashboard.END + "\n\nFooter.\n"
        new = dashboard.render_readme(existing, fixture(), D("2026-12-05"))
        self.assertTrue(new.startswith("# Mine\n\nIntro.\n\n" + dashboard.START))
        self.assertTrue(new.endswith(dashboard.END + "\n\nFooter.\n"))
        self.assertNotIn("\nold\n", new)
        self.assertEqual(dashboard.render_readme(new, fixture(), D("2026-12-05")), new)

    def test_appends_when_markers_missing_and_creates_when_absent(self):
        new = dashboard.render_readme("# Mine\nText", [], D("2026-12-05"))
        self.assertTrue(new.startswith("# Mine\nText\n\n" + dashboard.START))
        self.assertTrue(dashboard.render_readme(None, [], D("2026-12-05")).startswith("# LeetCode Practice"))

    def test_recorded_as_of(self):
        text = dashboard.render_readme(None, [], D("2026-12-05"))
        self.assertEqual(dashboard.recorded_as_of(text), D("2026-12-05"))
        self.assertIsNone(dashboard.recorded_as_of("# no dashboard"))


class SyncCheckTests(TempRootCase):
    def test_older_snapshot_is_not_drift_but_metadata_change_is(self):
        self.new_and_finish()
        self.ok("sync")
        # Days later, nothing changed in metadata: the old as-of snapshot is still valid.
        self.ok("sync", "--check", today="2027-03-01")
        # A normal sync refreshes the snapshot date.
        self.ok("sync", today="2027-03-01")
        self.assertIn("as of 2027-03-01", (self.root / "README.md").read_text(encoding="utf-8"))
        # A metadata edit without regenerating is real drift.
        meta = self.meta()
        meta["confidence"] = 1
        self.write_meta(meta)
        result = self.lc("sync", "--check", today="2027-03-01")
        self.assertEqual(result.code, 1)
        self.assertIn("out of date", result.out)

    def test_hand_edited_dashboard_is_drift(self):
        self.ok("sync")
        readme = self.root / "README.md"
        readme.write_text(readme.read_text(encoding="utf-8").replace("| In progress | 0 |", "| In progress | 9 |"),
                          encoding="utf-8")
        self.assertEqual(self.lc("sync", "--check").code, 1)


if __name__ == "__main__":
    unittest.main()
