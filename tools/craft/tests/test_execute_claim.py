"""execute_claim.py: execute's claim check refuses a slice parent whose plan is still waiting on /craft:plan.

The outcome is the first stdout line, `outcome: <name>`, exit 0; a refusal names its reason codes and a remedy that
points at /craft:plan. Nothing is written in either outcome.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import test_plan_steps
from test_plan_steps import PARENT, fields_of, labels_of, seed_parent, seed_spec, spec_body, SPEC  # noqa: F401

lore = test_plan_steps.lore

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import execute_claim  # noqa: E402


def claim(lore, capsys, parent=PARENT):
    rc = execute_claim.main(["--parent", parent], runner=lore)
    out = capsys.readouterr()
    return rc, fields_of(out.out), out.err


def seeded(lore, *labels):
    seed_spec(lore, SPEC, spec_body())
    seed_parent(lore, labels=("craft/slice-parent=", *labels))


@pytest.mark.parametrize(
    "label, code",
    [
        ("craft/plan-awaiting-approval=", "plan-awaiting-approval"),
        ("craft/plan-council-pending=", "plan-council-pending"),
    ],
    ids=["awaiting-approval", "council-pending"],
)
def test_a_parent_whose_plan_still_waits_on_plan_is_refused_with_a_reason_that_names_plan_and_nothing_is_written(
    label, code, lore, capsys
):
    seeded(lore, label)
    before = labels_of(lore)

    rc, fields, err = claim(lore, capsys)

    assert (rc, fields["outcome"], fields["reason-code"]) == (0, ["refused"], [code]), err
    assert "/craft:plan" in fields["remedy"][0]
    assert labels_of(lore) == before


def test_a_parent_carrying_both_marks_is_refused_for_each(lore, capsys):
    seeded(lore, "craft/plan-awaiting-approval=", "craft/plan-council-pending=")

    rc, fields, err = claim(lore, capsys)

    assert (rc, fields["reason-code"]) == (0, ["plan-awaiting-approval", "plan-council-pending"]), err


def test_a_parent_whose_plan_was_approved_may_be_claimed(lore, capsys):
    seeded(lore)

    rc, fields, err = claim(lore, capsys)

    assert (rc, fields["outcome"]) == (0, ["clear"]), err
