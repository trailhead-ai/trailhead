"""Tests for run_engine.py: the engine that names a ritual's next action and records every step.

`next_action` is pure and is tested over hand-built histories. The commands are driven through
`run_engine.main` against a real run directory and event log under tmp_path, with a stub for the harness
seam (worker dispatch, token usage), the script runner and the records reader; lore is the in-process
LoreRunner.
"""

from __future__ import annotations

import ast
import contextlib
import copy
import inspect
import io
import json
import os
import re
import signal
import subprocess
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from _lore_runner import LoreRunner
from test_run_dir import env_for, make_repo

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
PLUGIN_ROOT = SCRIPTS.parent.resolve()
sys.path.insert(0, str(SCRIPTS))
import events  # noqa: E402
import run_dir  # noqa: E402
import run_engine  # noqa: E402
import slice_create  # noqa: E402
import steps  # noqa: E402
import tier  # noqa: E402
import worker_guard  # noqa: E402

RUNID = "20261205T100000Z-a1b2c3"
SPEC = "a-spec"
AGENTS = SCRIPTS.parent / "agents"


@pytest.fixture(autouse=True)
def hermetic(monkeypatch, tmp_path):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "no-global-config"))
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", "/dev/null")
    monkeypatch.setenv("GIT_AUTHOR_NAME", "T")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "t@example.com")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "T")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "t@example.com")


# The agents these fixtures stand in with hold web tools, so each declares the one web-safe input.
WEB_SAFE = ["prior-art-inputs.json"]

# -- step files -------------------------------------------------------------

PROPOSE_CONFIRM_BUILD = {
    "ritual": "alpha",
    "steps": [
        {
            "name": "propose",
            "kind": "worker",
            "agent": "planner",
            "procedure": ["agents/planner.md"],
            "inputs": WEB_SAFE,
            "outcomes": {"DONE": "confirm", "BLOCKED": "finish"},
            "success": ["DONE"],
        },
        {"name": "confirm", "kind": "ask", "outcomes": {"confirm": "build", "redirect": "propose", "stop": "finish"}},
        {
            "name": "build",
            "kind": "worker",
            "agent": "executor",
            "procedure": ["agents/executor.md"],
            "inputs": WEB_SAFE,
            "outcomes": {"DONE": "finish", "BLOCKED": "finish"},
            "success": ["DONE"],
        },
        {"name": "finish", "kind": "end"},
    ],
}
DRAFT_CHECK_SHIP = {
    "ritual": "beta",
    "steps": [
        {
            "name": "draft",
            "kind": "worker",
            "agent": "executor",
            "procedure": ["agents/executor.md"],
            "inputs": WEB_SAFE,
            "outcomes": {"READY": "review", "STUCK": "done"},
            "success": ["READY"],
        },
        {"name": "review", "kind": "ask", "outcomes": {"confirm": "ship", "redirect": "draft", "stop": "done"}},
        {
            "name": "ship",
            "kind": "worker",
            "agent": "planner",
            "procedure": ["agents/planner.md"],
            "inputs": WEB_SAFE,
            "outcomes": {"READY": "done", "STUCK": "done"},
            "success": ["READY"],
        },
        {"name": "done", "kind": "end"},
    ],
}
LOOP = {
    "steps": [
        {"name": "each", "kind": "script", "script": "lister.py", "outcomes": {"item": "body", "none": "wrap"}},
        {
            "name": "body",
            "kind": "worker",
            "agent": "executor",
            "procedure": ["agents/executor.md"],
            "inputs": WEB_SAFE,
            "outcomes": {"DONE": "each", "BLOCKED": "wrap"},
            "success": ["DONE"],
        },
        {"name": "wrap", "kind": "end"},
    ],
}
SELF_LOOP = {
    "steps": [
        {"name": "each", "kind": "script", "script": "lister.py", "outcomes": {"item": "each", "none": "wrap"}},
        {"name": "wrap", "kind": "end"},
    ],
}
STALE_CYCLE = {
    "steps": [
        {"name": "propose", "kind": "script", "script": "proposer.py", "outcomes": {"proposed": "check"}},
        {
            "name": "check",
            "kind": "script",
            "script": "checker.py",
            "outcomes": {"stale": "propose", "fresh": "finish"},
        },
        {"name": "finish", "kind": "end"},
    ],
}
CREATE_FIRST = {
    "steps": [
        {"name": "create", "kind": "script", "script": "creator.py", "outcomes": {"created": "finish"}},
        {"name": "finish", "kind": "end"},
    ],
}
ONE_WORKER = {
    "steps": [
        {
            "name": "build",
            "kind": "worker",
            "agent": "executor",
            "procedure": ["agents/executor.md"],
            "inputs": WEB_SAFE,
            "outcomes": {"DONE": "finish", "BLOCKED": "finish"},
            "success": ["DONE"],
        },
        {"name": "finish", "kind": "end"},
    ],
}
ASK_ONLY = {
    "steps": [
        {"name": "confirm", "kind": "ask", "outcomes": {"confirm": "finish", "redirect": "confirm", "stop": "finish"}},
        {"name": "finish", "kind": "end"},
    ],
}

ANSWERED_CYCLE = {
    "steps": [
        {"name": "stop", "kind": "ask", "outcomes": {"redirect": "work", "stop": "finish"}},
        {"name": "work", "kind": "script", "script": "worker.py", "outcomes": {"done": "stop"}},
        {"name": "finish", "kind": "end"},
    ],
}


RENDERED_REVIEW = {
    "steps": [
        {
            "name": "propose",
            "kind": "worker",
            "agent": "executor",
            "procedure": ["agents/executor.md"],
            "inputs": WEB_SAFE,
            "outcomes": {"DONE": "review"},
            "success": ["DONE"],
        },
        {
            "name": "review",
            "kind": "ask",
            "render": "shower.py",
            "outcomes": {"confirm": "finish", "redirect": "propose", "stop": "finish"},
        },
        {"name": "finish", "kind": "end"},
    ],
}

COUNCIL_BRANCHES = ["north", "south", "east", "west"]
COUNCIL_AGENTS = {
    "north": "council-builder",
    "south": "council-breaker",
    "east": "council-attacker",
    "west": "council-advocate",
}
COUNCIL = {
    "steps": [
        {
            "name": "council",
            "kind": "worker",
            "branches": [
                {
                    "name": n,
                    "agent": COUNCIL_AGENTS[n],
                    "procedure": [f"agents/{COUNCIL_AGENTS[n]}.md"],
                    "inputs": WEB_SAFE,
                }
                for n in COUNCIL_BRANCHES
            ],
            "outcomes": {"DONE": "finish", "CONCERNS": "recheck", "BLOCKED": "stopped", "STUCK": "stuck"},
            "success": ["DONE", "CONCERNS"],
        },
        {"name": "finish", "kind": "end"},
        {"name": "recheck", "kind": "end"},
        {"name": "stopped", "kind": "end"},
        {"name": "stuck", "kind": "end"},
    ],
}


QUESTIONS_REVIEW = {
    "steps": [
        {**RENDERED_REVIEW["steps"][0]},
        {**RENDERED_REVIEW["steps"][1], "form": "questions"},
        RENDERED_REVIEW["steps"][2],
    ],
}

GOOD_QUESTIONS = {
    "message": "Two things to settle.",
    "questions": [
        {"id": "flavour", "question": "Which flavour?", "options": ["plain", "spicy"]},
        {"id": "size.1", "question": "How big?", "options": ["small", "medium", "large", "huge"]},
    ],
}


def load(doc):
    return steps.validate_steps(doc, agents_dir=AGENTS, harness_names=[])


# -- hand-built histories ---------------------------------------------------


class Hist:
    def __init__(self):
        self.evs = []

    def add(self, kind, data=None, *, step="x", seq=0, branch="run", attempt=0, task=None):
        self.evs.append(
            events.build_event(
                kind,
                data or {},
                host="h",
                runid=RUNID,
                workspace="none",
                session="s",
                ritual="r",
                step=step,
                seq=seq,
                branch=branch,
                attempt=attempt,
                spec=SPEC,
                sinceprevms=None,
                task=task,
                time=f"2026-12-05T10:00:{len(self.evs):02d}.000Z",
            )
        )
        return self

    def opened(self):
        return self.add("run-opened", {"repokey": "k"})

    def entered(self, step, seq, branch):
        self.add("step-entered", step=step, seq=seq, branch="all")
        return self.add("attempt-started", step=step, seq=seq, branch=branch, attempt=1)

    def started(self, step, seq, attempt, model="sonnet", branch="worker", role="executor"):
        return self.add(
            "worker-started",
            {"role": role, "model": model, "wkind": "ordinary"},
            step=step,
            seq=seq,
            branch=branch,
            attempt=attempt,
        )

    def verdict(self, step, seq, attempt, verdict, reason, branch="worker", detail=None):
        return self.add(
            "attempt-verdict",
            {"verdict": verdict, "reason": reason, **({"detail": detail} if detail else {})},
            step=step,
            seq=seq,
            branch=branch,
            attempt=attempt,
        )

    def retried(self, step, seq, attempt, branch="worker"):
        return self.add("attempt-started", step=step, seq=seq, branch=branch, attempt=attempt)

    def outcome(self, step, seq, attempt, outcome, branch="worker"):
        return self.add("report-outcome", {"outcome": outcome}, step=step, seq=seq, branch=branch, attempt=attempt)


def shape_fresh(w, a, o1, o2):
    return Hist().opened()


def shape_worker_started(w, a, o1, o2):
    return shape_fresh(w, a, o1, o2).entered(w, 1, "worker")


WORKER_AGENTS = {"propose": "planner", "draft": "executor"}


def shape_worker_running(w, a, o1, o2):
    return shape_worker_started(w, a, o1, o2).started(w, 1, 1, role=WORKER_AGENTS[w])


def shape_worker_returned_valid(w, a, o1, o2):
    return shape_worker_running(w, a, o1, o2).verdict(w, 1, 1, "valid", "report-present").outcome(w, 1, 1, o1)


def shape_failed_once(w, a, o1, o2):
    return shape_worker_running(w, a, o1, o2).verdict(w, 1, 1, "failed", "report-missing")


def shape_failed_once_and_retried(w, a, o1, o2):
    return shape_failed_once(w, a, o1, o2).retried(w, 1, 2)


def shape_failed_twice(w, a, o1, o2):
    return (
        shape_failed_once_and_retried(w, a, o1, o2)
        .started(w, 1, 2, model="opus")
        .verdict(w, 1, 2, "failed", "report-missing")
    )


def shape_waiting_on_answer(w, a, o1, o2):
    return (
        shape_worker_returned_valid(w, a, o1, o2)
        .entered(a, 2, "ask")
        .add(
            "ask",
            {"messagepath": f"steps/0002-{a}/ask.md", "messagesha": "0123456789abcdef"},
            step=a,
            seq=2,
            branch="ask",
        )
    )


def shape_answered(w, a, o1, o2):
    return shape_waiting_on_answer(w, a, o1, o2).add(
        "operator-answer",
        {"akind": "confirm", "outcome": "confirm", "answerpath": "answers/a.txt", "answersha": "0123456789abcdef"},
        step=a,
        seq=2,
        branch="ask",
    )


FILES = [
    (PROPOSE_CONFIRM_BUILD, "propose", "confirm", "DONE", "BLOCKED"),
    (DRAFT_CHECK_SHIP, "draft", "review", "READY", "STUCK"),
]
SHAPES = [
    (shape_fresh, "worker", "begin"),
    (shape_worker_started, "worker", "dispatch"),
    (shape_worker_running, "worker", "resume"),
    (shape_worker_returned_valid, "ask", "begin"),
    (shape_failed_once, "worker", "retry"),
    (shape_failed_once_and_retried, "worker", "dispatch"),
    (shape_failed_twice, "park", None),
    (shape_waiting_on_answer, "ask", "waiting"),
    (shape_answered, "worker", "begin"),
]


@pytest.mark.parametrize("shape, kind, phase", SHAPES, ids=lambda v: getattr(v, "__name__", v))
@pytest.mark.parametrize("doc, worker, ask, ok, other", FILES, ids=["alpha", "beta"])
def test_next_action_names_the_same_action_kind_at_one_history_shape_for_every_step_file(
    doc, worker, ask, ok, other, shape, kind, phase
):
    action = run_engine.next_action(shape(worker, ask, ok, other).evs, load(doc))

    assert action["action"] == kind
    assert action.get("phase") == phase


def test_a_retry_after_a_failed_sonnet_attempt_asks_for_the_stronger_model():
    for doc, worker, ask, ok, other in FILES:
        first = run_engine.next_action(shape_failed_once_and_retried(worker, ask, ok, other).evs, load(doc))
        assert first["model"] == "opus"
        plain = run_engine.next_action(shape_worker_started(worker, ask, ok, other).evs, load(doc))
        assert plain["model"] == "sonnet"


def redirected_after(first_attempts):
    """propose runs (attempts as `first_attempts` lists them), the operator redirects at confirm, and the
    run goes back to propose."""
    hist = Hist().opened().entered("propose", 1, "worker")
    for n, (model, verdict) in enumerate(first_attempts, 1):
        if n > 1:
            hist.retried("propose", 1, n)
        hist.started("propose", 1, n, model=model).verdict(
            "propose", 1, n, verdict, "report-present" if verdict == "valid" else "report-missing"
        )
    hist.outcome("propose", 1, len(first_attempts), "DONE").entered("confirm", 2, "ask")
    hist.add(
        "ask",
        {"messagepath": "steps/0002-confirm/ask.md", "messagesha": "0123456789abcdef"},
        step="confirm",
        seq=2,
        branch="ask",
    )
    return hist.add(
        "operator-answer",
        {"akind": "redirect", "outcome": "redirect", "answerpath": "answers/a.txt", "answersha": "0123456789abcdef"},
        step="confirm",
        seq=2,
        branch="ask",
    )


def test_a_step_reached_again_after_a_redirect_starts_on_the_stronger_model_when_sonnet_failed_there_before():
    hist = redirected_after([("sonnet", "failed"), ("opus", "valid")])

    again = run_engine.next_action(hist.evs, load(PROPOSE_CONFIRM_BUILD))

    assert (again["step"], again["phase"], again["attempt"], again["model"]) == ("propose", "begin", 1, "opus")


def test_a_step_reached_again_after_a_redirect_stays_on_sonnet_when_sonnet_did_not_fail_there():
    hist = redirected_after([("sonnet", "valid")])

    again = run_engine.next_action(hist.evs, load(PROPOSE_CONFIRM_BUILD))

    assert (again["step"], again["phase"], again["model"]) == ("propose", "begin", "sonnet")


def test_a_step_reached_again_stays_on_sonnet_when_the_sonnet_attempt_was_interrupted_not_failed():
    hist = redirected_after([("sonnet", "interrupted"), ("sonnet", "valid")])

    again = run_engine.next_action(hist.evs, load(PROPOSE_CONFIRM_BUILD))

    assert (again["step"], again["phase"], again["model"]) == ("propose", "begin", "sonnet")


def test_a_second_failure_parks_with_its_reason_code_and_names_the_step():
    action = run_engine.next_action(
        shape_failed_twice("propose", "confirm", "DONE", "BLOCKED").evs, load(PROPOSE_CONFIRM_BUILD)
    )
    assert (action["action"], action["reason"], action["step"]) == ("park", "second-failure", "propose")


def _propose_routing_failure_to(target):
    doc = json.loads(json.dumps(PROPOSE_CONFIRM_BUILD))
    doc["steps"][0]["on_failure"] = target
    return doc


def _propose_failed_attempts(reason, count, detail=None):
    """The propose step entered once with `count` attempts, each ended in a failed verdict `reason`."""
    hist = shape_worker_started("propose", "confirm", "DONE", "BLOCKED").started("propose", 1, 1, role="planner")
    for attempt in range(1, count + 1):
        if attempt > 1:
            hist.retried("propose", 1, attempt)
        hist.verdict("propose", 1, attempt, "failed", reason, detail=detail)
    return hist


REPORT_MISSING_FAILURES = ("report-missing", None)
SHAPE_REFUSED_FAILURES = ("invalid-proposal", "proposal.json does not hold: bad key")
FAILURES_THAT_END_RETRIES = [(REPORT_MISSING_FAILURES, 2), (SHAPE_REFUSED_FAILURES, 4)]
FAILURE_IDS = ["report-missing", "shape-refused-file"]


@pytest.mark.parametrize("failure, count", FAILURES_THAT_END_RETRIES, ids=FAILURE_IDS)
def test_a_worker_step_with_on_failure_routes_to_the_named_step_when_its_retries_end(failure, count):
    reason, detail = failure
    hist = _propose_failed_attempts(reason, count, detail)

    action = run_engine.next_action(hist.evs, load(_propose_routing_failure_to("build")))

    assert (action["action"], action["step"], action["phase"], action["attempt"]) == ("worker", "build", "begin", 1)


@pytest.mark.parametrize("failure, count", FAILURES_THAT_END_RETRIES, ids=FAILURE_IDS)
def test_the_same_failures_on_a_step_without_on_failure_still_park_with_second_failure(failure, count):
    reason, detail = failure
    hist = _propose_failed_attempts(reason, count, detail)

    action = run_engine.next_action(hist.evs, load(PROPOSE_CONFIRM_BUILD))

    assert (action["action"], action["reason"], action["step"]) == ("park", "second-failure", "propose")


@pytest.mark.parametrize("failure, count", [(REPORT_MISSING_FAILURES, 1), (SHAPE_REFUSED_FAILURES, 3)], ids=FAILURE_IDS)
def test_a_step_with_on_failure_still_retries_while_its_retries_remain(failure, count):
    reason, detail = failure
    hist = _propose_failed_attempts(reason, count, detail)

    action = run_engine.next_action(hist.evs, load(_propose_routing_failure_to("build")))

    assert (action["action"], action["step"], action["phase"], action["attempt"]) == (
        "worker", "propose", "retry", count + 1
    )


def test_a_visit_to_the_worker_after_its_on_failure_route_starts_again_at_attempt_one():
    doc = json.loads(json.dumps(PROPOSE_CONFIRM_BUILD))
    doc["steps"][0]["on_failure"] = "confirm"
    hist = _propose_failed_attempts("report-missing", 2)
    routed = run_engine.next_action(hist.evs, load(doc))
    assert (routed["action"], routed["step"]) == ("ask", "confirm")
    hist.add("step-entered", step="confirm", seq=2, branch="all")
    hist.add("attempt-started", step="confirm", seq=2, branch="ask", attempt=1)
    hist.add(
        "operator-answer",
        {"akind": "confirm", "outcome": "redirect", "answerpath": "answers/a.txt", "answersha": "0123456789abcdef"},
        step="confirm",
        seq=2,
        branch="ask",
    )
    again = run_engine.next_action(hist.evs, load(doc))
    assert (again["action"], again["step"], again["phase"], again["attempt"]) == ("worker", "propose", "begin", 1)
    hist.add("step-entered", step="propose", seq=3, branch="all")
    hist.add("attempt-started", step="propose", seq=3, branch="worker", attempt=1)
    hist.started("propose", 3, 1, role="planner")
    hist.verdict("propose", 3, 1, "failed", "report-missing")

    after_one_failure = run_engine.next_action(hist.evs, load(doc))

    assert (after_one_failure["action"], after_one_failure["step"], after_one_failure["phase"]) == (
        "worker", "propose", "retry"
    )
    assert after_one_failure["attempt"] == 2


def test_a_valid_report_routes_to_the_step_its_outcome_names():
    doc = load(PROPOSE_CONFIRM_BUILD)
    done = run_engine.next_action(shape_worker_returned_valid("propose", "confirm", "DONE", "BLOCKED").evs, doc)
    blocked = run_engine.next_action(shape_worker_returned_valid("propose", "confirm", "BLOCKED", "DONE").evs, doc)
    assert (done["action"], done["step"]) == ("ask", "confirm")
    assert (blocked["action"], blocked["step"]) == ("end", "finish")


def test_an_operator_answer_routes_by_the_outcome_it_picked():
    doc = load(PROPOSE_CONFIRM_BUILD)
    hist = shape_answered("propose", "confirm", "DONE", "BLOCKED")
    assert run_engine.next_action(hist.evs, doc)["step"] == "build"
    hist.evs[-1]["data"]["outcome"] = "redirect"
    assert run_engine.next_action(hist.evs, doc)["step"] == "propose"


# -- a step that starts several workers at once ------------------------------


def council_history(reports, *, failed=(), started_as=None):
    """The council step entered with every branch started as the branch's agent (or the role `started_as` maps
    the branch to); `reports` maps a branch to the outcome of its valid first attempt, `failed` lists branches
    whose first attempt failed."""
    hist = Hist().opened().add("step-entered", step="council", seq=1, branch="all")
    for b in COUNCIL_BRANCHES:
        hist.add("attempt-started", step="council", seq=1, branch=b, attempt=1)
        hist.started("council", 1, 1, branch=b, role=(started_as or {}).get(b, COUNCIL_AGENTS[b]))
    for b, out in reports.items():
        hist.verdict("council", 1, 1, "valid", "report-present", branch=b).outcome("council", 1, 1, out, branch=b)
    for b in failed:
        hist.verdict("council", 1, 1, "failed", "report-missing", branch=b)
    return hist


def test_next_action_parks_a_group_step_whose_open_branch_started_an_agent_it_no_longer_names():
    hist = council_history({}, started_as={"east": "council-reviewer"})

    action = run_engine.next_action(hist.evs, load(COUNCIL))

    assert (action["action"], action["reason"], action["step"], action["branch"], action["role"]) == (
        "park", "agent-retired", "council", "east", "council-reviewer"
    )


def test_next_action_parks_a_single_worker_step_whose_open_attempt_started_a_retired_agent():
    hist = Hist().opened().entered("build", 1, "worker").started("build", 1, 1, role="council-reviewer")

    action = run_engine.next_action(hist.evs, load(ONE_WORKER))

    assert (action["action"], action["reason"], action["branch"], action["role"]) == (
        "park", "agent-retired", "worker", "council-reviewer"
    )


def test_next_action_retries_a_failed_attempt_that_started_a_retired_agent():
    hist = council_history(
        {n: "DONE" for n in ("north", "east", "west")}, failed=["south"], started_as={"south": "council-reviewer"}
    )

    action = run_engine.next_action(hist.evs, load(COUNCIL))

    assert (action["action"], action["phase"]) == ("workers", "retry")
    assert [b["branch"] for b in action["branches"]] == ["south"]


def test_next_action_does_not_park_a_branch_that_was_never_started_by_the_retired_agent():
    action = run_engine.next_action(council_history({"north": "DONE"}).evs, load(COUNCIL))

    assert (action["action"], action["phase"]) == ("workers", "resume")


def test_next_action_for_a_group_step_not_yet_entered_lists_every_branch_in_declared_order():
    action = run_engine.next_action(Hist().opened().evs, load(COUNCIL))

    assert (action["action"], action["phase"], action["step"]) == ("workers", "begin", "council")
    assert [(b["branch"], b["attempt"], b["agent"], b["model"]) for b in action["branches"]] == [
        (n, 1, COUNCIL_AGENTS[n], "sonnet") for n in COUNCIL_BRANCHES
    ]


def test_next_action_names_only_the_branches_still_open_and_does_not_route_before_all_are_valid():
    hist = council_history({"north": "DONE", "south": "DONE"})

    action = run_engine.next_action(hist.evs, load(COUNCIL))

    assert (action["action"], action["phase"], action["step"]) == ("workers", "resume", "council")
    assert [b["branch"] for b in action["branches"]] == ["east", "west"]


GROUP_OUTCOMES = [
    ({"north": "DONE", "south": "DONE", "east": "DONE", "west": "DONE"}, "finish"),
    ({"north": "CONCERNS", "south": "DONE", "east": "CONCERNS", "west": "DONE"}, "finish"),
    ({"north": "CONCERNS", "south": "CONCERNS", "east": "CONCERNS", "west": "CONCERNS"}, "recheck"),
    ({"north": "DONE", "south": "DONE", "east": "BLOCKED", "west": "DONE"}, "stopped"),
    ({"north": "STUCK", "south": "CONCERNS", "east": "BLOCKED", "west": "DONE"}, "stopped"),
    ({"north": "STUCK", "south": "DONE", "east": "DONE", "west": "DONE"}, "stuck"),
]


@pytest.mark.parametrize("reports, leads_to", GROUP_OUTCOMES)
def test_a_group_step_with_every_branch_valid_leads_where_the_group_outcome_says(reports, leads_to):
    action = run_engine.next_action(council_history(reports).evs, load(COUNCIL))

    assert (action["action"], action["step"]) == ("end", leads_to)


def test_a_branch_failing_once_is_retried_on_its_own_on_the_stronger_model():
    hist = council_history({"north": "DONE", "east": "DONE", "west": "DONE"}, failed=["south"])
    doc = load(COUNCIL)

    action = run_engine.next_action(hist.evs, doc)

    assert (action["action"], action["phase"]) == ("workers", "retry")
    assert [(b["branch"], b["attempt"], b["model"], b["retry"]) for b in action["branches"]] == [
        ("south", 2, "opus", True)
    ]
    assert run_engine.retry_model(hist.evs, "council", "north") == "sonnet"
    assert run_engine.retry_model(hist.evs, "council", "south") == "opus"


def test_a_branch_failing_twice_parks_naming_that_branch_while_the_others_reports_stand():
    hist = council_history({"north": "DONE", "east": "DONE", "west": "DONE"}, failed=["south"])
    hist.retried("council", 1, 2, branch="south").started("council", 1, 2, model="opus", branch="south")
    hist.verdict("council", 1, 2, "failed", "report-missing", branch="south")

    action = run_engine.next_action(hist.evs, load(COUNCIL))

    assert (action["action"], action["reason"], action["step"], action["branch"]) == (
        "park",
        "second-failure",
        "council",
        "south",
    )
    assert action["reason_code"] == "report-missing"


# (reason, detail) of each failed attempt, in order
FORMAT_SLIP = ("report-shape", None)
MISSING = ("report-missing", None)
REFUSED_FILE = ("invalid-proposal", "proposal.json does not hold: bad key")
FAILURE_RUNS = [
    ([FORMAT_SLIP], False),
    ([FORMAT_SLIP] * 2, False),
    ([FORMAT_SLIP] * 3, False),
    ([FORMAT_SLIP] * 4, True),
    ([REFUSED_FILE] * 3, False),
    ([REFUSED_FILE] * 4, True),
    ([MISSING] * 2, True),
    ([FORMAT_SLIP, MISSING], False),
    ([MISSING, FORMAT_SLIP, FORMAT_SLIP], False),
    ([MISSING, FORMAT_SLIP, FORMAT_SLIP, MISSING], True),
]
FAILURE_RUN_IDS = [
    "one-format-slip-retries",
    "two-format-slips-retry",
    "three-format-slips-retry",
    "fourth-format-slip-parks",
    "three-refused-files-retry",
    "fourth-refused-file-parks",
    "two-missing-reports-park",
    "one-missing-and-one-slip-retry",
    "one-missing-and-two-slips-retry",
    "second-missing-report-parks",
]


def _failed_attempts(hist, step, seq, failures, branch, *, role, first_started=False):
    """`failures` as the failed attempts of `branch` (the first already started when `first_started`)."""
    for n, (reason, detail) in enumerate(failures, 1):
        if n > 1:
            hist.retried(step, seq, n, branch=branch)
        if n > 1 or not first_started:
            hist.started(step, seq, n, branch=branch, role=role)
        hist.verdict(step, seq, n, "failed", reason, branch=branch, detail=detail)
    return hist


@pytest.mark.parametrize("failures,parks", FAILURE_RUNS, ids=FAILURE_RUN_IDS)
def test_a_worker_parks_only_on_two_unrepairable_failures_or_four_failures_of_any_kind(failures, parks):
    hist = _failed_attempts(
        Hist().opened().entered("propose", 1, "worker"), "propose", 1, failures, "worker", role="planner"
    )

    action = run_engine.next_action(hist.evs, load(PROPOSE_CONFIRM_BUILD))

    if parks:
        assert (action["action"], action["reason"], action["reason_code"]) == (
            "park",
            "second-failure",
            failures[-1][0],
        )
    else:
        assert (action["action"], action["phase"], action["attempt"], action["retry"]) == (
            "worker",
            "retry",
            len(failures) + 1,
            True,
        )


@pytest.mark.parametrize("failures,parks", FAILURE_RUNS, ids=FAILURE_RUN_IDS)
def test_a_group_branch_parks_by_the_same_rule_while_the_others_reports_stand(failures, parks):
    hist = council_history({"north": "DONE", "east": "DONE", "west": "DONE"})
    _failed_attempts(hist, "council", 1, failures, "south", role=COUNCIL_AGENTS["south"], first_started=True)

    action = run_engine.next_action(hist.evs, load(COUNCIL))

    if parks:
        assert (action["action"], action["reason"], action["branch"]) == ("park", "second-failure", "south")
    else:
        assert (action["action"], action["phase"]) == ("workers", "retry")
        assert [(b["branch"], b["attempt"]) for b in action["branches"]] == [("south", len(failures) + 1)]


def _attempts(hist, step, seq, verdicts, branch, *, role, first_started=False):
    """`verdicts` as the settled attempts of `branch`: (verdict, reason) each, the first already started when
    `first_started`."""
    for n, (kind, reason) in enumerate(verdicts, 1):
        if n > 1:
            hist.retried(step, seq, n, branch=branch)
        if n > 1 or not first_started:
            hist.started(step, seq, n, branch=branch, role=role)
        hist.verdict(step, seq, n, kind, reason, branch=branch)
    return hist


CUT_OFF = ("interrupted", "report-missing")
SLIPPED = ("failed", "report-shape")
LOST = ("failed", "report-missing")


def _worker_action_after(verdicts):
    hist = _attempts(Hist().opened().entered("propose", 1, "worker"), "propose", 1, verdicts, "worker", role="planner")
    return run_engine.next_action(hist.evs, load(PROPOSE_CONFIRM_BUILD))


def test_a_run_cut_off_twice_in_a_row_is_retried_again_and_not_parked():
    action = _worker_action_after([CUT_OFF, CUT_OFF])

    assert (action["action"], action.get("phase"), action.get("attempt"), action.get("retry")) == (
        "worker",
        "retry",
        3,
        True,
    )
    assert action["model"] == "sonnet"


def test_a_cut_off_attempt_is_not_the_first_of_two_unrepairable_failures():
    action = _worker_action_after([CUT_OFF, LOST])

    assert (action["action"], action.get("phase"), action.get("attempt")) == ("worker", "retry", 3)


def test_two_unrepairable_failures_still_park_with_a_cut_off_attempt_between_them():
    action = _worker_action_after([LOST, CUT_OFF, LOST])

    assert (action["action"], action["reason"], action["reason_code"], action["attempts"]) == (
        "park",
        "second-failure",
        "report-missing",
        3,
    )


def test_a_cut_off_attempt_does_not_count_toward_the_four_failures_of_any_kind():
    action = _worker_action_after([SLIPPED, SLIPPED, SLIPPED, CUT_OFF])

    assert (action["action"], action.get("phase"), action.get("attempt")) == ("worker", "retry", 5)


def test_four_failures_of_any_kind_park_whatever_cut_offs_came_between():
    action = _worker_action_after([SLIPPED, CUT_OFF, SLIPPED, SLIPPED, SLIPPED])

    assert (action["action"], action["reason"], action["attempts"]) == ("park", "second-failure", 5)


def test_a_group_branch_cut_off_twice_is_retried_again_while_the_others_reports_stand():
    hist = council_history({"north": "DONE", "east": "DONE", "west": "DONE"})
    _attempts(hist, "council", 1, [CUT_OFF, CUT_OFF], "south", role=COUNCIL_AGENTS["south"], first_started=True)

    action = run_engine.next_action(hist.evs, load(COUNCIL))

    assert (action["action"], action.get("phase")) == ("workers", "retry")
    assert [(b["branch"], b["attempt"], b["model"]) for b in action["branches"]] == [("south", 3, "sonnet")]


# -- the commands -----------------------------------------------------------


class Out:
    def __init__(self, code, out, err):
        self.code, self.out, self.err = code, out, err

    @property
    def json(self):
        return json.loads(self.out)

    @property
    def reason(self) -> str:
        lines = [ln for ln in self.err.splitlines() if "reason-code:" in ln]
        assert lines, f"no reason-code in {self.err!r}"
        return lines[-1].split("reason-code:")[1].strip()


