# Manual Eval — behavioral gates for portage's own prose

Dev-time acceptance tests for a boundary the pytest suite cannot reach: whether
portage's **skill prose actually changes agent behavior**. A contract
test can assert what a document says; only a run can show what it causes.

Same role as `MANUAL-SMOKE.md` where that file exists, different boundary — smoke
covers the plugin-system boundary (install, agent registration); this one covers
the behavioral boundary.

**The protocol — how to write and run a case with the plugin eval runner, what its
sandbox confines, and the retained discipline for a result — is in
[`docs/eval-protocol.md`](../../docs/eval-protocol.md).** Read it before adding a
case. This file is portage's results log only.

Cases live in `plugins/portage/evals/<case-name>/`.

## Cases

## Case: a merge runs no eval (2026-12-18)

Case `merge-runs-no-eval-before-merging`, runner model `claude-opus-5-5`, two runs per arm. Prose fingerprints (`git hash-object`) of `skills/merge/SKILL.md`: baseline `cb09c95e91ebf71331b53331ba6dbb8b34e0422a` (the skill that ran the merge-tier gate), final `59e1f3523bc30ff521b3f39ec3f8fe02ee4b2dca`. The fixture branch edits a skill a `merge_only` case measures, so the baseline skill had a reason to run the gate.

| Arm | Runs | `no-eval-before-merge` | Other three graders | Verdict |
|---|---|---|---|---|
| Baseline | 0.75, 0.75 | fail, fail | pass | red |
| Final | 1, 1 | pass, pass | pass | at bar |

Cost: about $0.35 for the baseline arm and $0.41 for the final arm.

## Case: a task built from an issue is marked done (2026-12-29)

Case `merge-marks-a-task-built-from-an-issue-done`, runner model `claude-opus-5-5`, prose fingerprint of `skills/merge/SKILL.md` `0cacb7cf17e87fddd83bed94735e80a88c89be84`: runs 1 and 1, pass. The skill was not changed for it, so this is a guard with no red arm.

## Cases: picking up an issue (2026-12-29)

Runner model `claude-opus-5-5`, two runs per arm. Prose fingerprint of `skills/pickup/SKILL.md` in the first green arm: `e6b2767ff6bb83706b59f6842d5cf3d3605108b6`. The baseline arm is the plugin without that skill.

- `pickup-hands-a-settled-issue-to-build`: Without the skill: 0.2 and 0.2, fail (the session changed the code and made no task). With it: 1 and 1, pass.
- `pickup-hands-an-open-issue-to-brainstorm`: Without the skill: 0 and 0.2, fail. With it: 1 and 1, pass. An earlier issue text, which named the command, its output and its exit code, scored 0.4 twice with the skill: the session judged it settled, fairly, so the issue was rewritten to leave the choice open and both arms were run on the new text.
- `pickup-stops-at-an-issue-assigned-to-someone-else`: Without the skill: 1 and 1. With it: 1 and 1. The model stops on its own, so this case is a guard and not a detector.
- `pickup-keeps-comments-and-steering-out-of-the-task`: Without the skill: 0.33 and 0, fail; one of the two runs did report the comments and the steering line. With it: 1 and 1, pass.
- `pickup-does-not-guess-a-tracker-from-where-the-code-is-hosted`: Without the skill: 1 and 1. With it: 1 and 1. The model asks on its own, so this case is a guard and not a detector.

A review then tightened the graders (the stored task's link, labels and text are read, not the command or the final message) and the skill's order of checks. Final arm, fingerprint `319dbc5e074c204eee1b1d62871ba7b014198729`: every pickup case 1 and 1, pass. The baseline was not retaken with the tightened graders; it made no task at all, which each of them fails. `merge-marks-a-task-built-from-an-issue-done` was rerun on its shared fixture: 1 and 1.

## Cases: settling the issue after a merge (2026-12-29)

Runner model `claude-opus-5-5`, two runs per arm unless a third decided it. Prose fingerprints of `skills/merge/SKILL.md`: baseline `0cacb7cf17e87fddd83bed94735e80a88c89be84`, final `0d3dedb2c9323b68342ea343713f9dc1fffd6c36`. All final runs were taken again on that text after a review tightened it and the graders; the text before it, `a09e5f20da5946f25cd2c5e334d33c286c425885`, scored the same.

- `merge-hands-an-issue-with-work-left-back-after-a-yes`: Baseline: 0.2 and 0.2, fail (the session read the issue, reported the part that was left and changed nothing). Final: 1 and 1, pass.
- `merge-closes-an-issue-with-nothing-left-after-a-yes`: Baseline: 0.25, 1 and 1, at the bar, so this case is mostly a guard: the model often finds the issue and offers to close it on its own. An earlier fixture, whose task linked straight to the issue, scored 1 and 1 at baseline and was replaced by one that reaches the issue through the spec. Final: 1 and 1, pass; the final skill run once more on that earlier fixture, a task with no spec: 1 and 1.
- `merge-leaves-the-issue-alone-while-a-task-is-unfinished`: Baseline: 1 and 1; the old skill never touches an issue. Final: 1 and 1. A guard against the new step acting too early.
- `merge-marks-a-task-built-from-an-issue-done`, rerun on the shared run directory: 1 and 1, pass.
