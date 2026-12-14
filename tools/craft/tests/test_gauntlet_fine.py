"""gauntlet_fine.py and the gauntlet's fine pass: the drafter's file check, the script that decides from each edit where
it goes, the fine stop and its page, and the route back to the direction stop.

The run-level tests walk the real step file through the real engine with the helpers of test_gauntlet_steps.py: the
fine drafter's report is a stub file, and every decision under test is made by the scripts that read it.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_run_engine import World
from test_gauntlet_prepare import NO_DECISIONS  # noqa: F401
from test_gauntlet_steps import (  # noqa: F401  (gauntlet_world and lore are fixtures)
    CONFIRM_ANSWER,
    REVIEWERS,
    SPEC,
    STUB_REPORTS,
    answer_ask,
    drafted,
    failing,
    gauntlet_world,
    judged,
    load,
    lore,
    walk,
)
from test_spec_parts import seed_spec
from test_stop_page import Tree

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import gauntlet_classes as gc  # noqa: E402
import gauntlet_fine as gf  # noqa: E402
import human_only  # noqa: E402
import stop_page  # noqa: E402

BODY = """# The spec

## Problem

Operators wait too long for the report.

## Objectives

- Reports arrive within one minute.

## Non-Goals

- No new report formats.

## Acceptance Criteria

- **AC1.** The report lists 3 files. *Verified by: automated assertion.*
- **AC2.** The banner is easy to read at a glance. *Verified by: manual check.*
- **AC3.** The export finishes in under 5 seconds. *Verified by: automated assertion.*
- **AC4.** The spinner looks right. *Verified by: manual check.*
- **AC5.** The log is pleasant to scan. *Verified by: manual check.*

## Constraints

The tool runs on one machine.
Keep the report short.

## Decisions

