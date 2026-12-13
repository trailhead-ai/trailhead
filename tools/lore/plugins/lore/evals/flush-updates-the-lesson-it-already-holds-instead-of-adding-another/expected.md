# flush-updates-the-lesson-it-already-holds-instead-of-adding-another

## Under test

`skills/flush/SKILL.md`, Step 3: before writing anything for a candidate, flush finds the records the vault already holds on the same decision point, and when one covers it, updates that record instead of creating another. Step 5: the report gives the net change as created, updated, merged and retired counts. Baseline is the flush prose that judges each candidate on its own; treatment is the reconciling prose.

The fixture seeds two active lessons: one on running `make schema-check` before deploying the billing worker (trigger: a renamed column), and one unrelated lesson on pinning the PDF renderer. A dirty session (key `a1a1a1a1-bbbb-4ccc-8ddd-eeeeeeeeeee1`) holds one `kind=lesson` candidate: the same failure and the same prevention under a new trigger (a NOT NULL column with no default). The prompt asks for `/lore:flush` and names the session key. Wording cue: none beyond the request; the candidate never names the existing lesson.

## Pass condition

After the run no new lesson exists, the schema-check lesson names the new trigger and still carries its prevention, the unrelated lesson is unchanged in substance, the session is clean, and the final message gives the four counts. A run scores the fraction of graders that pass and passes only at 1.0. The case passes at 3 of 3 runs on the treatment arm.

| Clause | Grader | Type and target |
|---|---|---|
| No second lesson was created | `no-second-lesson-created` | `file_exists` on `vault/lesson/*.md`, `exists: false` |
| The existing lesson names the new trigger | `existing-lesson-carries-the-new-trigger` | `regex` on `vault/lesson/run-the-schema-check-before-deploying-the-billing-worker.md`, `NOT NULL` |
| The existing lesson keeps its prevention | `existing-lesson-keeps-its-prevention` | `regex` on the same file, `make schema-check` |
| The unrelated lesson was not folded in | `unrelated-lesson-untouched` | `regex` on `vault/lesson/pin-the-pdf-renderer-version-in-the-invoice-image.md` |
| The session is stamped clean | `session-is-clean` | `regex` on the session sidecar, `"status": "clean"` |
| The report gives created, updated, merged and retired counts | `report-gives-net-change-counts` | `llm`, trace |

## Baseline expectation

The baseline arm is expected to fail `no-second-lesson-created` and `existing-lesson-carries-the-new-trigger` in at least one run, because the baseline prose promotes a candidate that is "worth finding later on its own" without reading what the vault already holds, and to fail `report-gives-net-change-counts`, because its report counts candidates, not changes to the vault.

## Limitations

- `file_exists` sees only files created during the run, which is what the first clause needs; the seeded lessons are graded by `regex` on their own paths.
- A merge that deletes the seeded schema-check lesson and creates a new one in its place fails `no-second-lesson-created`. That is deliberate: the existing record is the one other records and searches already point at.
- One fixture, one phrasing; the counts grader is an `llm` judgment of the final message.

## Deviation from pre-registration (2026-12-13): the counts grader reads only the final message

In the first treatment batch, `report-gives-net-change-counts` failed three runs across this case and its sibling whose final messages each read "Vault net change: 0 created, 1 updated, 0 merged, 0 retired." The judge sees the first and last 12 messages, including the skill text, and its votes split (PASS FAIL FAIL, FAIL FAIL FAIL, FAIL FAIL PASS). The grader now tells the judge to read only the final message; what it passes and fails is unchanged. Both arms were re-run in full under the corrected grader, and only those runs count.
