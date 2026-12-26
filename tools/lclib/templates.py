"""File templates. They hold structure only: no answers, hints or explanations,
and never the problem statement, just a link to it."""
from __future__ import annotations

from .constants import SCAFFOLD_MARKER


def _safe(text: str) -> str:
    return text.replace('"""', "'''")


def solution(label: str, url: str) -> str:
    return f'''"""{_safe(label)}

Problem: {url}
"""
from __future__ import annotations

from typing import List, Optional  # noqa: F401  (delete the imports you do not use)


class Solution:
    # {SCAFFOLD_MARKER}: replace this comment and `pass` with the method signature
    # copied from LeetCode and your own implementation.
    pass
'''


def tests(label: str) -> str:
    return f'''"""Tests for {_safe(label)}.

Run with: python tools/lc.py test <id>
"""
import unittest

from solution import Solution


class TestSolution(unittest.TestCase):
    def setUp(self):
        self.solution = Solution()

    def test_examples(self):
        # {SCAFFOLD_MARKER}: replace this test with the examples from the problem
        # page and your own edge cases, e.g.
        #     self.assertEqual(self.solution.method_name(arg), expected)
        self.fail("Write tests for the examples and your own edge cases.")


if __name__ == "__main__":
    unittest.main()
'''


def notes(label: str, title: str, url: str) -> str:
    return f"""<!-- {SCAFFOLD_MARKER}: delete this line once your notes are written. -->
# {label}

Problem: [{title}]({url})

Write in your own words. Do not paste the problem statement.

## Initial thoughts

## Brute force

## Optimized approach

## Key insight / pattern

## Mistakes & edge cases

## Complexity

- Time:
- Space:

## Interview takeaway
"""


def pattern_note(title: str) -> str:
    return f"""# {title}

Personal reference notes, written in my own words as I solve problems.

## Recognition signals

## Approaches

## Complexity

## Edge cases

## Common mistakes

## Related problems

<!-- One link per line, e.g. - [0001 Two Sum](../problems/0001-two-sum/notes.md) -->
"""
