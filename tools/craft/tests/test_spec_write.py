"""spec_write.py `place`: content goes into a named section of a spec through a revision check, so no agent composes
a spec body and a spec another writer changed since it was read is never overwritten.

Every test drives `main` with an in-process `LoreRunner` over a real vault, so the read, the stale check and the
write go through real lore. The module's other functions are exercised through their writers' tests
(`test_set_aside.py`, `test_pending_check.py`).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from _lore_runner import LoreRunner
from test_spec_parts import code_of, revisions, seed_spec, spec_body

_SCRIPTS = Path(__file__).resolve().parents[1] / "plugins" / "craft" / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import spec_write as sw  # noqa: E402

LEDGER = "- **first slice** — you can do the first thing. (`task/first-slice`, closed 2026-01-02, covers AC1)"
WAITING = "- **AC2.** set aside\n  - waits on: legal sign-off\n  - 2026-11-03 waiting: parked\n"


@pytest.fixture
def lore(tmp_path):
    return LoreRunner(tmp_path / "lore")


def content_file(tmp_path, text):
    path = tmp_path / "content.md"
    path.write_text(text, encoding="utf-8")
    return str(path)


def place(lore, capsys, tmp_path, text, *argv, section="Slices", revision=None, spec_id="spec/the-spec"):
    revision = revision or revisions(lore, [spec_id])[spec_id][0]
    rc = sw.main(
        ["place", "--spec", "the-spec", "--section", section, "--content-file", content_file(tmp_path, text),
         "--revision", revision, *argv],
        runner=lore,
    )
    captured = capsys.readouterr()
    return rc, captured.out, captured.err


def body_of(lore, record_id="spec/the-spec"):
    return json.loads(lore(["record", "show", "--json", record_id]).stdout)["body"]


def test_place_adds_the_content_at_the_end_of_an_existing_section_and_prints_the_new_revision(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[LEDGER]))
    rc, out, err = place(lore, capsys, tmp_path, "- **second slice** — a claim. (`task/second`, closed 2026-02-03)\n")
    assert rc == 0, err
    body = body_of(lore)
    assert body.index(LEDGER) < body.index("**second slice**")
    assert out == f"placed: Slices\nrevision: {revisions(lore, ['spec/the-spec'])['spec/the-spec'][0]}\n"


def test_place_creates_a_missing_section_before_the_waiting_section(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(waiting=WAITING))
    rc, _, err = place(
        lore, capsys, tmp_path, "The loop stopped early.\n", "--amend-reason", "note a stop", section="Slice Notes"
    )
    assert rc == 0, err
    body = body_of(lore)
    assert body.index("## Slice Notes\n\nThe loop stopped early.") < body.index("## Waiting")
    assert WAITING.strip() in body


def test_place_refuses_a_spec_changed_after_its_read_and_leaves_the_other_writers_change(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[LEDGER]))
    stale = revisions(lore, ["spec/the-spec"])["spec/the-spec"][0]
    other = body_of(lore) + "- **other writer** — got there first. (`task/other`, closed 2026-02-03)\n"
    done = lore(["record", "update", "spec/the-spec", "--base", stale], other)
    assert done.returncode == 0, done.stderr
    left = revisions(lore, ["spec/the-spec"])
    rc, out, err = place(
        lore, capsys, tmp_path, "- **mine** — a claim. (`task/mine`, closed 2026-02-04)\n", revision=stale
    )
    assert (rc, out, code_of(err)) == (2, "", "stale-spec")
    assert revisions(lore, ["spec/the-spec"]) == left
    assert "**mine**" not in body_of(lore)


def test_place_refuses_content_that_would_open_a_section_of_its_own(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[LEDGER]))
    before = revisions(lore, ["spec/the-spec"])
    rc, out, err = place(lore, capsys, tmp_path, "a line\n## Acceptance Criteria\nanother\n")
    assert (rc, out, code_of(err)) == (1, "", "content-has-heading")
    assert revisions(lore, ["spec/the-spec"]) == before


def test_place_into_a_frozen_section_without_an_amend_reason_is_refused_by_the_vault_and_writes_nothing(
    lore, capsys, tmp_path
):
    seed_spec(lore, "the-spec", spec_body(ledger=[LEDGER]))
    before = revisions(lore, ["spec/the-spec"])
    rc, _, err = place(lore, capsys, tmp_path, "The loop stopped early.\n", section="Slice Notes")
    assert (rc, code_of(err)) == (2, "spec-write-failed")
    assert revisions(lore, ["spec/the-spec"]) == before


@pytest.mark.parametrize("section", ["Waiting", "Follow-ups"])
def test_place_refuses_a_section_that_has_its_own_gated_writer(section, lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[LEDGER]))
    before = revisions(lore, ["spec/the-spec"])
    rc, out, err = place(lore, capsys, tmp_path, "- **AC1.** set aside\n", section=section)
    assert (rc, out, code_of(err)) == (1, "", "gated-section")
    assert revisions(lore, ["spec/the-spec"]) == before
