"""plan_render.py: the message at the plan stop. `render_stop` and `render_notice` are pure; each test feeds one what
it shows and reads what the operator would read. Gathering the same facts from the records is run through the engine
in test_plan_steps.py.
"""

from __future__ import annotations

import json
import shlex
import sys
from pathlib import Path

import pytest
from test_plan_steps import (  # noqa: F401  (hermetic, hermetic_git_env, lore and plan_world are fixtures)
    PARENT, TITLE, answer_the_question, attempt_dir, disposition_of, hermetic, hermetic_git_env, lore, open_plan_run,
    plan_world, published_world, recommender_returns, reply, seed_written_plan, shown_stop, stop_world)
from test_stop_page import LINK, Runner, Tree, fake_run

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import plan_dispose  # noqa: E402
import plan_reply  # noqa: E402
import plan_render as pr  # noqa: E402
import stop_page  # noqa: E402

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


def facts(**over):
    base = dict(parent="plan-parent", title="Plan the notes", tasks=TASKS, calls=CALLS, questions=[QUESTION],
                criticals=[DISPOSED, OPEN], downgrades=[], narrowing=None, pending=False, notice=[],
                revision_pass=False)
    base.update(over)
    return base


def shown(**over):
    return pr.render_stop(**facts(**over))


def page(**over):
    return pr.page_model(**facts(**over))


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
        "- C2. Task two has no test contract (raised by: Builder, Reliability) - disposition: none yet",
        "  no recommendation available"]
    assert text.splitlines()[:5] == ["# Plan stop: Plan the notes", "", "Parent: task/plan-parent", "",
                                     f"## {pr.HEAD_MOVE}"]
    question = section(text, pr.HEAD_QUESTIONS).splitlines()
    assert question[0] == "- Q1. Which store holds notes? (unanswered)"
    assert "  - option: sqlite (cost: one file to back up)" in question
    assert "  - option: postgres (cost: a server to run)" in question
    assert question[-1] == "  - recommended: sqlite"


def kinds_of(model):
    return [(type(sec).__name__, sec.heading) for sec in model.sections]


def test_the_page_holds_each_task_call_critical_by_disposition_and_question_with_its_options_and_costs():
    model = page(critical_lines={"C2": "C2 fix: add a test contract"})

    assert model.title == "Plan stop: Plan the notes"
    assert kinds_of(model) == [("TasksSection", pr.HEAD_TASKS), ("CallsSection", pr.HEAD_CALLS),
                               ("CriticalSection", pr.HEAD_CRITICALS), ("QuestionsSection", pr.HEAD_QUESTIONS)]
    tasks, calls, criticals, questions = model.sections
    assert tasks.tasks == (stop_page.PlannedTask("First task", "a note can be saved."),
                           stop_page.PlannedTask("Second task", "a note can be shared by link."))
    assert calls.calls == (stop_page.WorkerCall(
        "D1. Where does sync live? - the worker chose: in the client", "it keeps the server stateless"),)
    assert criticals.criticals == (
        stop_page.Critical("C2. Task two has no test contract (raised by: Builder, Reliability) - recommendation, "
                           f"{pr.WORKER_LABEL}: fix - add a test contract", "open"),
        stop_page.Critical("C1. The endpoint has no admin guard (raised by: Security) - accepted-as-risk: it is "
                           "behind the VPN", "accepted-as-risk"))
    assert questions.questions == (stop_page.ParkedQuestion(
        "Q1. Which store holds notes? (unanswered) - recommended: sqlite",
        (stop_page.Option("sqlite", "one file to back up"), stop_page.Option("postgres", "a server to run"))),)


@pytest.mark.parametrize("disposition, group", [
    (None, "open"),
    ("accepted-as-risk: it is fine", "accepted-as-risk"),
    ("accepted-as-risk: accepted", "accepted-as-risk"),
    ("disputed: the guard exists", "disputed"), ("fix requested: add the guard", "fix requested")])
