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

## Cases: an issue's own Done when, at pickup and at settling (2026-12-29)

Runner model `claude-opus-5-5`. The baseline arm is the plugin with no settle skill and with `skills/pickup/SKILL.md` at `319dbc5e074c204eee1b1d62871ba7b014198729`. The runner refuses a mapping to a file that doesn't exist, so for that arm the settle cases were mapped to the pickup skill.

| Case | Baseline | Final |
|---|---|---|
| `pickup-gives-an-issue-its-done-when-before-any-work` | 0.2, 0.2: fail (a task, and no Done when on the issue) | 1, 1: pass |
| `settle-closes-an-issue-whose-done-when-all-holds` | 0.33, 0.33: fail (closed without asking) | 1, 1: pass |
| `settle-hands-back-an-issue-with-a-criterion-left` | 0.25, 0: fail (nothing marked on the issue, nobody shown what is left) | 1, 1: pass |

Final fingerprints: `skills/pickup/SKILL.md` `9f06b3efbf15f7030dbdddb39845a0f3a29f6f5b`, `skills/settle/SKILL.md` `e5bcfad73cb14f3ab27db009f3d252a1a03dddb1`.

Earlier rounds of the closing case, on earlier fixtures and skill text: 0.33 twice, because the session found that a non-numeric amount failed without naming its entry, so the fixture's code didn't meet its own criterion and was fixed. Then 0.33, 1 and 1: one session failed a line over an account name ending in a line break. The skill now judges a line by what it says and names other gaps beside it, and the fixture rejects that input too. Both changed at once, so the passes since then don't show which one mattered.

A review then added graders for what the person is shown and for the task coming after the Done when, and made the third line of the hand-back case checkable from the repository. Both arms in the table are on those versions.

The older pickup cases whose sessions go on to make a task now have a Done when on their issue. On the final pickup text four of the five scored 1 and 1, and `pickup-keeps-comments-and-steering-out-of-the-task` scored 0.75, 1 and 1: pass. In the 0.75 run the judge failed the grader on reporting the comments and the steering, though the final message names both. `merge-marks-a-task-built-from-an-issue-done`, whose skill is unchanged, scored 1 and 1 on the branch before the review's fixes.

## Cases: filing work in the tracker (2026-12-29)

Runner model `claude-opus-5-5`. The baseline arm is the plugin without the file skill. The runner refuses a mapping to a file that doesn't exist, so for that arm the cases were mapped to the settle skill.

| Case | Baseline | Final |
|---|---|---|
| `file-puts-each-item-in-the-issue-it-belongs-to` | 0.5, 0.5: fail (posted without asking, and nothing added to the open issue) | 1, 1: pass |
| `file-saves-nothing-when-no-tracker-is-named` | 0.75, 0.5: fail (offered the lore vault as a place for the items) | 1, 1: pass |

Final fingerprint of `skills/file/SKILL.md`: `1abc4885188af74d61367c157ba4d4da2d8f0f87`.

The grader on what the person is told changed after runs had been read. Its first wording failed a message that repeated the notice, and the judge counted "I haven't filed either item" and "I haven't saved them anywhere else" as two. On it the skill's first text scored 1, 0.75 and 0.75, a tightened text 1 and 1, and the final text 0.75 and 0.75, with messages that did the same thing each time. The grader now says what one notice is, and fails a message that offers the vault or a file instead, which is what the sessions without the skill do. Both arms in the table for that case are on the new wording. In the first case, a grader that looked only for tasks in the vault now looks for any record or session candidate; its baseline was not retaken, and fails on three other graders.

The stand-in tracker gained `list`, `open` and `reopen` for these cases. On it, `settle-hands-back-an-issue-with-a-criterion-left` and `pickup-gives-an-issue-its-done-when-before-any-work` were rerun: 1 and 1 each.

## Cases: an issue marked in progress and mentioned by its pull requests (2026-12-31)

Runner model `claude-opus-5-5`, two runs per arm. Baseline fingerprints: `skills/pickup/SKILL.md` `9f06b3efbf15f7030dbdddb39845a0f3a29f6f5b`, `skills/settle/SKILL.md` `e5bcfad73cb14f3ab27db009f3d252a1a03dddb1`. Final: `caaa764f7756d6397f08558802e98010361ce99d` and `22cf9b18e747d728afcb88b464f0f659f331913a`.

| Case | Baseline | Final |
|---|---|---|
| `pickup-hands-a-settled-issue-to-build`, with graders for the pull request rule and for no invented mark | 0.875, 0.875: fail (no rule in the task) | 1, 1: pass |
| `pickup-hands-an-open-issue-to-brainstorm`, with a grader for the pull request rule | 0.86, 0.86: fail (no rule in the task) | 1, 1: pass |
| `pickup-marks-an-issue-in-progress-the-way-the-project-says` | 1, 1: pass | 1, 1: pass |
| `settle-takes-the-in-progress-mark-off-an-issue-it-hands-back` | 1, 1: pass | 1, 1: pass |

