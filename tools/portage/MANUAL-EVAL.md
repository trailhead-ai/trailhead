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