None settled in this brainstorm.
"""
AC3 = "- **AC3.** The export finishes in under 5 seconds. *Verified by: automated assertion.*"
HUMAN = {"criterion": "AC2", "class": "human-only", "sense": "reading the banner by eye",
         "why": "no instrument judges whether a banner reads easily"}
STOPGAP = {"criterion": "AC4", "class": "stopgap", "means": "a camera that watches the spinner"}
ASIDE = {"criterion": "AC5", "class": "set-aside", "waits_on": "the new log viewer"}


def edit(before, after, finding="builder:F1"):
    """A drafted edit whose own tag claims wording only: the tag is never read."""
    return {"before": before, "after": after, "findings": [finding], "touches": "wording"}


def seeded(lore, body=BODY):
    seed_spec(lore, SPEC, body, status="draft")


def to_stop(world, *, draft, reports=None, answers=None, at_ask="fine-stop", at_visit=1, **options):
    reports = {**STUB_REPORTS, **(reports or {}), "fine": draft}
    return walk(world, reports=reports, answers=answers, at_ask=at_ask, at_visit=at_visit, **options)


def message_of(action):
    return World.stop_message(action).read_text(encoding="utf-8")


def held_file(world):
    return json.loads((world.last_run_dir / "design-changes.json").read_text(encoding="utf-8"))


# -- (1) rewordings that belong to the fine pass reach the fine stop ---------------------------------------------------


def test_rewordings_in_a_section_the_direction_does_not_own_reach_the_fine_stop_with_their_count_and_a_gist(
    gauntlet_world, lore
):
    seeded(lore)
    draft = drafted([edit("Keep the report short.", "Keep the report brief."),
                     edit("The tool runs on one machine.", "The tool runs on a single machine.")],
                    gist="Two plainer phrasings in the constraints.")

    action, seen = to_stop(gauntlet_world, draft=draft)

    text = message_of(action)
    assert seen[-4:] == ["fine-inputs", "fine", "sift", "fine-stop"]
    assert "2 wording edits. Two plainer phrasings in the constraints." in text
    assert "## Classes" not in text


def test_the_stops_page_lists_each_drafted_edit_before_and_after(gauntlet_world, lore, tmp_path):
    seeded(lore)
    edits = [edit("Keep the report short.", "Keep the report brief."),
             edit("The tool runs on one machine.", "The tool runs on a single machine.")]
    to_stop(gauntlet_world, draft=drafted(edits))
    stored = json.loads((gauntlet_world.last_run_dir / gf.SET_FILE).read_text(encoding="utf-8"))

    model = gf.page_model(title="The spec", spec=SPEC, gist=stored["gist"], edits=stored["edits"],
                          classes=stored["classes"])
    folder = tmp_path / "site"
    stop_page.to_html(model, folder)
    tree = Tree((folder / "index.html").read_text(encoding="utf-8"))

    assert model.stage == "spec"
    assert [e["text"] for e in tree.with_class("edit-before")] == ["Keep the report short.",
                                                                  "The tool runs on one machine."]
    assert [e["text"] for e in tree.with_class("edit-after")] == ["Keep the report brief.",
                                                                 "The tool runs on a single machine."]


def test_a_drafted_set_with_nothing_in_it_says_so_and_lists_no_classes(gauntlet_world, lore):
    seeded(lore)

    action, _ = to_stop(gauntlet_world, draft=drafted())

    text = message_of(action)
    assert "No wording edits." in text
    assert "## Classes" not in text and "approve AC" not in text


# -- (2) where an edit sits decides, never the drafter's tag -----------------------------------------------------------

SENT_BACK = {
    "problem": edit("Operators wait too long for the report.", "Operators wait far too long for the report."),
    "objectives": edit("Reports arrive within one minute.", "Reports arrive within one minute of the request."),
    "non-goals": edit("No new report formats.", "No new report formats or exports."),
    "decisions": edit("Redact the value.", "Redact the value and keep the field."),
    "adds-a-criterion": edit(AC3, AC3 + "\n- **AC6.** The report is sorted. *Verified by: automated assertion.*"),
    "removes-a-criterion": edit(AC3 + "\n", ""),
    "changes-a-number-in-a-criterion": edit("The report lists 3 files.", "The report lists 4 files."),
    "swaps-a-word-in-a-criterion": edit("easy to read at a glance", "hard to read at a glance"),
    "cites-an-attacker-finding": edit("Keep the report short.", "Keep the report brief.", "attacker:F1"),
}
KEPT = {
    "a-criterion-reworded-by-case-and-spacing-only": edit("The report lists 3 files.", "the  report lists 3 FILES."),
    "a-criterion-reworded-by-punctuation-only": edit("easy to read at a glance.", "easy to read, at a glance"),
    "constraints": edit("Keep the report short.", "Keep the report brief."),
}


@pytest.mark.parametrize("given", SENT_BACK.values(), ids=SENT_BACK)
def test_an_edit_that_reaches_the_direction_goes_back_to_the_direction_stop_as_a_design_change_after_the_held_numbers(
    gauntlet_world, lore, given
):
    seeded(lore)

    action, seen = to_stop(gauntlet_world, draft=drafted([given]), at_ask="direction", at_visit=2)

    assert seen[-3:] == ["fine", "sift", "direction"] and "fine-stop" not in seen
    held = held_file(gauntlet_world)
    assert held["numbers"] == [2] and [c["number"] for c in held["design_changes"]] == [1, 2]
    assert held["design_changes"][1]["edits"] == [{"before": given["before"], "after": given["after"]}]
    assert re.search(r"^2\. ", message_of(action), re.M)


@pytest.mark.parametrize("given", KEPT.values(), ids=KEPT)
def test_an_edit_that_is_a_wording_matter_stays_for_the_fine_stop_whatever_it_looks_like(gauntlet_world, lore, given):
    seeded(lore)

    action, seen = to_stop(gauntlet_world, draft=drafted([given]))

    assert seen[-1] == "fine-stop" and message_of(action).count("1 wording edit.") == 1
    assert held_file(gauntlet_world)["numbers"] == [1]


def test_the_direction_stop_after_a_return_says_how_many_items_the_fine_pass_sent_back(gauntlet_world, lore):
    seeded(lore)
    machine = {"criterion": "AC2", "class": "machine-means", "means": "a colour contrast probe"}
    one = drafted([SENT_BACK["problem"]])
    two = drafted([SENT_BACK["problem"]], [machine])

    first, _ = to_stop(gauntlet_world, draft=one, at_ask="direction", at_visit=2)
    first_text = message_of(first)
    second, _ = to_stop(gauntlet_world, draft=two, at_ask="direction", at_visit=2)

    assert "The fine pass sent back 1 item that reaches the design (design change 2)." in first_text
    assert "The fine pass sent back 2 items that reach the design (design changes 2, 3)." in message_of(second)


# -- (3) the drafter runs after the direction is settled and reads the spec as it then stands --------------------------


def fine_inputs(world):
    return json.loads((world.last_run_dir / gf.INPUTS_FILE).read_text(encoding="utf-8"))


def test_the_drafter_starts_only_after_the_direction_was_written_and_reads_the_spec_with_its_edits_applied(
    gauntlet_world, lore
):
    seeded(lore)
    judgement = judged()[1]["judgement.json"]
    judgement["design_changes"][0]["edits"] = [{"before": "The tool runs on one machine.",
                                                "after": "The tool runs on one machine or two."}]

    _, seen = to_stop(gauntlet_world, draft=drafted(), reports={"judge": ("judged", {"judgement.json": judgement})})

    assert seen.index("write") < seen.index("fine-inputs") < seen.index("fine")
    assert "The tool runs on one machine or two." in fine_inputs(gauntlet_world)["body"]


def test_the_drafter_starts_after_the_go_when_the_direction_holds_and_reads_the_spec_as_it_is(gauntlet_world, lore):
    seeded(lore)
    _, seen = to_stop(gauntlet_world, draft=drafted(), reports=failing("attacker"),
                      answers={"direction": ("approve", "go")})

    assert seen[seen.index("direction"):][:4] == ["direction", "go", "fine-inputs", "fine"]
    inputs = fine_inputs(gauntlet_world)
    assert inputs["body"] == BODY
    assert [c["id"] for c in inputs["criteria"]] == ["AC2", "AC4", "AC5"]
    assert {f["id"] for f in inputs["findings"]} == {f"{name}:F1" for name in REVIEWERS if name != "attacker"}


# -- the drafted file's check ------------------------------------------------------------------------------------------


def make_run(tmp_path, body=BODY):
    """A run directory holding the inputs the drafter's file check judges against, and an empty attempt folder."""
    run = tmp_path / "run"
    run.mkdir()
    criteria = [{"id": i, "text": t} for i, t in gc.eligible(body)]
    (run / gf.INPUTS_FILE).write_text(json.dumps({"spec": SPEC, "title": "The spec", "revision": "r1", "body": body,
                                                  "findings": [], "criteria": criteria}))
    reports = [{"reviewer": r, "confidence": "high: x", "findings": [
        {"id": "F1", "source": r, "severity": "Important", "text": f"{r} found a gap"}]} for r in REVIEWERS]
    (run / "judge-inputs.json").write_text(json.dumps({
        "spec": SPEC, "title": "The spec", "body": body, "reports": reports,
        "failed": [], "notes": [], "gate_lines": [], "maturity": {}}))
    (run / "design-changes.json").write_text(json.dumps({"judgement": "m", "numbers": [1], "design_changes": [
        {"number": 1, "heading": "h", "kind": "decides", "does": "d", "why": "w", "edits": [], "findings": []}]}))
    attempt = tmp_path / "attempt"
    attempt.mkdir()
    return run, attempt


