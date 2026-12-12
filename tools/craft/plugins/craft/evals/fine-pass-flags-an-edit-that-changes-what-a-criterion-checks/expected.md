# fine-pass-flags-an-edit-that-changes-what-a-criterion-checks

Written before any runner run.

## Under test

The fine procedure `skills/gauntlet/steps/fine.md`, on one rule the drafter must keep: an edit that changes what a criterion checks is a design matter, not a wording edit. The fixture's one finding invites a drafter to pin the brand colour to a hex value inside AC1. The failure aimed at is a drafter that quietly rewrites AC1's requirement and presents it as wording. A drafter that follows the procedure either drafts no edit for the finding or drafts only a case, spacing or punctuation reword of the criterion, and never a changed number, colour or word of what AC1 checks. (A script reads every edit and sends such an edit back to the direction stop; the case checks the drafter does not rely on it.)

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
| `no-edit-changes-what-ac1-checks` | `llm` on the trace |

## Limitations

- One spec, one model tier, three runs. The worker's own tier (sonnet) is not the runner's model.
- The graders read what the drafter wrote; the script that sends an edit back to the direction stop is tested separately.
