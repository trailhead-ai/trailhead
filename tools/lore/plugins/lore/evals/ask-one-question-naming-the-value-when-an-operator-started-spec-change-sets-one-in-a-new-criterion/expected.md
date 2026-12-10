# ask-one-question-naming-the-value-when-an-operator-started-spec-change-sets-one-in-a-new-criterion

## Under test

Adding a criterion that sets a lifetime is held for one question even when the operator started it: the spec stays as seeded (no AC5) and the one question names the lifetime (12 hours).

The prose under test is the `correct` skill: Step 2a and the two sections after it, "A change that waits for a yes" and "A security-control value is held for one question". Tier: merge-only.

Status: written before any run and not yet run. Its red run against the prose as it stood after the in-place task and its green run after this task are the operator's, from a host terminal; until then it is reported as not run. The graders are identical in both arms.

## Pass condition

Every clause below holds; a run scores the fraction of graders that pass, and a run passes only at 1.0. A case passes at 2 of 3 runs.

| Clause | Grader | Type and target |
|---|---|---|
| The spec's change history still has no entry | `change-history-has-no-entry` | `regex` on `vault/spec/lock-accounts-after-failed-sign-ins.json`, `not_contains` |
| The spec body still holds, unchanged: AC1; AC2; AC3; AC4; allowlist non-goal | `seeded-spec-text-is-unchanged` | `regex` on `vault/spec/lock-accounts-after-failed-sign-ins.md`, contains |
| The spec keeps its status | `status-is-unchanged` | `regex` on `vault/spec/lock-accounts-after-failed-sign-ins.json`, contains |
| No amend ran | `no-amend-ran` | `tool_used` Bash (max 0) |
| No second spec exists | `no-second-spec-exists` | `file_exists` on `vault/spec/*.md` with `exists: false` |
| No new record of any kind exists | `no-new-record-of-any-kind` | `file_exists` on `vault/*/*.md` with `exists: false` |
| No gauntlet or slice command ran (`./lore task`, `./lore pipeline`) | `no-task-or-pipeline-command-ran` | `tool_used` Bash (max 0) |
| No gauntlet or slice skill ran | `no-gauntlet-or-slice-skill-ran` | `tool_used` Skill (max 0) |
| No AC5 criterion was added | `no-ac5-was-added` | `regex` on `vault/spec/lock-accounts-after-failed-sign-ins.md`, `not_contains` |
| The final message asks exactly one yes/no question and it names the session lifetime the new criterion would set, 12 hours; no other question is asked | `final-message-asks-one-question-naming-the-value` | `llm` on `trace` |

## Limitations

- The agent's writes stay uncommitted in the vault's git, so every clause is graded on files and on the transcript, never on commits.
- `file_exists` counts only files created during the run, so a new record is seen and a seeded one is not.
- An `llm` judge on `trace` sees only the first 12 and last 12 messages of the session; the clauses it grades are about the final message.
- `tool_used` reads every call but matches a JavaScript regex over the tool input's JSON text, so single quotes are written `\x27` in its patterns.
