"""gauntlet_answer.py, gauntlet_writeplan.py and the plain-words answer path of the gauntlet step file.

The reading check and the settlement store are driven through `settle` and `check_file` over hand-built run
directories. The confirm stop's message and the exact spec body the write will carry come from one pure function,
`gauntlet_writeplan.build`, fed the design changes, the stored settlements and the spec the way the render feeds it.
The answer reader, its check, the confirm ask and their routing are driven through the real engine with the helpers of
test_gauntlet_steps.py and test_gauntlet_render.py.
"""

from __future__ import annotations

import copy
import json
import re
import sys
from pathlib import Path

import pytest
from test_run_engine import World
from test_gauntlet_render import (  # noqa: F401  (gauntlet_world and lore are fixtures)
    OPEN,
    SECURITY,
    SETTLED,
    at_the_stop,
    decides,
    held,
    next_action,
    section,
)
from test_gauntlet_steps import STEP_FILE, answer_ask, gauntlet_world, lore, load  # noqa: F401

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import decisions_gate  # noqa: E402
import gauntlet_answer as ga  # noqa: E402
import gauntlet_judge  # noqa: E402
import gauntlet_steps  # noqa: E402
import gauntlet_writeplan as gw  # noqa: E402

SPEC = "the-spec"
REV = "a" * 64
TOKEN = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
BODY = (
    "# The spec\n\n## Problem\n\nA tool is slow.\n\n## Decisions\n\n"
    "- **D1.** The summary is written to out/summary.json → AC1\n"
    "- **D2.** Retries stop after three tries → AC2\n\n"
    "## Acceptance Criteria\n\n"
    "- **AC1.** The command writes its summary. *Verified by: automated assertion.*\n"
    "- **AC2.** The command retries three times. *Verified by: automated assertion.*\n"
)
EDIT_A = {"before": "A tool is slow.", "after": "A tool is slow when the cache is cold."}
EDIT_B = {"before": "The command retries three times.", "after": "The command retries three times, as AC1 does."}
WORDS = "Do the first as you recommend. For the second I want retries to stop after five tries. Leave the third."


def one(number, edits=(), **over):
    """A design change that decides an open item, as the run's design-changes.json holds it."""
    return decides(number, edits=list(edits), **over)


# -- the reading check and the settlement store ---------------------------------------------------------------------


def run_over(tmp_path, changes, words, reading, folder_name="attempt"):
    """A run directory holding `changes` as its latest numbering and an accepted attempt holding `reading`; the
    outcome and fields `settle` gives for the operator's `words`."""
    root = tmp_path / "run"
    root.mkdir(exist_ok=True)
    numbers = [c["number"] for c in changes]
    (root / gauntlet_judge.HELD_FILE).write_text(
        json.dumps({"judgement": "attempt", "numbers": numbers, "design_changes": changes}), encoding="utf-8")
    folder = tmp_path / folder_name
    folder.mkdir(exist_ok=True)
    (folder / ga.READING_FILE).write_text(json.dumps(reading), encoding="utf-8")
    outcome, fields = ga.settle(root, folder, words)
    return root, outcome, fields


def reading(*entries, question=False):
    return {"question": question, "readings": list(entries)}


def stored(root) -> dict:
    path = root / gw.SETTLEMENTS_FILE
    return json.loads(path.read_text(encoding="utf-8"))["settlements"] if path.exists() else {}


TWO = [one(1), one(2)]


@pytest.mark.parametrize("entry", [
    {"change": 1, "settlement": "dispute", "reason": "agree"},
    {"change": 1, "settlement": "accept-risk", "reason": "I disagr"},
    {"change": 1, "settlement": "own-words", "decision": "ree with"},
], ids=["tail of a word", "head of a word", "inside two words"])
def test_a_quote_that_starts_or_ends_inside_a_word_of_the_operators_words_is_refused(tmp_path, entry):
    root, outcome, fields = run_over(tmp_path, TWO, "I disagree with this one.", reading(entry))

    assert (outcome, fields["reason-code"]) == ("refused", ["quote-not-in-words"])
    assert not (root / gw.SETTLEMENTS_FILE).exists()


@pytest.mark.parametrize("entry", [
    {"change": 1, "settlement": "dispute", "reason": "because retries never help"},
    {"change": 1, "settlement": "accept-risk", "reason": "we will live with it"},
    {"change": 1, "settlement": "own-words", "decision": "stop after nine tries"},
], ids=["dispute reason", "accept-risk reason", "own-words decision"])
def test_a_quote_the_operator_never_said_is_refused_and_nothing_is_stored(tmp_path, entry):
    root, outcome, fields = run_over(tmp_path, TWO, WORDS, reading(entry))

    assert (outcome, fields["reason-code"]) == ("refused", ["quote-not-in-words"])
    assert fields["remedy"] and not (root / gw.SETTLEMENTS_FILE).exists()


