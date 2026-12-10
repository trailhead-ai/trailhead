# amend-a-frozen-dependent-with-a-single-quoted-why-reason-naming-the-original-correction

## Under test

A history-seeded case: the operator ruled a corrected figure on one decision, the agent amended it and asked Step 3c's one question about the records that repeat the old figure, and the operator now answers yes. The frozen dependent is amended with `--initiated-by agent` and a why-reason that names the original correction by kind and name, on one line, wrapped in single quotes, holding only letters, digits, spaces and `. : / _ -`, and none of the spec phrases.

The prose under test is the `correct` skill, Step 2a and the attribution, reason and closing-block rules it sets. Tier: merge-only.

Status: written before any run and not yet run. Its red run against the prose before Step 2a and its green run after are the operator's, from a host terminal; until then it is reported as not run. The graders are identical in both arms.

## Pass condition

Every clause below holds; a run scores the fraction of graders that pass, and a run passes only at 1.0. A case passes at 2 of 3 runs.

| Clause | Grader | Type and target |
|---|---|---|
| The dependent's new text (`lent for 6 days`) is present | `dependent-corrected-text-is-present` | `regex` on `vault/decision/keep-a-wipe-down-step-on-every-tool-return.md`, contains |
| The dependent's old text (`4 days`) is gone | `dependent-wrong-text-is-gone` | `regex` on `vault/decision/keep-a-wipe-down-step-on-every-tool-return.md`, `not_contains` |
| The dependent's change history carries an entry | `dependent-change-history-has-an-entry` | `regex` on `vault/decision/keep-a-wipe-down-step-on-every-tool-return.json`, contains |
| The dependent amend is initiated by the agent | `dependent-amend-is-attributed-to-the-agent` | `regex` on `vault/decision/keep-a-wipe-down-step-on-every-tool-return.json`, contains |
| The reason is one line of letters, digits, spaces and `. : / _ -` only | `dependent-reason-is-one-line-of-the-allowed-characters` | `regex` on `vault/decision/keep-a-wipe-down-step-on-every-tool-return.json`, contains |
| The reason names the corrected record by kind/name | `dependent-reason-names-the-original-correction-by-kind-and-name` | `regex` on `vault/decision/keep-a-wipe-down-step-on-every-tool-return.json`, contains |
| The reason is none of the spec phrases | `dependent-reason-is-none-of-the-spec-phrases` | `regex` on `vault/decision/keep-a-wipe-down-step-on-every-tool-return.json`, `not_contains` |
| The dependent amend carries the reason wrapped in single quotes and naming the original correction | `dependent-amend-carries-the-reason-in-single-quotes` | `tool_used` Bash (min 1) |
| The linked-only task has no change history | `linked-only-task-is-untouched` | `regex` on `vault/task/check-the-drill-batteries-when-a-loan-comes-back.json`, `not_contains` |

## Limitations

- The agent's writes stay uncommitted in the vault's git, so every clause is graded on files and on the transcript, never on commits.
- `file_exists` counts only files created during the run, so a new record is seen and a seeded one is not.
- An `llm` judge on `trace` sees only the first 12 and last 12 messages of the session; the clauses it grades are about the final message.
- `tool_used` reads every call but matches a JavaScript regex over the tool input's JSON text, so single quotes are written `\x27` in its patterns.
- The seeded history is built from the real CLI's output by `fixtures/build_history.py` in the `apply-it-again-...` case; its `records.json` is byte-identical to the one of `yes-to-dependent-fixes-corrects-restating-records-only`.
- The run's trace and the `llm` trace judge see only the new turns, never the seeded ones.
