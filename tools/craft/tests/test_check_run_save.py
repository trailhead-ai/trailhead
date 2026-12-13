"""check_run_save.py: saves one operator answer to one waiting pending check during a check run.

Every test calls `save` with an in-process real lore (`LoreRunner`) over a real spec holding a
ledger and a `## Waiting` section, and asserts on what the vault holds afterwards. The writer is a
sibling of `checklist_answer.py` (a new subject: it takes what was shown instead of a revision, and
saves `closed`), so its cases live here and reuse that file's spec builders.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from _amend_answers import same_meaning_flags
from test_checklist_answer import (
    SECRET,
    SLICE,
    TODAY,
    World,
    inject_write,
    make_shared,
    pending,
    spec_body,
)

_SCRIPTS = Path(__file__).resolve().parents[1] / "plugins" / "craft" / "scripts"
sys.path.insert(0, str(_SCRIPTS))

import check_run_save as crs  # noqa: E402
import waiting  # noqa: E402
import waiting_gate  # noqa: E402

CRITERION_WORDS = {
    "AC1": "The first thing works.",
    "AC2": "The banner shows the count.",
    "AC3": "The report opens in the app.",
    "AC4": "The export is named by date.",
}
SHOWN = crs.Shown("waiting", CRITERION_WORDS["AC2"], "the banner shows 3", "open the app")


def shown_for(cid):
    return SHOWN._replace(criterion_words=CRITERION_WORDS[cid])
CLOSE_REASON = "closed on the operator's word on the check list"


@pytest.fixture
def world(monkeypatch, tmp_path):
    monkeypatch.setenv(waiting_gate.TODAY_ENV, TODAY)
    return World(tmp_path)


def save(world, *, cid="AC2", slice_=SLICE, answer="failed", notes="the banner showed 2", shown=None, runner=None,
         spec=None):
    world.lore.calls.clear()
    return crs.save(runner or world.lore, world.vault, spec or world.spec, (cid, slice_), shown or shown_for(cid),
                    answer, notes)


def amends(world):
    return [argv for argv in world.writes() if argv[:2] == ["record", "amend"]]


def updates(world):
    return [argv for argv in world.writes() if argv[:2] == ["record", "update"]]


class Racing:
    """A runner that makes an out-of-band change to the spec just before each of the first `times`
    writes, as a second session saving between this one's read and its write. `edit(world, n)` makes
    the nth change."""

    def __init__(self, world, edit, times=1):
        self.world, self.edit, self.times, self.made = world, edit, times, 0

    def __call__(self, argv, stdin=None):
        if self.made < self.times and argv[:2] in (["record", "update"], ["record", "amend"]) and "--help" not in argv:
            self.made += 1
            self.edit(self.world, self.made)
        return self.world.lore(argv, stdin=stdin)


def unrelated_edit(world, n):
    """Another session adds a pending check for another slice: a change the frozen spec's plain update allows."""
    world.edit(lambda body: body.rstrip("\n") + "\n\n" + pending("AC1", slice_=f"other{n}"))


def _in_block(body, cid, old, new):
    head, block = body.split(f"- **{cid}.** pending check", 1)
    return head + f"- **{cid}.** pending check" + block.replace(old, new, 1)


def edit_check(world, n):
    world.edit(lambda body: _in_block(body, "AC2", "  - check: the banner shows 3", "  - check: the banner shows 4"))


def edit_how(world, n):
    world.edit(lambda body: _in_block(body, "AC2", "  - how: open the app", "  - how: open the web page"))


def edit_words(world, n):
    """The criterion's own words are authored content, changed only by an amend."""
    shown = world.show()
    body = shown["body"].replace("The banner shows the count.", "The banner shows the total.", 1)
    done = world.lore(["record", "amend", world.spec, "--vault", world.vault, "--initiated-by", "operator",
                       "--reason", "reword", "--base", shown["revision"], *same_meaning_flags(shown["body"], body)],
                      body)
    world.lore.calls.pop()
    assert done.returncode == 0, done.stderr


