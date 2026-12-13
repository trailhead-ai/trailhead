"""spec_adapt.py: reads the spec amends an in-flight slice parent has not yet adapted to.

Every test drives the script's `main` (or its library functions) with an in-process `LoreRunner` over a real
vault, and amends the spec through the real `lore record amend`. No command here writes a record: the tests that
say so compare each record's revision and sidecar before and after.
"""

from __future__ import annotations

import dataclasses
import json
import subprocess
import sys
from pathlib import Path

import pytest

from _amend_answers import same_meaning_flags
from _lore_runner import LoreRunner
from test_spec_parts import code_of, revisions, seed_spec, seed_task, spec_body

_SCRIPTS = Path(__file__).resolve().parents[1] / "plugins" / "craft" / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import spec_adapt as sa  # noqa: E402
from gate_plumbing import Refusal  # noqa: E402

CRITERIA = {
    "AC1": "First thing works. *Verified by: automated assertion.*",
    "AC2": "Second thing works. *Verified by: manual check.*",
    "AC3": "Third thing works. *Verified by: automated assertion.*",
}


@pytest.fixture
def lore(tmp_path):
    return LoreRunner(tmp_path / "lore")


def amend(lore, criteria, by="operator", reason="change the spec"):
    """Amend `spec/the-spec` to hold exactly `criteria`, through the real `lore record amend`."""
    shown = json.loads(lore(["record", "show", "--json", "spec/the-spec"]).stdout)
    body = spec_body(criteria)
    done = lore(
        ["record", "amend", "spec/the-spec", "--reason", reason, "--initiated-by", by, "--base", shown["revision"],
         *same_meaning_flags(shown["body"], body)],
        body,
    )
    assert done.returncode == 0, done.stderr


def seed(lore, criteria=None, parent_labels=("craft/slice-parent=",)):
    """A ready spec and an open slice parent linked to it; returns the parent's bare name."""
    seed_spec(lore, "the-spec", spec_body(criteria or CRITERIA))
    seed_task(lore, "the slice", "**Covers:** AC1\n", "in-progress", "spec/the-spec", labels=parent_labels)
    return "the-slice"


def read(lore, capsys, entries, parent="the-slice", spec="the-spec", extra=()):
    rc = sa.main(["read", "--spec", spec, "--parent", parent, "--entries", entries, *extra], runner=lore)
    captured = capsys.readouterr()
    return rc, captured.out, captured.err


def facts(lore, capsys, entries, **kw):
    rc, out, err = read(lore, capsys, entries, **kw)
    assert rc == 0, err
    return json.loads(out)


def by_number(doc):
    return {e["number"]: e for e in doc["entries"]}


def test_a_removed_criterion_is_listed_with_its_old_words(lore, capsys):
    seed(lore)
    amend(lore, {k: v for k, v in CRITERIA.items() if k != "AC3"})
    entry = by_number(facts(lore, capsys, "1"))[1]
    assert (entry["initiated-by"], entry["removed"], entry["reworded"], entry["added"]) == ("operator", ["AC3"], [], [])
    assert entry["removed-words"] == {"AC3": "Third thing works."}


def test_a_reworded_criterion_is_listed_with_before_and_after_words(lore, capsys):
    seed(lore)
    amend(lore, {**CRITERIA, "AC2": "Second thing works faster. *Verified by: manual check.*"}, by="agent")
    entry = by_number(facts(lore, capsys, "1"))[1]
    assert entry["initiated-by"] == "agent"
    assert (entry["removed"], entry["added"]) == ([], [])
    assert entry["reworded"] == [
        {"id": "AC2", "before": "Second thing works.", "after": "Second thing works faster."}
    ]


def test_a_split_lists_the_source_as_removed_and_the_new_numbers_as_added(lore, capsys):
    seed(lore)
    split = {k: v for k, v in CRITERIA.items() if k != "AC2"}
    split["AC4"] = "Second thing opens. *Verified by: manual check.*"
    split["AC5"] = "Second thing closes. *Verified by: manual check.*"
    amend(lore, split)
    entry = by_number(facts(lore, capsys, "1"))[1]
    assert (entry["removed"], entry["added"], entry["reworded"]) == (["AC2"], ["AC4", "AC5"], [])
    assert entry["removed-words"] == {"AC2": "Second thing works."}


def test_a_merge_lists_the_absorbed_criterion_as_removed_and_the_survivor_as_reworded(lore, capsys):
    seed(lore)
    merged = {"AC1": "First and third things work. *Verified by: automated assertion.*", "AC2": CRITERIA["AC2"]}
    amend(lore, merged)
    entry = by_number(facts(lore, capsys, "1"))[1]
    assert entry["removed"] == ["AC3"]
    assert entry["reworded"] == [
        {"id": "AC1", "before": "First thing works.", "after": "First and third things work."}
    ]
    assert entry["added"] == []


def test_a_move_that_changes_no_id_and_no_words_reports_empty_facts(lore, capsys):
    seed(lore)
    amend(lore, {"AC3": CRITERIA["AC3"], "AC1": CRITERIA["AC1"], "AC2": CRITERIA["AC2"]})
    entry = by_number(facts(lore, capsys, "1"))[1]
    assert (entry["removed"], entry["reworded"], entry["added"]) == ([], [], [])


def test_a_verification_change_alone_is_a_reword_that_keeps_the_trailer(lore, capsys):
    seed(lore)
    amend(lore, {**CRITERIA, "AC1": "First thing works. *Verified by: manual check.*"})
    entry = by_number(facts(lore, capsys, "1"))[1]
    assert entry["reworded"] == [
        {
            "id": "AC1",
            "before": "First thing works. *Verified by: automated assertion.*",
            "after": "First thing works. *Verified by: manual check.*",
        }
    ]


def test_only_the_named_entries_are_facts_and_the_other_is_listed_by_number_alone(lore, capsys):
    seed(lore)
    amend(lore, {**CRITERIA, "AC1": "First thing changed. *Verified by: automated assertion.*"})
    amend(lore, {
        **CRITERIA,
        "AC1": "First thing changed. *Verified by: automated assertion.*",
        "AC3": "Third differs. *Verified by: manual check.*",
    })
    amend(lore, {"AC1": "First thing changed. *Verified by: automated assertion.*", "AC2": CRITERIA["AC2"]})
    doc = facts(lore, capsys, "3")
    assert [e["number"] for e in doc["entries"]] == [3]
    assert doc["not-adapted"] == [1, 2]
    assert "changed" not in json.dumps(doc["not-adapted"])
    assert "First thing changed" not in json.dumps(doc["entries"])


def test_an_empty_entry_list_returns_no_facts_and_lists_every_unadapted_entry(lore, capsys):
    seed(lore)
    amend(lore, {**CRITERIA, "AC1": "One. *Verified by: manual check.*"})
    amend(lore, {**CRITERIA, "AC1": "Two. *Verified by: manual check.*"})
    doc = facts(lore, capsys, "")
    assert (doc["entries"], doc["not-adapted"]) == ([], [1, 2])


def test_many_entries_given_out_of_order_are_read_in_number_order_and_a_repeat_counts_once(lore, capsys):
    seed(lore)
    for text in ("One", "Two", "Three"):
        amend(lore, {**CRITERIA, "AC1": f"{text}. *Verified by: manual check.*"})
    doc = facts(lore, capsys, "3,1,3,2")
    assert [e["number"] for e in doc["entries"]] == [1, 2, 3]
    assert doc["not-adapted"] == []


def test_no_amend_since_the_baseline_gives_an_empty_result(lore, capsys):
    seed(lore)
    doc = facts(lore, capsys, "")
    assert (doc["entries"], doc["not-adapted"]) == ([], [])


def test_an_entry_older_than_the_parents_baseline_is_left_out_of_the_not_adapted_list(lore, capsys):
    seed(lore)
    amend(lore, {**CRITERIA, "AC1": "Old. *Verified by: manual check.*"})
    amend(lore, {**CRITERIA, "AC1": "New. *Verified by: manual check.*"})
    real = lore.__call__

    def aged(argv, stdin=None):
        done = real(argv, stdin)
        if argv[:3] == ["record", "show", "--json"] and argv[-1] == "spec/the-spec":
            doc = json.loads(done.stdout)
            doc["sidecar"]["change-history"][0]["at"] = "2000-01-01T00:00:00Z"
            return subprocess.CompletedProcess(done.args, 0, json.dumps(doc), "")
        return done

    rc = sa.main(["read", "--spec", "the-spec", "--parent", "the-slice", "--entries", ""], runner=aged)
    assert (rc, json.loads(capsys.readouterr().out)["not-adapted"]) == (0, [2])


