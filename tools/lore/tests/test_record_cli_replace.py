"""``--replace OLD NEW`` on ``lore record amend`` and ``lore record update``.

One exact-text substitution per flag, applied in order to the stored body, so a
one-line change to a record is one command with no body or diff to compose. Each
OLD must occur exactly once in the body as it stands when that substitution runs.
Every test runs the real CLI against a temp vault and reads back what landed on disk.
"""

from __future__ import annotations

import pytest

from conftest import make_vault as _make_vault, run_cli as _run
from test_record_cli_amend import BODY, _amend, _body, _create, _sidecar, _snapshot
from test_record_cli_amend_criteria import _spec


def _replace_flags(*pairs):
    flags = []
    for old, new in pairs:
        flags += ["--replace", old, new]
    return flags


def _update(vault, state, rid, *flags, stdin_text=""):
    return _run(["record", "update", rid, *flags], vault=vault, state_dir=state, stdin_text=stdin_text)


def _refused(vault, r, before, *needles):
    assert r.returncode != 0, r.stdout
    assert "Traceback" not in r.stderr
    for needle in needles:
        assert needle in r.stderr, r.stderr
    assert _snapshot(vault) == before


@pytest.fixture
def decision(tmp_path):
    vault, state = _make_vault(tmp_path)
    rid = _create(vault, state, "decision", "A Decision", status="active")
    return vault, state, rid


def test_amend_replace_changes_one_line_of_an_active_decision_and_records_it(decision):
    vault, state, rid = decision
    r = _amend(vault, state, rid, "", base=None, extra=_replace_flags(("line two", "line 2")))
    assert r.returncode == 0, r.stderr
    assert _body(vault, rid) == BODY.replace("line two", "line 2")
    [entry] = _sidecar(vault, rid)["change-history"]
    assert "-line two" in entry["diff"] and "+line 2" in entry["diff"]
    assert entry["reason"] == "fix wording"


def test_replacements_apply_in_order_each_to_the_result_of_the_last(decision):
    vault, state, rid = decision
    r = _amend(vault, state, rid, "", base=None,
               extra=_replace_flags(("line two", "line X"), ("line X", "line Y")))
    assert r.returncode == 0, r.stderr
    assert _body(vault, rid) == BODY.replace("line two", "line Y")


@pytest.mark.parametrize("old, needle", [("line nine", "not found"), ("line", "3 times")])
def test_text_that_does_not_occur_exactly_once_is_refused_writing_nothing(decision, old, needle):
    vault, state, rid = decision
    before = _snapshot(vault)
    r = _amend(vault, state, rid, "", base=None, extra=_replace_flags((old, "x")))
    _refused(vault, r, before, "--replace", needle, "nothing was written")


def test_replace_with_a_body_on_stdin_is_refused(decision):
    vault, state, rid = decision
    before = _snapshot(vault)
    r = _amend(vault, state, rid, BODY + "more\n", base=None,
               extra=_replace_flags(("line two", "x")))
    _refused(vault, r, before, "--replace", "stdin")


def test_replace_with_diff_is_refused(decision):
    vault, state, rid = decision
    before = _snapshot(vault)
    r = _amend(vault, state, rid, "", diff=True, extra=_replace_flags(("line two", "x")))
    _refused(vault, r, before, "--replace", "--diff")


def test_amend_replace_rewording_a_settled_criterion_still_needs_its_answer(tmp_path):
    vault, state = _make_vault(tmp_path)
    rid = _create(vault, state, "spec", "A Spec", status="ready", body=_spec(range(1, 4)))
    flags = _replace_flags(("criterion number 2 text", "criterion two, broader"))
    before = _snapshot(vault)
    _refused(vault, _amend(vault, state, rid, "", base=None, extra=flags), before, "--same-meaning AC2")
    r = _amend(vault, state, rid, "", base=None, extra=[*flags, "--reopen", "AC2"])
    assert r.returncode == 0, r.stderr
    assert "criterion two, broader" in _body(vault, rid)


def test_update_replace_edits_an_open_task_in_place(tmp_path):
    vault, state = _make_vault(tmp_path)
    rid = _create(vault, state, "task", "A Task", status="open", body="# T\n\nold step\n")
    r = _update(vault, state, rid, *_replace_flags(("old step", "new step")))
    assert r.returncode == 0, r.stderr
    assert _body(vault, rid) == "# T\n\nnew step\n"


def test_update_replace_not_found_is_refused_writing_nothing(tmp_path):
    vault, state = _make_vault(tmp_path)
    rid = _create(vault, state, "task", "A Task", status="open", body="# T\n\nold step\n")
    before = _snapshot(vault)
    r = _update(vault, state, rid, *_replace_flags(("missing", "x")))
    _refused(vault, r, before, "--replace", "not found")