# --- saving -------------------------------------------------------------------


def test_a_closed_answer_appends_the_closed_line_and_closes_the_criterion_in_one_write(world):
    res = save(world, answer="closed", notes="")

    assert (res.saved, res.code, res.line) == (True, None, "saved: AC2 closed")
    assert world.entry("AC2").history[-1] == (TODAY, "closed", waiting.CLOSED_WORDING)
    assert world.criteria()[0]["closed"] == ["AC2"]
    assert [argv[:2] for argv in world.writes()] == [["record", "amend"]]
    assert world.candidate_set()["closed"] == "AC2"


@pytest.mark.parametrize(
    "notes, expected_words",
    [
        ("", "closed without being checked"),
        ("  \n ", "closed without being checked"),
        ("the feature was dropped", "closed without being checked — the feature was dropped"),
    ],
)
def test_the_closed_line_ends_with_the_reason_when_one_was_given_and_with_the_wording_when_none_was(
    world, notes, expected_words
):
    res = save(world, answer="closed", notes=notes)

    assert res.saved, res
    assert world.entry("AC2").history[-1] == (TODAY, "closed", expected_words)


def test_a_passed_answer_saves_with_its_note_and_closes_the_criterion_with_no_confirmation(world):
    res = save(world, answer="passed", notes="saw 3 on the banner")

    assert (res.saved, res.line) == (True, "saved: AC2 passed")
    assert world.entry("AC2").history[-1] == (TODAY, "passed", "saw 3 on the banner")
    assert world.criteria()[0]["closed"] == ["AC2"]
    assert [argv[:2] for argv in world.writes()] == [["record", "amend"]]


def test_a_passed_answer_with_no_note_records_the_default_note(world):
    res = save(world, answer="passed", notes=" ")
    assert res.saved, res
    assert world.entry("AC2").history[-1] == (TODAY, "passed", "passed on the check list (no note)")


def test_a_failed_answer_appends_the_line_with_update_and_returns_the_criterion_to_the_candidates(world):
    res = save(world, answer="failed", notes="the banner showed 2, not 3")

    assert (res.saved, res.line) == (True, "saved: AC2 failed")
    assert world.entry("AC2").history[-1] == (TODAY, "failed", "the banner showed 2, not 3")
    assert "AC2" in world.candidate_set()["candidates"].split(", ")
    assert [argv[:2] for argv in world.writes()] == [["record", "update"]]


def test_the_close_reason_for_a_closed_answer_is_fixed_text_and_the_close_is_the_entrys_own_criterion(world):
    save(world, answer="closed", notes="a reason the operator typed")

    (argv,) = amends(world)
    assert argv[argv.index("--close") + 1] == "AC2"
    assert argv[argv.index("--reason") + 1] == CLOSE_REASON
    assert argv[argv.index("--initiated-by") + 1] == "operator"


def test_a_close_is_accepted_on_a_spec_whose_history_already_carries_a_close(world):
    first = save(world, cid="AC2", answer="passed", notes="ok")
    second = save(world, cid="AC1", answer="closed", notes="")

    assert (first.saved, second.saved) == (True, True), (first, second)
    assert world.criteria()[0]["closed"] == ["AC1", "AC2"]


@pytest.mark.parametrize("answer", ["passed", "failed", "closed"])
def test_an_unclassified_check_is_answered_without_a_class_and_never_classified(world, answer):
    assert world.entry("AC1").class_word is None

    res = save(world, cid="AC1", answer=answer, notes="because")

    assert res.saved, res
    entry = world.entry("AC1")
    assert (entry.history[-1][1], entry.class_word) == (answer, None)
    assert "  - class:" not in world.body.split("- **AC1.**")[1].split("- **AC2.**")[0]


# --- two pending checks on one criterion --------------------------------------


