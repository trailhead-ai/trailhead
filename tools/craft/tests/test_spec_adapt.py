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