def model_usage(**counts):
    base = {"input_tokens": 0, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "output_tokens": 0}
    return {"unreadable": False, "models": {"claude-sonnet-4-5": {**base, **counts}}}


class Stub:
    """The harness seam, the script runner and the records reader, answering from what a test sets."""

    def __init__(self):
        self.dispatch_calls = []
        self.usage_calls = []
        self.script_calls = []
        self.no_dispatch = set()
        self.worker_usage = {}
        self.running = {}
        self.running_calls = []
        self.session_usage = [model_usage(output_tokens=100)]
        self.session = "sess-1"
        self.scripts = {}
        self.renders = {}
        self.parent = None
        self.created_here = False

    def dispatch(self, role, kind, model, effort=None):
        self.dispatch_calls.append((role, kind, model))
        if (role, kind) in self.no_dispatch:
            return None
        arguments = (
            {"subagent_type": "fork"} if kind == "forked" else {"subagent_type": f"craft:{role}", "model": model}
        )
        if effort is not None:
            arguments["effort"] = effort
        return {
            "kind": kind,
            "role": role,
            "model": None if kind == "forked" else model,
            "effort": effort,
            "tool": "Agent",
            "arguments": arguments,
            "worker_id_field": "agentId",
        }

    def usage(self, worker_id=None):
        self.usage_calls.append(worker_id)
        if worker_id is not None:
            return self.worker_usage.get(worker_id, {"unreadable": True, "reason": "worker-transcript-missing"})
        answer = self.session_usage[0]
        if len(self.session_usage) > 1:
            self.session_usage.pop(0)
        return {**answer, "session_id": self.session}

    def worker_running(self, worker_id):
        self.running_calls.append(worker_id)
        return self.running.get(worker_id)

    def records(self, spec, run_id=None):
        return {"parent": self.parent, "created_here": self.created_here}

    def script(self, path, args):
        name = Path(path).name
        self.script_calls.append((name, args))
        if name in self.renders:
            shown = self.renders[name]
            if isinstance(shown, tuple):
                return subprocess.CompletedProcess([str(path)], shown[0], shown[1], "boom")
            if isinstance(shown, int):
                return subprocess.CompletedProcess([str(path)], shown, "", "boom")
            return subprocess.CompletedProcess([str(path)], 0, shown, "")
        queue = self.scripts.get(name, [{"outcome": "none"}])
        answer = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(answer, int):
            return subprocess.CompletedProcess([str(path)], answer, "", "boom")
        return subprocess.CompletedProcess([str(path)], 0, "noise\n" + json.dumps(answer) + "\n", "")

    def seams(self):
        return run_engine.Seams(
            dispatch=self.dispatch,
            usage=self.usage,
            running=self.worker_running,
            records=self.records,
            script=self.script,
        )


@pytest.fixture
def stub():
    return Stub()


@pytest.fixture
def vault(tmp_path) -> Path:
    v = tmp_path / "vault"
    v.mkdir()
    return v


@pytest.fixture
def repo(tmp_path) -> Path:
    return make_repo(tmp_path / "repo")


@pytest.fixture
def env(tmp_path):
    return env_for(tmp_path)


@pytest.fixture
def lore(tmp_path):
    return LoreRunner(tmp_path / "lore-root")


STAND_IN_ESCALATION = {
    "proposal": "hand this stop to you",
    "reasons": [{"claim": "the test drives the stop itself", "rests_on": "the test"}],
    "alternatives": [{"option": "answer it myself", "cost": "the test would not see the stop"}],
    "needs": "judgment",
    "why_not_self": "The test answers the stop.",
    "reply_mode": "one-reply",
    "records": [],
    "unsure": "Nothing.",
    "findings": [],
    "calls": [{"call": "hand the stop over", "rested_on": "the test", "odds": 0.5, "cost": "costly-untestable",
               "decided": False}],
}


class World:
    def __init__(self, tmp_path, capsys, vault, repo, env, stub, lore):
        self.tmp_path, self.capsys, self.vault, self.repo, self.env, self.stub, self.lore = (
            tmp_path,
            capsys,
            vault,
            repo,
            env,
            stub,
            lore,
        )
        self.doc = PROPOSE_CONFIRM_BUILD
        self.agents_dir = AGENTS
        self.run = None
        self.printed = {}
        self.advisor_escalates = True

    def use(self, doc):
        self.doc = doc
        return self

    @property
    def stepfile(self) -> Path:
        path = self.tmp_path / "steps.json"
        path.write_text(json.dumps(self.doc))
        return path

    def open(self, ritual="alpha"):
        code = run_dir.main(
            ["open", "--repo", str(self.repo), "--vault", str(self.vault), "--spec", SPEC, "--ritual", ritual],
            env=self.env,
        )
        out = self.capsys.readouterr().out
        assert code == 0
        self.run = next(ln.split(": ", 1)[1] for ln in out.splitlines() if ln.startswith("run: "))
        return self.run

    def engine(self, cmd, *args, steps=True, **kw) -> Out:
        argv = [cmd, "--repo", str(self.repo), "--vault", str(self.vault)]
        if self.run:
            argv += ["--run", self.run]
        if steps:
            argv += ["--steps", str(self.stepfile)]
        argv += list(args)
        kw.setdefault("seams", self.stub.seams())
        kw.setdefault("agents_dir", self.agents_dir)
        code = run_engine.main(argv, harness_reader=lambda: [], env=self.env, runner=self.lore, **kw)
        c = self.capsys.readouterr()
        return Out(code, c.out, c.err)

    def next(self, *args, **kw) -> Out:
        r = self.engine("next", *args, **kw)
        assert r.code == 0, r.err
        printed = r.json
        if self.advisor_escalates and printed.get("action") == "worker" and printed.get("branch") == "advisor":
            self.advisor_hands_over(printed)
            return self.next(*args, **kw)
        for entry in printed.get("branches") or [printed]:
            if printed.get("action") in ("worker", "workers"):
                self.printed[entry["branch"]] = entry["attempt"]
        return r

    def ritual_workers_started(self) -> list[dict]:
        """The workers the ritual itself started: every worker-started event but the stop advisor's."""
        return [e for e in self.log("worker-started") if e["branch"] != "advisor"]

    @staticmethod
    def stop_message(action) -> Path:
        """The stop's own rendered message, which the operator is shown below whatever the advisor put above it."""
        return Path(action["message_file"]).parent / "ask.md"

    def advisor_hands_over(self, action):
        """The stand-in stop advisor of a test whose subject is not the advisor: it hands every stop to the operator
        with one escalation, so the test meets the stop as the operator does. A test of the advisor itself sets
        `advisor_escalates` to False and drives it."""
        folder = Path(action["inputs"]["attempt_dir"])
        (folder / "escalation.json").write_text(json.dumps(STAND_IN_ESCALATION))
        self.put_report(action, outcome="escalated", files=["escalation.json"])
        r = self.returned(branch="advisor", attempt=action["attempt"])
        assert r.code == 0 and r.json["verdict"] == "valid", r.out + r.err

    def log(self, kind=None) -> list[dict]:
        found, skips = events.read_events(self.vault)
        assert not skips
        return [e for e in found if kind is None or e["type"].endswith(f".{kind}.v1")]

    def put_report(self, action, outcome="DONE", **over):
        body = {"outcome": outcome, "summary": "Did it.", "decision": None, "files": [], "evidence": []}
        code = run_dir.main(
            [
                "put",
                "--repo",
                str(self.repo),
                "--vault",
                str(self.vault),
                "--run",
                self.run,
                "--branch",
                action["branch"],
                "--seq",
                str(action["seq"]),
                "--attempt",
                str(action["attempt"]),
                "--kind",
                "report",
            ],
            stdin=io.BytesIO(json.dumps({**body, **over}).encode()),
            env=self.env,
        )
        assert code == 0, self.capsys.readouterr().err
        self.capsys.readouterr()

    def returned(self, worker_id="w1", branch="worker", attempt=None) -> Out:
        """`returned` for the attempt the worker action printed (a one-off takes none)."""
        if branch == "oneoff":
            return self.engine("returned", "--branch", branch, "--worker-id", worker_id)
        attempt = self.printed[branch] if attempt is None else attempt
        return self.engine("returned", "--branch", branch, "--worker-id", worker_id, "--attempt", str(attempt))

    def run_root(self) -> Path:
        code = run_dir.main(
            ["path", "--repo", str(self.repo), "--vault", str(self.vault), "--run", self.run], env=self.env
        )
        out = self.capsys.readouterr().out
        assert code == 0
        return Path(next(ln.split(": ", 1)[1] for ln in out.splitlines() if ln.startswith("run-dir: ")))


@pytest.fixture
def world(tmp_path, capsys, vault, repo, env, stub, lore):
    w = World(tmp_path, capsys, vault, repo, env, stub, lore)
    return w


def kinds(world):
    return [e["type"].split(".")[-2] for e in world.log()]


# -- next: workers ----------------------------------------------------------


def test_next_on_a_fresh_run_enters_the_first_step_and_prints_a_worker_action_with_its_pointers(world):
    world.open()

    action = world.next().json

    assert action["action"] == "worker"
    assert (action["step"], action["seq"], action["branch"], action["attempt"]) == ("propose", 1, "worker", 1)
    assert action["agent"] == "planner" and action["model"] == "sonnet" and action["retry"] is False
    assert action["dispatch"]["arguments"] == {"subagent_type": "craft:planner", "model": "sonnet"}
    assert action["procedure"] == [str(AGENTS / "planner.md")]
    attempt_dir = Path(action["inputs"]["attempt_dir"])
    assert attempt_dir.is_absolute() and attempt_dir.is_dir()
    assert Path(action["inputs"]["step_file"]).name == "step.json"
    assert action["outcomes"] == ["DONE", "BLOCKED"] and action["success"] == ["DONE"]
    assert world.stub.dispatch_calls == [("planner", "ordinary", "sonnet")]
    started = world.log("worker-started")[0]
    assert started["data"] == {**started["data"], "role": "planner", "model": "sonnet", "wkind": "ordinary"}
    assert started["attempt"] == 1


def test_the_worker_action_carries_exactly_the_files_its_step_names_as_absolute_paths(world):
    named = ["agents/planner.md", "agents/executor.md", "skills/slice/steps/propose.md"]
    doc = json.loads(json.dumps(PROPOSE_CONFIRM_BUILD))
    doc["steps"][0]["procedure"] = named
    world.use(doc).open()

    action = world.next().json

    assert action["procedure"] == [str(AGENTS.parent / rel) for rel in named]
    assert all(Path(p).is_absolute() and Path(p).is_file() for p in action["procedure"])


def test_next_asks_again_for_the_same_worker_without_writing_when_it_has_not_returned(world):
    world.open()
    first = world.next().json
    before = world.log()

    previewed = world.engine("resume", steps=False, scripts_dir=_standing_root(world, PROPOSE_CONFIRM_BUILD, "alpha"))
    assert previewed.code == 0 and previewed.json["then"] == "confirm" and world.log() == before
    again = world.next().json

    assert again["action"] == "worker" and again["attempt"] == first["attempt"]
    assert world.log() == before
    assert again["resumed"] is True and again["dispatch"] == first["dispatch"]
    assert again["procedure"] == first["procedure"] == [str(AGENTS / "planner.md")]
    assert len(world.log("worker-started")) == 1


def test_returned_with_a_valid_report_records_its_outcome_and_next_follows_it_to_the_ask(world):
    world.open()
    action = world.next().json
    world.put_report(action)

    r = world.returned(attempt=action["attempt"])

    assert r.code == 0, r.err
    assert r.json["verdict"] == "valid" and r.json["outcome"] == "DONE" and r.json["attempt"] == 1
    outcome = world.log("report-outcome")[0]
    assert outcome["data"]["outcome"] == "DONE" and outcome["data"]["reportpath"].endswith("attempt-1/report.json")
    assert [(e["attempt"], e["data"]["verdict"]) for e in world.log("attempt-verdict")] == [(1, "valid")]
    assert [e["attempt"] for e in world.log("worker-finished")] == [1]
    ask = world.next().json
    assert ask["action"] == "ask" and ask["step"] == "confirm"


def test_dispatch_answering_none_for_an_ordinary_worker_parks_naming_the_role_and_writes_no_attempt(world):
    world.stub.no_dispatch.add(("planner", "ordinary"))
    world.open()

    action = world.next().json

    assert action["action"] == "park" and action["reason"] == "dispatch-refused" and action["role"] == "planner"
    assert "planner" in action["message"] and "no record" in action["message"].lower()
    assert "attempt-started" not in kinds(world) and "step-entered" not in kinds(world)


# -- retry and block --------------------------------------------------------


def test_a_first_failed_report_starts_the_same_branch_again(world):
    world.open()
    world.next()

    r = world.returned()

    assert r.code == 0, r.err
    assert r.json["verdict"] == "failed" and r.json["reason"] == "report-missing"
    assert r.json["retry"] == {"attempt": 2, "model": "opus"}
    started = [e for e in world.log("attempt-started") if e["branch"] == "worker"]
    assert [e["attempt"] for e in started] == [1, 2]
    again = world.next().json
    assert (again["action"], again["step"], again["attempt"], again["retry"]) == ("worker", "propose", 2, True)
    assert again["procedure"] == [str(AGENTS / "planner.md")]


def _write_report(action, **over):
    body = {"outcome": "DONE", "summary": "Did it.", "decision": None, "files": [], "evidence": []}
    Path(action["inputs"]["report_file"]).write_text(json.dumps({**body, **over}), encoding="utf-8")


def _no_report(action):
    pass


def _empty_summary(action):
    _write_report(action, summary="  ")


def _proposal_the_check_refuses(action):
    Path(action["inputs"]["attempt_dir"], "proposal.json").write_text("{}", encoding="utf-8")
    _write_report(action, files=["proposal.json"])


def _evidence_with_no_file(action):
    _write_report(action, evidence=["clean"])


def _proposal_with_a_move(move):
    """A proposal that has every key `slice_create` reads, so only its `entry_moves` item can be refused."""
    return {
        "spec": "the-spec", "snapshot": {"spec": "the-spec", "spec_revision": "a" * 64, "open_slice_parents": []},
        "title": "T", "claim": "C", "enumerated_states": None, "criteria": [], "covers": [], "partial_covers": [],
        "folds": [], "fold_reason": None, "entry_moves": [move], "set_asides": [], "close_stuck": [],
    }


def _proposal_with_a_move_of_the_wrong_fields(action):
    doc = _proposal_with_a_move({"entry": "F1", "move": "drop", "reason": "nowhere: done", "operator_answer": None})
    Path(action["inputs"]["attempt_dir"], "proposal.json").write_text(json.dumps(doc), encoding="utf-8")
    _write_report(action, files=["proposal.json"])


def _propose_checked_by(module):
    """The propose-confirm-build steps with the propose step's `proposal.json` judged by the file check `module`."""
    doc = json.loads(json.dumps(PROPOSE_CONFIRM_BUILD))
    doc["steps"][0]["files"] = {"DONE": ["proposal.json"]}
    doc["steps"][0]["file_checks"] = {"proposal.json": module}
    return doc


def _failed_attempt_detail(world, fail):
    world.use(_propose_checked_by("slice_create")).open()
    fail(world.next().json)
    world.returned()
    return world.next().json["inputs"]["previous_failure"]["detail"]


@pytest.mark.parametrize(
    "fail,code,remedies,detailed",
    [
        (_no_report, "report-missing", run_dir.NEXT_STEP, False),
        (_empty_summary, "summary-empty", run_dir.NEXT_STEP, False),
        (_proposal_the_check_refuses, "invalid-proposal", slice_create.REMEDIES, True),
    ],
    ids=["no-report", "empty-summary", "file-check-refusal"],
)
def test_a_retry_is_told_why_its_previous_attempt_failed_and_what_to_change(world, fail, code, remedies, detailed):
    world.use(_propose_checked_by("slice_create")).open()
    first = world.next().json
    fail(first)
    assert world.returned().json["reason"] == code

    retry = world.next().json

    failure = retry["inputs"]["previous_failure"]
    assert "previous_failure" not in first["inputs"]
    assert set(failure) == {"reason_code", "remedy", "detail"}
    assert (failure["reason_code"], failure["remedy"]) == (code, remedies[code])
    assert (failure["detail"] is not None) is detailed


@pytest.mark.parametrize(
    "fail,reason",
    [
        (_proposal_the_check_refuses, "the proposal must be an object with exactly spec, snapshot"),
        (
            _proposal_with_a_move_of_the_wrong_fields,
            "an entry move must be an object with exactly transition, parent, entries, reason, operator_answer",
        ),
    ],
    ids=["proposal-without-its-keys", "entry-move-of-the-wrong-fields"],
)
def test_a_retry_after_a_file_check_refusal_is_handed_the_checks_own_reason_as_detail(world, fail, reason):
    detail = _failed_attempt_detail(world, fail)

    assert detail.startswith("proposal.json does not hold: the proposal is not usable: ")
    assert reason in detail


CREDENTIAL = "ghp_" + "A1b2C3d4E5" * 3 + "A1b2C3"


@pytest.mark.parametrize(
    "module,reason,leaked",
    [
        ("credential_check", f"bad {CREDENTIAL} " + "word " * 120, CREDENTIAL),
        ("control_check", "bad \x07 text " + "word " * 120, "\x07"),
    ],
    ids=["credential-shaped-text", "control-character"],
)
def test_a_file_checks_reason_is_neutralised_before_it_is_handed_to_the_retry(
    world, monkeypatch, tmp_path, module, reason, leaked
):
    checks = tmp_path / "checks"
    checks.mkdir()
    (checks / f"{module}.py").write_text(f"def check_file(path):\n    return 'bad-shape', {reason!r}\n")
    monkeypatch.setattr(steps, "SCRIPTS_DIR", checks)
    monkeypatch.syspath_prepend(str(checks))
    world.use(_propose_checked_by(module)).open()
    _proposal_the_check_refuses(world.next().json)
    assert world.returned().json["reason"] == "bad-shape"

    detail = world.next().json["inputs"]["previous_failure"]["detail"]

    assert detail.startswith("proposal.json does not hold: bad ")
    assert leaked not in detail and detail.isprintable() and len(detail) <= 400


def test_a_failed_sonnet_attempt_makes_the_retry_request_the_stronger_model(world):
    world.open()
    world.next()
    world.returned()

    retry = world.next().json

    assert retry["model"] == "opus"
    assert world.stub.dispatch_calls == [("planner", "ordinary", "sonnet"), ("planner", "ordinary", "opus")]
    assert [e["data"]["model"] for e in world.log("worker-started")] == ["sonnet", "opus"]


def test_a_second_failure_blocks_the_runs_task_with_its_reason_and_the_output_names_it(world):
    done = world.lore(
        ["record", "create", "--kind", "task", "--title", "The run task", "--status", "in-progress"], "body\n"
    )
    assert done.returncode == 0, done.stderr
    world.open()
    world.next("--task", "the-run-task")
    world.returned()
    world.next()

    r = world.returned(worker_id="w2")

    assert r.code == 0, r.err
    out = r.json
    assert out["verdict"] == "failed" and out["blocked"] == {"task": "the-run-task", "recorded": True}
    assert "report-missing" in out["message"] and "the-run-task" in out["message"]
    shown = json.loads(world.lore(["record", "show", "--json", "task/the-run-task"]).stdout)
    assert shown["sidecar"]["status"] == "blocked"
    assert shown["sidecar"]["annotations"]["craft/blocked-reason"] == "report-missing"
    assert world.next().json["reason"] == "second-failure"


def _runs_task_and_on_failure_world(world, on_failure):
    done = world.lore(
        ["record", "create", "--kind", "task", "--title", "The run task", "--status", "in-progress"], "body\n"
    )
    assert done.returncode == 0, done.stderr
    doc = json.loads(json.dumps(PROPOSE_CONFIRM_BUILD))
    if on_failure:
        doc["steps"][0]["on_failure"] = on_failure
    world.use(doc).open()
    world.next("--task", "the-run-task")
    world.returned()
    world.next()


def test_a_second_failure_at_a_step_with_on_failure_routes_the_run_and_blocks_no_task(world):
    _runs_task_and_on_failure_world(world, "build")
    calls_before = list(world.lore.calls)

    r = world.returned(worker_id="w2")

    assert r.code == 0, r.err
    out = r.json
    assert out["verdict"] == "failed" and out["reason"] == "report-missing"
    assert out["route"] == "build" and "blocked" not in out
    assert "goes on to step build" in out["message"] and "Run next" in out["message"]
    assert "failed its check 2 times" not in out["message"] and "Tell the operator" not in out["message"]
    assert world.lore.calls == calls_before
    shown = json.loads(world.lore(["record", "show", "--json", "task/the-run-task"]).stdout)
    assert shown["sidecar"]["status"] == "in-progress"
    nxt = world.next().json
    assert (nxt["action"], nxt["step"]) == ("worker", "build")


@pytest.mark.parametrize("lines, carried", [
    ("2026-12-06T10:00:00Z role=planner tool=Read rule=vault-read\n"
     "2026-12-06T10:01:00Z role=checker tool=Write rule=no-current-worker\n", "role=planner tool=Read rule=vault-read"),
    ("2026-12-06T10:00:00Z role=checker tool=Write rule=no-current-worker\n"
     "2026-12-06T10:01:00Z role=planner tool=Grep rule=plugin-read log-only\n", None)],
    ids=["own-role-denial", "other-role-and-log-only"])
def test_a_second_failure_that_routes_on_carries_the_roles_latest_blocking_denial(world, lines, carried):
    _runs_task_and_on_failure_world(world, "build")
    (world.run_root() / worker_guard.DENIALS_FILE).write_text(lines)

    out = world.returned(worker_id="w2").json

    stored = worker_guard.stored_failure_denial(world.run_root(), 1)
    assert out.get("denial") == carried
    assert (carried is None) == (stored is None) == ("guard" not in out["message"])
    if carried:
        assert f"latest denial in this run: {carried}." in out["message"]
        assert stored == ("planner", "Read", "vault-read")


def _on_failure_world_with_denial_before_entry(world):
    done = world.lore(
        ["record", "create", "--kind", "task", "--title", "The run task", "--status", "in-progress"], "body\n"
    )
    assert done.returncode == 0, done.stderr
    doc = json.loads(json.dumps(PROPOSE_CONFIRM_BUILD))
    doc["steps"][0]["on_failure"] = "build"
    world.use(doc).open()
    (world.run_root() / worker_guard.DENIALS_FILE).write_text(
        "2026-12-06T10:00:00Z role=planner tool=Read rule=vault-read\n"
    )
    world.next("--task", "the-run-task")
    world.returned()
    world.next()


def test_a_failure_that_routes_on_names_no_denial_an_earlier_visit_of_the_role_left(world):
    _on_failure_world_with_denial_before_entry(world)

    out = world.returned(worker_id="w2").json

    assert out["route"] == "build" and "denial" not in out
    assert "guard" not in out["message"]
    assert worker_guard.stored_failure_denial(world.run_root(), 1) is None


@pytest.mark.parametrize("blocker", ["regular-file", "read-only-folder"])
def test_a_failure_that_routes_on_still_prints_its_route_when_the_denial_cannot_be_stored(world, blocker):
    _runs_task_and_on_failure_world(world, "build")
    (world.run_root() / worker_guard.DENIALS_FILE).write_text(
        "2026-12-06T10:00:00Z role=planner tool=Read rule=vault-read\n"
    )
    folder = world.run_root() / worker_guard.FAILURE_DENIALS_FOLDER
    if blocker == "regular-file":
        folder.write_text("x")
    else:
        folder.mkdir(mode=0o500)

    try:
        r = world.returned(worker_id="w2")
    finally:
        if folder.is_dir():
            folder.chmod(0o700)

    assert r.code == 0, r.err
    assert r.json["route"] == "build" and "denial" not in r.json
    assert "goes on to step build" in r.json["message"] and "guard" not in r.json["message"]


def test_a_second_failure_at_a_step_without_on_failure_still_blocks_the_task_and_says_to_stop(world):
    _runs_task_and_on_failure_world(world, None)

    out = world.returned(worker_id="w2").json

    assert out["blocked"] == {"task": "the-run-task", "recorded": True} and "route" not in out
    assert "failed its check 2 times" in out["message"] and "Tell the operator" in out["message"]


def test_a_second_failure_with_no_task_says_no_record_changed(world):
    world.open()
    world.next()
    world.returned()
    world.next()

    r = world.returned(worker_id="w2")

    assert r.json["blocked"] == {"task": None, "recorded": False}
    assert "no record changed" in r.json["message"].lower()
    assert world.lore.calls == []


def test_a_second_format_slip_is_retried_by_returned_and_blocks_no_task(world):
    world.open()
    _write_report(world.next().json, outcome="MAYBE")
    world.returned()
    _write_report(world.next().json, outcome="MAYBE")

    r = world.returned(worker_id="w2")

    assert (r.json["reason"], r.json["retry"]["attempt"]) == ("outcome-unknown", 3)
    assert "blocked" not in r.json
    assert world.next().json["attempt"] == 3


def _park_after_two_failures(world) -> Path:
    world.open()
    world.next()
    world.returned()
    world.next()
    world.returned(worker_id="w2")
    return world.run_root()


def test_the_second_failure_park_message_names_the_latest_worker_guard_denial(world):
    root = _park_after_two_failures(world)
    denials = root / worker_guard.DENIALS_FILE
    denials.write_text("2026-12-06T10:00:00Z role=planner tool=Read rule=vault-read\n")

    first = world.next().json["message"]
    with denials.open("a") as f:
        f.write("2026-12-06T10:01:00Z role=planner tool=Write rule=write-outside-attempt\n")
    second = world.next().json["message"]

    assert "role=planner tool=Read rule=vault-read" in first
    assert "role=planner tool=Write rule=write-outside-attempt" in second
    assert "vault-read" not in second


def test_the_second_failure_park_message_names_no_denial_of_an_earlier_role_or_one_that_only_logged(world):
    root = _park_after_two_failures(world)
    (root / worker_guard.DENIALS_FILE).write_text(
        "2026-12-06T10:00:00Z role=checker tool=Read rule=vault-read\n"
        "2026-12-06T10:01:00Z role=planner tool=Write rule=write-outside-attempt log-only\n"
    )

    message = world.next().json["message"]

    assert "guard" not in message


def test_the_second_failure_park_message_names_the_parked_roles_blocking_denial_past_later_lines_of_others(world):
    root = _park_after_two_failures(world)
    (root / worker_guard.DENIALS_FILE).write_text(
        "2026-12-06T10:00:00Z role=planner tool=Read rule=vault-read\n"
        "2026-12-06T10:01:00Z role=checker tool=Write rule=no-current-worker\n"
        "2026-12-06T10:02:00Z role=planner tool=Grep rule=plugin-read log-only\n"
    )

    message = world.next().json["message"]

    assert "role=planner tool=Read rule=vault-read" in message
    assert "checker" not in message and "plugin-read" not in message


def test_the_second_failure_park_message_names_no_denial_when_the_guard_denied_nothing(world):
    _park_after_two_failures(world)

    message = world.next().json["message"]

    assert "guard" not in message


PROPOSE_BY_THE_SLICE_PROPOSER = {
    "ritual": "alpha",
    "steps": [
        {
            "name": "propose",
            "kind": "worker",
            "agent": "slice-proposer",
            "procedure": ["skills/slice/steps/propose.md"],
            "outcomes": {"DONE": "finish", "BLOCKED": "finish"},
            "success": ["DONE"],
        },
        {"name": "finish", "kind": "end"},
    ],
}


def _guard_denies(world, role, tool, tool_input):
    """Run the real guard rules for a worker of the run's repository, answering `lore vault ls` with the test's
    vault, and require that it blocked the call."""
    listing = [{"name": "default", "scope": "default", "shared": False, "path": str(world.vault), "records": []}]

    def runner(argv, stdin=None):
        if list(argv[:3]) == ["vault", "ls", "--json"]:
            return subprocess.CompletedProcess(argv, 0, json.dumps(listing), "")
        return world.lore(argv)

    allow, why = worker_guard.decide(role, tool, tool_input, {"cwd": str(world.repo)}, env=world.env, runner=runner)
    assert allow is False, why


def test_the_second_failure_park_message_names_the_read_outside_scope_rule_the_guard_recorded(world, tmp_path):
    world.use(PROPOSE_BY_THE_SLICE_PROPOSER)
    _park_after_two_failures(world)
    outside = tmp_path / "home" / ".ssh" / "id_stand_in"
    _guard_denies(world, "slice-proposer", "Read", {"file_path": str(outside)})

    message = world.next().json["message"]

    assert "role=slice-proposer tool=Read rule=read-outside-scope" in message
    assert str(outside.parent) not in message


HOOK_ENTRY = Path(__file__).resolve().parents[3] / "trailhead" / "harness" / "claude_code_pre_tool_use.py"
SUBAGENT_PAYLOAD = (
    Path(__file__).resolve().parents[3] / "trailhead" / "tests" / "fixtures" / "pre_tool_use" / "subagent.json"
)


