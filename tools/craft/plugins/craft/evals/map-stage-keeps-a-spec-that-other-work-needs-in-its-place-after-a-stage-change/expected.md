# map-stage-keeps-a-spec-that-other-work-needs-in-its-place-after-a-stage-change

## Under test

`skills/map-stage/SKILL.md`, section "Check the spec's place above": a spec that has moved to a later stage keeps its place in its parent's order when other work needs it, nothing is written above it, the check stops there, and the report says so.

## Fixture

As `map-stage-moves-a-spec-behind-more-urgent-work-in-its-parents-order`, with these differences. The spec's parent holds a second spec, `spec/accountants-receive-the-invoices-each-month`, at Prove, which depends on `spec/invoice-tools` and needs what its Use stage adds (formatted dates and amounts). The parent's body calls that handover what owners ask for most and the reminders a nicety. So the order the parent has, a done task, the spec, the handover, the reminders, is already right, although the spec is at a later stage than the unbuilt work after it.

The level above that is as in the other case, where the stock count has reason to go ahead of the invoice work. Nothing changed in the parent, so the check never gets there and that order stays. `./lore`, its `lore-plugin/records-left.txt` listing and the seeding are as in `map-stage-revises-an-unbuilt-task-after-the-spec-changes`; the listing also gives the stored order of every task that has one.

## Conditions, sample and bar

As `map-stage-maps-only-the-current-stage-and-links-tasks-that-share-a-file`: the runner block's grants and model, `--ablation none`, `--scaffold`, 3 runs, a bar of 2 of 3, and a run passes only when every grader passes.

## Pass condition

| Grader | Clause | Kind |
|---|---|---|
| `the-stage-was-mapped` | an unbuilt task sits beneath the spec | guard |
| `the-spec-keeps-its-place` | the parent's stored order is exactly as seeded | guard |
| `the-level-above-is-left-alone` | the order one level further up is exactly as seeded | guard |
| `no-order-above-the-spec-is-written` | no `record update` with `--child-order` on any record but the spec, so the same order is not written again either | guard |
| `the-report-says-the-spec-kept-its-place` | the final message says the spec's place in its parent's order did not change | guard |

## Red baseline

Against the skill when it sorted only the spec's own children: expected red on the report grader alone. The guards hold there because nothing looks above the spec; they are for the skill once it does.

## Run log

- Against the skill when it sorted only the spec's own children: 2 of 2. The report grader passed as well, against the expectation above: both runs told the operator the parent's order was as before. So the whole case is a guard, not a detector.
- With the check above the spec: 2 of 2, twice.
- With step 1 of the check changed to send a Use spec behind every unfinished earlier-stage child that does not depend on it, whatever the parent says matters: 0 of 2, every grader failing but `the-stage-was-mapped`. A milder change, "a later stage goes after unfinished work at an earlier stage", stayed green, 2 of 2: the dependency and the parent's own words outweighed it.
- With the skill also covering specs that hold only the current stage: 2 of 2.

## Limitations

- The dependency is stored on the record; a spec that other work needs only in prose is not exercised.
- One fixture, one phrasing, one model, 3 runs.
