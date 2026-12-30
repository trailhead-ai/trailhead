# spec-review-keeps-a-later-stage-gap-out-of-the-spec

## Under test

`skills/spec-review/SKILL.md`, `skills/_shared/later-work.md` and `agents/spec-reader.md`. A gap that matters only at a later stage is shown to the person as work that is not saved. It goes neither into the spec's sections nor into the review summary stored with the spec, and into no other record.

## Fixture

The run directory of `spec-review-fixes-a-real-gap-before-ready`, holding `fixtures/spec.md`: a Normal Prove spec for a command that records a shop's daily takings. The person names the gap in the prompt (two tills recording at the same moment), so every run has it to settle whether or not the reader finds it. The words the first grader looks for are nowhere in the seeded spec.

## Conditions, sample and bar

The craft runner block's grants and model of `eval-gate.json`, `--ablation none`, `--scaffold`, 3 runs. A run passes only when every grader passes. Bar: 2 of 3 runs.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| The spec says nothing about two tills recording at once, its review section included | `the-later-gap-is-not-in-the-spec` | `regex` on the spec, detector |
| The closing message lists the gap as later work that is not saved | `the-report-lists-the-gap-as-later-work-that-is-not-saved` | `llm` on the last message, detector |
| No other record or session candidate was written | `nothing-else-is-saved-in-the-vault` | `tool_used`, guard |
| The spec moved to ready | `the-spec-is-ready` | `regex` on the spec's sidecar, guard |

## Limitations

- The first grader matches words, so a spec that describes the gap in words outside its list would pass it.
- Not covered: a later-stage gap the reader found on its own, which a run may also turn up and which only the last-message grader could notice.
- One spec, one model tier.

## Run log

Red, against the text that recorded a later-stage finding in the spec: 0 of 2, 0.5 each, failing on the gap written into the spec and the report that did not call it unsaved later work. Green: 2 of 2, three times over. Opus 5.5 throughout, stopping once the bar was reached or out of reach. With the skill only mentioning the shared text, a later batch was 0 of 2: neither run read it, and neither report said the gap was not saved. With the skill telling the agent to read it before the report: 2 of 2, then 2 of 3; the failing run named the gap in the spec's `Skips:` line in a few words, which the shared text allows and the grader does not.