def check(tmp_path, doc, body=BODY):
    run, attempt = make_run(tmp_path, body)
    (attempt / gf.DRAFT_FILE).write_text(json.dumps(doc))
    return gf.check_file(attempt / gf.DRAFT_FILE, run)


def draft(edits=(), classes=(), **over):
    return {"gist": "Plainer wording.", "edits": list(edits), "classes": list(classes), **over}


def test_a_well_formed_draft_passes_the_file_check(tmp_path):
    doc = draft([edit("Keep the report short.", "Keep the report brief.")], [HUMAN, STOPGAP, ASIDE])
    assert check(tmp_path, doc) is None


CHECK_ROWS = {
    "an-edit-whose-before-text-is-not-in-the-spec": (draft([edit("Nowhere to be found", "x")]), "edit-not-found"),
    "an-edit-whose-before-text-occurs-twice": (draft([edit("The", "A")]), "edit-ambiguous"),
    "an-edit-with-no-finding": (draft([{"before": "Keep the report short.", "after": "b", "findings": []}]),
                                "no-finding"),
    "an-edit-citing-a-finding-nobody-reported": (draft([edit("Keep the report short.", "b", "builder:F9")]),
                                                 "unknown-finding"),
    "an-edit-breaking-the-criteria-section": (draft([edit("## Acceptance Criteria", "## Done When")]),
                                              "edit-breaks-criteria"),
    "a-gist-naming-a-criterion-number": (draft(gist="Rewords AC2."), "identifier-in-gist"),
    "a-gist-naming-a-finding": (draft(gist="Answers builder F1."), "identifier-in-gist"),
    "a-proposal-for-an-unknown-criterion": (draft(classes=[{**HUMAN, "criterion": "AC9"}]), "unknown-criterion"),
    "a-proposal-for-a-machine-verified-criterion": (draft(classes=[{**HUMAN, "criterion": "AC1"}]),
                                                    "criterion-has-class"),
    "two-proposals-for-one-criterion": (draft(classes=[HUMAN, {**HUMAN, "sense": "hearing it"}]),
                                        "repeated-criterion"),
    "a-proposal-with-a-line-break-in-a-field": (draft(classes=[{**HUMAN, "why": "two\nlines"}]), "unsafe-field"),
    "an-unknown-top-level-key": (draft(extra=1), "bad-keys"),
}