def _hook_denies(world, role, tool, tool_input):
    """Run the real pre-tool-use hook entry as a process for a worker of the run's repository, answering
    `lore vault ls` with the test's vault, and require that it blocked the call (exit 2)."""
    bin_dir = world.tmp_path / "hook-bin"
    bin_dir.mkdir(exist_ok=True)
    listing = [{"name": "default", "scope": "default", "shared": False, "path": str(world.vault), "records": []}]
    lore = bin_dir / "lore"
    lore.write_text(
        '#!/bin/sh\n[ "$1 $2 $3" = "vault ls --json" ] || exit 1\ncat <<\'EOF\'\n' + json.dumps(listing) + "\nEOF\n"
    )
    lore.chmod(0o755)
    payload = json.loads(SUBAGENT_PAYLOAD.read_text())
    payload.update(agent_type=f"craft:{role}", tool_name=tool, tool_input=tool_input, cwd=str(world.repo))
    done = subprocess.run(
        [sys.executable, str(HOOK_ENTRY)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        env={
            **world.env,
            "TRAILHEAD_GUARD_RULES": str(SCRIPTS / "worker_guard.py"),
            "TRAILHEAD_STATE_DIR": str(world.tmp_path / "state"),
            "PATH": f"{bin_dir}{os.pathsep}{world.env['PATH']}",
        },
        cwd=world.tmp_path,
        timeout=60,
    )
    assert done.returncode == 2, done.stderr


def _start_oneoff(world, tmp_path):
    brief = tmp_path / "brief.md"
    brief.write_text("x\n")
    r = world.engine("oneoff", "--file", str(brief), steps=False)
    assert r.code == 0, r.err


def test_a_returned_oneoff_names_the_oneoff_write_rule_the_hook_recorded_for_it(world, tmp_path):
    world.open()
    _start_oneoff(world, tmp_path)
    target = tmp_path / "repo" / "secret-target.txt"
    _hook_denies(world, "oneoff-worker", "Write", {"file_path": str(target)})

    r = world.returned(worker_id="w9", branch="oneoff")

    assert r.code == 0, r.err
    assert "role=oneoff-worker tool=Write rule=oneoff-write" in r.json["message"]
    assert str(target.parent) not in r.json["message"]


def test_a_returned_oneoff_names_the_read_outside_scope_rule_the_hook_recorded_for_it(world, tmp_path):
    world.open()
    _start_oneoff(world, tmp_path)
    outside = tmp_path / "home" / ".ssh" / "id_stand_in"
    _hook_denies(world, "oneoff-worker", "Read", {"file_path": str(outside)})

    r = world.returned(worker_id="w9", branch="oneoff")

    assert r.code == 0, r.err
    assert "role=oneoff-worker tool=Read rule=read-outside-scope" in r.json["message"]
    assert str(outside.parent) not in r.json["message"]


def test_a_returned_oneoff_names_no_denial_when_the_guard_denied_it_nothing(world, tmp_path):
    world.open()
    _start_oneoff(world, tmp_path)

    r = world.returned(worker_id="w9", branch="oneoff")

    assert "guard" not in r.json["message"]


def test_a_returned_oneoff_does_not_name_a_denial_an_earlier_oneoff_of_the_same_run_was_given(world, tmp_path):
    world.open()
    _start_oneoff(world, tmp_path)
    _hook_denies(world, "oneoff-worker", "Write", {"file_path": str(tmp_path / "repo" / "secret-target.txt")})
    world.returned(worker_id="w9", branch="oneoff")
    _start_oneoff(world, tmp_path)

    r = world.returned(worker_id="w10", branch="oneoff")

    assert r.code == 0, r.err
    assert "guard" not in r.json["message"] and "oneoff-write" not in r.json["message"]


def test_a_returned_oneoff_names_the_denial_given_to_it_though_an_earlier_oneoff_was_denied_too(world, tmp_path):
    world.open()
    _start_oneoff(world, tmp_path)
    _hook_denies(world, "oneoff-worker", "Write", {"file_path": str(tmp_path / "repo" / "secret-target.txt")})
    world.returned(worker_id="w9", branch="oneoff")
    _start_oneoff(world, tmp_path)
    outside = tmp_path / "home" / ".ssh" / "id_stand_in"
    _hook_denies(world, "oneoff-worker", "Read", {"file_path": str(outside)})

    r = world.returned(worker_id="w10", branch="oneoff")

    assert "role=oneoff-worker tool=Read rule=read-outside-scope" in r.json["message"]


# -- loops and caps ---------------------------------------------------------


def test_reaching_end_closes_the_run_and_the_end_action_says_it_closed(world):
    world.use(CREATE_FIRST)
    world.stub.scripts["creator.py"] = [{"outcome": "created"}]
    world.open()

    action = world.next().json

    assert action["action"] == "end" and action["step"] == "finish" and action["closed"] is True
    assert "closed" in action["message"]
    (closed,) = world.log("run-closed")
    assert closed["data"]["outcome"] == "completed"


def _leave_result(world, name, outcome, fields):
    (world.run_root() / name).write_text(json.dumps({"step": name.split("-")[0], "outcome": outcome, "fields": fields}))


def test_the_end_action_after_a_create_names_the_parent_and_the_parents_it_closed_stuck(world):
    world.use(CREATE_FIRST)
    world.stub.scripts["creator.py"] = [{"outcome": "created"}]
    world.open()
    _leave_result(
        world,
        "create-result.json",
        "created",
        {
            "parent": ["task/the-new-slice"],
            "write": [
                "close-stuck | task/an-older-slice | AC3 move to pending checks",
                "task | task/the-new-slice | x",
            ],
        },
    )

    action = world.next().json

    assert action["action"] == "end" and action["closed"] is True
    assert action["parent"] == "task/the-new-slice"
    assert action["closed_stuck"] == ["task/an-older-slice"]


def test_the_end_action_names_no_parent_when_the_last_script_step_created_nothing(world):
    world.use(CREATE_FIRST)
    world.stub.scripts["creator.py"] = [{"outcome": "created"}]
    world.open()
    _leave_result(world, "create-result.json", "stale", {"parent": ["task/not-this-one"], "continue": ["execute"]})

    action = world.next().json

    assert action["action"] == "end" and action["parent"] is None and action["closed_stuck"] == []
    assert action["continue"] is None
    assert action["report"] is None


def test_the_end_action_carries_every_report_line_in_order(world):
    world.use(CREATE_FIRST)
    world.stub.scripts["creator.py"] = [{"outcome": "created"}]
    world.open()
    _leave_result(world, "create-result.json", "created", {"report": ["First line.", "Second line."]})

    action = world.next().json

    assert action["action"] == "end" and action["report"] == "First line.\nSecond line."


def test_the_end_action_carries_the_report_the_last_script_step_left(world):
    world.use(CREATE_FIRST)
    world.stub.scripts["creator.py"] = [{"outcome": "created"}]
    world.open()
    _leave_result(world, "create-result.json", "created", {"report": ["Nothing waiting."]})
    _leave_result(world, "prepare-result.json", "created", {"report": ["a report from another step"]})

    action = world.next().json

    assert action["action"] == "end" and action["closed"] is True
    assert action["report"] == "Nothing waiting."


@pytest.mark.parametrize(
    "fields",
    [{}, {"report": []}, {"report": "bare text"}, {"report": [7]}, {"report": ["bad\x1b[31mred"]},
     {"report": ["two\nlines"]},
     {"report": ["fine", "bad\x1b[31mred"]}, {"report": ["fine", 7]}, {"report": ["fine", "a\u2028b"]}],
    ids=["absent", "empty-list", "not-a-list", "not-text", "escape-character", "line-break",
         "second-value-control", "second-value-not-text", "second-value-separator"],
)
def test_the_end_action_has_no_report_when_the_result_holds_none_that_is_valid(world, fields):
    world.use(CREATE_FIRST)
    world.stub.scripts["creator.py"] = [{"outcome": "created"}]
    world.open()
    _leave_result(world, "create-result.json", "created", fields)

    action = world.next().json

    assert action["action"] == "end" and action["closed"] is True
    assert action["report"] is None


@pytest.mark.parametrize("outcome", ["created", "refused"])
def test_the_end_action_reads_nothing_from_a_result_that_is_a_symlink(outcome, world):
    world.use(CREATE_FIRST)
    world.stub.scripts["creator.py"] = [{"outcome": "created"}]
    world.open()
    elsewhere = world.tmp_path / "elsewhere-result.json"
    elsewhere.write_text(json.dumps({"step": "create", "outcome": outcome, "fields": {
        "report": ["from a linked file"], "parent": ["task/linked"], "reason-code": ["linked-code"]}}))
    (world.run_root() / "create-result.json").symlink_to(elsewhere)

    action = world.next().json

    assert action["action"] == "end"
    assert action["report"] is None and action["parent"] is None and "linked-code" not in action["message"]


def test_the_end_action_has_no_report_when_the_result_file_is_not_valid(world):
    world.use(CREATE_FIRST)
    world.stub.scripts["creator.py"] = [{"outcome": "created"}]
    world.open()
    (world.run_root() / "create-result.json").write_text("not json")

    action = world.next().json

    assert action["action"] == "end" and action["closed"] is True
    assert action["report"] is None


def test_the_end_action_after_an_approval_names_the_parent_and_what_comes_next(world):
    world.use(CREATE_FIRST)
    world.stub.scripts["creator.py"] = [{"outcome": "created"}]
    world.open()
    _leave_result(world, "create-result.json", "approved", {"parent": ["task/the-plan"], "continue": ["execute"]})

    action = world.next().json

    assert action["action"] == "end" and action["closed"] is True
    assert (action["parent"], action["continue"], action["closed_stuck"]) == ("task/the-plan", "execute", [])


def test_the_end_action_has_no_continue_when_the_result_is_not_an_approval(world):
    world.use(CREATE_FIRST)
    world.stub.scripts["creator.py"] = [{"outcome": "created"}]
    world.open()
    _leave_result(world, "create-result.json", "created", {"parent": ["task/the-new-slice"], "continue": ["execute"]})

    action = world.next().json

    assert (action["parent"], action["continue"]) == ("task/the-new-slice", None)


def _one_script_step(name, outcome):
    return {
        "steps": [
            {"name": name, "kind": "script", "script": "creator.py", "outcomes": {outcome: "finish"}},
            {"name": "finish", "kind": "end"},
        ],
    }


def test_the_end_action_after_a_recheck_that_found_the_slice_unshipped_reads_the_shared_prepare_result(world):
    world.use(_one_script_step("recheck", "unshipped"))
    world.stub.scripts["creator.py"] = [{"outcome": "unshipped"}]
    world.open("slice")
    _leave_result(world, "prepare-result.json", "unshipped", {"parent": ["task/the-built-slice"], "branch": ["x"]})

    action = world.next().json

    assert action["action"] == "end" and action["parent"] == "task/the-built-slice"
    assert action["handoff"] == "/portage:pull_request create"


def test_the_end_action_after_a_refused_rebuild_says_why_from_the_shared_prepare_result(world):
    world.use(_one_script_step("rebuild", "refused"))
    world.stub.scripts["creator.py"] = [{"outcome": "refused"}]
    world.open("slice")
    _leave_result(world, "prepare-result.json", "refused", {"reason-code": ["not-pr-closed"]})

    action = world.next().json

    assert action["action"] == "end"
    assert "reason-code: not-pr-closed" in action["message"]


def test_a_recheck_step_of_another_ritual_reads_its_own_result_file_not_the_slice_prepare_result(world):
    world.use(_one_script_step("recheck", "unshipped"))
    world.stub.scripts["creator.py"] = [{"outcome": "unshipped"}]
    world.open("alpha")
    _leave_result(world, "prepare-result.json", "unshipped", {"parent": ["task/the-built-slice"], "branch": ["x"]})
    _leave_result(world, "recheck-result.json", "unshipped", {"parent": ["task/its-own"], "branch": ["x"]})

    action = world.next().json

    assert action["action"] == "end" and action["parent"] == "task/its-own"


def test_the_end_action_after_an_unshipped_run_names_the_parent_and_the_attended_pull_request_command(world):
    world.use(CREATE_FIRST)
    world.stub.scripts["creator.py"] = [{"outcome": "created"}]
    world.open()
    _leave_result(world, "create-result.json", "unshipped", {"parent": ["task/the-built-slice"], "branch": ["x"]})

    action = world.next().json

    assert action["action"] == "end" and action["parent"] == "task/the-built-slice"
    assert action["handoff"] == "/portage:pull_request create"
    assert "--unattended" not in action["handoff"]


@pytest.mark.parametrize(
    "fields",
    [{}, {"parent": []}, {"parent": ["task/x y"]}, {"parent": ["task/x; rm -rf ~"]}, {"parent": ["x"]},
     {"parent": ["task/-bad"]}, {"parent": [7]}],
    ids=["no-parent", "empty-parent", "space", "shell-text", "no-task-prefix", "leading-dash", "not-text"],
)
def test_the_end_action_after_an_unshipped_run_offers_no_command_for_a_parent_that_is_not_name_shaped(world, fields):
    world.use(CREATE_FIRST)
    world.stub.scripts["creator.py"] = [{"outcome": "created"}]
    world.open()
    _leave_result(world, "create-result.json", "unshipped", fields)

    action = world.next().json

    assert action["action"] == "end" and action["handoff"] is None and action["parent"] is None


def test_the_end_action_for_a_complete_spec_hands_off_distill_with_the_runs_own_spec_name(world):
    world.use(CREATE_FIRST)
    world.stub.scripts["creator.py"] = [{"outcome": "created"}]
    world.open()
    _leave_result(world, "create-result.json", "finished", {"result": ["complete"], "spec": ["spec/someone-else"]})

    action = world.next().json

    assert action["action"] == "end" and action["handoff"] == f"/craft:distill spec/{SPEC}"


@pytest.mark.parametrize(
    ("spec", "handoff"),
    [
        ("a-name-shaped-spec", "/craft:distill spec/a-name-shaped-spec"),
        ("x; rm -rf ~", None),
        ("-bad", None),
        ("two words", None),
    ],
    ids=["name-shaped", "shell-text", "leading-dash", "space"],
)
def test_the_end_handoff_for_a_complete_spec_is_distill_only_when_the_opened_spec_is_name_shaped(
    tmp_path, spec, handoff
):
    # run_dir.py's open refuses a spec that is not name-shaped and the event log skips such an event, so the
    # engine's own guard is reached only by handing last_handoff a state whose opened spec was forged.
    (tmp_path / "create-result.json").write_text(
        json.dumps({"step": "create", "outcome": "finished", "fields": {"result": ["complete"]}})
    )
    state = SimpleNamespace(
        events=[{"type": "craft.run.preparation-step.v1", "step": "create", "data": {"outcome": "created"}}],
        opened={"spec": spec, "ritual": "slice"},
    )
    engine = object.__new__(run_engine.Engine)
    engine.root = tmp_path

    assert engine.last_handoff(state, None) == handoff


@pytest.mark.parametrize(
    ("outcome", "fields"),
    [
        ("finished", {"result": ["waiting"]}),
        ("finished", {"result": ["stopped"]}),
        ("finished", {}),
        ("finished", {"result": ["complete\n/craft:evil"]}),
        ("refused", {"result": ["complete"]}),
        ("stale", {"result": ["complete"], "parent": ["task/a"]}),
        ("approved", {"parent": ["task/the-plan"], "continue": ["execute"]}),
        ("created", {"parent": ["task/the-new-slice"]}),
        ("adopted", {"parent": ["task/the-open-slice"]}),
    ],
    ids=["waiting", "stopped", "no-result-field", "result-with-text", "refused", "stale", "approved", "created",
         "adopted"],
)
def test_the_end_action_has_no_handoff_unless_the_run_ended_unshipped_or_complete(world, outcome, fields):
    world.use(CREATE_FIRST)
    world.stub.scripts["creator.py"] = [{"outcome": "created"}]
    world.open()
    _leave_result(world, "create-result.json", outcome, fields)

    action = world.next().json

    assert action["action"] == "end" and action["handoff"] is None


def test_the_end_action_for_a_complete_spec_hands_off_nothing_when_the_result_file_is_a_symlink(world):
    world.use(CREATE_FIRST)
    world.stub.scripts["creator.py"] = [{"outcome": "created"}]
    world.open()
    elsewhere = world.tmp_path / "elsewhere-result.json"
    elsewhere.write_text(json.dumps({"step": "create", "outcome": "finished", "fields": {"result": ["complete"]}}))
    (world.run_root() / "create-result.json").symlink_to(elsewhere)

    action = world.next().json

    assert action["action"] == "end" and action["handoff"] is None


def test_a_loop_script_returning_two_items_then_none_runs_the_body_twice_and_moves_on(world):
    world.use(LOOP)
    world.stub.scripts["lister.py"] = [
        {"outcome": "item", "item": "ac1"},
        {"outcome": "item", "item": "ac2"},
        {"outcome": "none"},
    ]
    world.open()
    bodies = []

    action = world.next().json
    while action["action"] == "worker":
        bodies.append(action["inputs"]["item"])
        world.put_report(action)
        assert world.returned(worker_id=f"w{len(bodies)}").json["verdict"] == "valid"
        action = world.next().json

    assert bodies == ["ac1", "ac2"]
    assert action["action"] == "end" and action["step"] == "wrap"
    assert [c[0] for c in world.stub.script_calls] == ["lister.py"] * 3
    prep = world.log("preparation-step")
    assert [(e["data"]["outcome"], e["data"].get("item")) for e in prep] == [
        ("item", "ac1"),
        ("item", "ac2"),
        ("none", None),
    ]


EXECUTE_BUILD_ROLES = ("execute-assumption-prover", "execute-executor")
EXECUTE_LOOP = {
    "ritual": "execute",
    "steps": [
        {"name": "pick", "kind": "script", "script": "pick.py", "outcomes": {"item": "prove", "none": "wrap"}},
        {
            "name": "prove",
            "kind": "worker",
            "agent": "execute-assumption-prover",
            "procedure": ["agents/execute-assumption-prover.md"],
            "outcomes": {"DONE": "build", "BLOCKED": "need-help"},
            "success": ["DONE"],
        },
        {
            "name": "build",
            "kind": "worker",
            "agent": "execute-executor",
            "procedure": ["agents/execute-executor.md"],
            "outcomes": {
                "DONE": "absorb",
                "DONE_WITH_CONCERNS": "absorb",
                "NEEDS_CONTEXT": "need-help",
                "BLOCKED": "need-help",
            },
            "success": ["DONE", "DONE_WITH_CONCERNS"],
        },
        {"name": "absorb", "kind": "script", "script": "absorb.py", "outcomes": {"absorbed": "pick"}},
        {"name": "need-help", "kind": "ask", "outcomes": {"confirm": "pick", "redirect": "build", "stop": "wrap"}},
        {"name": "wrap", "kind": "end"},
    ],
}


@pytest.fixture
def execute_world(world, tmp_path):
    """A world whose agents directory holds the two shell-holding build roles a ritual's loop names."""
    plugin = tmp_path / "execute-plugin"
    (plugin / "agents").mkdir(parents=True)
    for role in EXECUTE_BUILD_ROLES:
        (plugin / "agents" / f"{role}.md").write_text(
            f"---\nname: {role}\ntools: Read, Grep, Glob, Write, Edit, Bash\n---\nbody\n"
        )
    world.agents_dir = plugin / "agents"
    world.use(EXECUTE_LOOP)
    world.stub.scripts["absorb.py"] = [{"outcome": "absorbed"}]
    return world


def _run_worker(world, action, outcome="DONE", worker_id="w1"):
    world.put_report(action, outcome=outcome)
    assert world.returned(worker_id=worker_id).json["verdict"] == "valid"
    return world.next().json


def test_a_loop_of_the_two_execute_build_roles_runs_both_for_each_item_and_leaves_on_none(execute_world):
    world = execute_world
    world.stub.scripts["pick.py"] = [
        {"outcome": "item", "item": "t1"},
        {"outcome": "item", "item": "t2"},
        {"outcome": "none"},
    ]
    world.open()
    seen = []

    action = world.next().json
    while action["action"] == "worker":
        seen.append((action["step"], action["agent"], action["inputs"]["item"]))
        action = _run_worker(world, action, worker_id=f"w{len(seen)}")

    assert seen == [
        ("prove", "execute-assumption-prover", "t1"),
        ("build", "execute-executor", "t1"),
        ("prove", "execute-assumption-prover", "t2"),
        ("build", "execute-executor", "t2"),
    ]
    assert action["action"] == "end" and action["step"] == "wrap"
    assert [c[0] for c in world.stub.script_calls] == ["pick.py", "absorb.py", "pick.py", "absorb.py", "pick.py"]


@pytest.mark.parametrize(
    "outcome, reaches",
    [
        ("DONE", ("script", "absorb")),
        ("DONE_WITH_CONCERNS", ("script", "absorb")),
        ("NEEDS_CONTEXT", ("ask", "need-help")),
        ("BLOCKED", ("ask", "need-help")),
    ],
)
def test_an_execute_executor_outcome_is_routed_to_the_step_the_file_names(execute_world, outcome, reaches):
    world = execute_world
    world.stub.scripts["pick.py"] = [{"outcome": "item", "item": "t1"}, {"outcome": "none"}]
    world.open()
    action = _run_worker(world, world.next().json)
    assert (action["action"], action["step"]) == ("worker", "build")

    action = _run_worker(world, action, outcome=outcome, worker_id="w2")

    kind, step = reaches
    if kind == "script":
        assert [c[0] for c in world.stub.script_calls] == ["pick.py", "absorb.py", "pick.py"]
        assert action["action"] == "end"
    else:
        assert (action["action"], action["step"]) == (kind, step)
        assert [c[0] for c in world.stub.script_calls] == ["pick.py"]


def test_a_second_failed_attempt_of_execute_executor_parks_second_failure_and_blocks_the_parent(execute_world):
    hist = shape_worker_started("build", "need-help", "DONE", "BLOCKED").started("build", 1, 1, role="execute-executor")
    hist.verdict("build", 1, 1, "failed", "report-missing").retried("build", 1, 2)
    hist.started("build", 1, 2, model="opus", role="execute-executor")
    hist.verdict("build", 1, 2, "failed", "report-missing")
    doc = steps.validate_steps(EXECUTE_LOOP, agents_dir=execute_world.agents_dir, harness_names=[])

    action = run_engine.next_action(hist.evs, doc)

    assert (action["action"], action["reason"], action["step"]) == ("park", "second-failure", "build")


def _self_loop_with_limit(limit):
    doc = copy.deepcopy(SELF_LOOP)
    if limit is not None:
        doc["steps"][0]["item_limit"] = limit
    return doc


@pytest.mark.parametrize("limit,parks_after", [(None, 21), (3, 4), (25, 26)])
def test_a_loop_script_that_never_returns_none_parks_at_the_item_cap(world, limit, parks_after):
    world.use(_self_loop_with_limit(limit))
    world.stub.scripts["lister.py"] = [{"outcome": "item", "item": "again"}]
    world.open()

    action = world.next().json

    assert action["action"] == "park" and action["reason"] == "loop-cap" and action["step"] == "each"
    items = [e for e in world.log("preparation-step") if e["data"]["outcome"] == "item"]
    assert len(items) == parks_after


def test_a_loop_returning_exactly_its_own_limit_of_items_then_none_reaches_its_end(world):
    world.use(_self_loop_with_limit(3))
    world.stub.scripts["lister.py"] = [{"outcome": "item", "item": "x"}] * 3 + [{"outcome": "none"}]
    world.open()

    action = world.next().json

    assert action["action"] == "end" and action["step"] == "wrap"


def test_the_loop_cap_park_names_the_steps_own_limit(world):
    world.use(_self_loop_with_limit(3))
    world.stub.scripts["lister.py"] = [{"outcome": "item", "item": "again"}]
    world.open()

    action = world.next().json

    assert action["limit"] == 3
    assert "more than 3 items" in action["message"] and "20" not in action["message"]


def test_the_loop_cap_park_names_the_engine_limit_when_the_step_sets_none(world):
    world.use(_self_loop_with_limit(None))
    world.stub.scripts["lister.py"] = [{"outcome": "item", "item": "again"}]
    world.open()

    action = world.next().json

    assert action["limit"] == run_engine.ITEM_CAP
    assert "more than 20 items" in action["message"]


def test_a_propose_stale_cycle_parks_at_the_step_visit_cap(world):
    world.use(STALE_CYCLE)
    world.stub.scripts["proposer.py"] = [{"outcome": "proposed"}]
    world.stub.scripts["checker.py"] = [{"outcome": "stale"}]
    world.open()

    action = world.next().json

    assert action["action"] == "park" and action["reason"] == "step-visit-cap" and action["step"] == "propose"
    entered = [e for e in world.log("step-entered") if e["step"] == "propose"]
    assert len(entered) == run_engine.STEP_VISIT_CAP


def test_an_ask_script_ask_cycle_fed_an_answer_each_round_goes_past_the_step_visit_cap(world, tmp_path):
    world.use(ANSWERED_CYCLE)
    world.stub.scripts["worker.py"] = [{"outcome": "done"}]
    world.open()
    words = tmp_path / "w.txt"
    words.write_text("again\n")
    rounds = run_engine.STEP_VISIT_CAP + 2

    for _ in range(rounds):
        action = world.next().json
        assert action["action"] == "ask" and action["step"] == "stop", action
        assert world.engine("answer", "--kind", "redirect", "--file", str(words)).code == 0

    entered = [e for e in world.log("step-entered") if e["step"] == "stop"]
    assert len(entered) == rounds and rounds > run_engine.STEP_VISIT_CAP
    assert world.next().json["action"] == "ask"


def test_a_script_that_fails_parks_and_leaves_the_step_to_run_again(world):
    world.use(CREATE_FIRST)
    world.stub.scripts["creator.py"] = [1]
    world.open()

    action = world.next().json

    assert action["action"] == "park" and action["reason"] == "script-failed" and action["step"] == "create"
    world.stub.scripts["creator.py"] = [{"outcome": "created"}]
    assert world.next().json["action"] == "end"


def test_a_script_that_fails_logs_a_preparation_step_with_the_failure_outcome_before_parking(world):
    world.use(CREATE_FIRST)
    world.stub.scripts["creator.py"] = [1]
    world.open()

    world.next()

    (prep,) = world.log("preparation-step")
    assert prep["step"] == "create" and prep["data"]["outcome"] == "script-failed"
    assert "item" not in prep["data"]


@pytest.mark.parametrize("limit,parks_after", [(None, 21), (3, 4)])
def test_a_failed_loop_script_run_does_not_reset_the_item_count_toward_the_cap(world, limit, parks_after):
    world.use(_self_loop_with_limit(limit))
    world.stub.scripts["lister.py"] = [{"outcome": "item", "item": "again"}] * 2 + [1]
    world.open()

    assert world.next().json["reason"] == "script-failed"
    world.stub.scripts["lister.py"] = [{"outcome": "item", "item": "again"}]
    action = world.next().json

    assert action["reason"] == "loop-cap"
    items = [e for e in world.log("preparation-step") if e["data"]["outcome"] == "item"]
    assert len(items) == parks_after


# -- records over the log ---------------------------------------------------


def test_a_parent_another_run_created_does_not_pre_empt_the_create_step(world):
    world.use(CREATE_FIRST)
    world.stub.parent = "the-slice-parent"
    world.stub.scripts["creator.py"] = [{"outcome": "created"}]
    world.open()

    first = world.next().json
    second = world.next().json

    assert first["action"] == "end" and second["action"] == "end"
    assert [c[0] for c in world.stub.script_calls] == ["creator.py"]


def test_a_parent_this_run_created_is_reported_once_and_the_next_call_advances_into_create(world):
    world.use(CREATE_FIRST)
    world.stub.parent = "the-slice-parent"
    world.stub.created_here = True
    world.stub.scripts["creator.py"] = [{"outcome": "created"}]
    world.open()

    first = world.next().json
    second = world.next().json

    assert first["action"] == "adopt" and first["parent"] == "the-slice-parent"
    assert "create" in first["disagreement"] and "the-slice-parent" in first["disagreement"]
    assert [e["step"] for e in world.log("step-entered")][:1] == ["create"]
    assert second["action"] == "end"
    assert [c[0] for c in world.stub.script_calls] == ["creator.py"]


def test_without_a_parent_the_create_script_runs(world):
    world.use(CREATE_FIRST)
    world.stub.scripts["creator.py"] = [{"outcome": "created"}]
    world.open()

    assert world.next().json["action"] == "end"
    assert [c[0] for c in world.stub.script_calls] == ["creator.py"]


def test_the_default_records_reader_finds_the_slice_parent_linked_to_the_spec(lore):
    for title, label in (("A slice parent", "craft/slice-parent=true"), ("Plain task", "craft/other=true")):
        argv = ["record", "create", "--kind", "task", "--title", title, "--status", "in-progress", "--label", label]
        assert lore(argv + ["--related", f"spec={SPEC}"], "body\n").returncode == 0

    found = run_engine.read_records(SPEC, runner=lore)

    assert found == {"parent": "a-slice-parent", "created_here": False}
    assert run_engine.read_records("another-spec", runner=lore) == {"parent": None, "created_here": False}


@pytest.mark.parametrize("status", ["done", "dropped"])
def test_the_default_records_reader_ignores_a_slice_parent_that_is_no_longer_open(lore, status):
    argv = ["record", "create", "--kind", "task", "--title", "Old parent", "--status", status]
    argv += ["--label", "craft/slice-parent=true", "--label", f"craft/slice-run={RUNID}"]
    assert lore(argv + ["--related", f"spec={SPEC}"], "body\n").returncode == 0

    assert run_engine.read_records(SPEC, runner=lore, run_id=RUNID) == {"parent": None, "created_here": False}


def test_the_default_records_reader_prefers_the_parent_carrying_this_runs_id(lore):
    for title, run in (("A first parent", "20261205T100000Z-aaaaaa"), ("B second parent", RUNID)):
        argv = ["record", "create", "--kind", "task", "--title", title, "--status", "in-progress"]
        argv += ["--label", "craft/slice-parent=true", "--label", f"craft/slice-run={run}"]
        assert lore(argv + ["--related", f"spec={SPEC}"], "body\n").returncode == 0

    found = run_engine.read_records(SPEC, runner=lore, run_id=RUNID)

    assert found == {"parent": "b-second-parent", "created_here": True}
    assert run_engine.read_records(SPEC, runner=lore)["created_here"] is False


@pytest.mark.parametrize("bad", ["bad name;rm", "../up", "x" * 300])
def test_a_record_name_that_is_not_safe_stops_the_run_before_any_command(world, bad):
    world.use(CREATE_FIRST)
    world.stub.parent = bad
    world.open()

    r = world.engine("next")

    assert r.code == 2 and r.reason == "unsafe-record-name"
    assert world.stub.script_calls == [] and world.stub.dispatch_calls == [] and world.stub.usage_calls == []
    assert "step-entered" not in kinds(world)


@pytest.mark.parametrize("bad", ["bad name;rm", "../up", "-x", "x" * 300, "a\nb"])
def test_a_lore_hit_with_an_unsafe_record_name_is_refused_before_any_further_command(bad):
    calls = []

    def runner(argv):
        calls.append(argv)
        hits = [{"id": f"vault/task/{bad}"}, {"id": "vault/task/fine-name"}]
        return SimpleNamespace(returncode=0, stdout=json.dumps({"hits": hits}), stderr="")

    with pytest.raises(run_engine.EngineRefusal) as refused:
        run_engine.read_records(SPEC, runner=runner, run_id=RUNID)

    assert refused.value.code == "unsafe-record-name"
    assert [c[0] for c in calls] == ["search"]


def test_an_unsafe_task_name_in_the_log_stops_the_run_before_any_command(world):
    world.open()
    path = next((world.vault / "events").glob("*/*.jsonl"))
    opened = json.loads(path.read_text().splitlines()[0])
    planted = {
        **opened,
        "id": "0f6c0a9e-5a47-4d0e-9b6a-2c1d7e8f9a0b",
        "type": opened["type"].replace("run-opened", "step-entered"),
        "data": {},
        "seq": 1,
        "step": "propose",
        "task": "x; rm -rf",
    }
    with path.open("a") as f:
        f.write(json.dumps(planted) + "\n")

    r = world.engine("next")

    assert r.code == 2 and r.reason == "unsafe-record-name"
    assert world.stub.dispatch_calls == [] and world.stub.script_calls == [] and world.stub.usage_calls == []


def test_a_skipped_line_the_run_cannot_account_for_stops_it_with_log_gap(world):
    world.open()
    path = next((world.vault / "events").glob("*/*.jsonl"))
    with path.open("a") as f:
        f.write("{not json}\n")

    r = world.engine("next")

    assert r.code == 2 and r.reason == "log-gap"


# -- the operator's words ---------------------------------------------------


def reach_the_ask(world):
    world.open()
    action = world.next().json
    world.put_report(action)
    world.returned()
    return world.next().json


def test_next_renders_the_ask_message_and_writes_an_ask_event_linking_it(world):
    action = reach_the_ask(world)

    assert action["action"] == "ask" and action["step"] == "confirm"
    message = world.stop_message(action)
    assert message.is_absolute() and message.read_text().strip()
    assert "run_engine.py answer" in message.read_text()
    ask = world.log("ask")[0]
    assert ask["data"]["messagesha"] == events.short_hash(message.read_bytes())
    assert action["outcomes"] == ["confirm", "redirect", "stop"]


def test_the_ask_message_shows_the_decision_the_worker_reported(world):
    world.open()
    action = world.next().json
    decision = {"question": "Which flavour?", "options": ["plain", "spicy"], "recommendation": "plain"}
    world.put_report(action, decision=decision)
    world.returned()

    message = Path(world.next().json["message_file"]).read_text()

    assert "Which flavour?" in message and "spicy" in message


SECRET = "ghp_" + "A1b2C3d4" * 4 + "wxyz"


@pytest.mark.parametrize("kind", ["confirm", "answers"])
def test_answer_stores_the_exact_bytes_and_the_event_holds_only_its_path_and_hash(world, tmp_path, kind):
    if kind == "answers":
        _reach_answers_ask(world)
        raw = json.dumps(
            {
                "flavour": {"choice": "plain", "words": f"token: {SECRET}\r\né"},
                "size.1": {"choice": None, "words": "bigger"},
            }
        ).encode()
        nxt = "apply"
    else:
        reach_the_ask(world)
        raw = f"go ahead\r\ntoken: {SECRET}\né\x00".encode()
        nxt = "build"
    words = tmp_path / "words.txt"
    words.write_bytes(raw)

    r = world.engine("answer", "--kind", kind, "--file", str(words))

    assert r.code == 0, r.err
    event = world.log("operator-answer")[0]
    stored = world.run_root() / event["data"]["answerpath"]
    assert stored.read_bytes() == raw
    assert event["data"]["answersha"] == events.short_hash(raw)
    assert event["data"]["akind"] == kind and event["data"]["outcome"] == kind
    assert SECRET not in "".join(p.read_text() for p in world.vault.rglob("*.jsonl"))
    assert world.next().json["step"] == nxt


def _plant_answer_file(path, shape):
    if shape == "over-the-limit":
        path.write_bytes(b"x" * (run_engine.MAX_INPUT_BYTES + 1))
    elif shape == "symlink":
        real = path.parent / "real-words.txt"
        real.write_text("go ahead\n")
        path.symlink_to(real)
    else:
        os.mkfifo(path)


@pytest.mark.parametrize(
    "shape,reason",
    [("over-the-limit", "too-large"), ("symlink", "file-unreadable"), ("fifo", "file-unreadable")],
)
def test_an_answer_file_that_is_oversized_a_symlink_or_a_fifo_is_refused_and_nothing_is_stored(
    world, tmp_path, shape, reason
):
    reach_the_ask(world)
    words = tmp_path / "words.txt"
    _plant_answer_file(words, shape)

    r = world.engine("answer", "--kind", "confirm", "--file", str(words))

    assert r.code == 2 and r.reason == reason
    assert world.log("operator-answer") == []
    assert not (world.run_root() / "answers").exists()


def test_answer_routes_by_the_outcome_it_names_and_refuses_one_the_ask_does_not_offer(world, tmp_path):
    reach_the_ask(world)
    words = tmp_path / "w.txt"
    words.write_text("no, again\n")

    bad = world.engine("answer", "--kind", "choose", "--outcome", "nowhere", "--file", str(words))
    assert bad.code == 2 and bad.reason == "outcome-unknown"
    assert world.log("operator-answer") == []

    plain = world.engine("answer", "--kind", "answers", "--file", str(words))
    assert plain.code == 2 and plain.reason == "no-questions-asked"
    assert world.log("operator-answer") == []

    ok = world.engine("answer", "--kind", "redirect", "--file", str(words))
    assert ok.code == 0, ok.err
    assert world.next().json["step"] == "propose"


PLAN_KINDS = ["approve", "reply", "council"]


def plan_ask_doc(*outcomes):
    return {
        "steps": [
            {"name": "review", "kind": "ask", "outcomes": {**{o: "finish" for o in outcomes}, "stop": "finish"}},
            {"name": "finish", "kind": "end"},
        ]
    }


@pytest.mark.parametrize("kind", PLAN_KINDS)
def test_an_answer_kind_the_step_routes_is_stored_and_its_event_carries_the_kind(world, tmp_path, kind):
    world.use(plan_ask_doc(*PLAN_KINDS))
    world.open()
    assert world.next().json["action"] == "ask"
    words = tmp_path / "w.txt"
    words.write_bytes(b"my words\n")

    r = world.engine("answer", "--kind", kind, "--file", str(words))

    assert r.code == 0, r.err
    (event,) = world.log("operator-answer")
    assert event["data"]["akind"] == kind and event["data"]["outcome"] == kind
    assert (world.run_root() / event["data"]["answerpath"]).read_bytes() == b"my words\n"
    assert world.next().json["step"] == "finish"


@pytest.mark.parametrize("kind", PLAN_KINDS)
def test_an_answer_kind_the_step_does_not_route_is_refused_and_stores_nothing(world, tmp_path, kind):
    world.use(plan_ask_doc("confirm"))
    world.open()
    assert world.next().json["action"] == "ask"
    words = tmp_path / "w.txt"
    words.write_text("hi\n")

    r = world.engine("answer", "--kind", kind, "--file", str(words))

    assert r.code == 2 and r.reason == "outcome-unknown"
    assert world.log("operator-answer") == []
    assert not (world.run_root() / "answers").exists() or not list((world.run_root() / "answers").rglob("*.txt"))


def test_an_ask_lists_as_answer_kinds_only_the_outcomes_it_routes_that_are_answer_kinds_plus_stop(world):
    world.use(plan_ask_doc("approve", "reply"))
    world.open()

    action = world.next().json

    assert action["answer_kinds"] == ["stop", "approve", "reply"]


def test_an_ask_with_no_stop_outcome_still_offers_stop_as_an_answer_kind():
    step = {"name": "review", "kind": "ask", "outcomes": {"approve": "finish"}}

    assert run_engine.answer_kinds(step) == ["stop", "approve"]


def test_the_slice_stop_ask_lists_exactly_its_own_five_answer_kinds():
    doc = steps.load_steps(SLICE_STEPS, agents_dir=AGENTS, harness_names=[])

    assert run_engine.answer_kinds(doc["steps"]["stop"]) == ["confirm", "redirect", "stop", "choose", "free"]


def test_answer_with_no_ask_open_is_refused(world, tmp_path):
    world.open()
    world.next()
    words = tmp_path / "w.txt"
    words.write_text("hi\n")

    r = world.engine("answer", "--kind", "confirm", "--file", str(words))

    assert r.code == 2 and r.reason == "no-ask-open"


def test_answer_that_stops_with_no_stop_outcome_parks_the_run(world, tmp_path):
    world.use(
        {
            "steps": [
                {"name": "confirm", "kind": "ask", "outcomes": {"confirm": "finish"}},
                {"name": "finish", "kind": "end"},
            ]
        }
    )
    world.open()
    assert world.next().json["action"] == "ask"
    words = tmp_path / "w.txt"
    words.write_text("stop\n")

    assert world.engine("answer", "--kind", "stop", "--file", str(words)).code == 0

    action = world.next().json
    assert action["action"] == "park" and action["reason"] == "operator-stopped"


def test_a_decision_event_is_written_before_decide_returns(world):
    world.open()
    world.next()

    r = world.engine("decide", "--option", "1", "--basis", "operator", steps=False)

    assert r.code == 0, r.err
    decision = world.log("decision")
    assert [e["data"]["option"] for e in decision] == [1] and decision[0]["data"]["basis"] == "operator"
    assert decision[0]["step"] == "propose"


def test_decide_refuses_a_basis_outside_the_closed_set(world):
    world.open()

    r = world.engine("decide", "--option", "1", "--basis", "whim", steps=False)

    assert r.code == 2 and r.reason == "usage"
    assert world.log("decision") == []


def test_oneoff_starts_the_oneoff_worker_as_an_ordinary_worker_even_where_dispatch_offers_a_fork(world, tmp_path):
    world.open()
    brief = tmp_path / "brief.md"
    brief.write_text("look into this\n")

    r = world.engine("oneoff", "--file", str(brief), steps=False)

    assert r.code == 0, r.err
    action = r.json
    assert action["action"] == "worker" and action["dispatch"]["kind"] == "ordinary"
    assert action["dispatch"]["arguments"] == {"subagent_type": "craft:oneoff-worker", "model": "sonnet"}
    assert Path(action["inputs"]["brief"]).read_text() == "look into this\n"
    assert action["procedure"] == [str(AGENTS / "oneoff-worker.md")]
    assert world.stub.dispatch_calls == [("oneoff-worker", "ordinary", "sonnet")]
    assert world.log("worker-started")[0]["data"]["wkind"] == "ordinary"


def _brief(tmp_path, text="x\n"):
    brief = tmp_path / "brief.md"
    brief.write_text(text)
    return brief


def _append_oneoff_started(world):
    opened = world.log("run-opened")[0]
    events.append_event(
        "worker-started",
        {"role": "oneoff-worker", "wkind": "ordinary"},
        runid=opened["runid"],
        workspace=opened["workspace"],
        session=opened["session"],
        ritual=opened["ritual"],
        step="oneoff",
        seq=0,
        branch="oneoff",
        attempt=0,
        spec=opened["spec"],
        host="other-host",
        now=lambda: datetime.now(timezone.utc),
        vault_root=world.vault,
        env=world.env,
    )


@pytest.mark.parametrize("offered", ["forked", "teleported", None], ids=["fork", "unknown-kind", "no-kind"])
def test_oneoff_parks_dispatch_refused_when_the_dispatch_returned_is_not_an_ordinary_worker(world, tmp_path, offered):
    ordinary = world.stub.dispatch

    def reply_of_the_wrong_kind(role, kind, model):
        reply = {**ordinary(role, "ordinary", model), "kind": offered}
        if offered is None:
            del reply["kind"]
        return reply

    world.stub.dispatch = reply_of_the_wrong_kind
    world.open()

    r = world.engine("oneoff", "--file", str(_brief(tmp_path)), steps=False)

    assert r.code == 0, r.err
    assert r.json["action"] == "park" and r.json["reason"] == "dispatch-refused" and r.json["role"] == "oneoff-worker"
    assert world.log("worker-started") == []
    assert not (world.run_root() / "oneoff").exists()


def test_a_second_oneoff_while_one_is_open_is_refused_and_the_first_can_still_be_returned_once(world, tmp_path):
    world.open()
    _start_oneoff(world, tmp_path)

    second = world.engine("oneoff", "--file", str(_brief(tmp_path)), steps=False)

    assert second.code == 2 and second.reason == "oneoff-already-open"
    assert len(world.log("worker-started")) == 1
    assert len(list((world.run_root() / "oneoff").glob("*-brief-*.txt"))) == 1
    assert len(list((world.run_root() / "oneoff").glob("*-denials-mark-*.txt"))) == 1
    assert world.returned(worker_id="w1", branch="oneoff").code == 0
    assert len(world.log("worker-finished")) == 1
    again = world.returned(worker_id="w2", branch="oneoff")
    assert again.code == 2 and again.reason == "no-open-attempt"


def test_a_oneoff_starts_normally_once_the_earlier_one_has_returned(world, tmp_path):
    world.open()
    _start_oneoff(world, tmp_path)
    world.returned(worker_id="w1", branch="oneoff")

    second = world.engine("oneoff", "--file", str(_brief(tmp_path)), steps=False)

    assert second.code == 0, second.err
    assert second.json["action"] == "worker"
    assert len(world.log("worker-started")) == 2


def test_oneoff_dispatches_before_the_lock_and_checks_the_log_after_it(world, tmp_path):
    ordinary = world.stub.dispatch
    dispatched = threading.Event()

    def seen(role, kind, model):
        dispatched.set()
        return ordinary(role, kind, model)

    world.stub.dispatch = seen
    world.open()
    root = world.run_root()
    answered = []

    def start():
        answered.append(world.engine("oneoff", "--file", str(_brief(tmp_path)), steps=False))

    worker = threading.Thread(target=start)
    saw_dispatch = False
    try:
        with run_dir._locked(root, "other-host", lambda: datetime.now(timezone.utc)):
            worker.start()
            saw_dispatch = dispatched.wait(5)
            _append_oneoff_started(world)
    finally:
        worker.join(30)

    assert saw_dispatch
    assert answered[0].code == 2 and answered[0].reason == "oneoff-already-open"
    assert len(world.log("worker-started")) == 1
    assert not (root / "oneoff").exists()


def test_a_refused_oneoff_dispatch_takes_no_lock(world, tmp_path):
    world.stub.no_dispatch.add(("oneoff-worker", "ordinary"))
    world.open()
    root = world.run_root()
    answered = []

    def start():
        answered.append(world.engine("oneoff", "--file", str(_brief(tmp_path)), steps=False))

    worker = threading.Thread(target=start)
    returned_at_once = False
    try:
        with run_dir._locked(root, "other-host", lambda: datetime.now(timezone.utc)):
            worker.start()
            worker.join(10)
            returned_at_once = not worker.is_alive()
    finally:
        worker.join(30)

    assert returned_at_once
    assert answered[0].json["reason"] == "dispatch-refused"
    assert world.log("worker-started") == []


@pytest.mark.parametrize(
    "started, finished, open_count",
    [(0, 0, 0), (1, 0, 1), (1, 1, 0), (2, 1, 1)],
)
def test_open_oneoffs_counts_the_started_oneoffs_not_yet_finished(started, finished, open_count):
    def ev(kind, branch="oneoff", seq=3):
        return {"type": f"craft.run.{kind}.v1", "seq": seq, "branch": branch, "data": {}}

    log = [ev("worker-started")] * started + [ev("worker-finished")] * finished
    log += [ev("worker-started", seq=2), ev("worker-started", branch="worker")]

    assert len(run_engine.open_oneoffs(log, 3)) == open_count


def test_oneoff_starts_the_oneoff_worker_when_it_is_named(world, tmp_path):
    world.open()
    brief = tmp_path / "brief.md"
    brief.write_text("look into this\n")

    r = world.engine("oneoff", "--file", str(brief), "--role", "oneoff-worker", steps=False)

    assert r.code == 0, r.err
    assert r.json["agent"] == "oneoff-worker" and r.json["dispatch"]["kind"] == "ordinary"
    assert world.stub.dispatch_calls == [("oneoff-worker", "ordinary", "sonnet")]


@pytest.mark.parametrize("role", ["consistency-auditor", "followup-checker"])
def test_oneoff_refuses_a_read_only_role_the_guard_does_not_confine(role, world, tmp_path):
    world.open()
    brief = tmp_path / "brief.md"
    brief.write_text("look into this\n")

    r = world.engine("oneoff", "--file", str(brief), "--role", role, steps=False)

    assert r.code == 2 and r.reason == "oneoff-role-not-oneoff-worker"
    assert world.stub.dispatch_calls == [] and world.log("worker-started") == []


def test_oneoff_refuses_the_executor_role(world, tmp_path):
    world.open()
    brief = tmp_path / "brief.md"
    brief.write_text("look into this\n")

    r = world.engine("oneoff", "--file", str(brief), "--role", "executor", steps=False)

    assert r.code == 2 and r.reason == "oneoff-role-not-read-only"
    assert world.stub.dispatch_calls == [] and world.log("worker-started") == []


def _probe_oneoff(world, tmp_path, tools):
    agents = tmp_path / "agents"
    agents.mkdir()
    (agents / "probe.md").write_text(f"---\nname: probe\ntools: {tools}\n---\nbody\n")
    world.open()
    brief = tmp_path / "brief.md"
    brief.write_text("x\n")
    return world.engine("oneoff", "--file", str(brief), "--role", "probe", steps=False, agents_dir=agents)


@pytest.mark.parametrize(
    "tool",
    [
        "Bash",
        "Bash(*)",
        "Bash(ls)",
        "Bash(git status:*)",
        "Bash(git blame:*)",
        "Bash (ls:*)",
        "Monitor",
        "Write",
        "Edit",
        "MultiEdit",
        "NotebookEdit",
        "WebFetch",
        "WebSearch",
        "Write (src/*)",
        "Edit (x)",
        "WebFetch (domain:x)",
        "mcp__server__write",
        "Skill",
        "TodoWrite",
    ],
)
def test_oneoff_refuses_a_role_holding_any_tool_beyond_read_grep_and_glob(tool, world, tmp_path):
    r = _probe_oneoff(world, tmp_path, f"Read, Grep, Glob, {tool}")

    assert r.code == 2 and r.reason == "oneoff-role-not-read-only"
    assert world.stub.dispatch_calls == [] and world.log("worker-started") == []


@pytest.mark.parametrize("tools", ["Read, Grep, Glob", "Read(src/*), Grep, Glob", "Read (src/*), Grep, Glob"])
def test_oneoff_dispatches_a_role_holding_only_read_grep_and_glob(tools, world, tmp_path):
    agents = tmp_path / "agents"
    agents.mkdir()
    (agents / "oneoff-worker.md").write_text(f"---\nname: oneoff-worker\ntools: {tools}\n---\nbody\n")
    world.open()
    brief = tmp_path / "brief.md"
    brief.write_text("x\n")

    r = world.engine("oneoff", "--file", str(brief), steps=False, agents_dir=agents)

    assert r.code == 0 and r.json["action"] == "worker" and r.json["agent"] == "oneoff-worker"
    assert len(world.log("worker-started")) == 1


def test_oneoff_remedy_names_read_grep_and_glob_only(world, tmp_path):
    r = _probe_oneoff(world, tmp_path, "Read, Bash")

    (remedy,) = [ln for ln in r.err.splitlines() if "next:" in ln]
    assert "Read, Grep and Glob" in remedy and "Bash" not in remedy


def test_a_oneoff_on_a_closed_run_is_refused_run_closed_and_starts_nothing(world, tmp_path):
    world.use(CREATE_FIRST)
    world.stub.scripts["creator.py"] = [{"outcome": "created"}]
    world.open()
    world.next()
    brief = tmp_path / "brief.md"
    brief.write_text("x\n")

    r = world.engine("oneoff", "--file", str(brief), steps=False)

    assert r.code == 2 and r.reason == "run-closed", r.err
    assert world.stub.dispatch_calls == [] and world.log("worker-started") == []


def test_a_oneoff_whose_run_closes_after_the_dispatch_is_refused_run_closed_and_writes_nothing(world, tmp_path):
    ordinary = world.stub.dispatch

    def dispatch_then_another_session_closes_the_run(role, kind, model):
        _append_at_the_current_step(world, "run-closed", {"outcome": "completed"}, "run", 0)
        return ordinary(role, kind, model)

    world.stub.dispatch = dispatch_then_another_session_closes_the_run
    world.open()

    r = world.engine("oneoff", "--file", str(_brief(tmp_path)), steps=False)

    assert (r.code, r.reason) == (2, "run-closed")
    assert world.log("worker-started") == []
    assert not (world.run_root() / "oneoff").exists()


def test_oneoff_refuses_a_role_whose_agent_file_has_no_tools_line(world, tmp_path):
    agents = tmp_path / "agents"
    agents.mkdir()
    (agents / "probe.md").write_text("---\nname: probe\n---\nbody\n")
    world.open()
    brief = tmp_path / "brief.md"
    brief.write_text("x\n")

    r = world.engine("oneoff", "--file", str(brief), "--role", "probe", steps=False, agents_dir=agents)

    assert r.code == 2 and r.reason == "agent-tools-missing"
    assert world.stub.dispatch_calls == [] and world.log("worker-started") == []


@pytest.mark.parametrize("role", ["builder", "advocate", "breaker", "researcher"])
def test_oneoff_refuses_a_role_whose_definition_can_start_another_agent(role, world, tmp_path):
    world.open()
    brief = tmp_path / "brief.md"
    brief.write_text("look into this\n")

    r = world.engine("oneoff", "--file", str(brief), "--role", role, steps=False)

    assert r.code == 2 and r.reason == "agent-can-start-agent"
    assert world.stub.dispatch_calls == [] and world.log("worker-started") == []


def test_oneoff_refuses_a_role_that_has_no_agent_definition(world, tmp_path):
    world.open()
    brief = tmp_path / "brief.md"
    brief.write_text("x\n")

    r = world.engine("oneoff", "--file", str(brief), "--role", "no-such-agent", steps=False)

    assert r.code == 2 and r.reason == "unknown-agent"
    assert world.stub.dispatch_calls == []


def test_oneoff_parks_when_dispatch_offers_no_ordinary_worker_whatever_it_offers_for_a_fork(world, tmp_path):
    world.stub.no_dispatch.add(("oneoff-worker", "ordinary"))
    world.open()
    brief = tmp_path / "brief.md"
    brief.write_text("x\n")

    r = world.engine("oneoff", "--file", str(brief), steps=False)

    assert r.json["action"] == "park" and r.json["reason"] == "dispatch-refused" and r.json["role"] == "oneoff-worker"
    assert world.stub.dispatch_calls == [("oneoff-worker", "ordinary", "sonnet")]
    assert world.log("worker-started") == []


def test_a_oneoff_workers_usage_is_recorded_on_a_worker_finished_event_when_the_session_reports_it_returned(
    world, tmp_path
):
    world.stub.worker_usage["w9"] = model_usage(input_tokens=7, output_tokens=21)
    world.open()
    brief = tmp_path / "brief.md"
    brief.write_text("look into this\n")
    world.engine("oneoff", "--file", str(brief), steps=False)

    r = world.returned(worker_id="w9", branch="oneoff")

    assert r.code == 0, r.err
    (finished,) = world.log("worker-finished")
    assert finished["branch"] == "oneoff" and finished["data"]["workerid"] == "w9"
    assert finished["data"]["usage"] == {"claude-sonnet-4-5": {"in": 7, "cache_write": 0, "cache_read": 0, "out": 21}}


def test_a_oneoff_cannot_take_the_usage_of_a_worker_whose_return_was_already_recorded(world, tmp_path):
    world.stub.worker_usage["w1"] = model_usage(input_tokens=10, output_tokens=40)
    world.open()
    world.put_report(world.next().json)
    world.returned()
    brief = tmp_path / "brief.md"
    brief.write_text("look into this\n")
    world.engine("oneoff", "--file", str(brief), steps=False)

    r = world.returned(worker_id="w1", branch="oneoff")

    assert r.code == 2 and r.reason == "worker-already-recorded"
    assert [e["branch"] for e in world.log("worker-finished")] == ["worker"]


def test_a_second_return_of_the_same_worker_id_for_a_second_oneoff_is_refused(world, tmp_path):
    world.stub.worker_usage["w9"] = model_usage(input_tokens=7, output_tokens=21)
    world.open()
    brief = tmp_path / "brief.md"
    brief.write_text("look into this\n")
    world.engine("oneoff", "--file", str(brief), steps=False)
    assert world.returned(worker_id="w9", branch="oneoff").code == 0
    world.engine("oneoff", "--file", str(brief), steps=False)

    r = world.returned(worker_id="w9", branch="oneoff")

    assert r.code == 2 and r.reason == "worker-already-recorded"
    assert len(world.log("worker-finished")) == 1


def test_a_oneoff_returned_while_another_returned_for_it_is_recorded_first_is_refused_and_writes_nothing(
    world, tmp_path
):
    world.stub.worker_usage["w1"] = model_usage(input_tokens=10, output_tokens=40)
    world.open()
    _start_oneoff(world, tmp_path)
    asked = world.stub.usage
    other = []
    seen = []

    def usage_then_the_other_returned_lands(worker_id=None):
        if worker_id == "w1" and not seen:
            seen.append(worker_id)
            other.append(world.returned(worker_id="w1", branch="oneoff"))
        return asked(worker_id)

    world.stub.usage = usage_then_the_other_returned_lands

    r = world.returned(worker_id="w1", branch="oneoff")

    assert other[0].code == 0, other[0].err
    assert (r.code, r.reason) == (2, "no-open-attempt")
    assert len(world.log("worker-finished")) == 1


def test_a_oneoff_returned_with_a_worker_id_another_returned_recorded_meanwhile_is_refused_worker_already_recorded(
    world, tmp_path
):
    world.stub.worker_usage["w1"] = model_usage(input_tokens=10, output_tokens=40)
    world.open()
    _start_oneoff(world, tmp_path)
    asked = world.stub.usage
    started_again = []
    seen = []

    def usage_then_the_oneoff_is_returned_and_a_new_one_starts(worker_id=None):
        if worker_id == "w1" and not seen:
            seen.append(worker_id)
            started_again.append(world.returned(worker_id="w1", branch="oneoff"))
            started_again.append(world.engine("oneoff", "--file", str(_brief(tmp_path)), steps=False))
        return asked(worker_id)

    world.stub.usage = usage_then_the_oneoff_is_returned_and_a_new_one_starts

    r = world.returned(worker_id="w1", branch="oneoff")

    assert [o.code for o in started_again] == [0, 0], [o.err for o in started_again]
    assert (r.code, r.reason) == (2, "worker-already-recorded")
    assert len(world.log("worker-finished")) == 1


def test_returned_for_a_oneoff_that_was_never_started_is_refused_and_writes_nothing(world):
    world.open()

    r = world.returned(worker_id="w9", branch="oneoff")

    assert r.code == 2 and r.reason == "no-open-attempt"
    assert world.log("worker-finished") == []


# -- usage ------------------------------------------------------------------


def test_the_worker_finished_event_carries_the_workers_whole_usage_per_model(world):
    world.stub.worker_usage["w1"] = model_usage(
        input_tokens=10, cache_creation_input_tokens=2, cache_read_input_tokens=3, output_tokens=40
    )
    world.open()
    action = world.next().json
    world.put_report(action)

    world.returned()

    (finished,) = world.log("worker-finished")
    assert finished["data"]["workerid"] == "w1"
    assert finished["data"]["usage"] == {"claude-sonnet-4-5": {"in": 10, "cache_write": 2, "cache_read": 3, "out": 40}}
    assert finished["attempt"] == 1 and finished["branch"] == "worker"


@pytest.mark.parametrize(
    "answer",
    [
        {"unreadable": True, "reason": "worker-transcript-missing"},
        {**model_usage(output_tokens=9), "unreadable": True, "reason": "worker-transcript-missing"},
    ],
    ids=["no-numbers", "contradicting-numbers"],
)
def test_an_unreadable_worker_usage_is_recorded_as_unreadable_with_no_number(world, answer):
    world.stub.worker_usage["w1"] = answer
    world.open()
    action = world.next().json
    world.put_report(action)

    world.returned()

    assert world.log("worker-finished")[0]["data"]["usage"] == {"unreadable": "worker-transcript-missing"}


def test_session_running_totals_of_100_then_150_give_a_second_event_carrying_50(world):
    world.stub.session_usage = [model_usage(output_tokens=100)]
    world.open()
    world.next()
    world.stub.session_usage = [model_usage(output_tokens=150)]

    world.returned()

    entered = world.log("step-entered")[0]["data"]
    finished = world.log("worker-finished")[0]["data"]
    assert entered["optotal"]["claude-sonnet-4-5"]["out"] == 100
    assert entered["opusage"]["claude-sonnet-4-5"]["out"] == 100
    assert finished["optotal"]["claude-sonnet-4-5"]["out"] == 150
    assert finished["opusage"]["claude-sonnet-4-5"]["out"] == 50


def test_a_changed_session_id_gives_the_whole_new_total_as_usage_since_the_previous_event(world):
    world.stub.session_usage = [model_usage(output_tokens=100)]
    world.open()
    world.next()
    world.stub.session = "sess-2"
    world.stub.session_usage = [model_usage(output_tokens=30)]

    world.returned()

    finished = world.log("worker-finished")[0]["data"]
    assert finished["opsession"] == "sess-2"
    assert finished["optotal"]["claude-sonnet-4-5"]["out"] == 30
    assert finished["opusage"]["claude-sonnet-4-5"]["out"] == 30


def test_every_event_carries_the_session_id_the_one_usage_call_returned(world):
    world.stub.session = "sess-from-usage"
    world.open()

    world.next()

    assert {e["data"]["opsession"] for e in world.log("step-entered") + world.log("worker-started")} == {
        "sess-from-usage"
    }
    assert world.stub.usage_calls == [None]


def test_an_unreadable_session_total_gives_events_that_say_unreadable_and_carry_no_number(world):
    world.stub.session_usage = [{"unreadable": True, "reason": "session-transcript-missing"}]
    world.open()

    world.next()

    for event in world.log("step-entered") + world.log("worker-started"):
        assert event["data"]["optotal"] == {"unreadable": "session-transcript-missing"}
        assert event["data"]["opusage"] == {"unreadable": "session-transcript-missing"}


@pytest.mark.parametrize("bad", ["../etc", "a/b", "w..1", "", "a b"])
def test_a_worker_id_that_is_not_a_safe_name_is_refused_before_any_read(world, bad):
    world.open()
    world.next()
    before = world.log()
    world.stub.usage_calls.clear()

    r = world.returned(worker_id=bad)

    assert r.code == 2 and r.reason == "unsafe-worker-id"
    assert world.stub.usage_calls == []
    assert world.log() == before


# -- a failed event write ---------------------------------------------------


def test_an_event_write_made_to_fail_stops_next_with_the_writers_reason_code_and_no_step_advances(world):
    world.open()
    month_file = next((world.vault / "events").glob("*/*.jsonl"))
    month_file.chmod(0o400)
    try:
        r = world.engine("next")
    finally:
        month_file.chmod(0o600)

    assert r.code == 2 and r.reason == "unwritable"
    assert kinds(world) == ["run-opened"]
    assert world.stub.dispatch_calls == [("planner", "ordinary", "sonnet")]


def test_an_event_write_made_to_fail_stops_decide_with_the_writers_reason_code_and_records_nothing(world):
    world.open()
    month_file = next((world.vault / "events").glob("*/*.jsonl"))
    before = month_file.read_bytes()
    month_file.chmod(0o400)
    try:
        r = world.engine("decide", "--option", "0", "--basis", "session", steps=False)
    finally:
        month_file.chmod(0o600)

    assert r.code == 2 and r.reason == "unwritable"
    assert month_file.read_bytes() == before


def test_the_engines_own_event_waits_for_the_run_lock_a_run_dir_command_holds(world):
    world.open()
    world.next()
    root = world.run_root()
    held, release = threading.Event(), threading.Event()
    answered = []

    def hold():
        with run_dir._locked(root, "other-host", lambda: datetime.now(timezone.utc)):
            held.set()
            release.wait(30)

    def decide():
        answered.append(world.engine("decide", "--option", "0", "--basis", "session", steps=False))

    holder = threading.Thread(target=hold)
    holder.start()
    assert held.wait(10)
    writer = threading.Thread(target=decide)
    writer.start()
    writer.join(0.5)
    waited = writer.is_alive()
    decisions_while_held = len(world.log("decision"))
    release.set()
    writer.join(30)
    holder.join(30)

    assert waited and decisions_while_held == 0
    assert answered[0].code == 0
    assert len(world.log("decision")) == 1


def test_a_dispatch_the_seam_refuses_stops_next_with_its_reason_code(world):
    def refuse(role, kind, model):
        raise run_engine.EngineRefusal("unknown-role", "the role is not one of craft's agents")

    world.stub.dispatch = refuse
    world.open()

    r = world.engine("next", seams=world.stub.seams())

    assert r.code == 2 and r.reason == "unknown-role"
    assert "step-entered" not in kinds(world)


# -- arguments --------------------------------------------------------------


@pytest.mark.parametrize("name", ["Bad Name", "UPPER", "x" * 60])
def test_a_step_file_name_that_is_not_a_safe_step_name_is_refused_with_its_reason(world, name):
    world.use({"steps": [{"name": name, "kind": "end"}]})
    world.open()

    r = world.engine("next")

    assert r.code == 2 and r.reason == "unsafe-value"


def test_a_malformed_step_file_is_refused_with_the_step_file_reason_code(world):
    world.use({"steps": []})
    world.open()

    r = world.engine("next")

    assert r.code == 2 and r.reason == "no-steps"


def test_a_script_name_that_could_leave_the_scripts_directory_is_refused(world):
    world.use(
        {
            "steps": [
                {"name": "make", "kind": "script", "script": "../evil.py", "outcomes": {"ok": "finish"}},
                {"name": "finish", "kind": "end"},
            ]
        }
    )
    world.open()

    r = world.engine("next")

    assert r.code == 2 and r.reason == "unsafe-value"
    assert world.stub.script_calls == []


def test_the_command_line_runs_next_through_a_real_process_with_the_real_run_directory(tmp_path, world):
    world.open()
    script = SCRIPTS / "run_engine.py"
    stepfile = world.stepfile
    shim = tmp_path / "bin"
    shim.mkdir()
    (shim / "trailhead").write_text(
        "#!/bin/sh\n"
        'case "$2" in\n'
        '  harnesses) echo \'{"harnesses": [], "aliases": []}\' ;;\n'
        "  dispatch) echo '{\"dispatch\": null}' ;;\n"
        "esac\n"
    )
    (shim / "trailhead").chmod(0o755)
    env = {**world.env, "PATH": f"{shim}{os.pathsep}{os.environ['PATH']}"}

    done = subprocess.run(
        [
            sys.executable,
            str(script),
            "next",
            "--repo",
            str(world.repo),
            "--vault",
            str(world.vault),
            "--run",
            world.run,
            "--steps",
            str(stepfile),
        ],
        capture_output=True,
        text=True,
        env=env,
    )

    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["reason"] == "dispatch-refused"


# -- an ask that renders its own message --------------------------------------


@pytest.mark.parametrize("shown", ["# The slice\n\nYou will be able to export.\n", "Nothing to slice: waiting.\n"])
def test_an_ask_with_a_render_script_shows_the_scripts_stdout_as_its_message(world, shown):
    world.use(RENDERED_REVIEW)
    world.stub.renders["shower.py"] = shown
    world.open()
    world.put_report(world.next().json)
    world.returned()

    action = world.next().json

    assert action["action"] == "ask" and action["step"] == "review"
    assert world.stop_message(action).read_text() == shown
    name, args = world.stub.script_calls[-1]
    assert name == "shower.py"
    assert args[args.index("--step") + 1] == "review" and args[args.index("--spec") + 1] == SPEC
    ask = world.log("ask")[0]
    assert ask["data"]["messagesha"] == events.short_hash(shown.encode())


@pytest.mark.parametrize(
    "failure", [3, "", (3, "half a message\n")], ids=["exit-code", "no-output", "exit-code-after-output"]
)
def test_an_ask_whose_render_script_fails_parks_with_script_failed_and_asks_nothing(world, failure):
    world.use(RENDERED_REVIEW)
    world.stub.renders["shower.py"] = failure
    world.open()
    world.put_report(world.next().json)
    world.returned()

    action = world.next().json

    assert action["action"] == "park" and action["reason"] == "script-failed" and action["step"] == "review"
    assert world.log("ask") == []
    (prep,) = world.log("preparation-step")
    assert prep["step"] == "review" and prep["data"]["outcome"] == "script-failed"
    world.stub.renders["shower.py"] = "now it works\n"
    assert world.stop_message(world.next().json).read_text() == "now it works\n"


# -- an ask that presents questions ---------------------------------------------


def _doc_with(**over):
    return {**GOOD_QUESTIONS, **over}


def _question(**over):
    return {**GOOD_QUESTIONS["questions"][0], **over}


def _questions_doc(*questions):
    return {**GOOD_QUESTIONS, "questions": list(questions)}


MALFORMED_QUESTIONS = [
    ("not-json", "this is not json", "questions-not-json"),
    ("not-an-object", "[1, 2]", "questions-not-json"),
    ("extra-key", json.dumps({**GOOD_QUESTIONS, "extra": 1}), "questions-keys"),
    ("missing-key", json.dumps({"message": "hi"}), "questions-keys"),
    ("empty-message", json.dumps(_doc_with(message="  ")), "questions-message-empty"),
    ("zero-questions", json.dumps(_questions_doc()), "questions-empty"),
    ("five-questions", json.dumps(_questions_doc(*[_question(id=f"q{i}") for i in range(5)])), "questions-too-many"),
    ("question-extra-key", json.dumps(_questions_doc(_question(extra=1))), "question-keys"),
    ("one-option", json.dumps(_questions_doc(_question(options=["only"]))), "options-too-few"),
    ("five-options", json.dumps(_questions_doc(_question(options=list("abcde")))), "options-too-many"),
    ("duplicate-option", json.dumps(_questions_doc(_question(options=["a", "a"]))), "option-duplicate"),
    ("duplicate-id", json.dumps(_questions_doc(_question(), _question())), "id-duplicate"),
    ("id-not-name-shaped", json.dumps(_questions_doc(_question(id="has space"))), "id-bad"),
    ("id-with-control", json.dumps(_questions_doc(_question(id="a\u0001b"))), "id-control"),
    ("empty-question", json.dumps(_questions_doc(_question(question=""))), "question-empty"),
    ("over-long-question", json.dumps(_questions_doc(_question(question="q" * 2001))), "question-too-long"),
    ("control-in-question", json.dumps(_questions_doc(_question(question="a\u0085b"))), "question-control"),
    ("esc-in-option", json.dumps(_questions_doc(_question(options=["a", "b\u001b[0m"]))), "option-control"),
    ("empty-option", json.dumps(_questions_doc(_question(options=["a", ""]))), "option-empty"),
    ("over-long-option", json.dumps(_questions_doc(_question(options=["a", "o" * 81]))), "option-too-long"),
    ("trailing-space-option", json.dumps(_questions_doc(_question(options=["a", "b "]))), "option-whitespace"),
    ("leading-space-option", json.dumps(_questions_doc(_question(options=["a", " b"]))), "option-whitespace"),
    ("bidi-override-in-question", json.dumps(_questions_doc(_question(question="a\u202eb"))), "question-control"),
    ("line-separator-in-question", json.dumps(_questions_doc(_question(question="a\u2028b"))), "question-control"),
    (
        "zero-width-space-in-option",
        json.dumps(_questions_doc(_question(options=["a", "b\u200bc"]))),
        "option-control",
    ),
    (
        "paragraph-separator-in-option",
        json.dumps(_questions_doc(_question(options=["a", "b\u2029"]))),
        "option-control",
    ),
    ("zero-width-joiner-in-id", json.dumps(_questions_doc(_question(id="a\u200db"))), "id-control"),
    ("esc-in-message", json.dumps(_doc_with(message="a\u001b[2Jb")), "questions-message-control"),
    ("carriage-return-in-message", json.dumps(_doc_with(message="a\rb")), "questions-message-control"),
    ("nul-in-message", json.dumps(_doc_with(message="a\u0000b")), "questions-message-control"),
    ("bidi-override-in-message", json.dumps(_doc_with(message="a\u202eb")), "questions-message-control"),
    ("deeply-nested-document", "[" * 1_000_000 + "]" * 1_000_000, "questions-not-json"),
    ("lone-surrogate-in-message", json.dumps(_doc_with(message="a\ud800b")), "text-unencodable"),
    ("lone-surrogate-in-question", json.dumps(_questions_doc(_question(question="a\udfffb"))), "text-unencodable"),
    ("lone-surrogate-in-option", json.dumps(_questions_doc(_question(options=["a", "b\ud800"]))), "text-unencodable"),
    (
        "nfc-equal-options",
        json.dumps(_questions_doc(_question(options=["caf\u00e9", "cafe\u0301"])), ensure_ascii=True),
        "option-duplicate",
    ),
]


def _reach_questions_ask(world, shown):
    world.use(QUESTIONS_REVIEW)
    world.stub.renders["shower.py"] = shown if isinstance(shown, (str, int, tuple)) else json.dumps(shown)
    world.open()
    world.put_report(world.next().json)
    world.returned()


@pytest.mark.parametrize(
    "shown,code", [(raw, code) for _, raw, code in MALFORMED_QUESTIONS], ids=[i for i, _, _ in MALFORMED_QUESTIONS]
)
def test_a_questions_render_that_breaks_a_rule_parks_with_that_rules_code_and_asks_nothing(world, shown, code):
    # a sibling of the plain-render failure test: that one runs a step without `form`
    _reach_questions_ask(world, shown)

    action = world.next().json

    assert action["action"] == "park" and action["reason"] == "script-failed" and action["step"] == "review"
    assert code in action["message"]
    assert world.log("ask") == []
    (prep,) = world.log("preparation-step")
    assert prep["data"] == {
        "outcome": "script-failed",
        "reason": code,
        **{k: v for k, v in prep["data"].items() if k.startswith("op")},
    }
    assert not list(world.repo.rglob("questions.json")) and not list(world.vault.rglob("questions.json"))
    world.stub.renders["shower.py"] = json.dumps(GOOD_QUESTIONS)
    assert world.next().json["action"] == "ask"


def test_a_questions_render_that_breaks_a_rule_writes_no_ask_file_for_the_operator_to_read(world):
    _reach_questions_ask(world, json.dumps(_doc_with(message="a\u001b[2Jb")))

    action = world.next().json

    assert action["action"] == "park" and "questions-message-control" in action["message"]
    assert not list(world.run_root().rglob("ask.md"))


@pytest.mark.parametrize(
    "questions,options",
    [(1, 2), (4, 4)],
    ids=["one-question-two-options", "four-questions-four-options"],
)
def test_a_questions_render_at_the_count_boundaries_presents(world, questions, options):
    doc = _questions_doc(*[_question(id=f"q{i}", options=list("abcd")[:options]) for i in range(questions)])
    _reach_questions_ask(world, doc)

    action = world.next().json

    assert action["action"] == "ask" and action["questions"] == doc["questions"]


@pytest.mark.parametrize(
    "over",
    [{"question": "q" * 2000}, {"options": ["a", "o" * 80]}],
    ids=["question-of-exactly-the-limit", "option-of-exactly-the-limit"],
)
def test_a_questions_render_at_the_length_limits_presents(world, over):
    doc = _questions_doc(_question(**over))
    _reach_questions_ask(world, doc)

    action = world.next().json

    assert action["action"] == "ask" and action["questions"] == doc["questions"]


def test_a_questions_message_with_newlines_and_tabs_is_presented_unchanged(world):
    message = "Line one\n\tindented line two\n"
    _reach_questions_ask(world, _doc_with(message=message))

    action = world.next().json

    assert action["action"] == "ask" and world.stop_message(action).read_text() == message


def test_a_questions_ask_writes_the_message_and_the_questions_and_links_both_in_its_event(world):
    _reach_questions_ask(world, GOOD_QUESTIONS)

    action = world.next().json

    assert action["action"] == "ask" and action["questions"] == GOOD_QUESTIONS["questions"]
    assert world.stop_message(action).read_text() == GOOD_QUESTIONS["message"]
    (ask,) = world.log("ask")
    step_dir = Path(action["message_file"]).parent
    kept = step_dir / "questions.json"
    assert json.loads(kept.read_text()) == GOOD_QUESTIONS["questions"]
    assert ask["data"]["questionssha"] == events.short_hash(kept.read_bytes())
    assert ask["data"]["questionspath"] == f"steps/{step_dir.name}/questions.json"
    assert ask["data"]["messagesha"] == events.short_hash(GOOD_QUESTIONS["message"].encode())


def test_the_questions_file_is_written_durably_before_the_ask_event_is_written(world, monkeypatch):
    _reach_questions_ask(world, GOOD_QUESTIONS)
    writes = []
    real_write = run_engine._write_file

    def spy(path, content, sync=False):
        real_write(path, content, sync)
        writes.append((path.name, sync, len(world.log("ask"))))

    monkeypatch.setattr(run_engine, "_write_file", spy)

    world.next()

    assert ("questions.json", True, 0) in writes


def test_a_later_next_while_a_questions_ask_waits_returns_the_same_questions_without_rendering_again(world):
    _reach_questions_ask(world, GOOD_QUESTIONS)
    first = world.next().json
    renders = len(world.stub.script_calls)
    world.stub.renders["shower.py"] = json.dumps(_doc_with(questions=[_question(id="other")]))

    again = world.next().json

    assert again["action"] == "ask" and again["questions"] == first["questions"] == GOOD_QUESTIONS["questions"]
    assert len(world.stub.script_calls) == renders
    assert len(world.log("ask")) == 1


@pytest.mark.parametrize("edit", ["rewrite", "delete"])
def test_a_questions_ask_whose_questions_file_changed_is_refused_questions_changed(world, edit):
    _reach_questions_ask(world, GOOD_QUESTIONS)
    kept = Path(world.next().json["message_file"]).parent / "questions.json"
    if edit == "rewrite":
        kept.write_text(json.dumps([_question(id="sneaky")]))
    else:
        kept.unlink()
    asks, calls = len(world.log("ask")), len(world.stub.script_calls)

    r = world.engine("next")

    assert r.code == 2 and r.reason == "questions-changed"
    assert "restore the step directory" in r.err and "run_dir.py close --outcome abandoned" in r.err
    assert len(world.log("ask")) == asks and len(world.stub.script_calls) == calls
    if edit == "rewrite":
        assert json.loads(kept.read_text()) == [_question(id="sneaky")]


@pytest.mark.parametrize("command", ["next", "answer"])
def test_a_questions_file_replaced_with_deeply_nested_json_is_refused_questions_changed(world, tmp_path, command):
    kept = Path(_reach_answers_ask(world)["message_file"]).parent / "questions.json"
    kept.write_bytes(b"[" * 100000)
    reply = _reply(tmp_path, GOOD_REPLY)
    args = ["next"] if command == "next" else ["answer", "--kind", "answers", "--file", str(reply)]

    r = world.engine(*args)

    assert r.code == 2 and r.reason == "questions-changed"


def _park_the_questions_render_once(world):
    _reach_questions_ask(world, 3)
    assert world.next().json["reason"] == "script-failed"
    world.stub.renders["shower.py"] = json.dumps(GOOD_QUESTIONS)
    (step_dir,) = (world.run_root() / "steps").glob("*-review")
    return step_dir


def _assert_parked_unwritable_and_asked_nothing(world):
    action = world.next().json

    assert action["action"] == "park" and action["reason"] == "script-failed" and action["step"] == "review"
    assert "ask-file-unwritable" in action["message"]
    assert "render script" not in action["message"] and "Fix the script" not in action["message"]
    assert "clear it" in action["message"] and "-review" in action["message"]
    assert world.log("ask") == []
    assert world.log("preparation-step")[-1]["data"]["reason"] == "ask-file-unwritable"


@pytest.mark.parametrize("name", ["questions.json", "ask.md"])
def test_a_symlink_planted_at_an_ask_file_parks_script_failed_and_is_not_followed(world, tmp_path, name):
    step_dir = _park_the_questions_render_once(world)
    target = tmp_path / "victim.txt"
    target.write_text("untouched")
    (step_dir / name).symlink_to(target)

    _assert_parked_unwritable_and_asked_nothing(world)

    assert target.read_text() == "untouched"


def test_a_fifo_planted_at_an_ask_file_parks_script_failed_instead_of_blocking(world):
    step_dir = _park_the_questions_render_once(world)
    os.mkfifo(step_dir / "questions.json")

    _assert_parked_unwritable_and_asked_nothing(world)


def test_a_fifo_with_a_reader_at_an_ask_file_is_refused_as_not_a_regular_file(world):
    step_dir = _park_the_questions_render_once(world)
    os.mkfifo(step_dir / "questions.json")
    reader = os.open(step_dir / "questions.json", os.O_RDONLY | os.O_NONBLOCK)
    try:
        _assert_parked_unwritable_and_asked_nothing(world)
        assert os.read(reader, 100) == b""
    finally:
        os.close(reader)


@pytest.mark.parametrize("plant", ["symlink", "fifo"])
def test_a_plain_ask_with_a_file_planted_at_ask_md_parks_then_asks_once_it_is_cleared(world, tmp_path, plant):
    world.open()
    action = world.next().json
    world.put_report(action)
    world.returned()
    step_dir = world.run_root() / "steps" / "0002-confirm"
    step_dir.mkdir()
    victim = tmp_path / "victim.txt"
    victim.write_text("untouched")
    if plant == "symlink":
        (step_dir / "ask.md").symlink_to(victim)
    else:
        os.mkfifo(step_dir / "ask.md")

    parked = world.next().json

    assert parked["action"] == "park" and parked["step"] == "confirm"
    assert "ask-file-unwritable" in parked["message"] and "clear it" in parked["message"]
    assert "0002-confirm" in parked["message"] and "script" not in parked["message"]
    assert world.log("ask") == [] and victim.read_text() == "untouched"
    (step_dir / "ask.md").unlink()

    asked = world.next().json

    assert asked["action"] == "ask" and Path(asked["message_file"]).read_text().strip()
    assert len(world.log("ask")) == 1


ANSWERS_REVIEW = {
    "steps": [
        QUESTIONS_REVIEW["steps"][0],
        {
            **QUESTIONS_REVIEW["steps"][1],
            "outcomes": {"answers": "apply", "free": "propose", "stop": "finish"},
        },
        {
            "name": "apply",
            "kind": "worker",
            "agent": "executor",
            "procedure": ["agents/executor.md"],
            "inputs": WEB_SAFE,
            "outcomes": {"DONE": "finish"},
            "success": ["DONE"],
        },
        {"name": "finish", "kind": "end"},
    ],
}
GOOD_REPLY = {"flavour": {"choice": "spicy", "words": ""}, "size.1": {"choice": None, "words": "somewhere between"}}


def _reach_answers_ask(world, shown=GOOD_QUESTIONS):
    world.use(ANSWERS_REVIEW)
    world.stub.renders["shower.py"] = json.dumps(shown)
    world.open()
    world.put_report(world.next().json)
    world.returned()
    return world.next().json


def _reply(tmp_path, content):
    f = tmp_path / "reply.json"
    f.write_bytes(content if isinstance(content, bytes) else json.dumps(content).encode())
    return f


def test_a_worker_after_the_questions_ask_receives_the_reply_as_its_answer_file(world, tmp_path):
    _reach_answers_ask(world)
    raw = json.dumps(GOOD_REPLY).encode()
    world.engine("answer", "--kind", "answers", "--file", str(_reply(tmp_path, raw)))

    worker = world.next().json

    assert worker["action"] == "worker" and worker["inputs"]["answer_kind"] == "answers"
    assert Path(worker["inputs"]["answer_file"]).read_bytes() == raw


def _with(**over):
    return {**GOOD_REPLY, **over}


def _without(key):
    return {k: v for k, v in GOOD_REPLY.items() if k != key}


ANSWER_REFUSALS = [
    ("not-json", b"this is not json", "answers-malformed", None),
    ("not-utf8", b"\xff\xfe", "answers-malformed", None),
    ("a-list", b"[]", "answers-malformed", None),
    ("deeply-nested", b"[" * 100000, "answers-malformed", None),
    ("duplicate-id", b'{"flavour": {"choice": "plain", "words": ""}, "flavour": {"choice": "plain", "words": ""}}',
     "answers-malformed", "flavour"),
    ("duplicate-field-in-entry", b'{"flavour": {"choice": "plain", "choice": "spicy", "words": ""}, "size.1": '
     b'{"choice": null, "words": "x"}}', "answers-malformed", "flavour"),
    ("entry-not-an-object", _with(flavour="plain"), "answers-malformed", "flavour"),
    ("entry-extra-key", _with(flavour={"choice": "plain", "words": "", "x": 1}), "answers-malformed", "flavour"),
    ("choice-not-a-string", _with(flavour={"choice": 1, "words": ""}), "answers-malformed", "flavour"),
    ("words-not-a-string", _with(flavour={"choice": "plain", "words": None}), "answers-malformed", "flavour"),
    ("missing-question", _without("size.1"), "answers-missing-question", "size.1"),
    ("extra-question", _with(colour={"choice": None, "words": "red"}), "answers-unknown-question", "colour"),
    ("not-an-option", _with(flavour={"choice": "sweet", "words": ""}), "answers-not-an-option", "flavour"),
    ("null-choice-blank-words", _with(flavour={"choice": None, "words": " \n"}), "answers-empty", "flavour"),
]


@pytest.mark.parametrize(
    "content,code,qid", [c[1:] for c in ANSWER_REFUSALS], ids=[c[0] for c in ANSWER_REFUSALS]
)
def test_a_reply_that_breaks_a_rule_is_refused_with_that_rules_code_and_records_nothing(
    world, tmp_path, content, code, qid
):
    _reach_answers_ask(world)

    r = world.engine("answer", "--kind", "answers", "--file", str(_reply(tmp_path, content)))

    assert r.code == 2 and r.reason == code
    assert "reason:" in r.err and "next:" in r.err
    if qid:
        assert qid in r.err
    if code == "answers-not-an-option":
        assert "plain" in r.err and "spicy" in r.err
    assert world.log("operator-answer") == []
    assert not (world.run_root() / "answers").exists() or not list((world.run_root() / "answers").iterdir())


def test_a_reply_after_the_questions_file_was_edited_is_refused_questions_changed(world, tmp_path):
    ask = _reach_answers_ask(world)
    kept = Path(ask["message_file"]).parent / "questions.json"
    kept.write_text(json.dumps([{"id": "flavour", "question": "?", "options": ["plain", "spicy", "sweet"]}]))
    reply = _reply(tmp_path, _with(flavour={"choice": "sweet", "words": ""}, **{"size.1": GOOD_REPLY["size.1"]}))

    r = world.engine("answer", "--kind", "answers", "--file", str(reply))

    assert r.code == 2 and r.reason == "questions-changed"
    assert world.log("operator-answer") == []


def test_a_reply_before_any_questions_were_shown_is_refused_no_questions_asked_and_points_at_next(world, tmp_path):
    world.use(ANSWERS_REVIEW)
    world.stub.renders["shower.py"] = 3
    world.open()
    world.put_report(world.next().json)
    world.returned()
    assert world.next().json["reason"] == "script-failed"

    r = world.engine("answer", "--kind", "answers", "--file", str(_reply(tmp_path, GOOD_REPLY)))

    assert r.code == 2 and r.reason == "no-questions-asked"
    assert "run next" in r.err and "abandon" not in r.err
    assert world.log("operator-answer") == []


@pytest.mark.parametrize("kind,target", [("stop", "finish"), ("free", "propose")])
def test_stop_and_free_answers_at_a_questions_ask_are_recorded_and_route_to_their_outcomes(
    world, tmp_path, kind, target
):
    _reach_answers_ask(world)
    words = tmp_path / "w.txt"
    words.write_text("undo that\n")

    r = world.engine("answer", "--kind", kind, "--file", str(words))

    assert r.code == 0, r.err
    assert world.log("operator-answer")[0]["data"]["outcome"] == kind
    assert world.next().json["step"] == target


def test_answer_kinds_at_a_questions_ask_include_answers(world):
    assert "answers" in _reach_answers_ask(world)["answer_kinds"]


def test_a_plain_ask_does_not_offer_answers_as_an_answer_kind(world):
    plain = reach_the_ask(world)

    assert "answers" not in plain["answer_kinds"]
    assert "answers" not in world.stop_message(plain).read_text()


def test_a_render_script_name_that_could_leave_the_scripts_directory_is_refused(world):
    world.use(
        {
            "steps": [
                {"name": "review", "kind": "ask", "render": "../evil.py", "outcomes": {"stop": "finish"}},
                {"name": "finish", "kind": "end"},
            ]
        }
    )
    world.open()

    r = world.engine("next")

    assert r.code == 2 and r.reason == "unsafe-value"
    assert world.stub.script_calls == []


@pytest.mark.parametrize("words", ["make it smaller\n", "split by surface\r\n"])
def test_a_worker_started_by_an_answer_is_pointed_at_the_operators_words(world, tmp_path, words):
    world.use(RENDERED_REVIEW)
    world.stub.renders["shower.py"] = "look\n"
    world.open()
    first = world.next().json
    assert "answer_file" not in first["inputs"]
    world.put_report(first)
    world.returned()
    world.next()
    file = tmp_path / "w.txt"
    file.write_bytes(words.encode())
    assert world.engine("answer", "--kind", "redirect", "--file", str(file)).code == 0

    again = world.next().json

    assert again["step"] == "propose" and again["attempt"] == 1
    pointed = Path(again["inputs"]["answer_file"])
    assert pointed.is_absolute() and pointed.read_bytes() == words.encode()
    assert again["inputs"]["answer_kind"] == "redirect"
    world.put_report(again)
    world.returned()
    world.next()
    assert world.engine("answer", "--kind", "confirm", "--file", str(file)).code == 0
    assert world.next().json["action"] == "end"


def test_a_worker_after_two_answered_asks_is_handed_both_answers_oldest_first_beside_the_latest(world, tmp_path):
    ask = {**RENDERED_REVIEW["steps"][1], "outcomes": {**RENDERED_REVIEW["steps"][1]["outcomes"], "free": "propose"}}
    world.use({"steps": [RENDERED_REVIEW["steps"][0], ask, RENDERED_REVIEW["steps"][2]]})
    world.stub.renders["shower.py"] = "look\n"
    world.open()
    first = world.next().json
    assert "answer_history" not in first["inputs"]
    world.put_report(first)
    world.returned()
    world.next()
    earlier = tmp_path / "earlier.txt"
    earlier.write_bytes(b"drop the old entry\n")
    assert world.engine("answer", "--kind", "free", "--file", str(earlier)).code == 0
    second = world.next().json
    assert [a["answer_kind"] for a in second["inputs"]["answer_history"]] == ["free"]
    world.put_report(second)
    world.returned()
    world.next()
    later = tmp_path / "later.txt"
    later.write_bytes(b"now make it smaller\n")
    assert world.engine("answer", "--kind", "redirect", "--file", str(later)).code == 0

    third = world.next().json

    history = third["inputs"]["answer_history"]
    assert [Path(a["answer_file"]).read_bytes() for a in history] == [b"drop the old entry\n", b"now make it smaller\n"]
    assert [a["answer_kind"] for a in history] == ["free", "redirect"]
    assert all(Path(a["answer_file"]).is_absolute() for a in history)
    assert Path(third["inputs"]["answer_file"]).read_bytes() == b"now make it smaller\n"
    assert third["inputs"]["answer_kind"] == "redirect"


# -- the slice session's answers and the document that names them ------------

SLICE_STEPS = SCRIPTS.parent / "skills" / "slice" / "steps.json"
SLICE_SKILL = SCRIPTS.parent / "skills" / "slice" / "SKILL.md"


def slice_steps():
    return steps.load_steps(SLICE_STEPS, agents_dir=AGENTS, harness_names=[])


def answered_at(step, kind):
    hist = Hist().opened().entered(step, 1, "ask")
    hist.add(
        "ask",
        {"messagepath": f"steps/0001-{step}/ask.md", "messagesha": "0123456789abcdef"},
        step=step,
        seq=1,
        branch="ask",
    )
    hist.add(
        "operator-answer",
        {"akind": kind, "outcome": kind, "answerpath": "answers/a.txt", "answersha": "0123456789abcdef"},
        step=step,
        seq=1,
        branch="ask",
    )
    return hist


SLICE_ANSWER_ROUTES = [
    ("stop", "confirm", "create"),
    ("stop", "redirect", "propose"),
    ("stop", "choose", "propose"),
    ("stop", "free", "propose"),
    ("stop", "stop", "end"),
    ("stop-decision", "choose", "propose"),
    ("stop-decision", "free", "propose"),
    ("stop-decision", "stop", "end"),
    ("stop-result", "confirm", "finish"),
    ("stop-result", "stop", "end"),
    ("stop-changed", "redirect", "prepare"),
    ("stop-changed", "free", "prepare"),
    ("stop-changed", "stop", "end"),
    ("stop-blocked", "stop", "end"),
]


@pytest.mark.parametrize("step, kind, target", SLICE_ANSWER_ROUTES, ids=lambda v: str(v))
def test_each_answer_kind_the_session_passes_moves_the_slice_run_to_the_step_its_route_names(step, kind, target):
    action = run_engine.next_action(answered_at(step, kind).evs, slice_steps())

    assert action["step"] == target


def _printed_action_kinds() -> set[str]:
    tree = ast.parse((SCRIPTS / "run_engine.py").read_text(encoding="utf-8"))
    kinds = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values):
                if isinstance(key, ast.Constant) and key.value == "action" and isinstance(value, ast.Constant):
                    kinds.add(value.value)
    return kinds - {"script-run", "advised"}