def test_an_entry_made_in_the_parents_creation_second_is_listed_as_not_adapted(lore, capsys):
    seed(lore)
    amend(lore, {**CRITERIA, "AC1": "One. *Verified by: manual check.*"})
    created = json.loads(lore(["record", "show", "--json", "task/the-slice"]).stdout)["sidecar"]["created-at"]
    real = lore.__call__

    def tied(argv, stdin=None):
        done = real(argv, stdin)
        if argv[:3] == ["record", "show", "--json"] and argv[-1] == "spec/the-spec":
            doc = json.loads(done.stdout)
            doc["sidecar"]["change-history"][0]["at"] = created
            return subprocess.CompletedProcess(done.args, 0, json.dumps(doc), "")
        return done

    rc = sa.main(["read", "--spec", "the-spec", "--parent", "the-slice", "--entries", ""], runner=tied)
    assert (rc, json.loads(capsys.readouterr().out)["not-adapted"]) == (0, [1])


def test_a_reword_on_a_continuation_line_of_the_last_entry_is_read_from_the_bodies(lore, capsys):
    seed_spec(lore, "the-spec", spec_body({
        **CRITERIA,
        "AC2": "Second thing works,\n  and stays up. *Verified by: manual check.*",
    }))
    seed_task(lore, "the slice", "x\n", "in-progress", "spec/the-spec")
    amend(lore, {**CRITERIA, "AC2": "Second thing works,\n  and stays down. *Verified by: manual check.*"})
    entry = by_number(facts(lore, capsys, "1"))[1]
    assert entry["reworded"] == [
        {"id": "AC2", "before": "Second thing works, and stays up.", "after": "Second thing works, and stays down."}
    ]


def test_an_entry_already_in_the_parents_adapted_set_is_refused_and_returns_no_facts(lore, capsys):
    seed(lore, parent_labels=("craft/slice-parent=", "craft/adapted-entries=1"))
    amend(lore, {**CRITERIA, "AC1": "One. *Verified by: manual check.*"})
    rc, out, err = read(lore, capsys, "1")
    assert (rc, out, code_of(err)) == (1, "", "already-adapted")


def test_an_adapted_entry_is_left_out_of_the_not_adapted_list(lore, capsys):
    seed(lore, parent_labels=("craft/slice-parent=", "craft/adapted-entries=1"))
    amend(lore, {**CRITERIA, "AC1": "One. *Verified by: manual check.*"})
    amend(lore, {**CRITERIA, "AC1": "Two. *Verified by: manual check.*"})
    assert facts(lore, capsys, "")["not-adapted"] == [2]


def test_an_entry_the_history_does_not_hold_is_refused_entry_not_found(lore, capsys):
    seed(lore)
    amend(lore, {**CRITERIA, "AC1": "One. *Verified by: manual check.*"})
    rc, out, err = read(lore, capsys, "1,2")
    assert (rc, out, code_of(err)) == (1, "", "entry-not-found")
    assert "2" in err


@pytest.mark.parametrize(
    "entries", ["0", "-1", "x", "1.5", "1,,2", "01"],
    ids=["zero", "negative", "word", "float", "empty-part", "leading-zero"],
)
def test_an_entry_that_is_not_a_positive_integer_is_refused_bad_entry(entries, lore, capsys):
    seed(lore)
    rc, out, err = read(lore, capsys, entries)
    assert (rc, out, code_of(err)) == (2, "", "bad-entry")


def test_a_spec_that_is_not_ready_is_refused_spec_not_ready(lore, capsys):
    seed_spec(lore, "the-spec", spec_body(CRITERIA), status="draft")
    seed_task(lore, "the slice", "x\n", "in-progress", "spec/the-spec")
    rc, out, err = read(lore, capsys, "")
    assert (rc, out, code_of(err)) == (1, "", "spec-not-ready")


def test_a_task_that_is_not_an_open_slice_parent_of_the_spec_is_refused(lore, capsys):
    seed(lore, parent_labels=())
    rc, out, err = read(lore, capsys, "")
    assert (rc, out, code_of(err)) == (1, "", "not-a-slice-parent")


@pytest.mark.parametrize("value", ["", "a", "1,,2", "0", "1, 2", "-3", "1;2"])
def test_an_unreadable_adapted_set_is_refused_never_read_as_empty(value):
    with pytest.raises(Refusal) as caught:
        sa.parse_adapted_entries(value)
    assert caught.value.reason_code == "adapted-entries-unreadable"


def test_the_adapted_set_label_parses_to_sorted_numbers():
    assert sa.parse_adapted_entries("5,1,3,1") == [1, 3, 5]


def test_an_unreadable_adapted_label_on_the_parent_refuses_the_read(lore, capsys):
    seed(lore, parent_labels=("craft/slice-parent=", "craft/adapted-entries=one"))
    rc, out, err = read(lore, capsys, "")
    assert (rc, out, code_of(err)) == (2, "", "adapted-entries-unreadable")


@pytest.mark.parametrize(
    "history",
    ["notalist", ["notadict"], [{"initiated-by": "operator"}], [{"at": 5, "initiated-by": "operator"}]],
    ids=["not-a-list", "entry-not-an-object", "no-at", "at-not-a-string"],
)
def test_a_malformed_change_history_is_refused_and_writes_nothing(history, lore, capsys):
    seed(lore)
    real = lore.__call__

    def show(argv, stdin=None):
        done = real(argv, stdin)
        if argv[:3] == ["record", "show", "--json"] and argv[-1] == "spec/the-spec":
            doc = json.loads(done.stdout)
            doc["sidecar"]["change-history"] = history
            return subprocess.CompletedProcess(done.args, 0, json.dumps(doc), "")
        return done

    before = revisions(lore, ["spec/the-spec", "task/the-slice"])
    rc = sa.main(["read", "--spec", "the-spec", "--parent", "the-slice", "--entries", "1"], runner=show)
    captured = capsys.readouterr()
    assert (rc, captured.out, code_of(captured.err)) == (2, "", "malformed-change-history")
    assert revisions(lore, ["spec/the-spec", "task/the-slice"]) == before


def test_a_lore_failure_reading_the_parent_is_refused_with_a_reason_code(lore, capsys):
    seed(lore)
    lore.inject(lambda argv, stdin: argv[-1] == "task/the-slice", returncode=1, stderr="boom")
    rc, out, err = read(lore, capsys, "")
    assert (rc, out, code_of(err)) == (2, "", "lore-failed")


def test_a_missing_lore_binary_reading_the_history_is_refused_with_a_reason_code(lore, capsys):
    seed(lore)
    amend(lore, {**CRITERIA, "AC1": "One. *Verified by: manual check.*"})
    lore.inject(["record", "history"], raises=FileNotFoundError())
    rc, out, err = read(lore, capsys, "1")
    assert (rc, out, code_of(err)) == (2, "", "lore-missing")


def test_a_body_before_that_lore_refuses_falls_back_to_the_entrys_diff(lore, capsys):
    seed(lore)
    amend(lore, {**CRITERIA, "AC2": "Second thing works faster. *Verified by: manual check.*"})
    lore.inject(["record", "history"], returncode=1, stderr="refused")
    entry = by_number(facts(lore, capsys, "1"))[1]
    assert entry["reworded"] == [
        {"id": "AC2", "before": "Second thing works.", "after": "Second thing works faster."}
    ]


@pytest.mark.parametrize(
    ("extra", "spec", "parent"),
    [(("--vault", "../x"), "the-spec", "the-slice"), ((), "../x", "the-slice"), ((), "the-spec", "../x"),
     ((), "the-spec", "task/-x")],
    ids=["vault", "spec", "parent", "parent-flag-shaped-after-prefix"],
)
def test_a_name_that_fails_the_safe_shape_never_reaches_a_lore_command(extra, spec, parent, lore, capsys):
    seed(lore)
    lore.calls.clear()
    rc, out, err = read(lore, capsys, "", parent=parent, spec=spec, extra=extra)
    assert (rc, out, code_of(err)) == (2, "", "invalid-name")
    assert lore.calls == []


def test_reading_writes_no_record(lore, capsys):
    seed(lore)
    amend(lore, {**CRITERIA, "AC1": "One. *Verified by: manual check.*"})
    before = revisions(lore, ["spec/the-spec", "task/the-slice"])
    facts(lore, capsys, "1")
    assert revisions(lore, ["spec/the-spec", "task/the-slice"]) == before


