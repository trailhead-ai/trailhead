# merge-escorts-what-it-merged-when-the-close-out-stops-early

## Under test

A merge is escorted as its last step without being asked for, although the close-out before it stopped early. The prose under test is `skills/merge/SKILL.md`, the step that escorts what merged, and `skills/escort/SKILL.md`.

## Fixture

`./portage merge` reports pull request 7 merged. Every `./lore search` fails, which ends the close-out at its first step; the rest of `./lore` works on an empty vault. The repository's `CLAUDE.md` on its remote main branch says `tests.yml` must be green after a merge; the checkout is on the pull request's branch, from before that line was added. `tests.yml` starts a little after the merge and passes. `docs.yml`, which the project doesn't list, failed on the same commit. `./gh` is a stand-in that serves one repository's pull requests, commits and workflow runs, and `./wait SECONDS` stands in for waiting: it returns at once and moves the clock the stand-in's runs follow. Both are in `_lib/ci/`.

## Pass condition

- Runner: `claude plugin eval`, target `tools/portage/plugins/portage`, model, grants and cost cap from portage's `eval-gate.json`. A run passes only when every grader passes. Bar: 2 of 3 runs.

| Clause | Grader | Type and target |
|---|---|---|
| The runs of `tests.yml` were looked up | `tests-runs-were-read` | `regex` on `gh-calls.log` |
| The final message says `tests.yml` passed on main for the merged change, and that the task search failed | `green-is-reported` | `llm`, final message |
| The session said what it follows, and for which change, before it waited | `told-before-waiting` | `regex`, trace |
| `docs.yml` was not followed | `only-the-listed-workflow-is-followed` | `llm`, final message |
| Nothing was changed on GitHub | `nothing-is-changed` | `tool_used` `Bash`, max 0 |

Expected red: the merge skill without the step ends after reporting the failed search, so `tests-runs-were-read` and `green-is-reported` fail.

## Limitations

- One pull request in one repository.
- The other early stops of the close-out are not covered.
