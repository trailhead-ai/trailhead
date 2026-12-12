"""gauntlet_settle.py and gauntlet_ledger.py: the confirmed write of the spec review, through the real engine.

A run is walked to the confirm stop with the helpers of test_gauntlet_render.py and test_gauntlet_answer.py, the
operator's approval is sent, and the spec is read back through the in-process LoreRunner. A test that needs the step run
a second time, or run beside a crash, runs the adapter's `write` step by hand over the run the walk left open.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
import test_gauntlet_render
from test_gauntlet_answer import SPEC, TOKEN, message_of, read_as, reading
from test_gauntlet_render import BODY, OPEN, SETTLED, at_the_stop, next_action
from test_gauntlet_steps import answer_ask, gauntlet_world, lore  # noqa: F401  (gauntlet_world and lore are fixtures)

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import decisions_gate  # noqa: E402
import gauntlet_ledger  # noqa: E402
import gauntlet_settle  # noqa: E402
import gauntlet_steps  # noqa: E402
import gauntlet_writeplan as gw  # noqa: E402

EDIT_FIRST = {"before": "Second thing works.", "after": "Second thing works in full."}
EDIT_THIRD = {"before": "Third thing works.", "after": "Third thing works, and says why it failed."}
FIRST = {**SETTLED, "edits": [EDIT_FIRST]}
THIRD = {**OPEN, "edits": [EDIT_THIRD]}
CHANGES = [FIRST, THIRD]
WORDS = "Take the first as you recommend. For the second: Say why a third attempt failed."
DECISION = "Say why a third attempt failed"
BOTH = [{"change": 1, "settlement": "recommend"}, {"change": 2, "settlement": "own-words", "decision": DECISION}]
CONFIRMED = (BODY.replace(EDIT_FIRST["before"], EDIT_FIRST["after"]).replace(EDIT_THIRD["before"], EDIT_THIRD["after"])
             .replace("None settled in this brainstorm.", f"- **D1.** {DECISION} → AC3"))


def at_confirm(world, lore, entries=BOTH, changes=CHANGES, words=WORDS):
    """Walk a review over `changes` to its confirm stop, answered by `entries`: the confirm ask action."""
    action, _ = at_the_stop(world, lore, changes)
    answer_ask(world, action, "reply", words)
    read_as(world, reading(*entries))
    confirm = next_action(world)
    assert (confirm["action"], confirm["step"]) == ("ask", "confirm")
    return confirm


def approve(world, confirm):
    answer_ask(world, confirm, "approve", "write what is shown")
    return next_action(world)


def spec_now(lore) -> dict:
    return json.loads(lore(["record", "show", "--json", f"spec/{SPEC}"]).stdout)


def notice_of(message: str) -> str:
    """The "What just happened" section of a confirm message, without its heading; empty when it has none."""
    head = f"## {gw.HEAD_NOTICE}\n\n"
    if head not in message:
        return ""
    return message.split(head, 1)[1].split("\n## ", 1)[0].strip()


def updates(lore) -> list:
    return [c for c in lore.calls if c[0][:2] == ["record", "update"] and f"spec/{SPEC}" in c[0]]


def write_result(world) -> dict:
    return json.loads((world.run_root() / "write-result.json").read_text(encoding="utf-8"))


def run_write(world, lore):
    return gauntlet_steps.main(["--repo", str(world.repo), "--run", world.run, "--step", "write", "--spec", SPEC,
                                "--vault", str(world.vault)], runner=lore, env=world.env)


def change_on_disk(world, edit):
    path = world.run_root() / "design-changes.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    edit(doc["design_changes"])
    path.write_text(json.dumps(doc), encoding="utf-8")


def settlements_on_disk(world, edit):
    path = world.run_root() / gw.SETTLEMENTS_FILE
    doc = json.loads(path.read_text(encoding="utf-8"))
    edit(doc["settlements"])
    path.write_text(json.dumps(doc), encoding="utf-8")


def someone_else_edits(lore, body):
    seen = spec_now(lore)
    assert lore(["record", "update", f"spec/{SPEC}", "--base", seen["revision"]], body).returncode == 0


# -- (1) what the message showed is what is written --------------------------------------------------------------


def test_a_confirmed_run_writes_exactly_the_edits_and_the_decision_the_message_showed_and_nothing_else(
    gauntlet_world, lore
):
    confirm = at_confirm(gauntlet_world, lore)
    shown = message_of(confirm)
    assert spec_now(lore)["body"] == BODY

    end = approve(gauntlet_world, confirm)

    assert (end["action"], end["step"]) == ("worker", "fine")
    for text in (EDIT_FIRST["before"], EDIT_FIRST["after"], EDIT_THIRD["after"], f"- **D1.** {DECISION} → AC3"):
        assert text in shown
    assert spec_now(lore)["body"] == CONFIRMED
    assert len(updates(lore)) == 1


def test_a_confirmation_at_a_stop_that_opened_with_a_notice_still_writes_what_was_shown(gauntlet_world, lore):
    confirm = at_confirm(gauntlet_world, lore)
    answer_ask(gauntlet_world, confirm, "reply", WORDS)
    worker = read_as(gauntlet_world, reading(*BOTH))
    (Path(worker["inputs"]["attempt_dir"]) / "reading.json").write_text(
        json.dumps(reading({"change": 7, "settlement": "recommend"})), encoding="utf-8")
    again = next_action(gauntlet_world)
    assert (again["action"], again["step"]) == ("ask", "confirm") and gw.HEAD_NOTICE in message_of(again)

    end = approve(gauntlet_world, again)

    assert (end["action"], end["step"]) == ("worker", "fine")
    assert spec_now(lore)["body"] == CONFIRMED


# -- (2), (8) files that changed after the message was displayed -------------------------------------------------


def a_settlement_turned_into_a_risk(settlements):
    settlements["1"] = {"settlement": "accept-risk", "reason": "rare"}


def a_decision_changed_by_one_character(settlements):
    settlements["2"]["decision"] = DECISION + "!"


def an_edit_changed_by_one_character(changes):
    changes[0]["edits"][0]["after"] += "!"


AFTER_DISPLAY = {
    "a-settlement-turned-into-a-risk": lambda w: settlements_on_disk(w, a_settlement_turned_into_a_risk),
    "a-decision-changed-by-one-character": lambda w: settlements_on_disk(w, a_decision_changed_by_one_character),
    "an-edit-changed-by-one-character": lambda w: change_on_disk(w, an_edit_changed_by_one_character),
}


@pytest.mark.parametrize("alter", AFTER_DISPLAY.values(), ids=AFTER_DISPLAY)
def test_a_settlement_or_an_edit_altered_on_disk_after_the_display_makes_the_write_refuse_and_write_nothing(
    gauntlet_world, lore, alter
):
    confirm = at_confirm(gauntlet_world, lore)
    shown = message_of(confirm)
    seen = spec_now(lore)
    alter(gauntlet_world)

    again = approve(gauntlet_world, confirm)

    assert (again["action"], again["step"]) == ("ask", "confirm") and again["seq"] != confirm["seq"]
    assert write_result(gauntlet_world)["outcome"] == "refused"
    assert write_result(gauntlet_world)["fields"]["reason-code"] == ["shown-message-changed"]
    assert message_of(again) != shown
    assert spec_now(lore) == seen
    assert updates(lore) == []


# -- (3) the stale state and its boundary ---------------------------------------------------------------------------


def a_new_section(body):
    return body + "\n## Notes\n\nSomething else.\n"


def first_edit_text_gone(body):
    return body.replace(EDIT_FIRST["before"], "Second thing works differently.")


def first_edit_text_twice(body):
    return body + f"\n## Notes\n\n{EDIT_FIRST['before']}\n"


def third_edit_before_not_in_spec(changes):
    changes[1]["edits"][0]["before"] = "Fourth thing works."


def third_edit_before_twice(changes):
    changes[1]["edits"][0]["before"] = "thing works."


STALE_SPEC = [
    ("a-section-no-edit-touches", lambda w, lore: someone_else_edits(lore, a_new_section(BODY)), "stale-spec", []),
    ("an-edit-text-gone", lambda w, lore: someone_else_edits(lore, first_edit_text_gone(BODY)), "stale-spec",
     ["design change 1"]),
    ("an-edit-text-found-twice", lambda w, lore: someone_else_edits(lore, first_edit_text_twice(BODY)), "stale-spec",
     ["design change 1"]),
    ("an-edit-before-text-not-in-the-spec", lambda w, lore: change_on_disk(w, third_edit_before_not_in_spec),
     "edit-no-longer-applies", ["design change 2"]),
    ("an-edit-before-text-found-twice", lambda w, lore: change_on_disk(w, third_edit_before_twice),
     "edit-no-longer-applies", ["design change 2"]),
]


@pytest.mark.parametrize("alter, code, named", [s[1:] for s in STALE_SPEC], ids=[s[0] for s in STALE_SPEC])
def test_a_stale_spec_or_edit_returns_to_the_stop_naming_the_changes_and_writes_nothing(
    gauntlet_world, lore, alter, code, named
):
    confirm = at_confirm(gauntlet_world, lore)
    alter(gauntlet_world, lore)
    seen = spec_now(lore)
    updates_before = len(updates(lore))

    again = approve(gauntlet_world, confirm)

    assert (again["action"], again["step"]) == ("ask", "confirm") and again["seq"] != confirm["seq"]
    result = write_result(gauntlet_world)
    assert result["outcome"] == "stale"
    assert result["fields"]["reason-code"] == [code]
    assert result["fields"].get("changed", []) == named
    assert spec_now(lore) == seen
    assert len(updates(lore)) == updates_before
    notice = notice_of(message_of(again))
    assert "was not accepted" in notice
    assert ("Affected: " + ", ".join(named) + ".") in notice if named else "Affected" not in notice
    for number in {"design change 1", "design change 2"} - set(named):
        assert number not in notice


def test_a_decisions_list_that_already_has_entries_gets_the_new_entry_after_them_and_nothing_else_changes(
    gauntlet_world, lore, monkeypatch
):
    earlier = "- **D1.** Third thing stays → AC3"
    held = BODY.replace("None settled in this brainstorm.", f"{earlier}\n\n## Notes\n\nTail.")
    monkeypatch.setattr(test_gauntlet_render, "BODY", held)
    confirm = at_confirm(gauntlet_world, lore)

    approve(gauntlet_world, confirm)

    expected = (held.replace(EDIT_FIRST["before"], EDIT_FIRST["after"])
                .replace(EDIT_THIRD["before"], EDIT_THIRD["after"])
                .replace(earlier, f"{earlier}\n- **D2.** {DECISION} → AC3"))
    assert spec_now(lore)["body"] == expected


def test_an_empty_decisions_list_followed_by_another_section_gets_the_entry_and_keeps_the_blank_line_before_it(
    gauntlet_world, lore, monkeypatch
):
    held = BODY.replace("None settled in this brainstorm.\n", "") + "## Notes\n\nTail.\n"
    monkeypatch.setattr(test_gauntlet_render, "BODY", held)
    confirm = at_confirm(gauntlet_world, lore)

    approve(gauntlet_world, confirm)

    expected = (held.replace(EDIT_FIRST["before"], EDIT_FIRST["after"])
                .replace(EDIT_THIRD["before"], EDIT_THIRD["after"])
                .replace("## Decisions\n\n", f"## Decisions\n\n- **D1.** {DECISION} → AC3\n\n"))
    assert spec_now(lore)["body"] == expected


# -- (4) a failed write leaves the spec as it was and is not retried ---------------------------------------------------


def test_a_write_lore_rejects_leaves_the_spec_as_it_was_says_none_landed_and_is_not_retried(
    gauntlet_world, lore, capsys
):
    confirm = at_confirm(gauntlet_world, lore)
    seen = spec_now(lore)
    lore.inject(["record", "update"], returncode=1, stderr="refused", times=1)
    answer_ask(gauntlet_world, confirm, "approve", "write what is shown")
    capsys.readouterr()

    code = run_write(gauntlet_world, lore)

    err = capsys.readouterr().err
    assert code == 2
    assert "reason-code: spec-write-failed" in err
    assert spec_now(lore) == seen
    assert len(updates(lore)) == 1


# -- (5) an operator decision gets a landing that resolves -------------------------------------------------------------


def test_an_operator_decision_is_written_with_a_landing_the_decisions_check_resolves_in_the_edited_spec(
    gauntlet_world, lore
):
    confirm = at_confirm(gauntlet_world, lore)

    approve(gauntlet_world, confirm)

    written = spec_now(lore)["body"]
    added = decisions_gate.parse_decisions(written)[-1]
    assert (added.wording, added.targets) == (DECISION, ["AC3"])
    assert decisions_gate.decision_findings(written) == []


def test_an_edit_that_would_leave_a_decision_landing_pointing_at_nothing_is_refused_and_writes_nothing(
    gauntlet_world, lore, monkeypatch
):
    held = BODY.replace("None settled in this brainstorm.", "- **D1.** Third thing stays → AC3")
    monkeypatch.setattr(test_gauntlet_render, "BODY", held)
    remove = {"before": "- **AC3.** Third thing works. *Verified by: automated assertion.*\n", "after": ""}
    confirm = at_confirm(gauntlet_world, lore, entries=[BOTH[0]], changes=[{**FIRST, "edits": [remove]}],
                         words="Take the first as you recommend.")
    seen = spec_now(lore)

    again = approve(gauntlet_world, confirm)

    assert (again["action"], again["step"]) == ("ask", "confirm") and again["seq"] != confirm["seq"]
    assert write_result(gauntlet_world)["fields"]["reason-code"] == ["write-blocked"]
    assert spec_now(lore) == seen and updates(lore) == []


# -- (6) a risk accepted or a change disputed writes no edit ----------------------------------------------------------


@pytest.mark.parametrize("kind", ["accept-risk", "dispute"])
def test_a_design_change_accepted_as_a_risk_or_disputed_writes_no_edit_and_keeps_its_settlement(
    gauntlet_world, lore, kind
):
    entries = [{"change": 1, "settlement": kind, "reason": "it is rare"}, {"change": 2, "settlement": "leave"}]
    confirm = at_confirm(gauntlet_world, lore, entries=entries, words="The first: it is rare. Leave the second.")
    seen = spec_now(lore)

    end = approve(gauntlet_world, confirm)

    assert (end["action"], end["step"]) == ("worker", "fine")
    assert spec_now(lore) == seen and updates(lore) == []


def test_a_settlement_that_is_not_written_stays_stored_for_the_summary(gauntlet_world, lore):
    entries = [{"change": 1, "settlement": "dispute", "reason": "it is rare"}, {"change": 2, "settlement": "leave"}]
    confirm = at_confirm(gauntlet_world, lore, entries=entries, words="The first: it is rare. Leave the second.")
    answer_ask(gauntlet_world, confirm, "approve", "write what is shown")

    assert run_write(gauntlet_world, lore) == 0
    root = gauntlet_world.run_root()
    assert gw.read_settlements(root)[1] == {"settlement": "dispute", "reason": "it is rare"}


# -- (7) a credential is redacted before the message is built ---------------------------------------------------


def test_a_credential_in_an_edit_and_in_the_operators_decision_is_redacted_in_the_message_and_in_the_write(
    gauntlet_world, lore
):
    leaky = {**THIRD, "edits": [{"before": EDIT_THIRD["before"], "after": f"Third thing works; key {TOKEN}."}]}
    entries = [BOTH[0], {"change": 2, "settlement": "own-words", "decision": f"Use the key {TOKEN}"}]
    confirm = at_confirm(gauntlet_world, lore, entries=entries, changes=[FIRST, leaky],
                         words=f"Take the first as you recommend. For the second: Use the key {TOKEN}")
    shown = message_of(confirm)

    approve(gauntlet_world, confirm)

    written = spec_now(lore)["body"]
    assert TOKEN not in shown and TOKEN not in written
    assert "Third thing works; key [redacted]." in shown and "Third thing works; key [redacted]." in written
    assert "- **D1.** Use the key [redacted]" in written


# -- (9)-(12) a re-run neither repeats a landed write nor strands a half-changed spec ----------------------------------


def at_confirm_open(world, lore):
    """A run left open at its confirm stop with the approval answered, and the write step not yet run."""
    confirm = at_confirm(world, lore)
    answer_ask(world, confirm, "approve", "write what is shown")
    return confirm


def test_a_crash_after_the_write_landed_and_before_the_ledger_records_it_is_not_written_twice(
    gauntlet_world, lore, monkeypatch
):
    at_confirm_open(gauntlet_world, lore)
    real = gauntlet_ledger.Ledger.landed

    def crash(*args, **kwargs):
        raise RuntimeError("crash")

    monkeypatch.setattr(gauntlet_ledger.Ledger, "landed", crash)
    with pytest.raises(RuntimeError):
        run_write(gauntlet_world, lore)
    assert spec_now(lore)["body"] == CONFIRMED
    monkeypatch.setattr(gauntlet_ledger.Ledger, "landed", real)

    code = run_write(gauntlet_world, lore)

    assert code == 0 and write_result(gauntlet_world)["outcome"] == "written"
    assert spec_now(lore)["body"] == CONFIRMED
    assert len(updates(lore)) == 1


def test_a_crash_before_the_write_is_made_once_on_the_re_run_and_gives_the_one_run_result(gauntlet_world, lore):
    at_confirm_open(gauntlet_world, lore)
    lore.inject(["record", "update"], returncode=1, stderr="refused", times=1)
    assert run_write(gauntlet_world, lore) == 2
    assert spec_now(lore)["body"] == BODY

    code = run_write(gauntlet_world, lore)

    assert code == 0 and write_result(gauntlet_world)["outcome"] == "written"
    assert spec_now(lore)["body"] == CONFIRMED
    assert len(updates(lore)) == 2


def test_a_re_run_after_a_completed_write_writes_nothing_and_returns_the_same_outcome(gauntlet_world, lore):
    at_confirm_open(gauntlet_world, lore)
    assert run_write(gauntlet_world, lore) == 0
    first = write_result(gauntlet_world)
    ledger = gauntlet_world.run_root() / gauntlet_ledger.FILE
    recorded = ledger.read_text(encoding="utf-8")

    assert run_write(gauntlet_world, lore) == 0

    assert write_result(gauntlet_world) == first and first["outcome"] == "written"
    assert ledger.read_text(encoding="utf-8") == recorded
    assert len(updates(lore)) == 1 and spec_now(lore)["body"] == CONFIRMED


def test_a_ledger_claiming_a_landing_the_spec_does_not_show_is_not_believed_and_the_write_is_made(
    gauntlet_world, lore
):
    at_confirm_open(gauntlet_world, lore)
    base = spec_now(lore)["revision"]
    ledger = gauntlet_ledger.Ledger(gauntlet_world.run_root())
    ledger.intent(gauntlet_settle.write_name(base), base, CONFIRMED)
    ledger.landed(gauntlet_settle.write_name(base), "f" * 64, CONFIRMED)
    assert spec_now(lore)["body"] == BODY

    code = run_write(gauntlet_world, lore)

    assert code == 0 and spec_now(lore)["body"] == CONFIRMED
    assert len(updates(lore)) == 1


def test_a_spec_changed_by_someone_else_after_the_write_began_is_the_stale_outcome_and_nothing_is_written(
    gauntlet_world, lore
):
    at_confirm_open(gauntlet_world, lore)
    lore.inject(["record", "update"], returncode=1, stderr="refused", times=1)
    assert run_write(gauntlet_world, lore) == 2
    someone_else_edits(lore, a_new_section(BODY))
    theirs = spec_now(lore)

    code = run_write(gauntlet_world, lore)

    assert code == 0
    result = write_result(gauntlet_world)
    assert (result["outcome"], result["fields"]["reason-code"]) == ("stale", ["spec-changed-after-write-began"])
    assert spec_now(lore) == theirs and len(updates(lore)) == 1 + 1
    again = next_action(gauntlet_world)
    assert (again["action"], again["step"]) == ("ask", "confirm")
    assert "was not accepted (spec-changed-after-write-began)" in notice_of(message_of(again))


# -- the approval is refused while a design change is open or needs a reason -------------------------------------------


OPEN_CASES = {
    "one-design-change-open": ([BOTH[0]], "The first as you recommend."),
    "one-design-change-needs-a-reason": (
        [BOTH[0], {"change": 2, "settlement": "dispute"}], "The first as you recommend. The second, no."),
}


@pytest.mark.parametrize("entries, words", OPEN_CASES.values(), ids=OPEN_CASES)
def test_an_approval_while_a_design_change_is_open_or_needs_a_reason_writes_nothing_and_keeps_the_stop_open(
    gauntlet_world, lore, entries, words
):
    confirm = at_confirm(gauntlet_world, lore, entries=entries, words=words)
    seen = spec_now(lore)

    again = approve(gauntlet_world, confirm)

    assert (again["action"], again["step"]) == ("ask", "confirm") and again["seq"] != confirm["seq"]
    result = write_result(gauntlet_world)
    assert (result["outcome"], result["fields"]["reason-code"], result["fields"]["changed"]) == (
        "open", ["design-changes-open"], ["design change 2"])
    assert spec_now(lore) == seen and updates(lore) == []


# -- a write that landed but reported a failure, and a ledger line cut short -------------------------------------------


def test_a_write_that_landed_but_reported_a_failure_is_decided_by_reading_the_spec_again_and_is_not_repeated(
    gauntlet_world, lore
):
    at_confirm_open(gauntlet_world, lore)
    lore.inject(["record", "update"], returncode=1, stderr="timed out", run_first=True, times=1)

    code = run_write(gauntlet_world, lore)

    assert code == 0 and write_result(gauntlet_world)["outcome"] == "written"
    assert spec_now(lore)["body"] == CONFIRMED
    assert len(updates(lore)) == 1


def test_a_ledger_line_cut_short_by_a_crash_is_skipped_and_the_intent_before_it_still_decides(tmp_path):
    ledger = gauntlet_ledger.Ledger(tmp_path)
    ledger.intent("direction", "a" * 64, "the body")
    with ledger.path.open("a", encoding="utf-8") as torn:
        torn.write('{"event": "landed", "wri')

    assert ledger.decide("direction", "the body", "b" * 64) == gauntlet_ledger.LANDED
    assert ledger.decide("direction", "another", "a" * 64) == gauntlet_ledger.FRESH


# -- a second round of the direction is written on its own ---------------------------------------------------------

ROUND_TWO_EDIT = {"before": "First thing works.", "after": "First thing works twice."}
ROUND_TWO_DECISION = "Make the first thing run twice"


def play_fine(world, edit):
    """Play the fine drafter's report for the worker the run waits on: one edit that reaches the design."""
    worker = next_action(world)
    assert (worker["action"], worker["step"]) == ("worker", "fine"), worker
    draft = {"gist": "Rewords.", "classes": [],
             "edits": [{**edit, "findings": ["builder:F1"], "touches": "wording"}]}
    (Path(worker["inputs"]["attempt_dir"]) / "fine-draft.json").write_text(json.dumps(draft), encoding="utf-8")
    world.put_report(worker, outcome="drafted", files=["fine-draft.json"])
    assert world.returned().json["verdict"] == "valid"