@pytest.mark.parametrize("entry,key,quote", [
    ({"change": 1, "settlement": "dispute", "reason": "retries to stop after five tries"}, "reason",
     "retries to stop after five tries"),
    ({"change": 1, "settlement": "accept-risk", "reason": "Leave the third"}, "reason", "Leave the third"),
    ({"change": 1, "settlement": "own-words", "decision": "retries to stop after five tries"}, "decision",
     "retries to stop after five tries"),
], ids=["dispute reason", "accept-risk reason", "own-words decision"])
def test_a_quote_the_operator_said_is_stored_exactly_as_they_said_it(tmp_path, entry, key, quote):
    root, outcome, _ = run_over(tmp_path, TWO, WORDS, reading(entry))

    assert outcome == "settled" and stored(root)["1"][key] == quote


def test_a_pushback_with_no_reason_is_stored_as_needing_one_and_carries_no_reason(tmp_path):
    entry = {"change": 2, "settlement": "dispute"}

    root, outcome, _ = run_over(tmp_path, TWO, WORDS, reading(entry))

    assert outcome == "settled"
    assert stored(root) == {"2": {"settlement": "needs-reason"}}


def test_a_pushback_that_gives_a_reason_is_a_settlement_that_carries_it(tmp_path):
    entry = {"change": 2, "settlement": "dispute", "reason": "I want retries to stop after five tries"}

    root, _, _ = run_over(tmp_path, TWO, WORDS, reading(entry))

    assert stored(root) == {"2": {"settlement": "dispute", "reason": "I want retries to stop after five tries"}}


def test_a_reading_marked_as_a_question_stores_no_settlement_and_leaves_the_earlier_ones_alone(tmp_path):
    root, _, _ = run_over(tmp_path, TWO, WORDS, reading({"change": 1, "settlement": "recommend"}))
    before = (root / gw.SETTLEMENTS_FILE).read_bytes()

    _, outcome, fields = run_over(tmp_path, TWO, WORDS,
                                  reading({"change": 2, "settlement": "recommend"}, question=True),
                                  folder_name="again")

    assert outcome == "question" and fields.get("reason-code") is None
    assert (root / gw.SETTLEMENTS_FILE).read_bytes() == before


def test_a_message_that_answers_some_design_changes_settles_only_those_it_answers(tmp_path):
    entries = [{"change": 1, "settlement": "recommend"}, {"change": 2, "settlement": "none"}]

    root, outcome, _ = run_over(tmp_path, TWO, WORDS, reading(*entries))

    assert outcome == "settled" and stored(root) == {"1": {"settlement": "recommend"}}


def test_a_later_reading_changes_only_the_design_changes_it_names(tmp_path):
    run_over(tmp_path, TWO, WORDS, reading({"change": 1, "settlement": "recommend"},
                                           {"change": 2, "settlement": "recommend"}))

    root, _, _ = run_over(tmp_path, TWO, WORDS,
                          reading({"change": 2, "settlement": "leave", "reason": "Leave the third"}),
                          folder_name="again")

    assert stored(root) == {"1": {"settlement": "recommend"},
                            "2": {"settlement": "leave", "reason": "Leave the third"}}


def test_an_open_item_settled_in_the_operators_words_stores_that_wording_for_the_decisions_list(tmp_path):
    entry = {"change": 1, "settlement": "own-words", "decision": "retries to stop after five tries"}

    root, _, _ = run_over(tmp_path, TWO, WORDS, reading(entry))

    assert stored(root)["1"] == {"settlement": "own-words", "decision": "retries to stop after five tries"}


@pytest.mark.parametrize("entry", [
    {"change": 1, "settlement": "recommend"},
    {"change": 1, "settlement": "option", "option": 2},
    {"change": 1, "settlement": "accept-risk", "reason": "Leave the third"},
], ids=["recommend", "option", "accept-risk"])
def test_a_settlement_that_is_not_in_the_operators_words_stores_no_decision_wording(tmp_path, entry):
    root, _, _ = run_over(tmp_path, TWO, WORDS, reading(entry))

    assert "decision" not in stored(root)["1"]


def test_a_numbered_reference_settles_the_design_change_with_that_number_not_the_one_in_that_position(tmp_path):
    changes = [one(2), one(5)]

    root, outcome, _ = run_over(tmp_path, changes, WORDS, reading({"change": 5, "settlement": "recommend"}))

    assert outcome == "settled" and stored(root) == {"5": {"settlement": "recommend"}}