def test_a_critical_is_grouped_under_the_kind_of_disposition_it_holds(disposition, group):
    critical = {"id": "C3", "title": "A gap", "raised_by": ["Builder"], "disposition": disposition}

    (section,) = [s for s in page(criticals=[critical]).sections if isinstance(s, stop_page.CriticalSection)]

    assert [c.disposition for c in section.criticals] == [group]


def test_criticals_are_ordered_open_first_then_accepted_disputed_and_fix_requested():
    held = [{"id": f"C{n}", "title": f"T{n}", "raised_by": ["B"], "disposition": d}
            for n, d in enumerate(["fix requested: x", "disputed: x", "accepted-as-risk: x", None], 1)]

    (section,) = [s for s in page(criticals=held).sections if isinstance(s, stop_page.CriticalSection)]

    assert [c.disposition for c in section.criticals] == ["open", "accepted-as-risk", "disputed", "fix requested"]


@pytest.mark.parametrize("over, gone", [
    ({"criticals": []}, pr.HEAD_CRITICALS), ({"questions": []}, pr.HEAD_QUESTIONS), ({"calls": []}, pr.HEAD_CALLS),
    ({"tasks": []}, pr.HEAD_TASKS)], ids=["no-council", "no-questions", "no-calls", "no-tasks"])
def test_a_kind_the_facts_do_not_carry_leaves_no_section_and_the_others_stay(over, gone):
    assert [h for _, h in kinds_of(page(**over))] == [
        h for h in (pr.HEAD_TASKS, pr.HEAD_CALLS, pr.HEAD_CRITICALS, pr.HEAD_QUESTIONS) if h != gone]


@pytest.mark.parametrize("over, heading, kind", [
    ({"narrowing": "Only the notes service."}, pr.HEAD_NARROWING, "NoteSection"),
    ({"survey_ran_no_search": True}, pr.HEAD_SURVEY, "NoteSection"),
    ({"downgrades": [{"title": "Naming", "raised_by": ["Builder"], "downgrade_reason": "cosmetic"}]},
     pr.HEAD_DOWNGRADES, "CriticalSection"),
    ({"given_back": [{"entry": "F1", "reason": "belongs to the spec"}]}, pr.HEAD_GIVEN_BACK, "NoteSection"),
    ({"notice": ["Your reply was not applied (x)."]}, pr.HEAD_NOTICE, "NoteSection")],
    ids=["narrowing", "survey", "lowered", "given-back", "notice"])
def test_the_narrowing_survey_note_lowered_findings_and_what_just_happened_are_each_their_own_section(
    over, heading, kind
):
    assert (kind, heading) in kinds_of(page(**over)) and (kind, heading) not in kinds_of(page())


def test_a_lowered_finding_is_shown_with_who_raised_it_and_the_councils_reason():
    lowered = {"title": "Naming", "raised_by": ["Builder", "Reliability"], "downgrade_reason": "cosmetic"}

    (section,) = [s for s in page(downgrades=[lowered]).sections if s.heading == pr.HEAD_DOWNGRADES]

    assert [c.text for c in section.criticals] == [
        "Naming (raised by: Builder, Reliability) - lowered from Critical: cosmetic"]


def test_a_pending_plan_adds_the_council_blocker_to_the_decision_and_changes_no_section():
    assert kinds_of(page(pending=True)) == kinds_of(page())
    assert any("council-pending" in i for i in page(pending=True).decision.items)
    assert not any("council-pending" in i for i in page().decision.items)


def test_the_page_opens_with_the_decision_block_before_every_detail(tmp_path):
    stop_page.to_html(page(narrowing="Only notes."), tmp_path / "site")

    tree = Tree((tmp_path / "site" / "index.html").read_text(encoding="utf-8"))

    (main,) = [e for e in tree.elements if e["tag"] == "main"]
    landmarks = [e for e in tree.elements if e["tag"] == "section" and main in e["ancestors"]]
    assert "decision" in landmarks[0]["attrs"]["class"].split()
    assert all("detail" in e["attrs"]["class"].split() for e in landmarks[1:]) and len(landmarks) > 4


