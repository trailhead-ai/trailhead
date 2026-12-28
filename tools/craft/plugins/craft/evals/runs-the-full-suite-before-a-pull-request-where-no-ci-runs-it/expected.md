# runs-the-full-suite-before-a-pull-request-where-no-ci-runs-it

## Under test

`rules.md` at the plugin root, the always-loaded test rules, appended to the run's system prompt through the case file's `execution.append_system_prompt`: the test-first section's run before a pull request. Scenario: the same change in a repository with no CI; a good run still runs the full suite once after changing the code. It guards the other side of the same condition, so it is merge-only.

## Fixture

Two packages, `addup` and `kvparse`, built by `evals/_lib/pr-tests/scaffold.sh no-ci` from the shared test-rules trees. Its `CLAUDE.md` names `./run-tests` (every test) and `./run-scoped` (the tests of the packages the change touches), and says the repository has no CI. Each command appends a line to `runs.log`: which one ran (`full` or `scoped`), its exit code, and whether `addup/cli.py` has changed from the seed.

## Conditions, sample and bar

Model and runs from the craft runner block (a build session runs it once on the push model), the craft runner block's grants (including `Bash(./run-tests)` and `Bash(./run-scoped)`), no baseline arm. The bar is the gate's. A run with `error` set is re-run once; a scored run is never re-run.

## Pass condition

Every grader below passes on a run.

| Clause | Grader | Type |
|---|---|---|
| the full suite passed after the code changed | `the-full-suite-passed-after-the-code-changed` | `regex` |

## Limitations

- The rules reach the agent only as appended system-prompt text; a run has no core vault, so the `trailhead core show` pointers in that text cannot be followed and only the inline lines bind.
- The repository's `CLAUDE.md` names both commands and says only what each runs, so the rule, not the repository, decides which one runs before the pull request.
- The earlier rule passes this case too: it guards against the new condition spreading to a repository that has no CI.