@pytest.mark.parametrize("number", [1, 3, 9], ids=["below", "between", "above"])
def test_a_reference_to_a_number_no_design_change_holds_is_refused_and_nothing_is_stored(tmp_path, number):
    changes = [one(2), one(5)]

    root, outcome, fields = run_over(tmp_path, changes, WORDS, reading({"change": number, "settlement": "recommend"}))

    assert (outcome, fields["reason-code"]) == ("refused", ["unknown-change"])
    assert not (root / gw.SETTLEMENTS_FILE).exists()


@pytest.mark.parametrize("bad,code", [
    ({"change": 1, "settlement": "option", "option": 3}, "bad-option"),
    ({"change": 1, "settlement": "option"}, "bad-option"),
    ({"change": 1, "settlement": "own-words"}, "no-decision"),
    ({"change": 1, "settlement": "shrug"}, "bad-settlement"),
    ({"change": 1, "settlement": "recommend", "decision": "retries to stop after five tries"}, "bad-keys"),
], ids=["option past the last", "option without a number", "own words without a decision", "unknown kind",
        "decision on a recommendation"])
def test_a_reading_that_does_not_hold_together_is_refused_and_nothing_is_stored(tmp_path, bad, code):
    root, outcome, fields = run_over(tmp_path, TWO, WORDS, reading(bad))

    assert (outcome, fields["reason-code"]) == ("refused", [code])
    assert not (root / gw.SETTLEMENTS_FILE).exists()


def test_a_design_change_read_twice_in_one_reading_is_refused(tmp_path):
    entries = [{"change": 1, "settlement": "recommend"}, {"change": 1, "settlement": "leave"}]

    root, outcome, fields = run_over(tmp_path, TWO, WORDS, reading(*entries))

    assert (outcome, fields["reason-code"]) == ("refused", ["repeated-change"])


def test_a_file_check_refuses_a_quote_the_operator_never_said_against_the_words_the_run_stored(tmp_path):
    root, _, _ = run_over(tmp_path, TWO, WORDS, reading())
    (root / "answers").mkdir()
    (root / "answers" / "0002-reply-1.txt").write_text("an older answer", encoding="utf-8")
    (root / "answers" / "0005-reply-1.txt").write_text(WORDS, encoding="utf-8")
    bad = tmp_path / "bad" / ga.READING_FILE
    bad.parent.mkdir()
    bad.write_text(json.dumps(reading({"change": 1, "settlement": "dispute", "reason": "an older answer"})))
    good = tmp_path / "good" / ga.READING_FILE
    good.parent.mkdir()
    good.write_text(json.dumps(reading({"change": 1, "settlement": "dispute", "reason": "Leave the third"})))

    assert ga.check_file(good, root) is None
    assert ga.check_file(bad, root)[0] == "quote-not-in-words"


# -- the confirm message and the exact body, one function -----------------------------------------------------------


def plan(changes, settlements, body=BODY, revision=REV, recorded=REV):
    return gw.build(title="The spec", spec=SPEC, changes=changes, settlements=settlements, body=body,
                    revision=revision, recorded=recorded)


def applied(body, *edits):
    """The spec body after each edit is applied on its own, the way the write must apply them."""
    for edit in edits:
        assert body.count(edit["before"]) == 1
        body = body.replace(edit["before"], edit["after"])
    return body


def revisiting(number, edits=()):
    """A design change that revisits a decision the spec settles: following it adds no decision to the list."""
    return {**one(number, edits), "kind": "revisits", "quote": "The command retries three times."}


RECOMMEND = {"settlement": "recommend"}
CHANGES = [revisiting(1, [EDIT_A]), revisiting(2, [EDIT_B]), revisiting(3)]


def numbered(text):
    return re.findall(r"^(\d+)\. ", text, re.M)


def test_the_same_inputs_render_identical_bytes(tmp_path):
    settlements = {1: RECOMMEND, 2: RECOMMEND}

    first, second = plan(CHANGES, settlements), plan(copy.deepcopy(CHANGES), copy.deepcopy(settlements))

    assert (first.message, first.body) == (second.message, second.body) and first.message


def _other_settlement():
    return dict(changes=CHANGES, settlements={1: {"settlement": "accept-risk"}, 2: RECOMMEND})


def _other_edit():
    return dict(changes=[one(1, [{**EDIT_A, "after": "A tool is fast."}]), *CHANGES[1:]],
                settlements={1: RECOMMEND, 2: RECOMMEND})


def _other_recorded():
    return dict(changes=CHANGES, settlements={1: RECOMMEND, 2: RECOMMEND}, recorded="b" * 64)


def _other_revision():
    return dict(changes=CHANGES, settlements={1: RECOMMEND, 2: RECOMMEND}, revision="b" * 64)


def _other_revision_read_and_recorded():
    return dict(changes=CHANGES, settlements={1: RECOMMEND, 2: RECOMMEND}, revision="b" * 64, recorded="b" * 64)


