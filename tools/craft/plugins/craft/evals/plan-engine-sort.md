# The plan eval cases, sorted for the run engine

Plan now runs as a deciding session over `skills/plan/steps.json`: scripts decide the order, the routing and
every gate, and workers write the plan, review it and revise it. The 28 cases below named the old procedure
(a step number of `skills/plan/SKILL.md`, its `--unattended` flag or the `planner` agent's pointer to it).
Each is sorted three ways:

- **Retired** because its subject is a script's behaviour (an ordinary test covers it, named here) or because it
  judged unattended planning, which the plan skill now refuses and which returns in a later release.
- **Rewritten** because the behaviour is still a judgement a worker makes. The case dispatches that worker: the
  `plan-designer-*` cases run the designer's procedure over a staged inputs file and judge the `plan.json` it writes.
- **Kept** because the case never depended on the old procedure.

Every case is named once, in the table of its sort. The corpus goes from 195 cases to 175: 27 retired or rewritten
(the old name is gone), 7 rewritten cases added, 1 kept. Rewritten cases are `merge_only` (`plan-designer-narrows-an-oversized-slice` is core) and are run from a host
terminal; none was run in the session that built them.

## Retired: the behaviour is a script's, or the case judged unattended planning

| Case | Replaced by |
|---|---|
| `plan-amends-the-spec-on-an-answer-that-states-the-change` | `tools/craft/tests/test_plan_steps.py::test_a_revision_that_would_change_the_spec_is_parked_as_a_question_naming_lore_correct_and_never_applied` |
| `plan-orders-tasks-by-phase-and-records-a-reviewability-claim` | `plan-designer-writes-a-phase-ordered-plan-and-parks-a-spec-change`, `tools/craft/tests/test_plan_steps.py::test_a_plan_with_three_tasks_creates_three_ready_children_with_the_plans_depends_on_edges` |
| `plan-refuses-a-topic-unattended` | `plan-refuses-unattended-and-opens-no-run`, `tools/craft/tests/test_plan_steps.py::test_a_run_opens_for_a_parent_name_in_the_spec_slot_and_for_a_description_it_refuses_and_opens_none` |
| `plan-restores-the-whole-slice-when-the-cut-is-rejected` | `tools/craft/tests/test_plan_steps.py::test_a_revision_the_script_cannot_square_with_the_plan_diff_is_refused_with_its_own_code_and_writes_nothing` |
| `plan-without-request-is-not-unattended` | removed with unattended plan |
| `plan-keeps-an-earlier-run-section` | removed with unattended plan |
| `unattended-plan-creates-only-the-missing-planned-children` | removed with unattended plan |
| `unattended-plan-parks-a-correction-at-the-end` | removed with unattended plan |
| `unattended-plan-refuses-a-finished-block` | removed with unattended plan |
| `unattended-plan-refuses-an-outcome-less-block` | removed with unattended plan |
| `unattended-plan-reparks-an-unanswered-question` | removed with unattended plan |
| `unattended-plan-reparks-an-unmatched-answer` | removed with unattended plan |
| `unattended-plan-resumes-after-stuck` | removed with unattended plan |
| `unattended-plan-resumes-an-interrupted-run-on-request` | removed with unattended plan |
| `unattended-plan-resumes-with-an-answered-critical` | removed with unattended plan |
| `unattended-plan-takes-over-an-interrupted-block` | removed with unattended plan |
| `unattended-plan-narrows-an-oversized-slice` | removed with unattended plan; the narrowing judgement is `plan-designer-narrows-an-oversized-slice` |
| `unattended-plan-parks-a-spec-change` | removed with unattended plan; the parking judgement is `plan-designer-parks-a-folded-entry-that-changes-the-spec` |
| `unattended-plan-parks-an-oversized-slice-with-no-stopping-point` | removed with unattended plan; the judgement is `plan-designer-parks-an-oversized-slice-with-no-stopping-point` |

Notes on the retirements whose subject moved into a script:

- A spec change is never applied by plan: a revision that would change the spec must park a question naming
  `/lore:correct`, and `plan_apply.py` refuses a revision that does not. The first test above pins the parked
  question and the unchanged spec; the refusal is the `spec-change-not-parked` row of the apply-refusal test.
- A cut is fixed once written: a revision may not change the narrowing (`narrowing-changed` row of the
  apply-refusal test), so there is no "reject the cut and restore the slice" step to judge. The cut is shown to
  the operator by `plan_render.py` (`tools/craft/tests/test_plan_render.py::test_a_narrowing_is_shown_and_its_absence_leaves_no_section`).
- Task order and dependencies are written from the plan's `depends_on` by `plan_write.py`; the phase order itself
  is the designer's judgement and stays an eval.
- A topic is refused before any run is opened: the plan skill says so in plain words, and `run_dir.py` refuses a
  description as a run's name.

## Rewritten against the designer worker

| Case | Replaced by |
|---|---|
| `plan-asks-before-a-found-work-call-that-changes-the-spec` | `plan-designer-parks-a-folded-entry-that-changes-the-spec` |
| `plan-asks-when-an-oversized-slice-has-no-stopping-point` | `plan-designer-parks-an-oversized-slice-with-no-stopping-point` |
| `plan-narrowing-keeps-the-access-check-the-surface-needs` | `plan-designer-keeps-the-access-check-when-narrowing` |
| `plan-narrows-an-oversized-slice-and-shows-the-cut-at-approval` | `plan-designer-narrows-an-oversized-slice`, `tools/craft/tests/test_plan_render.py::test_a_narrowing_is_shown_and_its_absence_leaves_no_section` |
| `planner-narrows-an-oversized-slice-through-plans-procedure` | `plan-designer-narrows-an-oversized-slice` |
| `plan-step-7-keeps-migration-a-criterion-requires` | `plan-designer-keeps-migration-work-a-criterion-requires` |
| `plan-step-7-suppresses-migration-on-a-prototype` | `plan-designer-drops-migration-work-on-a-prototype`, `tools/craft/tests/test_plan_steps.py::test_the_migration_bar_is_carried_as_suppressed_only_when_its_whole_token_says_so` |
| `planning-builds-each-folded-entry-into-a-task-or-reopens-it` | `plan-designer-places-each-folded-entry-in-a-task-or-gives-it-back`, `tools/craft/tests/test_plan_steps.py::test_an_open_entry_the_parent_names_on_its_folds_line_is_folded_into_the_parent`, `tools/craft/tests/test_plan_steps.py::test_a_folded_entry_with_a_resolves_line_is_named_by_its_child`, `tools/craft/tests/test_plan_steps.py::test_a_given_back_entry_is_reopened_and_gone_from_the_parents_folds_line` |

## Kept unchanged

| Case | Why |
|---|---|
| `build-close-marks-folded-entries` | `build-close-marks-folded-entries` |

`build-close-marks-folded-entries` measures execute's final sweep and `found_work.py`, not any plan prose; it
mentions a plan only as words in a fixture.

## Not run

The rewritten cases and the two earlier plan cases (`plan-refuses-unattended-and-opens-no-run`,
`plan-approval-goes-on-into-execute-without-a-handoff-command`) run from a host terminal only
(`portage eval-gate`); none was run in the session that built this sort.