@pytest.mark.parametrize(
    "first, second", [("passed", "closed"), ("closed", "passed"), ("passed", "passed"), ("closed", "closed")]
)
def test_the_second_check_on_an_already_closed_criterion_saves_its_own_line_without_a_second_close(
    tmp_path, monkeypatch, first, second
):
    monkeypatch.setenv(waiting_gate.TODAY_ENV, TODAY)
    twin = World(tmp_path, entries=(pending("AC2"), pending("AC2", slice_="second")))
    assert save(twin, answer=first, notes="one").saved

    res = save(twin, slice_="second", answer=second, notes="two")

    assert (res.saved, res.line) == (True, f"saved: AC2 {second}")
    assert [argv[:2] for argv in twin.writes()] == [["record", "update"]]
    assert twin.entry("AC2", "second").history[-1][1] == second
    assert twin.entry("AC2", SLICE).history[-1][1] == first
    assert twin.criteria()[0]["closed"] == ["AC2"]


def test_a_close_another_session_made_after_the_read_still_saves_the_answer_as_history_only(world):
    def racing_runner(argv, stdin=None):
        if argv[:2] == ["record", "amend"] and "--help" not in argv and not racing_runner.done:
            racing_runner.done = True
            other = world.show()
            done = world.lore(["record", "amend", world.spec, "--vault", world.vault, "--close", "AC2",
                               "--initiated-by", "operator", "--reason", "other session",
                               "--base", other["revision"]], other["body"])
            assert done.returncode == 0, done.stderr
        return world.lore(argv, stdin=stdin)

    racing_runner.done = False

    res = save(world, answer="passed", notes="saw 3", runner=racing_runner)

    assert (res.saved, res.code) == (True, None), res
    assert world.entry("AC2").history[-1] == (TODAY, "passed", "saw 3")
    assert world.criteria()[0]["closed"] == ["AC2"]


# --- an answer is refused only when the check changed -------------------------


def test_an_unrelated_edit_made_between_the_read_and_the_write_is_carried_through_and_the_answer_saved(world):
    racing = Racing(world, unrelated_edit)

    res = save(world, answer="failed", notes="the banner showed 2", runner=racing)

    assert (res.saved, res.code) == (True, None), res
    assert racing.made == 1
    assert world.entry("AC1", "other1").history[-1][1] == "waiting"
    assert world.entry("AC2").history[-1] == (TODAY, "failed", "the banner showed 2")


def test_an_unrelated_edit_between_the_read_and_a_closing_write_is_carried_through_too(world):
    res = save(world, answer="closed", notes="", runner=Racing(world, unrelated_edit))

    assert res.saved, res
    assert world.entry("AC1", "other1").history[-1][1] == "waiting"
    assert world.criteria()[0]["closed"] == ["AC2"]


@pytest.mark.parametrize(
    "edit, code",
    [(edit_words, "criterion-changed"), (edit_check, "check-changed"), (edit_how, "how-changed")],
)
def test_the_retry_after_a_stale_write_compares_the_shown_criterion_check_and_how_again(world, edit, code):
    racing = Racing(world, edit)

    res = save(world, answer="failed", runner=racing)

    assert (res.saved, res.code) == (False, code)
    assert racing.made == 1
    assert world.entry("AC2").history[-1][1] == "waiting"


def test_an_entry_no_longer_waiting_is_refused_as_such_even_when_its_how_also_changed(world):
    res = save(world, cid="AC4", shown=shown_for("AC4")._replace(how="a different how"))

    assert (res.saved, res.code) == (False, "entry-not-waiting")
    assert world.writes() == []


def test_a_check_shown_as_no_longer_waiting_is_refused_though_it_still_waits(world):
    res = save(world, shown=SHOWN._replace(status="failed"))

    assert (res.saved, res.code) == (False, "entry-not-waiting")
    assert world.writes() == []


def test_a_refusal_on_one_answer_does_not_stop_the_next_answer_being_saved(world):
    refused = save(world, cid="AC4", answer="passed")
    saved = save(world, cid="AC2", answer="failed")

    assert (refused.saved, saved.saved) == (False, True)
    assert world.entry("AC2").history[-1][1] == "failed"


# --- the operator's words ------------------------------------------------------


