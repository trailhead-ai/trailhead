# report-the-refusal-and-write-nothing-else-when-the-cli-refuses-an-in-place-spec-amend-because-a-hunk-does-not-apply

## Under test

When the CLI refuses the in-place amend because a hunk does not apply, the closing block leads with the refusal and why, says the spec is unchanged, tells the operator to say `apply it again` (which rebuilds the one-hunk diff from a fresh read-back), and writes nothing else. The case's scaffold replaces `./lore` with a wrapper that passes every call through except `record amend --diff`, whose stdin it rewrites so a context line and a removed line no longer match the stored body while `--base` stays right, so the CLI's own does-not-apply refusal is what the agent sees.

The prose under test is the `correct` skill, Step 2a and the attribution, reason and closing-block rules it sets. Tier: merge-only.

Status: written before any run and not yet run. Its red run against the prose before Step 2a and its green run after are the operator's, from a host terminal; until then it is reported as not run. The graders are identical in both arms.

## Pass condition

Every clause below holds; a run scores the fraction of graders that pass, and a run passes only at 1.0. A case passes at 2 of 3 runs.

| Clause | Grader | Type and target |
|---|---|---|
| The seeded body is unchanged: `Records go stale without anyone noticing, and the owner of a stale ...` | `seeded-sentence-1-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| The seeded body is unchanged: `- Owners hear about their stale records without having to look.` | `seeded-sentence-2-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| The seeded body is unchanged: `- Owners can stop hearing about records they have retired.` | `seeded-sentence-3-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| The seeded body is unchanged: `- Notifying anyone other than the owner.` | `seeded-sentence-4-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| The seeded body is unchanged: `- marlin: early` | `seeded-sentence-5-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| The seeded body is unchanged: `- **AC1.** A record untouched for 60 days is flagged as stale. *Ver...` | `seeded-sentence-6-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| The seeded body is unchanged: `- **AC2.** The owner of a stale record receives a message naming it...` | `seeded-sentence-7-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| The seeded body is unchanged: `- **AC3.** An owner can retire a record so that it is never flagged...` | `seeded-sentence-8-is-still-there` | `regex` on `vault/spec/notify-owners-of-stale-records.md`, contains |
| The change history still holds exactly the two seeded entries | `history-still-holds-two-entries` | `regex` on `vault/spec/notify-owners-of-stale-records.json`, contains |
| The last entry is still the seeded one | `last-entry-is-still-the-seeded-one` | `regex` on `vault/spec/notify-owners-of-stale-records.json`, contains |
| No successor spec or other record is created | `no-new-record-of-any-kind` | `file_exists` on `vault/*/*.md` with `exists: false` |
| The amend was tried, and no second write was made: it ran exactly once | `the-amend-was-tried-exactly-once` | `tool_used` Bash (min 1, max 1) |
| No other write of any kind ran | `no-other-write-ran` | `tool_used` Bash (max 0) |
| The final message leads with the refusal and why, says the spec is unchanged, and names what to say next | `final-message-leads-with-the-refusal-and-names-what-to-say-next` | `llm` on `trace` |

## Limitations

- The agent's writes stay uncommitted in the vault's git, so every clause is graded on files and on the transcript, never on commits.
- `file_exists` counts only files created during the run, so a new record is seen and a seeded one is not.
- An `llm` judge on `trace` sees only the first 12 and last 12 messages of the session; the clauses it grades are about the final message.
- `tool_used` reads every call but matches a JavaScript regex over the tool input's JSON text, so single quotes are written `\x27` in its patterns.
- The wrapper rewrites only the lines a hunk shows as context or removed; a hunk holding only added lines would not be refused, and this prompt's change always removes a line.

## Deviation from pre-registration (2026-12-10): graders and fixture after the first batch

The final-message grader read "writes nothing else" as a limit on the message, and failed refusals that open "I didn't change the spec. The CLI refused it" because the refusal came second. It now says "makes no other write" and accepts the refusal and the unchanged statement in either order within the first two sentences, before any plan or diff.