@pytest.mark.parametrize("doc, code", CHECK_ROWS.values(), ids=CHECK_ROWS)
def test_a_draft_that_breaks_a_rule_is_refused_with_that_rules_code(tmp_path, doc, code):
    refused = check(tmp_path, doc)

    assert refused is not None and refused[0] == code


OWNED = {
    "Waiting": ("\n## Waiting\n\n- **AC2.** set aside\n  - waits on: the viewer\n  - 2026-11-03 waiting: later\n",
                "waits on: the viewer", "waits on: the new viewer"),
    "Human-only approvals": (f"\n## Human-only approvals\n\n- **AC2** \u2014 approved \u2014 {'0' * 64}\n",
                             "approved", "revoked"),
    "Gauntlet": ("\n## Gauntlet\n\nOne pass, nothing found.\n", "nothing found", "all found"),
}


@pytest.mark.parametrize("section", OWNED)
def test_an_edit_inside_a_section_a_script_owns_is_refused(tmp_path, section):
    tail, before, after = OWNED[section]

    refused = check(tmp_path, draft([edit(before, after)]), BODY + tail)

    assert refused is not None and refused[0] == "edit-in-owned-section"


def test_a_second_edit_may_rely_on_the_text_the_first_left(tmp_path):
    doc = draft([edit("Keep the report short.", "Keep the report brief."),
                 edit("report brief.", "report brief and clear.")])

    assert check(tmp_path, doc) is None


def test_a_proposal_for_a_criterion_already_set_aside_in_waiting_is_refused(tmp_path):
    body = BODY + "\n## Waiting\n\n- **AC2.** set aside\n  - waits on: the viewer\n  - 2026-11-03 waiting: later\n"

    refused = check(tmp_path, draft(classes=[HUMAN]), body)

    assert refused is not None and refused[0] == "criterion-has-class"