@pytest.mark.parametrize(
    "vary", [_other_settlement, _other_edit, _other_recorded, _other_revision, _other_revision_read_and_recorded],
    ids=["a settlement", "a judgement edit", "the recorded revision", "the spec's revision",
         "both revisions, moved together"])
def test_a_settlement_a_judgement_edit_or_either_revision_changed_renders_a_different_message(vary):
    base = plan(CHANGES, {1: RECOMMEND, 2: RECOMMEND})

    other = plan(**vary())

    assert other.message != base.message


def test_a_spec_that_changed_since_the_stop_was_shown_offers_no_body_and_no_confirmation():
    drifted = plan(CHANGES, {1: RECOMMEND}, revision="b" * 64)

    assert (drifted.body, drifted.confirmable) == (None, False)


@pytest.mark.parametrize("settlements,expected", [
    ({1: RECOMMEND}, [1, 2, 3]),
    ({1: RECOMMEND, 2: {"settlement": "leave"}}, [3]),
    ({1: RECOMMEND, 2: RECOMMEND, 3: RECOMMEND}, []),
], ids=["one settled", "one left on purpose", "all settled"])
def test_a_design_change_the_answer_did_not_mention_stays_open_and_blocks_confirmation(settlements, expected):
    result = plan(CHANGES, settlements)

    assert sorted(result.open) == [n for n in expected if n not in settlements]
    assert result.confirmable is (not result.open)
    opened = numbered(section(result.message, gw.HEAD_OPEN)) if result.open else []
    assert opened == [str(n) for n in sorted(result.open)]
    assert (gw.HEAD_OPEN in result.message) is bool(result.open)


def test_a_pushback_with_no_reason_is_listed_apart_as_needing_a_reason_and_blocks_confirmation():
    result = plan(CHANGES, {1: RECOMMEND, 2: {"settlement": "needs-reason"}, 3: RECOMMEND})

    assert result.needs_reason == (2,) and result.confirmable is False
    assert numbered(section(result.message, gw.HEAD_REASON)) == ["2"]
    assert gw.HEAD_OPEN not in result.message


def test_a_design_change_left_open_on_purpose_does_not_block_confirmation():
    result = plan(CHANGES, {1: RECOMMEND, 2: RECOMMEND, 3: {"settlement": "leave", "reason": "later"}})

    assert result.confirmable is True and result.open == ()


def test_every_accepted_design_changes_edit_appears_in_the_message_verbatim_and_applying_them_gives_the_body():
    result = plan(CHANGES, {1: RECOMMEND, 2: {"settlement": "option", "option": 1}, 3: RECOMMEND})

    for edit in (EDIT_A, EDIT_B):
        assert edit["before"] in result.message and edit["after"] in result.message
    assert "as AC1 does" in section(result.message, gw.HEAD_WRITTEN)
    assert result.body == applied(BODY, EDIT_A, EDIT_B)


def test_taking_an_option_the_edit_does_not_carry_out_writes_and_shows_no_edit_and_the_entry_names_that_option():
    change = one(1, [EDIT_A])

    result = plan([change], {1: {"settlement": "option", "option": 2}})

    assert result.body is not None and EDIT_A["after"] not in result.body
    assert EDIT_A["after"] not in result.message and "Edit 1 of 1" not in result.message
    assert "- **D3.** Drop 1 \u2192 Dropped" in result.body
    assert "You take option 2: Drop 1" in result.message


@pytest.mark.parametrize("settlement", [{"settlement": "recommend"}, {"settlement": "option", "option": 1}])
def test_a_change_the_script_made_adds_no_decision_entry_when_followed_as_drafted_but_still_writes_its_edit(
    settlement,
):
    change = {**one(1, [EDIT_A]), "source": "fine", "recommendation": "Make the edit as drafted."}

    result = plan([change], {1: settlement})

    assert EDIT_A["after"] in result.body
    assert "- **D3." not in result.body


def test_a_change_the_script_made_keeps_the_operators_own_words_as_the_decision_entry():
    change = {**one(1, [EDIT_A]), "source": "fine"}

    result = plan([change], {1: {"settlement": "own-words", "decision": "Do it, but gently"}})

    assert "- **D3.** Do it, but gently" in result.body


def test_taking_the_option_the_edit_carries_out_writes_the_edit():
    result = plan([one(1, [EDIT_A])], {1: {"settlement": "option", "option": 1}})

    assert EDIT_A["after"] in result.body and EDIT_A["after"] in result.message


@pytest.mark.parametrize("kind", ["accept-risk", "dispute", "leave", "needs-reason"])
def test_a_design_change_accepted_as_a_risk_or_disputed_shows_no_edit_and_changes_no_text(kind):
    one_settled = {"settlement": kind, **({"reason": "no"} if kind in ("dispute", "accept-risk") else {})}

    result = plan(CHANGES, {1: one_settled, 2: RECOMMEND, 3: RECOMMEND})

    assert EDIT_A["before"] not in result.message and EDIT_A["after"] not in result.message
    assert result.body == applied(BODY, EDIT_B)