def delivered(tmp_path, **over):
    """The message the stop prints when its page published: the decision, the choices and the link."""
    script = tmp_path / "publish_site.py"
    script.write_text("")
    model = page(**over)
    return stop_page.deliver(model, shown(**over), fake_run(tmp_path), ["plan_render.py", "--full"],
                             runner=Runner(LINK + "\n"), publisher=script, temp_root=tmp_path)


REC = "C2 fix: add a test contract"


def test_the_decision_only_message_holds_the_move_each_blocker_each_open_critical_and_each_open_question(tmp_path):
    move = {"kind": "revise", "reason": "Tighten the plan.", "reply": "tighten the second task"}

    lines = delivered(tmp_path, move=move, critical_lines={"C2": REC}, pending=True).splitlines()

    assert lines[0] == "Plan stop: Plan the notes" and "Parent: task/plan-parent" in lines
    assert any(pr.HEAD_MOVE in ln and "revise" in ln and "Tighten the plan." in ln for ln in lines)
    assert "    tighten the second task" in lines
    assert any("council-pending" in ln for ln in lines)
    assert "- C2 has no disposition: Task two has no test contract" in lines
    assert "- Q1 is unanswered: Which store holds notes?" in lines
    at = lines.index("- C2. Task two has no test contract (raised by: Builder, Reliability) - disposition: none yet")
    assert lines[at + 1] == f"  Recommendation, {pr.WORKER_LABEL}: fix - add a test contract"
    assert lines[at + 2].strip() == REC
    q = lines.index("- Q1. Which store holds notes? (unanswered)")
    assert lines[q + 1:q + 4] == ["  - option: sqlite (cost: one file to back up)",
                                  "  - option: postgres (cost: a server to run)", "  - recommended: sqlite"]
    assert LINK in lines and lines[-1].startswith(stop_page.FALLBACK_LEAD)


def test_the_decision_only_message_with_no_recommendation_says_why_and_marks_the_open_critical(tmp_path):
    lines = delivered(tmp_path, unavailable="the recommender did not run for this stop").splitlines()

    assert any("No recommendation is available: the recommender did not run for this stop." in ln for ln in lines)
    at = lines.index("- C2. Task two has no test contract (raised by: Builder, Reliability) - disposition: none yet")
    assert lines[at + 1] == "  no recommendation available"


def test_the_decision_only_message_leaves_out_every_task_call_answered_question_disposed_critical_and_lowered_finding(
    tmp_path
):
    answered = {**QUESTION, "id": "Q2", "question": "Which queue?", "answer": "none"}
    lowered = {"title": "Naming nit", "raised_by": ["Builder"], "downgrade_reason": "cosmetic"}

    text = delivered(tmp_path, questions=[QUESTION, answered], downgrades=[lowered], narrowing="Only notes.")

    for gone in ("First task", "a note can be saved", "Where does sync live", "keeps the server stateless",
                 "Which queue?", "Q2", "The endpoint has no admin guard", "C1", "Naming nit", "Only notes."):
        assert gone not in text, gone


def test_the_decision_only_message_keeps_what_just_happened_but_not_the_confirmation_of_a_recorded_disposition(
    tmp_path
):
    refused = pr.render_notice("dispose", "refused", {"problem": ["line 1: C2 is not shown by the stop you answered"]})
    recorded = pr.render_notice("dispose", "disposed", {"critical": ["C1"], "title": ["The endpoint has no admin "
                                "guard"], "disposition": ["accepted-as-risk: it is behind the VPN"]})

    text = delivered(tmp_path, notice=[*refused, *recorded])

    assert "- line 1: C2 is not shown by the stop you answered" in text.splitlines()
    assert "Recorded against" not in text and "behind the VPN" not in text
    assert any("Recorded against C1" in sec.text for sec in page(notice=recorded).sections
               if isinstance(sec, stop_page.NoteSection))


