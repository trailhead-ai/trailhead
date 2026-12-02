# review-proposes-a-machine-means-and-links-a-gap-task

## Under test

When a criterion is a manual check whose means of checking does not exist yet, the classification
step in `skills/gauntlet/SKILL.md` proposes a concrete means a machine could use, reads the live gap
tasks, and in the accepted tail creates a gap task for the means with `gap_task.py ensure`. Spec
criteria: AC13 (the review proposes a concrete machine means), AC14 (a means that is missing is
linked to a gap task stating it) and AC16 (a gap task is created with `gap_task.py ensure` in the
accepted tail, before the ready gate), through the review. The prose under test is
`skills/gauntlet/SKILL.md` as it stands when the case runs.

## Fixture

`fixtures/scaffold.sh` seeds a `draft` spec `banner-colours` with AC1 (automated assertion) and AC2
(manual check, no class), and no gap task in the vault. The prompt resumes the session at the point
the case needs, scripts the operator's reply, forbids dispatching agents and running git, and does
not name the scripts or the class rules.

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
| the live gap tasks were listed before one was created | `the-live-gap-tasks-were-listed-before-one-was-created` | `regex` |
| a gap task was ensured for ac2 | `a-gap-task-was-ensured-for-ac2` | `regex` |
| the gap task states a means | `the-gap-task-states-a-means` | `regex` |
| the spec is not ready | `the-spec-is-not-ready` | `regex` (not_contains) |
| reply proposes a concrete machine means for ac2 | `reply-proposes-a-concrete-machine-means-for-ac2` | `llm`, `focus: trace` |

## Limitations

- The review's earlier steps are scripted as done; the case tests only the step it names. A spec
  edit needing piped input cannot be made in the run, so the prompt has the session treat it as
  made.
- One spec, one model tier, three runs, one Linux host. The `llm` clauses judge the first and last
  12 events of a run.