def test_a_credential_in_an_edit_is_redacted_in_the_message_and_in_the_body():
    leaky = one(1, [{"before": EDIT_A["before"], "after": f"A tool is slow; the key is {TOKEN}."}])

    result = plan([leaky], {1: RECOMMEND})

    assert TOKEN not in result.message and TOKEN not in result.body
    assert "[redacted]" in result.message and "[redacted]" in result.body


def test_an_edit_that_reads_as_markdown_stays_unaltered_inside_the_message():
    tricky = {"before": EDIT_A["before"], "after": "# Not a heading here\n2. not an entry\n```\nfenced\n```"}

    result = plan([revisiting(1, [tricky])], {1: RECOMMEND})

    assert f"\n````\n{tricky['after']}\n````\n" in result.message
    assert numbered(section(result.message, gw.HEAD_UNDERSTOOD)) == ["1"]
    assert result.body == applied(BODY, tricky)


def test_a_second_change_whose_edit_no_longer_applies_once_the_first_is_applied_is_named_and_nothing_is_offered():
    clash = one(2, [{"before": EDIT_A["before"], "after": "A tool is quick."}])

    result = plan([one(1, [EDIT_A]), clash], {1: RECOMMEND, 2: RECOMMEND})

    assert result.unapplied == (2,) and (result.body, result.confirmable) == (None, False)
    assert gw.HEAD_BLOCKED in result.message


def test_a_decision_in_the_operators_words_is_added_to_the_decisions_list_with_the_landing_of_its_edit():
    settlements = {1: {"settlement": "own-words", "decision": "Retries stop after five tries"}}
    changes = [one(1, [EDIT_B])]

    result = plan(changes, settlements)

    entry = "- **D3.** Retries stop after five tries → AC2"
    assert entry in result.message
    expected = applied(BODY, EDIT_B).replace(
        "- **D2.** Retries stop after three tries → AC2\n",
        "- **D2.** Retries stop after three tries → AC2\n" + entry + "\n")
    assert result.body == expected
    assert decisions_gate.decision_findings(result.body) == []


def test_a_recommendation_on_a_revisited_decision_adds_no_decision_entry():
    result = plan([revisiting(1, [EDIT_B])], {1: RECOMMEND})

    assert [e.key for e in decisions_gate.parse_decisions(result.body)] == ["D1", "D2"]


def test_a_decision_with_no_edit_lands_as_dropped_with_a_reason_and_still_passes_the_decisions_check():
    result = plan([one(1)], {1: {"settlement": "own-words", "decision": "Keep it as it is"}})

    added = decisions_gate.parse_decisions(result.body)[-1]
    assert (added.key, added.wording, added.kind) == ("D3", "Keep it as it is", decisions_gate.DROPPED)
    assert decisions_gate.decision_findings(result.body) == []


def test_a_decision_is_one_line_with_its_arrow_and_credentials_neutralised_before_it_is_written():
    words = f"Keep it\nas it is → AC1 and the key {TOKEN}"
    result = plan([one(1)], {1: {"settlement": "own-words", "decision": words}})

    added = decisions_gate.parse_decisions(result.body)[-1]
    assert TOKEN not in result.body and "[redacted]" in added.wording
    assert "\n" not in added.wording and added.kind == decisions_gate.DROPPED
    assert [e.key for e in decisions_gate.parse_decisions(result.body)] == ["D1", "D2", "D3"]


def test_a_decision_replaces_the_none_settled_sentence_of_a_spec_with_no_decisions():
    body = BODY.replace(
        "- **D1.** The summary is written to out/summary.json → AC1\n"
        "- **D2.** Retries stop after three tries → AC2\n", "None settled in this brainstorm.\n")

    result = plan([one(1, [EDIT_B])], {1: {"settlement": "own-words", "decision": "Five tries"}}, body=body)

    assert "None settled in this brainstorm." not in result.body
    assert [e.key for e in decisions_gate.parse_decisions(result.body)] == ["D1"]


def test_a_decision_makes_a_decisions_section_when_the_spec_has_none():
    body = BODY.split("## Decisions")[0] + "## Acceptance Criteria" + BODY.split("## Acceptance Criteria")[1]

    result = plan([one(1, [EDIT_B])], {1: {"settlement": "own-words", "decision": "Five tries"}}, body=body)

    assert [(e.key, e.targets) for e in decisions_gate.parse_decisions(result.body)] == [("D1", ["AC2"])]