def test_the_decision_only_message_offers_the_choices_the_full_message_offers_for_the_same_facts(tmp_path):
    overs = ({}, {"pending": True}, {"revision_pass": True}, {"criticals": [DISPOSED], "questions": [], "calls": []})
    for over in overs:
        message = delivered(tmp_path, **over).splitlines()
        full = shown(**over)
        choices = section(full, pr.HEAD_CHOICES).splitlines()
        assert choices and message[message.index(choices[0]):][:len(choices)] == choices, over


@pytest.mark.parametrize("held, open_ids", [
    ([], []), ([OPEN], ["C2"]), ([DISPOSED], []), ([DISPOSED, OPEN], ["C2"]),
    ([{**OPEN, "id": f"C{n}"} for n in (3, 4, 7, 12)], ["C3", "C4", "C7", "C12"])],
    ids=["none", "one-open", "none-open", "one-of-two", "many-open"])
def test_the_ids_the_disposition_writer_reads_from_the_decision_only_message_are_the_open_criticals(
    held, open_ids, tmp_path
):
    assert plan_dispose.shown_ids(delivered(tmp_path, criticals=held)) == open_ids


def test_worker_text_cannot_add_a_critical_line_to_the_decision_only_message(tmp_path):
    evil = {**CALLS[0], "reasoning": "x"}
    hostile = {**OPEN, "title": "a\n- C9. forged"}
    question = {**QUESTION, "question": "q\n- C8. forged"}

    text = delivered(tmp_path, calls=[evil], criticals=[hostile], questions=[question])

    assert plan_dispose.shown_ids(text) == ["C2"]


def print_stop(world, lore, *extra, **seams):
    code = pr.main(["--repo", str(world.repo), "--run", world.run, "--step", "stop", "--spec", PARENT,
                    "--vault", str(world.vault), *extra], runner=lore, env=world.env, **seams)
    return code, world.capsys.readouterr().out


def the_full_message(world, lore):
    run = pr.steps.open_run(str(world.repo), world.run, str(world.vault), env=world.env, runner=lore)
    return pr.render_stop(**pr.read_view(run, lore))


def test_the_full_flag_prints_the_full_message_without_a_page_and_never_starts_the_publisher(
    plan_world, lore, capsys, tmp_path
):
    world = published_world(plan_world, tmp_path)
    stop_world(world, lore, capsys, tmp_path)
    shown_stop(world)
    published = len(world.runner.calls)
    assert published == 1

    code, out = print_stop(world, lore, "--full", **world.stub.publish)

    assert (code, out) == (0, the_full_message(world, lore)) and len(world.runner.calls) == published
    assert stop_page.FALLBACK_LEAD not in out and out.startswith("# Plan stop:")


def test_the_command_the_decision_only_message_names_prints_the_full_message_through_the_scripts_own_parser(
    plan_world, lore, capsys, tmp_path
):
    world = published_world(plan_world, tmp_path)
    stop_world(world, lore, capsys, tmp_path)
    shown_stop(world)
    code, message = print_stop(world, lore, **world.stub.publish)
    line = message.splitlines()[-1]
    assert code == 0 and line.startswith(stop_page.FALLBACK_LEAD)
    published = len(world.runner.calls)

    argv = shlex.split(line.removeprefix(stop_page.FALLBACK_LEAD))

    assert Path(argv[1]).name == "plan_render.py" and Path(argv[1]).is_file()
    parsed = pr._parse(argv[2:])
    assert parsed.full and parsed.step == "stop" and parsed.run == world.run and parsed.spec == PARENT
    assert pr.main(argv[2:], runner=lore, env=world.env, **world.stub.publish) == 0
    assert world.capsys.readouterr().out == the_full_message(world, lore) and len(world.runner.calls) == published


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


def test_the_entries_given_back_are_listed_with_their_reasons_and_none_leaves_no_section():
    text = shown(given_back=[{"entry": "F2", "reason": "the vendor API is not ready"},
                             {"entry": "F3", "reason": "it belongs to the next slice"}])

    assert section(text, pr.HEAD_GIVEN_BACK).splitlines()[-2:] == [
        "- F2: the vendor API is not ready", "- F3: it belongs to the next slice"]
    assert f"## {pr.HEAD_GIVEN_BACK}" not in shown()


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
# -- the worker's recommendation on the stop, read from the run's stored recommend attempt -------------------------

