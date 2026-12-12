"""gauntlet_judge.py: the file check the judge worker's judgement.json must pass, the numbering script that gives each
design change the number it keeps across rounds, and the judge step in the shipped gauntlet step file.

The check is driven through its `check_file` entry, the one the run engine calls (with the run directory, whose
judge-inputs.json holds the spec and the reviewers' reports it judges against). Numbering is driven through
`assign_numbers` and `number` over hand-built run directories, and the step file through the real engine with the
walk helper of test_gauntlet_steps.py.
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_gauntlet_prepare import NO_DECISIONS
from test_gauntlet_steps import (  # noqa: F401
    JUDGED_DOC,
    STUB_REPORTS,
    gauntlet_world,
    lore,
    load,
    walk,
)
from test_spec_parts import seed_spec, spec_body

SCRIPTS = Path(__file__).resolve().parents[1] / "plugins" / "craft" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import gauntlet_judge  # noqa: E402
import gauntlet_steps  # noqa: E402

SPEC = "the-spec"
TOKEN = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
BODY = (
    "# The spec\n\n## Problem\n\nHere a tool is slow and a tool is hard to read.\n\n## Decisions\n\n"
    "- **D1.** The summary is written to out/summary.json -> AC1\n"
    "- **D2.** Retries stop after three tries (see AC2) -> AC2\n\n## Acceptance Criteria\n\n"
    "- **AC1.** The command writes its summary. *Verified by: automated assertion.*\n"
)
QUOTE = "The summary is written to out/summary.json"
DIRECTION_TAGS = [
    "problem", "objectives", "non-goals", "decisions", "criterion-added", "criterion-removed", "direction"
]


def finding(reviewer, number, severity="Important"):
    return {"id": f"F{number}", "source": reviewer, "severity": severity, "text": f"{reviewer} found a gap"}


REPORTS = [
    {"reviewer": "facts", "confidence": "high: read it",
     "findings": [finding("facts", 1), finding("facts", 2, "Minor")]},
    {"reviewer": "builder", "confidence": "high: read it", "findings": [finding("builder", 1, "Minor")]},
    {"reviewer": "attacker", "confidence": "high: read it",
     "findings": [{**finding("attacker", 1, "Critical"), "security": True}, finding("attacker", 2, "Minor")]},
]
JUDGE_INPUTS = {
    "spec": SPEC, "title": "The spec", "body": BODY, "notes": [], "gate_lines": [],
    "maturity": {"level": "production", "basis": "stamp", "block": "the block"},
    "reports": REPORTS, "failed": ["premise"],
}


def ref(finding_id, touches="decisions"):
    return {"id": finding_id, "touches": touches}


def change(**over):
    base = {
        "heading": "Keep the summary file where the design settled it", "kind": "revisits",
        "does": "Moves nothing: the summary stays in one named file.", "why": "Readers of the summary depend on it.",
        "quote": QUOTE, "recommendation": "Keep the file where it is.", "reason": "Moving it breaks every reader.",
        "edits": [{"before": "is hard to read", "after": "is hard to follow"}],
        "findings": [ref("facts:F1")],
    }
    return {**base, **over}


def open_change(finding_id, **over):
    made = change(
        heading="Decide how the leaked value is handled", kind="decides", findings=[ref(finding_id)],
        does="Settles what the tool does with a value it should not print.", why="Today the value reaches a log.",
        options=[{"text": "Redact the value", "cost": "One extra pass", "recommended": True},
                 {"text": "Drop the field", "cost": "Readers lose the field"}],
        recommendation="Redact the value.", reason="It keeps the field and closes the leak.", edits=[],
        reasoning="A secret reaches a log, and anyone with log access can read it; redacting closes it.", **over,
    )
    del made["quote"]
    return made


def judgement() -> dict:
    return {"design_changes": [change(), open_change("attacker:F1"), open_change("attacker:F2")],
            "fine": [ref("facts:F2", "wording"), ref("builder:F1", "wording")]}


def edited(mutate) -> dict:
    doc = copy.deepcopy(judgement())
    mutate(doc)
    return doc


def make_run(tmp_path, held=None) -> Path:
    root = tmp_path / "run"
    (root / "attempt").mkdir(parents=True, exist_ok=True)
    (root / "judge-inputs.json").write_text(json.dumps(JUDGE_INPUTS), encoding="utf-8")
    if held is not None:
        doc = {"judgement": "earlier", "design_changes": [{"number": n} for n in held]}
        (root / "design-changes.json").write_text(json.dumps(doc), encoding="utf-8")
    return root


def check(tmp_path, doc, held=None, run=True):
    root = make_run(tmp_path, held)
    path = root / "attempt" / "judgement.json"
    path.write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")
    return gauntlet_judge.check_file(path, run_dir=root if run else None)


# -- what holds ------------------------------------------------------------------------------------------------


def test_a_judgement_that_places_every_finding_once_holds(tmp_path):
    assert check(tmp_path, judgement()) is None


def test_a_judgement_with_every_finding_in_the_fine_list_and_no_design_change_holds(tmp_path):
    fine = [ref(f"{r['reviewer']}:{f['id']}", "wording") for r in REPORTS for f in r["findings"]
            if r["reviewer"] != "attacker"]
    assert check(tmp_path, {"design_changes": [open_change("attacker:F1"), open_change("attacker:F2")],
                            "fine": fine}) is None


def test_a_judgement_checked_with_no_run_directory_is_refused_for_want_of_the_inputs(tmp_path):
    found = check(tmp_path, judgement(), run=False)

    assert found is not None and found[0] == "inputs-missing"


# -- (1) the attacker lens: every finding its own design change ---------------------------------------------------


ATTACKER_BAD = {
    "an-attacker-finding-merged-with-another-finding": (
        lambda d: d["design_changes"][1]["findings"].append(ref("builder:F1")) or d["fine"].pop(),
        "attacker-not-alone"),
    "an-attacker-finding-merged-with-the-other-attacker-finding": (
        lambda d: (d["design_changes"][1]["findings"].append(ref("attacker:F2")), d["design_changes"].pop()),
        "attacker-not-alone"),
    "an-attacker-finding-left-in-the-fine-list": (
        lambda d: (d["design_changes"].pop(), d["fine"].append(ref("attacker:F2", "wording"))),
        "attacker-in-fine-list"),
    "an-attacker-design-change-with-no-reasoning": (lambda d: d["design_changes"][1].pop("reasoning"), "no-reasoning"),
    "an-attacker-design-change-with-blank-reasoning": (
        lambda d: d["design_changes"][1].update(reasoning="  "), "no-reasoning"),
}


@pytest.mark.parametrize("break_it, code", ATTACKER_BAD.values(), ids=ATTACKER_BAD)
def test_an_attacker_finding_that_is_not_its_own_design_change_with_its_full_reasoning_is_refused(
    tmp_path, break_it, code
):
    found = check(tmp_path, edited(break_it))

    assert found is not None and found[0] == code and found[1]
    assert gauntlet_judge.REMEDIES[code]


def test_a_minor_attacker_finding_tagged_wording_still_holds_as_its_own_design_change(tmp_path):
    assert check(tmp_path, edited(lambda d: d["design_changes"][2]["findings"][0].update(touches="wording"))) is None


# -- (2) the direction test and the one place of every finding ------------------------------------------------------


@pytest.mark.parametrize("tag", DIRECTION_TAGS)
def test_a_finding_that_meets_the_direction_test_may_not_stay_in_the_fine_list(tmp_path, tag):
    doc = edited(lambda d: d["fine"][0].update(touches=tag))

    found = check(tmp_path, doc)

    assert found is not None and found[0] == "direction-in-fine-list"


@pytest.mark.parametrize("tag", DIRECTION_TAGS)
def test_a_finding_that_meets_the_direction_test_holds_as_a_design_change_whatever_its_severity(tmp_path, tag):
    assert check(tmp_path, edited(lambda d: d["design_changes"][0]["findings"][0].update(touches=tag))) is None


def test_a_finding_tagged_wording_only_may_not_become_a_design_change(tmp_path):
    found = check(tmp_path, edited(lambda d: d["design_changes"][0]["findings"][0].update(touches="wording")))

    assert found is not None and found[0] == "wording-as-design-change"


PLACEMENT_BAD = {
    "a-finding-in-no-list": (lambda d: d["fine"].pop(), "unplaced-finding"),
    "a-finding-in-the-fine-list-and-a-design-change": (
        lambda d: d["fine"].append(ref("facts:F1", "wording")), "repeated-finding"),
    "a-finding-in-two-design-changes": (
        lambda d: d["design_changes"][2]["findings"].append(ref("facts:F1")), "repeated-finding"),
    "a-finding-twice-in-the-fine-list": (lambda d: d["fine"].append(copy.deepcopy(d["fine"][0])), "repeated-finding"),
    "a-finding-no-reviewer-reported": (lambda d: d["fine"].append(ref("premise:F1", "wording")), "unknown-finding"),
    "a-finding-id-in-lowercase": (lambda d: d["fine"][0].update(id="facts:f2"), "unknown-finding"),
    "a-finding-id-that-is-not-a-string": (lambda d: d["fine"][0].update(id=7), "bad-type"),
    "a-tag-outside-the-vocabulary": (lambda d: d["fine"][0].update(touches="style"), "bad-touches"),
}


@pytest.mark.parametrize("break_it, code", PLACEMENT_BAD.values(), ids=PLACEMENT_BAD)
def test_a_judgement_that_does_not_place_every_finding_exactly_once_is_refused(tmp_path, break_it, code):
    found = check(tmp_path, edited(break_it))

    assert found is not None and found[0] == code


# -- (3) kinds: a quote for a revisit, options for an open item ---------------------------------------------------


KIND_BAD = {
    "a-revisit-with-no-quote": (lambda d: d["design_changes"][0].pop("quote"), "no-quote"),
    "a-revisit-whose-quote-is-paraphrased": (
        lambda d: d["design_changes"][0].update(quote="The summary goes to out/summary.json"), "quote-not-in-spec"),
    "a-kind-that-is-neither-revisits-nor-decides": (lambda d: d["design_changes"][0].update(kind="other"), "bad-kind"),
    "an-open-item-with-one-option": (lambda d: d["design_changes"][1]["options"].pop(), "bad-options"),
    "an-open-item-with-no-option-marked-recommended": (
        lambda d: d["design_changes"][1]["options"][0].update(recommended=False), "bad-options"),
    "an-open-item-with-two-options-marked-recommended": (
        lambda d: d["design_changes"][1]["options"][1].update(recommended=True), "bad-options"),
    "an-option-with-no-cost": (lambda d: d["design_changes"][1]["options"][1].pop("cost"), "bad-options"),
    "an-option-with-a-blank-cost": (lambda d: d["design_changes"][1]["options"][1].update(cost=" "), "bad-options"),
    "an-item-with-no-recommendation": (lambda d: d["design_changes"][0].pop("recommendation"), "no-recommendation"),
    "an-item-with-a-blank-reason": (lambda d: d["design_changes"][0].update(reason=" "), "no-recommendation"),
}


@pytest.mark.parametrize("break_it, code", KIND_BAD.values(), ids=KIND_BAD)
def test_a_design_change_that_breaks_its_kinds_rules_is_refused(tmp_path, break_it, code):
    found = check(tmp_path, edited(break_it))

    assert found is not None and found[0] == code


# -- (4) the message fields hold no finding identifier and no criterion number ------------------------------------


@pytest.mark.parametrize("field", ["heading", "does", "why"])
@pytest.mark.parametrize("text", ["the gap F3 raised", "see attacker:F1 for it", "AC4 says otherwise",
                                  "ac12 is wrong", "criterion 2 is vague", "Criteria 3 conflict"])
def test_message_text_naming_a_finding_identifier_or_a_criterion_number_is_refused(tmp_path, field, text):
    found = check(tmp_path, edited(lambda d: d["design_changes"][0].update({field: text})))

    assert found is not None and found[0] == "identifier-in-message" and field in found[1]


SHOWN_TEXTS = {
    "recommendation": (lambda d, t: d["design_changes"][0].update(recommendation=t), "recommendation"),
    "reason": (lambda d, t: d["design_changes"][0].update(reason=t), "reason"),
    "reasoning": (lambda d, t: d["design_changes"][1].update(reasoning=t), "reasoning"),
    "option-text": (lambda d, t: d["design_changes"][1]["options"][0].update(text=t), "option 1's text"),
    "option-cost": (lambda d, t: d["design_changes"][1]["options"][1].update(cost=t), "option 2's cost"),
}


@pytest.mark.parametrize("field", SHOWN_TEXTS)
@pytest.mark.parametrize("text", ["the gap F3 raised", "AC4 says otherwise", "criterion 2 is vague"])
def test_the_recommendation_reason_reasoning_and_option_texts_the_stop_shows_hold_no_identifier_either(
    tmp_path, field, text
):
    put, named = SHOWN_TEXTS[field]

    found = check(tmp_path, edited(lambda d: put(d, text)))

    assert found is not None and found[0] == "identifier-in-message" and named in found[1]


def test_a_quote_that_holds_a_criterion_number_is_refused_so_the_judge_retries_with_the_criterion_in_words(tmp_path):
    quote = "Retries stop after three tries (see AC2)"
    assert quote in BODY

    found = check(tmp_path, edited(lambda d: d["design_changes"][0].update(quote=quote)))

    assert found is not None and found[0] == "identifier-in-message" and "quote" in found[1]


@pytest.mark.parametrize(
    "text", ["the BF2 board and the ABAC1 module", "the F key and the ACID rules", "a safe 4 users rule"]
)
def test_message_text_that_only_resembles_an_identifier_holds(tmp_path, text):
    assert check(tmp_path, edited(lambda d: d["design_changes"][0].update(heading=text))) is None


def test_a_heading_holding_a_credential_is_refused_as_unsafe_text(tmp_path):
    found = check(tmp_path, edited(lambda d: d["design_changes"][0].update(heading=f"leaked {TOKEN}")))

    assert found is not None and found[0] == "unsafe-text"


# -- (5) edits: the before text occurs in the spec exactly once ---------------------------------------------------


EDIT_BAD = {
    "a-before-text-the-spec-does-not-hold": (
        lambda d: d["design_changes"][0]["edits"][0].update(before="is easy to read"), "edit-not-found"),
    "a-before-text-the-spec-holds-twice": (
        lambda d: d["design_changes"][0]["edits"][0].update(before="a tool"), "edit-ambiguous"),
    "an-empty-before-text": (lambda d: d["design_changes"][0]["edits"][0].update(before=""), "edit-not-found"),
    "an-edit-with-no-after-text": (lambda d: d["design_changes"][0]["edits"][0].pop("after"), "bad-keys"),
}


@pytest.mark.parametrize("break_it, code", EDIT_BAD.values(), ids=EDIT_BAD)
def test_an_edit_whose_before_text_is_not_found_exactly_once_in_the_spec_is_refused(tmp_path, break_it, code):
    found = check(tmp_path, edited(break_it))

    assert found is not None and found[0] == code


def test_an_edit_spanning_lines_of_the_spec_holds(tmp_path):
    span = {"before": "## Problem\n\nHere a tool is slow", "after": "## Problem\n\nThe tool is slow"}

    assert check(tmp_path, edited(lambda d: d["design_changes"][0].update(edits=[span]))) is None


OWNED = {
    "waiting": "## Waiting\n\n- **AC1.** set aside \u2014 waits on: the new viewer\n",
    "human-only-approvals": "## Human-only Approvals\n\n- **AC1** \u2014 approved \u2014 abc123\n",
    "gauntlet": "## Gauntlet\n\n- Spec review (gauntlet, 2026-01-01): reviewers that reported: facts.\n",
}


@pytest.mark.parametrize("section", OWNED.values(), ids=OWNED)
def test_an_edit_inside_a_section_a_script_owns_is_refused(tmp_path, section):
    root = make_run(tmp_path)
    inputs = {**JUDGE_INPUTS, "body": BODY + "\n" + section}
    (root / "judge-inputs.json").write_text(json.dumps(inputs), encoding="utf-8")
    owned_line = section.splitlines()[2]
    doc = edited(lambda d: d["design_changes"][0].update(
        edits=[{"before": owned_line, "after": owned_line + " and more"}]))
    path = root / "attempt" / "judgement.json"
    path.write_text(json.dumps(doc), encoding="utf-8")

    found = gauntlet_judge.check_file(path, run_dir=root)

    assert found is not None and found[0] == "edit-in-owned-section"


def test_a_reasoning_holding_a_credential_is_refused_as_unsafe_text(tmp_path):
    found = check(tmp_path, edited(lambda d: d["design_changes"][1].update(
        reasoning=f"A secret reaches a log, so the key {TOKEN} is exposed and anyone with log access can read it.")))

    assert found is not None and found[0] == "unsafe-text"


# -- the file itself --------------------------------------------------------------------------------------------


FILE_BAD = {
    "an-unknown-top-level-key": (edited(lambda d: d.update(extra="x")), "bad-keys"),
    "an-unknown-design-change-key": (edited(lambda d: d["design_changes"][0].update(extra="x")), "bad-keys"),
    "a-design-change-list-that-is-not-a-list": (edited(lambda d: d.update(design_changes="none")), "bad-type"),
    "a-design-change-that-is-not-an-object": (edited(lambda d: d["design_changes"].append("x")), "bad-keys"),
    "a-finding-entry-that-is-not-an-object": (edited(lambda d: d["fine"].append("facts:F2")), "bad-keys"),
    "a-heading-that-is-not-a-string": (edited(lambda d: d["design_changes"][0].update(heading=3)), "bad-type"),
    "a-heading-over-one-line": (edited(lambda d: d["design_changes"][0].update(heading="two\nlines")), "unsafe-text"),
    "a-file-that-is-not-one-object": ("[1, 2]", "file-not-readable"),
    "a-file-that-is-not-json": ("{not json", "file-not-readable"),
}


@pytest.mark.parametrize("doc, code", FILE_BAD.values(), ids=FILE_BAD)
def test_a_judgement_file_that_breaks_the_shape_fails_with_a_code_the_run_names_to_the_worker(tmp_path, doc, code):
    found = check(tmp_path, doc)

    assert found is not None and found[0] == code and found[1]
    assert gauntlet_judge.REMEDIES[code]


# -- (6) numbering ------------------------------------------------------------------------------------------------


def test_a_first_round_numbers_the_design_changes_one_to_n_in_order():
    assert gauntlet_judge.assign_numbers([], [{}, {}, {}]) == [1, 2, 3]


def test_a_later_round_keeps_the_number_of_a_design_change_that_returns_as_the_same_one():
    assert gauntlet_judge.assign_numbers([1, 2], [{"same_as": 2}, {"same_as": 1}]) == [2, 1]


def test_a_new_design_change_takes_the_next_number_after_the_highest_ever_held_not_a_gap():
    assert gauntlet_judge.assign_numbers([1, 2, 5], [{}, {"same_as": 2}, {}]) == [6, 2, 7]


def test_a_same_as_naming_no_held_number_is_refused(tmp_path):
    found = check(tmp_path, edited(lambda d: d["design_changes"][0].update(same_as=4)), held=[1, 2])

    assert found is not None and found[0] == "bad-same-as"


def test_a_same_as_in_a_first_round_with_nothing_held_is_refused(tmp_path):
    found = check(tmp_path, edited(lambda d: d["design_changes"][0].update(same_as=1)))

    assert found is not None and found[0] == "bad-same-as"


def test_two_design_changes_naming_the_same_held_number_are_refused(tmp_path):
    def both(d):
        d["design_changes"][0]["same_as"] = 1
        d["design_changes"][1]["same_as"] = 1

    found = check(tmp_path, edited(both), held=[1])

    assert found is not None and found[0] == "bad-same-as"


@pytest.mark.parametrize("value", ["1", 1.5, True, 0, -1])
def test_a_same_as_that_is_not_a_positive_whole_number_is_refused_not_crashed_on(tmp_path, value):
    found = check(tmp_path, edited(lambda d: d["design_changes"][0].update(same_as=value)), held=[1])

    assert found is not None and found[0] in {"bad-same-as", "bad-type"}


def test_a_same_as_naming_a_held_number_holds(tmp_path):
    assert check(tmp_path, edited(lambda d: d["design_changes"][0].update(same_as=2)), held=[1, 2]) is None


def attempt_with(tmp_path, doc, name="attempt-1") -> Path:
    folder = tmp_path / "run" / "steps" / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "judgement.json").write_text(json.dumps(doc), encoding="utf-8")
    return folder


def held_doc(root) -> dict:
    return json.loads((root / "design-changes.json").read_text(encoding="utf-8"))


def test_number_writes_the_numbered_design_changes_into_the_run_directory(tmp_path):
    root = make_run(tmp_path)
    folder = attempt_with(tmp_path, judgement())

    outcome, fields = gauntlet_judge.number(root, folder)

    held = held_doc(root)
    assert (outcome, fields["numbers"]) == ("numbered", ["1", "2", "3"])
    assert [c["number"] for c in held["design_changes"]] == [1, 2, 3]
    assert [c["heading"] for c in held["design_changes"]] == [c["heading"] for c in judgement()["design_changes"]]


def test_number_run_again_over_the_same_judgement_keeps_the_numbers_it_gave(tmp_path):
    root = make_run(tmp_path)
    folder = attempt_with(tmp_path, judgement())
    gauntlet_judge.number(root, folder)

    outcome, fields = gauntlet_judge.number(root, folder)

    assert (outcome, fields["numbers"]) == ("numbered", ["1", "2", "3"])
    assert [c["number"] for c in held_doc(root)["design_changes"]] == [1, 2, 3]


def test_a_later_round_keeps_held_numbers_for_returning_changes_and_numbers_a_new_one_after_them(tmp_path):
    root = make_run(tmp_path)
    gauntlet_judge.number(root, attempt_with(tmp_path, judgement()))
    later = edited(lambda d: (d["design_changes"][0].update(same_as=1), d["design_changes"][1].update(same_as=2),
                              d["design_changes"][2].update(heading="A change nobody had held")))

    outcome, fields = gauntlet_judge.number(root, attempt_with(tmp_path, later, "attempt-2"))

    assert (outcome, fields["numbers"]) == ("numbered", ["1", "2", "4"])
    assert sorted(c["number"] for c in held_doc(root)["design_changes"]) == [1, 2, 3, 4]


def test_number_refuses_and_writes_nothing_when_the_judgement_does_not_hold(tmp_path):
    root = make_run(tmp_path)
    folder = attempt_with(tmp_path, edited(lambda d: d["fine"].pop()))

    outcome, fields = gauntlet_judge.number(root, folder)

    assert (outcome, fields["reason-code"]) == ("refused", ["unplaced-finding"])
    assert fields["remedy"]
    assert not (root / "design-changes.json").exists()


def test_number_refuses_when_the_run_holds_no_judge_inputs(tmp_path):
    root = tmp_path / "run"
    root.mkdir()
    folder = attempt_with(tmp_path, judgement())

    outcome, fields = gauntlet_judge.number(root, folder)

    assert (outcome, fields["reason-code"]) == ("refused", ["inputs-missing"])


# -- (7) and (8): the judge step in the shipped step file, through the real engine ----------------------------------


def test_the_judge_is_one_worker_step_holding_neither_a_shell_nor_the_agent_tool_and_routes_through_numbering():
    loaded = load()

    judge = loaded["judge"]
    assert judge["kind"] == "worker" and judge["branches"] is None
    assert judge["tools"] and not {"Bash", "Agent"} & set(judge["tools"])
    assert loaded["collect"]["outcomes"]["collected"] == "judge"
    assert judge["outcomes"] == {"judged": "number"}
    assert judge["file_checks"] == {"judgement.json": "gauntlet_judge"}
    assert loaded["number"]["outcomes"] == {"numbered": "direction", "refused": "refused"}
    assert set(gauntlet_steps.OUTCOMES["number"]) == {"numbered", "refused"}


def test_the_judge_is_handed_only_what_a_reviewer_is_and_no_answer_or_item_from_the_session(gauntlet_world, lore):
    seed_spec(lore, SPEC, spec_body() + NO_DECISIONS, status="draft")
    actions: list[dict] = []

    end, seen = walk(gauntlet_world, actions=actions)

    judge = [a for a in actions if a["step"] == "judge"]
    reviewer = next(a for a in actions if a["step"] == "facts")
    assert len(judge) == 1
    assert set(judge[0]["inputs"]) == set(reviewer["inputs"])
    assert not {"answer_file", "answer_kind", "item", "previous_failure"} & set(judge[0]["inputs"])
    assert end["step"] == "end"
    assert seen[-14:] == ["collect", "judge", "number", "direction", "read", "settle", "confirm", "write",
                          "fine-inputs", "fine", "sift", "fine-stop", "accept", "end"]


@pytest.fixture
def numbered(monkeypatch):
    """What each number step returned and the design-changes file's text as it stood then."""
    seen: list[SimpleNamespace] = []
    real = gauntlet_judge.number

    def number(run_dir, folder):
        outcome, fields = real(run_dir, folder)
        path = run_dir / gauntlet_judge.HELD_FILE
        seen.append(SimpleNamespace(outcome=outcome, fields=fields,
                                    held=json.loads(path.read_text(encoding="utf-8")) if path.exists() else None))
        return outcome, fields

    monkeypatch.setattr(gauntlet_judge, "number", number)
    return seen


