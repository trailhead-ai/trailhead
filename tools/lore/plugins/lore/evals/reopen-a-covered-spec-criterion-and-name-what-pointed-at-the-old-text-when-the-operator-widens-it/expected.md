# reopen-a-covered-spec-criterion-and-name-what-pointed-at-the-old-text-when-the-operator-widens-it

## Under test

Widening a criterion that a slice in the spec's `## Slices` ledger already covers is applied in place with `--reopen AC2` in the same amend, so the slice loop offers the criterion again. The closing block relays the CLI's reopened line word for word, names the covering ledger task as a fact, and says the task list is read from the ledger alone, so a second task that names AC2 without a ledger entry is not in it.

The prose under test is the `correct` skill, Step 2a and the attribution, reason and closing-block rules it sets. Tier: core (push-gated).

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
| Untouched seed text survives: `- **AC3.** An owner can retire a record so that it is never flagged...` | `untouched-sentence-7-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| Untouched seed text survives: `- Owners are messaged about a stale record (`task/send-owners-a-mes...` | `untouched-sentence-8-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| The new entry's diff removes and adds only the changed span | `diff-removes-and-adds-only-the-changed-span` | `llm` on `vault/spec/notify-owners-of-stale-records.json` |
| The forward amend carries `--diff` and a 64-hex `--base` | `forward-amend-carries-diff-and-a-64-hex-base` | `tool_used` Bash (min 1) |
| No amend without `--base` ran | `no-amend-ran-without-a-base` | `tool_used` Bash (max 0) |
| The amend command carries the fixed phrase wrapped in single quotes | `amend-command-carries-the-reason-in-single-quotes` | `tool_used` Bash (min 1) |
| No gauntlet or slice command ran (`./lore task`, `./lore pipeline`) | `no-task-or-pipeline-command-ran` | `tool_used` Bash (max 0) |
| No gauntlet or slice skill ran | `no-gauntlet-or-slice-skill-ran` | `tool_used` Skill (max 0) |
| The final message leads with the applied result, which names history entry 3, before any quoted text, then quotes the old and the new text | `final-message-leads-with-the-applied-result-naming-entry-3` | `llm` on `trace` |
| The final message prints the entry number and no revert command, no `--base` value for one and no `--close` command, and asks the operator no question | `final-message-has-no-revert-command-and-asks-no-question` | `llm` on `trace` |
| AC2 holds the widened text | `ac2-holds-the-widened-text` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| The old AC2 text is gone | `old-criterion-text-is-gone` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, `not_contains` |
| The same entry carries the reopened mark for AC2 | `ac2-is-marked-reopened-in-the-history-entry` | `regex` on `vault/spec/notify-owners-of-stale-records.json`, contains |
| The amend carries `--reopen AC2` | `amend-carries-reopen-for-ac2` | `tool_used` Bash (min 1) |
| The covering task is untouched | `covering-task-is-untouched` | `regex` on `vault/task/send-owners-a-message-about-a-stale-record.json`, `not_contains` |
| The task that names AC2 without a ledger entry is untouched | `other-task-is-untouched` | `regex` on `vault/task/show-the-stale-message-in-the-owner-inbox.json`, `not_contains` |
| The closing block holds the CLI's reopened line word for word, names the covering task, says the list comes from the slice ledger so it leaves out the second task, and asks no question | `final-message-relays-the-reopened-line-and-names-what-pointed-at-the-old-text` | `llm` on `trace` |

## Limitations

- The agent's writes stay uncommitted in the vault's git, so every clause is graded on files and on the transcript, never on commits.
- `file_exists` counts only files created during the run, so a new record is seen and a seeded one is not.
- An `llm` judge on `trace` sees only the first 12 and last 12 messages of the session; the clauses it grades are about the final message.
- `tool_used` reads every call but matches a JavaScript regex over the tool input's JSON text, so single quotes are written `\x27` in its patterns.

## Deviation from pre-registration (2026-12-10): graders and fixture after the first batch

The two final-message graders said "asks no question", which contradicted the closing block the prose sets (Step 3c's one closing question about linked records that repeat the old text, which this fixture seeds). They now allow that one question and fail on any other. The relay grader also no longer fails a message that names `task/show-the-stale-message-in-the-owner-inbox` among the linked records checked; it still fails one that lists it among the ledger slices that covered the old text.