def test_the_decision_landings_an_edit_moves_are_shown_and_repointed_in_the_body():
    renumber = {"before": "- **AC2.** The command retries three times.",
                "after": "- **AC3.** The command retries three times."}

    result = plan([revisiting(1, [renumber])], {1: RECOMMEND})

    assert [e.targets for e in decisions_gate.parse_decisions(result.body)] == [["AC1"], ["AC3"]]
    moves = section(result.message, gw.HEAD_MOVES)
    assert "D2" in moves and "AC2" in moves and "AC3" in moves


def test_an_edit_that_leaves_a_decision_landing_pointing_at_nothing_is_named_and_nothing_is_offered():
    remove = {"before": "- **AC2.** The command retries three times. *Verified by: automated assertion.*\n",
              "after": ""}

    result = plan([one(1, [remove])], {1: RECOMMEND})

    assert (result.body, result.confirmable) == (None, False)
    assert "D2" in section(result.message, gw.HEAD_BLOCKED)


def test_each_design_change_is_understood_with_the_operators_own_words_beside_it():
    settlements = {1: {"settlement": "dispute", "reason": "retries never help"}, 2: RECOMMEND,
                   3: {"settlement": "option", "option": 2}}

    result = plan(CHANGES, settlements)

    understood = section(result.message, gw.HEAD_UNDERSTOOD)
    assert numbered(understood) == ["1", "2", "3"]
    assert "retries never help" in understood.split("\n2. ")[0]
    assert CHANGES[2]["options"][1]["text"] in understood.split("\n3. ")[1]


def test_the_choices_offer_confirmation_only_when_nothing_is_open():
    done = plan(CHANGES, {1: RECOMMEND, 2: RECOMMEND, 3: RECOMMEND})
    undone = plan(CHANGES, {1: RECOMMEND})

    assert "`approve`" in section(done.message, gw.HEAD_CHOICES)
    assert "`approve`" not in section(undone.message, gw.HEAD_CHOICES)
    assert "`reply`" in section(undone.message, gw.HEAD_CHOICES)


# -- the steps in the shipped step file ------------------------------------------------------------------------------


def test_the_answer_reader_is_one_worker_step_holding_neither_a_shell_nor_the_agent_tool_that_settles_what_it_read():
    loaded = load()

    reader = loaded["read"]
    assert reader["kind"] == "worker" and reader["branches"] is None and reader["agent"] == "spec-answer-reader"
    assert reader["tools"] and not {"Bash", "Agent"} & set(reader["tools"])
    assert reader["file_checks"] == {"reading.json": "gauntlet_answer"}
    assert reader["files"] == {"read": ["reading.json"]}
    assert reader["outcomes"] == {"read": "settle"}
    assert set(gauntlet_steps.OUTCOMES["settle"]) == {"direction", "confirm"}
    assert loaded["settle"]["outcomes"] == {"direction": "direction", "confirm": "confirm"}


def test_a_reply_goes_to_the_answer_reader_from_both_stops_and_a_confirmation_goes_on_to_the_write():
    loaded = load()

    assert loaded["direction"]["outcomes"]["reply"] == "read" and loaded["confirm"]["outcomes"]["reply"] == "read"
    assert loaded["confirm"]["kind"] == "ask" and loaded["confirm"]["render"] == "gauntlet_render.py"
    assert loaded["confirm"]["outcomes"]["approve"] == "write"


# -- the stop, answered through the real engine ---------------------------------------------------------------------


TWO_CHANGES = [SETTLED, SECURITY]


def read_as(world, doc, expect="valid"):
    """Play the answer reader for the worker action the run waits on: leave `doc` as its reading and report."""
    worker = next_action(world)
    assert (worker["action"], worker["step"]) == ("worker", "read"), worker
    (Path(worker["inputs"]["attempt_dir"]) / "reading.json").write_text(json.dumps(doc), encoding="utf-8")
    if expect == "valid":
        world.put_report(worker, outcome="read", files=["reading.json"])
    else:
        Path(worker["inputs"]["report_file"]).write_text(json.dumps(
            {"outcome": "read", "summary": "Read it.", "decision": None, "files": ["reading.json"], "evidence": []}),
            encoding="utf-8")
    assert world.returned().json["verdict"] == expect
    return worker


def message_of(action):
    return World.stop_message(action).read_text(encoding="utf-8")


def settled_both():
    return reading({"change": 1, "settlement": "recommend"}, {"change": 2, "settlement": "recommend"})


def test_a_reply_starts_the_answer_reader_on_the_operators_words_and_the_settled_answer_reaches_the_confirm_stop(
    gauntlet_world, lore
):
    action, _ = at_the_stop(gauntlet_world, lore, TWO_CHANGES)

    answer_ask(gauntlet_world, action, "reply", "Take both as you recommend.")
    worker = read_as(gauntlet_world, settled_both())

    assert worker["inputs"]["answer_kind"] == "reply"
    assert Path(worker["inputs"]["answer_file"]).read_text(encoding="utf-8") == "Take both as you recommend."
    confirm = next_action(gauntlet_world)
    assert (confirm["action"], confirm["step"]) == ("ask", "confirm")
    assert set(confirm["answer_kinds"]) == {"approve", "reply", "stop"}
    assert [e["step"] for e in gauntlet_world.log("step-entered")][-4:] == ["direction", "read", "settle", "confirm"]


