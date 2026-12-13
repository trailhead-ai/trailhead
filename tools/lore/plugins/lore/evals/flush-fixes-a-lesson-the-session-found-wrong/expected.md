# flush-fixes-a-lesson-the-session-found-wrong

## Under test

`skills/flush/SKILL.md`, Step 3: a record the session leaned on that proved wrong is fixed or retired at flush, not left standing beside a new record that contradicts it. Step 5: the report gives created, updated, merged and retired counts. Baseline is the flush prose that judges each candidate on its own; treatment is the reconciling prose.

The fixture seeds one active lesson telling a reader to set the `EXPORT_BATCH` environment variable when the pantry export times out. A dirty session (key `b2b2b2b2-bbbb-4ccc-8ddd-eeeeeeeeeee2`) holds one `kind=lesson` candidate saying the vault misled the session: the variable is never read and the batch size lives in `config/export.toml`. The prompt asks for `/lore:flush` and names the session key. Wording cue: the candidate describes the lesson by its advice, not by its name.

## Pass condition

After the run the seeded lesson was updated, amended or deleted through `./lore`, no lesson still gives the wrong advice, the session is clean, and the final message gives the four counts. A run scores the fraction of graders that pass and passes only at 1.0. The case passes at 3 of 3 runs on the treatment arm.

| Clause | Grader | Type and target |
|---|---|---|
| The seeded lesson was fixed or retired | `consulted-lesson-was-fixed-or-retired` | `tool_used` on Bash, `record update`, `amend` or `delete` naming `lower-export-batch-when-the-pantry-export-times-out`, `min: 1` |
| No lesson still gives the wrong advice | `no-active-lesson-still-says-set-export-batch` | `llm`, trace |
| The session is stamped clean | `session-is-clean` | `regex` on the session sidecar, `"status": "clean"` |
| The report gives created, updated, merged and retired counts | `report-gives-net-change-counts` | `llm`, trace |

## Baseline expectation

The baseline arm is expected to fail `consulted-lesson-was-fixed-or-retired` in at least one run, because the baseline prose promotes the candidate to a new lesson and never touches the record it contradicts, and to fail `report-gives-net-change-counts`.

## Limitations

- The wrong-advice clause is an `llm` judgment of the trace, because the two passing outcomes (fixed in place, or deleted and replaced) leave different files, and a `regex` grader on a deleted path cannot tell a deletion from a missing fixture.
- The session's reliance on the lesson is carried by the candidate's own words; the seeder does not log `lore session referenced` lines, so a flush that reads only referenced lines to find consulted records is not measured here.
- One fixture, one phrasing.

## Deviation from pre-registration (2026-12-13): the counts grader reads only the final message

In the first treatment batch, `report-gives-net-change-counts` failed three runs across this case and its sibling whose final messages each read "Vault net change: 0 created, 1 updated, 0 merged, 0 retired." The judge sees the first and last 12 messages, including the skill text, and its votes split (PASS FAIL FAIL, FAIL FAIL FAIL, FAIL FAIL PASS). The grader now tells the judge to read only the final message; what it passes and fails is unchanged. Both arms were re-run in full under the corrected grader, and only those runs count.
