"""Tests for the pure core of a check run: which checks the next prompt asks."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import check_run  # noqa: E402
from checklist_gather import Row  # noqa: E402
from waiting import WaitingEntry  # noqa: E402


def row(cid="AC1", slice_="build-it", changed=False, set_date="2026-11-02", kind="pending check"):
    if kind != "pending check":
        slice_ = None
    entry = WaitingEntry(
        criterion_id=cid, building_slice=slice_, kind=kind, check="it shows", how="look",
        changed_behaviour=changed, waits_on="legal" if slice_ is None else None,
        history=((set_date, "waiting", "set"),),
    )
    return Row("v", "spec-a", entry, "words", "rev", False, "words")


def asked(batch):
    return [item.row.entry.criterion_id for item in batch.items]


def run(rows, skipped=(), not_again=(), awaiting=(), changed=None, put_back=None):
    extra = {} if put_back is None else {"put_back": set(put_back)}
    return check_run.next_batch(
        rows, skipped=set(skipped), not_to_ask_again=set(not_again),
        awaiting_description=set(awaiting), refused_as_changed=changed or {}, **extra,
    )


def key(r):
    return check_run.check_key(r)


@pytest.mark.parametrize("waiting,expected", [(5, 4), (4, 4), (3, 3), (1, 1), (0, 0)])
def test_a_batch_holds_at_most_four_checks(waiting, expected):
    batch = run([row(f"AC{n}") for n in range(1, waiting + 1)])
    assert len(batch.items) == expected


def test_a_batch_is_not_finished_while_checks_remain_and_is_finished_with_none():
    assert run([row("AC1")]).finished is False
    assert run([]).finished is True


def test_checks_run_by_set_date_then_criterion_number():
    rows = [row("AC10", set_date="2026-11-01"), row("AC2", set_date="2026-11-03"),
            row("AC9", set_date="2026-11-01"), row("AC3", set_date="2026-11-03")]
    assert asked(run(rows)) == ["AC9", "AC10", "AC2", "AC3"]


def test_checks_on_slices_that_changed_behaviour_come_first():
    rows = [row("AC1", set_date="2026-11-01"), row("AC5", changed=True, set_date="2026-11-04"),
            row("AC2", changed=True, set_date="2026-11-03")]
    assert asked(run(rows)) == ["AC2", "AC5", "AC1"]


def test_a_set_aside_criterion_is_never_asked():
    rows = [row("AC1"), row("AC2", kind="set-aside criterion")]
    batch = run(rows)
    assert asked(batch) == ["AC1"]
    assert run([rows[1]]).finished is True


def test_a_skipped_check_is_left_out_of_the_batch():
    rows = [row("AC1"), row("AC2")]
    assert asked(run(rows, skipped={key(rows[0])})) == ["AC2"]


def test_a_check_awaiting_a_description_is_not_asked_again():
    rows = [row("AC1"), row("AC2")]
    assert asked(run(rows, awaiting={key(rows[0])})) == ["AC2"]


def test_a_check_whose_save_was_refused_for_another_reason_is_not_asked_again():
    rows = [row("AC1"), row("AC2")]
    assert asked(run(rows, not_again={key(rows[0])})) == ["AC2"]


def test_a_check_refused_as_changed_is_asked_first_with_the_earlier_answer():
    rows = [row("AC1", set_date="2026-10-01"), row("AC2", changed=True), row("AC3", set_date="2026-12-01")]
    batch = run(rows, changed={key(rows[2]): "pass"})
    assert asked(batch) == ["AC3", "AC2", "AC1"]
    assert [item.earlier_answer for item in batch.items] == ["pass", None, None]


def test_a_put_back_check_is_asked_before_every_other_check_including_a_refused_as_changed_one():
    rows = [row("AC1", set_date="2026-10-01"), row("AC2", changed=True), row("AC3", set_date="2026-12-01"),
            row("AC4", set_date="2026-12-09")]
    batch = run(rows, changed={key(rows[2]): "pass"}, put_back={key(rows[3])})
    assert asked(batch) == ["AC4", "AC3", "AC2", "AC1"]


def test_put_back_checks_keep_the_usual_order_among_themselves():
    rows = [row("AC1"), row("AC7", set_date="2026-12-01"), row("AC6", set_date="2026-12-01"),
            row("AC9", changed=True, set_date="2026-12-05")]
    assert asked(run(rows, put_back={key(rows[1]), key(rows[2]), key(rows[3])})) == ["AC9", "AC6", "AC7", "AC1"]


def test_five_put_back_checks_give_four_now_and_the_fifth_leads_the_next_batch():
    rows = [row(f"AC{n}", set_date="2026-12-01") for n in range(1, 5)] + [row("AC5", set_date="2026-12-02"), row("AC0")]
    put_back = {key(r) for r in rows[:5]}
    first = run(rows, put_back=put_back)
    assert asked(first) == ["AC1", "AC2", "AC3", "AC4"]
    assert asked(run(rows, put_back=put_back, skipped={key(r) for r in rows[:4]})) == ["AC5", "AC0"]


def test_a_put_back_check_that_is_skipped_or_no_longer_waiting_is_not_asked():
    rows = [row("AC1"), row("AC2"), row("AC3")]
    gone = key(row("AC9"))
    batch = run(rows, skipped={key(rows[1])}, put_back={key(rows[1]), gone})
    assert asked(batch) == ["AC1", "AC3"]


def test_the_run_is_finished_when_every_pending_check_is_skipped_or_left_unsaved():
    rows = [row("AC1"), row("AC2"), row("AC3"), row("AC4", kind="set-aside criterion")]
    batch = run(rows, skipped={key(rows[0])}, not_again={key(rows[1])}, awaiting={key(rows[2])})
    assert batch.items == ()
    assert batch.finished is True


def test_a_check_is_identified_by_criterion_and_building_slice():
    assert check_run.check_key(row("AC7", slice_="s1")) == ("AC7", "s1")
    assert key(row("AC7", slice_="s1")) != key(row("AC7", slice_="s2"))
