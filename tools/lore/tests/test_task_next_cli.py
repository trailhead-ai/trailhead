"""Contract tests for ``lore task next``: the one record to do next in a scope.

Outpost's In flight tab works out the same answer in the browser. The rule cases
below mirror the ones its own tests hold it to (``web/src/lib/__tests__/inFlight.test.ts``
in the Outpost repository), so a change to the rule has to be made in both places.
"""
from __future__ import annotations

import json

import pytest

from conftest import make_vault as _make_vault, run_cli as _run


def _write_records(vault, records):
    """Write each ``{"kind/name": sidecar fields}`` record to *vault*."""
    for ref, fields in records.items():
        kind, _, name = ref.partition("/")
        sidecar = {
            "kind": kind, "title": f"Title of {name}",
            "status": "ready" if kind == "spec" else "open", **fields,
        }
        (vault / kind).mkdir(exist_ok=True)
        (vault / kind / f"{name}.json").write_text(json.dumps(sidecar), encoding="utf-8")
        (vault / kind / f"{name}.md").write_text("body\n", encoding="utf-8")


def _under(parent, **fields):
    return {"parent": parent, **fields}


def _order(*refs):
    return {"child-order": list(refs)}


def _waiting(depends_on, *others, kind="task"):
    """A scope whose first record waits on *depends_on* and whose second is free."""
    records = {
        "spec/s": _order(f"{kind}/a", "task/b"),
        f"{kind}/a": _under("spec/s", **{"depends-on": [depends_on]}),
        "task/b": _under("spec/s"),
    }
    for ref, status in others:
        records[ref] = _under("spec/elsewhere", status=status)
    return records


CASES = {
    "the parent's order decides, and an entry that moved away is ignored": (
        {
            "spec/s": _order("task/moved", "task/c", "task/a"),
            "task/a": _under("spec/s"), "task/c": _under("spec/s"), "task/moved": {},
        },
        "task/c",
    ),
    "children the order does not name come last": (
        {"spec/s": _order("task/z"), "task/a": _under("spec/s"), "task/z": _under("spec/s")},
        "task/z",
    ),
    "children no order names go by name": (
        {"spec/s": {}, "spec/b": _under("spec/s"), "task/a": _under("spec/s")},
        "task/a",
    ),
    "finished and in-progress records are passed over, going into a nested scope": (
        {
            "spec/s": _order("task/a", "task/b", "spec/c", "task/d"),
            "task/a": _under("spec/s", status="done"),
            "task/b": _under("spec/s", status="in-progress"),
            "spec/c": _under("spec/s"),
            "task/c1": _under("spec/c", status="done"),
            "task/c2": _under("spec/c"),
            "task/d": _under("spec/s"),
        },
        "task/c2",
    ),
    "a complete spec is passed over, and a blocked task is not": (
        {
            "spec/s": _order("spec/a", "task/b"),
            "spec/a": _under("spec/s", status="complete"),
            "task/b": _under("spec/s", status="blocked"),
        },
        "task/b",
    ),
    "waiting on an open task": (_waiting("dep", ("task/dep", "open")), "task/b"),
    "waiting on a task in progress": (_waiting("dep", ("task/dep", "in-progress")), "task/b"),
    "a done dependency holds nothing back": (_waiting("dep", ("task/dep", "done")), "task/a"),
    "a dropped dependency holds nothing back": (_waiting("dep", ("task/dep", "dropped")), "task/a"),
    "waiting on a record lore does not have": (_waiting("dep"), "task/b"),
    "a stage of another spec waits for that spec to finish": (
        _waiting("spec/dep@ready", ("spec/dep", "ready"), kind="spec"), "task/b",
    ),
    "a stage of a finished spec holds nothing back": (
        _waiting("spec/dep@ready", ("spec/dep", "complete"), kind="spec"), "spec/a",
    ),
    "a dependency on a decision record is ignored": (_waiting("adr/dep", kind="spec"), "spec/a"),
    "a dropped child and everything beneath it are passed over": (
        {
            "spec/s": _order("spec/a", "task/b"),
            "spec/a": _under("spec/s", status="dropped"),
            "task/a1": _under("spec/a"),
            "task/b": _under("spec/s"),
        },
        "task/b",
    ),
    "a record whose only child is superseded counts as having none": (
        {
            "spec/s": {}, "spec/a": _under("spec/s"),
            "task/a1": _under("spec/a", status="superseded"),
        },
        "spec/a",
    ),
    "work still in progress beneath a dropped child keeps its parent in progress": (
        {
            "spec/s": _order("spec/a", "task/b"),
            "spec/a": _under("spec/s"),
            "spec/dropped": _under("spec/a", status="dropped"),
            "task/moving": _under("spec/dropped", status="in-progress"),
            "task/b": _under("spec/s"),
        },
        "task/b",
    ),
    "a record with children is never next, even when nothing beneath it qualifies": (
        {"spec/s": {}, "spec/a": _under("spec/s"), "task/a1": _under("spec/a", status="done")},
        None,
    ),
    "a scope with nothing beneath it has none": ({"spec/s": {}}, None),
    "a dropped scope has none, whatever is left beneath it": (
        {"spec/s": {"status": "dropped"}, "task/a": _under("spec/s")}, None,
    ),
    "records that parent each other in a loop still get an answer": (
        {"spec/s": _under("task/a"), "task/a": _under("spec/s")}, "task/a",
    ),
}


@pytest.mark.parametrize(("records", "expected"), CASES.values(), ids=CASES.keys())
def test_next_is_the_first_record_in_order_that_can_be_started(tmp_path, records, expected):
    vault, state = _make_vault(tmp_path)
    _write_records(vault, records)

    r = _run(["task", "next", "spec/s", "--json"], vault=vault, state_dir=state)

    assert r.returncode == 0, r.stderr
    if expected is None:
        assert json.loads(r.stdout) == {"next": None}
    else:
        kind, _, name = expected.partition("/")
        assert json.loads(r.stdout) == {
            "next": {
                "kind": kind, "name": name, "title": f"Title of {name}",
                "status": records[expected].get("status", "ready" if kind == "spec" else "open"),
            }
        }


@pytest.mark.parametrize(
    ("child_status", "line"),
    [("open", "task/child [open]"), ("done", "nothing is next in task/scope")],
)
def test_a_task_scope_named_bare_prints_its_next_record_or_says_there_is_none(
    tmp_path, child_status, line
):
    vault, state = _make_vault(tmp_path)
    _write_records(vault, {"task/scope": {}, "task/child": _under("scope", status=child_status)})

    r = _run(["task", "next", "scope"], vault=vault, state_dir=state)

    assert (r.returncode, r.stdout.strip()) == (0, line), r.stderr


@pytest.mark.parametrize("broken", ["spec/s", "task/a"])
def test_a_record_that_cannot_be_read_is_an_error_and_not_an_empty_answer(tmp_path, broken):
    vault, state = _make_vault(tmp_path)
    _write_records(vault, {"spec/s": {}, "task/a": _under("spec/s")})
    (vault / f"{broken}.json").write_text("{", encoding="utf-8")

    r = _run(["task", "next", "spec/s", "--json"], vault=vault, state_dir=state)

    assert r.returncode != 0
    assert r.stdout == ""
    assert f"{broken}.json" in r.stderr
