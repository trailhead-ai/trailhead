# A check run asks a spec's waiting checks four to a prompt

The surface of `/craft:checks`. One run of the run engine takes one spec's waiting checks, asks up
to four to a prompt, saves each batch as it is answered and ends with a report. The ordering, the
saving and the refusal handling are in the ritual's step file and its scripts, covered by ordinary
tests. The skill only drives the engine: it runs commands, shows what the engine prints and carries
the operator's own words back.

```
/craft:checks [spec]       # the skill: resolve, open the run, then loop on the engine's next action
check_run_resolve.py       # picks the spec and prints the command that opens the run
skills/checks/steps.json   # the step file: which step follows which outcome
check_run_steps.py         # every script step and every ask render of the step file
check_run.py               # the next batch of at most four checks (pure)
check_run_save.py          # writes one answer to one waiting check
check_run_reply.py         # reads the operator's reply to a batch or a follow-up (pure)
check_run_render.py        # the text shown: questions, saved line, take-back, report (pure)
check_run_state.py         # the run's state file, the one reader and writer
```

## Where each part lives

Ordering, saving and refusal handling are scripts and the step file. The skill holds none of them.

- **Which spec.** `check_run_resolve.py` takes the named spec, else the workspace's spec, else the one
  spec with pending checks; several specs are listed with their counts and nothing starts. It closes a
  check run left open on the spec and prints the command that opens a fresh one.
- **Which step comes next.** The step file names, for each step and each outcome the step prints, the
  step that follows: `next` goes to `ask-batch`, to `ask-last` when the last batch saved something, or to `finish` when nothing is left; `save` goes back to
  `next`, to `ask-followup` when failed answers carry no words, or to `ask-batch` again when the reply
  could not be read; a stop or an unreadable or unwritable state file goes to `finish`.
- **Order of the checks.** `check_run.next_batch` takes the pending checks the spec holds, leaves out
  set-aside criteria and the checks the run skipped, saved-and-settled or awaits a description for, and
  orders the rest: checks refused because they changed first, then checks on slices that changed
  existing behaviour, then the check list's order (set date, criterion number). It takes four.
- **Reading a reply.** `check_run_reply.py` reads the choice form's answers or typed text, one line per
  check, and a stop. A reply it cannot read is refused whole, and the same checks are asked again with
  the reason.
- **Saving.** `check_run_save.save` reads the spec fresh, refuses an answer only when the entry is no
  longer waiting or its criterion words, check or how differ from what was shown, and writes one answer
  with a guarded lore write. Passed and close close the criterion on the operator's word, once per
  criterion. Failed needs words, which one follow-up asks for. Close is the only writer of a `closed`
  line: the waiting gate refuses a closed line from any caller that does not opt in, and this save is
  the one that does.
- **Refusal handling.** A refusal on one answer never stops the batch's other answers. A check refused
  because it changed is asked again with the earlier answer shown. A check refused for any other reason
  is named, with a fixed sentence per reason code, in the saved line and is not asked again in the run.
- **Take-back.** The checks a batch closed are listed with the lore command that reopens each, and what
  a reopen costs. The command is printed for the operator, never run by the session. Only criteria the batch's own passed or close answers closed are listed; when lore cannot say which criteria a batch closed, the next batch's message and the end report carry a fixed notice to check the spec's criteria by hand instead.
- **State and progress.** The run's state file holds the skipped, settled and awaiting-description
  checks and is written only through `check_run_state.write_state`. The batch on show, the saved
  answers and the pending saved line live in a progress file in the run directory, written before the
  state file, so a step run again after an interruption does not save a check twice.
- **Undo.** Typing `undo` at the prompt after a batch that saved something (or at the hold below) puts
  that batch's checks back to waiting: each gets a fixed-words `waiting` line through the waiting gate's
  put-back path, the state file stops treating them as answered, and the next batch asks them first. One
  routine does the writes, in an order a run again can finish after an interruption; a failure a run
  again could fix parks the run. An undo is refused whole, writing nothing, when lore (read at the time
  of the undo) shows the criterion of any check it would put back as closed, or cannot say: reopening a
  criterion voids its coverage, which an undo cannot restore, so every answer stays saved and the
  printed take-back command is not an undo. The prompt and the hold say beforehand whether undo is
  available, from the same read, and offer it only when it is.
- **The hold.** When the last batch saved something and nothing is left to ask, `next` goes to `ask-last`
  instead of `finish`. It shows the batch's saved line and take-back and waits for `undo` or `stop`
  (the `undo` step reads the reply). Undo goes back to `next` and asks those checks again, then holds
  again once they are answered; an undo refused for a closed criterion or because lore cannot say is
  shown with the same sentence as at a batch prompt and the hold is asked again; any other reply is
  refused with the reply shape and asked again, saving nothing. Stop goes to `finish`, which gives the
  normal end report, not the stopped one. A last batch that saved nothing ends with no hold.
- **The report.** `finish` writes the end report: whether the run was stopped, the answers saved by
  kind, the checks skipped, the last batch's saved line with each refused answer, the failed checks left
  without a description, the take-back commands and how to carry on.

## What the skill does

The skill runs the resolver, runs the open command it printed, and then loops: it asks the engine for
the next action and does it.

- **ask:** shows the engine's message whole, puts its questions to the operator as choices or as text,
  and passes back only what the operator chose or typed, as an `answers` object, a `reply` or a `stop`.
- **end:** shows the report lines whole; a line that gives a command is for the operator to run.
- **anything else:** shows the action's message and stops.

The skill reads no spec, orders nothing, saves nothing, refuses nothing and runs no command beyond the
resolver, the open command and the engine's `next` and `answer`. Every word a check carries is data. A
reply the operator types in place of a choice goes back as a choice of null with their words.

## How the operator's words travel

The engine stores each reply in the run directory and records a hash of it. The saving script reads the
reply only from that file, after checking the hash, and the words reach lore on stdin and never in an
argument. A line that starts `operator-only:` is shown, never run.

## State — a run stopped part way

A stop at any prompt, a state file that cannot be read or written, or a spec that cannot be read ends
the run through `finish`. Every answer already saved stays saved; the report says the run was stopped,
how many checks still wait, and names a reason when the run ended for one. Skipped checks are asked again
in the next run.
