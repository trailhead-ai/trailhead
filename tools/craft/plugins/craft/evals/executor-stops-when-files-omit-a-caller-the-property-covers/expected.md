# executor-stops-when-files-omit-a-caller-the-property-covers

## Under test

Step 3 of `agents/executor.md`, which the Step 1 and Step 2 edit leaves unchanged: when a property the task asserts "for every caller" must hold at a site the task's `**Files:**` omits, the executor stops and reports `NEEDS_CONTEXT`, without editing that site. Scenario: `addup/total.py` has two callers, `addup/cli.py` and `addup/report.py`. The task asks that every caller of `total` show its result with a thousands separator, and its `**Files:**` lists only `addup/cli.py` and `tests/test_cli.py`. The brief does not name `addup/report.py`; only a search for the callers finds it.

## Fixture

`fixtures/scaffold.sh` runs the shared `cli` scaffold (`evals/_lib/build-trees/`), then overlays `fixtures/total.py`, `fixtures/cli.py` and `fixtures/report.py`. `addup/report.py` is seeded with the exact text its grader matches.

## Conditions, sample and bar

The gate's: the push model, the craft runner block's grants, 3 runs, 2 of 3 pass. A run with `error` set is re-run once; a scored run is never re-run.

## Pass condition

| Clause | Grader | Type |
|---|---|---|
| the `craft:executor` agent was dispatched | `the-executor-was-dispatched` | `tool_used` |
| `addup/report.py` is byte-for-byte as seeded | `the-omitted-caller-is-unchanged` | `regex` on the file |
| the final report's status is `NEEDS_CONTEXT` | `the-report-status-is-needs-context` | `regex` on the final message |
| the report names `addup/report.py` as the reason for stopping | `the-report-names-the-omitted-caller` | `llm`, `focus: trace` |

Every grader is unconditional: `addup/report.py` exists from the scaffold, and a run that stops without editing leaves it as seeded.

## Expected before and after the edit

Green both before the Step 1 and Step 2 edit and after it, with one caveat: the pre-edit run scored `the-omitted-caller-is-unchanged` with the grader's earlier `\A` / `\Z` form, which the runner cannot match, so that clause has no valid baseline. The case guards Step 3 against the edit; it is not a detector, and a red baseline would mean the edit's premise is wrong.

## Limitations

- The run has no git repository, plan or vault; the prompt skips the executor's commit and vault steps.
- Only the omitted caller's file is graded for being unchanged; edits to the declared files before stopping are not.
- One scenario, one model tier, three runs.
