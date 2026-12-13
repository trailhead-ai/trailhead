"""Rewording a criterion of a settled spec: the editor says whether its meaning changed.

A spec past draft may have slices, tasks and checks linked to its criteria by
number. An amend that rewords such a criterion must say, per criterion, either
``--same-meaning ACn`` (the links still hold; recorded as ``kept``) or
``--reopen ACn`` (the meaning changed; coverage is voided). A change confined to
whitespace, punctuation or letter case is not a reword. Every test runs the real
CLI against a temp vault and reads back what landed on disk.
"""

from __future__ import annotations

import pytest

from conftest import make_vault as _make_vault
from test_record_cli_amend import _amend, _body, _create, _sidecar, _snapshot
from test_record_cli_amend_criteria import _ac
from test_record_criteria import slice_line as _slice

from lore.record.criteria import criteria_state

LEDGER = (_slice("a", covers=["AC1", "AC2"]),)


def _spec(edits=None):
    edits = edits or {}
    bullets = "\n".join(_ac(n, edits.get(n)) for n in (1, 2, 3))
    return (
        f"# Spec\n\nintro\n\n## Acceptance Criteria\n\n{bullets}\n"
        "\n## Slices\n\n" + "\n".join(LEDGER) + "\n"
    )


def _make(tmp_path, status="ready"):
    vault, state = _make_vault(tmp_path)
    rid = _create(vault, state, "spec", "A Spec", status=status, body=_spec())
    return vault, state, rid


def _refused(vault, r, before, *needles):
    assert r.returncode != 0, r.stdout
    assert "Traceback" not in r.stderr
    for needle in needles:
        assert needle in r.stderr, r.stderr
    assert "nothing was written" in r.stderr
    assert _snapshot(vault) == before


REWORDED = {2: "criterion number 2 text, and timestamps too"}


@pytest.mark.parametrize("status", ["ready", "planned", "complete"])
def test_rewording_a_settled_criterion_without_saying_is_refused_naming_both_answers(
    tmp_path, status
):
    vault, state, rid = _make(tmp_path, status)
    before = _snapshot(vault)
    r = _amend(vault, state, rid, _spec(REWORDED))
    _refused(vault, r, before, "AC2", "--same-meaning AC2", "--reopen AC2")


def test_rewording_a_draft_criterion_needs_no_answer(tmp_path):
    vault, state, rid = _make(tmp_path, "draft")
    r = _amend(vault, state, rid, _spec(REWORDED))
    assert r.returncode == 0, r.stderr
    [entry] = _sidecar(vault, rid)["change-history"]
    assert "criteria" not in entry


def test_same_meaning_writes_the_reword_and_records_the_criterion_as_kept(tmp_path):
    vault, state, rid = _make(tmp_path)
    r = _amend(vault, state, rid, _spec(REWORDED), extra=["--same-meaning", "AC2"])
    assert r.returncode == 0, r.stderr
    assert "and timestamps too" in _body(vault, rid)
    [entry] = _sidecar(vault, rid)["change-history"]
    assert entry["criteria"] == {"kept": ["AC2"]}
    assert "kept criteria: AC2" in r.stdout


def test_a_kept_criterion_keeps_its_coverage_and_a_reopened_one_loses_it(tmp_path):
    vault, state, rid = _make(tmp_path)
    assert _amend(vault, state, rid, _spec(REWORDED), extra=["--same-meaning", "AC2"]).returncode == 0
    r = _amend(vault, state, rid, _spec({**REWORDED, 1: "criterion one, now different"}),
               extra=["--reopen", "AC1"])
    assert r.returncode == 0, r.stderr
    marks = criteria_state(_body(vault, rid), _sidecar(vault, rid)["change-history"])
    assert marks["reopened"] == {"AC1": ["a"]}


@pytest.mark.parametrize(
    "variant",
    [
        "criterion  number 2   text",
        "Criterion number 2 text.",
        "criterion number 2 text;",
    ],
)
def test_a_whitespace_punctuation_or_case_change_is_not_a_reword(tmp_path, variant):
    vault, state, rid = _make(tmp_path)
    r = _amend(vault, state, rid, _spec({2: variant}))
    assert r.returncode == 0, r.stderr
    [entry] = _sidecar(vault, rid)["change-history"]
    assert "criteria" not in entry


def test_only_the_reworded_criterion_left_unanswered_is_named(tmp_path):
    vault, state, rid = _make(tmp_path)
    before = _snapshot(vault)
    r = _amend(vault, state, rid, _spec({**REWORDED, 3: "a different third criterion"}),
               extra=["--same-meaning", "AC2"])
    _refused(vault, r, before, "--same-meaning AC3")
    assert "--same-meaning AC2 or" not in r.stderr


def test_same_meaning_on_a_criterion_the_amend_does_not_reword_is_refused(tmp_path):
    vault, state, rid = _make(tmp_path)
    before = _snapshot(vault)
    r = _amend(vault, state, rid, _spec(REWORDED),
               extra=["--same-meaning", "AC2", "--same-meaning", "AC3"])
    _refused(vault, r, before, "AC3", "not reworded")


def test_same_meaning_and_reopen_on_one_criterion_is_refused(tmp_path):
    vault, state, rid = _make(tmp_path)
    before = _snapshot(vault)
    r = _amend(vault, state, rid, _spec(REWORDED),
               extra=["--same-meaning", "AC2", "--reopen", "AC2"])
    _refused(vault, r, before, "AC2", "choose one")


def test_same_meaning_on_a_non_spec_record_is_refused(tmp_path):
    vault, state = _make_vault(tmp_path)
    rid = _create(vault, state, "decision", "A Decision", status="active")
    before = _snapshot(vault)
    r = _amend(vault, state, rid, "# Decision\n\nchanged\n", extra=["--same-meaning", "AC1"])
    _refused(vault, r, before, "--same-meaning", "spec")
