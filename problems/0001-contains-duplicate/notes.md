<!-- lc:scaffold: delete this line once your notes are written. -->
# 0001. Contains Duplicate

Problem: [Contains Duplicate](https://leetcode.com/problems/contains-duplicate/)

Write in your own words. Do not paste the problem statement.

## Initial thoughts
- Wasn't too difficult, only had to find a duplicate in the array.

## Brute force
- Compare each index with all other indexes and repeat

## Optimized approach
- Create a hash set and add each index in nums into the set and have an if condition ready to check if the index has already been seen.

## Key insight / pattern
Using a hash set rather than just comparing all the numbers in a array to save time comp.

## Mistakes & edge cases
Most mistakes were syntax and negative numbers were an edge case but they all passed.

## Complexity

- Time: O(n)
- Space: O(n)

## Interview takeaway
- If Im comparing to numbers in an array, use a hash set to find duplicates. 