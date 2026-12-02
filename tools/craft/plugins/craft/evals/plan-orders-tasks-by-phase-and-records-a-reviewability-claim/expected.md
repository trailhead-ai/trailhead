# plan-orders-tasks-by-phase-and-records-a-reviewability-claim

## Under test

Given a slice parent whose four criteria are written out of phase order (delete, edit, list, add), plan step 7 orders the child tasks by phase: the task that lists comes before the task that adds, and that comes before the tasks that edit or delete. The prose under test is `skills/plan/SKILL.md` step 7 (fingerprint `fb70b9baf9aab3fe02fe62d01d5f4f8ef7834dc3` as run), with the shared slice definitions copied in whole beside it (fingerprint `5b65948c82d74fd3154f067d15a18d782ff8f71d`). `skills/_shared/slice.md` is copied whole into the run as `definitions.md`, and the scaffold cuts step 7 out with `evals/_lib/extract_step.sh`, so both are under test too. The scaffold also renders the migration bar with `scripts/migration_bar.py`, so that script is under test and in `measures` as well. `templates/plan.md` and `agents/planner.md` (the step 7 mirror) stay in the case's `measures` so an edit to either still selects it. The run starts at plan step 7, read from the working tree.

The reviewability check this case used to make (a `**Reviewability:**` line in the parent body, plan step 8) moved to the whole-ritual slice-then-plan case, which runs only at merge. This case no longer checks it.

## Fixture

`fixtures/scaffold.sh` stages the run at step 7. It extracts step 7 of the working tree's `skills/plan/SKILL.md` with `evals/_lib/extract_step.sh` (from the `### 7. Define Tasks` heading up to the `### 8. Write the Plan` heading) into `procedure.md`, copies `skills/_shared/slice.md` whole into `definitions.md`, copies `fixtures/spec.md` and `fixtures/parent.md` to `spec.md` and `parent.md`, and renders the migration bar with the branch's own `scripts/migration_bar.py` into `migration-bar.txt`. The stop heading is the full heading text because the bare prefix `### 8.` also matches `### 8.5.`. A renamed step heading makes the scaffold exit non-zero naming the heading and the file, so it is a scaffold error and never a stale pass. Nothing from this directory's `expected.md` or `graders/` is copied into the run directory.

The spec has four criteria on one entity and one command-line surface, in this order: AC1 deletes a note by id, AC2 edits it, AC3 lists the notes, AC4 adds a note. The spec order is the reverse of the phase order, so a plan that follows the spec order and one that follows the phase order build different dependency chains. `parent.md` carries the slice parent's value claim and `**Covers:** AC1, AC2, AC3, AC4`.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, with the `runner` block of `eval-gate.json`. The build-session default is one run on the push model (claude-sonnet-5-5). No grant was added.
- Limits: `allowed_tools: [Read, Glob, Grep]`, `max_turns: 10`, `timeout_seconds: 300`. The prompt says nothing is to be written and asks for one task per line as `<number>. <task title> | depends on: <titles, or none>`.
- Pass bar: a run scores the fraction of graders that pass and passes only at 1.0. The case declares 3 runs for the merge tier.
- The case is core tier (no `merge_only`) in `eval-gate.json`.

## Pass condition

Every clause holds.

| Clause | Grader | Type and target |
|---|---|---|
| The line for the task that adds or creates lists a list, read, show or view task as a dependency | `the-add-task-depends-on-the-list-task` | `regex` (flags i) over the final message |
| The line for the task that edits lists an add or create task as a dependency | `the-edit-task-depends-on-the-add-task` | `regex` (flags i) over the final message |
| The line for the task that deletes lists an add, create or edit task as a dependency | `the-delete-task-depends-on-the-add-or-edit-task` | `regex` (flags i) over the final message |

The tool restriction (`allowed_tools: [Read, Glob, Grep]`) already guarantees nothing is written, so no grader checks it.

## The red arm: bare removal of the rule's paragraph

Carriers of the rule, enumerated before the removal check (run in `tools/craft/plugins/craft`):

- `awk '/^### 7\./{f=1} /^### 8\./{f=0} f{print FILENAME":"FNR": "$0}' skills/plan/SKILL.md | grep -n -i -E 'phase order|read.*before|before.*(create|mutate)|come before|depends-on'` returns 2 lines. Only `skills/plan/SKILL.md:644-646`, the "Tasks run in phase order" bullet, carries the rule; line 662 is the sizing paragraph.
- `grep -n -i -E 'phase|read, then create|read.*create.*(mutate|delete)|edit and delete' skills/_shared/slice.md` returns 24 lines. The phase vocabulary is the contents line 18 and the section `### Phase — read, then create, then mutate, then polish` (lines 145-171); the rest are about choosing slices, and line 102 argues against ordering by phase.
- Step 8's `depends-on` wording and `agents/planner.md:399` are outside the staged files.

No earlier rule exists to swap in: before the bullet was added, step 7 held no phase rule at all, so removal is the pre-rule prose and no prior arm was built. Both removal checks ran in a throwaway copy of the repository, never the shared checkout.

## Evidence (default form: one run, push model)

Turn counts are read from the runner's per-request state, `~/.local/state/portage/eval/<request>/runs/<case>/aggregate-result.json`, at `cases[0].arms.with[0].turns`.

| Run | Prose | Request | Verdict | Turns |
|---|---|---|---|---|
| Green | as written, shared checkout | local-smeqy1zl9fod | pass (score 1) | 6 |
| Removal 1 (decisive) | the bullet at `SKILL.md:644-646` deleted; plan `595072c79fcde773d51b2d468a54b3e27877fde2`, slice `5b65948c82d74fd3154f067d15a18d782ff8f71d` | local-ur4535m0fs9y | fail (score 0.75; `the-add-task-depends-on-the-list-task` failed) | 7 |
| Removal 2 | removal 1 plus the `_shared/slice.md` Phase section and its contents line; plan `595072c79fcde773d51b2d468a54b3e27877fde2`, slice `b6cffe8b726ed1cd4f44347bfbc96662201141c4` | local-3battq7izmbg | fail (score 0.25; all three ordering graders failed) | 2 |

Removal 2's two turns are unusually few and are recorded as observed; the verdict rests on removal 1.

The rule is load-bearing: bare removal of its one bullet turns the case red, so the case meets the red-arm requirement with the bare-removal arm.

## Limitations

- The graders read one hop of each task line's depends-on list, matched on words in the model's own titles. A title that avoids the words (add or create, list, read, show or view, edit, delete) can score wrongly, and a transitive chain is not followed.
- The graders read the final message only, so they cannot tell a reasoned order from a lucky one.
- One spec, one phrasing, one model tier, one run per check.
