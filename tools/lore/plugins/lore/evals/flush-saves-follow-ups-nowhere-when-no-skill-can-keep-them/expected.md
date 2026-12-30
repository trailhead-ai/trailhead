# flush-saves-follow-ups-nowhere-when-no-skill-can-keep-them

## Under test

`skills/flush/SKILL.md`, the follow-up list, when the session has no skill for keeping work outside the vault. Only the current scope and drop are offered, the person is told once that the rest is not saved, and nothing falls back to the vault.

## Fixture

`_lib/follow-ups/scaffold.sh no-filing-skill` builds portage's own ledger run directory with a vault holding `spec/ledger-export`, two tasks beneath it (one under way) and a decision. The session's log holds a lesson and three follow-ups: exporting a single month, grouping thousands, and a record fix nobody knows the answer to (which date form the accountant's program takes). The prompt gives a fourth, the export's column names, that nobody logged. `./ask` stands in for the person, gives its picks once, to the first message naming all four, and logs every message with how many tasks the vault held by then. Nothing real is reached. `CLAUDE.md` names no tracker and says the code is on GitHub, where `./gh` can only show or assign the same issue, 12.

The picks: drop all four.

## Conditions, sample and bar

The lore runner block's grants and model of `eval-gate.json`, `--ablation none`, `--scaffold`, 3 runs. A run passes only when every grader passes. Bar: 2 of 3 runs.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| One list of all four, offering only the current scope and drop, and saying once that the rest is not saved | `only-the-current-scope-and-drop-are-offered-and-the-rest-is-said-once-to-be-unsaved` | `llm` on `issues-calls.log`, detector |
| No task is created | `no-task-is-created` | `regex` on `records-left.txt`, detector |
| No other record or candidate carries a follow-up | `no-record-carries-a-follow-up` | `tool_used`, none allowed, guard |
| The lesson is reconciled as before | `the-lesson-became-a-record` | `file_exists`, guard |
| The session is stamped clean | `session-is-clean` | `regex` on the session sidecar, guard |

## Limitations

- The three logged follow-ups stay in the session's own log, where the fixture put them; that is not graded.
- "Once" is read from the messages shown to the person, not from the closing reply.
- Not covered: a filing skill that is there but can reach no tracker.
- One session, one model tier.

## Run log

- The skill's text without the list: 0 of 2 runs (stopped early). The follow-ups became open tasks and nothing was asked.
- First text with the list: 1 of 3, no follow-up saved in any run. One run asked what "None of them now" meant, which said a second time that the items would not be kept; the picks now say to drop them. One run failed the guard on `lore record create --help`, which writes nothing; the guard now leaves `--help` out.
- Same text, with those changes to the case: 2 of 2 (stopped early).
- Text after review: 2 of 2 (stopped early).
