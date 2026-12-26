"""Fixed vocabularies and settings shared by every module."""
from __future__ import annotations

SCHEMA_VERSION = 1
ID_WIDTH = 4  # problems/0001-two-sum

PROBLEMS_DIR = "problems"
PATTERNS_DIR = "patterns"
README = "README.md"
CONFIG_FILE = "lc.config.json"

SOLUTION_FILE = "solution.py"
TEST_FILE = "test_solution.py"
NOTES_FILE = "notes.md"
METADATA_FILE = "metadata.json"
PROBLEM_FILES = (SOLUTION_FILE, TEST_FILE, NOTES_FILE, METADATA_FILE)

DIFFICULTIES = ("Easy", "Medium", "Hard")
STATUSES = ("in-progress", "completed")
ASSISTANCE = ("independent", "hints", "solution")
REVIEW_RESULTS = ("pass", "fail")
CONFIDENCE_MIN, CONFIDENCE_MAX = 1, 5

# Days until the next review for each stage. A successful review moves to the
# next stage (capped at the last one); a failed review goes back to stage 0.
REVIEW_INTERVALS = (1, 3, 7, 14, 30)

# Pattern slug -> display title. The order here is the order used in the README.
PATTERNS = {
    "arrays-hashing": "Arrays & Hashing",
    "two-pointers": "Two Pointers",
    "sliding-window": "Sliding Window",
    "stack": "Stack",
    "binary-search": "Binary Search",
    "linked-list": "Linked List",
    "trees": "Trees",
    "tries": "Tries",
    "heaps": "Heap / Priority Queue",
    "backtracking": "Backtracking",
    "graphs": "Graphs",
    "dynamic-programming": "Dynamic Programming",
    "greedy": "Greedy",
    "intervals": "Intervals",
    "bit-manipulation": "Bit Manipulation",
    "math-geometry": "Math & Geometry",
}

# Shorthands accepted on the command line (normalised to the slugs above).
PATTERN_ALIASES = {
    "arrays": "arrays-hashing",
    "array": "arrays-hashing",
    "hashing": "arrays-hashing",
    "hash-map": "arrays-hashing",
    "linked-lists": "linked-list",
    "tree": "trees",
    "trie": "tries",
    "heap": "heaps",
    "priority-queue": "heaps",
    "graph": "graphs",
    "dp": "dynamic-programming",
    "bits": "bit-manipulation",
    "math": "math-geometry",
    "geometry": "math-geometry",
}

# Marker left in scaffolded files; `finish` refuses while it is still present
# in solution.py / test_solution.py and warns about it in notes.md.
SCAFFOLD_MARKER = "lc:scaffold"