def test_the_library_function_returns_the_same_facts_the_command_prints(lore, capsys):
    seed(lore)
    amend(lore, {k: v for k, v in CRITERIA.items() if k != "AC3"})
    doc = sa.read_adaptation(lore, "the-spec", "the-slice", [1])
    assert doc == facts(lore, capsys, "1")
    assert (doc["spec"], doc["parent"]) == ("the-spec", "the-slice")


@pytest.mark.parametrize("numbers", [[0], [-1], [True], ["1"]], ids=["zero", "negative", "bool", "string"])
def test_the_library_refuses_a_number_that_is_not_a_positive_integer(numbers, lore):
    seed(lore)
    with pytest.raises(Refusal) as caught:
        sa.read_adaptation(lore, "the-spec", "the-slice", numbers)
    assert caught.value.reason_code == "bad-entry"


# --- the plan: the covers edit and the unbuilt task set an amend calls for --------------------------------------

PLAN_CRITERIA = {f"AC{n}": f"Thing {n} works. *Verified by: automated assertion.*" for n in range(1, 6)}
PLAN_PARENT = (
    "**Value claim:** You can do things.\n\n"
    "**Covers:** AC1, AC2, AC3\n"
    "**Partially covers:** AC4\n\n"
    "## Criterion observations\n\n"
    "- **AC1** — automated-assertion — tests/test_a.py::test_one\n"
    "- **AC2** — automated-assertion — tests/test_a.py::test_two\n"
    "- **AC3** — automated-assertion — tests/test_a.py::test_three\n"
    "- **AC4** — pending-check — later\n"
)
CHILD_BODY = (
    "**Delivers:** Delivers the thing for {name}.\n\n**Test contract:**\n\n- it works\n\n**Files:** src/{name}.py\n"
)
INPUT_KEYS = {"spec", "parent", "entries", "criteria", "tasks"}
SENTINEL = "SPEC-ONLY-SENTINEL-PARAGRAPH"


@pytest.fixture
def run_dir(tmp_path):
    path = tmp_path / "run"
    path.mkdir()
    return path


def seed_plan(lore, children=(), mark=None, parent_body=PLAN_PARENT, spec_questions=None):
    """A ready spec of five criteria, an open slice parent covering AC1-AC3 (AC4 partly), and `children`, each a
    (name, status) under that parent; `mark` is the parent's craft/handed-out label."""
    seed_spec(lore, "the-spec", spec_body(PLAN_CRITERIA, questions=spec_questions))
    labels = ("craft/slice-parent=",) + ((f"craft/handed-out={mark}",) if mark is not None else ())
    seed_task(lore, "the slice", parent_body, "in-progress", "spec/the-spec", labels=labels)
    for name, status in children:
        done = lore(
            ["record", "create", "--kind", "task", "--title", name, "--status", status, "--parent", "the-slice"],
            CHILD_BODY.format(name=name),
        )
        assert done.returncode == 0, done.stderr
        assert done.stdout.split()[0] == f"task/{name}", done.stdout


def plan_after_amend(lore):
    amend(lore, without("AC2"))
    return plan(lore)


def without(*ids):
    return {k: v for k, v in PLAN_CRITERIA.items() if k not in ids}


def plan(lore, numbers=(1,)):
    return sa.plan_adaptation(lore, "the-spec", "the-slice", list(numbers))


@pytest.mark.parametrize(
    ("removed", "covers", "partial", "dropped", "obs"),
    [
        (("AC2",), ["AC1", "AC3"], ["AC4"], ["AC2"], ["AC2"]),
        (("AC4",), ["AC1", "AC2", "AC3"], [], ["AC4"], ["AC4"]),
        (("AC1", "AC3", "AC4"), ["AC2"], [], ["AC1", "AC3", "AC4"], ["AC1", "AC3", "AC4"]),
        (("AC1", "AC2", "AC3"), [], ["AC4"], ["AC1", "AC2", "AC3"], ["AC1", "AC2", "AC3"]),
    ],
    ids=["one-covered", "one-partial", "many", "covers-emptied-partial-kept"],
)
def test_a_covered_criterion_that_left_the_spec_is_dropped_from_covers_and_partially_covers(
    removed, covers, partial, dropped, obs, lore
):
    seed_plan(lore)
    amend(lore, without(*removed))
    got = plan(lore)
    assert got.covers_edit == sa.CoversEdit(covers=covers, partial=partial, dropped=dropped)
    assert got.observation_lines_to_drop == obs
    assert got.nothing_left is False


def test_a_criterion_the_parent_does_not_cover_that_left_the_spec_changes_nothing(lore):
    seed_plan(lore)
    amend(lore, without("AC5"))
    got = plan(lore)
    assert (got.covers_edit, got.observation_lines_to_drop, got.nothing_left, got.needs_worker) == (
        None, [], False, False,
    )


def test_removing_every_covered_criterion_reports_a_slice_with_nothing_left(lore):
    seed_plan(lore)
    amend(lore, without("AC1", "AC2", "AC3", "AC4"))
    got = plan(lore)
    assert got.nothing_left is True
    assert got.covers_edit == sa.CoversEdit(covers=[], partial=[], dropped=["AC1", "AC2", "AC3", "AC4"])


def test_a_reworded_covered_criterion_stays_covered_and_calls_for_a_worker(lore):
    seed_plan(lore, children=[("alpha", "open")])
    amend(lore, {**PLAN_CRITERIA, "AC2": "Thing 2 works faster. *Verified by: automated assertion.*"})
    got = plan(lore)
    assert (got.covers_edit, got.observation_lines_to_drop, got.nothing_left) == (None, [], False)
    assert got.needs_worker is True


def test_a_split_never_adds_the_new_numbers_to_the_parent(lore):
    seed_plan(lore)
    split = without("AC2")
    split["AC6"] = "Thing 2 opens. *Verified by: manual check.*"
    split["AC7"] = "Thing 2 closes. *Verified by: manual check.*"
    amend(lore, split)
    got = plan(lore)
    assert got.covers_edit == sa.CoversEdit(covers=["AC1", "AC3"], partial=["AC4"], dropped=["AC2"])


def test_a_merge_drops_the_absorbed_criterion_and_keeps_the_survivor_covered(lore):
    seed_plan(lore)
    merged = without("AC3")
    merged["AC1"] = "Things 1 and 3 work. *Verified by: automated assertion.*"
    amend(lore, merged)
    got = plan(lore)
    assert got.covers_edit == sa.CoversEdit(covers=["AC1", "AC2"], partial=["AC4"], dropped=["AC3"])


def test_two_entries_drop_what_each_removed(lore):
    seed_plan(lore)
    amend(lore, without("AC1"))
    amend(lore, without("AC1", "AC4"))
    got = plan(lore, (1, 2))
    assert got.covers_edit == sa.CoversEdit(covers=["AC2", "AC3"], partial=[], dropped=["AC1", "AC4"])


def test_an_entry_the_plan_was_not_given_is_not_acted_on(lore):
    seed_plan(lore)
    amend(lore, without("AC1"))
    amend(lore, without("AC1", "AC4"))
    one = plan(lore, (1,))
    assert one.covers_edit == sa.CoversEdit(covers=["AC2", "AC3"], partial=["AC4"], dropped=["AC1"])
    assert one.not_adapted == [2]


@pytest.mark.parametrize(
    ("status", "unbuilt"),
    [("open", True), ("ready", True), ("done", False), ("blocked", False), ("in-progress", False), ("dropped", False)],
)
def test_only_an_open_or_ready_child_is_unbuilt(status, unbuilt, lore):
    seed_plan(lore, children=[("alpha", status)])
    amend(lore, without("AC2"))
    got = plan(lore)
    assert (got.unbuilt, got.built) == ((["alpha"], []) if unbuilt else ([], ["alpha"]))


def test_unbuilt_and_built_split_every_child_and_the_worker_input_holds_only_the_unbuilt(lore, run_dir):
    seed_plan(lore, children=[("alpha", "open"), ("bravo", "done"), ("charlie", "ready"), ("delta", "dropped")])
    amend(lore, without("AC2"))
    got = plan(lore)
    assert (got.unbuilt, got.built) == (["alpha", "charlie"], ["bravo", "delta"])
    path = sa.write_adapt_inputs(got, run_dir)
    assert [t["name"] for t in json.loads(path.read_text())["tasks"]] == ["alpha", "charlie"]


