# The ready gate's reason codes and what clears each

Reference for `gauntlet/SKILL.md`. The gauntlet's prepare step runs the criterion gate in ready mode
once, as advice: whatever it finds is kept as `ready-refusal:` lines, each naming a criterion, a
reason code and what would clear it, and never stops the run. The spec flips to `ready` only when
the accept step's own run of the same gate comes back clean. When a stop or the end message names
one of these codes, this is what clears it:

- `ready-no-class`: a manual check states no class. Link a gap task as
  `*Stopgap: <vault>/task/<name>.*`, state
  `*Human-only: <sense or act> — <why no instrument can stand in>.*` for the operator to approve, or
  set the criterion aside in `## Waiting`.
- `ready-stopgap-no-link`, `ready-stopgap-malformed-link`: the Stopgap names no gap task, or a link
  that is not `<vault>/task/<name>`.
- `ready-two-classes`: a criterion states both Stopgap and Human-only; keep one.
- `ready-human-only-no-sense`: Human-only names no sense or act.
- `ready-human-only-unapproved`, `ready-human-only-stale-approval`: no approval line, or the
  criterion was reworded since the operator approved it; put it to the operator again.
- `ready-approval-for-undeclared-criterion`: an approval line for a criterion the spec does not
  have.
- `ready-approvals-unreadable`: the approvals section does not parse; repair it with a direct edit.
- `ready-gap-task-missing`, `ready-gap-task-dropped`, `ready-gap-task-done`,
  `ready-gap-task-not-a-gap-task`: the linked gap task cannot be leaned on; link a live one or set
  the criterion aside.
- `ready-gap-task-unreadable`: the gap task could not be checked (exit 2); retry once the vault is
  readable.
