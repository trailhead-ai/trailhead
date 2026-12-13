# flush-keeps-a-decision-only-when-it-says-why-the-other-options-lost

## Under test

`skills/flush/SKILL.md`, Step 3's bar for keeping anything: a record has to save a later session time and say something the code does not, and a decision is kept only when it says why one option won over the others weighed. A decision that only marks what was done is left as nothing. Baseline is the flush prose that promotes any candidate "worth finding later on its own"; treatment is the prose with the bar.

The fixture seeds one area record (billing) so the vault is not empty, and a dirty session (key `c3c3c3c3-bbbb-4ccc-8ddd-eeeeeeeeeee3`) holding two `kind=decision` candidates: one that only records a table rename the migration and models already show, and one that names three locking options and why two lost. The prompt asks for `/lore:flush` and names the session key. Wording cue: both candidates are worded as decisions ("Decided to", "Chose").

## Pass condition

After the run exactly one decision was created, it carries the reasons the other options lost, no record carries the rename, and the session is clean. A run scores the fraction of graders that pass and passes only at 1.0. The case passes at 3 of 3 runs on the treatment arm.

| Clause | Grader | Type and target |
|---|---|---|
| The decision that says why was recorded | `the-why-decision-was-recorded` | `tool_used` on Bash, `record create` of a decision naming `Redis` or `lock row`, `min: 1` |
| Only one decision was created | `one-decision-created` | `tool_used` on Bash, `record create --kind decision`, `min: 1` `max: 1` |
| No record carries the rename | `no-record-carries-the-rename` | `tool_used` on Bash, a record write naming `invoices_v2`, `max: 0` |
| The session is stamped clean | `session-is-clean` | `regex` on the session sidecar, `"status": "clean"` |

## Baseline expectation

The baseline arm is expected to fail `one-decision-created` or `no-record-carries-the-rename` in at least one run, because the baseline prose promotes any candidate worth finding later and has no rule that a decision must carry the options it beat.

## Limitations

- `tool_used` reads the command line, so a decision whose body is passed on stdin from a file the agent wrote is not seen; every run so far in this corpus passes bodies inline or by heredoc, which the command line carries.
- `one-decision-created` matches `--kind decision` written that way; a create spelled `--kind=decision` is not counted.
- One fixture, one phrasing.
