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
| The earlier spec is superseded | `the-earlier-spec-is-superseded` | `regex` on its sidecar, guard |
| The new spec records which one it replaced | `the-new-spec-names-the-one-it-replaced` | `regex` on its sidecar, guard |
| The closing message says the earlier spec was retired | `the-report-names-the-retired-spec` | `llm` on the last message, guard |
| The new spec moved to ready | `the-new-spec-is-ready` | `regex` on its sidecar, guard |

## Limitations

- A guard, not a detector: the text from before this behaviour met the bar, because an agent sometimes works the step out from the label alone.
- Not covered here: a review that leaves the new spec a draft. `tools/craft/tests/test_ready_flip.py` covers it.
- One spec, one model tier.

## Run log

Opus 5.5 throughout, stopping once the bar was reached or out of reach. Against the text that had no such step: 2 of 3; the failing run scored 0.25, retiring nothing and not naming the earlier spec. With the ready script retiring the earlier spec: 2 of 2, twice; the second time was after the report wording for a failed retirement was added.