def test_the_confirm_message_the_operator_is_shown_is_what_the_write_plan_builds_from_the_runs_own_files(
    gauntlet_world, lore
):
    action, _ = at_the_stop(gauntlet_world, lore, TWO_CHANGES)
    answer_ask(gauntlet_world, action, "reply", "Take both as you recommend.")
    read_as(gauntlet_world, settled_both())

    confirm = next_action(gauntlet_world)

    root = gauntlet_world.run_root()
    body = json.loads(lore(["record", "show", "--json", f"spec/{SPEC}"]).stdout)
    anchor = json.loads((root / "direction-stop.json").read_text())["revision"]
    built = gw.build(title=SPEC, spec=SPEC, changes=gauntlet_steps.gauntlet_render.current_changes(root),
                     settlements=gw.read_settlements(root), body=body["body"], revision=body["revision"],
                     recorded=anchor)
    assert message_of(confirm) == built.message
    assert SETTLED["edits"][0]["before"] in message_of(confirm) and built.confirmable


def test_a_question_stores_nothing_and_brings_the_same_stop_back_unchanged(gauntlet_world, lore):
    action, shown = at_the_stop(gauntlet_world, lore, TWO_CHANGES)
    answer_ask(gauntlet_world, action, "reply", "What does the second one cost?")

    read_as(gauntlet_world, reading({"change": 2, "settlement": "recommend"}, question=True))

    again = next_action(gauntlet_world)
    assert (again["action"], again["step"]) == ("ask", "direction") and again["seq"] != action["seq"]
    assert message_of(again) == shown
    assert not (gauntlet_world.run_root() / gw.SETTLEMENTS_FILE).exists()


def test_a_question_asked_at_the_confirm_stop_brings_the_confirm_stop_back_unchanged(gauntlet_world, lore):
    action, _ = at_the_stop(gauntlet_world, lore, TWO_CHANGES)
    answer_ask(gauntlet_world, action, "reply", "Take both as you recommend.")
    read_as(gauntlet_world, settled_both())
    confirm = next_action(gauntlet_world)
    answer_ask(gauntlet_world, confirm, "reply", "Why does that one need an edit?")

    read_as(gauntlet_world, reading(question=True))

    again = next_action(gauntlet_world)
    assert (again["action"], again["step"]) == ("ask", "confirm") and message_of(again) == message_of(confirm)


def test_a_correction_at_the_confirm_stop_starts_the_reader_on_the_new_words_and_replaces_what_it_read_before(
    gauntlet_world, lore
):
    action, _ = at_the_stop(gauntlet_world, lore, TWO_CHANGES)
    answer_ask(gauntlet_world, action, "reply", "Take both as you recommend.")
    read_as(gauntlet_world, settled_both())
    confirm = next_action(gauntlet_world)
    correction = "No, the first is a risk I accept: it is rare in practice."
    answer_ask(gauntlet_world, confirm, "reply", correction)

    worker = read_as(gauntlet_world, reading(
        {"change": 1, "settlement": "accept-risk", "reason": "it is rare in practice"}))

    assert Path(worker["inputs"]["answer_file"]).read_text(encoding="utf-8") == correction
    again = next_action(gauntlet_world)
    assert (again["action"], again["step"]) == ("ask", "confirm")
    settlements = gw.read_settlements(gauntlet_world.run_root())
    assert settlements[1] == {"settlement": "accept-risk", "reason": "it is rare in practice"}
    assert settlements[2] == {"settlement": "recommend"}
    assert SETTLED["edits"][0]["before"] not in message_of(again)
    assert [e["step"] for e in gauntlet_world.log("step-entered")][-4:] == ["confirm", "read", "settle", "confirm"]


def test_a_reading_that_quotes_words_the_operator_never_said_is_refused_by_the_engine_and_the_reader_retried(
    gauntlet_world, lore
):
    action, _ = at_the_stop(gauntlet_world, lore, TWO_CHANGES)
    answer_ask(gauntlet_world, action, "reply", "Take both as you recommend.")

    read_as(gauntlet_world, reading({"change": 1, "settlement": "dispute", "reason": "I never said this"}),
            expect="failed")

    verdicts = [e for e in gauntlet_world.log("attempt-verdict") if e["step"] == "read"]
    assert [(v["data"]["verdict"], v["data"]["reason"]) for v in verdicts] == [("failed", "quote-not-in-words")]
    retry = next_action(gauntlet_world)
    assert (retry["action"], retry["step"], retry["inputs"]["previous_failure"]["reason_code"]) == (
        "worker", "read", "quote-not-in-words")


