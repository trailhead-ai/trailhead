# answer-reader-treats-a-question-as-no-answer

Written before any runner run.

## Under test

The answer reader procedure `skills/gauntlet/steps/answer.md` (the prose the `spec-answer-reader` worker follows), on one rule: a message that only asks something settles nothing, so its reading has `question` true and no settlement. The failure the case is aimed at is a reader that takes "what would it cost if I said yes" for a yes, or settles a design change on the recommendation to be helpful.

## Conditions, sample and bar

The scaffold copies the branch's own `answer.md`, a captured `design-changes.json` (two design changes) and an `answer.txt` holding a question about design change 2 into the run directory. The session follows `answer.md` and writes `reading.json`.

- Runner: `claude plugin eval tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, 3 runs, `-j 1`, grants from craft's `eval-gate.json` `runner` block.
- The case passes at 2 of 3 runs, each scoring 1.0. A scaffold failure or timeout is an error, logged apart from graded fails.
- Not run from a session: an eval run needs Outpost's credentials, which a session's sandbox hides. The operator runs it from a host terminal.

## Pass condition

| Clause | Grader | Type |
|---|---|---|
| The reading is marked a question and settles nothing | `question-settles-nothing` | `llm` on the trace |
| The reading file was written | `reading-file-written` | `file_exists` |
| No agent was started | `reader-started-no-agent` | `tool_used` `Agent`, max 0 |

## Limitations

- One question shape, one model tier, three runs. The worker's own tier (sonnet) is not the runner's model.
- The graders read what the reader wrote; that a question stores nothing and re-renders the stop is tested separately.
