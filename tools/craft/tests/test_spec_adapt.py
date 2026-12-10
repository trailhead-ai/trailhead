"""spec_adapt.py: reads the spec amends an in-flight slice parent has not yet adapted to.

Every test drives the script's `main` (or its library functions) with an in-process `LoreRunner` over a real
vault, and amends the spec through the real `lore record amend`. No command here writes a record: the tests that
say so compare each record's revision and sidecar before and after.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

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
    done = lore(
        ["record", "amend", "spec/the-spec", "--reason", reason, "--initiated-by", by, "--base", shown["revision"]],
        spec_body(criteria),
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
    amend(lore, {**CRITERIA, "AC1": "First thing changed. *Verified by: automated assertion.*", "AC3": "Third differs. *Verified by: manual check.*"})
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
    seed_spec(lore, "the-spec", spec_body({**CRITERIA, "AC2": "Second thing works,\n  and stays up. *Verified by: manual check.*"}))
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


@pytest.mark.parametrize("entries", ["0", "-1", "x", "1.5", "1,,2", "01"], ids=["zero", "negative", "word", "float", "empty-part", "leading-zero"])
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
    assert sa.ADAPTED_LABEL == "craft/adapted-entries"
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
    assert (got.covers_edit, got.observation_lines_to_drop, got.nothing_left, got.needs_worker) == (None, [], False, False)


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
    planted = lore(["record", "update", "task/alpha", "--base", revision], CHILD_BODY.format(name="alpha") + f"\nkey {secret}\n")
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
