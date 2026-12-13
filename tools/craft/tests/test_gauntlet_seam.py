"""Seam: the shipped gauntlet step file driven end to end through the real engine, with a fresh session at each ask.

Stub workers (one reviewer failing), the real adapter and render scripts in-process, a real lore vault. The run is
opened, walked through the direction stop, the confirm stop and the fine stop to accept, and at each of the three asks
a second engine with no memory of the first (a new script seam, a new stub, `resume` then `next`) shows the stored
message again.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from test_gauntlet_accept import SETTLED_HEADING, section, status_of
from test_gauntlet_fine import HUMAN
from test_gauntlet_prepare import NO_DECISIONS
from test_gauntlet_steps import (  # noqa: F401  (gauntlet_world and lore are fixtures)
    CONFIRM_ANSWER,
    DEFAULT_ANSWER,
    REVIEWERS,
    SPEC,
    GauntletScripts,
    answer_ask,
    drafted,
    failing,
    gauntlet_world,
    lore,
    open_run,
)
from test_spec_parts import seed_spec, spec_body

FAILED_REVIEWER = REVIEWERS[1]
ASKS = ("direction", "confirm", "fine-stop")


def a_new_session(world):
    """A second engine process: a script seam with no memory of the first one, and no printed attempts."""
    world.stub = GauntletScripts(world.lore, world.env)
    world.printed = {}


def resumed_ask(world):
    """The ask the run is waiting at, shown by a fresh session: `resume` (writes nothing), then `next`."""
    before = world.log()
    a_new_session(world)
    resumed = world.engine("resume", steps=False)
    assert resumed.code == 0, resumed.err
    assert resumed.json["then"] == "next" and resumed.json["settlements"] == []
    a_new_session(world)
    shown = world.next().json
    assert world.log() == before, "resume and next recorded something for an ask already shown"
    return shown


def play(world, reports):
    """Drive the opened run to its end, answering the three asks; at each, a fresh session shows the ask again.
    Returns (the end action, {ask step: (the stored message, the message a fresh session printed)})."""
    seen: dict[str, tuple[str, str]] = {}
    answers = {"direction": DEFAULT_ANSWER, "confirm": CONFIRM_ANSWER, "fine-stop": ("reply", "")}
    for _ in range(60):
        action = world.next().json
        if action["action"] == "end":
            return action, seen
        if action["action"] == "ask":
            stored = Path(action["message_file"]).read_text(encoding="utf-8")
            again = resumed_ask(world)
            assert (again["action"], again["step"], again["seq"]) == ("ask", action["step"], action["seq"])
            seen[action["step"]] = (stored, Path(again["message_file"]).read_text(encoding="utf-8"))
            kind, words = answers[action["step"]]
            if action["step"] == "fine-stop":
                words = re.search(r"To approve this exact wording reply with: (.+)", stored).group(1)
            answer_ask(world, action, kind, words)
            continue
        assert action["action"] == "worker", action
        outcome, files, *expect = reports[action["step"]]
        for name, doc in files.items():
            (Path(action["inputs"]["attempt_dir"]) / name).write_text(json.dumps(doc))
        if expect == ["failed"]:
            body = {"outcome": outcome, "summary": "Did it.", "decision": None, "files": list(files), "evidence": []}
            Path(action["inputs"]["report_file"]).write_text(json.dumps(body), encoding="utf-8")
        else:
            world.put_report(action, outcome=outcome, files=list(files))
        assert world.returned().json["verdict"] == (expect or ["valid"])[0]
    raise AssertionError("the run did not reach an end")


# inert-gate: allow wiring smoke: the shipped step file, real engine, real scripts and lore, no input to vary
def test_a_run_opened_to_accept_resumes_at_each_ask_with_the_stored_message_and_writes_the_review(gauntlet_world, lore):
    seed_spec(lore, SPEC, spec_body() + NO_DECISIONS, status="draft")
    open_run(gauntlet_world)

    end, shown = play(gauntlet_world, {**failing(FAILED_REVIEWER), "fine": drafted(classes=[HUMAN])})

    assert end["closed"] is True and "reason-code" not in end["message"]
    assert list(shown) == list(ASKS)
    for step, (stored, again) in shown.items():
        assert stored.strip() and again == stored, f"a fresh session showed another message at {step}"
    steps_entered = [e["step"] for e in gauntlet_world.log("step-entered")]
    assert [s for s in steps_entered if s in ASKS] == list(ASKS)
    assert steps_entered[0] == "prepare" and steps_entered[-2:] == ["accept", "end"]
    asked = [e["step"] for e in gauntlet_world.log("ask")]
    assert asked == list(ASKS)
    verdicts = [e for e in gauntlet_world.log("attempt-verdict") if e["step"] == FAILED_REVIEWER]
    assert {v["data"]["verdict"] for v in verdicts} == {"failed"}
    body = json.loads(lore(["record", "show", "--json", f"spec/{SPEC}"]).stdout)["body"]
    gauntlet = section(body, "## Gauntlet")
    assert f"- Design changes settled: {SETTLED_HEADING}." in gauntlet
    assert "- Approvals given: AC2." in gauntlet
    [review] = [ln for ln in gauntlet.splitlines() if ln.startswith("- Spec review (gauntlet,")]
    assert f"did not report: {FAILED_REVIEWER}." in review
    assert status_of(lore) == "ready"


@pytest.mark.parametrize("kind, code", [("answers", "no-questions-asked"), ("confirm", "outcome-unknown")])
def test_an_answer_given_at_a_kind_the_ask_does_not_take_is_refused_and_the_ask_stays_open(
    gauntlet_world, lore, kind, code
):
    seed_spec(lore, SPEC, spec_body() + NO_DECISIONS, status="draft")
    open_run(gauntlet_world)
    for _ in range(60):
        action = gauntlet_world.next().json
        if action["action"] == "ask":
            break
        outcome, files, *_ = failing()[action["step"]]
        for name, doc in files.items():
            (Path(action["inputs"]["attempt_dir"]) / name).write_text(json.dumps(doc))
        gauntlet_world.put_report(action, outcome=outcome, files=list(files))
        assert gauntlet_world.returned().code == 0
    assert action["step"] == "direction"
    before = gauntlet_world.log()
    path = gauntlet_world.tmp_path / "wrong.txt"
    path.write_text("write what is shown", encoding="utf-8")

    refused = gauntlet_world.engine("answer", "--kind", kind, "--file", str(path))

    assert refused.code == 2 and f"reason-code: {code}" in refused.err, refused.err
    assert gauntlet_world.log() == before
    assert gauntlet_world.next().json["step"] == "direction"
