"""Tests for the class a waiting check resolves to."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import check_class  # noqa: E402
from waiting import parse_waiting  # noqa: E402

PENDING = """\
- **AC32.** pending check — task/build-the-thing
  - check: the banner shows
  - how: open the app and look
  - changed behaviour: yes
{class_line}  - 2026-11-02 waiting: set by slice
"""

MANUAL = "Checkout shows tax. *Verified by: manual check.*"
STOPGAP_Q = "*Stopgap: trailhead/task/stripe-ci.*"
HUMAN_Q = "*Human-only: hearing the reply on a phone speaker — no instrument hears.*"


def entry(class_line: str = ""):
    text = PENDING.format(class_line=class_line)
    return parse_waiting(f"# Spec\n\n## Waiting\n\n{text}")[0]


def test_entry_field_wins_over_a_contradicting_criterion_qualifier():
    stopgap_entry = entry("  - class: stopgap — trailhead/task/from-entry\n")
    assert check_class.class_of(stopgap_entry, f"{MANUAL} {HUMAN_Q}") == ("stopgap", "trailhead/task/from-entry")
    human_entry = entry("  - class: human-only — tasting it\n")
    assert check_class.class_of(human_entry, f"{MANUAL} {STOPGAP_Q}") == ("human-only", "tasting it")


def test_criterion_stopgap_qualifier_is_the_class_when_the_entry_has_none():
    assert check_class.class_of(entry(), f"{MANUAL} {STOPGAP_Q}") == ("stopgap", "trailhead/task/stripe-ci")


def test_criterion_human_only_qualifier_is_the_class_when_the_entry_has_none():
    assert check_class.class_of(entry(), f"{MANUAL} {HUMAN_Q}") == (
        "human-only",
        "hearing the reply on a phone speaker",
    )


@pytest.mark.parametrize(
    "text",
    [
        MANUAL,
        "Checkout shows tax. *Verified by: automated assertion.*",
        f"{MANUAL} {STOPGAP_Q} {HUMAN_Q}",
        f"Checkout shows tax. *Verified by: automated assertion.* {STOPGAP_Q}",
    ],
    ids=["no-qualifier", "automated-trailer", "both-qualifiers", "automated-trailer-with-qualifier"],
)
def test_criterion_without_exactly_one_class_is_unclassified(text):
    assert check_class.class_of(entry(), text) == ("unclassified", "")
