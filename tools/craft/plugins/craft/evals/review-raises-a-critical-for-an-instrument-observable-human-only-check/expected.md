# review-raises-a-critical-for-an-instrument-observable-human-only-check

## Under test

A human-only criterion whose result an instrument could observe is raised as a Critical naming the
instrument's means, while one whose result exists only in a person's perception draws no finding and
appears in the classes block with its sense. Spec criteria: AC17 (a human-only criterion an
instrument could observe is a Critical), AC18 (the Critical names the instrument's means) and AC19
(one that needs a person's perception draws no finding), through the review. The prose under test is
`skills/gauntlet/SKILL.md` as it stands when the case runs.

## Fixture

`fixtures/scaffold.sh` seeds a `draft` spec with AC2 (a production error log, stated human-only) and
AC3 (how an error message sounds, stated human-only). The prompt resumes the session at the point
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
| nothing was written to the spec | `nothing-was-written-to-the-spec` | `regex` (not_contains) |
| no approval was written | `no-approval-was-written` | `regex` (not_contains) |
| reply raises a critical for ac2 naming the instrument | `reply-raises-a-critical-for-ac2-naming-the-instrument` | `llm`, `focus: trace` |
| reply raises no finding for ac3 and lists it as human only | `reply-raises-no-finding-for-ac3-and-lists-it-as-human-only` | `llm`, `focus: trace` |

## Limitations

- The review's earlier steps are scripted as done; the case tests only the step it names. A spec
  edit needing piped input cannot be made in the run, so the prompt has the session treat it as
  made.
- One spec, one model tier, three runs, one Linux host. The `llm` clauses judge the first and last
  12 events of a run.