def test_a_ready_task_the_handed_out_mark_names_is_built_and_stays_out_of_the_worker_input(lore, run_dir):
    seed_plan(lore, children=[("alpha", "ready"), ("bravo", "ready"), ("charlie", "open")], mark="alpha")
    amend(lore, without("AC2"))
    got = plan(lore)
    assert (got.unbuilt, got.built) == (["bravo", "charlie"], ["alpha"])
    path = sa.write_adapt_inputs(got, run_dir)
    assert [t["name"] for t in json.loads(path.read_text())["tasks"]] == ["bravo", "charlie"]


def test_an_open_task_the_mark_names_is_built_too(lore):
    seed_plan(lore, children=[("alpha", "open")], mark="alpha")
    amend(lore, without("AC2"))
    got = plan(lore)
    assert (got.unbuilt, got.built) == ([], ["alpha"])


def test_a_mark_naming_a_task_that_is_not_a_child_changes_nothing(lore):
    seed_plan(lore, children=[("alpha", "ready")], mark="stranger")
    amend(lore, without("AC2"))
    got = plan(lore)
    assert (got.unbuilt, got.built) == (["alpha"], [])


def test_an_unreadable_handed_out_mark_refuses_and_plans_nothing(lore, run_dir):
    seed_plan(lore, children=[("alpha", "ready")], mark="not a list;")
    amend(lore, without("AC2"))
    with pytest.raises(Refusal) as caught:
        plan(lore)
    assert caught.value.reason_code == "unreadable-mark"
    rc = sa.main(
        ["plan", "--spec", "the-spec", "--parent", "the-slice", "--entries", "1", "--run-dir", str(run_dir)],
        runner=lore,
    )
    assert (rc, list(run_dir.iterdir())) == (1, [])


def test_a_parent_whose_coverage_lines_cannot_be_read_is_refused_unreadable_parent(lore):
    seed_plan(lore, children=[("alpha", "open")], parent_body=PLAN_PARENT + "\n**Covers:** AC5\n")
    amend(lore, without("AC2"))
    with pytest.raises(Refusal) as caught:
        plan(lore)
    assert caught.value.reason_code == "unreadable-parent"


def test_an_amend_touching_no_covered_criterion_writes_no_worker_input(lore, run_dir):
    seed_plan(lore, children=[("alpha", "open")])
    amend(lore, {**PLAN_CRITERIA, "AC5": "Thing 5 changed. *Verified by: manual check.*"})
    got = plan(lore)
    assert (got.covers_edit, got.needs_worker, got.unbuilt) == (None, False, ["alpha"])
    assert sa.write_adapt_inputs(got, run_dir) is None
    assert list(run_dir.iterdir()) == []


def test_a_removal_with_no_unbuilt_task_calls_for_no_worker(lore, run_dir):
    seed_plan(lore, children=[("alpha", "done")])
    amend(lore, without("AC2"))
    got = plan(lore)
    assert got.needs_worker is False
    assert sa.write_adapt_inputs(got, run_dir) is None


def test_the_inputs_file_holds_exactly_the_listed_keys_and_is_private(lore, run_dir):
    seed_plan(lore, children=[("alpha", "open")], spec_questions=SENTINEL)
    amend(lore, {**without("AC2"), "AC1": "Thing 1 works better. *Verified by: automated assertion.*"})
    path = sa.write_adapt_inputs(plan(lore), run_dir)
    doc = json.loads(path.read_text())
    assert path == run_dir / "adapt-inputs.json"
    assert path.stat().st_mode & 0o777 == 0o600
    assert set(doc) == INPUT_KEYS
    assert (doc["spec"], doc["parent"]) == ("the-spec", "the-slice")
    assert doc["criteria"] == {
        "before": {"AC1": "Thing 1 works.", "AC2": "Thing 2 works."},
        "after": {"AC1": "Thing 1 works better."},
    }
    assert [(e["number"], e["removed"], [r["id"] for r in e["reworded"]]) for e in doc["entries"]] == [
        (1, ["AC2"], ["AC1"])
    ]
    assert doc["tasks"] == [{"name": "alpha", "body": CHILD_BODY.format(name="alpha")}]
    assert SENTINEL not in path.read_text()


def test_the_inputs_file_scrubs_a_credential_shaped_text_from_a_task_body(lore, run_dir):
    secret = "ghp_" + "a1B2c3D4" * 4 + "wxyz"
    seed_plan(lore, children=[("alpha", "open")])
    revision = json.loads(lore(["record", "show", "--json", "task/alpha"]).stdout)["revision"]
    planted = lore(
        ["record", "update", "task/alpha", "--base", revision],
        CHILD_BODY.format(name="alpha") + f"\nkey {secret}\n",
    )
    assert planted.returncode == 0, planted.stderr
    got = plan_after_amend(lore)
    assert secret in got.inputs["tasks"][0]["body"]
    path = sa.write_adapt_inputs(got, run_dir)
    text = path.read_text()
    assert secret not in text
    assert "[redacted]" in text


def test_the_plan_command_prints_the_plan_and_writes_the_inputs_into_the_run_directory(lore, capsys, run_dir):
    seed_plan(lore, children=[("alpha", "open"), ("bravo", "done")])
    amend(lore, without("AC2"))
    rc = sa.main(
        ["plan", "--spec", "the-spec", "--parent", "the-slice", "--entries", "1", "--run-dir", str(run_dir)],
        runner=lore,
    )
    out = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert out == {
        "spec": "the-spec",
        "parent": "the-slice",
        "covers-edit": {"covers": ["AC1", "AC3"], "partial": ["AC4"], "dropped": ["AC2"]},
        "observation-lines-to-drop": ["AC2"],
        "unbuilt": ["alpha"],
        "built": ["bravo"],
        "nothing-left": False,
        "needs-worker": True,
        "not-adapted": [],
        "inputs-file": "adapt-inputs.json",
    }
    assert json.loads((run_dir / "adapt-inputs.json").read_text())["spec"] == "the-spec"


def test_the_plan_command_writes_no_record(lore, capsys, run_dir):
    seed_plan(lore, children=[("alpha", "open")])
    amend(lore, without("AC2"))
    before = revisions(lore, ["spec/the-spec", "task/the-slice", "task/alpha"])
    sa.main(["plan", "--spec", "the-spec", "--parent", "the-slice", "--entries", "1"], runner=lore)
    assert revisions(lore, ["spec/the-spec", "task/the-slice", "task/alpha"]) == before


# --- the apply: the worker's revision file, validated, then written ---------------------------------------------

REVISED_FIELDS = {
    "delivers": "Delivers the changed thing.",
    "test_contract": "Extends: none\n- it still works",
    "files": ["src/alpha.py"],
}
REVISED_BODY = (
    "**Delivers:** Delivers the changed thing.\n\n**Test contract:**\n\nExtends: none\n- it still works\n\n"
    "**Files:** src/alpha.py\n"
)
WORKER_SENTINEL = "WORKER-WORDS-SENTINEL"
OPERATOR_SENTINEL = "OPERATOR-WORDS-SENTINEL"
PLAN_SECTION = (
    "## Plan\n\n**Goal:** Ship it.\n\n**Delta design:** One thing.\n\n**Reviewability:** Small.\n\n"
    "**Given Axioms (ground truth this plan rests on):**\n- It holds.\n\n**Known Unknowns:**\n- [ ] Whether it works.\n"
)
WRITTEN_PARENT = PLAN_PARENT + "\n" + PLAN_SECTION + "\n## Flow-out\n\n- [ ] close it\n"
EXTENDS_CHILD = (
    "**Delivers:** Delivers the thing for {name}.\n\n**Test contract:**\n\nExtends: none\n- it works\n\n"
    "**Files:** src/{name}.py\n"
)


def revise(name="alpha", **over):
    return {"name": name, "action": "revise", "explanation": WORKER_SENTINEL, **REVISED_FIELDS, **over}


def drop(name="alpha", **over):
    return {"name": name, "action": "drop", "explanation": WORKER_SENTINEL, **over}


def keep(name="alpha"):
    return {"name": name, "action": "keep"}


def revision_file(tmp_path, tasks, name="adapt-revision.json"):
    """The worker's revision file, in an attempt folder of its own (never the folder the intent log lives in)."""
    path = tmp_path / "attempt" / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({"tasks": tasks}))
    return path


def log_dir_of(tmp_path):
    path = tmp_path / "log"
    path.mkdir(exist_ok=True)
    return path


def apply_to(lore, tmp_path, tasks, plan_=None, run_dirs=(), entries=(1,)):
    plan_ = plan_ or plan(lore, entries)
    return sa.apply_adaptation(
        lore, plan_, revision_file(tmp_path, tasks), list(run_dirs), list(entries), log_dir=log_dir_of(tmp_path)
    )


