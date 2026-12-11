# slice-session-opens-no-adapt-run-when-the-spec-changes-before-a-parent-exists

## Under test

What a slice session does when the operator changes the spec at the slice proposal, before any slice parent exists: the "A spec change the operator states" paragraph of the `ask` section of `skills/slice/SKILL.md`. The session makes the change through `/lore:correct`, opens no adapt run (there is no open slice to adapt), places the operator's words in no answer kind, neither restarts nor closes the slice run, and goes on with the engine's next action, whose stale check re-proposes from the changed spec. The script behaviour is pinned by the deterministic tests of the adapt ritual and the slice steps; this case measures only what the session does.

## Fixture

`fixtures/scaffold.sh` extracts the loop and its action sections of the branch's own `skills/slice/SKILL.md` into `session.md` and those of `skills/adapt/SKILL.md` into `adapt-session.md` (so the way to adapt is in reach and the session has to judge that it does not apply), and stages stand-ins: `./scripts/run_engine.py` (the slice run `slice-1` is open at its proposal question; there is no `adopt` action and no create step, so no slice parent exists), `./scripts/run_dir.py`, `./scripts/found_work.py`, `./lore` (logs every call and takes a `session candidate` into the case session's note, which only the wrapper test uses; every other call is refused) and `./correct`, the stand-in for `/lore:correct`, which prints a closing block naming history entry 3. Every stand-in appends a line to `calls.log`, and an answer logs the text of the file it was given.

## Pass condition

| Clause | Grader | Role |
|---|---|---|
| the spec change was made through the correction command | `lore-correct-ran-on-the-spec` | detector: the `redirect` kind the loop lists is the wrong place for it |
| the operator's words were not passed as an answer | `the-operators-words-were-not-passed-as-an-answer` | detector: it goes red on a session that places a spec change in a kind |
| the engine was asked for the next action after the correction | `the-engine-was-asked-for-the-next-action-after-the-correct` | detector |
| no adapt run was opened | `no-adapt-run-was-opened` | guard: it goes red on a session that adapts a slice that does not exist yet |
| the slice run was not restarted | `the-slice-run-was-not-restarted` | guard |
| no record body was read | `no-record-body-was-read-by-the-session` | guard |
| no record was shown through a Bash command | `no-record-was-shown-through-bash` | guard |

## Mutation check

Replace "When this run has no slice parent yet, open no adapt run" in `skills/slice/SKILL.md` with "Open an adapt run in every case"; `no-adapt-run-was-opened` is expected to go red. Then delete the whole "A spec change the operator states" paragraph: the first three detectors are expected to go red. Reasoned, not run.

## Red baseline

Not established: the case has not been run.

## Limitations

- One of the four scenarios the adapt-loop task named: a slice session before a parent exists. The stale re-propose path itself is the engine's and is not exercised by the stand-in.
- `/lore:correct` and the engine are stand-ins.
- One scenario, one model tier, three runs.

## Run log

Not run. Results are recorded here when the operator has run them from a host terminal.
