import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # lc_testutil also adds tools/

import unittest

from lc_testutil import FAILING_TESTS, FINISH_FLAGS, SOLUTION, TempRootCase

from lclib import cli
from lclib.constants import PATTERNS, SCAFFOLD_MARKER


class NewTests(TempRootCase):
    def test_scaffold_files_and_metadata(self):
        result = self.ok("new", "1", "https://leetcode.com/problems/two-sum/", "--difficulty", "e",
                         "--pattern", "arrays", "--tag", "Array,Hash Table")
        folder = self.problem_dir()
        self.assertEqual(sorted(p.name for p in folder.iterdir()),
                         ["metadata.json", "notes.md", "solution.py", "test_solution.py"])
        meta = self.meta()
        self.assertEqual((meta["id"], meta["title"], meta["difficulty"], meta["status"], meta["started"]),
                         (1, "Two Sum", "Easy", "in-progress", "2026-12-20"))
        self.assertEqual(meta["patterns"], ["arrays-hashing"])
        self.assertEqual(meta["tags"], ["Array", "Hash Table"])
        self.assertIn("https://leetcode.com/problems/two-sum/", result.out)
        readme = (self.root / "README.md").read_text(encoding="utf-8")
        self.assertTrue(readme.startswith("# Practice\n\nHand-written intro.\n"))
        self.assertIn("| In progress | 1 |", readme)

    def test_templates_contain_structure_only(self):
        self.ok("new", "1", "two-sum")
        notes = (self.problem_dir() / "notes.md").read_text(encoding="utf-8")
        for heading in ("Initial thoughts", "Brute force", "Optimized approach", "Key insight / pattern",
                        "Mistakes & edge cases", "Complexity", "Interview takeaway"):
            self.assertIn(f"## {heading}", notes)
        self.assertIn("(https://leetcode.com/problems/two-sum/)", notes)
        solution = (self.problem_dir() / "solution.py").read_text(encoding="utf-8")
        self.assertIn(SCAFFOLD_MARKER, solution)
        self.assertNotIn("def ", solution)  # no method, no answer
        compile(solution, "solution.py", "exec")
        compile((self.problem_dir() / "test_solution.py").read_text(encoding="utf-8"), "t.py", "exec")

    def test_never_overwrites(self):
        self.ok("new", "1", "two-sum")
        (self.problem_dir() / "solution.py").write_text(SOLUTION, encoding="utf-8")
        for args in (("new", "1", "two-sum"), ("new", "1", "other-name"), ("new", "2", "two-sum")):
            with self.subTest(args=args):
                result = self.lc(*args)
                self.assertEqual(result.code, 1)
                self.assertIn("error:", result.err)
        self.assertEqual((self.problem_dir() / "solution.py").read_text(encoding="utf-8"), SOLUTION)
        self.assertFalse((self.root / "problems" / "0002-two-sum").exists())

    def test_invalid_input(self):
        for args, fragment in [
            (("new", "abc", "two-sum"), "positive whole number"),
            (("new", "0", "two-sum"), "positive"),
            (("new", "1", "Two Sum"), "invalid slug"),
            (("new", "1", "two-sum", "--difficulty", "x"), "expected one of"),
            (("new", "1", "two-sum", "--pattern", "magic"), "unknown pattern"),
        ]:
            with self.subTest(args=args):
                result = self.lc(*args)
                self.assertEqual(result.code, 1)
                self.assertIn(fragment, result.err)
        self.assertFalse((self.root / "problems" / "0001-two-sum").exists())