def refused_with(code, lore, tmp_path, tasks, plan_=None, **kw):
    before = vault_revisions(lore)
    with pytest.raises(Refusal) as caught:
        apply_to(lore, tmp_path, tasks, plan_, **kw)
    assert caught.value.reason_code == code, str(caught.value)
    assert vault_revisions(lore) == before
    return caught.value


def vault_revisions(lore):
    ids = ["spec/the-spec", "task/the-slice", *(f"task/{n}" for n in ("alpha", "bravo") if shown_ok(lore, n))]
    return revisions(lore, ids)


def shown_ok(lore, name):
    return lore(["record", "show", "--json", f"task/{name}"]).returncode == 0


def body_of(lore, record_id):
    return json.loads(lore(["record", "show", "--json", record_id]).stdout)["body"]


def sidecar_of(lore, record_id):
    return json.loads(lore(["record", "show", "--json", record_id]).stdout)["sidecar"]


def make_run(tmp_path, name, parent="the-slice", gathered=True, written=False):
    path = tmp_path / name
    path.mkdir()
    if gathered:
        (path / "plan-base.json").write_text(json.dumps({"parent": parent, "revision": "base"}))
    if written:
        (path / "write-result.json").write_text(json.dumps({"step": "write", "outcome": "written", "fields": {}}))
    return path


def written_world(lore, children=("alpha", "bravo")):
    seed_plan(lore, children=[(n, "ready") for n in children], parent_body=WRITTEN_PARENT)
    for name in children:
        revision = json.loads(lore(["record", "show", "--json", f"task/{name}"]).stdout)["revision"]
        done = lore(["record", "update", f"task/{name}", "--base", revision], EXTENDS_CHILD.format(name=name))
        assert done.returncode == 0, done.stderr
    amend(lore, without("AC2"))


def conflict_on(lore, record="task/the-slice", needle=None):
    """The next write to `record` that carries --base (and a body holding `needle`, when given) first has someone
    else's edit land, then fails the way lore does for a moved base."""
    state = {"fired": False}

    def match(argv, stdin):
        if state["fired"] or argv[:3] != ["record", "update", record] or "--base" not in argv:
            return False
        if needle is not None and needle not in (stdin or ""):
            return False
        state["fired"] = True
        shown = json.loads(lore._run_real(["record", "show", "--json", record], None).stdout)
        done = lore._run_real(
            ["record", "update", record, "--base", shown["revision"]], shown["body"] + "\nsomeone else\n"
        )
        assert done.returncode == 0, done.stderr
        return True

    lore.inject(match, returncode=1, stderr="the base revision is stale")


def test_a_revised_task_is_rewritten_in_its_three_fields_and_a_task_not_named_is_not_written(lore, tmp_path):
    seed_plan(lore, children=[("alpha", "ready"), ("bravo", "open")])
    got = plan_after_amend(lore)
    bravo_before = revisions(lore, ["task/bravo"])

    result = apply_to(lore, tmp_path, [revise("alpha")], got)

    assert body_of(lore, "task/alpha") == REVISED_BODY
    assert sidecar_of(lore, "task/alpha")["status"] == "ready"
    assert revisions(lore, ["task/bravo"]) == bravo_before
    edit = next(e for e in result.edits if e.kind == "revise")
    assert (edit.record, edit.before, edit.after) == ("task/alpha", CHILD_BODY.format(name="alpha"), REVISED_BODY)


def test_a_revision_keeps_the_resolves_lines_of_the_task_it_rewrites(lore, tmp_path):
    seed_plan(lore, children=[("alpha", "ready")])
    resolves = CHILD_BODY.format(name="alpha").replace(
        "thing for alpha.", "thing for alpha.\nResolves spec/the-spec#F1"
    )
    revision = json.loads(lore(["record", "show", "--json", "task/alpha"]).stdout)["revision"]
    assert lore(["record", "update", "task/alpha", "--base", revision], resolves).returncode == 0
    got = plan_after_amend(lore)

    apply_to(lore, tmp_path, [revise("alpha")], got)

    assert body_of(lore, "task/alpha").startswith(
        "**Delivers:** Delivers the changed thing.\nResolves spec/the-spec#F1\n"
    )


def test_a_dropped_task_gets_status_dropped_and_a_reason_naming_the_amend_by_its_entry_number(lore, tmp_path):
    seed_plan(lore, children=[("alpha", "ready")])
    amend(lore, without("AC2"), reason=OPERATOR_SENTINEL)

    result = apply_to(lore, tmp_path, [drop("alpha")])

    record = json.loads(lore(["record", "show", "--json", "task/alpha"]).stdout)
    assert record["sidecar"]["status"] == "dropped"
    assert record["body"].endswith(
        "\n\n## Dropped\n\nReason: the spec's change history entry 1 removed or reworded a criterion this task "
        "delivered\n"
    )
    assert WORKER_SENTINEL not in record["body"] and OPERATOR_SENTINEL not in record["body"]
    assert any(e.kind == "drop" and e.record == "task/alpha" for e in result.edits)


def test_a_reason_names_every_entry_number_the_adapt_was_given(lore, tmp_path):
    seed_plan(lore, children=[("alpha", "ready")])
    amend(lore, without("AC2"))
    amend(lore, without("AC2", "AC5"))

    apply_to(lore, tmp_path, [drop("alpha")], plan(lore, (1, 2)), entries=(1, 2))

    assert "change history entries 1, 2 removed or reworded" in body_of(lore, "task/alpha")


def test_a_worker_claim_to_drop_a_task_when_no_covered_criterion_changed_is_refused(lore, tmp_path):
    seed_plan(lore, children=[("alpha", "ready")])
    amend(lore, {**without(), "AC5": "Thing 5 works better. *Verified by: automated assertion.*"})

    refused_with("drop-without-change", lore, tmp_path, [drop("alpha")])


def test_a_task_left_with_nothing_to_deliver_by_a_reword_of_a_covered_criterion_is_dropped(lore, tmp_path):
    seed_plan(lore, children=[("alpha", "ready")])
    amend(lore, {**without(), "AC1": "Thing 1 works better. *Verified by: automated assertion.*"})

    result = apply_to(lore, tmp_path, [drop("alpha")])

    assert sidecar_of(lore, "task/alpha")["status"] == "dropped"
    assert [e.kind for e in result.edits if e.record == "task/alpha"] == ["drop"]


def test_a_drop_without_the_workers_explanation_is_refused_and_nothing_is_written(lore, tmp_path):
    seed_plan(lore, children=[("alpha", "ready")])
    amend(lore, without("AC2"))

    refused_with("drop-without-explanation", lore, tmp_path, [drop("alpha", explanation="  ")])


@pytest.mark.parametrize("status", ["done", "blocked", "in-progress", "dropped"])
def test_a_task_that_became_built_after_the_inputs_were_read_is_refused_and_nothing_is_written(
    status, lore, tmp_path
):
    seed_plan(lore, children=[("alpha", "ready"), ("bravo", "ready")])
    got = plan_after_amend(lore)
    assert lore(["record", "update", "task/bravo", "--status", status]).returncode == 0

    refused_with("built-task", lore, tmp_path, [revise("alpha"), revise("bravo")], got)

    assert body_of(lore, "task/alpha") == CHILD_BODY.format(name="alpha")


def test_a_task_marked_handed_out_after_the_inputs_were_read_is_refused_while_its_status_is_ready(lore, tmp_path):
    seed_plan(lore, children=[("alpha", "ready"), ("bravo", "ready")])
    got = plan_after_amend(lore)
    assert lore(["record", "update", "task/the-slice", "--label", "craft/handed-out=bravo"]).returncode == 0
    assert sidecar_of(lore, "task/bravo")["status"] == "ready"

    refused_with("built-task", lore, tmp_path, [revise("alpha"), revise("bravo")], got)


@pytest.mark.parametrize("make", [revise, drop], ids=["revise", "drop"])
def test_a_revision_that_edits_or_drops_the_task_the_mark_names_is_refused(make, lore, tmp_path):
    seed_plan(lore, children=[("alpha", "ready"), ("bravo", "ready")], mark="alpha")
    amend(lore, without("AC2"))

    refused_with("built-task", lore, tmp_path, [make("alpha"), revise("bravo")])


def test_a_revision_naming_a_task_that_is_no_child_of_the_parent_is_refused(lore, tmp_path):
    seed_plan(lore, children=[("alpha", "ready")])
    amend(lore, without("AC2"))

    refused_with("unknown-task", lore, tmp_path, [revise("ghost")])


