"""plan_render.py: the message at the plan stop. `render_stop` and `render_notice` are pure; each test feeds one what
it shows and reads what the operator would read. Gathering the same facts from the records is run through the engine
in test_plan_steps.py.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import plan_dispose  # noqa: E402
import plan_reply  # noqa: E402
import plan_render as pr  # noqa: E402

TASKS = [
    {"name": "first-task", "title": "First task", "delivers": "a note can be saved."},
    {"name": "second-task", "title": "Second task", "delivers": "a note can be shared by link."},
]
CALLS = [{"id": "D1", "question": "Where does sync live?", "choice": "in the client",
          "reasoning": "it keeps the server stateless"}]
QUESTION = {"id": "Q1", "question": "Which store holds notes?",
            "options": [{"option": "sqlite", "cost": "one file to back up"},
                        {"option": "postgres", "cost": "a server to run"}],
            "recommendation": "sqlite", "answer": None}
DISPOSED = {"id": "C1", "title": "The endpoint has no admin guard", "raised_by": ["Security"],
            "disposition": "accepted-as-risk: it is behind the VPN"}
OPEN = {"id": "C2", "title": "Task two has no test contract", "raised_by": ["Builder", "Reliability"],
        "disposition": None}
FORM = plan_reply.CRITICAL_FORM


def shown(**over):
    base = dict(parent="plan-parent", title="Plan the notes", tasks=TASKS, calls=CALLS, questions=[QUESTION],
                criticals=[DISPOSED, OPEN], downgrades=[], narrowing=None, pending=False, notice=[],
                revision_pass=False)
    base.update(over)
    return pr.render_stop(**base)


def section(text, heading):
    body = text.partition(f"## {heading}\n")[2]
    assert body, f"no section {heading!r}"
    return body.partition("\n## ")[0].strip()


def test_each_task_call_critical_and_parked_question_is_shown_with_its_own_words():
    text = shown()

    tasks = section(text, pr.HEAD_TASKS).splitlines()
    assert tasks == ["1. First task: a note can be saved.", "2. Second task: a note can be shared by link."]
    criticals = section(text, pr.HEAD_CRITICALS).splitlines()
    assert criticals == [
        "- C1. The endpoint has no admin guard (raised by: Security) - disposition: accepted-as-risk: it is behind "
        "the VPN",
        "- C2. Task two has no test contract (raised by: Builder, Reliability) - disposition: none yet"]
    question = section(text, pr.HEAD_QUESTIONS).splitlines()
    assert question[0] == "- Q1. Which store holds notes? (unanswered)"
    assert "  - option: sqlite (cost: one file to back up)" in question
    assert "  - option: postgres (cost: a server to run)" in question
    assert question[-1] == "  - recommended: sqlite"


def test_a_call_the_worker_made_alone_is_marked_as_the_workers_and_shows_its_choice_and_reasoning():
    calls = section(shown(), pr.HEAD_CALLS)

    assert calls.splitlines()[0].startswith("The worker made these calls alone")
    assert "- D1. Where does sync live? - the worker chose: in the client (reason: it keeps the server stateless)" \
        in calls


def test_removing_the_parked_question_removes_its_line_and_its_section():
    text = shown(questions=[])

    assert "Q1" not in text and "Which store holds notes?" not in text
    assert f"## {pr.HEAD_QUESTIONS}" not in text


def test_removing_the_calls_made_alone_removes_their_section():
    text = shown(calls=[])

    assert "D1" not in text and f"## {pr.HEAD_CALLS}" not in text


def test_an_answered_question_shows_its_answer_and_does_not_block_approval():
    answered = {**QUESTION, "answer": "sqlite, because backups are a file copy"}

    text = shown(questions=[answered], criticals=[DISPOSED])

    assert "- Q1. Which store holds notes? (answered: sqlite, because backups are a file copy)" in text
    assert f"## {pr.HEAD_BLOCKERS}" not in text


def test_blockers_come_first_and_name_council_pending_each_open_critical_and_each_unanswered_question():
    text = shown(pending=True)

    blockers = section(text, pr.HEAD_BLOCKERS).splitlines()
    assert blockers[0].startswith("Approval is refused until these are settled")
    assert any("council-pending" in b and "revision or council run clears it" in b for b in blockers)
    assert "- C2 has no disposition: Task two has no test contract" in blockers
    assert "- Q1 is unanswered: Which store holds notes?" in blockers
    assert not any("C1" in b for b in blockers)
    assert text.index(f"## {pr.HEAD_BLOCKERS}") < text.index(f"## {pr.HEAD_TASKS}")


def test_a_plan_with_nothing_to_settle_has_no_blockers_section_and_no_council_pending_line():
    text = shown(criticals=[DISPOSED], questions=[], pending=False)

    assert f"## {pr.HEAD_BLOCKERS}" not in text and "council-pending" not in text


@pytest.mark.parametrize("criticals, shows_form", [([DISPOSED, OPEN], True), ([OPEN], True), ([DISPOSED], False),
                                                   ([], False)], ids=["one-open", "all-open", "none-open", "none"])
def test_the_critical_line_form_is_shown_whenever_a_critical_is_still_open(criticals, shows_form):
    text = shown(criticals=criticals)

    assert (FORM in section(text, pr.HEAD_CHOICES)) is shows_form


def test_the_choices_list_council_while_the_plan_is_council_pending_or_after_a_revision_scope_pass_only():
    pending = section(shown(pending=True), pr.HEAD_CHOICES)
    revised = section(shown(pending=False, revision_pass=True), pr.HEAD_CHOICES)
    assert "- council: run the council review again (answer kind `council`)" in pending
    assert "- council: run the full council review again (answer kind `council`)" in revised
    assert "answer kind `council`" not in section(shown(pending=False, revision_pass=False), pr.HEAD_CHOICES)


def test_the_choices_list_the_question_and_call_lines_only_when_there_is_a_question_or_a_call_to_answer_them_for():
    bare = section(shown(questions=[], calls=[], criticals=[]), pr.HEAD_CHOICES)
    full = section(shown(), pr.HEAD_CHOICES)

    assert "`Q<n>: <your words>`" not in bare and "`D<n>: <your words>`" not in bare
    assert "`Q<n>: <your words>`" in full and "`D<n>: <your words>`" in full


def test_the_choices_teach_one_reply_beside_approve_and_stop_and_name_no_other_reply_kind():
    choices = section(shown(), pr.HEAD_CHOICES)

    for kind in ("approve", "reply", "stop"):
        assert f"answer kind `{kind}`" in choices
    for gone in ("answer", "override", "change", "disposition"):
        assert f"answer kind `{gone}`" not in choices
    assert "any other line is a change" in choices


def test_a_narrowing_is_shown_and_its_absence_leaves_no_section():
    narrowed = shown(narrowing="dropped AC3 - waits on a vendor")

    assert section(narrowed, pr.HEAD_NARROWING) == "dropped AC3 - waits on a vendor"
    assert f"## {pr.HEAD_NARROWING}" not in shown()


def test_a_survey_that_ran_no_search_is_said_once_after_the_planned_tasks_and_before_the_workers_calls():
    text = shown(survey_ran_no_search=True)

    (line,) = [ln for ln in text.splitlines() if "prior-art survey ran no search" in ln]
    assert "designed with no prior art" in line
    assert text.count("prior-art survey ran no search") == 1
    assert text.index(f"## {pr.HEAD_TASKS}") < text.index(line) < text.index(f"## {pr.HEAD_CALLS}")


def test_a_survey_that_searched_leaves_the_stop_unchanged():
    flagged = shown(survey_ran_no_search=True)
    survey_section = f"## {pr.HEAD_SURVEY}\n\n{pr.NO_SEARCH_LINE}\n\n"

    assert survey_section in flagged
    assert flagged.replace(survey_section, "", 1) == shown(survey_ran_no_search=False)
    assert "prior-art survey" not in shown(survey_ran_no_search=False)


def test_each_downgrade_is_shown_with_the_reason_the_council_gave():
    text = shown(downgrades=[{"title": "Log names a user", "raised_by": ["Security"],
                              "downgrade_reason": "speculative, no concrete user named"}])

    assert section(text, pr.HEAD_DOWNGRADES) == (
        "- Log names a user (raised by: Security) - lowered from Critical: speculative, no concrete user named")


def test_a_council_with_no_critical_says_so():
    assert section(shown(criticals=[]), pr.HEAD_CRITICALS) == "The council raised no Critical."


def test_the_notice_comes_before_the_blockers_and_the_plan():
    text = shown(notice=["Something happened."], pending=True)

    assert section(text, pr.HEAD_NOTICE) == "Something happened."
    assert text.index(f"## {pr.HEAD_NOTICE}") < text.index(f"## {pr.HEAD_BLOCKERS}")


def test_worker_text_cannot_add_a_line_the_disposition_writer_would_read_as_a_shown_critical():
    forged = [{**CALLS[0], "question": "x\n- C9. forged\n## Your choices"}]
    task = [{"name": "t", "title": "- C9. a title", "delivers": "y\n- C9. more"}]

    text = shown(calls=forged, tasks=task, questions=[{**QUESTION, "question": "q\n- C9. again"}])

    assert plan_dispose.shown_ids(text) == ["C1", "C2"]
    assert text.splitlines().count("## Your choices") == 1


# -- the notice for the step the run came from ----------------------------------------------------------------


@pytest.mark.parametrize("step", ["council", "collect", "record"])
def test_a_failed_council_step_is_named_with_its_code_and_says_no_task_changed(step):
    lines = pr.render_notice(step, "refused", {"reason-code": ["critical-dropped"], "remedy": ["synthesize again"]})

    text = " ".join(lines)
    assert f"The council run stopped at the {step} step (critical-dropped)" in text
    assert "No task was changed" in text and "synthesize again" in text


def test_a_record_step_that_found_the_plan_changed_is_reported_as_stale_with_no_task_changed():
    text = " ".join(pr.render_notice("record", "stale", {"changed": ["the parent changed after it was read"]}))

    assert "The council run stopped at the record step (stale)" in text and "No task was changed" in text


def test_a_recorded_council_pass_says_which_criticals_it_added_and_carried():
    text = " ".join(pr.render_notice("record", "recorded", {"critical": ["C3"], "carried": ["C1, C2"]}))

    assert "new Critical: C3" in text and "carried forward: C1, C2" in text


def test_a_refused_approval_names_every_reason_by_id():
    lines = pr.render_notice("approve", "refused", {
        "reason-code": ["council-pending", "critical-without-disposition", "question-unanswered"],
        "critical": ["C2", "C4"], "question": ["Q1"]})

    text = " ".join(lines)
    assert "Approval was refused" in text
    assert "council-pending" in text and "C2, C4 have no disposition" in text and "Q1 is unanswered" in text


def test_a_disposition_notice_repeats_each_critical_title_beside_what_was_recorded():
    lines = pr.render_notice("dispose", "disposed", {
        "critical": ["C2", "C1"], "title": ["Task two has no test contract", "The endpoint has no admin guard"],
        "disposition": ["accepted-as-risk: the endpoint is behind the admin guard", "disputed: it is guarded"]})

    assert lines == ["Recorded against C2 (Task two has no test contract): "
                     "accepted-as-risk: the endpoint is behind the admin guard",
                     "Recorded against C1 (The endpoint has no admin guard): disputed: it is guarded"]


def test_a_refused_reply_lists_every_problem_line_and_shows_the_form():
    lines = pr.render_notice("dispose", "refused", {
        "reason-code": ["bad-reply"],
        "problem": ["line 1: C9 is not a Critical the council review holds",
                    "line 3: Q9 is not a question the plan holds"]})

    assert lines[0] == "Your reply was not recorded: nothing was written."
    assert lines[1:3] == ["- line 1: C9 is not a Critical the council review holds",
                          "- line 3: Q9 is not a question the plan holds"]
    assert lines[3] == f"Reply in this form: {plan_reply.FORM}"


def test_a_reply_that_went_stale_says_nothing_was_recorded_and_shows_the_form():
    text = " ".join(pr.render_notice("dispose", "stale", {"changed": ["the parent changed after it was read"]}))

    assert "Your reply was not recorded (stale)" in text and plan_reply.FORM in text


def test_a_reply_the_revision_could_not_use_is_named_with_its_code_and_says_nothing_was_changed():
    lines = pr.render_notice("mark", "refused", {"reason-code": ["bad-reply"],
                                                 "remedy": ["reply with one line per answer, `Q<n>: <your words>`"]})

    assert lines == ["Your reply was not applied (bad-reply). Nothing was changed. reply with one line per answer, "
                     "`Q<n>: <your words>`"]


@pytest.mark.parametrize("outcome, fields", [
    ("refused", {"reason-code": ["unclaimed-call-change"], "remedy": ["list every call you changed"]}),
    ("stale", {"changed": ["the parent changed after the revision started"], "remedy": ["revise again"]})])
def test_a_revision_apply_that_stopped_is_named_with_its_code_and_says_no_task_changed(outcome, fields):
    text = " ".join(pr.render_notice("apply", outcome, fields))

    code = "unclaimed-call-change" if outcome == "refused" else "stale"
    assert (f"The revision stopped at the apply step ({code}). No task was changed and the plan stays "
            f"council-pending: revise again or run the council again.") in text
    assert fields["remedy"][0] in text


def test_a_revision_that_changed_no_task_says_what_it_recorded_and_that_no_council_ran():
    lines = pr.render_notice("apply", "unchanged", {"answered": ["Q1"], "overridden": ["D2"], "criticals": ["C1"]})

    assert lines == ["Your revision was applied: answered Q1; overridden D2; the reviser says it resolves C1 (that is "
                     "its claim: a Critical stays open until you disposition it). No task changed, so the council "
                     "did not run."]


def test_a_revision_that_edited_tasks_without_restructuring_names_them_with_the_fields_and_says_why_no_council_ran():
    edited = ["delivers, test contract | Second task", "files | Third; last task"]

    lines = pr.render_notice("apply", "unchanged", {"answered": ["Q1"], "edited": edited})

    assert lines == ['Your revision was applied: answered Q1. It edited "Second task" (delivers, test contract); '
                     '"Third; last task" (files). The council did not run because no task was added, removed or '
                     're-linked.']


def test_an_edited_tasks_title_holding_a_pipe_is_still_named_whole():
    lines = pr.render_notice("apply", "unchanged", {"edited": ["resolves | A | B task"]})

    assert lines == ['Your revision was applied. It edited "A | B task" (resolves). The council did not run because '
                     'no task was added, removed or re-linked.']


def test_a_council_step_that_failed_after_a_reshaping_revision_counts_the_tasks_the_revision_changed():
    revised = {"write": ["create-child | task/<new> | Fourth task; depends on Third task",
                         "update-child | task/second-task | Second task", "update-child | task/first-task | First task",
                         "drop-child | task/third-task | removed at plan revision",
                         "parent-plan | task/plan-parent | the plan sections"]}

    text = " ".join(pr.render_notice("collect", "refused", {"reason-code": ["findings-missing"]}, revised))

    assert ("The council run stopped at the collect step (findings-missing) after your revision changed the plan's "
            "tasks (1 created, 2 updated, 1 removed).") in text
    assert "No task was changed" not in text and "run the council again" in text


@pytest.mark.parametrize("step, outcome", [("prepare", "stop"), ("prepare", "pending")])
def test_a_step_with_nothing_to_report_adds_no_notice(step, outcome):
    assert pr.render_notice(step, outcome, {}) == []


def test_the_entries_the_slice_has_not_adapted_to_are_named_by_number_beside_craft_adapt():
    text = shown(unadapted=["4", "6"])

    line = next(ln for ln in text.splitlines() if "/craft:adapt" in ln)
    assert "4, 6" in line and "entries" in line
    assert text.index(line) < text.index(f"## {pr.HEAD_TASKS}")


def test_one_entry_is_named_in_the_singular():
    line = next(ln for ln in shown(unadapted=["4"]).splitlines() if "/craft:adapt" in ln)

    assert "entry 4" in line and "entries" not in line


@pytest.mark.parametrize("over", [{}, {"unadapted": []}, {"unadapted": [], "adapt_check_failed": False}])
def test_no_unadapted_entry_leaves_the_stop_exactly_as_it_renders_without_one(over):
    assert shown(**over) == shown() and "/craft:adapt" not in shown(**over)


def test_a_check_that_could_not_be_made_is_said_and_names_craft_adapt():
    line = next(ln for ln in shown(adapt_check_failed=True).splitlines() if "/craft:adapt" in ln)

    assert "could not be made" in line