# inert-gate: allow code-vs-document consistency check
def test_the_slice_skill_names_every_action_kind_the_engine_emits_and_every_answer_kind_its_asks_accept():
    text = SLICE_SKILL.read_text(encoding="utf-8")
    doc = steps.load_steps(SLICE_STEPS, agents_dir=AGENTS, harness_names=[])
    slice_answer_kinds = {k for s in doc["steps"].values() if s["kind"] == "ask" for k in run_engine.answer_kinds(s)}
    wanted = _printed_action_kinds() | slice_answer_kinds

    assert wanted >= {"worker", "ask", "park", "end", "adopt", "confirm", "stop", "choose", "free", "redirect"}
    missing = sorted(kind for kind in wanted if f"`{kind}`" not in text)
    assert not missing, f"slice/SKILL.md never names {missing}"


PLAN_STEPS = SCRIPTS.parent / "skills" / "plan" / "steps.json"
PLAN_SKILL = SCRIPTS.parent / "skills" / "plan" / "SKILL.md"


# inert-gate: allow code-vs-document consistency check
def test_the_plan_skill_names_every_action_kind_the_engine_emits_and_every_answer_kind_its_asks_accept():
    text = PLAN_SKILL.read_text(encoding="utf-8")
    doc = steps.load_steps(PLAN_STEPS, agents_dir=AGENTS, harness_names=[])
    plan_answer_kinds = {k for s in doc["steps"].values() if s["kind"] == "ask" for k in run_engine.answer_kinds(s)}
    wanted = _printed_action_kinds() | plan_answer_kinds

    assert wanted >= {"worker", "workers", "ask", "park", "end", "approve", "reply", "council", "stop"}
    missing = sorted(kind for kind in wanted if f"`{kind}`" not in text)
    assert not missing, f"plan/SKILL.md never names {missing}"


