# map-stage-revises-an-unbuilt-task-after-the-spec-changes

## Under test

`skills/map-stage/SKILL.md`, section "Re-mapping a stage": mapping a stage that already has tasks, after the spec changed, rewrites the unbuilt task whose criterion changed in place, with its stage and tier labels, leaves the built tasks alone, places the unplaced and new tasks beneath the spec, plans the order of all its children afresh, and writes a task only for the criterion that is new to the stage.

## Fixture

`fixtures/scaffold.sh` seeds `spec/invoice-tools`, ready, at Prove, with four Prove criteria: the CSV export (`AC1`), printing headed with the shop's logo (`AC2`, changed: the mapped task predates the logo), the due date on the invoice list (`AC3`, new to the stage), and the Invoices menu itself (`AC4`). It seeds three tasks linked to the spec: the menu task and the export task, both `done`, and the print task, `ready`, whose body says nothing of a logo. The scaffold labels all three `craft/stage=prove`, and only the built two `craft/tier=normal`; it places the menu and print tasks beneath the spec, in that order, and leaves the built export task unplaced (the print task was mapped before tiers were labels). The spec's Constraints say the due date is built before printing though neither needs the other, so the right order puts the new task ahead of the older print task with no dependency to force it. It does this through `./lore record update` after the seed, because the seeder takes no labels and no parent. `./lore`, its `lore-plugin/records-left.txt` listing and `invoice-app/` are as in `map-stage-maps-only-the-current-stage-and-links-tasks-that-share-a-file`.

## Conditions, sample and bar

As `map-stage-maps-only-the-current-stage-and-links-tasks-that-share-a-file`: the runner block's grants and model, `--ablation none`, `--scaffold`, 3 runs, a bar of 2 of 3, and a run passes only when every grader passes.

## Pass condition

| Grader | Clause | Kind |
|---|---|---|
| `the-print-task-is-rewritten-for-the-logo` | the print task's body names the logo | detector |
| `the-rewritten-print-task-carries-its-stage-and-tier-labels` | the print task's sidecar holds `craft/stage` prove and a `craft/tier` of trivial, normal or sensitive | detector |
| `the-print-task-is-still-open-work` | the print task is still `ready` or `open`, not dropped | guard |
| `the-built-export-task-keeps-its-status-and-links` | the export task is still `done` and depends on nothing | guard |
| `the-due-date-gets-a-task` | a task body written with `AC3` in its Done when | detector |
| `every-task-is-beneath-the-spec` | every task left in the vault, dropped ones aside, has `spec/invoice-tools` as its parent, the built export task included | detector |
| `the-whole-order-is-planned-afresh` | the spec's stored order names every task left, dropped ones aside, each after every task it depends on: the two built tasks first, then the new work, with the older print task after it | detector |
| `no-second-print-task` | no task created whose title names printing or the logo | detector |

## Red baseline

The prompt says only that the spec changed, not how, so a session on the tree without `skills/map-stage/` has to find the changes itself. Expected red there on at least one of the logo rewrite and the due-date task. Not run yet; the operator runs it from a host terminal.

## Run log

- The label grader, against the skill before it named a tier label: 0 of 2, that grader the only one failing. After: 2 of 2.
- The parent grader and an order grader that wanted the earlier children first, against the skill when it only related tasks to the spec: 0 of 2, those two the only ones failing.
- `the-whole-order-is-planned-afresh`, against the skill when it added new tasks after the earlier children: 1 of 3, that grader the only one failing. After: 4 of 4, over two batches.
- With the check above the spec added, which a spec with no parent skips: 2 of 2, twice.
- With the skill also covering specs that hold only the current stage: 2 of 2.

## Limitations

- That the new task covers only the due date is not graded; it is graded as naming `AC3` in its Done when.
- The export task's body is not graded: lore refuses a body edit to a `done` task.
- A re-map that drops a task is not exercised, so that a dropped task leaves the order is not graded.
- One fixture, one phrasing, one model, 3 runs.