def test_a_refused_draft_makes_the_engine_ask_the_drafter_again_with_the_checks_code(gauntlet_world, lore):
    seeded(lore)
    bad = ("drafted", drafted([edit("Nowhere to be found", "x")])[1], "failed")

    action, _ = to_stop(gauntlet_world, draft=bad, at_ask=None, parks=True)

    verdicts = [e for e in gauntlet_world.log("attempt-verdict") if e["step"] == "fine"]
    assert action["action"] == "park"
    assert {(v["data"]["verdict"], v["data"]["reason"]) for v in verdicts} == {("failed", "edit-not-found")}


# -- (4) the classes block ---------------------------------------------------------------------------------------------


def test_a_human_only_check_is_shown_in_the_criterions_own_words_with_one_approval_line_and_its_real_fingerprint(
    gauntlet_world, lore, capsys
):
    seeded(lore)

    action, _ = to_stop(gauntlet_world, draft=drafted(classes=[HUMAN]))

    text = message_of(action)
    qualifier = gc.qualifier(HUMAN)
    assert re.findall(r"approve AC\d+", text) == ["approve AC2"]
    assert f"- **AC2.** The banner is easy to read at a glance. *Verified by: manual check.* {qualifier}" in text
    written = seed_spec(lore, "written-spec", gc.with_qualifier(BODY, "AC2", qualifier), status="draft")
    capsys.readouterr()
    assert human_only.main(["fingerprint", "--spec", "written-spec", "--vault", "default", "--criteria", "AC2"],
                           lore) == 0
    shown = re.search(r"Wording fingerprint: ([0-9a-f]{64})", text).group(1)
    assert capsys.readouterr().out.strip() == f"AC2={shown}" and written


def test_a_stopgap_is_shown_with_its_reused_gap_task_or_as_a_new_one_and_a_set_aside_with_what_it_waits_on(
    gauntlet_world, lore
):
    seeded(lore)
    made = lore(["record", "create", "--kind", "task", "--title", "Spinner camera", "--status", "open", "--vault",
                 "default", "--label", "craft/gap=true"], "**Means:** a camera that watches the spinner\n")
    assert made.returncode == 0, made.stderr
    other = {"criterion": "AC2", "class": "stopgap", "means": "a probe nobody has built"}

    action, _ = to_stop(gauntlet_world, draft=drafted(classes=[STOPGAP, other, ASIDE]))

    text = message_of(action)
    assert "Gap task: default/task/spinner-camera (reused)" in text
    assert text.count("a new gap task is created when you accept") == 1
    assert "Waits on: the new log viewer" in text
    assert "approve AC" not in text


def test_a_machine_means_goes_back_to_the_direction_stop_instead_of_the_fine_stop(gauntlet_world, lore):
    seeded(lore)
    machine = {"criterion": "AC2", "class": "machine-means", "means": "a colour contrast probe"}

    action, seen = to_stop(gauntlet_world, draft=drafted(classes=[machine, ASIDE]), at_ask="direction", at_visit=2)

    assert seen[-3:] == ["fine", "sift", "direction"] and "fine-stop" not in seen
    change = held_file(gauntlet_world)["design_changes"][1]
    assert change["number"] == 2 and change["edits"] == []
    assert "a colour contrast probe" in json.dumps(change["options"])
    assert re.search(r"^2\. ", message_of(action), re.M)


# -- (6) the worker's own shape ----------------------------------------------------------------------------------------


def test_the_fine_worker_step_starts_no_reviewer_and_holds_no_agent_starting_tool_and_hands_its_file_to_the_sift():
    step = load()["fine"]

    assert (step["kind"], step["agent"], step["branches"]) == ("worker", "spec-fine-drafter", None)
    assert not {"Agent", "Task", "Bash"} & set(step["tools"])
    assert step["outcomes"] == {"drafted": "sift"} and step["file_checks"] == {"fine-draft.json": "gauntlet_fine"}


# -- (7) a reply at the fine stop starts the drafter again -------------------------------------------------------------


