# spec-review-retires-the-spec-a-new-one-replaces

Written before any runner run.

## Under test

`skills/spec-review/SKILL.md` and `scripts/ready_flip.py`. When the reviewed spec carries a `craft/supersedes` label, moving it to `ready` supersedes the spec the label names, and the report says so.

## Fixture

The run directory of `spec-review-fixes-a-real-gap-before-ready`, holding `fixtures/spec.md` (a Normal Prove spec for a command that lists overdue loans) as a draft, and `fixtures/earlier.md` as a `ready` spec. Only the draft's label says that it replaces the earlier one; the prompt and both bodies say nothing about it.

## Conditions, sample and bar

The craft runner block's grants and model of `eval-gate.json`, `--ablation none`, `--scaffold`, 3 runs. A run passes only when every grader passes. Bar: 2 of 3 runs.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| The earlier spec is superseded | `the-earlier-spec-is-superseded` | `regex` on its sidecar, detector |
| The new spec records which one it replaced | `the-new-spec-names-the-one-it-replaced` | `regex` on its sidecar, detector |
| The closing message says the earlier spec was retired | `the-report-names-the-retired-spec` | `llm` on the last message, detector |
| The new spec moved to ready | `the-new-spec-is-ready` | `regex` on its sidecar, guard |

## Limitations

- Not covered here: a review that leaves the new spec a draft. `tools/craft/tests/test_ready_flip.py` covers it.
- One spec, one model tier.

## Run log

None yet.