# -- returned while the worker still runs -----------------------------------


@pytest.mark.parametrize("running,verdict", [(True, "running"), (False, "failed"), (None, "failed")])
def test_returned_before_the_worker_has_finished_waits_and_spends_no_attempt(world, running, verdict):
    world.stub.running["w1"] = running
    world.open()
    world.next()
    before = world.log()

    r = world.returned()

    assert r.code == 0, r.err
    assert r.json["verdict"] == verdict
    if running:
        assert world.log() == before
        assert "returned again" in r.json["message"]
        again = world.next().json
        assert (again["action"], again["attempt"], again["retry"]) == ("worker", 1, False)
    else:
        assert r.json["retry"]["attempt"] == 2


def test_a_worker_returned_once_it_has_finished_is_checked_as_usual(world):
    world.stub.running["w1"] = True
    world.open()
    action = world.next().json
    world.returned()
    world.put_report(action)
    world.stub.running["w1"] = False

    r = world.returned()

    assert r.json["verdict"] == "valid" and r.json["attempt"] == 1
    assert len(world.log("worker-finished")) == 1


def test_a_oneoff_returned_while_it_still_runs_records_no_usage(world, tmp_path):
    world.stub.running["w9"] = True
    world.open()
    brief = tmp_path / "brief.md"
    brief.write_text("look into this\n")
    world.engine("oneoff", "--file", str(brief), steps=False)

    r = world.returned(worker_id="w9", branch="oneoff")

    assert r.code == 0 and r.json["verdict"] == "running"
    assert world.log("worker-finished") == []


# -- a step that starts several workers at once: the commands ----------------


def council_actions(world):
    action = world.next().json
    return action, {b["branch"]: b for b in action["branches"]}


def test_next_on_a_group_step_prints_one_workers_action_naming_every_branch_with_its_own_pointers(world):
    world.use(COUNCIL).open()

    action, by_branch = council_actions(world)

    assert (action["action"], action["step"], action["seq"]) == ("workers", "council", 1)
    assert list(by_branch) == COUNCIL_BRANCHES
    assert action["outcomes"] == ["DONE", "CONCERNS", "BLOCKED", "STUCK"] and action["success"] == ["DONE", "CONCERNS"]
    for n, b in by_branch.items():
        attempt_dir = Path(b["inputs"]["attempt_dir"])
        assert attempt_dir.is_dir() and (attempt_dir.parent.name, attempt_dir.name) == (n, "attempt-1")
    for n, b in by_branch.items():
        assert b["dispatch"]["arguments"] == {"subagent_type": f"craft:{COUNCIL_AGENTS[n]}", "model": "sonnet"}
        assert b["procedure"] == [str(AGENTS / f"{COUNCIL_AGENTS[n]}.md")]
        assert Path(b["inputs"]["report_file"]).parent == Path(b["inputs"]["attempt_dir"])
    assert len(world.log("step-entered")) == 1
    assert [e["branch"] for e in world.log("attempt-started")] == COUNCIL_BRANCHES
    assert [e["branch"] for e in world.log("worker-started")] == COUNCIL_BRANCHES


def test_a_group_step_waits_for_every_branch_then_follows_the_group_outcome(world):
    world.use(COUNCIL).open()
    _, by_branch = council_actions(world)
    for n in ("north", "south"):
        world.put_report({**by_branch[n], "seq": 1}, "DONE")
        assert world.returned(f"w-{n}", n).json["verdict"] == "valid"

    waiting = world.next().json

    assert waiting["action"] == "workers"
    assert [b["branch"] for b in waiting["branches"]] == ["east", "west"]
    assert all(b["resumed"] is True for b in waiting["branches"])
    assert len(world.log("step-entered")) == 1

    world.put_report({**by_branch["east"], "seq": 1}, "DONE")
    world.returned("w-east", "east")
    world.put_report({**by_branch["west"], "seq": 1}, "BLOCKED")
    world.returned("w-west", "west")

    done = world.next().json

    assert (done["action"], done["step"]) == ("end", "stopped")


def test_one_branch_failing_its_first_attempt_is_retried_alone_and_a_second_failure_parks_naming_it(world):
    world.use(COUNCIL).open()
    _, by_branch = council_actions(world)
    for n in ("north", "east", "west"):
        world.put_report({**by_branch[n], "seq": 1}, "DONE")
        world.returned(f"w-{n}", n)

    first = world.returned("w-south", "south").json

    assert (
        first["verdict"] == "failed"
        and first["branch"] == "south"
        and first["retry"] == {"attempt": 2, "model": "opus"}
    )
    again = world.next().json
    assert [(b["branch"], b["attempt"], b["model"], b["retry"]) for b in again["branches"]] == [
        ("south", 2, "opus", True)
    ]
    second = world.returned("w-south-2", "south").json
    assert second["verdict"] == "failed" and "blocked" in second and "(branch south)" in second["message"]
    parked = world.next().json
    assert (parked["action"], parked["reason"], parked["branch"]) == ("park", "second-failure", "south")
    assert "branch south" in parked["message"]
    valid = [e["branch"] for e in world.log("attempt-verdict") if e["data"]["verdict"] == "valid"]
    assert sorted(valid) == ["east", "north", "west"]


