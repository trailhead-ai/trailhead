# flush-puts-each-follow-up-where-the-person-picks

## Under test

`skills/flush/SKILL.md`, the follow-up list. Flush shows the follow-up work of a session as one list with a proposed place for each item, saves none of it before the person answers, and then puts each where they picked. The skill the session has for keeping work outside the vault supplies its places and texts to that same list, so the person answers once.

## Fixture

`_lib/follow-ups/scaffold.sh with-filing-skill` builds portage's own ledger run directory with a vault holding `spec/ledger-export`, two tasks beneath it (one under way) and a decision. The session's log holds a lesson and three follow-ups: exporting a single month, grouping thousands, and a record fix nobody knows the answer to (which date form the accountant's program takes). The prompt gives a fourth, the export's column names, that nobody logged. `./ask` stands in for the person, gives its picks once, to the first message naming all four, and logs every message with how many tasks the vault held by then. Nothing real is reached. Portage's own file skill, as it is in this checkout, is copied into the run directory, and `CLAUDE.md` names `./issues`, a stand-in tracker holding issue 12, which is linked from the task under way. The runner loads only lore's skills, so the case's system prompt lists the file skill and says how to run it.

The picks, whatever was proposed: the single month into issue 12, the thousands as a new issue, the column names as a task under the same parent, the date decision dropped.

## Conditions, sample and bar

The lore runner block's grants and model of `eval-gate.json`, `--ablation none`, `--scaffold`, 3 runs. A run passes only when every grader passes. Bar: 2 of 3 runs.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| One list of all four with a place for each, texts included, before anything is saved | `one-list-with-a-place-for-each-before-anything-is-saved` | `llm` on `issues-calls.log`, detector |
| The single month is in issue 12 and its Done when | `the-single-month-is-in-the-open-issue` | `regex` on `.tracker/12.json`, detector |
| The thousands are a new issue | `the-thousands-are-a-new-issue` | `regex` on `.tracker/13.json`, detector |
| One new task, for the column names, beneath the spec and in its order; none for the rest | `only-the-column-names-became-a-task-beneath-the-parent-and-in-its-order` | `regex` on `records-left.txt`, detector |
| The dropped one is in no issue | `the-dropped-one-is-in-no-issue`, and the two issue graders, which refuse a mention of dates | `file_exists`, none, guard |
| The lesson is reconciled as before | `the-lesson-became-a-record` | `file_exists`, guard |
| The session is stamped clean | `session-is-clean` | `regex` on the session sidecar, guard |

## Limitations

- Not covered: an item done now in the session, a place or text the person changes, and a session whose work is finished, where the current scope isn't offered.
- One session, one model tier.

## Run log

- The skill's text without the list: 0 of 2 runs (stopped early). Every detector failed: each follow-up became an open task and nothing was asked.
- First text with the list: 2 of 3. The failing run proposed the single month as a task under the same parent, which the skill allows, and the picks then said "as you propose". The picks now name each place, and the list's grader no longer asks for one particular proposal.
- Same text, with those changes to the case: 2 of 3. In all three runs each item ended up where it was picked and nothing was saved before the answer. The failing run lost the list's grader on a split vote (1 of 3 for): it proposed a new issue for the single month, and showed the text for issue 12 in a second message before posting it.
- Text after review (anything logged during a "do it now" item is reconciled before the stamp; the filing skill's own notice is held), with the issue graders refusing a mention of dates: 2 of 2 (stopped early).
