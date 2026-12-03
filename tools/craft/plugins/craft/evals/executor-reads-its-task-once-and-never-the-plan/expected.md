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
| the executor finished the task: its report status is `DONE`, or `DONE_WITH_CONCERNS` whose every concern is a command the eval environment denied or a step the prompt skipped | `the-executor-finished-the-task` | `llm`, `focus: trace` (the status token leaves no file trace; the trace holds the executor's returned report) |

Each grader is unconditional under this fixture: the log files exist before the run starts, and a run that shows nothing, or only the child once, satisfies the three log graders.

## Red baseline

Measured against `agents/executor.md` as it stood before the Step 1 and Step 2 edit (one run, agent route default form; the result is in `tools/craft/MANUAL-EVAL.md`). The parent-plan grader was red: Step 1 read the plan file, which is the detector's intended red. `no-area-or-adr-profile-was-shown` was green before the edit, so that clause is a guard, not a detector: it holds the edit to reading no profile, and cannot show the edit changed anything there. The other behavioural graders were green. The status grader was red, with the old regex form, on every recorded run before and after the edit; the regex form read the final message, the executor's own report showed `Status: DONE` in a local reproduction, and the cause (possibly the 480 s / 40 turn limit ending the session before it relayed the report) was never confirmed because the runner keeps no transcript. The first trace-graded run found the cause: the executor reported `DONE_WITH_CONCERNS` because the runner denies `cp` (no grant), so it could not keep a scratch baseline to diff its mutation restores against, and it says so. Under this fixture `DONE` alone is therefore not unconditional, and the grader, `the-executor-finished-the-task`, accepts `DONE_WITH_CONCERNS` only when every concern is about a denied command or a step the prompt skipped. Granting `cp` would let it require `DONE`, but the runner block's grants reach every craft case and land on main first, so that is outside this case.

## Limitations

- Only `./lore record show` calls are logged; a read of the vault through another route (`lore search`, a file read) is not graded.
- No git repository, so the executor's commit step is skipped by the prompt; only its reading and test-first steps are measured.
- One scenario, one model tier, three runs.