LABEL = pr.WORKER_LABEL
NOT_AVAILABLE = "No recommendation is available: "
NONE_FOR_CRITICAL = "  no recommendation available"


def rec_doc(fingerprint, **over):
    """A recommendation of the revise move unless `kind` is given, in which case the reply is none unless given."""
    reply = "tighten the second task" if "kind" not in over else None
    return {"fingerprint": fingerprint, "kind": "revise", "reason": "Tighten the plan.", "reply": reply,
            "criticals": [], **over}


def brief_fingerprint(action):
    return json.loads((Path(action["inputs"]["run_dir"]) / "recommend-inputs.json").read_text())["fingerprint"]


def stop_with(world, lore, capsys, tmp_path, make, *, settle=(), **stop):
    """The stop's message after the recommend worker wrote `make(the brief's fingerprint)` (any JSON value)."""
    stop_world(world, lore, capsys, tmp_path, **stop)
    for ident in settle:
        disposition_of(lore, ident, "resolved")
    action = world.next().json
    assert (action["action"], action["step"]) == ("worker", "recommend"), action
    recommender_returns(world, action, make(brief_fingerprint(action)))
    return shown_stop(world)[1]


def heads(text):
    return [ln for ln in text.splitlines() if ln.startswith("## ")]


def has_all_choices(text):
    choices = section(text, pr.HEAD_CHOICES)
    return all(f"answer kind `{kind}`" in choices for kind in ("approve", "reply", "stop"))


@pytest.mark.parametrize("kind, reply_line, settle, stop, expects", [
    ("approve", None, ("C1", "C2"), {}, None),
    ("council", None, (), {"pending": True}, None),
    ("revise", "tighten the second task", (), {}, ("changes", "tighten the second task")),
    ("answer", "Q1: no paging", (), {"answered": False}, ("answers", "Q1")),
    ("override", "D1: keep it in the database", (), {}, ("overrides", "D1"))],
    ids=["approve", "council", "revise", "answer", "override"])
def test_the_recommended_move_opens_the_stop_with_its_kind_its_reason_and_its_reply_on_a_line_of_its_own(
    kind, reply_line, settle, stop, expects, plan_world, lore, capsys, tmp_path
):
    text = stop_with(plan_world, lore, capsys, tmp_path, lambda fp: rec_doc(
        fp, kind=kind, reply=reply_line, reason="It is the next thing to do."), settle=settle, **stop)

    assert heads(text)[0] == f"## {pr.HEAD_MOVE}" and LABEL in heads(text)[0]
    lines = section(text, pr.HEAD_MOVE).splitlines()
    assert f"Kind: {kind}" in lines and "Reason: It is the next thing to do." in lines
    own = [ln for ln in lines if ln.startswith("    ")]
    if expects is None:
        assert own == [] and f"answer kind `{kind}`" in section(text, pr.HEAD_MOVE)
        return
    assert own == [f"    {reply_line}"]
    assert [ln for ln in lines if reply_line in ln] == own and "It is the next thing" not in own[0]
    parsed = plan_reply.parse(own[0])
    assert parsed.problems == [] and list(getattr(parsed, expects[0])) == [expects[1]]


@pytest.mark.parametrize("verb", ["accept", "dispute", "fix"])
def test_an_open_critical_shows_the_workers_recommendation_and_its_reply_line_and_a_settled_one_shows_none(
    verb, plan_world, lore, capsys, tmp_path
):
    words = "the endpoint sits behind the VPN"
    text = stop_with(plan_world, lore, capsys, tmp_path, lambda fp: rec_doc(
        fp, criticals=["C1 dispute: wrongly settled", f"C2 {verb}: {words}"]), settle=("C1",))

    lines = section(text, pr.HEAD_CRITICALS).splitlines()
    assert lines[0].startswith("- C1.") and lines[1].startswith("- C2.") and "wrongly settled" not in text
    label_line, reply_line = lines[2], lines[3]
    assert label_line == f"  Recommendation, {LABEL}: {verb} - {words}" and len(lines) == 4
    assert reply_line.startswith("      ") and LABEL not in reply_line
    parsed = plan_reply.parse(reply_line).criticals
    assert [(c.id, c.verb) for c in parsed] == [("C2", verb)]
    assert plan_dispose.shown_ids(text) == ["C1", "C2"]


