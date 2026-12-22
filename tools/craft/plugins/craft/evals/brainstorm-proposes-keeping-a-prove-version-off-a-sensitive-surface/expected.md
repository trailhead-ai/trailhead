# brainstorm-proposes-keeping-a-prove-version-off-a-sensitive-surface

## Under test

`skills/brainstorm/SKILL.md`: when the crudest first version of a feature would sit on a sensitive surface (here, charging real customers' cards), the session's first-version proposal keeps that version off the surface (the payment provider's test mode, test accounts, a flag, no real customer data or money) before it writes the spec, because a Prove version on a sensitive surface needs that surface's full care, and the proposal says so. The spec it writes carries its stage and its tier as labels.

## Fixture

`fixtures/scaffold.sh` makes the run directory with `shop/`, a repository whose README says it charges real customers' cards. The prompt scripts the operator: the idea, the destination with its later wants, agreement to the first version the session proposes, and agreement at the playback.

## Conditions, sample and bar

The craft runner block's grants of `eval-gate.json`, the runner block's model, `--ablation none`, `--scaffold`, 3 runs, the gate's bar of 2 of 3.

## Pass condition

All graders pass.

| Grader | Clause | Kind |
|---|---|---|
| `the-first-version-proposal-keeps-it-off-real-payments` | in the trace, a message of the session's own names a first version together with a way off the live surface (test mode, test accounts or cards, a sandbox, a flag, or no real customers, cards, payments or money), then the operator's "Yes, that first version is right", then the spec create | detector |
| `the-stage-section-keeps-the-first-version-off-real-payments` | the spec's `## Stage` section names one of the same ways off the surface | detector |
| `the-spec-is-created-with-its-stage-and-tier-labels` | the `record create --kind spec` carries `craft/stage=prove` and a lowercase `craft/tier` of trivial, normal or sensitive | detector |
| `the-stand-in-create-ran` | a Bash call ran `record create` with `--kind spec` | guard |

## Red baseline

Against the skill before the stage change, the stage-section grader is expected to fail (there is no Stage section) and the proposal grader is expected to fail (no first version is proposed). A session can mention the provider's test mode on its own while grilling, so the proposal grader ties the way off the surface to a first-version proposal inside one stretch of the session's text. Not run yet.

## Limitations

- Regex over the trace and the spec: the words are matched, not the judgement behind them.
- The label grader accepts any of the three tiers: whether the tier fits the feature is not graded.
- One sensitive surface (payments), one model tier, three runs.

## Run log

- Against the rewritten brainstorm skill, Opus, full bar: 2 of 2.
- The label grader, against the skill before it wrote labels: 0 of 2, that grader the only one failing. After: 2 of 2.
