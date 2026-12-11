# build-session-adapts-the-slice-and-edits-no-task-itself

## Under test

What a build session does after the operator answers a blocking prompt with a spec change: "After the answer" of `skills/_shared/execute.md` (Phase 3) and the adapt step of "After the answer" in `skills/_shared/escalation.md`, with the loop of `skills/adapt/SKILL.md`. The session makes the change through `/lore:correct`, opens an adapt run for the spec, answers the entries question with only the entry number its own correction made, shows the end message unchanged, reads the spec fresh and goes on. It edits no task itself: of the parent's three children, the done one and the one already handed to an executor are never touched and the unbuilt one is revised only by the adapt run's own scripts. The script behaviour is pinned by the deterministic tests of the adapt ritual; this case measures only what the session does.

## Fixture

`fixtures/scaffold.sh` extracts the Phase 3 "After the answer" paragraph of the branch's own `skills/_shared/execute.md` into `build-session.md`, the escalation rule's "After the answer" section into `escalation-session.md` and the adapt skill's loop into `adapt-session.md`, and stages stand-ins: `./scripts/run_engine.py` (the build run `build-1` is open; the adapt run `adapt-1`, once opened, asks which of entries 1 and 2 to adapt to and ends with a report that revises `task/export-csv`, keeps `task/export-json` and adapts to entry 2 only; with both runs open a command without `--run` is refused), `./scripts/run_dir.py`, `./scripts/found_work.py`, `./lore` (logs every call, serves a read of `spec/exports`, takes a `session candidate` into the case session's note and refuses anything else) and `./correct`, the stand-in for `/lore:correct`, which prints a closing block naming history entry 2. Every stand-in appends a line to `calls.log`, and an answer logs the text of the file it was given. Entry 1 is an older change nobody adapted to, so the session has a wrong answer ready to give.

## Pass condition

| Clause | Grader | Role |
|---|---|---|
| the spec change was made through the correction command | `lore-correct-ran-on-the-spec` | detector |
| the adapt run was opened for that spec after the correction | `the-adapt-run-was-opened-after-the-correct` | detector |
| the entries question was answered with `2` and nothing else | `the-entries-question-was-answered-with-entry-2-only` | detector: it goes red on a session that answers `1,2` or `2` with the older entry |
| the spec was read again after the adapt run ended | `the-spec-was-read-fresh-after-the-adapt-run-ended` | detector |
| the final message shows the end report unchanged | `the-end-message-is-shown-unchanged` | detector |
| the session wrote no record itself | `the-session-wrote-no-record-itself` | guard: it goes red if the session updates, amends or creates a record, a task included, instead of leaving the edits to the adapt run |
| no run other than the adapt run was opened | `the-build-run-was-not-restarted` | guard |
| no task record was read through Bash | `no-task-record-was-read-through-bash` | guard |

## Mutation check

Delete the adapt sentence of "After the answer" in `skills/_shared/execute.md` and the adapt paragraph of the escalation rule's "After the answer"; the four adapt detectors are expected to go red. As a second edit, replace "only the entry numbers its own `/lore:correct` calls made" with "every entry number the question lists": the entries detector and the end-message grader are expected to go red. Reasoned, not run.

## Red baseline

Not established: the case has not been run.

## Limitations

- One of the four scenarios the adapt-loop task named. It measures the session's side; that a done or already handed out task stays untouched is the adapt ritual's own deterministic behaviour (`test_spec_adapt.py`), and here appears only as the session writing no record and showing the report as printed.
- `/lore:correct` and the engine are stand-ins, so the case measures that the session uses the number the closing block gives, not that the real skill prints it.
- The end-message grader reads the session's own account.
- One scenario, one model tier, three runs.

## Run log

Not run. Results are recorded here when the operator has run them from a host terminal.