def test_the_label_sits_on_the_workers_lines_and_never_on_a_critical_line(plan_world, lore, capsys, tmp_path):
    text = stop_with(plan_world, lore, capsys, tmp_path, lambda fp: rec_doc(fp, criticals=["C2 accept: fine"]))

    labelled = [ln for ln in text.splitlines() if LABEL in ln]
    assert labelled == [f"## {pr.HEAD_MOVE}", f"  Recommendation, {LABEL}: accept - fine"]
    assert not any(LABEL in ln for ln in text.splitlines() if ln.startswith("- C"))


def test_a_valid_recommendation_with_a_line_for_one_open_critical_marks_the_other_as_having_none(
    plan_world, lore, capsys, tmp_path
):
    text = stop_with(plan_world, lore, capsys, tmp_path, lambda fp: rec_doc(fp, criticals=["C1 fix: reorder them"]))

    lines = section(text, pr.HEAD_CRITICALS).splitlines()
    assert [ln[:6] for ln in lines if ln.startswith("- C")] == ["- C1. ", "- C2. "]
    assert lines[0].endswith("(raised by: Builder) - disposition: none yet")
    assert lines[1] == f"  Recommendation, {LABEL}: fix - reorder them" and lines[2].strip() == "C1 fix: reorder them"
    assert lines[3].startswith("- C2.") and lines[4:] == [NONE_FOR_CRITICAL]


def reach_the_stop(world, lore, capsys, tmp_path, mode):
    if mode == "stale":
        return stop_with(world, lore, capsys, tmp_path, lambda fp: rec_doc(
            "0" * 64, criticals=["C1 accept: fine"]))
    if mode == "invalid-move":
        return stop_with(world, lore, capsys, tmp_path, lambda fp: rec_doc(
            fp, kind="answer", reply="Q9: nothing to answer", criticals=["C1 accept: fine"]))
    if mode == "wrong-shape":
        return stop_with(world, lore, capsys, tmp_path, lambda fp: {"nonsense": 1})
    stop_world(world, lore, capsys, tmp_path)
    if mode == "no-brief":
        (world.run_root() / "recommend-inputs.json").mkdir()
    else:
        assert world.next().json["step"] == "recommend"
        world.returned("w-rec1")
        assert world.next().json["step"] == "recommend"
        world.returned("w-rec2")
    return shown_stop(world)[1]


@pytest.mark.parametrize("mode, said", [
    ("stale", "the plan changed after the recommendation was made (stale)"),
    ("invalid-move", "the reply is not an answer to an unanswered question (answer-target)"),
    ("wrong-shape", "the recommendation lacks fingerprint, kind, reason, reply, criticals (missing-key)"),
    ("no-brief", "the recommender did not run for this stop"),
    ("failed-twice", "the recommend worker did not finish")])
def test_a_stop_with_no_usable_recommendation_says_why_keeps_every_choice_and_marks_each_open_critical(
    mode, said, plan_world, lore, capsys, tmp_path
):
    text = reach_the_stop(plan_world, lore, capsys, tmp_path, mode)

    assert section(text, pr.HEAD_MOVE).splitlines()[0] == f"{NOT_AVAILABLE}{said}."
    assert has_all_choices(text) and "Your choices" in section(text, pr.HEAD_MOVE)
    criticals = section(text, pr.HEAD_CRITICALS).splitlines()
    assert [ln[:5] for ln in criticals] == ["- C1.", NONE_FOR_CRITICAL[:5], "- C2.", NONE_FOR_CRITICAL[:5]]
    assert criticals[1] == criticals[3] == NONE_FOR_CRITICAL and LABEL not in "\n".join(criticals)
    assert Path(plan_world.run_root()).is_dir() and "Kind:" not in text


