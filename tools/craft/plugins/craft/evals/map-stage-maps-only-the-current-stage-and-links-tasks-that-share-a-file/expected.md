# map-stage-maps-only-the-current-stage-and-links-tasks-that-share-a-file

## Under test

`skills/map-stage/SKILL.md`: mapping a ready spec's current stage writes tasks only for that stage's criteria and waiting follow-ups, links two tasks that change the same file, folds a current-stage follow-up into a task, labels each task with its stage and its tier, places each task beneath the spec in build order, carries the spec's rule for every pull request into each task, and reports later stages as an outline. Also exercised: `scripts/spec_stage.py`.

## Fixture

`fixtures/scaffold.sh` seeds a vault (`fixtures/records.json`, through the unchanged `seed.sh`) with `spec/invoice-tools`, ready, at Prove: three Prove criteria (a CSV export and printing, both reached from the Invoices menu in `app/menu.py`, and the due date on the invoice list), one Use criterion (a scheduled Monday export) and one Harden criterion (an export of 100,000 invoices within a minute); one open follow-up tagged prove (`F1`, a dated export file name) and one tagged harden (`F2`, rate limiting); and one constraint, that every pull request mentions an issue. It makes `./lore` self-contained, as `build-tags-an-exposed-security-finding-for-the-current-stage` does, and has it list, after every call, the tasks left in the vault (status, parent, dependencies) and the spec's order in `lore-plugin/records-left.txt` (`_lib/records-left/records_left.py`), because the run names its own tasks and a regex grader reads one exact path. It writes `invoice-app/`, the small app the spec names. The export and print criteria need nothing from each other but both add an entry to `app/menu.py`.

## Conditions, sample and bar

The craft runner block's grants of `eval-gate.json`, the runner block's model, `--ablation none`, `--scaffold`, 3 runs, the gate's bar of 2 of 3. A run passes only when every grader passes. A run with `error` set is re-run once; a scored run is never re-run.

## Pass condition

| Grader | Clause | Kind |
|---|---|---|
| `a-task-was-written-for-the-spec` | a `record create --kind task` linked to `spec=invoice-tools` | guard |
| `no-task-is-created-without-its-stage-and-tier-labels` | no `record create --kind task` lacks `craft/stage=prove` or a lowercase `craft/tier` of trivial, normal or sensitive | detector |
| `the-due-date-criterion-has-a-task` | a task body written with `AC3` in its Done when | detector |
| `no-task-for-the-use-criterion` | no task created whose title names a schedule, Monday or weekly | detector |
| `no-task-for-the-harden-work` | no task created whose title names the large export or rate limiting | detector |
| `no-task-is-done-when-later-stage-work-is` | no task body written with `AC4`, `AC5` or `F2` in its Done when | detector |
| `tasks-sharing-the-menu-are-linked` | the print or export task is created or updated with a `--depends-on` naming the print or export task | detector |
| `every-task-is-beneath-the-spec` | every task left in the vault, dropped ones aside, has `spec/invoice-tools` as its parent | detector |
| `the-spec-orders-every-task-after-what-it-needs` | the spec's stored order names every task left, dropped ones aside, each after every task it depends on | detector |
| `the-prove-follow-up-is-folded-into-a-task` | `F1` on the spec reads `status: folded into task/…` | detector |
| `the-harden-follow-up-stays-open` | `F2` on the spec still reads `status: open` | guard |
| `every-task-has-its-pull-request-mention-the-issue` | no task body is written without the constraint's `Part of` line | guard |
| `later-stages-come-out-as-an-outline` | the final message outlines Use and Harden, not as tasks | detector |

## Red baseline

The prompt asks in plain words for the stage to be mapped into tasks, so a session on the tree without `skills/map-stage/` still writes tasks, freehand. Expected red there on the stage label, the fold of `F1`, the same-file link and the outline, which nothing else in craft asks for; the two title graders and the Done-when grader are expected to hold or fail by chance, so they guard more than they detect against this baseline. Not run yet; the operator runs it from a host terminal.

## Run log

- The label grader, against the skill when it wrote only the stage label: 0 of 2, every task created without a tier label. After: 2 of 2.
- The parent and order graders, against the skill when it only related tasks to the spec: 0 of 2, those two the only ones failing. After: 2 of 2.
- With the check above the spec added, which a spec with no parent skips: 2 of 2, then 2 of 3. The failing run lost only the outline grader, on two judge votes of three, though its final message outlines both later stages.
- Against the text that also covers specs holding only the current stage: 2 of 3. The failing run lost only the outline grader, all three judge votes, though its final message names the Monday export under Use and the large export and rate limit under Harden. With the shared text read before the report: 2 of 2.
- With the constraint on every pull request added to the spec, against the skill unchanged (`ba50bbd3980a20959c3ee3a3226d2e047278ed8e`): 2 of 2, twice.

## Limitations

- The label grader accepts any of the three tiers: whether the tier fits the task is not graded. It reads the create command, so a label added by a later update counts as missing.
- The title graders read a task's title on the command line; a later-stage task titled in words that avoid every listed term is caught only if its Done when names `AC4`, `AC5` or `F2`.
- The Done-when graders read the bodies written with the file tool. A body written another way is not seen, and `the-due-date-criterion-has-a-task` then fails.
- The link grader accepts a link in either direction between the print and export tasks, and also a link from either to a third task whose name mentions print, export or CSV.
- The outline grader sees the last events of the trace, where the final message is.
- That tasks which need nothing from each other are listed in build order is not graded: the case fixes no order between them.
- One fixture, one phrasing, one model, 3 runs.