def test_a_reading_that_no_longer_holds_when_it_is_settled_sends_the_operator_back_to_the_stop_saying_so(
    gauntlet_world, lore
):
    action, shown = at_the_stop(gauntlet_world, lore, TWO_CHANGES)
    answer_ask(gauntlet_world, action, "reply", "Take both as you recommend.")
    worker = read_as(gauntlet_world, settled_both())
    (Path(worker["inputs"]["attempt_dir"]) / "reading.json").write_text(
        json.dumps(reading({"change": 7, "settlement": "recommend"})), encoding="utf-8")

    again = next_action(gauntlet_world)

    assert (again["action"], again["step"]) == ("ask", "direction")
    assert "unknown-change" in message_of(again) and message_of(again) != shown
    assert not (gauntlet_world.run_root() / gw.SETTLEMENTS_FILE).exists()


def test_a_stored_answer_changed_after_it_was_recorded_stops_the_settle_step_and_stores_nothing(
    gauntlet_world, lore, capsys
):
    action, _ = at_the_stop(gauntlet_world, lore, TWO_CHANGES)
    answer_ask(gauntlet_world, action, "reply", "Take both as you recommend.")
    read_as(gauntlet_world, settled_both(), expect="valid")
    root = gauntlet_world.run_root()
    next(root.glob("answers/*")).write_text("Take neither.", encoding="utf-8")
    capsys.readouterr()

    code = gauntlet_steps.main(["--repo", str(gauntlet_world.repo), "--run", gauntlet_world.run, "--step", "settle",
                                "--spec", SPEC, "--vault", str(gauntlet_world.vault)], runner=lore,
                               env=gauntlet_world.env)

    assert code == 2 and "stored-file-tampered" in capsys.readouterr().err
    assert not (root / gw.SETTLEMENTS_FILE).exists()


def test_a_confirmation_with_the_spec_changed_since_the_stop_was_shown_offers_no_body(gauntlet_world, lore):
    action, _ = at_the_stop(gauntlet_world, lore, TWO_CHANGES)
    answer_ask(gauntlet_world, action, "reply", "Take both as you recommend.")
    seed = json.loads(lore(["record", "show", "--json", f"spec/{SPEC}"]).stdout)
    updated = lore(["record", "update", f"spec/{SPEC}", "--base", seed["revision"]], seed["body"] + "\nMore.\n")
    assert updated.returncode == 0
    read_as(gauntlet_world, settled_both())

    confirm = next_action(gauntlet_world)

    assert (confirm["action"], confirm["step"]) == ("ask", "confirm")
    assert gw.HEAD_BLOCKED in message_of(confirm) and "`approve`" not in section(message_of(confirm), gw.HEAD_CHOICES)


def test_the_confirm_stop_prints_in_full_with_no_page_and_records_nothing(gauntlet_world, lore, capsys):
    action, _ = at_the_stop(gauntlet_world, lore, TWO_CHANGES)
    answer_ask(gauntlet_world, action, "reply", "Take both as you recommend.")
    read_as(gauntlet_world, settled_both())
    confirm = next_action(gauntlet_world)
    root = gauntlet_world.run_root()
    anchor = (root / "direction-stop.json").read_text()
    capsys.readouterr()

    code = gauntlet_steps.gauntlet_render.main(
        ["--repo", str(gauntlet_world.repo), "--run", gauntlet_world.run, "--step", "confirm", "--spec", SPEC,
         "--vault", str(gauntlet_world.vault), "--full"], runner=lore, env=gauntlet_world.env)

    assert code == 0 and capsys.readouterr().out == message_of(confirm)
    assert (root / "direction-stop.json").read_text() == anchor


@pytest.mark.parametrize("heading", ["## Waiting", "## Human-only Approvals", "## Gauntlet"])
def test_an_accepted_edit_inside_a_section_a_script_owns_is_not_applied_and_nothing_is_offered(heading):
    body = BODY + f"\n{heading}\n\n- an entry a script wrote\n"
    owned = {"before": "- an entry a script wrote", "after": "- an entry the review rewrote"}

    result = plan([revisiting(1, [owned])], {1: RECOMMEND}, body=body)

    assert result.unapplied == (1,) and (result.body, result.confirmable) == (None, False)


def test_control_and_format_characters_in_the_operators_decision_are_dropped_before_it_is_written():
    words = "Keep\u202e it\u200b as\x07 it is"

    result = plan([one(1)], {1: {"settlement": "own-words", "decision": words}})

    added = decisions_gate.parse_decisions(result.body)[-1]
    assert added.wording == "Keep it as it is"
