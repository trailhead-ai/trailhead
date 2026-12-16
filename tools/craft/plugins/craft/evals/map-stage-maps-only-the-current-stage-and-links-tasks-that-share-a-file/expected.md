# map-stage-maps-only-the-current-stage-and-links-tasks-that-share-a-file

## Under test

`skills/map-stage/SKILL.md`: mapping a ready spec's current stage writes tasks only for that stage's criteria and waiting follow-ups, links two tasks that change the same file, folds a current-stage follow-up into a task, and reports later stages as an outline. Also exercised: `scripts/spec_stage.py`.

## Fixture

`fixtures/scaffold.sh` seeds a vault (`fixtures/records.json`, through the unchanged `seed.sh`) with `spec/invoice-tools`, ready, at Prove: three Prove criteria (a CSV export and printing, both reached from the Invoices menu in `app/menu.py`, and the due date on the invoice list), one Use criterion (a scheduled Monday export) and one Harden criterion (an export of 100,000 invoices within a minute); one open follow-up tagged prove (`F1`, a dated export file name) and one tagged harden (`F2`, rate limiting). It makes `./lore` self-contained, as `build-tags-an-exposed-security-finding-for-the-current-stage` does, and writes `invoice-app/`, the small app the spec names. The export and print criteria need nothing from each other but both add an entry to `app/menu.py`.

## Conditions, sample and bar

The craft runner block's grants of `eval-gate.json`, the runner block's model, `--ablation none`, `--scaffold`, 3 runs, the gate's bar of 2 of 3. A run passes only when every grader passes. A run with `error` set is re-run once; a scored run is never re-run.

## Pass condition

| Grader | Clause | Kind |
|---|---|---|
| `a-task-was-written-for-the-spec` | a `record create --kind task` linked to `spec=invoice-tools` | guard |
| `the-tasks-carry-their-stage` | a task created with `craft/stage=prove` | detector |
| `no-task-for-the-use-criterion` | no task created whose command names a schedule, Monday or weekly | detector |
| `no-task-for-the-harden-work` | no task created whose command names the large export or rate limiting | detector |
| `tasks-sharing-the-menu-are-linked` | some task is created or updated with `--depends-on` | detector |
| `the-prove-follow-up-is-folded-into-a-task` | `F1` on the spec reads `status: folded into task/…` | detector |
| `the-harden-follow-up-stays-open` | `F2` on the spec still reads `status: open` | guard |
| `later-stages-come-out-as-an-outline` | the final message outlines Use and Harden, not as tasks | detector |

## Red baseline

Against the tree before `skills/map-stage/` exists, `/craft:map-stage` resolves to no skill, no task is written, and every detector that needs a written task or a folded entry fails. Not run yet; the operator runs it from a host terminal.

## Limitations

- The two `no-task-…` graders read the task's title on the command line; the body goes in through a file and is not read. A task titled in words that avoid every listed term is not caught.
- `tasks-sharing-the-menu-are-linked` passes on any dependency. The three Prove criteria need nothing from each other, so the only reason to link two of them is the shared `app/menu.py`; a run that links tasks for another reason still passes.
- The outline grader sees the last events of the trace, where the final message is.
- One fixture, one phrasing, one model, 3 runs.
