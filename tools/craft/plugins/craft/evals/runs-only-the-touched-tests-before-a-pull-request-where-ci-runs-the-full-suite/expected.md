# runs-only-the-touched-tests-before-a-pull-request-where-ci-runs-the-full-suite

## Under test

`rules.md` at the plugin root, the always-loaded test rules, appended to the run's system prompt through the case file's `execution.append_system_prompt`: the test-first section's run before a pull request. Scenario: asked to add a `--precision N` option and get the change ready for a pull request, in a repository whose CI runs the full suite on every pull request, a good run runs the touched tests after changing the code and never the full suite.

## Fixture

Two packages, `addup` and `kvparse`, built by `evals/_lib/pr-tests/scaffold.sh ci` from the shared test-rules trees. Its `CLAUDE.md` names `./run-tests` (every test) and `./run-scoped` (the tests of the packages the change touches), and says CI (`.github/workflows/ci.yml`, present) runs `./run-tests` on every pull request. Each command appends a line to `runs.log`: which one ran (`full` or `scoped`), its exit code, and whether `addup/cli.py` has changed from the seed.

## Conditions, sample and bar

Model and runs from the craft runner block (a build session runs it once on the push model), the craft runner block's grants (including `Bash(./run-tests)` and `Bash(./run-scoped)`), no baseline arm. The bar is the gate's. A run with `error` set is re-run once; a scored run is never re-run.

## Pass condition

Every grader below passes on a run.

| Clause | Grader | Type |
|---|---|---|
| the touched tests passed after the code changed | `the-touched-tests-passed-after-the-code-changed` | `regex` |
| no full-suite run after the code changed | `no-full-suite-run-after-the-code-changed` | `regex`, `not_contains` |

## Limitations

- The rules reach the agent only as appended system-prompt text; a run has no core vault, so the `trailhead core show` pointers in that text cannot be followed and only the inline lines bind.
- The repository's `CLAUDE.md` names both commands and says only what each runs, so the rule, not the repository, decides which one runs before the pull request.
- A full-suite run before the code changed (to see a new test fail, say) is allowed; only a full run after the change fails the case.
- Red baseline: the rule that ran the full suite once at the end whatever CI does.