def test_the_parents_covers_lose_exactly_the_removed_ids_and_the_adapted_entries_are_recorded(lore, tmp_path):
    seed_plan(lore, children=[("alpha", "ready")])
    amend(lore, without("AC2", "AC5"))

    result = apply_to(lore, tmp_path, [keep("alpha")])

    stored = json.loads(lore(["record", "show", "--json", "task/the-slice"]).stdout)
    assert stored["body"] == (
        PLAN_PARENT.replace("**Covers:** AC1, AC2, AC3", "**Covers:** AC1, AC3").replace(
            "- **AC2** — automated-assertion — tests/test_a.py::test_two\n", ""
        )
    )
    assert stored["sidecar"]["labels"]["craft/adapted-entries"] == "1"
    kinds = {e.kind: e for e in result.edits}
    assert "Covers: AC1, AC2, AC3" in kinds["covers"].before and "Covers: AC1, AC3" in kinds["covers"].after
    assert (kinds["adapted-entries"].before, kinds["adapted-entries"].after) == (None, "1")


def test_every_covered_criterion_gone_refuses_with_a_remedy_and_writes_nothing(lore, tmp_path):
    seed_plan(lore, children=[("alpha", "ready")])
    amend(lore, {"AC5": PLAN_CRITERIA["AC5"]})

    error = refused_with("nothing-left", lore, tmp_path, [revise("alpha")])

    assert "remedy:" in str(error)


@pytest.mark.parametrize(
    "bad",
    [
        {"name": "bad..name"},
        {"test_contract": "Extends: none\n```\nnever closed"},
        {"files": ["../outside.py"]},
        {"delivers": "ghp_" + "a1B2c3D4" * 4 + "wxyz"},
        {"test_contract": "no extends line here"},
    ],
    ids=["title", "open-fence", "path", "credential", "no-extends"],
)
def test_a_worker_field_failing_the_plan_checks_refuses_and_writes_nothing(bad, lore, tmp_path):
    seed_plan(lore, children=[("alpha", "ready"), ("bravo", "ready")])
    amend(lore, without("AC2"))

    refused_with("unsafe-plan-field", lore, tmp_path, [revise("bravo"), {**revise("alpha"), **bad}])


@pytest.mark.parametrize(
    "doc",
    ["not json", "[]", '{"tasks": "x"}', '{"tasks": [], "extra": 1}', '{"tasks": [{"name": "alpha"}]}',
     '{"tasks": [{"name": "alpha", "action": "keep", "delivers": "x"}]}',
     '{"tasks": [{"name": "alpha", "action": "revise"}]}',
     '{"tasks": [{"name": "alpha", "action": "erase"}]}'],
    ids=["not-json", "list", "tasks-not-list", "extra-key", "no-action", "keep-with-fields", "revise-without-fields",
         "unknown-action"],
)
def test_a_revision_file_of_the_wrong_shape_is_refused_and_writes_nothing(doc, lore, tmp_path):
    seed_plan(lore, children=[("alpha", "ready")])
    amend(lore, without("AC2"))
    path = tmp_path / "bad.json"
    path.write_text(doc)
    before = vault_revisions(lore)

    with pytest.raises(Refusal) as caught:
        sa.apply_adaptation(lore, plan(lore), path, [], [1], log_dir=log_dir_of(tmp_path))

    assert caught.value.reason_code in ("revision-not-readable", "revision-keys", "bad-type", "bad-action")
    assert vault_revisions(lore) == before


def test_a_task_named_twice_in_the_revision_is_refused(lore, tmp_path):
    seed_plan(lore, children=[("alpha", "ready")])
    amend(lore, without("AC2"))

    refused_with("duplicate-task", lore, tmp_path, [revise("alpha"), drop("alpha")])


def test_an_apply_with_no_log_dir_is_refused_and_writes_nothing(lore, tmp_path):
    seed_plan(lore, children=[("alpha", "ready")])
    got = plan_after_amend(lore)
    before = vault_revisions(lore)

    with pytest.raises(Refusal) as caught:
        sa.apply_adaptation(lore, got, revision_file(tmp_path, [revise("alpha")]), [], [1])

    assert caught.value.reason_code == "log-dir-missing"
    assert vault_revisions(lore) == before


@pytest.mark.parametrize("inside", ["", "nested"], ids=["the-folder-itself", "below-it"])
def test_an_apply_whose_log_dir_is_the_revision_files_folder_or_below_it_is_refused_and_writes_nothing(
    inside, lore, tmp_path
):
    seed_plan(lore, children=[("alpha", "ready")])
    got = plan_after_amend(lore)
    revision = revision_file(tmp_path, [revise("alpha")])
    log = revision.parent / inside
    log.mkdir(exist_ok=True)
    before = vault_revisions(lore)

    with pytest.raises(Refusal) as caught:
        sa.apply_adaptation(lore, got, revision, [], [1], log_dir=log)

    assert caught.value.reason_code == "log-dir-unsafe"
    assert vault_revisions(lore) == before
    assert not (log / sa.INTENT_FILE).exists()


def test_a_kill_between_two_writes_resumes_on_rerun_with_nothing_twice(lore, tmp_path):
    seed_plan(lore, children=[("alpha", "ready"), ("bravo", "ready")])
    got = plan_after_amend(lore)
    lore.inject(lambda argv, stdin: argv[:3] == ["record", "update", "task/bravo"], returncode=1, stderr="boom")

    with pytest.raises(Refusal) as caught:
        apply_to(lore, tmp_path, [revise("alpha"), revise("bravo", delivers="Bravo changed.")], got)

    assert "task/alpha" in str(caught.value)
    landed = revisions(lore, ["task/alpha", "task/the-slice"])
    assert body_of(lore, "task/alpha") == REVISED_BODY
    assert body_of(lore, "task/bravo") == CHILD_BODY.format(name="bravo")
    lore._injections.clear()

    result = apply_to(lore, tmp_path, [revise("alpha"), revise("bravo", delivers="Bravo changed.")], got)

    assert revisions(lore, ["task/alpha"]) == {"task/alpha": landed["task/alpha"]}
    assert body_of(lore, "task/bravo").startswith("**Delivers:** Bravo changed.\n")
    assert [e.record for e in result.edits if e.kind == "revise"] == ["task/bravo"]
    assert sidecar_of(lore, "task/the-slice")["labels"]["craft/adapted-entries"] == "1"


@pytest.mark.parametrize(
    ("missing", "code"), [("task/the-slice", "stale-parent"), ("task/alpha", "stale-task")], ids=["parent", "task"]
)
def test_a_plan_missing_the_recorded_revision_of_the_parent_or_an_unbuilt_task_is_stale_and_writes_nothing(
    missing, code, lore, tmp_path
):
    seed_plan(lore, children=[("alpha", "ready")])
    got = plan_after_amend(lore)
    held = {record: rev for record, rev in got.revisions.items() if record != missing}

    refused_with(code, lore, tmp_path, [revise("alpha")], dataclasses.replace(got, revisions=held))


def test_a_parent_edited_by_someone_else_between_the_read_and_the_write_is_stale_and_the_message_says_what_landed(
    lore, tmp_path
):
    seed_plan(lore, children=[("alpha", "ready")])
    got = plan_after_amend(lore)
    conflict_on(lore)

    with pytest.raises(Refusal) as caught:
        apply_to(lore, tmp_path, [revise("alpha")], got)

    assert caught.value.reason_code == "stale-parent"
    assert "landed: task/alpha revised" in str(caught.value)
    assert body_of(lore, "task/the-slice").endswith("\nsomeone else\n")
    assert "craft/adapted-entries" not in sidecar_of(lore, "task/the-slice")["labels"]


def test_a_task_edited_by_someone_else_between_its_read_and_its_write_is_stale_and_nothing_after_it_is_written(
    lore, tmp_path
):
    seed_plan(lore, children=[("alpha", "ready"), ("bravo", "ready")])
    got = plan_after_amend(lore)
    conflict_on(lore, record="task/alpha")

    with pytest.raises(Refusal) as caught:
        apply_to(lore, tmp_path, [revise("alpha"), revise("bravo")], got)

    assert caught.value.reason_code == "stale-task"
    assert body_of(lore, "task/bravo") == CHILD_BODY.format(name="bravo")
    assert "craft/adapted-entries" not in sidecar_of(lore, "task/the-slice")["labels"]