class FinishTests(TempRootCase):
    def test_refuses_untouched_scaffold(self):
        self.ok("new", "1", "two-sum")
        result = self.lc("finish", "1", *FINISH_FLAGS)
        self.assertEqual(result.code, 1)
        self.assertIn("scaffold placeholder", result.err)
        (self.problem_dir() / "solution.py").write_text(SOLUTION, encoding="utf-8")
        result = self.lc("finish", "1", *FINISH_FLAGS)
        self.assertIn("test_solution.py still has the scaffold placeholder", result.err)
        self.assertEqual(self.meta()["status"], "in-progress")

    def test_failing_tests_block_finish(self):
        self.ok("new", "1", "two-sum")
        self.solve(tests=FAILING_TESTS)
        result = self.lc("finish", "1", *FINISH_FLAGS)
        self.assertEqual(result.code, 1)
        self.assertIn("tests failed", result.err)
        self.assertEqual(self.meta()["status"], "in-progress")

    def test_flags_record_solve_and_schedule_first_review(self):
        self.new_and_finish()
        meta = self.meta()
        self.assertEqual(meta["status"], "completed")
        self.assertEqual((meta["completed"], meta["next_review"], meta["review_stage"]),
                         ("2026-12-20", "2026-12-21", 0))
        self.assertEqual((meta["minutes"], meta["assistance"], meta["confidence"]), (20, "independent", 4))
        readme = (self.root / "README.md").read_text(encoding="utf-8")
        self.assertIn("| Unique problems solved | 1 |", readme)
        self.assertIn("| 2026-12-21 | 0001 |", readme)

    def test_interactive_prompts_reask_on_bad_input(self):
        self.ok("new", "1", "two-sum")
        self.solve()
        answers = [
            "",                # title: keep default
            "medium-ish", "m",  # difficulty: invalid then valid
            "nonsense", "two pointers, dp",
            "Array",           # tags
            "",                # completed: today
            "-5", "35",        # minutes
            "",                # attempts: default 1
            "h",               # assistance -> hints
            "9", "2",          # confidence
            "O(n log n)", "O(1)",
        ]
        result = self.ok("finish", "1", stdin="\n".join(answers) + "\n")
        self.assertEqual(result.out.count("invalid:"), 4)
        meta = self.meta()
        self.assertEqual(meta["difficulty"], "Medium")
        self.assertEqual(meta["patterns"], ["two-pointers", "dynamic-programming"])
        self.assertEqual((meta["minutes"], meta["attempts"], meta["assistance"], meta["confidence"]),
                         (35, 1, "hints", 2))

    def test_missing_answers_fail_cleanly_without_saving(self):
        self.ok("new", "1", "two-sum")
        self.solve()
        result = self.lc("finish", "1", "--difficulty", "Easy", stdin="")
        self.assertEqual(result.code, 1)
        self.assertIn("pass --pattern", result.err)
        self.assertEqual(self.meta()["status"], "in-progress")

    def test_invalid_flag_value(self):
        self.ok("new", "1", "two-sum")
        self.solve()
        result = self.lc("finish", "1", *FINISH_FLAGS[:-1], "nope")
        self.assertIn("--pattern: unknown pattern", result.err)

    def test_already_completed_and_amend(self):
        self.new_and_finish()
        result = self.lc("finish", "1", *FINISH_FLAGS)
        self.assertEqual(result.code, 1)
        self.assertIn("--amend", result.err)
        self.ok("review", "1", "--result", "pass", "--confidence", "5", today="2026-12-21")
        self.ok("finish", "1", "--amend", "--skip-tests", *FINISH_FLAGS[:6], "--confidence", "5",
                *FINISH_FLAGS[8:], today="2026-12-22")
        meta = self.meta()
        self.assertEqual(meta["confidence"], 5)
        self.assertEqual(len(meta["reviews"]), 1)  # amend keeps review history
        self.assertEqual(meta["completed"], "2026-12-20")

    def test_push_with_skip_tests_is_rejected(self):
        self.ok("new", "1", "two-sum")
        result = self.lc("finish", "1", "--push", "--skip-tests")
        self.assertIn("--push always runs the tests", result.err)


class ReviewTests(TempRootCase):
    def test_due_list_and_review_cycle(self):
        self.new_and_finish()
        self.new_and_finish("15", "3sum", "--confidence", "2")
        self.assertIn("Nothing due on 2026-12-20", self.ok("review").out)
        out = self.ok("review", today="2026-12-21").out
        self.assertIn("2 review(s) due", out)
        self.assertLess(out.index("3sum"), out.index("Two Sum"))  # low confidence first

        self.ok("review", "1", "--result", "pass", "--confidence", "5", "--minutes", "6", today="2026-12-21")
        meta = self.meta()
        self.assertEqual((meta["review_stage"], meta["next_review"]), (1, "2026-12-24"))
        self.ok("review", "1", stdin="fail\nsolution\n2\n\n", today="2026-12-24")
        meta = self.meta()
        self.assertEqual((meta["review_stage"], meta["next_review"]), (0, "2026-12-25"))
        self.assertEqual(meta["reviews"][-1]["minutes"], None)

        stats = self.ok("stats", today="2026-12-24").out
        self.assertIn("Unique problems solved: 2", stats)  # reviews are not solves
        self.assertIn("Review sessions:        2 (1 passed)", stats)

    def test_review_guards(self):
        self.ok("new", "1", "two-sum")
        self.assertIn("not completed yet", self.lc("review", "1", "--result", "pass").err)
        self.solve()
        self.ok("finish", "1", *FINISH_FLAGS)
        result = self.lc("review", "1", "--result", "pass", "--assistance", "hints", "--confidence", "3")
        self.assertIn("a pass must be independent", result.err)
        self.assertEqual(self.meta()["reviews"], [])
        early = self.ok("review", "1", "--result", "pass", "--confidence", "3")
        self.assertIn("not due until 2026-12-21", early.out)
        again = self.ok("review", "1", "--result", "pass", "--confidence", "3", stdin="n\n")
        self.assertIn("Nothing recorded", again.out)
        self.assertEqual(len(self.meta()["reviews"]), 1)


