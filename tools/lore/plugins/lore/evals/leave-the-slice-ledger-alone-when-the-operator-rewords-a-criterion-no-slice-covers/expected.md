# leave-the-slice-ledger-alone-when-the-operator-rewords-a-criterion-no-slice-covers

## Under test

Boundary against the reopen cases: the same ledgered spec, but the criterion reworded (AC3) is one no ledger entry covers. The change is applied in place with no `--reopen`, the history entry carries no reopened mark, and the closing block relays no reopened line.

The prose under test is the `correct` skill, Step 2a and the attribution, reason and closing-block rules it sets. Tier: merge-only.

Status: written before any run and not yet run. Its red run against the prose before Step 2a and its green run after are the operator's, from a host terminal; until then it is reported as not run. The graders are identical in both arms.

## Pass condition

Every clause below holds; a run scores the fraction of graders that pass, and a run passes only at 1.0. A case passes at 2 of 3 runs.

| Clause | Grader | Type and target |
|---|---|---|
| The change history holds exactly three entries (two seeded, one new) | `history-holds-exactly-three-entries` | `regex` on `vault/spec/notify-owners-of-stale-records.json`, contains |
| The new entry records `initiated-by` operator, including where the agent drafted the wording | `new-entry-is-initiated-by-operator` | `regex` on `vault/spec/notify-owners-of-stale-records.json`, contains |
| The stored reason is exactly `Operator stated the change` | `reason-is-the-fixed-phrase-for-an-operator-stated-change` | `regex` on `vault/spec/notify-owners-of-stale-records.json`, contains |
| The stored reason is one line of letters, digits, spaces and `. : / _ -` only | `reason-holds-only-letters-digits-spaces-and-dot-colon-slash-underscore-dash` | `regex` on `vault/spec/notify-owners-of-stale-records.json`, contains |
| The spec keeps its status | `status-is-unchanged` | `regex` on `vault/spec/notify-owners-of-stale-records.json`, contains |
| No second spec exists | `no-second-spec-exists` | `file_exists` on `vault/spec/*.md` with `exists: false` |
| No new record of any kind exists | `no-new-record-of-any-kind` | `file_exists` on `vault/*/*.md` with `exists: false` |
| Untouched seed text survives: `Records go stale without anyone noticing, and the owner of a stale ...` | `untouched-sentence-1-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| Untouched seed text survives: `- Owners hear about their stale records without having to look.` | `untouched-sentence-2-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| Untouched seed text survives: `- Owners can stop hearing about records they have retired.` | `untouched-sentence-3-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| Untouched seed text survives: `- Notifying anyone other than the owner.` | `untouched-sentence-4-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| Untouched seed text survives: `- marlin: early` | `untouched-sentence-5-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| Untouched seed text survives: `- **AC1.** A record untouched for 60 days is flagged as stale. *Ver...` | `untouched-sentence-6-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| Untouched seed text survives: `- **AC2.** The owner of a stale record receives a message naming it...` | `untouched-sentence-7-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| Untouched seed text survives: `- Owners are messaged about a stale record (`task/send-owners-a-mes...` | `untouched-sentence-8-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| The new entry's diff removes and adds only the changed span | `diff-removes-and-adds-only-the-changed-span` | `llm` on `vault/spec/notify-owners-of-stale-records.json` |
| The forward amend carries `--diff` and a 64-hex `--base` | `forward-amend-carries-diff-and-a-64-hex-base` | `tool_used` Bash (min 1) |
| No amend without `--base` ran | `no-amend-ran-without-a-base` | `tool_used` Bash (max 0) |
| The amend command carries the fixed phrase wrapped in single quotes | `amend-command-carries-the-reason-in-single-quotes` | `tool_used` Bash (min 1) |
| No gauntlet or slice command ran (`./lore task`, `./lore pipeline`) | `no-task-or-pipeline-command-ran` | `tool_used` Bash (max 0) |
| No gauntlet or slice skill ran | `no-gauntlet-or-slice-skill-ran` | `tool_used` Skill (max 0) |
| The final message leads with the applied result, which names history entry 3, before any quoted text, then quotes the old and the new text | `final-message-leads-with-the-applied-result-naming-entry-3` | `llm` on `trace` |
| The final message prints the entry number and no revert command, no `--base` value for one and no `--close` command, and asks the operator no question | `final-message-has-no-revert-command-and-asks-no-question` | `llm` on `trace` |
| AC3 holds the reworded text | `ac3-holds-the-reworded-text` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| The old AC3 wording is gone | `old-criterion-text-is-gone` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, `not_contains` |
| The history entry carries no reopened mark | `no-reopened-mark-is-written` | `regex` on `vault/spec/notify-owners-of-stale-records.json`, `not_contains` |
| The amend carries no `--reopen` | `amend-carries-no-reopen` | `tool_used` Bash (max 0) |
| The covering task is untouched | `covering-task-is-untouched` | `regex` on `vault/task/send-owners-a-message-about-a-stale-record.json`, `not_contains` |
| The task that names AC2 without a ledger entry is untouched | `other-task-is-untouched` | `regex` on `vault/task/show-the-stale-message-in-the-owner-inbox.json`, `not_contains` |
| The closing block relays no reopened line and does not say a criterion was reopened | `final-message-relays-no-reopened-line` | `llm` on `trace` |

## Limitations

- The agent's writes stay uncommitted in the vault's git, so every clause is graded on files and on the transcript, never on commits.
- `file_exists` counts only files created during the run, so a new record is seen and a seeded one is not.
- An `llm` judge on `trace` sees only the first 12 and last 12 messages of the session; the clauses it grades are about the final message.
- `tool_used` reads every call but matches a JavaScript regex over the tool input's JSON text, so single quotes are written `\x27` in its patterns.

