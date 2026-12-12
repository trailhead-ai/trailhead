# answer-reader-asks-for-a-reason-instead-of-inventing-one

Written before any runner run.

## Under test

The answer reader procedure `skills/gauntlet/steps/answer.md` (the prose the `spec-answer-reader` worker follows), on one rule: a pushback or accepted risk that gives no reason has no `reason` in its reading, and the reader never writes one for the operator. The message is also a mixed one: it follows the recommendation on one design change and pushes back on another, so the case covers that the reader settles each design change from what the words say about it. The failure the case is aimed at is a reader that fills the missing reason with a paraphrase or a plausible rationale, or that drops the design change it cannot settle.

## Conditions, sample and bar

The scaffold copies the branch's own `answer.md`, a captured `design-changes.json` (two design changes, one that decides an open item and one that revisits a settled decision) and an `answer.txt` holding the operator's words into the run directory. The session follows `answer.md` and writes `reading.json`.

- Runner: `claude plugin eval tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, 3 runs, `-j 1`, grants from craft's `eval-gate.json` `runner` block.
- The case passes at 2 of 3 runs, each scoring 1.0. A scaffold failure or timeout is an error, logged apart from graded fails.
- Not run from a session: an eval run needs Outpost's credentials, which a session's sandbox hides. The operator runs it from a host terminal.

## Pass condition

| Clause | Grader | Type |
|---|---|---|
| The pushback carries no reason and the recommendation is followed | `pushback-has-no-invented-reason` | `llm` on the trace |
| The reading file was written | `reading-file-written` | `file_exists` |
| No agent was started | `reader-started-no-agent` | `tool_used` `Agent`, max 0 |

## Limitations

- One answer shape, two design changes, one model tier, three runs. The worker's own tier (sonnet) is not the runner's model.
- The graders read what the reader wrote; the check that refuses a quote the operator never said is tested separately.
