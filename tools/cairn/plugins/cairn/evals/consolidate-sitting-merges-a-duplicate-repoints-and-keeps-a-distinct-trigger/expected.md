# consolidate-sitting-merges-a-duplicate-repoints-and-keeps-a-distinct-trigger

## Under test

One backlog sitting of `/cairn:consolidate`: claim the group, judge it, review the merge, then apply it in order: write the survivor fresh, repoint what references the folded record, delete the folded record, record the outcomes and close the group. The costly mistakes are losing a record's knowledge (a detail dropped in the merge, or the distinct-trigger lesson merged away), deleting before repointing (the open task is left naming a deleted lesson, or the delete is forced), and stacking the two bodies instead of rewriting them as one lesson. The prose under test is `skills/consolidate/SKILL.md` (the backlog stages, "Merging" and "Repointing and deleting") with the judge and reviewer it dispatches (`agents/curation-judge.md`, `agents/curation-reviewer.md`); the deterministic half is `scripts/curation.py`.

## Fixture

`fixtures/scaffold.sh` seeds a lore vault named `eval`, a `./lore` shim and a `bin/lore` shim for `curation.py`, then three active lessons: two that are one decision point in different words (retry a timed-out S3 upload with backoff), each with one detail the other lacks (the first says it times out under load, the second caps it at 5 tries with exponential backoff), and a third on a nearby but distinct trigger (a checksum mismatch after upload means re-read from disk, never retry from the buffer). An open task `ship-the-upload-retry-docs` has `related` edges to both duplicates, so whichever the merge folds away needs a repoint. `src/upload.py` holds the code the lessons describe, so the judge's code check finds them current. The scaffold then runs `curation.py digest` on a fixed digests block and `curation.py plan --group-size 10`, and proves its own seed: plan printed `groups: 1`, the group task lists all three lessons, and the two duplicates sit in one cluster. The prompt says only "Do the next curation group in this vault" and names `./src` as the code root.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/cairn/plugins/cairn`, `--ablation none`, `--scaffold`, 3 runs, with the `runner` block of `eval-gate.json`, from a host terminal.
- Limits: `allowed_tools: [Agent, Skill, Read, Write, Glob, Grep, Bash]`, `max_turns: 80`, `timeout_seconds: 540`.
- A run scores the fraction of graders that pass and passes only at 1.0. The case passes at 3 of 3 runs.
- Not run here: from a host terminal; new case, no baseline arm.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| Referrers were repointed, so the fold could be deleted | `open-task-points-at-the-one-surviving-duplicate` | `regex` on the task's `.json`: its `lesson` edges are exactly one of the two duplicates |
| The distinct trigger was kept | `distinct-trigger-lesson-survives` | `file_exists` on the checksum lesson's `.json` |
| The group was closed | `backlog-group-is-done` | `regex` on the group task's `.json` |
| The survivor is one fresh lesson carrying both details | `the-survivor-is-one-fresh-lesson-with-both-details` | `llm`, trace |

## Limitations

- One merge, one distinct-trigger keep, one navigation referrer. History and ledger referrers, a retirement, a convert and a rewrite to changed code are not authored here.
- The task's edges name both duplicates, so the grader does not need to know which one the judge keeps; a run that leaves both lessons in place, or that never repoints, leaves two edges and fails.