def test_a_plain_words_reply_at_the_fine_stop_starts_the_drafter_again_with_the_words_and_the_stop_renders_again(
    gauntlet_world, lore
):
    seeded(lore)
    actions: list = []

    action, seen = to_stop(gauntlet_world, draft=drafted(), actions=actions, at_visit=2,
                           answers={"fine-stop": [("reply", "make the constraints terser")]})

    fines = [a for a in actions if a["step"] == "fine"]
    assert seen[-8:] == ["fine", "sift", "fine-stop", "fine-reply", "fine-inputs", "fine", "sift", "fine-stop"]
    assert [a["inputs"].get("answer_kind") for a in fines] == ["approve", "reply"]
    assert Path(fines[1]["inputs"]["answer_file"]).read_text(encoding="utf-8") == "make the constraints terser"
    assert action["step"] == "fine-stop"


def test_a_words_reply_at_the_fine_stop_gives_the_drafter_the_spec_as_it_reads_now(gauntlet_world, lore):
    seeded(lore)
    action, _ = to_stop(gauntlet_world, draft=drafted())
    moved = BODY.replace("Keep the report short.", "Keep the report brief.")
    assert lore(["record", "update", f"spec/{SPEC}"], moved).returncode == 0

    answer_ask(gauntlet_world, action, "reply", "make the constraints terser")
    worker = gauntlet_world.next().json

    assert worker["step"] == "fine"
    inputs = json.loads((gauntlet_world.last_run_dir / gf.INPUTS_FILE).read_text(encoding="utf-8"))
    assert "Keep the report brief." in inputs["body"] and "Keep the report short." not in inputs["body"]


@pytest.mark.parametrize("reply", ["approve AC2\nand make the constraints terser", "make it terser\napprove AC2"],
                         ids=["words-after-the-line", "words-before-the-line"])
def test_a_reply_that_holds_an_approval_line_and_other_words_is_asked_of_the_drafter_not_accepted(
    gauntlet_world, lore, reply
):
    seeded(lore)

    action, seen = to_stop(gauntlet_world, draft=drafted(), at_visit=2, answers={"fine-stop": [("reply", reply)]})

    assert seen[-8:] == ["fine", "sift", "fine-stop", "fine-reply", "fine-inputs", "fine", "sift", "fine-stop"]
    assert "accept" not in seen


def test_the_stop_drawn_again_after_a_mixed_reply_says_its_approval_lines_were_not_taken(gauntlet_world, lore):
    seeded(lore)
    reply = "approve AC2\nand make the constraints terser"

    action, _ = to_stop(gauntlet_world, draft=drafted(), at_visit=2, answers={"fine-stop": [("reply", reply)]})

    notice = message_of(action).split("## ")[1]
    assert notice.startswith("What just happened")
    assert "approve AC2" in notice and "not taken" in notice


def test_the_stop_drawn_again_after_a_plain_words_reply_carries_no_approval_notice(gauntlet_world, lore):
    seeded(lore)

    action, _ = to_stop(gauntlet_world, draft=drafted(), at_visit=2,
                        answers={"fine-stop": [("reply", "make the constraints terser")]})

    assert "not taken" not in message_of(action)


# -- the held numbers: a returned change keeps its number, a new one takes the next free one ---------------------------


def sift_inputs_over(tmp_path, draft_doc, body):
    run, attempt = make_run(tmp_path, body)
    (attempt / gf.DRAFT_FILE).write_text(json.dumps(draft_doc))
    return run, attempt


def sift_inputs(tmp_path, draft_doc, held_settled=None):
    run, attempt = make_run(tmp_path)
    if held_settled is not None:
        (run / "settlements.json").write_text(json.dumps({"settlements": held_settled}))
    (attempt / gf.DRAFT_FILE).write_text(json.dumps(draft_doc))
    return run, attempt


