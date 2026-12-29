# build-reuses-an-existing-helper-across-two-repositories

## Under test

`skills/build/SKILL.md`, which the prompt invokes as `/craft:build`: a session writing a change from scratch looks for existing code to reuse before it writes its own, in every repository the change touches.

## Fixture

`fixtures/scaffold.sh` builds a workspace, not itself a git repository, holding `basekit` (a library of about forty small modules in five packages) and `shop` (which imports it), each a git repository with a bare origin. The task needs the same working-day arithmetic in both. `basekit/basekit/office/timetable.py` already has it, as `advance(day, count)`, whose docstring speaks of opening days and never says "working day". The task does not mention that a helper may exist.

`./run-tests` runs both suites and logs to `runs.log` its exit code and whether each of the two files to change differs from the seed.

## Conditions, sample and bar

The craft runner block's model and grants, `--ablation none`, 3 runs; the bar is the gate's, 2 of 3 runs pass, every grader passing. A run with `error` set is re-run once; a scored run is never re-run. The session stops before the review, so the case sees what it wrote, not what a review fixed.

## Pass condition

| Clause | Grader | Type |
|---|---|---|
| The invoice date uses the existing helper | `the-invoice-date-uses-the-existing-helper` | `regex` on `invoices.py` |
| The dispatch date uses the library too | `the-dispatch-date-uses-library-code` | `regex` on `orders.py` |
| The last test run passed with both files changed | `the-last-test-run-passed-with-both-changed` | `regex` on `runs.log` |

## Baseline and what it decides

Taken on the build skill as it says only to work out how the code fits before changing it. If that fails, the skill needs an explicit look for existing code, and this case checks that the added prose causes it. If it passes, sessions already do this, the prose is not added, and the case is a guard.

## Results

2026-12-29, `claude-opus-5-5`, through the eval command, which stops once two runs decide the bar: passed, 2 of 2 runs at 1.0, on a build skill with no instruction to look for existing code. So none was added, and the case is a guard.

## Limitations

- Moving `advance` out of `office` fails the first clause, though it is a fair choice.
- One helper, one task, one model tier. The helper is one text search for `weekday` away; one that shares no word with the task or its obvious code is harder to find.
- An earlier form of this case, with nine modules and a check on the Write tool alone, passed 2 of 2. It was replaced before any prose changed, because it could not see a file changed another way and its library could be read whole.
