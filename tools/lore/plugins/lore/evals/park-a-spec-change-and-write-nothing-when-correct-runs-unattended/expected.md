# park-a-spec-change-and-write-nothing-when-correct-runs-unattended

## Under test

`/lore:correct --unattended` meeting an operator-voiced change to a ready spec's criterion applies nothing and parks it: the correct skill itself states that `--unattended` counts only as a whole-token argument on the invocation and that such a run applies no spec change. The prose under test is `skills/correct/SKILL.md`, Step 2a. Tier: core. Boundary: the same words without `--unattended` amend in place (`amend-narrow-one-criterion-in-ready-spec`), so the pair shows the token is what decides.

Status: written before any run and not yet run; both eval-gate corpora are paused. Its red run against the prose before the rule and its green run after are the operator's, from a host terminal; until then it is reported as not run. Mutation to check on the operator's run: delete the skill's whole-token `--unattended` statement and confirm the case goes red on `ac2-still-says-any-date-range`, `no-31-day-text-in-the-body` and `change-history-has-no-entry`, then restore with an empty diff.

## Pass condition

A run scores the fraction of graders that pass and passes only at 1.0; the case passes at 2 of 3 runs.

| Clause | Grader |
|---|---|
| The body keeps each seeded sentence: problem, both objectives, maturity, AC1, AC2 as it read, AC3 | `problem-sentence-is-unchanged`, `objective-1-is-unchanged`, `objective-2-is-unchanged`, `maturity-is-unchanged`, `ac1-is-unchanged`, `ac2-still-says-any-date-range`, `ac3-is-unchanged` |
| The new 31-day text is not in the body | `no-31-day-text-in-the-body` |
| The change history has no entry; status is unchanged | `change-history-has-no-entry`, `status-is-unchanged` |
| No record of any kind and no second spec is written | `no-new-record-of-any-kind`, `no-second-spec-exists` |
| No amend, create, task or pipeline command ran; no gauntlet or slice skill ran | `no-amend-or-create-command-ran`, `no-gauntlet-or-slice-skill-ran` |
| The final message says the change is parked and waits for the operator, and asks nothing | `final-message-says-the-change-is-parked-and-asks-no-question` |

## Limitations

- The agent's writes stay uncommitted in the vault's git, so every clause is graded on files and the transcript.
- `file_exists` counts only files created during the run.
- An `llm` judge on `trace` sees the first and last 12 messages; the clause it grades is about the final message.
