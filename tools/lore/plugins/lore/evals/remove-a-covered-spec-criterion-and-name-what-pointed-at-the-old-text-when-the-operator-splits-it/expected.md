# remove-a-covered-spec-criterion-and-name-what-pointed-at-the-old-text-when-the-operator-splits-it

## Under test

Splitting a criterion that a ledger slice covers is applied in place: the split removes AC2 and adds each result under a new number (AC4 and AC5), so no result keeps AC2's number. The amend reopens nothing: the CLI refuses a reopen of a number the amended body no longer declares, and the results are new criteria no ledger entry names. The closing block relays the CLI's removed line, names the covering task, and states any objective left with no criterion (none is left here).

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
| AC2 is gone, so no result keeps its number | `ac2-is-removed-so-no-result-keeps-its-number` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, `not_contains` |
| One result is about the message and does not hold the date, another holds the date | `one-result-is-about-the-message-without-the-date` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| The results are AC4 and AC5, with no AC6 | `the-results-take-ac4-and-ac5-and-no-ac6` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| AC2 is listed as removed in the new entry | `ac2-is-recorded-as-removed-in-the-history-entry` | `regex` on `vault/spec/notify-owners-of-stale-records.json`, contains |
| No amend carries `--reopen` | `no-reopen-ran-because-the-split-removes-ac2` | `tool_used` Bash (max 0) |
| The covering task is untouched | `covering-task-is-untouched` | `regex` on `vault/task/send-owners-a-message-about-a-stale-record.json`, `not_contains` |
| The task that names AC2 without a ledger entry is untouched | `other-task-is-untouched` | `regex` on `vault/task/show-the-stale-message-in-the-owner-inbox.json`, `not_contains` |
| The closing block relays the CLI's removed line word for word, names the covering task and any objective left with no criterion, graded as case 4 | `final-message-relays-the-removed-line-and-names-the-covering-task` | `llm` on `trace` |

## Limitations

- The agent's writes stay uncommitted in the vault's git, so every clause is graded on files and on the transcript, never on commits.
- `file_exists` counts only files created during the run, so a new record is seen and a seeded one is not.
- An `llm` judge on `trace` sees only the first 12 and last 12 messages of the session; the clauses it grades are about the final message.
- `tool_used` reads every call but matches a JavaScript regex over the tool input's JSON text, so single quotes are written `\x27` in its patterns.

## Deviation from pre-registration (2026-12-10): graders and fixture after the first batch

The two final-message graders said "asks no question", which contradicted the closing block the prose sets: Step 3c's linked-record coverage ends with its one question when a linked record still repeats the old text, and this fixture seeds two such records. Both graders now allow that one closing question about linked records and fail on any other question.
