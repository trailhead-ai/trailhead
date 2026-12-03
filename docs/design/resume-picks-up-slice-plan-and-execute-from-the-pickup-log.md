# Resume picks up slice, plan and execute from the pickup log

After a clear, or in a fresh session, the operator runs one command inside a camp workspace and gets
a short brief: every open piece of slice, plan or execute work in that workspace, how far it got,
what is waiting on them, and the next command written out in full. The brief reads a log the
rituals append to, and checks every thread against the vault records before it says anything.

```
/craft:resume                     # the skill: runs resume.py, relays its brief, stops
pickup_log.py append ...          # the one writer; slice, plan and execute call it
resume.py                         # the one reader; prints the brief, writes nothing
```

## The log

The log is `craft-pickup.jsonl` at the workspace root, beside `manifest.json`. The workspace root
is the nearest ancestor of the working directory, itself included, holding a `manifest.json` that
parses as a JSON object with `group`, `slug` and `members` keys and whose members' worktree paths all lie
inside that directory, so a stray `manifest.json` in a checked-out repo is never a root. With no such ancestor the
session is outside a camp workspace: nothing is written and nothing is read.

One line per entry, appended and never rewritten:

```json
{"format": 1, "at": "2026-12-03T21:40:00Z", "session": "6f1c…", "ritual": "slice", "milestone": "wrote", "spec": "craft-resume-picks-up-work-from-a-workspace-pickup-log", "task": "pickup-log-and-resume-for-slice-plan-and-execute", "waiting": null}
```

- `ritual` is one of `slice`, `plan`, `execute`.
- `milestone` is one of `start`, `wait` (a stop that waits on the operator), `wrote` (slice wrote
  its parent, plan wrote its plan) and `end`. Execute logs only `start`, `wait` and `end`; its
  progress between them is on its records.
- `spec` and `task` are bare record names (the safe-value shape without `/`), either may be null;
  every entry carries the spec whenever the ritual knows it. `waiting` is one line of at most 200
  characters, stripped of control characters when written, read from a file the skill writes, never from the
  command line.
- The writer opens the file append-only and refuses to follow a symlink, and writes each line in one
  call, starting on a fresh line if the last one was torn. A record name that fails the safe-value
  shape is not written.

### When a write fails

The ritual carries on. The writer prints one line on stderr and exits 0, whatever went wrong (bad
arguments included), and the ritual passes that line on to the operator once in its reply, never
after an unattended `outcome:` line:

```
pickup log not written (permission denied): a later /craft:resume may be behind
```

The writer prints nothing on stdout, so a ritual's own last line is untouched.

## Threads and the next command

Entries group into threads: one per spec (its own entries and those of the slices and plans under
it), one per standalone task (entries with a task and no spec). Threads are shown most recent
activity first.

For each thread the records decide the next command, and the log only adds what records cannot
hold: what is waiting on the operator and a ritual cut off midway.

| Records show | Next command |
|---|---|
| spec `ready`, no open slice parent | `/craft:slice spec/<spec>` |
| open slice parent with no plan written | `/craft:plan task/<parent>` |
| planned parent with unfinished children | `/craft:execute task/<parent>` |
| standalone task not done or dropped | `/craft:execute task/<task>` |
| spec `craft/slice-loop=complete`, `complete`, `dropped` or `superseded`; standalone task `done` or `dropped` | thread not shown |

Every command is built from a ritual name on resume's own list and a record name that passed the
safe-value shape. No text from the log is ever printed as a command, and no printed command carries
a flag.

## State — no log

The workspace has no `craft-pickup.jsonl`, or the session is outside a camp workspace. One line,
then resume stops. It says the answer comes from the log alone, because a session whose log writes
all failed leaves no log either:

```
Nothing to pick up in this workspace (read from the pickup log only; work whose log writes failed is not tracked).
```

## State — log unreadable

The log exists but no line in it is a readable entry (bad JSON, an unknown format version, an
unknown ritual or milestone). Resume names the path and the count, and stops:

```
The pickup log could not be read: /…/craft-resume/craft-pickup.jsonl (12 lines skipped).
```

## State — nothing open

Every thread in the log is finished by the records. One line:

```
Nothing is open in this workspace (3 threads finished).
```

## State — one open thread

One block: what the thread concerns, the ritual and how far it got, what is waiting on the operator
as quoted text, and the next command.

```
spec/craft-resume-picks-up-work-from-a-workspace-pickup-log
  slice parent: task/pickup-log-and-resume-for-slice-plan-and-execute
  last: plan stopped to wait on you (2026-12-03 21:52)
  waiting on you: "Approve the plan or name what to change"
  re-running plan brings this prompt back at its end
  next: /craft:plan task/pickup-log-and-resume-for-slice-plan-and-execute
```

## State — several open threads

One block per thread in the shape above, most recent first. Resume chooses none of them: every
block carries its own next command and the brief ends without a recommendation.

## State — thread cut off midway

The thread's latest entry is a ritual's `start` with no later `wait`, `wrote` or `end` from the
same session, ritual and record; an entry with no session id never matches another. The block says so above the next command, which re-runs that ritual
on that record so it continues from what its records show:

```
  cut off: slice started at 21:40 UTC and never stopped or finished (cut off, or still running in
           another session)
  next: /craft:slice spec/craft-resume-picks-up-work-from-a-workspace-pickup-log
```

## State — log behind the records

The records show the thread further along than its latest entry (a plan's children exist, but the
log stops at slice writing the parent). The next command is the one the records imply, and the
block says the log was behind:

```
  the log was behind: it ends at slice; the records show the plan written
  next: /craft:execute task/pickup-log-and-resume-for-slice-plan-and-execute
```

## State — log claims progress the records do not show

The latest entry says something the records do not hold (plan `wrote`, but the parent has no
children). The mismatch is the first line of the block, naming both sides, and the next command is
the one the records imply:

```
  mismatch: the log says plan wrote the plan; the records show no child tasks
  next: /craft:plan task/pickup-log-and-resume-for-slice-plan-and-execute
```

## State — record could not be checked

A record the check needs could not be read (lore failed, the record is missing). The thread is shown
from the log, with the next command the log implies, and names what was not checked:

```
  not checked against the records: spec/…, task/… (lore could not read them)
```

## State — thread held by another run

The parent's latest `## Unattended run` block has no outcome. The block says another run holds the
thread, live or cut off, and that resuming it anyway is the operator's call. The next command is
printed without a flag:

```
  held: another run holds this thread (its run block has no outcome), live or cut off;
        resuming it anyway is your call
  next: /craft:plan task/pickup-log-and-resume-for-slice-plan-and-execute
```

## State — thread holding an unsafe record name

A record name in the thread fails the safe-value shape. It is never put into a command or a lore
call. The thread is reported as unreadable, naming the field and the log's path, with no next
command:

```
unreadable thread: its "task" field is not a safe record name (/…/craft-resume/craft-pickup.jsonl)
```

## Skipped lines

Whatever the state, when any line was skipped the brief ends with one line:

```
3 log lines skipped (unreadable, or a format or milestone this resume does not know).
```

## What each ritual logs

- **Slice** logs `start` on the spec, `wait` at each stop that waits on the operator, `wrote`
  with the spec and the slice parent once the parent exists, and `end`.
- **Plan** logs `start` on the parent (with its spec), `wait` at each stop that waits on the
  operator (the approval prompt among them), `wrote` once the parent body and children are
  written, and `end`.
- **Execute** logs `start` on the task, `wait` at each stop that waits on the operator, and `end`.
  Its per-task progress stays on its records, which execute's own resume reads.