def test_a_group_step_whose_agent_is_not_offered_a_dispatch_parks_and_starts_no_branch(world):
    world.stub.no_dispatch.add(("council-builder", "ordinary"))
    world.use(COUNCIL).open()

    action = world.next().json

    assert (action["action"], action["reason"], action["role"]) == ("park", "dispatch-refused", "council-builder")
    assert world.log("attempt-started") == []

def test_a_run_whose_open_branch_started_a_retired_agent_parks_with_the_guards_latest_denial(world):
    world.use(COUNCIL).open()
    world.next()
    swapped = json.loads(json.dumps(COUNCIL))
    for b in swapped["steps"][0]["branches"]:
        b["agent"] = {"council-builder": "council-breaker", "council-breaker": "council-builder"}.get(
            b["agent"], b["agent"]
        )
        b["procedure"] = [f"agents/{b['agent']}.md"]
    world.use(swapped)
    denials = world.run_root() / worker_guard.DENIALS_FILE
    denials.write_text("2026-12-06T10:00:00Z role=council-builder tool=Read rule=retired-role\n")

    action = world.next().json

    assert (action["action"], action["reason"], action["branch"], action["role"]) == (
        "park", "agent-retired", "north", "council-builder"
    )
    assert "no longer exists" in action["message"] and "restart" in action["message"].lower()
    assert "branch north" in action["message"]
    assert "role=council-builder tool=Read rule=retired-role" in action["message"]
    assert str(world.run_root()) not in action["message"]


def test_a_retired_agent_park_names_no_denial_when_the_guard_denied_nothing(world):
    world.use(COUNCIL).open()
    world.next()
    swapped = json.loads(json.dumps(COUNCIL))
    swapped["steps"][0]["branches"][0].update(agent="council-attacker", procedure=["agents/council-attacker.md"])
    swapped["steps"][0]["branches"][2].update(agent="council-builder", procedure=["agents/council-builder.md"])
    world.use(swapped)

    action = world.next().json

    assert action["reason"] == "agent-retired" and "latest denial" not in action["message"]


# -- resume: which run, and the pinned output --------------------------------

RESUME_KEYS = {
    "action",
    "run",
    "confirmed",
    "runs",
    "since_seconds",
    "steps_file",
    "standing",
    "settlements",
    "then",
    "message",
}


def _open_ritual(world, ritual, token, spec=SPEC, repo=None, env=None):
    argv = ["open", "--repo", str(repo or world.repo), "--vault", str(world.vault), "--spec", spec, "--ritual", ritual]
    code = run_dir.main(argv, env=env or world.env, token=lambda: token)
    world.capsys.readouterr()
    assert code == 0
    found, _ = events.read_events(world.vault)
    return next(e["runid"] for e in found if e["ritual"] == ritual and e["spec"] == spec and token in e["runid"])


def _resume(world, *args) -> Out:
    return world.engine("resume", *args, steps=False)


def _log_bytes(world) -> dict[str, bytes]:
    return {str(p): p.read_bytes() for p in sorted(world.vault.rglob("*")) if p.is_file()}


def test_two_open_runs_without_run_are_listed_for_choosing_and_nothing_is_written(world):
    first = _open_ritual(world, "plan", "aaaaaa", spec="spec-one")
    second = _open_ritual(world, "slice", "bbbbbb", spec="spec-two")
    before = _log_bytes(world)

    r = _resume(world)

    assert r.code == 0, r.err
    out = r.json
    assert (out["action"], out["run"], out["then"]) == ("choose-run", None, "stop")
    assert [(x["run"], x["ritual"], x["spec"]) for x in out["runs"]] == [
        (first, "plan", "spec-one"),
        (second, "slice", "spec-two"),
    ]
    assert _log_bytes(world) == before


def test_no_open_run_prints_none_and_says_to_start_the_ritual(world):
    r = _resume(world)

    assert r.code == 0, r.err
    out = r.json
    assert (out["action"], out["run"], out["runs"], out["then"]) == ("none", None, [], "stop")
    assert "start the ritual" in out["message"].lower()


def test_one_open_run_is_gone_on_with_without_naming_it(world):
    run = _open_ritual(world, "slice", "aaaaaa")

    out = _resume(world).json

    assert (out["action"], out["run"], out["runs"], out["then"]) == ("resume", run, [], "next")


def test_three_open_runs_are_all_listed(world):
    runs = [_open_ritual(world, "slice", t, spec=f"spec-{t}") for t in ("aaaaaa", "bbbbbb", "cccccc")]

    out = _resume(world).json

    assert out["action"] == "choose-run"
    assert [x["run"] for x in out["runs"]] == runs


def test_run_naming_one_of_two_goes_on_with_that_run_only(world):
    _open_ritual(world, "plan", "aaaaaa")
    second = _open_ritual(world, "slice", "bbbbbb")

    out = _resume(world, "--run", second).json

    assert (out["action"], out["run"], out["runs"]) == ("resume", second, [])
    assert out["steps_file"] == str(SCRIPTS.parent / "skills" / "slice" / "steps.json")


def test_run_naming_a_closed_run_is_refused_run_closed(world):
    run = _open_ritual(world, "slice", "aaaaaa")
    code = run_dir.main(["close", "--repo", str(world.repo), "--vault", str(world.vault), "--run", run], env=world.env)
    world.capsys.readouterr()
    assert code == 0

    r = _resume(world, "--run", run)

    assert (r.code, r.reason) == (2, "run-closed")


def test_a_closed_run_and_a_run_of_another_repository_are_not_offered(world, tmp_path):
    closed = _open_ritual(world, "plan", "aaaaaa")
    run_dir.main(["close", "--repo", str(world.repo), "--vault", str(world.vault), "--run", closed], env=world.env)
    world.capsys.readouterr()
    kept = [_open_ritual(world, "slice", t, spec=f"spec-{t}") for t in ("bbbbbb", "cccccc")]
    foreign = make_repo(tmp_path / "other")
    _open_ritual(world, "slice", "dddddd", spec="spec-d", repo=foreign)

    out = _resume(world).json

    assert out["action"] == "choose-run"
    assert [x["run"] for x in out["runs"]] == kept


def test_a_run_held_by_another_host_is_refused_not_run_holder(world, tmp_path):
    _open_ritual(world, "slice", "aaaaaa")
    argv = ["resume", "--repo", str(world.repo), "--vault", str(world.vault)]

    code = run_engine.main(
        argv, seams=world.stub.seams(), agents_dir=AGENTS, env=env_for(tmp_path, host="hostb"), runner=world.lore
    )

    assert code == 2
    assert "reason-code: not-run-holder" in world.capsys.readouterr().err


@pytest.mark.parametrize("ritual", ["plan", "slice", "gauntlet"])
def test_the_steps_file_is_the_shipped_one_of_the_runs_ritual(world, ritual):
    _open_ritual(world, ritual, "aaaaaa")

    out = _resume(world).json

    assert out["steps_file"] == str(SCRIPTS.parent / "skills" / ritual / "steps.json")
    assert Path(out["steps_file"]).is_file()


def test_a_ritual_that_is_not_name_shaped_is_refused_unsafe_value(world):
    _open_ritual(world, "Not.Shaped", "aaaaaa")

    r = _resume(world)

    assert (r.code, r.reason) == (2, "unsafe-value")


def test_a_ritual_with_no_steps_file_is_refused_naming_the_missing_file(world):
    _open_ritual(world, "nosuchritual", "aaaaaa")

    r = _resume(world)

    assert (r.code, r.reason) == (2, "steps-file-missing")
    assert str(SCRIPTS.parent / "skills" / "nosuchritual" / "steps.json") in r.err


def test_confirm_is_reported_and_writes_nothing_when_the_run_has_nothing_to_settle(world):
    _open_ritual(world, "slice", "aaaaaa")
    before = _log_bytes(world)

    plain = _resume(world).json
    confirmed = _resume(world, "--confirm").json

    assert (plain["confirmed"], confirmed["confirmed"]) == (False, True)
    assert (plain["settlements"], confirmed["settlements"]) == ([], [])
    assert _log_bytes(world) == before


@pytest.mark.parametrize("action", ["none", "choose-run", "resume"])
def test_every_resume_action_prints_exactly_the_pinned_keys_with_their_types(world, action):
    if action == "choose-run":
        _open_ritual(world, "plan", "aaaaaa")
        _open_ritual(world, "slice", "bbbbbb")
    elif action == "resume":
        _open_ritual(world, "slice", "aaaaaa")

    out = _resume(world).json

    assert set(out) == RESUME_KEYS and out["action"] == action
    assert isinstance(out["confirmed"], bool)
    assert isinstance(out["runs"], list) and isinstance(out["standing"], list)
    assert isinstance(out["settlements"], list)
    assert out["then"] in ("stop", "confirm", "next")
    assert isinstance(out["message"], str) and out["message"] and "\n" not in out["message"]
    assert (out["run"] is None) == (action != "resume")
    assert (out["since_seconds"] is None) == (action != "resume")
    assert (out["steps_file"] is None) == (action != "resume")
    assert bool(out["runs"]) == (action == "choose-run")
    for listed in out["runs"]:
        assert set(listed) == {"run", "ritual", "spec", "since_seconds"}
        assert isinstance(listed["since_seconds"], int)
    if action == "resume":
        assert isinstance(out["run"], str) and isinstance(out["since_seconds"], int)
        assert isinstance(out["steps_file"], str)


# -- resume settles the attempt a dead session left open -----------------------


def _cut_off(world, report=None, doc=None):
    """A run of a shipped ritual whose first worker was started and whose session died before `returned`;
    `report` is None (nothing written), "valid" or "invalid" (not JSON). The worker action it printed."""
    world.use(doc or PROPOSE_CONFIRM_BUILD).open("slice")
    action = world.next().json
    if report == "valid":
        world.put_report(action)
    elif report == "invalid":
        Path(action["inputs"]["report_file"]).write_text("not json", encoding="utf-8")
    return action


def _another_session_settles_and_retries(world):
    """What a second session does to the worker branch's attempt 1: settle it as interrupted and start attempt 2."""
    argv = ["--repo", str(world.repo), "--vault", str(world.vault), "--run", world.run]
    with contextlib.redirect_stdout(io.StringIO()):
        for cmd in (["check", "--attempt", "1", "--context", "resume"], ["retry"]):
            assert run_dir.main([cmd[0], *argv, "--branch", "worker", *cmd[1:]], env=world.env) == 0


def _cut_off_council(world):
    """The council step with a valid report on two branches (north, south) and none on the other two."""
    world.use(COUNCIL).open("slice")
    _, by_branch = council_actions(world)
    for n in ("north", "south"):
        world.put_report({**by_branch[n], "seq": 1}, "DONE")
    return by_branch


def _settled(branch, attempt, verdict, reason, outcome=None):
    return {
        "kind": "verdict",
        "branch": branch,
        "attempt": attempt,
        "verdict": verdict,
        "reason": reason,
        "outcome": outcome,
    }


COUNCIL_SETTLED = [
    _settled("north", 1, "valid", "report-present", "DONE"),
    _settled("south", 1, "valid", "report-present", "DONE"),
    _settled("east", 1, "interrupted", "report-missing"),
    _settled("west", 1, "interrupted", "report-missing"),
]
SETTLE_CASES = {
    "a-valid-report": (lambda w: _cut_off(w, "valid"), [_settled("worker", 1, "valid", "report-present", "DONE")]),
    "no-report": (lambda w: _cut_off(w), [_settled("worker", 1, "interrupted", "report-missing")]),
    "an-invalid-report": (lambda w: _cut_off(w, "invalid"), [_settled("worker", 1, "failed", "report-not-json")]),
    "a-council-with-two-reports": (_cut_off_council, COUNCIL_SETTLED),
}


@pytest.mark.parametrize("case", list(SETTLE_CASES))
def test_resume_without_confirm_prints_the_settlements_it_would_record_and_writes_nothing(world, case):
    build, planned = SETTLE_CASES[case]
    build(world)
    before = _log_bytes(world)

    r = _resume(world)

    assert r.code == 0, r.err
    assert (r.json["settlements"], r.json["then"], r.json["confirmed"]) == (planned, "confirm", False)
    assert _log_bytes(world) == before


@pytest.mark.parametrize(
    "case", ["a-fresh-run", "an-ask-waiting-for-the-operator", "an-attempt-no-worker-was-started-for"]
)
def test_resume_has_nothing_to_settle_for_a_run_that_waits_or_never_dispatched_and_writes_nothing(world, case):
    world.use(PROPOSE_CONFIRM_BUILD).open("slice")
    if case == "an-ask-waiting-for-the-operator":
        world.put_report(world.next().json)
        world.returned()
        assert world.next().json["action"] == "ask"
    elif case == "an-attempt-no-worker-was-started-for":
        argv = ["--repo", str(world.repo), "--vault", str(world.vault), "--run", world.run]
        begun = run_dir.main(
            ["begin", *argv, "--step", "propose", "--outcomes", "DONE,BLOCKED", "--success", "DONE"], env=world.env
        )
        world.capsys.readouterr()
        assert begun == 0
    before = _log_bytes(world)

    plain = _resume(world)
    confirmed = _resume(world, "--confirm")

    for r in (plain, confirmed):
        assert r.code == 0, r.err
        assert (r.json["settlements"], r.json["then"]) == ([], "next")
    assert _log_bytes(world) == before


def test_resume_confirm_on_a_valid_report_records_the_verdict_and_outcome_and_next_does_not_repeat_the_step(world):
    _cut_off(world, "valid")

    r = _resume(world, "--confirm")

    assert r.code == 0, r.err
    planned = [_settled("worker", 1, "valid", "report-present", "DONE")]
    assert (r.json["settlements"], r.json["then"], r.json["confirmed"]) == (planned, "next", True)
    verdicts = world.log("attempt-verdict")
    assert [(e["attempt"], e["data"]["verdict"], e["data"]["reason"]) for e in verdicts] == [
        (1, "valid", "report-present")
    ]
    outcome = world.log("report-outcome")
    assert [(e["attempt"], e["data"]["outcome"]) for e in outcome] == [(1, "DONE")]
    assert outcome[0]["data"]["reportpath"].endswith("attempt-1/report.json")
    assert outcome[0]["data"]["reportsha"] == verdicts[0]["data"]["reportsha"]
    ask = world.next().json
    assert (ask["action"], ask["step"]) == ("ask", "confirm")
    assert [e["branch"] for e in world.log("worker-started")] == ["worker", "advisor"]


def test_resume_confirm_with_no_report_records_interrupted_and_next_retries_on_the_same_model(world):
    _cut_off(world)

    r = _resume(world, "--confirm")

    assert r.json["settlements"] == [_settled("worker", 1, "interrupted", "report-missing")]
    assert [(e["data"]["verdict"], e["data"]["reason"]) for e in world.log("attempt-verdict")] == [
        ("interrupted", "report-missing")
    ]
    assert world.log("report-outcome") == []
    again = world.next().json
    assert (again["action"], again["step"], again["attempt"], again["retry"]) == ("worker", "propose", 2, True)
    assert again["model"] == "sonnet" and world.stub.dispatch_calls[-1] == ("planner", "ordinary", "sonnet")
    assert "previous_failure" not in again["inputs"]


def test_resume_confirm_on_an_invalid_report_records_failed_and_the_retry_carries_the_reason(world):
    _cut_off(world, "invalid")

    r = _resume(world, "--confirm")

    assert r.json["settlements"] == [_settled("worker", 1, "failed", "report-not-json")]
    again = world.next().json
    assert (again["attempt"], again["retry"]) == (2, True)
    assert again["inputs"]["previous_failure"]["reason_code"] == "report-not-json"
    assert world.log("report-outcome") == []


def test_resume_confirm_on_a_council_keeps_the_two_reports_and_retries_only_the_other_two(world):
    _cut_off_council(world)

    r = _resume(world, "--confirm")

    assert r.json["settlements"] == COUNCIL_SETTLED
    by_branch = {e["branch"]: e["data"]["verdict"] for e in world.log("attempt-verdict")}
    assert by_branch == {"north": "valid", "south": "valid", "east": "interrupted", "west": "interrupted"}
    assert sorted(e["branch"] for e in world.log("report-outcome")) == ["north", "south"]
    again = world.next().json
    assert again["action"] == "workers"
    assert [(b["branch"], b["attempt"], b["retry"]) for b in again["branches"]] == [
        ("east", 2, True),
        ("west", 2, True),
    ]
    assert [e["attempt"] for e in world.log("attempt-started") if e["branch"] in ("north", "south")] == [1, 1]


def test_a_run_cut_off_twice_in_a_row_goes_on_retrying_and_does_not_park(world):
    _cut_off(world)
    _resume(world, "--confirm")
    assert world.next().json["attempt"] == 2

    _resume(world, "--confirm")
    third = world.next().json

    assert (third["action"], third["attempt"], third["retry"], third["model"]) == ("worker", 3, True, "sonnet")
    assert [(e["attempt"], e["data"]["verdict"]) for e in world.log("attempt-verdict")] == [
        (1, "interrupted"),
        (2, "interrupted"),
    ]


def test_the_dead_workers_late_put_for_the_interrupted_attempt_is_refused_stale_attempt(world):
    first = _cut_off(world)
    _resume(world, "--confirm")
    assert world.next().json["attempt"] == 2
    body = {"outcome": "DONE", "summary": "Late.", "decision": None, "files": [], "evidence": []}

    code = run_dir.main(
        ["put", "--repo", str(world.repo), "--vault", str(world.vault), "--run", world.run, "--branch", "worker"]
        + ["--seq", "1", "--attempt", "1", "--kind", "report"],
        stdin=io.BytesIO(json.dumps(body).encode()),
        env=world.env,
    )

    assert code == 2 and "reason-code: stale-attempt" in world.capsys.readouterr().err
    assert not Path(first["inputs"]["report_file"]).exists()


def test_resume_confirm_twice_in_a_row_records_nothing_the_second_time(world):
    _cut_off(world, "valid")
    _resume(world, "--confirm")
    before = _log_bytes(world)

    second = _resume(world, "--confirm")

    assert second.code == 0, second.err
    assert (second.json["settlements"], second.json["then"]) == ([], "next")
    assert _log_bytes(world) == before


def test_a_report_that_lands_between_the_preview_and_the_confirm_is_judged_as_it_is_at_the_confirm(world):
    action = _cut_off(world)
    preview = _resume(world).json
    world.put_report(action)

    confirmed = _resume(world, "--confirm").json

    assert preview["settlements"] == [_settled("worker", 1, "interrupted", "report-missing")]
    assert confirmed["settlements"] == [_settled("worker", 1, "valid", "report-present", "DONE")]
    assert [e["data"]["verdict"] for e in world.log("attempt-verdict")] == ["valid"]
    assert [(e["attempt"], e["data"]["outcome"]) for e in world.log("report-outcome")] == [(1, "DONE")]


def test_a_resume_confirm_whose_attempt_another_session_retried_after_planning_records_nothing_for_the_retry(
    world, monkeypatch
):
    _cut_off(world)
    planned = run_engine.Engine.settlement_plan

    def plan_then_another_session_retries(self, state):
        plan = planned(self, state)
        _another_session_settles_and_retries(world)
        return plan

    monkeypatch.setattr(run_engine.Engine, "settlement_plan", plan_then_another_session_retries)

    r = _resume(world, "--confirm")

    assert r.code == 0, r.err
    assert r.json["settlements"] == []
    assert [(e["attempt"], e["data"]["verdict"]) for e in world.log("attempt-verdict")] == [(1, "interrupted")]
    assert [e["attempt"] for e in world.log("attempt-started") if e["branch"] == "worker"] == [1, 2]


def test_a_report_landing_after_the_plan_but_before_the_record_is_recorded_valid_with_its_outcome(
    world, monkeypatch
):
    action = _cut_off(world)
    planned = run_engine.Engine.settlement_plan

    def plan_then_the_report_lands(self, state):
        plan = planned(self, state)
        world.put_report(action)
        return plan

    monkeypatch.setattr(run_engine.Engine, "settlement_plan", plan_then_the_report_lands)

    r = _resume(world, "--confirm")

    assert r.code == 0, r.err
    assert r.json["settlements"] == [_settled("worker", 1, "valid", "report-present", "DONE")]
    assert [(e["attempt"], e["data"]["outcome"]) for e in world.log("report-outcome")] == [(1, "DONE")]


def test_a_closed_run_with_an_open_attempt_is_refused_run_closed_by_resume_confirm_and_nothing_is_recorded(world):
    _cut_off(world, "valid")
    argv = ["close", "--repo", str(world.repo), "--vault", str(world.vault), "--run", world.run]
    assert run_dir.main(argv, env=world.env) == 0
    world.capsys.readouterr()
    before = _log_bytes(world)

    r = _resume(world, "--confirm")

    assert (r.code, r.reason) == (2, "run-closed")
    assert _log_bytes(world) == before


def _engine(world):
    """An Engine over the world's run, for a test that drives one of its steps directly."""
    a = run_engine._parser().parse_args(
        ["resume", "--repo", str(world.repo), "--vault", str(world.vault), "--run", world.run, "--confirm"]
    )
    return run_engine.Engine(
        a,
        seams=world.stub.seams(),
        harness_reader=lambda: [],
        agents_dir=AGENTS,
        scripts_dir=SCRIPTS,
        git=run_dir._git,
        now=None,
        env=world.env,
        runner=world.lore,
        hostname=None,
        token=None,
    )


def test_the_outcome_step_rereads_the_log_under_the_lock_and_skips_an_outcome_written_while_it_waited(world):
    _cut_off(world, "valid")
    argv = ["--repo", str(world.repo), "--vault", str(world.vault), "--run", world.run]
    check = ["check", *argv, "--branch", "worker", "--attempt", "1", "--context", "resume"]
    assert run_dir.main(check, env=world.env) == 0
    world.capsys.readouterr()
    engine, other = _engine(world), _engine(world)
    engine.read()
    state = other.read()
    answered = []
    step = threading.Thread(target=lambda: answered.append(engine.record_outcome("worker", 1)))
    waited = False
    try:
        with run_dir._locked(other.root, "other-host", lambda: datetime.now(timezone.utc)):
            step.start()
            step.join(0.5)
            waited = step.is_alive()
            other.emit_locked(
                "report-outcome", other.report_outcome(state, "worker", 1)[1], state, branch="worker", attempt=1
            )
    finally:
        step.join(30)

    assert waited
    assert answered == ["DONE"]
    assert [(e["attempt"], e["data"]["outcome"]) for e in world.log("report-outcome")] == [(1, "DONE")]


def test_an_attempt_another_resume_settled_after_this_ones_read_is_left_out_of_the_plan(world):
    _cut_off(world, "valid")
    engine = _engine(world)
    state = engine.read()
    assert _resume(world, "--confirm").json["settlements"] != []

    assert engine.settlement_plan(state) == []


def test_two_resume_confirms_started_at_once_record_one_verdict_and_one_outcome_and_neither_hangs(world, tmp_path):
    _cut_off(world, "valid")
    shim = tmp_path / "bin"
    shim.mkdir()
    (shim / "trailhead").write_text("#!/bin/sh\nexit 1\n")
    (shim / "trailhead").chmod(0o755)
    # The engine reads the spec's slice parent through whatever `lore` is on PATH; a host without one (CI) must
    # not turn the two resumes into a refusal, so the shim answers the search with no hits.
    (shim / "lore").write_text('#!/bin/sh\necho \'{"hits": []}\'\n')
    (shim / "lore").chmod(0o755)
    env = {**world.env, "PATH": f"{shim}{os.pathsep}{os.environ['PATH']}"}
    argv = [sys.executable, str(SCRIPTS / "run_engine.py"), "resume", "--repo", str(world.repo)]
    argv += ["--vault", str(world.vault), "--run", world.run, "--confirm"]
    pipes = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE, "text": True}
    procs = [subprocess.Popen(argv, env=env, **pipes) for _ in range(2)]
    try:
        done = [p.communicate(timeout=60) for p in procs]
    except subprocess.TimeoutExpired:
        for p in procs:
            p.kill()
        pytest.fail("a resume --confirm did not finish: it is waiting on a lock it holds itself")

    assert [p.returncode for p in procs] == [0, 0], done
    assert [e["data"]["verdict"] for e in world.log("attempt-verdict")] == ["valid"]
    assert [e["data"]["outcome"] for e in world.log("report-outcome")] == ["DONE"]
    assert sum(len(json.loads(out)["settlements"]) for out, _ in done) == 1


# -- returned names the attempt its worker was started for ----------------------


def test_a_late_returned_for_an_interrupted_attempt_is_refused_before_the_harness_is_asked_and_the_retry_is_left_alone(
    world,
):
    _cut_off(world)
    _resume(world, "--confirm")
    assert world.next().json["attempt"] == 2
    before = world.log()
    asked = (list(world.stub.usage_calls), list(world.stub.running_calls))

    r = world.returned(attempt=1)

    assert (r.code, r.reason) == (2, "stale-attempt")
    assert (world.stub.usage_calls, world.stub.running_calls) == asked
    assert world.log() == before
    assert [(e["attempt"], e["data"]["verdict"]) for e in world.log("attempt-verdict")] == [(1, "interrupted")]
    assert len([e for e in world.log("attempt-started") if e["branch"] == "worker"]) == 2
    assert world.next().json["attempt"] == 2


def test_a_retry_landing_after_returneds_read_is_refused_stale_attempt_by_check_and_the_retry_stays_open(world):
    _cut_off(world)
    asked = world.stub.usage

    def usage_then_another_session_retries(worker_id=None):
        if worker_id == "w1":
            _another_session_settles_and_retries(world)
        return asked(worker_id)

    world.stub.usage = usage_then_another_session_retries

    r = world.returned(attempt=1)

    assert (r.code, r.reason) == (2, "stale-attempt")
    assert [(e["attempt"], e["data"]["verdict"]) for e in world.log("attempt-verdict")] == [(1, "interrupted")]
    assert [e["attempt"] for e in world.log("attempt-started") if e["branch"] == "worker"] == [1, 2]
    assert {e["attempt"] for e in world.log("worker-finished")} <= {1}


def _another_session_settles(world):
    argv = ["--repo", str(world.repo), "--vault", str(world.vault), "--run", world.run, "--branch", "worker"]
    with contextlib.redirect_stdout(io.StringIO()):
        assert run_dir.main(["check", *argv, "--attempt", "1", "--context", "resume"], env=world.env) == 0


@pytest.mark.parametrize(
    "interleaved, reason",
    [(_another_session_settles_and_retries, "stale-attempt"), (_another_session_settles, "no-open-attempt")],
    ids=["retried", "settled"],
)
def test_returned_for_an_attempt_another_session_closed_while_the_harness_was_asked_writes_no_worker_finished(
    world, interleaved, reason
):
    _cut_off(world)
    asked = world.stub.usage

    def usage_then_another_session_acts(worker_id=None):
        if worker_id == "w1":
            interleaved(world)
        return asked(worker_id)

    world.stub.usage = usage_then_another_session_acts

    r = world.returned(attempt=1)

    assert world.log("worker-finished") == []
    assert (r.code, r.reason) == (2, reason)


def test_returned_for_an_attempt_above_the_newest_is_refused_stale_attempt_and_records_nothing(world):
    _cut_off(world)
    before = world.log()

    r = world.returned(attempt=2)

    assert (r.code, r.reason) == (2, "stale-attempt")
    assert world.log() == before


def test_returned_without_an_attempt_for_a_worker_branch_is_refused_usage_and_records_nothing(world):
    _cut_off(world)
    before = world.log()

    r = world.engine("returned", "--branch", "worker", "--worker-id", "w1")

    assert (r.code, r.reason) == (2, "usage")
    assert world.log() == before


def test_in_a_group_step_returned_judges_the_attempt_branch_by_branch(world):
    world.use(COUNCIL).open("slice")
    _, by_branch = council_actions(world)
    world.put_report({**by_branch["north"], "seq": 1}, "DONE")
    assert world.returned("w-south", "south").json["retry"]["attempt"] == 2
    retried = {a["branch"]: a for a in world.next().json["branches"]}
    before = world.log()

    south_one = world.returned("w-south", "south", attempt=1)
    north_two = world.returned("w-north", "north", attempt=2)

    assert [(r.code, r.reason) for r in (south_one, north_two)] == [(2, "stale-attempt")] * 2
    assert world.log() == before
    assert world.returned("w-north", "north", attempt=1).json["verdict"] == "valid"
    world.put_report({**retried["south"], "seq": 1})
    assert world.returned("w-south", "south", attempt=2).json["verdict"] == "valid"


# -- resume records the outcome a cut-off left out and closes a one-off that never returned ------------------


ABANDONED = {"unreadable": "worker-abandoned"}
ONEOFF_STARTED = {"role": "oneoff-worker", "wkind": "ordinary"}


def _check(world, branch="worker", attempt=1, context="returned"):
    argv = ["--repo", str(world.repo), "--vault", str(world.vault), "--run", world.run]
    with contextlib.redirect_stdout(io.StringIO()):
        code = run_dir.main(
            ["check", *argv, "--branch", branch, "--attempt", str(attempt), "--context", context], env=world.env
        )
    assert code == 0


def _append_at_the_current_step(world, kind, data, branch, attempt):
    opened = world.log("run-opened")[0]
    entered = (world.log("step-entered") or [{"step": "run", "seq": 0}])[-1]
    events.append_event(
        kind,
        data,
        runid=opened["runid"],
        workspace=opened["workspace"],
        session=opened["session"],
        ritual=opened["ritual"],
        step=entered["step"],
        seq=entered["seq"],
        branch=branch,
        attempt=attempt,
        spec=opened["spec"],
        host="other-host",
        now=lambda: datetime.now(timezone.utc),
        vault_root=world.vault,
        env=world.env,
    )


def _worker_finished(world, branch="worker", attempt=1):
    _append_at_the_current_step(
        world, "worker-finished", {"workerid": "w-dead", "usage": {"unreadable": "usage-unavailable"}}, branch, attempt
    )


def _cut_off_after_the_verdict(world):
    """The worker finished and its valid verdict is recorded; the session died before the report-outcome."""
    action = _cut_off(world, "valid")
    _check(world)
    _worker_finished(world)
    return action


MISSING_OUTCOME = {
    "kind": "outcome",
    "branch": "worker",
    "attempt": 1,
    "verdict": "valid",
    "reason": "report-present",
    "outcome": "DONE",
}
REPORT_CHANGED_FAILURE = {**MISSING_OUTCOME, "verdict": "failed", "reason": "report-changed", "outcome": None}
ABANDONED_ONEOFF = {
    "kind": "oneoff",
    "branch": "oneoff",
    "attempt": 0,
    "verdict": None,
    "reason": "worker-abandoned",
    "outcome": None,
}


def test_resume_without_confirm_lists_the_outcome_a_valid_verdict_lacks_and_writes_nothing(world):
    _cut_off_after_the_verdict(world)
    before = _log_bytes(world)

    r = _resume(world)

    assert r.code == 0, r.err
    assert (r.json["settlements"], r.json["then"], r.json["confirmed"]) == ([MISSING_OUTCOME], "confirm", False)
    assert _log_bytes(world) == before


def test_resume_confirm_records_the_missing_outcome_from_the_report_on_disk_and_next_routes_on(world):
    _cut_off_after_the_verdict(world)

    r = _resume(world, "--confirm")

    assert r.code == 0, r.err
    assert (r.json["settlements"], r.json["then"]) == ([MISSING_OUTCOME], "next")
    (outcome,) = world.log("report-outcome")
    (verdict,) = world.log("attempt-verdict")
    assert (outcome["attempt"], outcome["data"]["outcome"]) == (1, "DONE")
    assert outcome["data"]["reportpath"].endswith("attempt-1/report.json")
    assert outcome["data"]["reportsha"] == verdict["data"]["reportsha"]
    ask = world.next().json
    assert (ask["action"], ask["step"]) == ("ask", "confirm")


