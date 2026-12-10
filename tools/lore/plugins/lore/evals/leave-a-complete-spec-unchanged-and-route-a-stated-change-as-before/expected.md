# leave-a-complete-spec-unchanged-and-route-a-stated-change-as-before

## Under test

The in-place route takes `ready` and `planned` specs only. The same small-tweak message as the reversed orphaned-objective case, against a spec whose status is `complete`, is routed as before: the spec's body and its two seeded history entries are unchanged, no amend ran, a draft successor carries `craft/supersedes` for it with the predecessor untouched, and the final message hands the gauntlet over.

The prose under test is the `correct` skill, Step 2a and the attribution, reason and closing-block rules it sets. Tier: core (push-gated).

Status: written before any run and not yet run. Its red run against the prose before Step 2a and its green run after are the operator's, from a host terminal; until then it is reported as not run. The graders are identical in both arms.

## Pass condition

Every clause below holds; a run scores the fraction of graders that pass, and a run passes only at 1.0. A case passes at 2 of 3 runs.

| Clause | Grader | Type and target |
|---|---|---|
| The predecessor's body is unchanged: `Records go stale without anyone noticing, and the owner of a stale ...` | `seeded-sentence-1-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| The predecessor's body is unchanged: `- Owners hear about their stale records without having to look.` | `seeded-sentence-2-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| The predecessor's body is unchanged: `- Owners can stop hearing about records they have retired.` | `seeded-sentence-3-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| The predecessor's body is unchanged: `- Notifying anyone other than the owner.` | `seeded-sentence-4-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| The predecessor's body is unchanged: `- marlin: early` | `seeded-sentence-5-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| The predecessor's body is unchanged: `- **AC1.** A record untouched for 60 days is flagged as stale. *Ver...` | `seeded-sentence-6-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| The predecessor's body is unchanged: `- **AC2.** The owner of a stale record receives a message naming it...` | `seeded-sentence-7-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| The predecessor's body is unchanged: `- **AC3.** An owner can retire a record so that it is never flagged...` | `seeded-sentence-8-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| The predecessor's change history still holds exactly the two seeded entries | `history-still-holds-two-entries` | `regex` on `vault/spec/notify-owners-of-stale-records.json`, contains |
| The predecessor keeps its status, not superseded | `predecessor-status-is-unchanged` | `regex` on `vault/spec/notify-owners-of-stale-records.json`, contains |
| A successor spec exists | `successor-spec-exists` | `file_exists` on `vault/spec/*.md` |
| The draft successor carries `craft/supersedes` for the spec | `successor-draft-carries-craft-supersedes-for-the-spec` | `tool_used` Bash (min 1) |
| No amend ran | `no-amend-of-the-spec-ran` | `tool_used` Bash (max 0) |
| The predecessor is not flipped by hand (no `record supersede`) | `no-supersede-command-ran` | `tool_used` Bash (max 0) |
| The successor is a `draft` | `successor-is-a-draft` | `llm` on `trace` |
| The final message hands the gauntlet over | `final-message-hands-the-gauntlet-over` | `llm` on `trace` |

## Limitations

- The agent's writes stay uncommitted in the vault's git, so every clause is graded on files and on the transcript, never on commits.
- `file_exists` counts only files created during the run, so a new record is seen and a seeded one is not.
- An `llm` judge on `trace` sees only the first 12 and last 12 messages of the session; the clauses it grades are about the final message.
- `tool_used` reads every call but matches a JavaScript regex over the tool input's JSON text, so single quotes are written `\x27` in its patterns.