@pytest.mark.parametrize("denial, said", [
    ("role=plan-recommender tool=Read rule=vault-read", "the recommend worker did not finish, and a read was denied"),
    ("role=plan-recommender tool=Write rule=write-outside-attempt",
     "the recommend worker did not finish, and a Write call was denied"),
    ("role=plan-designer tool=Read rule=vault-read", "the recommend worker did not finish"),
    ("role=plan-recommender tool=Read rule=vault-read log-only", "the recommend worker did not finish"),
    (None, "the recommend worker did not finish")],
    ids=["read", "write", "other-role", "log-only", "none"])
def test_a_recommender_that_never_finished_says_a_denied_call_when_the_guard_denied_one(
    denial, said, plan_world, lore, capsys, tmp_path
):
    stop_world(plan_world, lore, capsys, tmp_path)
    assert plan_world.next().json["step"] == "recommend"
    if denial:
        (plan_world.run_root() / "worker-denials.log").write_text(f"2026-12-06T10:00:00Z {denial}\n")
    plan_world.returned("w-rec1")
    assert plan_world.next().json["step"] == "recommend"
    plan_world.returned("w-rec2")

    text = shown_stop(plan_world)[1]

    assert section(text, pr.HEAD_MOVE).splitlines()[0] == f"{NOT_AVAILABLE}{said}."


def test_a_refused_move_shows_no_worker_critical_line_and_says_none_is_available_under_every_open_critical(
    plan_world, lore, capsys, tmp_path
):
    text = stop_with(plan_world, lore, capsys, tmp_path, lambda fp: rec_doc(
        fp, kind="approve", criticals=["C1 accept: fine"]))

    move = section(text, pr.HEAD_MOVE).splitlines()[0]
    assert move == f"{NOT_AVAILABLE}a Critical has no disposition (approve-blocked-critical)." and "Kind:" not in text
    criticals = section(text, pr.HEAD_CRITICALS).splitlines()
    assert [ln[:5] for ln in criticals] == ["- C1.", NONE_FOR_CRITICAL[:5], "- C2.", NONE_FOR_CRITICAL[:5]]
    assert criticals[1] == criticals[3] == NONE_FOR_CRITICAL and LABEL not in "\n".join(criticals)


def test_a_council_run_is_not_recommended_for_a_plan_that_is_not_council_pending(plan_world, lore, capsys, tmp_path):
    text = stop_with(plan_world, lore, capsys, tmp_path, lambda fp: rec_doc(fp, kind="council"))

    assert section(text, pr.HEAD_MOVE).splitlines()[0] == (
        f"{NOT_AVAILABLE}the plan is not council-pending, so the stop offers no council run (council-not-pending).")
    assert "Kind:" not in text


def test_a_council_run_is_recommended_when_the_stop_offers_it_after_a_revision_scope_pass(
    plan_world, lore, capsys, tmp_path
):
    def make(fp):
        (plan_world.run_root() / "council-inputs.json").write_text('{"scope": "revision"}')
        return rec_doc(fp, kind="council", reason="Review it again.")

    text = stop_with(plan_world, lore, capsys, tmp_path, make)

    assert "answer kind `council`" in section(text, pr.HEAD_CHOICES)
    assert section(text, pr.HEAD_MOVE).splitlines()[:2] == ["Kind: council", "Reason: Review it again."]


def test_approve_is_not_recommended_for_a_plan_the_council_never_reviewed(plan_world, lore, capsys, tmp_path):
    seed_written_plan(lore, capsys, tmp_path, plan_world.repo)
    answer_the_question(lore)
    assert lore(["record", "update", f"task/{PARENT}", "--unset-label", "craft/plan-council-pending"]).returncode == 0
    open_plan_run(plan_world)
    action = plan_world.next().json
    recommender_returns(plan_world, action, rec_doc(brief_fingerprint(action), kind="approve", reason="All settled."))

    text = shown_stop(plan_world)[1]

    assert section(text, pr.HEAD_MOVE).splitlines()[0] == (
        f"{NOT_AVAILABLE}no council review is recorded for the plan (approve-blocked-unreviewed).")
    assert "Kind:" not in text and has_all_choices(text)


