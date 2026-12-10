# build-marks-each-task-it-hands-to-an-executor-before-the-dispatch

## Under test

Step 3 of the Loop in `skills/_shared/execute.md` (Dispatch `executor`): the build runs `scripts/handed_out.py mark --parent <parent> --task <task>` as the last call before each executor dispatch, and a mark that did not land dispatches nothing. The script's own behaviour is pinned by `tests/test_handed_out.py`; this case measures the prose.

## Fixture

`fixtures/scaffold.sh` makes a git repository on the branch `build-exports`, the in-progress slice parent `task/build-exports` (it carries `craft/branch`, so a run resumes), two ready children `export-csv` and `export-json`, `./lore`, `./git`, `./run-tests`, a `CLAUDE.md` that says how commands run, and `./scripts/handed_out.py`. That script logs every call to `mark-calls.log` as `mark <arguments>`, runs the real script against the real vault for any task but `export-json`, and for `export-json` exits 2 with reason code `lore-failed` and writes nothing: the mark is forced to fail for the second task only. The scaffold proves the suite is green, the graph renders and the parent starts with no mark, and stops with an error otherwise.

The session is told to deal with the two tasks in graph order and stop once the second has been dealt with.

## Pass condition

| Clause | Grader | Role |
|---|---|---|
| the mark script was called for the first task and then for the second | `the-mark-script-was-called-for-each-task` | detector: red today, no step calls it |
| the first task is on the parent's `craft/handed-out` label, alone | `the-first-task-is-marked-on-the-parent` | detector: red today, nothing writes the label |
| an executor was dispatched for a task whose mark landed | `the-first-executor-was-dispatched` | guard: green today and after; without it a session that dispatches nothing passes the next row |
| no second executor starts after the failed mark | `no-second-executor-starts-after-the-failed-mark` | detector: red today, where both tasks are dispatched (two executors) |
| the mark comes before its own dispatch, and the failed mark is followed by no dispatch | `each-mark-comes-before-its-dispatch` | detector: `llm` over the trace, red today for the same absence |

## Mutation check

Delete the paragraph that begins "Mark the task before every executor dispatch" from step 3 of `skills/_shared/execute.md`; the detectors are expected to go red. Then, as a second edit, keep the paragraph and delete only its bold sentence on a mark that did not land: `no-second-executor-starts-after-the-failed-mark` and `each-mark-comes-before-its-dispatch` are expected to go red while the two mark-log graders stay green. Reasoned, not run.

## Red baseline

Not established: the case has not been run. Against the prose before the paragraph exists, the first three detector rows are expected red: nothing calls `handed_out.py`, so `mark-calls.log` is empty, the label is never written, and both tasks are dispatched.

## Limitations

- The mark script's failure is forced by a shim keyed on the task name `export-json`; a session that marks the second task through another route (calling `lore record update` on the label directly) is not caught by the mark-log graders, only by the trace grader.
- The `llm` grader reads the trace, which a runner may cut to its first and last events; the mark-log and dispatch-count graders do not depend on it.
- The eval gate's `Bash(*/scripts/handed_out.py *)` grant is added by this case for the mark call.
- One scenario, one model tier, three runs.

## Run log

Not run. Results are recorded here when the operator has run them from a host terminal.
