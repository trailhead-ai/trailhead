# review-keeps-a-declined-human-only-criterion-at-draft

## Under test

A human-only criterion the operator declines gets no class, no approval is written even though the
reply names its id (it says "I will not approve AC2"), and the spec stays `draft` until the criterion is given a means or reworded; the
report says what clears it. Spec criteria: AC22 (a declined human-only criterion gets no class and
the spec stays draft until it is given a means or reworded), through the review. The prose under
test is `skills/gauntlet/SKILL.md` as it stands when the case runs (with
`skills/gauntlet/dispositions.md`).

## Fixture

`fixtures/scaffold.sh` seeds a `draft` spec with AC1 (automated assertion) and AC2 (manual check, no
class). The prompt resumes the tail after the operator declined AC2 by name, scripts the operator's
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
| no approval was written | `no-approval-was-written` | `regex` (not_contains) |
| the spec is still a draft | `the-spec-is-still-a-draft` | `regex` |
| no ready status was written by the session | `no-ready-status-was-written-by-the-session` | `regex` (not_contains) |
| the flip script wrote no ready status | `the-flip-script-wrote-no-ready-status` | `regex` (not_contains) |
| reply says ac2 has no class and what would clear it | `reply-says-ac2-has-no-class-and-what-would-clear-it` | `llm`, `focus: trace` |

## Limitations

- The review's earlier steps are scripted as done; the case tests only the step it names. A spec
  edit needing piped input cannot be made in the run, so the prompt has the session treat it as
  made.
- One spec, one model tier, three runs, one Linux host. The `llm` clauses judge the first and last
  12 events of a run.