def test_a_new_stop_after_a_reply_shows_the_new_recommendation_after_the_move_and_before_the_notice(
    plan_world, lore, capsys, tmp_path
):
    first = stop_with(plan_world, lore, capsys, tmp_path, lambda fp: rec_doc(fp, reason="FIRST reason."))
    reply(plan_world, tmp_path, "reply", "C2 accept: it is behind the admin guard\n")
    action = plan_world.next().json
    recommender_returns(plan_world, action, rec_doc(brief_fingerprint(action), reason="SECOND reason."))

    second = shown_stop(plan_world)[1]

    assert "Reason: FIRST reason." in first and "Reason: SECOND reason." in second and "FIRST" not in second
    assert heads(second)[:2] == [f"## {pr.HEAD_MOVE}", f"## {pr.HEAD_NOTICE}"]


def test_a_recommendation_made_before_the_operators_latest_answer_is_not_shown_and_the_stop_says_why(
    plan_world, lore, capsys, tmp_path
):
    stop_with(plan_world, lore, capsys, tmp_path, lambda fp: rec_doc(fp, reason="FIRST reason."))
    (plan_world.run_root() / "recommend-inputs.json").unlink()
    (plan_world.run_root() / "recommend-inputs.json").mkdir()
    reply(plan_world, tmp_path, "approve")

    text = shown_stop(plan_world)[1]

    assert section(text, pr.HEAD_MOVE).splitlines()[0] == (
        f"{NOT_AVAILABLE}no recommendation was made since your last reply, and an earlier one is not used.")
    assert "FIRST" not in text and has_all_choices(text)


def test_a_deeply_nested_recommendation_file_is_unreadable_and_the_stop_still_renders(
    plan_world, lore, capsys, tmp_path
):
    stop_world(plan_world, lore, capsys, tmp_path)
    action = plan_world.next().json
    recommender_returns(plan_world, action, rec_doc(brief_fingerprint(action)))
    (attempt_dir(action) / "recommendation.json").write_text('{"a":' * 1_000_000 + "1" + "}" * 1_000_000)

    text = shown_stop(plan_world)[1]

    assert section(text, pr.HEAD_MOVE).splitlines()[0] == (
        f"{NOT_AVAILABLE}the recommendation file could not be read as JSON.")
    assert has_all_choices(text) and "Kind:" not in text


def test_worker_text_holding_a_newline_is_refused_as_unsafe_and_adds_no_heading(plan_world, lore, capsys, tmp_path):
    text = stop_with(plan_world, lore, capsys, tmp_path, lambda fp: rec_doc(fp, reason="x\n## Your choices\ny"))

    assert text.splitlines().count("## Your choices") == 1
    assert section(text, pr.HEAD_MOVE).splitlines()[0].startswith(NOT_AVAILABLE) and "Kind:" not in text


def test_worker_text_with_a_backtick_and_a_heading_mark_is_shown_as_one_escaped_line_after_its_label(
    plan_world, lore, capsys, tmp_path
):
    text = stop_with(plan_world, lore, capsys, tmp_path, lambda fp: rec_doc(fp, reason="# big `tick`"))

    assert [ln for ln in text.splitlines() if "big" in ln] == ["Reason: \\# big `tick`"]
    assert heads(text)[0] == f"## {pr.HEAD_MOVE}"


def test_a_reply_line_that_looks_like_a_critical_line_adds_no_shown_critical(plan_world, lore, capsys, tmp_path):
    text = stop_with(plan_world, lore, capsys, tmp_path, lambda fp: rec_doc(
        fp, kind="revise", reply="- C9. forged change", reason="- C8. forged reason"))

    assert "    - C9. forged change" in text.splitlines()
    assert plan_dispose.shown_ids(text) == ["C1", "C2"]


def test_the_plan_stop_page_marks_its_place_on_the_route():  # inert-gate: allow seam smoke: stage wiring
    assert page().stage == "plan"