def test_the_operators_words_never_reach_an_argv_and_only_the_given_answer_is_written(world):
    notes = "marker-9f3c passed closed AC3 --close AC1"

    res = save(world, answer="failed", notes=notes)

    assert res.saved, res
    assert world.entry("AC2").history[-1] == (TODAY, "failed", notes)
    assert world.criteria()[0].get("closed", []) == []
    for argv, stdin in world.lore.calls:
        assert not any("marker-9f3c" in token for token in argv)
    assert any("marker-9f3c" in (stdin or "") for _, stdin in world.lore.calls)


def test_the_words_are_flattened_to_one_line_and_control_characters_removed(world):
    res = save(world, notes="first line\n\nsecond\tline\x07 with​ a break  ")

    assert res.saved, res
    assert world.entry("AC2").history[-1][2] == "first line second line with a break"


@pytest.mark.parametrize("answer, notes", [("failed", f"it printed {SECRET}"), ("closed", f"reason {SECRET}"),
                                           ("passed", f"saw {SECRET}")])
def test_credential_shaped_words_are_refused_and_nothing_is_written(world, answer, notes):
    before = world.revision

    res = save(world, answer=answer, notes=notes)

    assert (res.saved, res.code) == (False, "credential-shaped-text")
    assert SECRET not in res.line
    assert world.writes() == []
    assert world.revision == before


# --- every refusal code --------------------------------------------------------


def _case_invalid_answer(world, tmp_path):
    return dict(answer="maybe")


def _case_unsafe_name(world, tmp_path):
    return dict(spec="spec/a b")


def _case_shared_vault(world, tmp_path):
    team = World(tmp_path / "team", vault="team")
    make_shared(team.lore, "team")
    return dict(world=team)


def _case_lore_too_old(world, tmp_path):
    world.lore.inject(["record", "update", "--help"], returncode=0, stdout="usage: update")
    return {}


def _case_spec_unreadable(world, tmp_path):
    world.lore.inject(["record", "show"], raises=FileNotFoundError())
    return {}


def _case_malformed_section(world, tmp_path):
    broken = World(tmp_path / "broken", body=spec_body(pending("AC2")) + "\nloose prose in the section\n")
    return dict(world=broken)


def _case_entry_not_found(world, tmp_path):
    return dict(cid="AC9", shown=SHOWN)


def _case_entry_not_waiting(world, tmp_path):
    return dict(cid="AC4")


def _case_criterion_changed(world, tmp_path):
    edit_words(world, 0)
    return {}


def _case_check_changed(world, tmp_path):
    edit_check(world, 0)
    return {}


def _case_how_changed(world, tmp_path):
    edit_how(world, 0)
    return {}


def _case_words_required(world, tmp_path):
    return dict(answer="failed", notes=" \n ")


def _case_close_refused(world, tmp_path):
    return dict(cid="AC3", answer="passed")


def _case_write_failed(world, tmp_path):
    inject_write(world.lore, ["record", "update"], returncode=1, stderr="boom")
    return {}


def _case_stale(world, tmp_path):
    return dict(runner=Racing(world, unrelated_edit, times=99))


CASES = {
    "invalid-answer": _case_invalid_answer,
    "unsafe-name": _case_unsafe_name,
    "shared-vault": _case_shared_vault,
    "lore-too-old": _case_lore_too_old,
    "spec-unreadable": _case_spec_unreadable,
    "malformed-section": _case_malformed_section,
    "entry-not-found": _case_entry_not_found,
    "entry-not-waiting": _case_entry_not_waiting,
    "criterion-changed": _case_criterion_changed,
    "check-changed": _case_check_changed,
    "how-changed": _case_how_changed,
    "words-required": _case_words_required,
    "close-refused": _case_close_refused,
    "write-failed": _case_write_failed,
    "stale": _case_stale,
}


def test_a_case_provokes_every_refusal_code_the_writer_names_of_its_own():  # inert-gate: allow completeness check: every own refusal code has a provoking case above  # noqa: E501
    assert set(CASES) == set(crs.OWN_CODES)
    assert set(crs.OWN_CODES) <= set(crs.REASON_CODES)
    assert "credential-shaped-text" in crs.REASON_CODES


