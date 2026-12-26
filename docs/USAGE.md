# Usage guide

Everything runs through `python tools/lc.py <command>`. It uses only the Python standard library
(Python 3.9+) and `git`. It makes no network calls except `ls-remote` and `push` during `--push`.

## Layout

```
problems/0001-two-sum/
  solution.py        your solution (scaffold has no method, no answer)
  test_solution.py   unittest tests; the scaffold fails on purpose until you write real ones
  notes.md           your notes; links to the problem, never copies the statement
  metadata.json      the single source of truth for tracking
patterns/<pattern>.md  your notes per pattern (16 templates)
tools/lc.py            the CLI (code in tools/lclib/)
tests/                 tests for the CLI
lc.config.json         remote/branch used by --push
```

## Commands

| Command | What it does |
| --- | --- |
| `new <id> <slug>` | Scaffold the folder. Slug may be a LeetCode URL. Options: `--title`, `--difficulty`, `--pattern` (repeatable or comma-separated), `--tag`. Refuses if the id or slug already exists. |
| `test [<id>]` | Run one problem's tests, or every completed problem's tests (each in its own process). |
| `finish <id>` | Refuses while the scaffold placeholders remain, runs the tests, then asks for title, difficulty, patterns, tags, date, minutes, attempts, assistance, confidence and time/space complexity (with re-prompting on bad input). Saves metadata, schedules the first review for tomorrow, regenerates README. Every prompt has a flag (`--minutes 25 --assistance hints ...`). With no terminal input, defaults are used where one exists. `--amend` corrects a completed problem without touching its reviews. `--skip-tests` skips the test run. |
| `finish <id> --push` | Same, then commits **only** this problem's four files plus the README dashboard, and pushes. See below. |
| `review` | List reviews due today in priority order, plus the next 7 days (`--upcoming N`). |
| `review <id>` | Record a review: `pass` (solved correctly with no help) or `fail`, plus assistance, confidence, minutes. Reschedules. `--push` works as for finish (commit message `review: 0001 Two Sum (pass)`). |
| `stats` | Totals, difficulty split, independent vs assisted, reviews, due today, per pattern. |
| `random` | Random completed problem to re-solve (`--difficulty`, `--pattern`, `--seed`). |
| `list` | Table of problems (`--difficulty`, `--pattern`, `--status in-progress|completed|due`). |
| `sync` | Validate every metadata file, create missing template files (never overwrites), refresh README. `sync --check` changes nothing and exits 1 on errors or a stale README (used by CI). |

Pattern names: `arrays-hashing, two-pointers, sliding-window, stack, binary-search, linked-list, trees,
tries, heaps, backtracking, graphs, dynamic-programming, greedy, intervals, bit-manipulation,
math-geometry`. Short forms like `dp`, `heap`, `trie` and `arrays` are accepted.

## Spaced repetition

Intervals are 1, 3, 7, 14 and 30 days. Finishing a problem schedules a review for the next day. A pass
moves the problem to the next interval, and it stays at 30 days once there. A fail resets it to 1 day.
A review that needed hints or a solution counts as a fail. Reviews are stored in `reviews` and never
count as solves.

Due list priority: `5` if the latest attempt was not independent, plus `2 × (5 − confidence)`, plus
days overdue (capped at 14). Ties go to the earliest due date, then the lowest id.

## README dashboard

The README dashboard is generated from metadata between `<!-- lc:dashboard:start/end -->`. Text
outside the markers is yours. Only the "Reviews due (as of DATE)" snapshot depends on the date.
That date is written into the README, and `sync --check` re-renders at the recorded date. A snapshot
that is merely old is therefore not treated as drift, but a metadata edit without regeneration is.
Every count comes from metadata, and each problem counts once.

## `--push` safety

`--push` checks everything **before** writing anything. It refuses to run, and changes nothing, if:

- the repo is detached, mid-merge or mid-rebase, or the folder is not the repo root;
- the configured remote is missing;
- the remote branch tip (read live with `git ls-remote`) is missing, unreadable, or not exactly
  your HEAD. This covers unpushed local commits, a remote that is ahead, and diverged branches;
- one of this problem's files is partially staged, i.e. staged content differs from both HEAD and
  the file;
- `README.md` has staged changes;
- another problem's `metadata.json` differs from HEAD. It would otherwise leak into the README
  dashboard commit.

It then builds the commit in a temporary index. The committed files are this problem's
`solution.py`, `test_solution.py`, `notes.md` and `metadata.json`, plus `README.md`. The committed
README is the README at HEAD with only the dashboard replaced, so your other README edits stay
uncommitted in the working tree. Your staged and unstaged work elsewhere is untouched. Right
before pushing, it checks the remote tip again against the new commit's parent, then pushes that
one commit. It never force pushes.

### Limitations

- **No commit hooks, possibly no signing.** The commit is made with `git commit-tree` and
  `git update-ref`, not `git commit`, so `pre-commit`, `commit-msg` and other commit hooks do not
  run. Signing settings may not apply as they do for `git commit` (for example signing set up
  through a hook or a GUI). If you rely on hooks or signed commits, use the manual route below.
- **A failed push leaves a local commit.** This happens if the remote moved after the check, or on
  a network or auth error. Nothing is lost, and the error explains how to proceed:
  `git pull --rebase origin main` then `git push origin main`. To undo the commit instead, run
  `git reset --soft HEAD~1`, which keeps the changes.
- The remote branch must already exist. Do the first push yourself (`git push -u origin main`).
- Only the four standard files are committed. Other files in the problem folder are listed but left
  alone.
- `ls-remote` needs network access and credentials for the remote, just like `git push`.

### Safe manual alternative

Run `finish` without `--push`, review the changes, and commit with normal git, which runs hooks and
signing:

```sh
python tools/lc.py finish 1
git status
git add problems/0001-two-sum/ README.md
git diff --cached               # check only this problem and the dashboard are staged
git commit -m "solve: 0001 Two Sum"
git push                        # never --force
```

## Assumptions and limitations

- No LeetCode API: titles come from the slug (`--title` to correct), difficulty is entered by hand,
  and problem statements are never fetched or copied.
- Dates are your local calendar day. `LC_TODAY=YYYY-MM-DD` overrides it, for back-filling or tests.
- Solutions are Python, in a `Solution` class tested with `unittest`. Tests import `solution` from
  the problem folder.
- Metadata must stay valid JSON with the documented keys. Unknown keys are rejected to catch typos.
  Run `sync` after hand edits.
- The README keeps the 12 most recent weeks and months of activity, the 15 soonest reviews and the
  10 latest completions. The full table lists every problem.
- CI (`.github/workflows/tests.yml`) runs the CLI tests, `sync --check` and every completed
  problem's tests on Linux, macOS and Windows.
