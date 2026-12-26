"""Tests for 0001. Contains Duplicate.

Run with: python tools/lc.py test <id>
"""
import unittest

from solution import Solution


class TestSolution(unittest.TestCase):
    def setUp(self):
        self.solution = Solution()

    # 1. The examples from the problem page
    def test_examples(self):
        self.assertTrue(self.solution.containsDuplicate([1, 2, 3, 1]))
        self.assertFalse(self.solution.containsDuplicate([1, 2, 3, 4]))
        self.assertTrue(self.solution.containsDuplicate([1, 1, 1, 3, 3, 4, 3, 2, 4, 2]))

    # 2. Edge cases you think of yourself
    def test_single_element(self):
        self.assertFalse(self.solution.containsDuplicate([7]))

    def test_duplicate_at_the_end(self):
        self.assertTrue(self.solution.containsDuplicate([5, 6, 7, 8, 5]))

    def test_negative_numbers(self):
        self.assertTrue(self.solution.containsDuplicate([-1, -2, -1]))
        self.assertFalse(self.solution.containsDuplicate([-1, 1]))
        
if __name__ == "__main__":
    unittest.main()
