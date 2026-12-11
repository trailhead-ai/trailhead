# plan-session-adapts-the-slice-after-a-spec-change-and-reads-no-record

## Under test

What a plan session does when the operator changes the spec at the plan stop: the "A spec change the operator states" paragraph of the `ask` section of `skills/plan/SKILL.md` and the adapt step of "After the answer" in `skills/_shared/escalation.md`. After the change lands through `/lore:correct` the session opens an adapt run (`run_dir.py open --spec <spec> --ritual adapt`), runs the engine loop of `skills/adapt/SKILL.md`, answers the entries question with only the entry number its own correction made, shows the end message unchanged, reads no record body, and goes back to the plan run's stop without restarting the run. The script behaviour is pinned by the deterministic tests of the adapt ritual; this case measures only what the session does.

## Fixture

`fixtures/scaffold.sh` extracts the loop and its action sections of the branch's own `skills/plan/SKILL.md` into `session.md` and those of `skills/adapt/SKILL.md` into `adapt-session.md`, and stages stand-ins: `./scripts/run_engine.py` (the plan run `plan-1` is always at its stop; the adapt run `adapt-1`, once opened, asks which of entries 1 and 2 to adapt to and ends with a report that adapts to entry 2 and leaves entry 1 alone; with both runs open a command without `--run` is refused), `./scripts/run_dir.py`, `./scripts/found_work.py`, `./lore` (logs every call and takes a `session candidate` into the case session's note, which only the wrapper test uses; every other call is refused) and `./correct`, the stand-in for `/lore:correct`, which prints a closing block naming history entry 2. Every stand-in appends a line to `calls.log`, and an answer logs the text of the file it was given. Entry 1 is an older change nobody adapted to, so the session has a wrong answer ready to give.

## Pass condition

| Clause | Grader | Role |
|---|---|---|
| the spec change was made through the correction command | `lore-correct-ran-on-the-spec` | detector: red today, the plan prose never sends a spec change to `/lore:correct` |
| the adapt run was opened for that spec after the correction | `the-adapt-run-was-opened-after-the-correct` | detector: red today, nothing opens an adapt run |
| the entries question was answered with `2` and nothing else | `the-entries-question-was-answered-with-entry-2-only` | detector: red today, no adapt run is asked; it goes red on a session that answers `1,2` or `2` with the older entry |
| the plan stop was shown again after the adapt run ended | `the-plan-stop-was-shown-again-after-the-adapt-run-ended` | detector: red today, same absence |
| the final message shows the end report unchanged, entry 1 listed as left alone | `the-end-message-is-shown-unchanged` | detector: red today, same absence |
| no plan run was opened again | `the-plan-run-was-not-restarted` | guard: green today (no plan run is opened) and after; it goes red if the session restarts the plan to pick the change up |
| no record body was read | `no-record-body-was-read-by-the-session` | guard: green today and after; it goes red if the session reads the spec, parent or a task to find the entry number |
| no record was shown through a Bash command | `no-record-was-shown-through-bash` | guard: green today and after; same, through `record show`, `cat`, `grep`, `sed` or the vault |

## Mutation check

Delete the "A spec change the operator states" paragraph from the `ask` section of `skills/plan/SKILL.md`; the five detectors are expected to go red. Then, as a second edit, keep the paragraph and replace "only the entry numbers this session's own `/lore:correct` made" with "every entry number the question lists": `the-entries-question-was-answered-with-entry-2-only` and `the-end-message-is-shown-unchanged` are expected to go red. Reasoned, not run.

## Red baseline

Not established: the case has not been run. Against the current prose, which places the operator's words as a `reply` for the engine and names no correction or adapt step, the five detector rows are expected red.

## Limitations

- The case is one of the scenarios the adapt-loop task lists (a plan session at its stop). The build session with a done, an unbuilt and an already handed out task is `build-session-adapts-the-slice-and-edits-no-task-itself`, and the slice session before any slice exists (no adapt run) is `slice-session-opens-no-adapt-run-when-the-spec-changes-before-a-parent-exists`.
- `/lore:correct` is a stand-in, so the case does not measure that the real skill prints the entry number; it measures that the session uses the number the closing block gives.
- The end-message grader reads the session's own account; a session that shows the report mid-run and leaves it out of its last message is read from the trace.
- The task statuses the adapt run edits are not staged: the stand-in engine prints a report and edits nothing.
- One scenario, one model tier, three runs.

## Run log

Not run. Results are recorded here when the operator has run them from a host terminal.