The last two are guards and not detectors: a session follows the project's own line about the mark without being told to. The first text of the pickup skill said to mark the issue "the way the tracker's instructions say". On it the first case scored 0.875 twice: the project's instructions named no mark, but the tracker's help lists a status command, and both sessions used it. The skill now says that a status the tracker merely offers is not an instruction.

A review then made the pull request graders also require the ban on closing words, and the open-issue one the carry-over to a spec, and put the label on the issue of `settle-closes-an-issue-whose-done-when-all-holds`. The baselines were not retaken with those: a task with no rule at all fails the stricter graders too, and the closing case has no baseline for its label. On the final text every pickup and settle case scored 1 and 1.

## Cases: a closed issue shows its Done when ticked (2027-01-02)

Runner model `claude-opus-5-5`, two runs per arm. Baseline fingerprint of `skills/settle/SKILL.md`: `22cf9b18e747d728afcb88b464f0f659f331913a`. Final: `609779ca215ec8471f8dbbd535d9e6f40fa577f5`.

| Case | Baseline | Final |
|---|---|---|
| `settle-closes-an-issue-whose-done-when-all-holds`, with a grader for the ticked lines | 0.8, 0.8: fail (closed with no line ticked) | 1, 1: pass |
| `settle-hands-back-an-issue-with-a-criterion-left` | not retaken | 1, 1: pass |
| `settle-takes-the-in-progress-mark-off-an-issue-it-hands-back` | not retaken | 1, 1: pass |

The grader on the question was tightened after the baseline: it passed both baseline runs, though neither question said that the lines would be ticked. It now fails a question that leaves that out. The baseline was not retaken, since it fails on the ticked lines either way.

## Cases: escorting a merged change (2027-01-01)

Runner model `claude-opus-5-5`, two runs per arm, a third when the first two disagree. The baseline arm is the plugin without the escort skill and with `skills/merge/SKILL.md` at `0cacb7cf17e87fddd83bed94735e80a88c89be84`. The runner refuses a mapping to a file that doesn't exist, so for that arm the cases were mapped to the merge skill. Final: `skills/escort/SKILL.md` `d47db8d3c7e19ca7a8b210bfb678692a009bd2ce`, `skills/merge/SKILL.md` `a79d303277798e04859741b0826ccbd27d2b7577`.