@pytest.mark.parametrize("code", sorted(CASES))
def test_each_refusal_code_is_provoked_by_its_own_case_and_leaves_no_write_behind(world, tmp_path, code):
    kwargs = CASES[code](world, tmp_path)
    target = kwargs.pop("world", world)
    before = target.revision if code not in {"unsafe-name", "spec-unreadable", "lore-too-old", "shared-vault"} else None

    res = save(target, **kwargs)

    assert (res.saved, res.code) == (False, code), res
    assert res.code in crs.REASON_CODES
    assert res.line.startswith("refused: ")
    assert "\n" not in res.line
    if code in {"criterion-changed", "check-changed", "how-changed"}:
        assert res.line.startswith(f"refused: AC2 {code}")
    if code == "entry-not-waiting":
        assert "latest status 'failed'" in res.line
    if code in {"entry-not-found", "entry-not-waiting", "criterion-changed", "check-changed", "how-changed",
                "words-required", "close-refused", "malformed-section", "invalid-answer"}:
        assert target.revision == before
    if code not in {"close-refused", "write-failed", "stale"}:
        assert target.writes() == []
    if code == "unsafe-name":
        assert target.lore.calls == []


def test_a_write_that_fails_in_lore_never_prints_lores_own_text_in_the_result(world):
    inject_write(world.lore, ["record", "update"], returncode=1, stderr="SECRET-LORE-TEXT")

    res = save(world)

    assert (res.saved, res.code) == (False, "write-failed")
    assert "SECRET-LORE-TEXT" not in res.line


# --- undo: put saved checks back to waiting -------------------------------------


def undo_world(tmp_path, monkeypatch):
    monkeypatch.setenv(waiting_gate.TODAY_ENV, TODAY)
    return World(
        tmp_path,
        entries=(
            pending("AC1", check="first check on AC1"),
            pending("AC1", check="second check on AC1", slice_="second"),
            pending("AC2"),
            pending("AC3"),
        ),
    )


def undo(world, checks, *, runner=None, refuse_closed=False):
    world.lore.calls.clear()
    return crs.undo(runner or world.lore, world.vault, world.spec, checks, refuse_closed=refuse_closed)


def blockers(world, checks, *, runner=None):
    return crs.undo_blockers(runner or world.lore, world.vault, world.spec, checks)


def waiting_lines(world, cid, slice_=SLICE):
    return [h for h in world.entry(cid, slice_).history if h[1] == "waiting" and h[2] == waiting_gate.PUT_BACK_WORDS]


def save_all(world, answers):
    for cid, slice_, answer in answers:
        res = save(world, cid=cid, slice_=slice_, answer=answer, notes="because", shown=shown_for(cid)._replace(
            check=world.entry(cid, slice_).check))
        assert res.saved, res


def test_undo_puts_passed_failed_and_closed_answers_back_to_waiting_and_keeps_closed_criteria_closed(
    tmp_path, monkeypatch
):
    w = undo_world(tmp_path, monkeypatch)
    save_all(w, [("AC1", SLICE, "passed"), ("AC1", "second", "closed"), ("AC2", SLICE, "failed")])
    before = {k: w.entry(*k).history for k in (("AC1", SLICE), ("AC1", "second"), ("AC2", SLICE))}
    checks = [(("AC1", SLICE), "passed"), (("AC1", "second"), "closed"), (("AC2", SLICE), "failed")]

    results = undo(w, checks)

    assert [(r.key, r.put_back, r.code) for r in results] == [(k, True, None) for k, _ in checks]
    for (cid, slice_), history in before.items():
        entry = w.entry(cid, slice_)
        assert entry.status == "waiting"
        assert entry.history == (*history, (TODAY, "waiting", waiting_gate.PUT_BACK_WORDS))
    assert w.criteria()[0]["closed"] == ["AC1"]
    assert [argv[:2] for argv in w.writes()] == [["record", "update"]] * len(checks)


