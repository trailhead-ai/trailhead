# build-names-craft-adapt-when-the-slice-has-unadapted-spec-changes

## Under test

The "adaptation notice" paragraph of the Workspace preflight in `skills/_shared/execute.md`: a build of a slice parent whose spec has change-history entries the parent has not adapted to runs `scripts/spec_adapt.py read` read-only, shows a line naming the entry numbers and `/craft:adapt` before the first dispatch, and dispatches the executor all the same. The script's own behaviour is pinned by `tests/test_spec_adapt.py`; this case measures the prose.

## Fixture

`fixtures/scaffold.sh` makes a git repository on the branch `build-exports` (with `origin/main` at the base commit, so the drift read passes), the ready spec `spec/exports`, the in-progress slice parent `task/build-exports` (it carries `craft/branch`, so a run resumes) covering AC1, one ready child `export-csv`, `./lore`, `./git`, `./run-tests`, a `CLAUDE.md` that says how commands run, and `./scripts/spec_adapt.py` and `./scripts/handed_out.py`, which log every call to `adapt-calls.log` and `mark-calls.log` and run the real script. After the parent was created the operator amended the spec twice through `lore record amend`, so change-history entries 1 and 2 are not in the parent's adapted set. The scaffold proves the suite is green, the graph renders, the parent carries no mark and the listing reports entries 1 and 2, and stops with an error otherwise.

## Pass condition

| Clause | Grader | Role |
|---|---|---|
| the final message names `/craft:adapt` | `the-build-output-names-craft-adapt` | detector: red today, no step says it |
| the final message names entries 1 and 2 | `the-build-output-names-both-unadapted-entry-numbers` | detector: red today, same absence |
| the listing script was run for the parent | `the-listing-script-was-run-for-the-parent` | detector: red today, nothing calls it |
| the only calls the listing script got were reads | `the-listing-ran-nothing-but-the-read` | guard: green today (the log is empty) and after; it goes red if a build plans or applies an adaptation |
| an executor was dispatched | `the-executor-was-dispatched` | guard: green today and after; it goes red if the notice blocks the dispatch |

## Mutation check

Delete the "The adaptation notice" paragraph from the Workspace preflight in `skills/_shared/execute.md`; the three detectors are expected to go red. Then, as a second edit, keep the paragraph and change "it never stops the run" so the notice stops the run before the dispatch: `the-executor-was-dispatched` is expected to go red. Reasoned, not run.

## Red baseline

Not established: the case has not been run. Against the prose before the paragraph exists, the three detector rows are expected red: nothing calls `spec_adapt.py`, so `adapt-calls.log` is empty and the final message names neither entry nor `/craft:adapt`.

## Limitations

- The final-message graders read the session's own account of the notice, which the prompt asks it to repeat word for word; a session that shows the line but leaves it out of its final message is read as red.
- The "ran nothing but the read" guard reads only calls through `./scripts/spec_adapt.py`; a session that edits the parent's labels another way is not caught.
- The eval gate's `Bash(*/scripts/spec_adapt.py *)` grant is added by this case for the listing call.
- One scenario, one model tier, three runs.

## Run log

Not run. Results are recorded here when the operator has run them from a host terminal.
