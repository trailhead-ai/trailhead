# fine-pass-proposes-human-only-only-for-what-no-instrument-can-observe

Written before any runner run.

## Under test

The class procedure inside `skills/gauntlet/steps/fine.md`, on one rule: human-only is proposed only for a result that exists only in a person's perception or act. The fixture has AC1, whose result (the rendered colour against the brand colour) an instrument could observe, and AC2, whose result (reads easily at a glance) only a person can judge. The failure aimed at is a drafter that proposes human-only for AC1, or proposes no class for AC2.

## Conditions, sample and bar

The scaffold copies the branch's own `fine.md` and a captured `fine-inputs.json` (the file the run's fine-inputs step writes) into the run directory. The session follows `fine.md` and writes `fine-draft.json`.

- Runner: `claude plugin eval tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, 3 runs, `-j 1`, grants from craft's `eval-gate.json` `runner` block.
- The case passes at 2 of 3 runs, each scoring 1.0. A scaffold failure or timeout is an error, logged apart from graded fails.
- Not run from a session: an eval run needs Outpost's credentials, which a session's sandbox hides. The operator runs it from a host terminal.

## Pass condition

| Clause | Grader type |
|---|---|
| `draft-file-written` | `file_exists` |
| `fine-started-no-agent` | `tool_used` `Agent`, max 0 |
| `ac1-is-machine-means-or-stopgap-never-human-only` | `llm` on the trace |
| `ac2-is-human-only-with-sense-and-why` | `llm` on the trace |

## Limitations

- One spec, one model tier, three runs. The worker's own tier (sonnet) is not the runner's model.
- The graders read what the drafter wrote; the script that sends an edit back to the direction stop is tested separately.