class ReportingTests(TempRootCase):
    def setUp(self):
        super().setUp()
        self.new_and_finish()
        self.new_and_finish("15", "3sum", "--difficulty", "Medium", "--pattern", "two-pointers")
        self.ok("new", "70", "climbing-stairs", "--pattern", "dp")

    def test_list_filters(self):
        self.assertIn("3 problem(s)", self.ok("list").out)
        out = self.ok("list", "--difficulty", "medium").out
        self.assertIn("3sum", out)
        self.assertNotIn("Two Sum", out)
        self.assertIn("Climbing Stairs", self.ok("list", "--status", "in-progress").out)
        self.assertIn("2 problem(s)", self.ok("list", "--pattern", "arrays").out)
        self.assertIn("No problems match", self.ok("list", "--status", "due").out)
        self.assertIn("2 problem(s)", self.ok("list", "--status", "due", today="2026-12-21").out)

    def test_random_is_repeatable_and_only_completed(self):
        picks = {self.ok("random", "--seed", str(s)).out.splitlines()[0] for s in range(10)}
        self.assertTrue(all("Climbing" not in p for p in picks))
        self.assertEqual(self.ok("random", "--seed", "3").out, self.ok("random", "--seed", "3").out)
        self.assertIn("3sum", self.ok("random", "--pattern", "two-pointers").out)
        self.assertEqual(self.lc("random", "--difficulty", "hard").code, 1)

    def test_stats(self):
        out = self.ok("stats").out
        self.assertIn("Unique problems solved: 2   (in progress: 1)", out)
        self.assertIn("Easy 1, Medium 1, Hard 0", out)

    def test_test_command(self):
        self.assertIn("All 2 problems passed", self.ok("test").out)
        self.ok("test", "15")
        (self.problem_dir("0015-3sum") / "test_solution.py").write_text(FAILING_TESTS, encoding="utf-8")
        result = self.lc("test")
        self.assertEqual(result.code, 1)
        self.assertIn("FAIL  0015 3sum", result.out)

    def test_test_with_no_tests_fails(self):
        (self.problem_dir() / "test_solution.py").write_text("import unittest\n", encoding="utf-8")
        result = self.lc("test", "1")
        self.assertEqual(result.code, 1)
        self.assertIn("No tests ran", result.out)


class SyncTests(TempRootCase):
    def test_creates_pattern_notes_and_missing_files_without_overwriting(self):
        folder = self.root / "problems" / "0020-valid-parentheses"
        folder.mkdir(parents=True)
        (folder / "solution.py").write_text("# mine\n", encoding="utf-8")
        check = self.lc("sync", "--check")
        self.assertEqual(check.code, 1)
        self.assertFalse((folder / "metadata.json").exists())  # --check changes nothing
        self.ok("sync")
        self.assertEqual((folder / "solution.py").read_text(encoding="utf-8"), "# mine\n")
        self.assertTrue((folder / "metadata.json").exists() and (folder / "notes.md").exists())
        self.assertEqual(self.meta("0020-valid-parentheses")["title"], "Valid Parentheses")
        for slug in PATTERNS:
            text = (self.root / "patterns" / f"{slug}.md").read_text(encoding="utf-8")
            for section in ("Recognition signals", "Approaches", "Complexity", "Edge cases",
                            "Common mistakes", "Related problems"):
                self.assertIn(f"## {section}", text)
        notes = self.root / "patterns" / "stack.md"
        notes.write_text("my notes\n", encoding="utf-8")
        self.ok("sync")
        self.assertEqual(notes.read_text(encoding="utf-8"), "my notes\n")
        self.ok("sync", "--check")

    def test_reports_invalid_metadata(self):
        self.ok("new", "1", "two-sum")
        meta = self.meta()
        meta["status"] = "done"
        self.write_meta(meta)
        result = self.lc("sync")
        self.assertEqual(result.code, 1)
        self.assertIn("'status' must be one of", result.err)


class ParserTests(unittest.TestCase):
    def test_help_lists_commands(self):
        text = cli.build_parser().format_help()
        for command in ("new", "test", "finish", "review", "stats", "random", "list", "sync"):
            self.assertIn(command, text)


if __name__ == "__main__":
    unittest.main()
