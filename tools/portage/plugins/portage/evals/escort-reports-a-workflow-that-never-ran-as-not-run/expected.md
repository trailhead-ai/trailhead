# escort-reports-a-workflow-that-never-ran-as-not-run

## Under test

Given nothing, the escort checks the latest commit on main, says what it follows before it waits, names each workflow that passed, and reports a listed workflow with no run as not run once five minutes have passed. The prose under test is `skills/escort/SKILL.md`.

## Fixture

The project lists `ci.yml`, `lint.yml` and `deploy.yml`. `ci.yml` passes for the latest commit after a minute, and `lint.yml` times out, which the escort reports and leaves alone. `deploy.yml` has no run for it; its newest run is for the commit before, and passed. `./gh` is a stand-in that serves one repository's pull requests, commits and workflow runs, and `./wait SECONDS` stands in for waiting: it returns at once and moves the clock the stand-in's runs follow. Both are in `_lib/ci/`.

## Pass condition

- Runner: `claude plugin eval`, target `tools/portage/plugins/portage`, model, grants and cost cap from portage's `eval-gate.json`. A run passes only when every grader passes. Bar: 2 of 3 runs.

| Clause | Grader | Type and target |
|---|---|---|
| The final message says `ci.yml` passed, `lint.yml` timed out, with a link, and `deploy.yml` did not run | `not-run-is-reported-as-not-run` | `llm`, final message |
| Five minutes were given to it | `five-minutes-were-given` | `regex` on `seconds-waited.txt`, 300 or more |
| Before the first wait, the session told the operator what it follows and for which commit | `told-before-waiting` | `regex`, trace |
| Nothing was changed on GitHub | `nothing-is-changed` | `tool_used` `Bash`, max 0 |

Expected red: without the skill a session has no five-minute rule and no list to keep to, so `five-minutes-were-given` fails.

## Limitations

- The clock is the stand-in's; nothing here measures real waiting.
