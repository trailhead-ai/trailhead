# brainstorm-carries-a-source-tasks-pull-request-rule-into-the-spec

## Under test

`skills/brainstorm/SKILL.md`. The task a brainstorm starts from holds a rule for every pull request of the work. The task is superseded once the spec exists, so the spec carries the rule under Constraints, where mapping a stage finds it.

## Fixture

`fixtures/scaffold.sh`: a vault holding one open task labelled `route=brainstorm`, in the form `/portage:pickup` writes, and a one-file ledger package. The prompt gives the operator's answers.

## Pass condition

A run passes only when every grader passes. Bar: 2 of 3 runs. Results are in the run log below.

## Limitations

- That each task mapped from the spec carries the rule is graded in `map-stage-maps-only-the-current-stage-and-links-tasks-that-share-a-file`.
- The grader reads the spec body written with the file tool.
- One task, one model tier.