def test_a_second_round_of_the_direction_writes_its_own_edits_and_decision_after_the_first_round_landed(
    gauntlet_world, lore
):
    confirm = at_confirm(gauntlet_world, lore)
    assert approve(gauntlet_world, confirm)["step"] == "fine"
    play_fine(gauntlet_world, ROUND_TWO_EDIT)
    stop = next_action(gauntlet_world)
    assert (stop["action"], stop["step"]) == ("ask", "direction")
    answer_ask(gauntlet_world, stop, "reply", f"For the third: {ROUND_TWO_DECISION}.")
    read_as(gauntlet_world, reading({"change": 3, "settlement": "own-words", "decision": ROUND_TWO_DECISION}))
    again = next_action(gauntlet_world)
    assert (again["action"], again["step"]) == ("ask", "confirm")

    end = approve(gauntlet_world, again)

    assert (end["action"], end["step"]) == ("worker", "fine")
    body = spec_now(lore)["body"]
    assert ROUND_TWO_EDIT["after"] in body and f"**D2.** {ROUND_TWO_DECISION}" in body
    assert len(updates(lore)) == 2


# -- an open question settled by an option or the recommendation adds a decision --------------------------------------


@pytest.mark.parametrize("entry, decision, landing", [
    ({"change": 1, "settlement": "recommend"}, "Redact the value.", "AC3"),
    ({"change": 1, "settlement": "option", "option": 2}, "Drop the field", gw._NO_EDIT_REASON),
], ids=["recommendation", "option-the-edit-does-not-carry-out"])
def test_an_open_question_settled_by_the_recommendation_or_an_option_adds_a_decision_entry(
    gauntlet_world, lore, entry, decision, landing
):
    confirm = at_confirm(gauntlet_world, lore, entries=[entry], changes=[THIRD], words="Go with that.")
    assert f"- **D1.** {decision}" in message_of(confirm)

    approve(gauntlet_world, confirm)

    body = spec_now(lore)["body"]
    assert f"- **D1.** {decision} → {landing}" in body
    assert (EDIT_THIRD["after"] in body) is (landing == "AC3")