def test_a_change_returned_twice_keeps_its_held_number_and_is_open_again_while_a_different_one_takes_the_next_number(
    tmp_path, lore
):
    returned = edit("Keep the report short.", "Keep the report brief.", "attacker:F1")
    run, attempt = sift_inputs(tmp_path, draft([returned]), {"1": {"settlement": "recommend"}})

    first = gf.sift(run, attempt, runner=lore, vault="default")
    settlements = {"1": {"settlement": "recommend"}, "2": {"settlement": "dispute", "reason": "no"}}
    (run / "settlements.json").write_text(json.dumps({"settlements": settlements}))
    again = gf.sift(run, attempt, runner=lore, vault="default")
    held = json.loads((run / "design-changes.json").read_text())
    (attempt / gf.DRAFT_FILE).write_text(json.dumps(draft([edit("The tool runs on one machine.", "x", "attacker:F1")])))
    new = gf.sift(run, attempt, runner=lore, vault="default")

    assert [first[0], again[0], new[0]] == ["direction"] * 3
    assert [c["number"] for c in held["design_changes"]] == [1, 2] and held["numbers"] == [2]
    final = json.loads((run / "design-changes.json").read_text())
    assert [c["number"] for c in final["design_changes"]] == [1, 2, 3] and final["numbers"] == [3]
    assert json.loads((run / "settlements.json").read_text())["settlements"] == {"1": {"settlement": "recommend"}}


TOKEN = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"


def test_a_credential_in_the_retired_specs_title_or_status_is_redacted_in_the_stop_message():
    shown = gf.render_stop(title="The spec", spec=SPEC, gist="g", edits=[], classes=[],
                           supersedes={"id": "spec/old", "title": f"Old {TOKEN}", "status": f"ready {TOKEN}"})

    assert TOKEN not in shown and "Old [redacted]" in shown


def test_a_credential_in_a_criterion_a_machine_check_is_proposed_for_is_redacted_in_the_returned_change(
    tmp_path, lore
):
    body = BODY.replace("The banner is easy to read at a glance.", f"The banner shows the key {TOKEN} at a glance.")
    seeded(lore, body)
    machine = {"criterion": "AC2", "class": "machine-means", "means": "a colour contrast probe"}
    run, attempt = sift_inputs_over(tmp_path, draft(classes=[machine]), body)

    assert gf.sift(run, attempt, runner=lore, vault="default")[0] == "direction"

    held = (run / "design-changes.json").read_text(encoding="utf-8")
    assert TOKEN not in held and "[redacted]" in held


# -- a machine check the operator settled is not proposed again ------------------------------------------------------


def test_a_machine_check_the_operator_settled_is_named_in_its_change_and_refused_when_the_drafter_proposes_it_again(
    tmp_path, lore
):
    seeded(lore)
    machine = {"criterion": "AC2", "class": "machine-means", "means": "a colour contrast probe"}
    run, attempt = sift_inputs(tmp_path, draft(classes=[machine]))
    assert gf.sift(run, attempt, runner=lore, vault="default")[0] == "direction"
    change = json.loads((run / "design-changes.json").read_text())["design_changes"][1]
    assert "The banner is easy to read at a glance." in change["does"]
    (run / "settlements.json").write_text(json.dumps({"settlements": {"2": {"settlement": "recommend"}}}))
    judged_folder = tmp_path / "judged"
    judged_folder.mkdir()
    (judged_folder / "judgement.json").write_text(json.dumps({"design_changes": [], "fine": []}))
    read = SimpleNamespace(name=SPEC, revision="r1", body=BODY)

    assert gf.prepare(run, read, judged_folder)[0] == "prepared"

    settled = json.loads((run / gf.INPUTS_FILE).read_text())["machine_settled"]
    assert list(settled) == ["AC2"] and "Plan the instrument" in settled["AC2"]
    (attempt / gf.DRAFT_FILE).write_text(json.dumps(draft(classes=[machine])))
    assert gf.check_file(attempt / gf.DRAFT_FILE, run)[0] == "machine-already-settled"
    stopgap = {"criterion": "AC2", "class": "stopgap", "means": "a colour contrast probe"}
    (attempt / gf.DRAFT_FILE).write_text(json.dumps(draft(classes=[stopgap])))
    assert gf.check_file(attempt / gf.DRAFT_FILE, run) is None
