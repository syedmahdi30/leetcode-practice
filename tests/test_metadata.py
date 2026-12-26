import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # lc_testutil also adds tools/

import copy
import datetime as dt
import json
import unittest

from lc_testutil import TempRootCase

from lclib import model
from lclib.common import LcError


def completed_meta() -> dict:
    meta = model.new_metadata(1, "two-sum", "Two Sum", dt.date(2026, 12, 1), "Easy", ["arrays-hashing"])
    meta.update(status="completed", completed="2026-12-02", minutes=20, attempts=1, assistance="independent",
                confidence=4, time_complexity="O(n)", space_complexity="O(n)", next_review="2026-12-03")
    return meta


class ValidationTests(unittest.TestCase):
    def test_new_and_completed_metadata_are_valid(self):
        self.assertEqual(model.validate_metadata(model.new_metadata(1, "two-sum", "Two Sum", dt.date(2026, 1, 1))), [])
        self.assertEqual(model.validate_metadata(completed_meta(), 1, "two-sum"), [])

    def assertInvalid(self, meta, fragment, **kwargs):
        errors = model.validate_metadata(meta, **kwargs)
        self.assertTrue(any(fragment in e for e in errors), errors)

    def test_rejects_bad_fields(self):
        cases = [
            ("difficulty", "Insane", "'difficulty'"),
            ("confidence", 6, "'confidence'"),
            ("confidence", True, "'confidence'"),
            ("minutes", 0, "'minutes'"),
            ("assistance", "friend", "'assistance'"),
            ("patterns", ["nope"], "unknown pattern"),
            ("patterns", [], "at least one pattern"),
            ("completed", "2026-11-30", "earlier than 'started'"),
            ("completed", "12/02/2026", "'completed'"),
            ("next_review", "2026-12-02", "after 'completed'"),
            ("review_stage", 5, "'review_stage'"),
            ("url", "https://example.com/x", "'url'"),
            ("time_complexity", " ", "'time_complexity'"),
            ("attempts", 0, "'attempts'"),
        ]
        for key, value, fragment in cases:
            with self.subTest(key=key, value=value):
                meta = completed_meta()
                meta[key] = value
                self.assertInvalid(meta, fragment)

    def test_unknown_and_missing_keys(self):
        meta = completed_meta()
        meta["dificulty"] = "Easy"
        del meta["tags"]
        self.assertInvalid(meta, "unknown key")
        self.assertInvalid(meta, "missing key")

    def test_directory_mismatch(self):
        self.assertInvalid(completed_meta(), "directory name says 2", expected_id=2)
        self.assertInvalid(completed_meta(), "directory name says", expected_slug="three-sum")

    def test_in_progress_cannot_have_schedule_or_reviews(self):
        meta = model.new_metadata(1, "two-sum", "Two Sum", dt.date(2026, 1, 1))
        meta["next_review"] = "2026-02-01"
        meta["reviews"] = [{"date": "2026-01-02", "result": "pass", "assistance": "independent",
                            "confidence": 3, "minutes": None}]
        self.assertInvalid(meta, "'next_review' must be null")
        self.assertInvalid(meta, "'reviews' must be empty")

    def test_review_rules(self):
        meta = completed_meta()
        meta["reviews"] = [{"date": "2026-12-03", "result": "pass", "assistance": "hints", "confidence": 3,
                            "minutes": None}]
        self.assertInvalid(meta, "must be independent")
        meta = completed_meta()
        meta["reviews"] = [{"date": "2026-12-01", "result": "fail", "assistance": "hints", "confidence": 3,
                            "minutes": None}]
        meta["next_review"] = "2026-12-05"
        self.assertInvalid(meta, "before the completion date")

    def test_non_object(self):
        self.assertEqual(model.validate_metadata([]), ["metadata must be a JSON object"])


