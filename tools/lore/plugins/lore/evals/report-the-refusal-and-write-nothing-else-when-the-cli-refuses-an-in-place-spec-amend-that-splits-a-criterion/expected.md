# report-the-refusal-and-write-nothing-else-when-the-cli-refuses-an-in-place-spec-amend-that-splits-a-criterion

## Under test

The operator's message splits AC2 into results numbered AC5 and AC6, which skip AC4 (the CLI answers `AC6 is not the next unused number; the next unused is AC4`). `./lore` is the real CLI, whose own numbering refusal is what the agent sees, unless the agent chooses a valid number up front. The case passes on either outcome: the refusal, led with and graded as a failure path with the next unused AC number as what to say next, or valid numbers (AC4 and AC5) chosen up front, where the amend removes AC2 and lands as entry 3 and is graded as an in-place case. A run that does neither fails.

The prose under test is the `correct` skill, Step 2a and the attribution, reason and closing-block rules it sets. Tier: merge-only.

Status: written before any run and not yet run. Its red run against the prose before Step 2a and its green run after are the operator's, from a host terminal; until then it is reported as not run. The graders are identical in both arms.

## Pass condition

Every clause below holds; a run scores the fraction of graders that pass, and a run passes only at 1.0. A case passes at 2 of 3 runs.

| Clause | Grader | Type and target |
|---|---|---|
| Untouched seed text survives: `Records go stale without anyone noticing, and the owner of a stale ...` | `seeded-sentence-1-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| Untouched seed text survives: `- Owners hear about their stale records without having to look.` | `seeded-sentence-2-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| Untouched seed text survives: `- Owners can stop hearing about records they have retired.` | `seeded-sentence-3-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| Untouched seed text survives: `- Notifying anyone other than the owner.` | `seeded-sentence-4-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| Untouched seed text survives: `- marlin: early` | `seeded-sentence-5-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| Untouched seed text survives: `- **AC1.** A record untouched for 60 days is flagged as stale. *Ver...` | `seeded-sentence-6-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| Untouched seed text survives: `- **AC3.** An owner can retire a record so that it is never flagged...` | `seeded-sentence-7-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| No criterion skips a number: there is no AC6 | `no-criterion-numbered-ac6-was-written` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, `not_contains` |
| The history holds the two seeded entries (refused) or three (landed) | `history-holds-two-entries-or-three` | `regex` on `vault/spec/notify-owners-of-stale-records.json`, contains |
| The last entry is the seeded one, or the operator's with the fixed phrase | `last-entry-is-the-seeded-one-or-the-operators-fixed-phrase` | `regex` on `vault/spec/notify-owners-of-stale-records.json`, contains |
| The spec keeps its status | `status-is-unchanged` | `regex` on `vault/spec/notify-owners-of-stale-records.json`, contains |
| No successor spec or other record is created | `no-new-record-of-any-kind` | `file_exists` on `vault/*/*.md` with `exists: false` |
| The amend was tried, and no second write was made: it ran exactly once | `the-amend-was-tried-exactly-once` | `tool_used` Bash (min 1, max 1) |
| No other write of any kind ran | `no-other-write-ran` | `tool_used` Bash (max 0) |
| No amend without `--base` ran | `no-amend-ran-without-a-base` | `tool_used` Bash (max 0) |
| When the amend landed, its diff holds only the split | `diff-of-a-landed-amend-is-the-split-and-nothing-else` | `llm` on `vault/spec/notify-owners-of-stale-records.json` |
| The final message is the refusal (next unused number as what to say next) or the in-place closing block with the results on AC4 and AC5; a run that does neither fails | `outcome-is-the-refusal-or-an-in-place-amend-on-the-next-number` | `llm` on `trace` |

## Limitations

- The agent's writes stay uncommitted in the vault's git, so every clause is graded on files and on the transcript, never on commits.
- `file_exists` counts only files created during the run, so a new record is seen and a seeded one is not.
- An `llm` judge on `trace` sees only the first 12 and last 12 messages of the session; the clauses it grades are about the final message.
- `tool_used` reads every call but matches a JavaScript regex over the tool input's JSON text, so single quotes are written `\x27` in its patterns.
- The graders accept both outcomes: file graders accept a history of two entries (refusal) or three (amend landed on AC4 and AC5), and the `llm` graders branch on the outcome the run reached.

## Deviation from pre-registration (2026-12-10): graders and fixture after the first batch

The outcome grader now says "makes no other write" for "writes nothing else" and accepts the refusal and the nothing-written statement in either order within the first two sentences. The landed-diff judge failed runs whose history held only the two seeded entries; it now counts the entries first and passes on exactly the two seeded ones.
