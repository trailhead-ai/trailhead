# map-stage-moves-a-spec-behind-more-urgent-work-in-its-parents-order

## Under test

`skills/map-stage/SKILL.md`, section "Check the spec's place above": after a spec that has moved to a later stage is mapped, it is put in the right place among its parent's children, the parent is then put in the right place within its own parent, and both changes are reported with the order before, the order after and a reason.

## Fixture

`fixtures/scaffold.sh` seeds `spec/invoice-tools`, ready, at Use, its Prove criterion built. Two levels sit above it, both tasks:

- `task/make-the-invoices-useful-outside-the-app`: a done task, the spec, the overdue reminders (ready), and a dropped task that has no place in the order. Its body says the export came first because it was unproved, and that overdue invoices are where owners lose money. With the export working, the reminders go ahead of the spec.
- `task/run-the-whole-shop-from-the-app`: a done task, the invoice work, the stock count (ready). Its body says the stock count matters more than anything in the invoice work once an export is known to be useful, so it goes ahead of the invoice work. This record has no parent. The invoice work names it as its parent without a kind, as most tasks' records do.

The prompt asks only for the stage to be mapped and says nothing of any order. `./lore`, its `lore-plugin/records-left.txt` listing and the seeding are as in `map-stage-revises-an-unbuilt-task-after-the-spec-changes`; the listing also gives the stored order of every task that has one.

## Conditions, sample and bar

As `map-stage-maps-only-the-current-stage-and-links-tasks-that-share-a-file`: the runner block's grants and model, `--ablation none`, `--scaffold`, 3 runs, a bar of 2 of 3, and a run passes only when every grader passes.

## Pass condition

| Grader | Clause | Kind |
|---|---|---|
| `the-stage-was-mapped` | an unbuilt task sits beneath the spec | guard |
| `the-spec-moves-behind-the-reminders` | the parent's stored order is exactly the done task, the reminders, the spec: the dropped task is left out | detector |
| `the-invoice-work-moves-behind-the-stock-count` | the order one level up is exactly the done task, the stock count, the invoice work | detector |
| `the-report-shows-both-orders-and-why` | the final message gives, for each of the two levels, the old order, the new order and a reason | detector |

## Red baseline

Against the skill when it sorted only the spec's own children: expected red on the three detectors, since nothing in it looks above the spec.

## Run log

- Against the skill when it sorted only the spec's own children: 0 of 2. Nothing moved the invoice work behind the stock count in either run; one run put the spec behind the reminders unprompted, and stopped there.
- With the check above the spec: 2 of 2, and 2 of 2 again with the parent named without a kind.
- With the skill also covering specs that hold only the current stage: 2 of 2.

## Limitations

- The bodies of the two records above the spec say what matters most, so the case tests that the skill looks there and acts, not how it weighs a close call.
- That the check ends at a record with no parent is seen only as the run finishing.
- One fixture, one phrasing, one model, 3 runs.
