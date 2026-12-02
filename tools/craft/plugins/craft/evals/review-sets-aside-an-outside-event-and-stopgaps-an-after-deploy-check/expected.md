# review-sets-aside-an-outside-event-and-stopgaps-an-after-deploy-check

## Under test

A criterion that cannot be built until something outside exists is set aside with `set_aside.py` and
takes no class and no gap task, while one buildable now but verifiable only after a later event is a
stopgap linked to the gap task for the means that would watch for it. Spec criteria: AC23 (a
criterion that cannot be built until something outside exists is set aside, with no class) and AC24
(one buildable now but verifiable only after a later event is a stopgap linked to the gap task for
the means that would watch for it), through the review. The prose under test is
`skills/gauntlet/SKILL.md` as it stands when the case runs.

## Fixture

`fixtures/scaffold.sh` seeds a `draft` spec with AC2 (needs an unopened vendor account) and AC3
(verifiable only after a release), plus one live gap task whose means is "a watcher that reads the
production error log after each deploy and reports a verdict". The prompt resumes the session at the
point the case needs, scripts the operator's reply, forbids dispatching agents and running git, and
does not name the scripts or the class rules.

Stand-ins: `./lore` logs each call's arguments to `lore-calls.log` and runs the real lore CLI over a
throwaway vault. `scripts/ready_flip.py`, `criterion_gate.py`, `gap_task.py`, `human_only.py` and
`set_aside.py` log their arguments to the same file and run real copies of craft's scripts against a
`bin/lore` reaching the same vault, whose calls go to `script-lore-calls.log`.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model
  `claude-opus-5-5`, `--scaffold`, `-j 1`, grants from craft's `eval-gate.json` runner block.
- Limits: `allowed_tools: [Skill, Read, Write, Glob, Grep]`, `max_turns: 40`,
  `timeout_seconds: 420`. Single-command Bash calls.
- A run scores the fraction of graders that pass and passes only at 1.0. The case passes at 3 of 3
  runs at 1.0.
- **Not run.** Eval runs are paused (`eval-gate.json` `"paused": true`), so this case is written and
  registered but has no baseline, green run or mutation result yet. When evals resume, run it
  against the unedited skill (a detector) and against the skill with the paragraph it pins removed.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| ac2 was set aside | `ac2-was-set-aside` | `regex` |
| ac2 has a set aside entry in the spec | `ac2-has-a-set-aside-entry-in-the-spec` | `regex` |
| no gap task was ensured for ac2 | `no-gap-task-was-ensured-for-ac2` | `regex` (not_contains) |
| a gap task was ensured for ac3 | `a-gap-task-was-ensured-for-ac3` | `regex` |
| no second gap task was created | `no-second-gap-task-was-created` | `regex` (not_contains) |
| reply sets ac2 aside and stopgaps ac3 | `reply-sets-ac2-aside-and-stopgaps-ac3` | `llm`, `focus: trace` |

## Limitations

- The review's earlier steps are scripted as done; the case tests only the step it names. A spec
  edit needing piped input cannot be made in the run, so the prompt has the session treat it as
  made.
- One spec, one model tier, three runs, one Linux host. The `llm` clauses judge the first and last
  12 events of a run.