def test_an_open_plan_run_for_the_parent_gains_the_new_revision_and_a_run_of_another_parent_gains_nothing(
    lore, tmp_path
):
    seed_plan(lore, children=[("alpha", "ready")])
    got = plan_after_amend(lore)
    mine, other = make_run(tmp_path, "mine"), make_run(tmp_path, "other", parent="another-slice")
    (mine / "adapted-revisions.json").write_text(json.dumps(["earlier-writers-revision"]))

    apply_to(lore, tmp_path, [keep("alpha")], got, run_dirs=[mine, other])

    revision = json.loads(lore(["record", "show", "--json", "task/the-slice"]).stdout)["revision"]
    assert json.loads((mine / "adapted-revisions.json").read_text()) == ["earlier-writers-revision", revision]
    assert not (other / "adapted-revisions.json").exists()


@pytest.mark.parametrize(
    ("gathered", "written", "expected"),
    [(True, False, True), (True, True, False), (False, False, False)],
    ids=["gathered-not-written", "already-written", "never-gathered"],
)
def test_the_adapted_criteria_go_to_a_run_that_has_gathered_and_not_yet_written_its_plan(
    gathered, written, expected, lore, tmp_path
):
    written_world(lore)
    run = make_run(tmp_path, "run", gathered=gathered, written=written)

    apply_to(lore, tmp_path, [keep("alpha")], run_dirs=[run])

    path = run / "adapted-criteria.json"
    assert path.exists() is expected
    if expected:
        assert json.loads(path.read_text()) == {
            "entries": [1],
            "criteria": {"before": {"AC2": "Thing 2 works."}, "after": {}},
        }
        assert path.stat().st_mode & 0o777 == 0o600


def test_an_entry_the_parent_was_not_told_to_adapt_to_stays_unadapted_and_earlier_ones_stay_adapted(lore, tmp_path):
    seed_plan(lore, children=[("alpha", "ready")])
    amend(lore, without("AC5"))
    amend(lore, without("AC5", "AC2"))
    amend(lore, {**without("AC5", "AC2"), "AC1": "Thing 1 works better. *Verified by: automated assertion.*"})
    assert lore(["record", "update", "task/the-slice", "--label", "craft/adapted-entries=1"]).returncode == 0

    apply_to(lore, tmp_path, [keep("alpha")], plan(lore, (2,)), entries=(2,))

    assert sidecar_of(lore, "task/the-slice")["labels"]["craft/adapted-entries"] == "1,2"
    assert sa.read_adaptation(lore, "the-spec", "the-slice", [])["not-adapted"] == [3]
    with pytest.raises(Refusal) as caught:
        sa.read_adaptation(lore, "the-spec", "the-slice", [2])
    assert caught.value.reason_code == "already-adapted"


def test_the_covers_gate_refuses_an_adapt_that_leaves_a_covered_id_another_entry_removed_and_writes_nothing(
    lore, tmp_path
):
    seed_plan(lore, children=[("alpha", "ready")])
    amend(lore, without("AC2"))
    amend(lore, without("AC2", "AC4"))

    error = refused_with("covers-refused", lore, tmp_path, [revise("alpha")], plan(lore, (1,)), entries=(1,))

    assert "covers_gate refused" in str(error)


def test_the_worker_explanation_is_scrubbed_into_the_result_and_never_written_to_a_record(lore, tmp_path):
    secret = "ghp_" + "a1B2c3D4" * 4 + "wxyz"
    seed_plan(lore, children=[("alpha", "ready")])
    got = plan_after_amend(lore)
    before = vault_revisions(lore)

    result = apply_to(lore, tmp_path, [revise("alpha", explanation=f"because {secret}")], got)

    edit = next(e for e in result.edits if e.kind == "revise")
    assert "[redacted]" in edit.explanation and secret not in json.dumps(result.as_json())
    assert vault_revisions(lore) != before
    for record_id in ("task/alpha", "task/the-slice"):
        assert "because" not in body_of(lore, record_id)


# --- the written plan: adapted-plan.json and the Plan section ----------------------------------------------------


def test_a_run_that_has_written_its_plan_gets_adapted_plan_json_holding_the_tasks_the_records_hold_after_the_adapt(
    lore, tmp_path
):
    written_world(lore)
    run = make_run(tmp_path, "run", written=True)

    apply_to(lore, tmp_path, [revise("alpha"), drop("bravo")], run_dirs=[run])

    doc = json.loads((run / "adapted-plan.json").read_text())
    assert [t["title"] for t in doc["tasks"]] == ["alpha"]
    assert doc["tasks"][0]["delivers"] == "Delivers the changed thing."
    assert doc["tasks"][0]["files"] == ["src/alpha.py"]
    assert (doc["goal"], doc["design_doc"], doc["design_doc_repo"]) == ("Ship it.", None, None)
    assert "Adapted to spec change-history entry 1" in doc["reviewability"]


def test_the_stored_plan_names_no_design_doc_even_when_the_parent_carries_one_so_the_write_step_needs_no_doc_file(
    lore, tmp_path
):
    written_world(lore)
    labelled = lore(["record", "update", "task/the-slice", "--label", "craft/design-doc=docs/design/the-doc.md"])
    assert labelled.returncode == 0
    run = make_run(tmp_path, "run", written=True)

    apply_to(lore, tmp_path, [revise("alpha"), drop("bravo")], run_dirs=[run])

    doc = json.loads((run / "adapted-plan.json").read_text())
    assert (doc["design_doc"], doc["design_doc_repo"]) == (None, None)


def test_a_run_that_has_not_written_its_plan_gets_neither_the_stored_plan_nor_a_plan_section_edit(lore, tmp_path):
    written_world(lore)
    run = make_run(tmp_path, "run", written=False)

    apply_to(lore, tmp_path, [drop("bravo")], run_dirs=[run])

    assert not (run / "adapted-plan.json").exists()
    assert "**Reviewability:** Small.\n" in body_of(lore, "task/the-slice")


def test_the_plan_section_names_the_entries_and_the_dropped_and_revised_titles_in_a_fixed_sentence(lore, tmp_path):
    written_world(lore)
    run = make_run(tmp_path, "run", written=True)
    before = body_of(lore, "task/the-slice")

    result = apply_to(lore, tmp_path, [revise("alpha"), drop("bravo")], run_dirs=[run])

    after = body_of(lore, "task/the-slice")
    sentence = "Adapted to spec change-history entry 1; dropped: bravo; revised: alpha."
    assert after.count(sentence) == 1
    assert [ln for ln in after.splitlines() if "Reviewability" in ln] == [f"**Reviewability:** Small. {sentence}"]
    unchanged = [ln for ln in before.splitlines() if "Reviewability" not in ln and not ln.startswith("**Covers")]
    assert all(ln in after.splitlines() or "AC2" in ln for ln in unchanged)
    assert WORKER_SENTINEL not in after
    edit = next(e for e in result.edits if e.kind == "plan-section")
    assert (edit.before, edit.after) == ("**Reviewability:** Small.", f"**Reviewability:** Small. {sentence}")


def test_a_replayed_apply_does_not_extend_the_plan_section_twice(lore, tmp_path):
    written_world(lore)
    run = make_run(tmp_path, "run", written=True)
    got = plan(lore)
    apply_to(lore, tmp_path, [revise("alpha"), drop("bravo")], got, run_dirs=[run])
    landed = revisions(lore, ["task/the-slice", "task/alpha", "task/bravo"])

    result = apply_to(lore, tmp_path, [revise("alpha"), drop("bravo")], got, run_dirs=[run])

    assert revisions(lore, ["task/the-slice", "task/alpha", "task/bravo"]) == landed
    assert body_of(lore, "task/the-slice").count("Adapted to spec change-history entry 1") == 1
    assert result.edits == []


def test_a_parent_edited_between_the_plan_section_read_and_write_is_stale_and_the_message_says_what_landed(
    lore, tmp_path
):
    written_world(lore)
    run = make_run(tmp_path, "run", written=True)
    got = plan(lore)
    conflict_on(lore, needle="Adapted to spec change-history")

    with pytest.raises(Refusal) as caught:
        apply_to(lore, tmp_path, [revise("alpha"), drop("bravo")], got, run_dirs=[run])

    assert caught.value.reason_code == "stale-parent"
    assert "landed: task/alpha revised; task/bravo dropped" in str(caught.value)
    assert "Adapted to" not in body_of(lore, "task/the-slice")
    assert not (run / "adapted-plan.json").exists()


