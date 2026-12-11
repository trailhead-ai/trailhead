"""plan_view.py: the plan state the stop render and the recommender brief both read, and the fingerprint that ties a
recommendation to the exact state it weighed. Each test seeds a parent and its tasks through the in-process
LoreRunner, reads them with the real reader and compares fingerprints."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from _lore_runner import LoreRunner
from test_spec_parts import seed_task

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import plan_view  # noqa: E402
from slice_render import RenderError  # noqa: E402

PARENT = "plan-the-notes"
PLAN = ("\n## Plan\n\n**Goal:** save notes.\n\n**Calls made alone:**\n"
        "- D1. Where does sync live? | choice: in the client | reasoning: it keeps the server stateless\n\n"
        "**Parked questions:**\n- Q1. Which store holds notes? | option: sqlite | cost: one file | option: postgres | "
        "cost: a server | recommendation: sqlite\n\n"
        "## Council Review\n\n*Reviewed at:* 2026-12-07T20:10:29Z\n\n*Critical:*\n"
        "- C1. The endpoint has no admin guard (raised by: Security)\n\n*Important:* none\n\n*Minor:* none\n")
BODY = "**Value claim:** you can keep notes.\n" + PLAN
CONTRACT = ("**Delivers:** a note can be saved.\n\n**Test contract:**\n\n- saving twice keeps one note\n"
            "- empty is refused\n\n**Files:** a.py\n")


@pytest.fixture
def lore(tmp_path):
    return LoreRunner(tmp_path / "lore")


def seed_plan(lore, body=BODY):
    seed_task(lore, "Plan the notes", body, "open", "notes-spec")
    kids = {}
    for title in ("First task", "Second task"):
        done = lore(["record", "create", "--kind", "task", "--title", title, "--status", "ready", "--parent", PARENT,
                     *(["--depends-on", kids["First task"]] if kids else [])], CONTRACT)
        assert done.returncode == 0, done.stderr
        kids[title] = done.stdout.splitlines()[0].removeprefix("task/")
    return kids


def body_of(lore, name):
    import json
    return json.loads(lore(["record", "show", "--json", f"task/{name}"]).stdout)["body"]


def rewrite(lore, name, old, new):
    body = body_of(lore, name)
    assert old in body
    assert lore(["record", "update", f"task/{name}"], body.replace(old, new)).returncode == 0


def fingerprint(lore):
    return plan_view.fingerprint(plan_view.read_plan(lore, PARENT))


def test_the_view_holds_the_parent_tasks_with_their_contract_files_and_dependencies_calls_questions_and_criticals(lore):
    kids = seed_plan(lore)

    view = plan_view.read_plan(lore, PARENT)

    assert (view["parent"], view["title"], view["pending"], view["narrowing"]) == (
        PARENT, "Plan the notes", False, None)
    first, second = view["tasks"]
    assert (first["title"], first["delivers"], first["files"], first["depends_on"]) == (
        "First task", "a note can be saved.", "a.py", [])
    assert "- saving twice keeps one note" in first["test_contract"] and "- empty is refused" in first["test_contract"]
    assert second["depends_on"] == [kids["First task"]]
    assert [c["id"] for c in view["calls"]] == ["D1"]
    assert [(q["id"], q["answer"]) for q in view["questions"]] == [("Q1", None)]
    assert [(c["id"], c["disposition"]) for c in view["criticals"]] == [("C1", None)]


def disposition(lore, kids):
    rewrite(lore, PARENT, "(raised by: Security)", "(raised by: Security) — *Disposition:* `accepted-as-risk: vpn`")


def answer(lore, kids):
    rewrite(lore, PARENT, "**Parked questions:**",
            "**Answers:**\n- Q1. sqlite, for the backups\n\n**Parked questions:**")


def add_call(lore, kids):
    rewrite(lore, PARENT, "\n\n**Parked questions:**",
            "\n- D2. Who owns sync? | choice: the client | reasoning: simpler\n\n**Parked questions:**")


def change_contract(lore, kids):
    rewrite(lore, kids["First task"], "- empty is refused", "- empty is refused\n- a long note is cut")


def change_files(lore, kids):
    rewrite(lore, kids["First task"], "**Files:** a.py", "**Files:** a.py, b.py")


def give_back(lore, kids):
    rewrite(
        lore,
        PARENT,
        "\n\n## Council Review",
        "\n\n**Given back:**\n- F2. it waits on a vendor\n\n## Council Review",
    )


def change_dependency(lore, kids):
    assert lore(["record", "update", f"task/{kids['Second task']}", "--unset-depends-on", kids["First task"]],
                body_of(lore, kids["Second task"])).returncode == 0


@pytest.mark.parametrize("change", [disposition, answer, add_call, change_contract, change_files, change_dependency,
                                    give_back],
                         ids=lambda f: f.__name__)
def test_the_fingerprint_differs_when_the_plan_state_it_covers_changes(change, lore):
    kids = seed_plan(lore)
    before = fingerprint(lore)

    change(lore, kids)

    assert fingerprint(lore) != before


def test_a_view_that_gave_nothing_back_fingerprints_the_same_with_or_without_the_given_back_key(lore):
    seed_plan(lore)
    view = plan_view.read_plan(lore, PARENT)

    without = {k: v for k, v in view.items() if k != "given_back"}

    assert view["given_back"] == [] and plan_view.fingerprint(without) == plan_view.fingerprint(view)


def test_the_fingerprint_is_equal_for_two_reads_of_the_same_state(lore):
    seed_plan(lore)

    assert fingerprint(lore) == fingerprint(lore)


def test_the_fingerprint_ignores_the_render_only_notice_revision_pass_and_survey_flags(lore):
    seed_plan(lore)
    view = plan_view.read_plan(lore, PARENT)

    decorated = {**view, "notice": ["Your reply was not applied."], "revision_pass": True, "survey_ran_no_search": True}

    assert plan_view.fingerprint(decorated) == plan_view.fingerprint(view)


def test_a_parent_with_no_plan_section_cannot_be_read(lore):
    seed_plan(lore, body="**Value claim:** you can keep notes.\n")

    with pytest.raises(RenderError, match="the parent holds no plan section"):
        plan_view.read_plan(lore, PARENT)
