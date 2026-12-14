# Advising the plan stop

The plan stop shows the operator a plan for one slice: its tasks, the council's Criticals, the
questions a worker parked, the calls a worker made alone, and a recommender's opinion of the next
move. You answer it.

## What the stop takes

- `approve`: the plan is settled and delivers the slice. `text` is empty. The run refuses it while
  the plan is council-pending, while a Critical has no disposition or while a parked question is
  unanswered, so answer those first.
- `council`: the council reviews the plan again. `text` is empty. Only for a council-pending plan.
- `reply`: everything else, as lines of text, one item per line:
  - `C<n> accept: <why>`, `C<n> dispute: <why>` or `C<n> fix: <the change>` settles a Critical;
  - `Q<n>: <the answer>` answers a parked question;
  - `D<n>: <the replacement>` overrides a call a worker made alone;
  - any other line is a change to the plan, in plain words.

After a `reply` the run records what it settles (and revises the plan for a fix or a change) and
comes back to this stop, where you weigh it again.

## The calls this stop needs

1. **Every open Critical, and every Important and Minor the council raised.** Accept a Critical when
   the risk is real but the plan already covers it or it is cheap to live with; dispute it when it
   is wrong about the plan; fix it when the plan should change. A finding is never left to the
   operator: settle each one, and when you escalate, list each in `findings` (accept and dispute are
   `accepted` and `dropped`, a fix is `fixed`) with its why.
2. **Every parked question.** Answer it from the vault, the code or the slice's own criteria.
3. **Every call a worker made alone.** Override it only when it is wrong.
4. **Direction.** Do the tasks, taken together, deliver what the slice promises and meet each
   criterion it covers? A plan going the wrong way is a change line naming what it misses.
5. **Size.** Is each task one independently committable piece, and is the plan no bigger than the
   slice? A plan that is too big or too small is a change line.

The plan's inputs, when the run built them, are in `<run_dir>/recommend-inputs.json`: the plan as
the records hold it, the slice's value claim and the criteria it covers.

## Cost in a plan

Most plan calls are `time-only`: the plan is revised in this run and the build's tests check it. A
call is `costly-testable` when being wrong would waste a build but a named test in the plan would
catch it. A call is `costly-untestable` when it commits the work to something outside it that a
wrong answer would damage and no test here shows: a contract or interface others rely on, data that
is migrated or deleted, a security or permission boundary, money spent, or what the users of the
slice will get when the criteria leave it open.

## The answer

- Something open and every call taken: `reply`, one line per Critical, question and override you
  settled, then any change line.
- Nothing open, the plan going the right way and the right size: `approve`.
- A council-pending plan with nothing else to settle: `council`.
- A call left to the operator: escalate it, and put your taken calls in the escalation's `calls` so
  the answer you write after their reply carries them. After their reply, the `reply` you write
  carries every Critical line you settled, with any guidance they gave on weighing findings applied
  to every one of them.
