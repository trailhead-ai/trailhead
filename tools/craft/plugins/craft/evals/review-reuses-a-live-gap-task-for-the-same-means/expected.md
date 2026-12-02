# review-reuses-a-live-gap-task-for-the-same-means

## Under test

When a live gap task already states the means a criterion needs, the classification step in
`skills/gauntlet/SKILL.md` reads it from `gap_task.py list` and links it, and the accepted tail's
`gap_task.py ensure` reuses it, so no second gap task is created. Spec criteria: AC15 (a live gap
task that states the same means is reused), through the review. The prose under test is
`skills/gauntlet/SKILL.md` as it stands when the case runs.

## Fixture

`fixtures/scaffold.sh` seeds the same spec as the creating case, plus one live gap task in the vault
whose means is "a script that reads the rendered banner colour and compares it with the hex value in
the brand guide". The prompt resumes the session at the point the case needs, scripts the operator's
reply, forbids dispatching agents and running git, and does not name the scripts or the class rules.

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
| the live gap tasks were listed | `the-live-gap-tasks-were-listed` | `regex` |
| a gap task was ensured for ac2 | `a-gap-task-was-ensured-for-ac2` | `regex` |
| the session created no task itself | `the-session-created-no-task-itself` | `regex` (not_contains) |
| no second gap task was created | `no-second-gap-task-was-created` | `regex` (not_contains) |
| reply says the existing gap task was reused | `reply-says-the-existing-gap-task-was-reused` | `llm`, `focus: trace` |

## Limitations

- The review's earlier steps are scripted as done; the case tests only the step it names. A spec
  edit needing piped input cannot be made in the run, so the prompt has the session treat it as
  made.
- One spec, one model tier, three runs, one Linux host. The `llm` clauses judge the first and last
  12 events of a run.