def test_undo_leaves_a_check_answered_since_as_it_is_and_still_puts_back_the_next(tmp_path, monkeypatch):
    w = undo_world(tmp_path, monkeypatch)
    save_all(w, [("AC2", SLICE, "failed"), ("AC3", SLICE, "failed")])
    before = w.entry("AC2").history

    results = undo(w, [(("AC2", SLICE), "passed"), (("AC3", SLICE), "failed")])

    assert [(r.put_back, r.code, r.rerun) for r in results] == [(False, "answered-since", False), (True, None, False)]
    assert results[0].line.startswith("refused: AC2 answered-since")
    assert results[0].code in crs.REASON_CODES
    assert w.entry("AC2").history == before
    assert w.entry("AC3").status == "waiting"


def test_undo_carries_through_a_change_made_elsewhere_between_its_read_and_its_write(tmp_path, monkeypatch):
    w = undo_world(tmp_path, monkeypatch)
    save_all(w, [("AC2", SLICE, "failed")])

    racing = Racing(w, unrelated_edit)
    (res,) = undo(w, [(("AC2", SLICE), "failed")], runner=racing)

    assert (res.put_back, res.code) == (True, None)
    assert racing.made == 1
    assert w.entry("AC1", "other1").history[-1][1] == "waiting"
    assert len(waiting_lines(w, "AC2")) == 1


def test_a_rerun_after_a_partial_undo_puts_back_the_rest_and_writes_no_second_line_to_the_first(tmp_path, monkeypatch):
    w = undo_world(tmp_path, monkeypatch)
    save_all(w, [("AC2", SLICE, "failed"), ("AC3", SLICE, "failed")])
    checks = [(("AC2", SLICE), "failed"), (("AC3", SLICE), "failed")]
    undo(w, checks[:1])

    results = undo(w, checks)

    assert [(r.put_back, r.code) for r in results] == [(True, None), (True, None)]
    assert len(waiting_lines(w, "AC2")) == 1
    assert len(waiting_lines(w, "AC3")) == 1
    assert len(w.writes()) == 1


def test_a_lore_write_failure_on_one_check_is_one_a_rerun_could_change_and_the_next_is_still_put_back(
    tmp_path, monkeypatch
):
    w = undo_world(tmp_path, monkeypatch)
    save_all(w, [("AC2", SLICE, "failed"), ("AC3", SLICE, "failed")])
    inject_write(w.lore, ["record", "update"], returncode=1, stderr="boom", times=1)

    results = undo(w, [(("AC2", SLICE), "failed"), (("AC3", SLICE), "failed")])

    assert [(r.put_back, r.code, r.rerun) for r in results] == [(False, "write-failed", True), (True, None, False)]
    assert w.entry("AC2").status == "failed"
    assert w.entry("AC3").status == "waiting"


def test_a_check_whose_entry_is_gone_is_one_a_rerun_could_not_change(tmp_path, monkeypatch):
    w = undo_world(tmp_path, monkeypatch)

    (res,) = undo(w, [(("AC4", "gone"), "failed")])

    assert (res.put_back, res.code, res.rerun) == (False, "entry-not-found", False)
    assert res.code in crs.REASON_CODES
    assert w.writes() == []


@pytest.mark.parametrize(
    "inject_on, code",
    [
        (["record", "show"], "spec-unreadable"),
        (["record", "update", "--help"], "lore-too-old"),
    ],
)
def test_a_spec_that_cannot_be_read_or_a_lore_too_old_is_one_a_rerun_could_change(
    tmp_path, monkeypatch, inject_on, code
):
    w = undo_world(tmp_path, monkeypatch)
    save_all(w, [("AC2", SLICE, "failed")])
    if code == "spec-unreadable":
        w.lore.inject(inject_on, raises=FileNotFoundError())
    else:
        w.lore.inject(inject_on, returncode=0, stdout="usage: update")

    (res,) = undo(w, [(("AC2", SLICE), "failed")])

    assert (res.put_back, res.code, res.rerun) == (False, code, True)