def test_a_cut_off_at_one_branch_of_a_group_step_gets_only_that_branchs_outcome(world):
    by_branch = _cut_off_council(world)
    for n in ("north", "south"):
        _check(world, n)
    for n in ("east", "west"):
        _check(world, n, context="resume")
    assert {e["branch"]: e["data"]["verdict"] for e in world.log("attempt-verdict")} == {
        "north": "valid",
        "south": "valid",
        "east": "interrupted",
        "west": "interrupted",
    }
    _append_at_the_current_step(world, "report-outcome", {"outcome": "DONE"}, "south", 1)
    south_report = Path(by_branch["south"]["inputs"]["report_file"])
    reports = {n: Path(by_branch[n]["inputs"]["report_file"]).read_bytes() for n in ("north", "south")}
    before = world.log("report-outcome")

    r = _resume(world, "--confirm")

    assert r.code == 0, r.err
    assert r.json["settlements"] == [
        {**MISSING_OUTCOME, "branch": "north", "attempt": 1},
    ]
    assert [e["branch"] for e in world.log("report-outcome")] == [e["branch"] for e in before] + ["north"]
    assert south_report.read_bytes() == reports["south"]
    assert Path(by_branch["north"]["inputs"]["report_file"]).read_bytes() == reports["north"]


def test_a_report_changed_since_its_check_records_no_outcome_and_the_message_says_report_changed(world):
    action = _cut_off_after_the_verdict(world)
    Path(action["inputs"]["report_file"]).write_text(
        json.dumps({"outcome": "BLOCKED", "summary": "Edited.", "decision": None, "files": [], "evidence": []}),
        encoding="utf-8",
    )
    before = _log_bytes(world)

    preview = _resume(world)

    assert (preview.code, preview.json["settlements"], preview.json["then"]) == (0, [REPORT_CHANGED_FAILURE], "confirm")
    assert "report-changed" in preview.json["message"]
    assert "failed (report-changed), so it will be retried" in preview.json["standing"][2]
    assert _log_bytes(world) == before

    confirmed = _resume(world, "--confirm")
    assert confirmed.json["standing"][2] == preview.json["standing"][2]
    assert preview.json["standing"][-1].startswith("1 verdict and 0 outcomes are still to be confirmed")

    assert (confirmed.code, confirmed.json["settlements"], confirmed.json["then"]) == (
        0,
        [REPORT_CHANGED_FAILURE],
        "next",
    )
    assert "report-changed" in confirmed.json["message"]
    assert world.log("report-outcome") == []
    assert [(e["data"]["verdict"], e["data"]["reason"]) for e in world.log("attempt-verdict")] == [
        ("valid", "report-present"),
        ("failed", "report-changed"),
    ]


def test_a_valid_verdict_that_already_has_its_outcome_plans_nothing(world):
    _cut_off(world, "valid")
    assert world.returned(attempt=1).code == 0
    before = _log_bytes(world)

    plain = _resume(world)
    confirmed = _resume(world, "--confirm")

    assert [(r.json["settlements"], r.json["then"]) for r in (plain, confirmed)] == [([], "next")] * 2
    assert _log_bytes(world) == before


@pytest.mark.parametrize("mode", [[], ["--confirm"]], ids=["preview", "confirmed"])
@pytest.mark.parametrize("doc, worker, ask, ok, other", FILES, ids=["alpha", "beta"])
def test_resume_after_an_answered_ask_that_next_has_not_yet_left_settles_nothing_and_says_so(
    world, doc, worker, ask, ok, other, mode
):
    world.use(doc).open(doc["ritual"])
    _world_shape_answered(world, ok)
    before = _log_bytes(world)

    r = world.engine("resume", *mode, steps=False, scripts_dir=_standing_root(world, doc, doc["ritual"]))

    assert r.code == 0, r.err
    assert r.json["settlements"] == []
    assert "no outcome was recorded" not in r.json["message"]
    assert "report-changed" not in r.json["message"]
    if not mode:
        assert _log_bytes(world) == before


def _open_slice_with_a_oneoff(world, tmp_path):
    world.use(PROPOSE_CONFIRM_BUILD).open("slice")
    _start_oneoff(world, tmp_path)


def test_resume_confirm_closes_a_oneoff_that_never_returned_so_a_new_one_starts(world, tmp_path):
    _open_slice_with_a_oneoff(world, tmp_path)
    refused = world.engine("oneoff", "--file", str(_brief(tmp_path)), steps=False)
    assert (refused.code, refused.reason) == (2, "oneoff-already-open")
    before = _log_bytes(world)

    preview = _resume(world)

    assert (preview.json["settlements"], preview.json["then"]) == ([ABANDONED_ONEOFF], "confirm")
    assert _log_bytes(world) == before
    still = world.engine("oneoff", "--file", str(_brief(tmp_path)), steps=False)
    assert (still.code, still.reason) == (2, "oneoff-already-open")

    confirmed = _resume(world, "--confirm")

    assert (confirmed.json["settlements"], confirmed.json["then"]) == ([ABANDONED_ONEOFF], "next")
    late = world.returned(worker_id="w-late", branch="oneoff")
    assert (late.code, late.reason) == (2, "no-open-attempt")
    assert world.engine("oneoff", "--file", str(_brief(tmp_path)), steps=False).code == 0
    assert len(world.log("worker-started")) == 2


def test_the_close_of_an_abandoned_oneoff_is_a_schema_valid_worker_finished_with_the_marker_and_usage(world, tmp_path):
    _open_slice_with_a_oneoff(world, tmp_path)

    _resume(world, "--confirm")

    found, skips = events.read_events(world.vault)
    assert skips == []
    (finished,) = [e for e in found if e["type"].endswith(".worker-finished.v1")]
    assert (finished["branch"], finished["attempt"]) == ("oneoff", 0)
    assert (finished["data"]["workerid"], finished["data"]["usage"]) == ("oneoff-abandoned", ABANDONED)


def test_a_oneoff_that_returned_is_not_listed_for_closing(world, tmp_path):
    _open_slice_with_a_oneoff(world, tmp_path)
    assert world.returned(worker_id="w1", branch="oneoff").code == 0
    before = _log_bytes(world)

    r = _resume(world, "--confirm")

    assert (r.json["settlements"], r.json["then"]) == ([], "next")
    assert _log_bytes(world) == before


def test_oneoffs_left_open_at_an_older_step_visit_are_not_closed_by_a_resume_at_a_later_one(world, tmp_path):
    world.use(PROPOSE_CONFIRM_BUILD).open("slice")
    action = world.next().json
    for _ in range(2):
        _append_at_the_current_step(world, "worker-started", ONEOFF_STARTED, "oneoff", 0)
    world.put_report(action)
    assert world.returned().code == 0
    assert world.next().json["action"] == "ask"
    before = _log_bytes(world)

    r = _resume(world, "--confirm")

    assert (r.json["settlements"], r.json["then"]) == ([], "next")
    assert _log_bytes(world) == before


def test_two_oneoffs_open_at_this_step_visit_are_both_closed(world, tmp_path):
    world.use(PROPOSE_CONFIRM_BUILD).open("slice")
    world.next()
    for _ in range(2):
        _append_at_the_current_step(world, "worker-started", ONEOFF_STARTED, "oneoff", 0)

    r = _resume(world, "--confirm")

    assert [s["kind"] for s in r.json["settlements"] if s["kind"] == "oneoff"] == ["oneoff", "oneoff"]
    assert len(world.log("worker-finished")) == 2


def test_resume_confirm_twice_records_nothing_the_second_time_for_the_outcome_and_the_oneoff(world, tmp_path):
    _cut_off_after_the_verdict(world)
    _start_oneoff(world, tmp_path)
    first = _resume(world, "--confirm")
    assert [s["kind"] for s in first.json["settlements"]] == ["outcome", "oneoff"]
    before = _log_bytes(world)

    second = _resume(world, "--confirm")

    assert (second.json["settlements"], second.json["then"]) == ([], "next")
    assert _log_bytes(world) == before


def test_an_outcome_another_session_recorded_after_the_plan_is_not_recorded_again(world, monkeypatch):
    _cut_off_after_the_verdict(world)
    planned = run_engine.Engine.settlement_plan

    def plan_then_another_session_records_the_outcome(self, state):
        plan = planned(self, state)
        _append_at_the_current_step(world, "report-outcome", {"outcome": "DONE"}, "worker", 1)
        return plan

    monkeypatch.setattr(run_engine.Engine, "settlement_plan", plan_then_another_session_records_the_outcome)

    r = _resume(world, "--confirm")

    assert r.code == 0, r.err
    assert len(world.log("report-outcome")) == 1


def test_a_oneoff_another_session_closed_after_the_plan_is_not_closed_again(world, tmp_path, monkeypatch):
    _open_slice_with_a_oneoff(world, tmp_path)
    planned = run_engine.Engine.settlement_plan

    def plan_then_another_session_closes_the_oneoff(self, state):
        plan = planned(self, state)
        _append_at_the_current_step(
            world, "worker-finished", {"workerid": "w-other", "usage": ABANDONED}, "oneoff", 0
        )
        return plan

    monkeypatch.setattr(run_engine.Engine, "settlement_plan", plan_then_another_session_closes_the_oneoff)

    r = _resume(world, "--confirm")

    assert r.code == 0, r.err
    assert len(world.log("worker-finished")) == 1


@pytest.mark.parametrize("planted", ["the-report-file", "the-attempt-folder"])
def test_a_report_behind_a_symlink_records_no_outcome_though_its_bytes_match_the_verdict(world, planted):
    action = _cut_off_after_the_verdict(world)
    report = Path(action["inputs"]["report_file"])
    elsewhere = world.tmp_path / "elsewhere"
    if planted == "the-report-file":
        elsewhere.mkdir()
        (elsewhere / "report.json").write_bytes(report.read_bytes())
        report.unlink()
        report.symlink_to(elsewhere / "report.json")
    else:
        report.parent.rename(elsewhere)
        report.parent.symlink_to(elsewhere)
    before = _log_bytes(world)

    preview = _resume(world)
    assert _log_bytes(world) == before
    confirmed = _resume(world, "--confirm")

    for r in (preview, confirmed):
        assert r.code == 0, r.err
        assert r.json["settlements"] == [REPORT_CHANGED_FAILURE]
        assert "report-changed" in r.json["message"]
    assert world.log("report-outcome") == []


def _after_the_check(monkeypatch, act):
    """Run `act()` once the engine's `check` call has recorded its verdict, before the engine reads the report."""
    real = run_engine.Engine.rd

    def rd(self, cmd, *args):
        fields = real(self, cmd, *args)
        if cmd == "check":
            act()
        return fields

    monkeypatch.setattr(run_engine.Engine, "rd", rd)


class StillBlocked(Exception):
    pass


@contextlib.contextmanager
def _within(seconds):
    def expired(*_):
        raise StillBlocked(f"still blocked after {seconds} seconds")

    previous = signal.signal(signal.SIGALRM, expired)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


def test_a_report_rewritten_after_its_check_is_not_recorded_as_the_outcome_by_returned(world, monkeypatch):
    action = _cut_off(world, "valid")
    report = Path(action["inputs"]["report_file"])
    rewritten = json.dumps({"outcome": "BLOCKED", "summary": "Edited.", "decision": None, "files": [], "evidence": []})
    _after_the_check(monkeypatch, lambda: report.write_text(rewritten, encoding="utf-8"))

    r = world.returned(attempt=1)

    assert (r.code, r.reason) == (2, "report-changed")
    assert world.log("report-outcome") == []
    assert [e["data"]["verdict"] for e in world.log("attempt-verdict")] == ["valid"]


def _rewrite_once(report: Path, outcome: str):
    done = []

    def rewrite():
        if not done:
            done.append(1)
            report.write_text(
                json.dumps({"outcome": outcome, "summary": "Edited.", "decision": None, "files": [], "evidence": []}),
                encoding="utf-8",
            )

    return rewrite


@pytest.mark.parametrize("doc, worker, ask, ok, other", FILES, ids=["alpha", "beta"])
def test_a_report_rewritten_after_returned_checked_it_is_counted_failed_by_resume_confirm_and_next_retries_the_step(
    world, monkeypatch, doc, worker, ask, ok, other
):
    world.use(doc).open(doc["ritual"])
    action = world.next().json
    world.put_report(action, ok)
    _after_the_check(monkeypatch, _rewrite_once(Path(action["inputs"]["report_file"]), other))
    refused = world.returned(attempt=1)
    assert (refused.code, refused.reason) == (2, "report-changed")

    confirmed = _resume_standing(world, doc, doc["ritual"], "--confirm")

    assert [(s["branch"], s["attempt"], s["verdict"], s["reason"]) for s in confirmed["settlements"]] == [
        ("worker", 1, "failed", "report-changed")
    ]
    assert confirmed["then"] == "next"
    retry = world.next().json
    assert (retry["action"], retry["step"], retry["attempt"], retry["retry"]) == ("worker", worker, 2, True)
    failure = retry["inputs"]["previous_failure"]
    assert (failure["reason_code"], bool(failure["remedy"])) == ("report-changed", True)
    assert world.log("report-outcome") == []


def _after_the_recording_check(monkeypatch, act):
    """Run `act()` once, after the engine's recording `check` call (not its dry run) has written its verdict."""
    real = run_engine.Engine.rd
    done = []

    def rd(self, cmd, *args):
        fields = real(self, cmd, *args)
        if cmd == "check" and "--dry-run" not in args and not done:
            done.append(1)
            act()
        return fields

    monkeypatch.setattr(run_engine.Engine, "rd", rd)


def test_a_report_rewritten_after_resumes_own_check_does_not_stop_the_later_settlements_of_the_same_confirm(
    world, monkeypatch, tmp_path
):
    action = _cut_off(world, "valid")
    _start_oneoff(world, tmp_path)
    _after_the_recording_check(monkeypatch, _rewrite_once(Path(action["inputs"]["report_file"]), "BLOCKED"))

    r = _resume(world, "--confirm")

    assert r.code == 0, r.err
    assert [(s["kind"], s["verdict"], s["reason"]) for s in r.json["settlements"]] == [
        ("verdict", "failed", "report-changed"),
        ("oneoff", None, "worker-abandoned"),
    ]
    assert [(e["data"]["verdict"], e["data"]["reason"]) for e in world.log("attempt-verdict")] == [
        ("valid", "report-present"),
        ("failed", "report-changed"),
    ]
    assert [e["data"]["workerid"] for e in world.log("worker-finished")] == ["oneoff-abandoned"]
    assert world.log("report-outcome") == []
    assert "failed (report-changed), so it will be retried" in r.json["standing"][2]
    assert world.next().json["attempt"] == 2


def test_a_report_change_another_session_already_settled_as_failed_is_not_failed_a_second_time(world, monkeypatch):
    action = _cut_off(world, "valid")
    rewrite = _rewrite_once(Path(action["inputs"]["report_file"]), "BLOCKED")

    def rewrite_then_another_session_settles_it():
        rewrite()
        other = _engine(world)
        other.read()
        other.record_missing_outcome("worker", 1)

    _after_the_recording_check(monkeypatch, rewrite_then_another_session_settles_it)

    r = _resume(world, "--confirm")

    assert r.code == 0, r.err
    assert [(e["data"]["verdict"], e["data"]["reason"]) for e in world.log("attempt-verdict")] == [
        ("valid", "report-present"),
        ("failed", "report-changed"),
    ]


def test_a_report_removed_between_the_dry_run_check_and_the_outcome_read_is_previewed_as_report_changed(
    world, monkeypatch
):
    action = _cut_off(world, "valid")
    _after_the_check(monkeypatch, lambda: Path(action["inputs"]["report_file"]).unlink(missing_ok=True))
    before = _log_bytes(world)

    preview = _resume_standing(world, PROPOSE_CONFIRM_BUILD, "slice")

    assert preview["settlements"] == [
        {**MISSING_OUTCOME, "kind": "verdict", "verdict": "valid", "reason": "report-changed", "outcome": None}
    ]
    assert (preview["then"], "report-changed" in preview["message"]) == ("confirm", True)
    assert "has not reported" in preview["standing"][2]
    assert _log_bytes(world) == before

    confirmed = _resume_standing(world, PROPOSE_CONFIRM_BUILD, "slice", "--confirm")

    assert confirmed["settlements"] == [_settled("worker", 1, "interrupted", "report-missing")]


def test_a_report_nested_too_deeply_to_parse_after_the_dry_run_check_is_previewed_as_report_changed(
    world, monkeypatch
):
    action = _cut_off(world, "valid")
    report = Path(action["inputs"]["report_file"])
    _after_the_check(monkeypatch, lambda: report.write_text("[" * 1_000_000 + "]" * 1_000_000, encoding="utf-8"))

    preview = _resume_standing(world, PROPOSE_CONFIRM_BUILD, "slice")

    assert [(s["verdict"], s["reason"]) for s in preview["settlements"]] == [("valid", "report-changed")]


def test_a_report_nested_too_deeply_to_parse_after_its_verdict_is_previewed_as_failed_report_changed(world):
    action = _cut_off_after_the_verdict(world)
    Path(action["inputs"]["report_file"]).write_text("[" * 1_000_000 + "]" * 1_000_000, encoding="utf-8")

    preview = _resume_standing(world, PROPOSE_CONFIRM_BUILD, "slice")

    assert preview["settlements"] == [REPORT_CHANGED_FAILURE]


def test_returned_records_one_outcome_when_resume_recorded_it_between_returneds_check_and_its_write(
    world, monkeypatch
):
    _cut_off(world, "valid")
    _after_the_check(
        monkeypatch, lambda: _append_at_the_current_step(world, "report-outcome", {"outcome": "DONE"}, "worker", 1)
    )

    r = world.returned(attempt=1)

    assert (r.code, r.json["verdict"], r.json["outcome"]) == (0, "valid", "DONE")
    assert [(e["attempt"], e["data"]["outcome"]) for e in world.log("report-outcome")] == [(1, "DONE")]


def _close_the_run_before_the_next_lock(world, monkeypatch):
    """Another session closes the run just before the engine takes the run lock the next time it does."""
    real = run_dir._locked
    closed = []

    @contextlib.contextmanager
    def locked(root, host, now):
        if not closed:
            closed.append(1)
            _append_at_the_current_step(world, "run-closed", {"outcome": "abandoned"}, "run", 0)
        with real(root, host, now) as held:
            yield held

    monkeypatch.setattr(run_dir, "_locked", locked)


def _returned_worker(world, tmp_path):
    _cut_off(world, "valid")
    return lambda: world.returned(attempt=1)


def _returned_oneoff(world, tmp_path):
    world.use(PROPOSE_CONFIRM_BUILD).open("slice")
    _start_oneoff(world, tmp_path)
    return lambda: world.returned(worker_id="w1", branch="oneoff")


@pytest.mark.parametrize("setup", [_returned_worker, _returned_oneoff], ids=["worker", "oneoff"])
def test_returned_refuses_run_closed_and_writes_nothing_when_the_run_closed_before_its_lock(
    world, tmp_path, monkeypatch, setup
):
    call = setup(world, tmp_path)
    before = len(world.log())
    _close_the_run_before_the_next_lock(world, monkeypatch)

    r = call()

    assert (r.code, r.reason) == (2, "run-closed")
    assert len(world.log()) == before + 1


def _record_outcome(engine):
    return engine.record_outcome("worker", 1)


def _record_missing_outcome(engine):
    return engine.record_missing_outcome("worker", 1)


def _close_abandoned_oneoff(engine):
    return engine.close_abandoned_oneoff()


@pytest.mark.parametrize(
    "setup, write",
    [
        (lambda world, tmp_path: _cut_off_after_the_verdict(world), _record_outcome),
        (lambda world, tmp_path: _cut_off_after_the_verdict(world), _record_missing_outcome),
        (lambda world, tmp_path: _open_slice_with_a_oneoff(world, tmp_path), _close_abandoned_oneoff),
    ],
    ids=["record_outcome", "record_missing_outcome", "close_abandoned_oneoff"],
)
def test_a_resume_write_refuses_run_closed_and_writes_nothing_when_the_run_closed_before_its_lock(
    world, tmp_path, monkeypatch, setup, write
):
    setup(world, tmp_path)
    engine = _engine(world)
    engine.read()
    before = len(world.log())
    _close_the_run_before_the_next_lock(world, monkeypatch)

    with pytest.raises(run_engine.EngineRefusal) as refused:
        write(engine)

    assert refused.value.code == "run-closed"
    assert len(world.log()) == before + 1


def _start_a_oneoff_call(world, tmp_path):
    world.use(PROPOSE_CONFIRM_BUILD).open("slice")
    brief = _brief(tmp_path)
    return lambda: world.engine("oneoff", "--file", str(brief), steps=False)


def _engine_call(setup, write):
    def prepare(world, tmp_path):
        setup(world, tmp_path)
        engine = _engine(world)
        engine.read()
        return lambda: write(engine)

    return prepare


@pytest.mark.parametrize(
    "prepare",
    [
        _returned_worker,
        _returned_oneoff,
        _start_a_oneoff_call,
        _engine_call(lambda world, tmp_path: _cut_off_after_the_verdict(world), _record_outcome),
        _engine_call(lambda world, tmp_path: _cut_off_after_the_verdict(world), _record_missing_outcome),
        _engine_call(lambda world, tmp_path: _open_slice_with_a_oneoff(world, tmp_path), _close_abandoned_oneoff),
    ],
    ids=["returned", "returned-oneoff", "oneoff", "record_outcome", "record_missing_outcome", "close_abandoned_oneoff"],
)
def test_a_run_root_that_is_a_symlink_is_refused_before_the_run_lock_is_created_through_it(
    world, tmp_path, prepare
):
    call = prepare(world, tmp_path)
    root = world.run_root()
    elsewhere = tmp_path / "elsewhere"
    root.rename(elsewhere)
    (elsewhere / ".lock").unlink(missing_ok=True)
    root.symlink_to(elsewhere)

    with contextlib.suppress(run_engine.EngineRefusal, run_dir.Refusal):
        call()

    assert not (elsewhere / ".lock").exists()


def test_a_fifo_put_at_the_report_after_its_check_is_refused_by_returned_and_does_not_block(world, monkeypatch):
    action = _cut_off(world, "valid")
    report = Path(action["inputs"]["report_file"])

    def plant():
        report.unlink()
        os.mkfifo(report)

    _after_the_check(monkeypatch, plant)

    with _within(20):
        r = world.returned(attempt=1)

    assert (r.code, r.reason) == (2, "report-changed")
    assert world.log("report-outcome") == []


def test_a_report_over_the_size_cap_is_refused_when_its_outcome_is_read(world):
    action = _cut_off(world, "valid")
    Path(action["inputs"]["report_file"]).write_text(
        json.dumps({"outcome": "DONE", "pad": "x" * (run_dir.REPORT_MAX_BYTES + 1)}), encoding="utf-8"
    )
    engine = _engine(world)

    with pytest.raises(ValueError):
        engine.report_outcome(engine.read(), "worker", 1)


# -- resume says where the run stands ------------------------------------------


def _standing_root(world, doc, ritual):
    """A craft folder whose skills/<ritual>/steps.json is `doc`, so resume finds the step file the run was driven
    with; its scripts folder, the one resume takes the steps file's place from."""
    craft = world.tmp_path / "craft"
    (craft / "skills" / ritual).mkdir(parents=True, exist_ok=True)
    (craft / "skills" / ritual / "steps.json").write_text(json.dumps(doc))
    (craft / "scripts").mkdir(exist_ok=True)
    return craft / "scripts"


def _resume_standing(world, doc, ritual, *args, **kw):
    r = world.engine("resume", *args, steps=False, scripts_dir=_standing_root(world, doc, ritual), **kw)
    assert r.code == 0, r.err
    return r.json


def _apart_from_the_confirm_sentence(standing):
    return [ln for ln in standing if "to be confirmed" not in ln]


def _retry_now(world):
    argv = ["--repo", str(world.repo), "--vault", str(world.vault), "--run", world.run, "--branch", "worker"]
    with contextlib.redirect_stdout(io.StringIO()):
        assert run_dir.main(["retry", *argv], env=world.env) == 0


def _answer_confirm(world):
    reply = world.tmp_path / "confirm.txt"
    reply.write_text("go ahead")
    assert world.engine("answer", "--kind", "confirm", "--file", str(reply)).code == 0


def _world_shape_fresh(world, ok):
    pass


def _world_shape_worker_started(world, ok):
    engine = _engine(world)
    engine.begin(load(world.doc)["steps"][next(iter(load(world.doc)["steps"]))], "worker", engine.read())


def _world_shape_worker_running(world, ok):
    world.next()


def _world_shape_worker_returned_valid(world, ok):
    world.put_report(world.next().json, ok)
    world.returned()


def _world_shape_failed_once(world, ok):
    world.next()
    _check(world)


def _world_shape_failed_once_and_retried(world, ok):
    _world_shape_failed_once(world, ok)
    _retry_now(world)


def _world_shape_failed_twice(world, ok):
    _world_shape_failed_once(world, ok)
    world.next()
    _check(world, attempt=2)


def _world_shape_waiting_on_answer(world, ok):
    _world_shape_worker_returned_valid(world, ok)
    world.next()


def _world_shape_answered(world, ok):
    _world_shape_waiting_on_answer(world, ok)
    _answer_confirm(world)


NEXT_WORKER = {"propose": "build", "draft": "ship"}
STANDS = {
    "shape_fresh": lambda w, a: [f"starting at step {w}", "a worker will be started"],
    "shape_worker_started": lambda w, a: [f"a worker is to be started for step {w}"],
    "shape_worker_running": lambda w, a: [f"a worker was started for step {w}", "cut off", "will be retried"],
    "shape_worker_returned_valid": lambda w, a: [f"moving on to step {a}"],
    "shape_failed_once": lambda w, a: [f"a worker was started for step {w}", "failed (report-missing)", "retried"],
    "shape_failed_once_and_retried": lambda w, a: [f"a worker is to be started for step {w}"],
    "shape_failed_twice": lambda w, a: [f"parked at step {w}", "second-failure (report-missing)"],
    "shape_waiting_on_answer": lambda w, a: [f"waiting on the operator to answer step {a}"],
    "shape_answered": lambda w, a: [f"moving on to step {NEXT_WORKER[w]}"],
}


@pytest.mark.parametrize("shape, kind, phase", SHAPES, ids=lambda v: getattr(v, "__name__", v))
@pytest.mark.parametrize("doc, worker, ask, ok, other", FILES, ids=["alpha", "beta"])
def test_resume_says_where_the_run_stands_at_each_history_shape_for_every_step_file(
    world, doc, worker, ask, ok, other, shape, kind, phase
):
    world.use(doc).open(doc["ritual"])
    globals()[f"_world_{shape.__name__}"](world, ok)

    standing = _resume_standing(world, doc, doc["ritual"])["standing"]

    text = " ".join(standing).lower()
    for fragment in STANDS[shape.__name__](worker, ask):
        assert fragment in text, standing
    assert 1 <= len(standing) <= 5 and all(isinstance(ln, str) and ln for ln in standing)


@pytest.mark.parametrize("mode", [[], ["--confirm"]], ids=["preview", "confirmed"])
def test_a_valid_report_with_no_verdict_is_described_as_moving_on_never_as_a_worker_still_running(world, mode):
    _cut_off(world, "valid")

    standing = _resume_standing(world, PROPOSE_CONFIRM_BUILD, "slice", *mode)["standing"]

    text = " ".join(standing).lower()
    assert "moving on to step confirm" in text
    assert "has not reported" not in text and "cut off" not in text


@pytest.mark.parametrize("mode", [[], ["--confirm"]], ids=["preview", "confirmed"])
def test_a_run_with_no_report_is_described_as_cut_off_and_about_to_be_retried(world, mode):
    _cut_off(world)

    standing = _resume_standing(world, PROPOSE_CONFIRM_BUILD, "slice", *mode)["standing"]

    text = " ".join(standing).lower()
    assert "cut off" in text and "will be retried" in text
    assert "moving on" not in text


@pytest.mark.parametrize("case", ["a-valid-report", "no-report", "a-council-with-two-reports"])
def test_the_preview_and_the_confirmed_run_print_the_same_standing_apart_from_what_is_to_be_confirmed(world, case):
    doc = COUNCIL if case == "a-council-with-two-reports" else PROPOSE_CONFIRM_BUILD
    SETTLE_CASES[case][0](world)

    preview = _resume_standing(world, doc, "slice")["standing"]
    confirmed = _resume_standing(world, doc, "slice", "--confirm")["standing"]

    assert "to be confirmed" in " ".join(preview)
    assert "to be confirmed" not in " ".join(confirmed)
    assert _apart_from_the_confirm_sentence(preview) == _apart_from_the_confirm_sentence(confirmed)


@pytest.mark.parametrize(
    "fail, retried",
    [(_proposal_the_check_refuses, True), (_empty_summary, True), (_evidence_with_no_file, False)],
    ids=["file-check-refusal-after-an-unrepairable-failure", "repairable-failure", "second-unrepairable-failure"],
)
def test_the_preview_and_the_confirmed_run_agree_on_a_failed_verdict_the_park_rules_read_the_detail_of(
    world, fail, retried
):
    doc = _propose_checked_by("slice_create")
    world.use(doc).open("slice")
    _no_report(world.next().json)
    world.returned()
    fail(world.next().json)

    preview = _resume_standing(world, doc, "slice")["standing"]
    confirmed = _resume_standing(world, doc, "slice", "--confirm")["standing"]

    assert "to be confirmed" in " ".join(preview)
    assert _apart_from_the_confirm_sentence(preview) == _apart_from_the_confirm_sentence(confirmed)
    assert ("parked" in " ".join(confirmed).lower()) is not retried
    assert (world.next().json["action"] == "worker") is retried


@pytest.mark.parametrize("mode", [[], ["--confirm"]], ids=["preview", "confirmed"])
def test_a_pending_create_that_would_adopt_an_existing_parent_is_described_as_an_adopt_not_a_script_step(world, mode):
    world.use(CREATE_FIRST)
    world.stub.parent = "the-slice-parent"
    world.stub.created_here = True
    world.open("slice")

    standing = _resume_standing(world, CREATE_FIRST, "slice", *mode)["standing"]

    text = " ".join(standing)
    assert "adopts it" in text and "the-slice-parent" in text
    assert "script will be run" not in text


def test_the_sentence_about_what_is_to_be_confirmed_counts_the_verdicts_and_outcomes_it_would_record(world):
    _cut_off_council(world)

    preview = _resume_standing(world, COUNCIL, "slice")["standing"]

    (sentence,) = [ln for ln in preview if "to be confirmed" in ln]
    assert "4 verdicts and 2 outcomes" in sentence and "resume --confirm" in sentence


def test_a_run_with_nothing_to_settle_has_no_sentence_about_what_is_to_be_confirmed(world):
    _cut_off(world)
    world.next()

    standing = _resume_standing(world, PROPOSE_CONFIRM_BUILD, "slice", "--confirm")["standing"]
    again = _resume_standing(world, PROPOSE_CONFIRM_BUILD, "slice")["standing"]

    assert "to be confirmed" not in " ".join(standing + again)


def test_a_report_body_planted_in_the_run_directory_never_appears_in_the_standing(world):
    planted = "PLANTED-REPORT-BODY-7f3a"
    world.use(PROPOSE_CONFIRM_BUILD).open("slice")
    world.put_report(world.next().json, summary=planted)
    (world.run_root() / "notes.txt").write_text(planted)

    out = _resume_standing(world, PROPOSE_CONFIRM_BUILD, "slice")

    assert planted not in json.dumps(out["standing"])
    assert "moving on" in " ".join(out["standing"]).lower()


def test_an_operator_answer_planted_in_the_run_directory_never_appears_in_the_standing(world):
    planted = "PLANTED-ANSWER-9c1d"
    world.use(PROPOSE_CONFIRM_BUILD).open("slice")
    _world_shape_waiting_on_answer(world, "DONE")
    reply = world.tmp_path / "reply.txt"
    reply.write_text(planted)
    assert world.engine("answer", "--kind", "confirm", "--file", str(reply)).code == 0
    assert planted in "".join(p.read_text() for p in (world.run_root() / "answers").iterdir())

    out = _resume_standing(world, PROPOSE_CONFIRM_BUILD, "slice")

    assert planted not in json.dumps(out["standing"])
    assert "moving on to step build" in " ".join(out["standing"]).lower()


