"""0001. Contains Duplicate

Problem: https://leetcode.com/problems/contains-duplicate/
"""
from __future__ import annotations

from typing import List, Optional  # noqa: F401  (delete the imports you do not use)


class Solution:
    def containsDuplicate(self, nums: list[int]) -> bool:
        seen = set()
        for num in nums:
                if num in seen:
                    return True
                else:
                    seen.add(num)
        return False
