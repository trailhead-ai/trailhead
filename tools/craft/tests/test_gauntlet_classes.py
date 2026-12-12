"""gauntlet_classes.py: the class proposals of the fine pass, the qualifier a script renders from one, and the wording
fingerprint an operator approves.

Every test calls the module; the fingerprint is compared with what human_only.py's own `fingerprint` command prints
for the spec once the rendered qualifier is written, and the gap-task lookups go through real lore.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from _lore_runner import LoreRunner
from test_spec_parts import seed_spec

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import gauntlet_classes as gc  # noqa: E402
import human_only  # noqa: E402

BODY = """# The spec

## Acceptance Criteria

- **AC1.** The report lists 3 files. *Verified by: automated assertion.*
- **AC2.** The banner is easy to read at a glance. *Verified by: manual check.*
- **AC3.** The export finishes quickly. *Verified by: manual check.* *Stopgap: default/task/export-probe.*
- **AC4.** The spinner looks right.
  *Verified by: manual check.*

## Constraints

The tool runs on one machine.
"""
HUMAN = {"criterion": "AC2", "class": "human-only", "sense": "reading the banner by eye",
         "why": "no instrument judges whether a banner reads easily"}


@pytest.fixture
def lore(tmp_path):
    return LoreRunner(tmp_path / "lore")


def gap_task(lore, title, means):
    done = lore(["record", "create", "--kind", "task", "--title", title, "--status", "open", "--vault", "default",
                 "--label", "craft/gap=true"], f"**Means:** {means}\n")
    assert done.returncode == 0, done.stderr


# -- (5) the qualifier ------------------------------------------------------------------------------------------


def test_a_human_only_qualifier_is_the_gate_grammar_built_from_the_proposals_fields_alone():
    other = {**HUMAN, "sense": "hearing the chime"}

    first, again, differing = gc.qualifier(HUMAN), gc.qualifier(dict(HUMAN)), gc.qualifier(other)

    assert first == "*Human-only: reading the banner by eye — no instrument judges whether a banner reads easily.*"
    assert again == first
    assert differing == first.replace("reading the banner by eye", "hearing the chime")


@pytest.mark.parametrize("field", ["sense", "why"])
@pytest.mark.parametrize("text", ["two\nlines", "first\rsecond", "# a heading", "- a bullet", "— dashed",
                                  "– dashed", "has a * star", "has a `tick`", "", "   "],
                         ids=["line-break", "carriage-return", "leading-hash", "leading-dash", "leading-em-dash",
                              "leading-en-dash", "star", "backtick", "empty", "blank"])
def test_a_field_with_a_line_break_a_leading_hash_or_dash_or_text_that_breaks_the_qualifier_is_refused(field, text):
    with pytest.raises(gc.ProposalError) as refused:
        gc.qualifier({**HUMAN, field: text})

    assert refused.value.code == "unsafe-field"


def test_a_sense_holding_the_gates_own_separator_is_refused_so_the_sense_cannot_swallow_the_why():
    with pytest.raises(gc.ProposalError) as refused:
        gc.qualifier({**HUMAN, "sense": "seeing it — and more"})

    assert refused.value.code == "unsafe-field"


def test_a_credential_shaped_string_in_a_field_is_redacted_in_the_qualifier():
    secret = "ghp_" + "a1B2c3D4e5" * 3 + "a1B2c3"

    text = gc.qualifier({**HUMAN, "why": f"the key {secret} shows on screen"})

    assert secret not in text and "[redacted]" in text
    assert text.startswith("*Human-only: reading the banner by eye — ")


def test_the_edit_a_qualifier_makes_is_one_insertion_beside_the_trailer_and_touches_nothing_else():
    text = gc.qualifier(HUMAN)

    after = gc.with_qualifier(BODY, "AC2", text)

    assert after.replace(" " + text, "", 1) == BODY
    assert gc.criterion_text(after, "AC2").endswith(f"*Verified by: manual check.* {text}")
    assert [gc.criterion_text(after, i) for i in ("AC1", "AC3", "AC4")] == [gc.criterion_text(BODY, i)
                                                                         for i in ("AC1", "AC3", "AC4")]


def test_the_qualifier_goes_beside_the_trailer_of_a_criterion_that_wraps_onto_a_second_line():
    text = gc.qualifier({**HUMAN, "criterion": "AC4"})

    after = gc.with_qualifier(BODY, "AC4", text)

    assert gc.criterion_text(after, "AC4") == (
        f"- **AC4.** The spinner looks right.\n  *Verified by: manual check.* {text}"
    )


def test_a_criterion_that_names_no_trailer_cannot_take_a_qualifier():
    with pytest.raises(gc.ProposalError) as refused:
        gc.with_qualifier(BODY.replace("\n  *Verified by: manual check.*", ""), "AC4", gc.qualifier(HUMAN))

    assert refused.value.code == "no-trailer"


# -- (4) the fingerprint -------------------------------------------------------------------------------------------


def test_the_wording_fingerprint_equals_what_human_only_computes_once_the_qualifier_is_written(lore, capsys):
    shown = gc.wording_fingerprint(BODY, "AC2", HUMAN)
    seed_spec(lore, "fp-spec", gc.with_qualifier(BODY, "AC2", gc.qualifier(HUMAN)), status="draft")
    capsys.readouterr()

    code = human_only.main(["fingerprint", "--spec", "fp-spec", "--vault", "default", "--criteria", "AC2"], lore)

    assert code == 0
    assert capsys.readouterr().out.strip() == f"AC2={shown}"
    assert shown != gc.wording_fingerprint(BODY, "AC2", {**HUMAN, "sense": "reading the banner by touch"})


# -- (4) which proposals are accepted -----------------------------------------------------------------------------


def test_a_proposal_for_a_manual_check_without_a_class_is_accepted_and_returned_cleaned():
    stop = {"criterion": "AC4", "class": "set-aside", "waits_on": "the new renderer"}
    padded = {**HUMAN, "sense": "  reading the banner by eye  "}

    assert gc.check_proposals([padded, stop], BODY) == [HUMAN, stop]


@pytest.mark.parametrize("proposals, code", [
    ([{**HUMAN, "criterion": "AC3"}], "criterion-has-class"),
    ([{**HUMAN, "criterion": "AC1"}], "criterion-has-class"),
    ([{**HUMAN, "criterion": "AC9"}], "unknown-criterion"),
    ([HUMAN, {**HUMAN, "sense": "hearing the chime"}], "repeated-criterion"),
    ([{**HUMAN, "class": "invented"}], "bad-class"),
    ([{"criterion": "AC2", "class": "human-only", "sense": "by eye"}], "bad-keys"),
], ids=["stopgap-class", "machine-verified", "unknown", "twice", "unknown-class", "missing-field"])
def test_a_proposal_for_a_classed_or_unknown_criterion_or_one_made_twice_is_refused(proposals, code):
    with pytest.raises(gc.ProposalError) as refused:
        gc.check_proposals(proposals, BODY)

    assert refused.value.code == code


def test_a_criterion_already_set_aside_in_the_specs_waiting_section_carries_a_class():
    waiting = ("\n## Waiting\n\n- **AC2.** set aside\n  - waits on: the new renderer\n"
               "  - 2026-11-03 waiting: later\n")

    with pytest.raises(gc.ProposalError) as refused:
        gc.check_proposals([HUMAN], BODY + waiting)

    assert refused.value.code == "criterion-has-class"


# -- (4) what each class shows ---------------------------------------------------------------------------------------


def test_a_stopgap_whose_means_matches_a_live_gap_task_is_reused_and_a_different_means_is_a_new_one(lore):
    gap_task(lore, "Banner colour probe", "an instrument that reads the banner colour")
    reused = {"criterion": "AC2", "class": "stopgap", "means": "An  Instrument that reads the banner COLOUR"}
    fresh = {"criterion": "AC4", "class": "stopgap", "means": "a camera that watches the spinner"}

    got = gc.resolve([reused, fresh], BODY, lore, "default")

    assert [(g["criterion"], g["task"], g["checked"]) for g in got] == [
        ("AC2", "default/task/banner-colour-probe", True), ("AC4", None, True)]


def test_a_gap_task_that_is_done_is_not_reused(lore):
    done = lore(["record", "create", "--kind", "task", "--title", "Old probe", "--status", "done", "--vault",
                 "default", "--label", "craft/gap=true"], "**Means:** an instrument that reads the banner colour\n")
    assert done.returncode == 0, done.stderr

    got = gc.resolve([{"criterion": "AC2", "class": "stopgap", "means": "an instrument that reads the banner colour"}],
                     BODY, lore, "default")

    assert got[0]["task"] is None


def test_a_gap_task_lookup_that_cannot_be_made_is_reported_unchecked_and_names_no_task(lore):
    lore.inject(["search"], returncode=1, stderr="search is down")

    got = gc.resolve([{"criterion": "AC2", "class": "stopgap", "means": "a probe"}], BODY, lore, "default")

    assert (got[0]["task"], got[0]["checked"]) == (None, False)


def test_a_set_aside_shows_what_it_waits_on_and_a_human_only_check_its_wording_approval_line_and_fingerprint(lore):
    aside = {"criterion": "AC4", "class": "set-aside", "waits_on": "the new renderer landing"}

    got = gc.resolve([HUMAN, aside], BODY, lore, "default")

    assert got[0]["approval"] == "approve AC2"
    assert got[0]["fingerprint"] == gc.wording_fingerprint(BODY, "AC2", HUMAN)
    assert got[0]["text"] == gc.criterion_text(gc.with_qualifier(BODY, "AC2", gc.qualifier(HUMAN)), "AC2")
    assert got[1]["waits_on"] == "the new renderer landing"
    assert got[1]["words"] == "The spinner looks right. *Verified by: manual check.*"