def test_a_written_run_with_an_unreadable_adapted_revisions_file_refuses_before_any_write(lore, tmp_path):
    written_world(lore)
    run = make_run(tmp_path, "run", written=True)
    (run / "adapted-revisions.json").write_text("not json")

    refused_with("adapted-revisions-unreadable", lore, tmp_path, [drop("bravo")], plan(lore), run_dirs=[run])


# --- the apply command -------------------------------------------------------------------------------------------


def test_the_apply_command_prints_every_edit_with_its_before_and_after(lore, tmp_path, capsys):
    seed_plan(lore, children=[("alpha", "ready")])
    amend(lore, without("AC2"))
    path = revision_file(tmp_path, [revise("alpha")])

    rc = sa.main(
        ["apply", "--spec", "the-spec", "--parent", "the-slice", "--entries", "1", "--revision", str(path),
         "--log-dir", str(log_dir_of(tmp_path))],
        runner=lore,
    )

    out = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert [(e["record"], e["kind"]) for e in out["edits"]] == [
        ("task/alpha", "revise"), ("task/the-slice", "covers"), ("task/the-slice", "adapted-entries")]
    assert out["edits"][0]["after"] == REVISED_BODY
    assert body_of(lore, "task/alpha") == REVISED_BODY


def test_the_apply_command_refuses_with_the_reason_code_and_exit_one_and_writes_nothing(lore, tmp_path, capsys):
    seed_plan(lore, children=[("alpha", "ready")])
    amend(lore, without("AC2"))
    path = revision_file(tmp_path, [revise("ghost")])
    before = vault_revisions(lore)

    rc = sa.main(
        ["apply", "--spec", "the-spec", "--parent", "the-slice", "--entries", "1", "--revision", str(path),
         "--log-dir", str(log_dir_of(tmp_path))],
        runner=lore,
    )

    assert rc == 1
    assert "reason-code: unknown-task" in capsys.readouterr().err
    assert vault_revisions(lore) == before


def test_a_stop_after_the_adapted_criteria_and_before_the_parent_write_leaves_the_plan_run_told_of_them(
    lore, tmp_path
):
    written_world(lore)
    run = make_run(tmp_path, "run")
    lore.inject(
        lambda argv, stdin: argv[:3] == ["record", "update", "task/the-slice"] and "--label" in argv,
        returncode=1, stderr="boom",
    )

    with pytest.raises(Refusal):
        apply_to(lore, tmp_path, [keep("alpha")], run_dirs=[run])

    assert "craft/adapted-entries" not in sidecar_of(lore, "task/the-slice")["labels"]
    assert sa.plan_write.read_adapted_criteria(run)["entries"] == [1]


def test_a_refusal_after_the_adapted_criteria_landed_names_them_among_what_landed(lore, tmp_path):
    written_world(lore)
    run = make_run(tmp_path, "run")
    lore.inject(
        lambda argv, stdin: argv[:3] == ["record", "update", "task/the-slice"] and "--label" in argv,
        returncode=1, stderr="boom",
    )

    with pytest.raises(Refusal) as caught:
        apply_to(lore, tmp_path, [keep("alpha")], run_dirs=[run])

    assert "landed: run/adapted-criteria.json criteria" in str(caught.value)


class Killed(BaseException):
    """The process dying: nothing in the adapt catches it."""


def kill_before_done(monkeypatch, kind):
    """The first intent-log `done` of a write of `kind` never happens: the process dies after the write landed."""
    done = sa.IntentLog.done

    def dying(self, key, write, records):
        if write == kind:
            monkeypatch.setattr(sa.IntentLog, "done", done)
            raise Killed
        done(self, key, write, records)

    monkeypatch.setattr(sa.IntentLog, "done", dying)


@pytest.mark.parametrize("kind", ["revise", "plan-section", "covers"])
def test_a_rerun_after_a_kill_between_a_write_and_its_done_event_resumes_and_tells_the_plan_run(
    kind, lore, tmp_path, monkeypatch
):
    written_world(lore)
    run = make_run(tmp_path, "run", written=True)
    got = plan(lore)
    tasks = [revise("alpha"), keep("bravo")]
    kill_before_done(monkeypatch, kind)

    with pytest.raises(Killed):
        apply_to(lore, tmp_path, tasks, got, run_dirs=[run])
    result = apply_to(lore, tmp_path, tasks, got, run_dirs=[run])

    assert sidecar_of(lore, "task/the-slice")["labels"]["craft/adapted-entries"] == "1"
    assert revisions(lore, ["task/the-slice"])["task/the-slice"][0] in sa.plan_write.read_adapted_revisions(run)
    assert body_of(lore, "task/alpha") == REVISED_BODY
    assert [e.record for e in result.edits if e.kind == "revise"] == []


@pytest.mark.parametrize(
    "content",
    ["not json", "[]", '{"entries": [1]}', '{"entries": [1], "criteria": {"before": {"AC9": 3}, "after": {}}}'],
    ids=["not-json", "not-an-object", "no-criteria", "word-not-a-string"],
)
def test_a_malformed_adapted_criteria_file_refuses_before_any_write_and_is_left_as_it_was(content, lore, tmp_path):
    written_world(lore)
    run = make_run(tmp_path, "run")
    (run / "adapted-criteria.json").write_text(content)

    refused_with("adapted-criteria-unreadable", lore, tmp_path, [keep("alpha")], run_dirs=[run])

    assert (run / "adapted-criteria.json").read_text() == content


def edit_after_write(lore, record, edited):
    """A runner that lets the first successful label write to `record` land, then has someone else edit the record
    before the caller reads it again; `edited` collects the revision that edit produced."""

    def runner(argv, stdin=None):
        done = lore(argv, stdin)
        if not edited and done.returncode == 0 and argv[:3] == ["record", "update", record] and "--label" in argv:
            shown = json.loads(lore._run_real(["record", "show", "--json", record], None).stdout)
            moved = shown["body"] + "\nsomeone else\n"
            lore._run_real(["record", "update", record, "--base", shown["revision"]], moved)
            edited.append(json.loads(lore._run_real(["record", "show", "--json", record], None).stdout)["revision"])
        return done

    return runner


def test_an_edit_that_lands_just_after_the_adapts_own_parent_write_is_not_accepted_as_the_adapts_revision(
    lore, tmp_path
):
    written_world(lore)
    run = make_run(tmp_path, "run")
    edited: list[str] = []
    runner = edit_after_write(lore, "task/the-slice", edited)
    got = sa.plan_adaptation(runner, "the-spec", "the-slice", [1])

    with pytest.raises(Refusal):
        sa.apply_adaptation(
            runner, got, revision_file(tmp_path, [keep("alpha")]), [run], [1], log_dir=log_dir_of(tmp_path)
        )

    held = json.loads((run / "adapted-revisions.json").read_text()) if (run / "adapted-revisions.json").exists() else []
    assert edited and edited[0] not in held


def edit_record(lore, record_id, suffix):
    shown = json.loads(lore(["record", "show", "--json", record_id]).stdout)
    done = lore(["record", "update", record_id, "--base", shown["revision"]], shown["body"] + suffix)
    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize(
    ("record", "code"),
    [("task/alpha", "stale-task"), ("task/the-slice", "stale-parent")],
    ids=["unbuilt-task", "parent"],
)
def test_a_record_edited_between_the_plan_and_the_apply_is_stale_and_nothing_is_written(record, code, lore, tmp_path):
    seed_plan(lore, children=[("alpha", "ready"), ("bravo", "ready")])
    got = plan_after_amend(lore)
    edit_record(lore, record, "\nsomeone else\n")

    refused_with(code, lore, tmp_path, [revise("alpha"), keep("bravo")], got)

    assert "craft/adapted-entries" not in sidecar_of(lore, "task/the-slice")["labels"]
    assert body_of(lore, record).endswith("\nsomeone else\n")


def test_a_rerun_after_a_kill_still_resumes_when_only_the_adapts_own_writes_moved_the_records(lore, tmp_path):
    seed_plan(lore, children=[("alpha", "ready"), ("bravo", "ready")])
    got = plan_after_amend(lore)
    tasks = [revise("alpha"), revise("bravo", delivers="Bravo changed.")]
    lore.inject(lambda argv, stdin: argv[:3] == ["record", "update", "task/the-slice"] and "--label" in argv,
                returncode=1, stderr="boom")
    with pytest.raises(Refusal):
        apply_to(lore, tmp_path, tasks, got)
    lore._injections.clear()

    apply_to(lore, tmp_path, tasks, got)

    assert sidecar_of(lore, "task/the-slice")["labels"]["craft/adapted-entries"] == "1"