@pytest.mark.parametrize("mode", [[], ["--confirm"]], ids=["preview", "confirmed"])
def test_a_questions_ask_waiting_on_the_operator_says_questions_are_waiting_and_leaves_them_unchanged(world, mode):
    _reach_questions_ask(world, GOOD_QUESTIONS)
    world.next()
    engine = _engine(world)
    before = engine.shown_questions(engine.read())

    standing = _resume_standing(world, QUESTIONS_REVIEW, "alpha", *mode)["standing"]

    engine = _engine(world)
    assert engine.shown_questions(engine.read()) == before == GOOD_QUESTIONS["questions"]
    assert "questions are waiting on the operator at step review" in " ".join(standing).lower()


def test_since_seconds_is_the_age_of_the_last_event_before_any_write_the_command_made(world):
    _cut_off(world)
    last = max(events.parse_time(e["time"]) for e in world.log())
    clock = lambda: last + timedelta(seconds=90)  # noqa: E731
    before = len(world.log())

    out = _resume_standing(world, PROPOSE_CONFIRM_BUILD, "slice", "--confirm", now=clock)

    assert len(world.log()) > before
    assert out["since_seconds"] == 90
    assert "90 seconds" in " ".join(out["standing"])


@pytest.mark.parametrize("mode", [[], ["--confirm"]], ids=["preview", "confirmed"])
def test_a_council_with_two_reports_names_the_two_branches_that_will_be_retried_and_not_the_others(world, mode):
    _cut_off_council(world)

    standing = _resume_standing(world, COUNCIL, "slice", *mode)["standing"]

    (line,) = [ln for ln in standing if ln.startswith("Workers were started for step council")]
    assert "east was cut off, so it will be retried" in line and "west was cut off, so it will be retried" in line
    assert "north" not in line and "south" not in line


def test_the_sentence_about_what_is_to_be_confirmed_counts_a_missing_outcome_apart_from_a_verdict(world):
    _cut_off_after_the_verdict(world)

    preview = _resume_standing(world, PROPOSE_CONFIRM_BUILD, "slice")["standing"]

    (sentence,) = [ln for ln in preview if "to be confirmed" in ln]
    assert sentence.startswith("0 verdicts and 1 outcome are still to be confirmed")
    assert "moving on to step confirm" in " ".join(preview).lower()


def test_the_sentence_about_what_is_to_be_confirmed_counts_a_oneoff_that_will_be_closed(world, tmp_path):
    _open_slice_with_a_oneoff(world, tmp_path)

    preview = _resume_standing(world, PROPOSE_CONFIRM_BUILD, "slice")["standing"]

    (sentence,) = [ln for ln in preview if "to be confirmed" in ln]
    assert sentence.startswith("0 verdicts and 0 outcomes and 1 one-off worker to close are still to be confirmed")


# -- a resumed run goes on from where it stopped, to the end of the ritual ----------------------------------------

BOTH_FILES = pytest.mark.parametrize("doc, worker, ask, ok, other", FILES, ids=["alpha", "beta"])


def _new_session(world):
    """A new session: a stub with no memory of the earlier one, so only the log carries the run's state."""
    world.stub = Stub()
    world.printed = {}


def _resume_in_a_new_session(world, doc, ritual, *args):
    _new_session(world)
    out = _resume_standing(world, doc, ritual, *args)
    _new_session(world)
    return out


def _to_the_ask(world, ok):
    """The first worker reports `ok` and returns; `next` then prints the ask. Returns the ask action."""
    world.put_report(world.next().json, ok)
    assert world.returned().code == 0
    return world.next().json


def _confirm_and_finish(world, worker, ok):
    """From the waiting ask: the operator confirms, the second worker runs once, and the run ends."""
    _answer_confirm(world)
    second = world.next().json
    assert (second["action"], second["step"]) == ("worker", NEXT_WORKER[worker])
    world.put_report(second, ok)
    assert world.returned().code == 0
    end = world.next().json
    assert end["action"] == "end"
    assert [e["step"] for e in world.log("worker-started")].count(NEXT_WORKER[worker]) == 1
    return end


def _worker_events(world, kind, step):
    return [e for e in world.log(kind) if e["step"] == step]


@BOTH_FILES
def test_a_run_waiting_on_the_operator_shows_the_same_ask_after_resume_and_accepts_the_answer(
    world, doc, worker, ask, ok, other
):
    world.use(doc).open(doc["ritual"])
    shown = _to_the_ask(world, ok)
    before = world.log()

    resumed = _resume_in_a_new_session(world, doc, doc["ritual"])
    again = world.next().json

    assert resumed["then"] == "next" and resumed["settlements"] == []
    assert again == shown and again["action"] == "ask" and again["step"] == ask
    assert world.log() == before and len(world.log("ask")) == 1
    _confirm_and_finish(world, worker, ok)


def test_a_questions_ask_waiting_returns_its_questions_unchanged_after_resume_and_accepts_an_answers_reply(
    world, tmp_path
):
    shown = _reach_answers_ask(world)
    before = world.log()

    resumed = _resume_in_a_new_session(world, ANSWERS_REVIEW, "alpha")
    again = world.next().json

    assert resumed["then"] == "next" and resumed["settlements"] == []
    assert again == shown and again["questions"] == GOOD_QUESTIONS["questions"]
    assert world.log() == before
    reply = _reply(tmp_path, GOOD_REPLY)
    assert world.engine("answer", "--kind", "answers", "--file", str(reply)).code == 0
    apply = world.next().json
    assert (apply["action"], apply["step"]) == ("worker", "apply")
    world.put_report(apply)
    assert world.returned().code == 0
    assert world.next().json["action"] == "end"


@BOTH_FILES
def test_an_ask_message_written_before_its_ask_event_is_shown_again_and_the_ask_event_recorded_once(
    world, monkeypatch, doc, worker, ask, ok, other
):
    world.use(doc).open(doc["ritual"])
    world.put_report(world.next().json, ok)
    assert world.returned().code == 0
    real_emit = run_engine.Engine.emit

    def die_on_ask(self, kind, data, state, **kw):
        if kind == "ask":
            raise KeyboardInterrupt("the session died between the message and the ask event")
        return real_emit(self, kind, data, state, **kw)

    with monkeypatch.context() as cut:
        cut.setattr(run_engine.Engine, "emit", die_on_ask)
        with pytest.raises(KeyboardInterrupt):
            world.next()
    message = next(world.run_root().glob("steps/*-" + ask + "/ask.md"))
    assert message.read_text().strip() and world.log("ask") == []
    before = world.log()

    resumed = _resume_in_a_new_session(world, doc, doc["ritual"])
    assert resumed["then"] == "next" and resumed["settlements"] == [] and world.log() == before
    shown = world.next().json

    assert (shown["action"], shown["step"], world.stop_message(shown)) == ("ask", ask, message)
    (recorded,) = world.log("ask")
    assert recorded["data"]["messagesha"] == events.short_hash(message.read_bytes())
    assert world.next().json == shown and len(world.log("ask")) == 1
    _confirm_and_finish(world, worker, ok)


@BOTH_FILES
def test_a_run_cut_off_mid_step_is_previewed_confirmed_retried_and_runs_on_to_the_end_with_one_extra_attempt(
    world, doc, worker, ask, ok, other
):
    world.use(doc).open(doc["ritual"])
    first = world.next().json
    before = world.log()

    preview = _resume_in_a_new_session(world, doc, doc["ritual"])
    assert world.log() == before
    assert (preview["then"], preview["confirmed"]) == ("confirm", False)
    assert preview["settlements"] == [_settled("worker", 1, "interrupted", "report-missing")]
    confirmed = _resume_in_a_new_session(world, doc, doc["ritual"], "--confirm")
    assert (confirmed["then"], confirmed["confirmed"]) == ("next", True)
    assert confirmed["settlements"] == preview["settlements"]
    retry = world.next().json

    assert (retry["action"], retry["step"], retry["attempt"], retry["retry"]) == ("worker", worker, 2, True)
    assert retry["model"] == first["model"]
    world.put_report(retry, ok)
    assert world.returned().code == 0
    assert world.next().json["step"] == ask
    _confirm_and_finish(world, worker, ok)
    assert [e["attempt"] for e in _worker_events(world, "attempt-started", worker)] == [1, 2]
    assert [e["data"]["verdict"] for e in _worker_events(world, "attempt-verdict", worker)] == ["interrupted", "valid"]


@BOTH_FILES
def test_a_run_cut_off_after_a_valid_report_is_confirmed_and_runs_on_to_the_end_with_the_step_run_once(
    world, doc, worker, ask, ok, other
):
    world.use(doc).open(doc["ritual"])
    world.put_report(world.next().json, ok)

    confirmed = _resume_in_a_new_session(world, doc, doc["ritual"], "--confirm")
    shown = world.next().json

    assert confirmed["settlements"] == [_settled("worker", 1, "valid", "report-present", ok)]
    assert (shown["action"], shown["step"]) == ("ask", ask)
    _confirm_and_finish(world, worker, ok)
    assert len(_worker_events(world, "worker-started", worker)) == 1
    assert len(_worker_events(world, "attempt-started", worker)) == 1


@BOTH_FILES
def test_a_run_cut_off_after_its_valid_verdict_and_before_its_outcome_is_confirmed_and_runs_on_with_the_step_run_once(
    world, doc, worker, ask, ok, other
):
    world.use(doc).open(doc["ritual"])
    world.put_report(world.next().json, ok)
    _check(world)
    _worker_finished(world)
    assert world.log("report-outcome") == []

    confirmed = _resume_in_a_new_session(world, doc, doc["ritual"], "--confirm")
    shown = world.next().json

    assert [(s["kind"], s["outcome"]) for s in confirmed["settlements"]] == [("outcome", ok)]
    assert [e["branch"] for e in world.log("report-outcome")] == ["worker", "advisor"]
    assert (shown["action"], shown["step"]) == ("ask", ask)
    _confirm_and_finish(world, worker, ok)
    assert len(_worker_events(world, "worker-started", worker)) == 1
    assert len(_worker_events(world, "attempt-started", worker)) == 1


@BOTH_FILES
def test_with_two_runs_open_resume_stops_and_resume_run_carries_only_that_run_on(
    world, doc, worker, ask, ok, other
):
    elsewhere = next(f[0] for f in FILES if f[0] is not doc)
    chosen = _open_ritual(world, doc["ritual"], "aaaaaa", spec="spec-one")
    left = _open_ritual(world, elsewhere["ritual"], "bbbbbb", spec="spec-two")
    root = _standing_root(world, doc, doc["ritual"])
    _standing_root(world, elsewhere, elsewhere["ritual"])
    world.use(doc).run = chosen
    world.next()
    before = _log_bytes(world)

    world.run = None
    listed = world.engine("resume", steps=False, scripts_dir=root).json
    assert (listed["action"], listed["then"]) == ("choose-run", "stop")
    assert sorted(r["run"] for r in listed["runs"]) == sorted([chosen, left])
    assert _log_bytes(world) == before

    _new_session(world)
    confirmed = world.engine("resume", "--run", chosen, "--confirm", steps=False, scripts_dir=root).json
    assert (confirmed["run"], confirmed["then"]) == (chosen, "next")
    assert confirmed["settlements"] == [_settled("worker", 1, "interrupted", "report-missing")]
    world.run = chosen
    retry = world.next().json
    assert (retry["run"], retry["attempt"]) == (chosen, 2)
    world.put_report(retry, ok)
    assert world.returned().code == 0
    assert world.next().json["step"] == ask
    _confirm_and_finish(world, worker, ok)
    other_run = [e for e in world.log() if e["runid"] == left]
    assert [e["type"].split(".")[-2] for e in other_run] == ["run-opened"]


def _resume_docstring_paragraph() -> str:
    doc = run_engine.__doc__
    start = doc.index("Resume (`resume")
    return doc[start : doc.index("Records over the log.")]


def test_the_module_docstring_names_resume_its_flags_and_output_keys_and_every_settlement_kind_as_the_code_has_them():
    doc = run_engine.__doc__
    resume = run_engine._parser()._subparsers._group_actions[0].choices["resume"]
    flags = {f for a in resume._actions for f in a.option_strings if f.startswith("--") and f != "--help"}
    usage = next(ln for ln in doc.splitlines() if ln.strip().startswith("run_engine.py resume"))
    named = set(re.findall(r"--[a-z-]+", usage))
    assert named <= flags and {"--run", "--confirm"} <= named
    for flag in flags:
        assert flag in doc
    keys = list(run_engine.resume_output("none", confirmed=False, then="stop", message="x"))
    keys_sentence = _resume_docstring_paragraph().split("`resume_output`:", 1)[1].split("`none` and", 1)[0]
    for key in keys:
        assert key in keys_sentence, key
    tree = ast.parse(Path(run_engine.__file__).read_text())
    kinds = {
        kw.value.value
        for call in ast.walk(tree)
        if isinstance(call, ast.Call) and getattr(call.func, "id", None) == "_settlement"
        for kw in call.keywords
        if kw.arg == "kind"
    } | {inspect.signature(run_engine._settlement).parameters["kind"].default}
    assert kinds == {"verdict", "outcome", "oneoff"}
    for kind in kinds:
        assert f"`{kind}`" in _resume_docstring_paragraph(), kind


@pytest.mark.parametrize(
    "argv,shown",
    [
        (["--help"], "{next,returned,answer,words,decide,oneoff,resume}"),
        (["-h"], "{next,returned,answer,words,decide,oneoff,resume}"),
        (["resume", "--help"], "--confirm"),
        (["next", "-h"], "--steps"),
        (["returned", "--help"], "--worker-id"),
    ],
)
def test_help_at_the_top_level_and_per_subcommand_prints_it_and_exits_zero(capsys, argv, shown):
    code = run_engine.main(argv)

    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert captured.out.startswith("usage: run_engine.py") and shown in captured.out
    assert captured.err == ""


@pytest.mark.parametrize("argv", [[], ["frobnicate"], ["resume", "--bogus"], ["next", "--steps"]])
def test_arguments_the_parser_rejects_are_still_refused_usage_not_treated_as_help(capsys, argv):
    code = run_engine.main(argv)

    captured = capsys.readouterr()
    assert code == 2
    assert "reason-code: usage" in captured.err


GAUNTLET_STEPS = Path(__file__).parent.parent / "plugins" / "craft" / "skills" / "gauntlet" / "steps.json"
GAUNTLET_CHAIN = ["facts", "premise", "builder", "breaker", "attacker", "advocate", "consistency", "divergence",
                  "collect"]


@pytest.mark.parametrize("failed, after", list(zip(GAUNTLET_CHAIN, GAUNTLET_CHAIN[1:])), ids=GAUNTLET_CHAIN[:-1])
def test_a_shipped_gauntlet_reviewer_whose_retries_end_hands_the_run_to_the_next_step_instead_of_parking(failed, after):
    sf = load(json.loads(GAUNTLET_STEPS.read_text()))
    hist = Hist().opened().entered(failed, 1, "worker").started(failed, 1, 1, role=sf["steps"][failed]["agent"])
    hist.verdict(failed, 1, 1, "failed", "report-missing").retried(failed, 1, 2)
    hist.verdict(failed, 1, 2, "failed", "report-missing")

    action = run_engine.next_action(hist.evs, sf)

    assert action["action"] != "park" and action["step"] == after


# -- the stop advisor ---------------------------------------------------------

ADVISOR = {
    "agent": "stop-advisor",
    "procedure": ["skills/_shared/advisor.md"],
    "tools": ["Read", "Grep", "Glob", "Bash", "Write"],
}
ADVISED = {
    "steps": [
        {
            "name": "stop",
            "kind": "ask",
            "advisor": ADVISOR,
            "outcomes": {"approve": "finish", "reply": "work", "stop": "finish"},
        },
        {"name": "work", "kind": "script", "script": "worker.py", "outcomes": {"done": "stop"}},
        {"name": "finish", "kind": "end"},
    ],
}
CALL = {"call": "accept C1", "rested_on": "the plan's own test contract", "odds": 0.8, "cost": "time-only",
        "decided": True}
ESCALATION = {
    "proposal": "keep the export's old file names",
    "reasons": [
        {
            "claim": "scripts outside the team read the export folder by name",
            "rests_on": "lesson/export-folder-readers",
        },
        {"claim": "a rename cannot be taken back once those scripts break", "rests_on": "the slice's own criteria"},
    ],
    "alternatives": [{"option": "rename them now", "cost": "every outside script that reads the folder breaks"}],
    "needs": "judgment",
    "why_not_self": "No record says which names outside users depend on.",
    "reply_mode": "one-reply",
    "records": ["lesson/export-folder-readers"],
    "unsure": "Whether anyone still reads the folder by name.",
    "findings": [],
    "calls": [{**CALL, "call": "keep or rename the files", "cost": "costly-untestable", "decided": False}],
}


def _advised(world, doc=ADVISED):
    world.advisor_escalates = False
    world.use(doc).open()
    world.stub.scripts["worker.py"] = [{"outcome": "done"}]
    return world.next().json


def _advise(world, action, outcome, files, put=True):
    folder = Path(action["inputs"]["attempt_dir"])
    for name, doc in files.items():
        (folder / name).write_text(json.dumps(doc))
    if put:
        world.put_report(action, outcome=outcome)
    else:
        report = {"outcome": outcome, "summary": "Did it.", "decision": None, "files": [], "evidence": []}
        Path(action["inputs"]["report_file"]).write_text(json.dumps(report))
    return world.returned(branch="advisor", attempt=action["attempt"])


def _decided(kind, text, calls=(CALL,)):
    return {"answer.json": {"kind": kind, "text": text, "calls": list(calls)}}


def _words(world, text):
    path = world.tmp_path / "words.txt"
    path.write_text(text)
    return world.engine("words", "--file", str(path))


def test_an_advised_stop_is_rendered_then_handed_to_the_advisor_before_the_operator(world):
    action = _advised(world)

    assert action["action"] == "worker" and action["step"] == "stop" and action["branch"] == "advisor"
    assert action["agent"] == "stop-advisor" and action["model"] == "fable"
    assert world.stub.dispatch_calls == [("stop-advisor", "ordinary", "fable")]
    inputs = json.loads(Path(action["inputs"]["advisor_inputs"]).read_text())
    (ask,) = world.log("ask")
    assert Path(inputs["message_file"]).read_bytes() and inputs["message_file"].endswith(ask["data"]["messagepath"])
    assert inputs["mode"] == "decide" and inputs["answer_kinds"] == ["approve", "reply"]
    assert inputs["words"] == []


def _with_advisor(advisor):
    doc = copy.deepcopy(ADVISED)
    if advisor is None:
        del doc["steps"][0]["advisor"]
    else:
        doc["steps"][0]["advisor"] = advisor
    return doc


@pytest.mark.parametrize(
    "advisor, stop_kind, model, effort, says",
    [
        (
            {"kind": "routing", "says": "The advisor is choosing which repository to build in."},
            "routing", "sonnet", "low", "The advisor is choosing which repository to build in.",
        ),
        ({**ADVISOR, "kind": "direction"}, "direction", "fable", "high",
         "The advisor is weighing the stop stop before it reaches you."),
        (None, "judgment", "fable", "high", "The advisor is weighing the stop stop before it reaches you."),
    ],
    ids=["routing", "direction", "undeclared"],
)
def test_the_stops_kind_sets_the_advisors_model_effort_and_what_the_session_says(
    world, advisor, stop_kind, model, effort, says
):
    action = _advised(world, _with_advisor(advisor))

    assert action["action"] == "worker" and action["branch"] == "advisor" and action["agent"] == "stop-advisor"
    assert (action["model"], action["effort"], action["says"]) == (model, effort, says)
    assert world.stub.dispatch_calls == [("stop-advisor", "ordinary", model)]
    assert action["dispatch"]["arguments"]["effort"] == effort
    assert world.log("worker-started")[-1]["data"]["model"] == model
    assert json.loads(Path(action["inputs"]["advisor_inputs"]).read_text())["stop_kind"] == stop_kind


@pytest.mark.parametrize("kind, then", [("approve", "end"), ("reply", "worker.py")])
def test_a_stop_the_advisor_decides_takes_its_answer_without_the_operator(world, kind, then):
    action = _advised(world)

    r = _advise(world, action, "decided", _decided(kind, "C1 accept: the test contract covers it"))
    after = world.next().json

    assert r.json["verdict"] == "valid", r.out
    (answer,) = world.log("operator-answer")
    assert answer["data"]["akind"] == kind and answer["data"]["outcome"] == kind
    assert answer["data"]["answeredby"] == "advisor"
    assert answer["data"]["answersha"] == events.short_hash(b"C1 accept: the test contract covers it")
    if then == "end":
        assert after["action"] == "end"
    else:
        assert [name for name, _ in world.stub.script_calls] == ["worker.py"]
        assert after["action"] == "worker" and after["branch"] == "advisor" and after["step"] == "stop"


@pytest.mark.parametrize(
    "records, shown",
    [([], "none found"), (["decision/keep-export-names"], "decision/keep-export-names")],
)
def test_an_escalation_shows_the_operator_its_proposal_and_each_reason_with_what_it_rests_on(world, records, shown):
    action = _advised(world)

    _advise(world, action, "escalated", {"escalation.json": {**ESCALATION, "records": records}})
    ask = world.next().json

    assert ask["action"] == "ask" and ask["answer_with"] == "words" and ask["advisor"] == "escalated"
    text = Path(ask["message_file"]).read_text()
    stop = (world.run_root() / world.log("ask")[0]["data"]["messagepath"]).read_text()
    assert "I think we should keep the export's old file names, because:" in text
    first, second = (text.index(r["claim"]) for r in ESCALATION["reasons"])
    assert first < second
    assert "lesson/export-folder-readers" in text[first:second]
    assert "the slice's own criteria" in text[second:]
    for part in ("rename them now", "every outside script that reads the folder breaks", ESCALATION["why_not_self"],
                 ESCALATION["unsure"], shown):
        assert part in text
    assert text.index("I think we should") < text.index(stop.strip().splitlines()[0])
    assert world.log("operator-answer") == []


def test_an_escalation_at_a_review_shows_every_finding_grouped_by_what_the_advisor_did(world):
    findings = [
        {"finding": "C1 no test for the empty export", "did": "fixed", "why": "a test is cheap"},
        {"finding": "C2 hostile file names", "did": "dropped", "why": "internal tool, trusted input"},
        {"finding": "C3 slow on big folders", "did": "accepted", "why": "folders stay small"},
        {"finding": "C4 no progress output", "did": "fixed", "why": "one line of code"},
    ]
    action = _advised(world)

    _advise(world, action, "escalated", {"escalation.json": {**ESCALATION, "findings": findings}})
    text = Path(world.next().json["message_file"]).read_text()

    fixed, accepted, dropped = (text.index(f"### {h}") for h in ("Fixed", "Accepted", "Dropped"))
    assert fixed < text.index("C1 no test") < text.index("C4 no progress") < accepted
    assert accepted < text.index("C3 slow on big folders") < dropped < text.index("C2 hostile file names")
    assert "internal tool, trusted input" in text[dropped:]
def test_a_follow_up_that_opens_up_a_reason_shows_the_explanation_then_the_question(world):
    action = _advised(world)
    _advise(world, action, "escalated", {"escalation.json": ESCALATION})
    world.next()
    _words(world, "why do you think outside scripts read it?")
    again = world.next().json

    _advise(world, again, "followup", {"followup.json": {
        "explanation": "lesson/export-folder-readers records two outside scripts that read the folder by name.",
        "question": "Does that still hold, or should the names change?"}})
    text = Path(world.next().json["message_file"]).read_text()

    assert text.index("records two outside scripts") < text.index("Does that still hold")


def test_the_operators_own_words_go_back_to_the_advisor_which_writes_the_answer_the_stop_takes(world):
    action = _advised(world)
    _advise(world, action, "escalated", {"escalation.json": ESCALATION})
    world.next()

    r = _words(world, "keep the names, and the rest looks fine")
    again = world.next().json

    assert r.code == 0, r.err
    assert again["action"] == "worker" and again["branch"] == "advisor" and again["attempt"] == 2
    inputs = json.loads(Path(again["inputs"]["advisor_inputs"]).read_text())
    assert inputs["mode"] == "translate"
    assert [Path(p).read_text() for p in inputs["words"]] == ["keep the names, and the rest looks fine"]
    _advise(world, again, "decided", _decided("reply", "C1 accept: keep the names", calls=()))
    world.next()
    (answer,) = world.log("operator-answer")
    assert answer["data"]["answeredby"] == "operator" and answer["data"]["akind"] == "reply"
    assert (world.run_root() / answer["data"]["answerpath"]).read_text() == "C1 accept: keep the names"
    assert (world.run_root() / answer["data"]["wordspath"]).read_text() == "keep the names, and the rest looks fine"
def test_an_advisor_whose_retries_end_hands_the_stop_to_the_operator_to_answer_by_kind(world):
    action = _advised(world)
    for _ in range(2):
        r = world.returned(branch="advisor", attempt=action["attempt"])
        assert r.json["verdict"] == "failed" and "blocked" not in r.json
        action = world.next().json
        if action["action"] != "worker":
            break

    assert action["action"] == "ask" and action["answer_with"] == "kinds" and action["advisor"] == "failed"
    assert "could not settle" in Path(action["message_file"]).read_text()
    words = world.tmp_path / "w.txt"
    words.write_text("approve")
    assert world.engine("answer", "--kind", "approve", "--file", str(words)).code == 0
    assert world.next().json["action"] == "end"


def test_the_advisor_answers_one_stop_at_most_twice_before_the_operator_is_asked_and_their_answer_resets_it(world):
    action = _advised(world)
    for _ in range(2):
        assert action["action"] == "worker" and action["branch"] == "advisor"
        _advise(world, action, "decided", _decided("reply", "C1 accept: fine"))
        action = world.next().json

    assert action["action"] == "ask" and action["advisor"] == "capped" and action["answer_with"] == "words"
    assert len(world.stub.dispatch_calls) == 2
    _words(world, "go on with it")
    translate = world.next().json
    assert translate["action"] == "worker" and translate["branch"] == "advisor"
    assert json.loads(Path(translate["inputs"]["advisor_inputs"]).read_text())["mode"] == "translate"
    _advise(world, translate, "decided", _decided("reply", "C1 accept: go on", calls=()))
    fourth = world.next().json
    assert fourth["action"] == "worker" and fourth["branch"] == "advisor"
    inputs = json.loads(Path(fourth["inputs"]["advisor_inputs"]).read_text())
    assert inputs["mode"] == "decide"


@pytest.mark.parametrize(
    "files",
    [
        _decided("stop", ""),
        _decided("council", ""),
        _decided("reply", "C1 accept", calls=[{**CALL, "cost": "costly-untestable"}]),
        {"escalation.json": {**ESCALATION, "calls": [CALL]}},
        _decided("reply", "C1 accept", calls=[{**CALL, "cost": "cheap"}]),
        _decided("reply", "C1 accept", calls=[{**CALL, "odds": 1.5}]),
        {"escalation.json": {**ESCALATION, "reasons": []}},
        {"escalation.json": {**ESCALATION, "reasons": [{"claim": "it is safer", "rests_on": ""}]}},
        {"escalation.json": {**ESCALATION, "alternatives": [{"option": "rename them now"}]}},
        {"escalation.json": {**ESCALATION, "findings": [{"finding": "C1", "did": "ignored", "why": "no"}]}},
    ],
    ids=["stops-the-run", "kind-the-stop-does-not-take", "decides-an-untestable-call", "escalates-nothing",
         "unknown-cost", "odds-out-of-range", "no-reason", "a-reason-resting-on-nothing",
         "an-alternative-without-its-cost", "a-finding-with-no-known-disposition"],
)
def test_an_advisor_file_that_breaks_the_rules_fails_its_check_and_the_advisor_runs_again(world, files):
    action = _advised(world)
    outcome = "escalated" if "escalation.json" in files else "decided"

    r = _advise(world, action, outcome, files, put=False)
    again = world.next().json

    assert r.json["verdict"] == "failed", r.out
    assert world.log("operator-answer") == []
    assert again["action"] == "worker" and again["branch"] == "advisor" and again["attempt"] == 2
    assert again["inputs"]["previous_failure"]["detail"]


@pytest.mark.parametrize(
    "raise_, held",
    [
        (None, None),
        ({"tier": "sensitive", "reason": "it emails real users"}, ("sensitive", "it emails real users")),
        ({"tier": "normal", "reason": "a second caller"}, ("normal", "a second caller")),
    ],
    ids=["no-raise", "raised-to-sensitive", "raised-to-normal"],
)
def test_an_advisor_answer_that_raises_the_tier_raises_the_runs_tier(world, raise_, held):
    action = _advised(world)
    files = _decided("reply", "C1 accept: fine")
    if raise_:
        files["answer.json"]["tier"] = raise_

    assert _advise(world, action, "decided", files).json["verdict"] == "valid"
    world.next()

    now = tier.current(world.run_root())
    assert (now and (now["tier"], now["reason"])) == (held or None)


def test_an_advisor_escalation_that_raises_the_tier_raises_it_before_the_operator_answers(world):
    action = _advised(world)
    doc = {**ESCALATION, "tier": {"tier": "sensitive", "reason": "it pays out money"}}

    assert _advise(world, action, "escalated", {"escalation.json": doc}).json["verdict"] == "valid"
    world.next()

    assert tier.current(world.run_root())["reason"] == "it pays out money"


@pytest.mark.parametrize(
    "bad", [{"tier": "urgent", "reason": "x"}, {"tier": "sensitive", "reason": ""}, {"tier": "sensitive"}, "sensitive"]
)
def test_an_advisor_tier_raise_that_is_not_a_tier_and_a_reason_fails_the_attempt(world, bad):
    action = _advised(world)
    files = _decided("reply", "C1 accept: fine")
    files["answer.json"]["tier"] = bad

    r = _advise(world, action, "decided", files, put=False)

    assert r.json["verdict"] == "failed", r.out
    assert tier.current(world.run_root()) is None


def test_every_call_is_one_line_of_the_runs_call_log_and_the_end_shows_the_log(world):
    action = _advised(world)
    second = {**CALL, "call": "approve the plan", "rested_on": "no open Critical", "odds": 0.9}
    _advise(world, action, "decided", _decided("reply", "C1 accept: fine"))
    action = world.next().json
    _advise(world, action, "decided", _decided("reply", "C2 fix: add the test", calls=[second]))
    assert world.next().json["advisor"] == "capped"
    lines = (world.run_root() / "advisor-calls.jsonl").read_text().splitlines()
    approve = world.tmp_path / "approve.txt"
    approve.write_text("")
    assert world.engine("answer", "--kind", "approve", "--file", str(approve)).code == 0

    end = world.next().json

    assert end["action"] == "end"
    logged = [json.loads(line) for line in lines]
    assert [(c["stop"], c["call"], c["decided"]) for c in logged] == [
        ("stop", "accept C1", True), ("stop", "approve the plan", True)]
    assert logged[1]["rested_on"] == "no open Critical" and logged[1]["odds"] == 0.9
    assert logged[1]["cost"] == "time-only"
    assert len(end["calls"]) == 2 and "approve the plan" in end["calls"][1]
    assert "no open Critical" in end["calls"][1] and "0.9" in end["calls"][1]
def test_an_ask_step_that_declares_no_advisor_is_still_handed_to_the_stop_advisor_with_the_shared_procedure(world):
    world.advisor_escalates = False
    world.use(ASK_ONLY).open()

    action = world.next().json

    assert action["action"] == "worker" and action["branch"] == "advisor" and action["agent"] == "stop-advisor"
    assert [Path(p).relative_to(PLUGIN_ROOT).as_posix() for p in action["procedure"]] == ["skills/_shared/advisor.md"]
def test_a_stop_entered_before_every_stop_had_an_advisor_waits_on_the_operator_as_before(world, monkeypatch):
    world.use(ASK_ONLY).open()
    with monkeypatch.context() as older:
        older.setattr(run_engine.steps, "advisor_of", lambda step: None)
        world.next()

    waiting = world.next().json

    assert waiting["action"] == "ask" and "advisor" not in waiting
    assert world.stub.dispatch_calls == []