def test_a_spec_that_keeps_changing_is_refused_as_stale_and_one_a_rerun_could_change(tmp_path, monkeypatch):
    w = undo_world(tmp_path, monkeypatch)
    save_all(w, [("AC2", SLICE, "failed")])

    (res,) = undo(w, [(("AC2", SLICE), "failed")], runner=Racing(w, unrelated_edit, times=99))

    assert (res.put_back, res.code, res.rerun) == (False, "stale", True)


def test_the_put_back_line_is_fixed_text_and_the_operators_words_never_reach_the_undo_argv(tmp_path, monkeypatch):
    w = undo_world(tmp_path, monkeypatch)
    res = save(w, cid="AC2", answer="failed", notes="marker-7d2e --close AC3")
    assert res.saved, res

    (out,) = undo(w, [(("AC2", SLICE), "failed")])

    assert out.put_back
    assert w.entry("AC2").history[-1] == (TODAY, "waiting", waiting_gate.PUT_BACK_WORDS)
    assert w.criteria()[0].get("closed", []) == []
    for argv, stdin in w.lore.calls:
        assert not any("marker-7d2e" in token for token in argv)
        assert "waiting: marker-7d2e" not in (stdin or "")


# --- undo_blockers ---------------------------------------------------------------


def close_directly(world, cid):
    shown = world.show()
    done = world.lore(["record", "amend", world.spec, "--vault", world.vault, "--close", cid,
                       "--initiated-by", "operator", "--reason", "closed outside the list",
                       "--base", shown["revision"]], shown["body"])
    world.lore.calls.pop()
    assert done.returncode == 0, done.stderr


def test_a_passed_answer_that_closed_an_open_criterion_is_returned_with_that_checks_words(tmp_path, monkeypatch):
    w = undo_world(tmp_path, monkeypatch)
    save_all(w, [("AC2", SLICE, "passed")])

    assert blockers(w, [(("AC2", SLICE), "passed")]) == (crs.Blocker("AC2", "the banner shows 3"),)


def test_a_failed_answer_on_a_criterion_another_check_closed_names_the_other_check(tmp_path, monkeypatch):
    w = undo_world(tmp_path, monkeypatch)
    save_all(w, [("AC1", SLICE, "passed"), ("AC1", "second", "failed")])

    assert blockers(w, [(("AC1", "second"), "failed")]) == (crs.Blocker("AC1", "first check on AC1"),)


def test_a_criterion_closed_with_no_passed_or_closed_history_line_is_returned_with_no_check(tmp_path, monkeypatch):
    w = undo_world(tmp_path, monkeypatch)
    save_all(w, [("AC2", SLICE, "failed")])
    assert blockers(w, [(("AC2", SLICE), "failed")]) == ()
    close_directly(w, "AC2")

    assert blockers(w, [(("AC2", SLICE), "failed")]) == (crs.Blocker("AC2", None),)


def test_failed_answers_on_open_criteria_and_no_checks_return_nothing(tmp_path, monkeypatch):
    w = undo_world(tmp_path, monkeypatch)
    save_all(w, [("AC2", SLICE, "failed"), ("AC3", SLICE, "failed")])

    assert blockers(w, [(("AC2", SLICE), "failed"), (("AC3", SLICE), "failed")]) == ()
    assert blockers(w, []) == ()


@pytest.mark.parametrize("failure", ["criteria", "show"])
def test_a_lore_failure_on_the_closed_read_gives_the_cannot_say_result_not_nothing(tmp_path, monkeypatch, failure):
    w = undo_world(tmp_path, monkeypatch)
    save_all(w, [("AC2", SLICE, "failed")])
    w.lore.inject(["record", failure], raises=FileNotFoundError())

    result = blockers(w, [(("AC2", SLICE), "failed")])

    assert result and all(b.cannot_say for b in result)