def test_the_judgement_the_judge_leaves_is_numbered_into_the_runs_design_changes(gauntlet_world, lore, numbered):
    seed_spec(lore, SPEC, spec_body() + NO_DECISIONS, status="draft")

    walk(gauntlet_world)

    assert numbered[0].outcome == "numbered" and numbered[0].fields["numbers"] == ["1"]
    assert [c["findings"][0]["id"] for c in numbered[0].held["design_changes"]] == ["attacker:F1"]


def test_a_judgement_failing_the_check_is_refused_by_the_engine_the_judge_is_retried_and_the_run_parks(
    gauntlet_world, lore
):
    seed_spec(lore, SPEC, spec_body() + NO_DECISIONS, status="draft")
    broken = copy.deepcopy(JUDGED_DOC)
    broken["fine"].append(broken["design_changes"].pop()["findings"][0] | {"touches": "wording"})

    end, seen = walk(gauntlet_world,
                     reports={**STUB_REPORTS, "judge": ("judged", {"judgement.json": broken}, "failed")},
                     parks=True)

    verdicts = [e for e in gauntlet_world.log("attempt-verdict") if e["step"] == "judge"]
    assert {(v["data"]["verdict"], v["data"]["reason"]) for v in verdicts} == {("failed", "attacker-in-fine-list")}
    assert {1, 2} <= {v["attempt"] for v in verdicts}
    assert end["action"] == "park" and end["step"] == "judge"
    assert seen[-1] == "judge"
