"""gauntlet_findings.py: the findings file check each gauntlet reviewer's report must pass, and the collect step that
turns the reviewers' accepted reports into the one file the judge reads.

The check is driven through its `check_file` entry, the one the run engine calls; collect is driven through its
`collect` function over a hand-built run directory, since the walk tests in test_gauntlet_steps.py cover it through
the real engine.
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "plugins" / "craft" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import gauntlet_findings  # noqa: E402
import gauntlet_prepare  # noqa: E402

TOKEN = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
REVIEWER = "attacker"


def findings_doc(reviewer=REVIEWER, findings=None) -> dict:
    found = [{"id": "F1", "source": reviewer, "severity": "Important", "text": "A thing the spec leaves open."}]
    return {"reviewer": reviewer, "findings": found if findings is None else findings, "confidence": "high: read it"}


def write(tmp_path, doc, name="findings.json") -> Path:
    path = tmp_path / name
    path.write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")
    return path


def edited(mutate) -> dict:
    doc = copy.deepcopy(findings_doc())
    mutate(doc)
    return doc


def test_a_findings_file_of_a_known_reviewer_holds(tmp_path):
    assert gauntlet_findings.check_file(write(tmp_path, findings_doc())) is None


def test_a_reviewer_that_found_nothing_holds_with_an_empty_list(tmp_path):
    assert gauntlet_findings.check_file(write(tmp_path, findings_doc(findings=[]))) is None


def test_an_attacker_finding_marked_as_security_holds(tmp_path):
    marked = findings_doc(findings=[{"id": "F1", "source": "attacker", "severity": "Critical", "security": True,
                                     "text": "A secret reaches a log."}])

    assert gauntlet_findings.check_file(write(tmp_path, marked)) is None


BAD_FILES = {
    "an-unknown-top-level-key": (edited(lambda d: d.update(extra="x")), "bad-keys"),
    "an-unknown-finding-key": (edited(lambda d: d["findings"][0].update(extra="x")), "bad-keys"),
    "a-finding-with-no-source": (edited(lambda d: d["findings"][0].pop("source")), "no-source"),
    "a-finding-with-a-blank-source": (edited(lambda d: d["findings"][0].update(source=" ")), "no-source"),
    "a-finding-with-no-text": (edited(lambda d: d["findings"][0].pop("text")), "no-text"),
    "a-finding-with-blank-text": (edited(lambda d: d["findings"][0].update(text="  ")), "no-text"),
    "a-source-that-is-not-the-files-reviewer": (edited(lambda d: d["findings"][0].update(source="builder")),
                                                "source-mismatch"),
    "a-reviewer-that-is-not-one-of-the-eight": (edited(lambda d: d.update(reviewer="synthesizer")), "bad-reviewer"),
    "a-security-finding-from-another-lens": (
        edited(lambda d: (d.update(reviewer="builder"),
                          d["findings"][0].update(source="builder", security=True))), "security-not-attacker"),
    "a-security-mark-that-is-not-a-boolean": (edited(lambda d: d["findings"][0].update(security="yes")), "bad-type"),
    "a-severity-outside-the-three": (edited(lambda d: d["findings"][0].update(severity="Blocker")), "bad-severity"),
    "a-repeated-finding-id": (edited(lambda d: d["findings"].append(copy.deepcopy(d["findings"][0]))), "bad-id"),
    "a-finding-id-not-numbered-f-n": (edited(lambda d: d["findings"][0].update(id="1")), "bad-id"),
    "a-findings-list-that-is-not-a-list": (edited(lambda d: d.update(findings="none")), "bad-type"),
    "text-over-one-line": (edited(lambda d: d["findings"][0].update(text="two\nlines")), "unsafe-text"),
    "text-holding-a-credential": (edited(lambda d: d["findings"][0].update(text=f"leaked {TOKEN}")), "unsafe-text"),
    "a-blank-confidence": (edited(lambda d: d.update(confidence=" ")), "bad-type"),
    "a-file-that-is-not-one-object": ("[1, 2]", "file-not-readable"),
    "a-file-that-is-not-json": ("{not json", "file-not-readable"),
}


@pytest.mark.parametrize("doc, code", BAD_FILES.values(), ids=BAD_FILES)
def test_a_findings_file_that_breaks_the_shape_fails_with_a_code_the_run_names_to_the_worker(tmp_path, doc, code):
    found = gauntlet_findings.check_file(write(tmp_path, doc))

    assert found is not None and found[0] == code and found[1]
    assert gauntlet_findings.REMEDIES[code]


# -- collect ---------------------------------------------------------------------------------------------------


OPERATOR_WORDS = "OPERATOR-WORDS-the-operator-typed-this"


def run_dir_with_inputs(tmp_path) -> Path:
    root = tmp_path / "run"
    (root / "answers").mkdir(parents=True)
    (root / "answers" / "0001-reply.txt").write_text(OPERATOR_WORDS, encoding="utf-8")
    inputs = {"spec": "the-spec", "title": "The spec", "revision": "r1", "body": "# The spec\n\nA body.",
              "notes": ["a note"], "ready_lines": ["ready-refusal: ready-no-class"],
              "decision_lines": ["decisions-check: ok"],
              "maturity": {"level": "production", "basis": "stamp", "block": "the calibration block"}}
    assert set(inputs) == set(gauntlet_prepare.INPUT_KEYS)
    (root / gauntlet_prepare.INPUTS_FILE).write_text(json.dumps(inputs), encoding="utf-8")
    return root


def attempt_folder(tmp_path, reviewer, doc=None) -> Path:
    folder = tmp_path / "attempts" / reviewer
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "findings.json").write_text(json.dumps(doc or findings_doc(reviewer)), encoding="utf-8")
    return folder


def accepted_for(tmp_path, reviewers) -> dict:
    return {name: attempt_folder(tmp_path, name) for name in reviewers}


def test_collect_writes_judge_inputs_holding_exactly_what_the_scripts_wrote(tmp_path):
    root = run_dir_with_inputs(tmp_path)
    reviewers = gauntlet_findings.REVIEWERS[:3]

    outcome, fields = gauntlet_findings.collect(root, accepted_for(tmp_path, reviewers))

    text = (root / gauntlet_findings.JUDGE_INPUTS_FILE).read_text(encoding="utf-8")
    doc = json.loads(text)
    assert outcome == "collected"
    assert set(doc) == set(gauntlet_findings.JUDGE_KEYS)
    assert (doc["spec"], doc["title"], doc["body"]) == ("the-spec", "The spec", "# The spec\n\nA body.")
    assert doc["gate_lines"] == ["ready-refusal: ready-no-class", "decisions-check: ok"]
    assert doc["maturity"] == {"level": "production", "basis": "stamp", "block": "the calibration block"}
    assert doc["notes"] == ["a note"]
    assert [r["reviewer"] for r in doc["reports"]] == list(reviewers)
    assert doc["reports"][0]["findings"] == findings_doc(reviewers[0])["findings"]
    assert doc["failed"] == list(gauntlet_findings.REVIEWERS[3:])
    assert OPERATOR_WORDS not in text


def test_collect_hands_the_judge_the_design_changes_held_from_earlier_rounds_so_a_returning_one_can_be_named(tmp_path):
    root = run_dir_with_inputs(tmp_path)
    change = {"number": 4, "heading": "Keep the leak closed", "kind": "decides",
              "does": "Closes it.", "why": "It leaks.",
              "edits": [{"before": "a", "after": "b"}], "findings": [{"id": "attacker:F1", "touches": "decisions"}],
              "reasoning": "long text", "options": []}
    (root / "design-changes.json").write_text(
        json.dumps({"judgement": "m", "numbers": [4], "design_changes": [change]}))

    gauntlet_findings.collect(root, accepted_for(tmp_path, ["facts"]))

    held = json.loads((root / gauntlet_findings.JUDGE_INPUTS_FILE).read_text(encoding="utf-8"))["held"]
    assert held == [{"number": 4, "heading": "Keep the leak closed", "kind": "decides", "does": "Closes it.",
                     "edits": [{"before": "a", "after": "b"}]}]


def test_collect_hands_the_judge_no_held_changes_in_a_first_round(tmp_path):
    root = run_dir_with_inputs(tmp_path)

    gauntlet_findings.collect(root, accepted_for(tmp_path, ["facts"]))

    assert json.loads((root / gauntlet_findings.JUDGE_INPUTS_FILE).read_text(encoding="utf-8"))["held"] == []


def test_collect_treats_a_reviewer_whose_accepted_file_no_longer_holds_as_failed(tmp_path):
    root = run_dir_with_inputs(tmp_path)
    accepted = accepted_for(tmp_path, ["facts", "premise"])
    (accepted["premise"] / "findings.json").write_text("{not json", encoding="utf-8")

    outcome, _ = gauntlet_findings.collect(root, accepted)

    doc = json.loads((root / gauntlet_findings.JUDGE_INPUTS_FILE).read_text(encoding="utf-8"))
    assert outcome == "collected"
    assert [r["reviewer"] for r in doc["reports"]] == ["facts"]
    assert "premise" in doc["failed"]


def test_collect_refuses_and_writes_no_judge_inputs_when_no_reviewer_reported(tmp_path):
    root = run_dir_with_inputs(tmp_path)

    outcome, fields = gauntlet_findings.collect(root, {})

    assert outcome == "refused"
    assert fields["reason-code"] == ["no-reviewer-reported"]
    assert fields["remedy"]
    assert not (root / gauntlet_findings.JUDGE_INPUTS_FILE).exists()


def test_collect_refuses_when_the_run_holds_no_inputs_file(tmp_path):
    root = tmp_path / "run"
    root.mkdir()

    outcome, fields = gauntlet_findings.collect(root, accepted_for(tmp_path, ["facts"]))

    assert (outcome, fields["reason-code"]) == ("refused", ["inputs-missing"])


def test_collect_names_every_reviewer_in_the_order_the_step_file_runs_them(tmp_path):
    root = run_dir_with_inputs(tmp_path)

    gauntlet_findings.collect(root, accepted_for(tmp_path, reversed(gauntlet_findings.REVIEWERS)))

    doc = json.loads((root / gauntlet_findings.JUDGE_INPUTS_FILE).read_text(encoding="utf-8"))
    assert [r["reviewer"] for r in doc["reports"]] == list(gauntlet_findings.REVIEWERS)
    assert doc["failed"] == []


def test_collect_treats_a_report_written_in_another_reviewers_name_as_a_failure_of_the_step_that_left_it(tmp_path):
    root = run_dir_with_inputs(tmp_path)
    accepted = {"facts": attempt_folder(tmp_path, "facts", findings_doc("premise"))}

    outcome, fields = gauntlet_findings.collect(root, accepted)

    assert (outcome, fields["reason-code"]) == ("refused", ["no-reviewer-reported"])