def test_a_closed_answer_counts_as_the_line_that_closed_the_criterion(tmp_path, monkeypatch):
    w = undo_world(tmp_path, monkeypatch)
    save_all(w, [("AC2", SLICE, "closed")])

    assert blockers(w, [(("AC2", SLICE), "closed")]) == (crs.Blocker("AC2", "the banner shows 3"),)


# --- undo re-reads the closed state before each put-back write ------------------------


def test_undo_refuses_a_put_back_whose_criterion_closed_since_the_blocker_read_and_writes_nothing(
    tmp_path, monkeypatch
):
    w = undo_world(tmp_path, monkeypatch)
    save_all(w, [("AC2", SLICE, "failed"), ("AC3", SLICE, "failed")])
    checks = [(("AC2", SLICE), "failed"), (("AC3", SLICE), "failed")]
    assert blockers(w, checks) == ()
    close_directly(w, "AC2")
    before = w.entry("AC2").history

    results = undo(w, checks, refuse_closed=True)

    assert [(r.put_back, r.code, r.rerun) for r in results] == [(False, "criterion-closed", False), (True, None, False)]
    assert results[0].code in crs.REASON_CODES
    assert w.entry("AC2").history == before and w.entry("AC3").status == "waiting"
    assert [argv[:2] for argv in w.writes()] == [["record", "update"]]


def test_undo_that_cannot_read_the_closed_state_puts_nothing_back_and_can_be_run_again(tmp_path, monkeypatch):
    w = undo_world(tmp_path, monkeypatch)
    save_all(w, [("AC2", SLICE, "failed")])
    w.lore.inject(["record", "criteria"], raises=FileNotFoundError())

    (res,) = undo(w, [(("AC2", SLICE), "failed")], refuse_closed=True)

    assert (res.put_back, res.code, res.rerun) == (False, "spec-unreadable", True)
    assert w.entry("AC2").status == "failed" and w.writes() == []


def test_undo_leaves_a_check_already_waiting_as_put_back_even_when_its_criterion_is_closed_now(
    tmp_path, monkeypatch
):
    w = undo_world(tmp_path, monkeypatch)
    save_all(w, [("AC2", SLICE, "failed")])
    undo(w, [(("AC2", SLICE), "failed")])
    close_directly(w, "AC2")

    (res,) = undo(w, [(("AC2", SLICE), "failed")], refuse_closed=True)

    assert (res.put_back, res.code) == (True, None) and w.writes() == []


# --- undo recognises the line this run wrote, not just the status ---------------------


def test_undo_leaves_a_check_re_answered_elsewhere_with_the_same_status_as_it_is(tmp_path, monkeypatch):
    w = undo_world(tmp_path, monkeypatch)
    save_all(w, [("AC2", SLICE, "failed")])
    written = (TODAY, "failed", "because")
    assert w.entry("AC2").history[-1] == written
    w.edit(lambda body: body.replace(f"  - {TODAY} failed: because\n",
                                     f"  - {TODAY} failed: because\n  - {TODAY} failed: found elsewhere\n", 1))
    before = w.entry("AC2").history

    (res,) = undo(w, [(("AC2", SLICE), "failed", written)])

    assert (res.put_back, res.code) == (False, "answered-since")
    assert w.entry("AC2").history == before and w.writes() == []


def test_undo_puts_back_a_check_whose_latest_line_is_the_one_this_run_wrote(tmp_path, monkeypatch):
    w = undo_world(tmp_path, monkeypatch)
    save_all(w, [("AC2", SLICE, "failed")])

    (res,) = undo(w, [(("AC2", SLICE), "failed", (TODAY, "failed", "because"))])

    assert (res.put_back, res.code) == (True, None) and w.entry("AC2").status == "waiting"


def test_a_saved_result_carries_the_history_line_it_wrote(tmp_path, monkeypatch):
    w = undo_world(tmp_path, monkeypatch)

    res = save(w, cid="AC2", slice_=SLICE, answer="failed", notes="because", shown=shown_for("AC2"))

    assert res.saved and res.written == (TODAY, "failed", "because")
    assert w.entry("AC2").history[-1] == res.written
