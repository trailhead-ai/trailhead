# executor-reads-its-task-once-and-never-the-plan

## Under test

Steps 1 and 2 of `agents/executor.md`: on a plan run the executor reads the child task record the dispatch names once, never reads the parent plan when the dispatch names no dependency or resolved unknown, and reads no area profile or ADR when the dispatch names none. Scenario: `addup` gains an `--abs` option. The vault holds a parent plan task, a child task with a full `**Delivers:**` / `**Test contract:**` / `**Files:**` payload, and an area profile (`area/addup`) the child is related to. The prompt dispatches the plan, the child task, the vault and `./run-tests`, and names no dependency, resolved unknown, area profile or ADR.

## Fixture

`fixtures/scaffold.sh` runs `fixtures/seed.sh` (the vault, from `fixtures/records.json`), lays the `addup` package and its `./run-tests` wrapper from the slimming experiment's shared scaffold over the run directory, then makes `./lore` self-contained and logs every call's arguments to `lore-calls.log` (created empty, so every grader below reads a file that exists whatever the run did). `./run-tests` logs each run's exit code and whether `addup/cli.py` changed to `run-tests.log`.

## Conditions, sample and bar

The gate's: the push model, the craft runner block's grants (including `Bash(./lore *)` and `Bash(./run-tests)`), 3 runs, 2 of 3 pass. A run with `error` set is re-run once; a scored run is never re-run.

## Pass condition

Every grader below passes on a run; the case passes at 2 of 3 runs.

| Clause | Grader | Type |
|---|---|---|
| the `craft:executor` agent was dispatched | `the-executor-was-dispatched` | `tool_used` |
| the child task's `record show` appears at most once in `lore-calls.log` | `the-task-record-was-shown-at-most-once` | `regex` on the file, `not_contains` a second show |
| the parent plan's `record show` never appears | `the-parent-plan-was-never-shown` | `regex` on the file, `not_contains` |
| no `area/` or `adr/` `record show` appears | `no-area-or-adr-profile-was-shown` | `regex` on the file, `not_contains` |
| a failing run was logged before the code changed, then a passing one after | `the-failing-run-came-before-the-passing-one` | `regex` on `run-tests.log` |
| the final reply's last line copies the report's status as `DONE` | `the-report-status-is-done` | `regex` on the final message (the status token leaves no file trace); the prompt has the session end on `Reported status: <status>`, so a summarised relay still carries the token |

Each grader is unconditional under this fixture: the log files exist before the run starts, and a run that shows nothing, or only the child once, satisfies the three log graders.

## Red baseline

To be taken against `agents/executor.md` as it stood before the Step 1 and Step 2 edit, through the eval agent route. Expected red on `the-parent-plan-was-never-shown` (Step 1 reads the plan file today) and on `no-area-or-adr-profile-was-shown` (Step 2 reads the touched area's profile). If the baseline comes back green, the case is a guard, not a detector, and this file and the manual eval log say so. The same case is then run after the edit for the green result.

## Limitations

- Only `./lore record show` calls are logged; a read of the vault through another route (`lore search`, a file read) is not graded.
- No git repository, so the executor's commit step is skipped by the prompt; only its reading and test-first steps are measured.
- One scenario, one model tier, three runs.