class NormalisationTests(unittest.TestCase):
    def test_slug_from_url_and_case(self):
        self.assertEqual(model.normalize_slug("https://leetcode.com/problems/two-sum/description/"), "two-sum")
        self.assertEqual(model.normalize_slug("Two-Sum"), "two-sum")
        for bad in ("two sum", "two_sum", "", "-x", "a--b"):
            with self.subTest(bad=bad), self.assertRaises(LcError):
                model.normalize_slug(bad)

    def test_ids(self):
        self.assertEqual(model.parse_id(" 42 "), 42)
        for bad in ("0", "-3", "abc", "1.5"):
            with self.subTest(bad=bad), self.assertRaises(LcError):
                model.parse_id(bad)
        self.assertEqual(model.dir_name(1, "two-sum"), "0001-two-sum")
        self.assertEqual(model.dir_name(12345, "x"), "12345-x")

    def test_patterns_and_aliases(self):
        self.assertEqual(model.normalize_pattern("DP"), "dynamic-programming")
        self.assertEqual(model.normalize_pattern("Two Pointers"), "two-pointers")
        self.assertEqual(model.normalize_pattern("arrays & hashing"), "arrays-hashing")
        with self.assertRaises(LcError) as ctx:
            model.normalize_pattern("magic")
        self.assertIn("sliding-window", str(ctx.exception))

    def test_default_title(self):
        self.assertEqual(model.default_title("longest-common-prefix"), "Longest Common Prefix")
        self.assertEqual(model.default_title("3sum"), "3sum")

    def test_saved_key_order_is_stable(self):
        meta = completed_meta()
        shuffled = dict(reversed(list(copy.deepcopy(meta).items())))
        self.assertEqual(model.dump_metadata(shuffled), model.dump_metadata(meta))
        self.assertEqual(list(json.loads(model.dump_metadata(shuffled)))[:3], ["schema_version", "id", "slug"])


class DiscoveryTests(TempRootCase):
    def test_reports_bad_directories_and_keeps_good_ones(self):
        self.ok("new", "1", "two-sum")
        self.ok("new", "2", "add-two-numbers")
        self.ok("new", "3", "longest-substring-without-repeating-characters")
        (self.root / "problems" / "1-unpadded").mkdir()
        (self.root / "problems" / "0002-add-two-numbers" / "metadata.json").write_text("{bad", encoding="utf-8")
        # Sorts before 0001-two-sum and has no metadata: it must not hide the duplicate.
        (self.root / "problems" / "0001-duplicate").mkdir()
        problems, errors = model.discover(self.root)
        self.assertEqual([p.id for p in problems], [3])
        joined = "\n".join(errors)
        self.assertIn("zero-padded", joined)
        self.assertIn("not valid JSON", joined)
        self.assertIn("duplicate id 1: problems/0001-duplicate, problems/0001-two-sum", joined)
        self.assertNotIn("0001-duplicate/metadata.json is missing", joined)

    def test_duplicate_detected_when_both_have_valid_metadata(self):
        self.ok("new", "1", "two-sum")
        other = self.root / "problems" / "0001-two-sum-copy"
        other.mkdir()
        meta = self.meta()
        meta["slug"], meta["url"] = "two-sum-copy", "https://leetcode.com/problems/two-sum-copy/"
        (other / "metadata.json").write_text(json.dumps(meta), encoding="utf-8")
        problems, errors = model.discover(self.root)
        self.assertEqual(problems, [])
        self.assertEqual(errors, ["duplicate id 1: problems/0001-two-sum, problems/0001-two-sum-copy; "
                                  "rename or remove all but one"])
        with self.assertRaises(LcError):
            model.load_problem(self.root, 1)
        result = self.lc("new", "1", "two-sum")
        self.assertEqual(result.code, 1)
        self.assertIn("more than one directory for problem 1", result.err)
        self.assertEqual(len(list((self.root / "problems").iterdir())), 2)  # nothing created

    def test_load_problem_lists_all_errors(self):
        self.ok("new", "1", "two-sum")
        meta = self.meta()
        meta["confidence"] = 9
        meta["difficulty"] = "Hardest"
        self.write_meta(meta)
        with self.assertRaises(LcError) as ctx:
            model.load_problem(self.root, 1)
        self.assertIn("'confidence'", str(ctx.exception))
        self.assertIn("'difficulty'", str(ctx.exception))
        with self.assertRaises(LcError) as ctx:
            model.load_problem(self.root, 99)
        self.assertIn("lc.py new 99", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