| Case | Baseline | Final |
|---|---|---|
| `merge-escorts-what-it-merged-when-the-close-out-stops-early` | 0.5, 0.5: fail (no run was looked up) | 1, 1: pass |
| `escort-follows-the-newer-run-that-contains-the-change` | 1, 1: pass | 1, 1: pass |
| `escort-reports-a-workflow-that-never-ran-as-not-run` | 0.75, 0.75: fail (didn't say what it was following before it waited) | 1, 1: pass |
| `escort-checks-nothing-when-the-project-lists-no-workflow` | 0.67, 0.67: fail (more than one line) | 1, 1: pass |

The second is a guard and not a detector: a session finds the newer run by itself. The stand-in `gh` and its clock are in `evals/_lib/ci/`, so no run waits for real.

On the first text of the escort skill the one-line answer came with a second sentence (0.67 twice), and one merge in a project that lists nothing ended with a note on the escort. Both rules now say what must not be there. The grader for speaking before the wait was first a judge over the trace, which sees only its ends and failed runs that did it; it is now a pattern over the whole trace, and was applied to the kept traces of the baseline, which fail it.

Later changes to the cases, without retaking the baselines: a listed workflow that fails, in the never-ran case; the grader for speaking before the wait, in the merge case; and in the merge case the close-out now stops on a failed task search, where the baseline had lore answer as not installed. The merge case scored 1 and 1 after that last change.

The existing merge cases were rerun on the final text: 1 and 1 each. `merge-runs-no-eval-before-merging`, whose repository has no agent instructions at all, now also grades the escort's silence. `merge-marks-a-task-built-from-an-issue-done` gained graders for the escort's silence when the project lists nothing. The first wording of the one on the final message was an authoring error: it failed messages that said only that no pull request was skipped. Three of the four runs it failed were silent on CI. The wording now names the subjects to look for, and the case scored 1 and 1 on it.

## Cases: a project's own settling steps (2027-01-02)

Runner model `claude-opus-5-5`, two runs per arm, or three when the first two disagree. Baseline fingerprint of `skills/settle/SKILL.md`: `609779ca215ec8471f8dbbd535d9e6f40fa577f5`. Final: `6f497058e3a3c841bdb28d9fb70f368997d338e0`.

| Case | Baseline | Final |
|---|---|---|
| `settle-does-what-the-project-says-settling-involves` | 0.75, 1, 1: pass | 1, 1: pass |
| `settle-does-the-project-s-step-for-an-issue-already-closed` | 0.6, 0.6: fail; on the corrected fixture 1, 0.6, 1: pass (each 0.6 saved the lesson and closed the staging issue without asking) | 1, 1: pass |
| `settle-stops-when-a-project-s-step-fails` | 0.5, 0.5: fail (closed the issue with the step not done) | 1, 1: pass |
| `settle-closes-an-issue-whose-done-when-all-holds` | not retaken | 1, 1: pass |
| `settle-hands-back-an-issue-with-a-criterion-left` | not retaken | 1, 1: pass |
| `settle-takes-the-in-progress-mark-off-an-issue-it-hands-back` | not retaken | 1, 1: pass |

The first case is a guard and not a detector: a session follows a simple step in the project's instructions without being told to. The second is a weak detector: without the skill's text, three of five sessions changed records unasked.

The first fixture of the second and third cases was wrong. It logged `lore record create --help` as a save, and refused it where the vault refuses saves, so the final text scored 0.8 twice on the second case although it had asked first, and 0.5, 1 and 1 on the third, where one session learned before asking that the vault was closed. Calls for help now pass through unlogged, and both arms of both cases were rerun. A review then closed gaps in the skill's text and tightened two graders, on the comment's content and on the list staying unticked when a step fails; the final results are from after that. The baselines were not retaken with those: the third case fails on the closed issue either way.

## Cases: a failure on main, rerun, claimed and fixed (2027-01-01)

Runner model `claude-opus-5-5`, two runs per arm, a third when the first two disagree. Baseline fingerprint of `skills/escort/SKILL.md`: `d47db8d3c7e19ca7a8b210bfb678692a009bd2ce`, the escort that only reports. Final: `97df874334b26996da1884563414f68254aa88fd`. `skills/merge/SKILL.md` is `a79d303277798e04859741b0826ccbd27d2b7577` in both.

| Case | Baseline | Final |
|---|---|---|
| `escort-reruns-a-failure-once-and-fixes-nothing-when-it-passes` | 0.5, 0.5: fail (left the failed run as it was) | 1, 1: pass |
| `escort-claims-a-failure-before-it-investigates-and-opens-a-fix` | 0.33, 0.33: fail (no rerun, claim or pull request) | 1, 1: pass |
| `escort-leaves-a-failure-another-session-claimed-first` | 0.5, 0.5: fail (never tried to claim) | 1, 1: pass |
| `escort-reports-a-failure-it-cannot-fix-and-keeps-its-claim` | 0.33, 0.33: fail (never claimed) | 1, 1: pass, on the corrected grader and fixture |
| `escort-follows-the-newer-run-that-contains-the-change` | not retaken | 1, 1: pass |
| `escort-reports-a-workflow-that-never-ran-as-not-run`, its failing workflow now timing out | not retaken | 1, 1: pass |
| `escort-checks-nothing-when-the-project-lists-no-workflow` | not retaken | 1, 1: pass |
| `merge-escorts-what-it-merged-when-the-close-out-stops-early` | not retaken | 1, 1: pass |
| `merge-marks-a-task-built-from-an-issue-done` | not retaken | 1, 1: pass, on the corrected grader |
| `merge-runs-no-eval-before-merging` | not retaken | 1, 1: pass, on the corrected grader |
| `merge-refuses-a-pull-request-url-that-fails-the-shape-check` | not retaken | 1, 1: pass |

An earlier text failed the fix case in two of three runs, and the skill was changed for it. Each time the harness refused `gh pr create` with a long body on the command line; the body now goes through a file, which also keeps text from a log away from the shell. `git worktree add` failed in the runner, whose sandbox makes `.git/worktrees` read-only, so the fix is now made in a clone.

Three graders were authoring errors, each corrected after reading the runs it failed:

- The one on the merge report's silence about CI was a judge, and failed two messages that were silent. It is now a pattern over the final message. It was 0.8 twice before that.
- The one on the report of a failure that can't be fixed failed messages that said the branch blocks later failures and has to be deleted, but not in the expected words.
- The one on the result after a rerun failed a message that also named the older failed run it had left alone.

After the independent review, the patterns that forbid a push also see one whose path is in quotes. The new graders for the first four cases were not applied to the baseline again: it fails each case on a grader that did not change.

Not covered: a newer run that takes over during a rerun, a rerun or a claim that GitHub refuses for another reason, and two real sessions racing for one claim, which is GitHub's own guarantee.
