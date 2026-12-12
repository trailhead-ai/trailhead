"""Contract tests binding the gauntlet engine's wiring of `criterion_gate.py` and `decisions_gate.py` to the
gates' actual behavior, and binding `templates/spec.md`'s worked criterion example to the gate's actual verdict
on it.

The gates are run by the gauntlet's prepare step (`gauntlet_prepare.py`) and its landing repoint
(`gauntlet_writeplan._repoint`, which `gauntlet_accept.py` calls), not by an agent following prose. Each wiring
test therefore drives that script over a real draft spec in an in-process lore and asserts the observable
outcome: the refusal and its reason code, the order the gates run in, the carve-out that proceeds, the decision
lines the reviewers are handed. A renamed script, a moved gate, a wrong exit-code mapping or an edit that teaches
a shape the gate refuses fails the corresponding test for the same reason the original defect would have.
"""

from __future__ import annotations

import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from _lore_runner import LoreRunner
from test_gauntlet_prepare import draft, run

CRAFT = Path(__file__).parent.parent / "plugins" / "craft"
SPEC_TEMPLATE = CRAFT / "templates" / "spec.md"
GATE = CRAFT / "scripts" / "criterion_gate.py"
FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def lore(tmp_path):
    return LoreRunner(tmp_path / "lore")


def _template_text() -> str:
    return SPEC_TEMPLATE.read_text(encoding="utf-8")


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def _run_gate(spec_body: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(GATE)], input=spec_body, capture_output=True, text=True)


ALL_CLEAN = _fixture("crit_all_clean.md")
ZERO_IDENTIFIERS = _fixture("crit_zero_identifiers.md")
REFUSED_CODE_LOCATION = _fixture("crit_refused_code_location.md")
DUPLICATE_HEADING = _fixture("crit_duplicate_heading.md")
UNTERMINATED_FENCE = _fixture("crit_unterminated_fence.md")
UNTERMINATED_HTML_COMMENT = _fixture("crit_unterminated_html_comment.md")

# ---------------------------------------------------------------------------
# The criterion gate, run by the prepare step over a real draft spec
# ---------------------------------------------------------------------------

DECISIONS_LANDED = "\n## Decisions\n\n- **D1.** Keep it. → AC1\n"


def _prepared(lore, tmp_path, capsys, body):
    draft(lore, body)
    return run(lore, tmp_path, capsys)


def test_prepare_proceeds_with_a_spec_whose_criteria_the_gate_certifies(lore, tmp_path, capsys):
    r = _prepared(lore, tmp_path, capsys, ALL_CLEAN + DECISIONS_LANDED)
    assert (r.code, r.outcome) == (0, "inputs"), r.err
    assert r.inputs_path.is_file()


def test_prepare_refuses_a_spec_with_a_refused_criterion_and_writes_no_inputs_for_the_reviewers(
    lore, tmp_path, capsys
):
    r = _prepared(lore, tmp_path, capsys, REFUSED_CODE_LOCATION + DECISIONS_LANDED)
    assert (r.outcome, r.fields["reason-code"]) == ("refused", ["integrity-violation"])
    assert not r.inputs_path.exists()


def test_a_spec_with_no_criterion_identifiers_reaches_the_reviewers_through_the_carveout(lore, tmp_path, capsys):
    r = _prepared(lore, tmp_path, capsys, ZERO_IDENTIFIERS + DECISIONS_LANDED)
    assert (r.outcome, r.code) == ("inputs", 0), r.err
    assert any("criterion-content bars were not applied" in note for note in r.inputs["notes"])


@pytest.mark.parametrize(
    "fixture, code",
    [
        (DUPLICATE_HEADING, "duplicate-acceptance-criteria-heading"),
        (UNTERMINATED_FENCE, "unterminated-masked-region"),
        (UNTERMINATED_HTML_COMMENT, "unterminated-masked-region"),
    ],
    ids=["duplicate-heading", "unterminated-fence", "unterminated-html-comment"],
)
def test_every_exit_2_reason_of_the_gate_other_than_the_carveout_refuses_the_run_with_its_own_code(
    fixture, code, lore, tmp_path, capsys
):
    r = _prepared(lore, tmp_path, capsys, fixture + DECISIONS_LANDED)
    assert (r.outcome, r.fields["reason-code"]) == ("refused", [code])
    assert not r.inputs_path.exists()


def test_the_criterion_gate_refuses_before_the_decisions_check_is_reached(lore, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(decisions_gate, "DECISIONS_LIST_CUTOFF", None)
    r = _prepared(lore, tmp_path, capsys, REFUSED_CODE_LOCATION)
    assert r.fields["reason-code"] == ["integrity-violation"]


# ---------------------------------------------------------------------------
# Item 4 — the template's worked criterion example certifies
# ---------------------------------------------------------------------------


def _worked_conformant_criterion() -> str:
    text = _template_text()
    m = re.search(r"Conformant \(names the role\): \"(- \*\*AC\d+\.\*\* .+?)\"", text, re.DOTALL)
    assert m, (
        "templates/spec.md must show a worked conformant criterion example, quoted as a literal `- **ACn.** ...` bullet"
    )
    return m.group(1)


def test_templates_worked_conformant_criterion_certifies():
    bullet = _worked_conformant_criterion()
    spec_body = f"## Acceptance Criteria\n\n{bullet}\n"
    r = _run_gate(spec_body)
    assert r.returncode == 0, r.stderr + r.stdout


def test_templates_worked_refused_criterion_is_actually_refused():
    """The template's paired 'before' example is not itself taught — but it must
    be a real refusal, or the pairing teaches a false contrast."""
    text = _template_text()
    m = re.search(r"Refused \(names the endpoint\): \"(- \*\*AC\d+\.\*\* .+?)\"", text, re.DOTALL)
    assert m, "templates/spec.md must show a worked refused criterion example"
    spec_body = f"## Acceptance Criteria\n\n{m.group(1)}\n"
    r = _run_gate(spec_body)
    assert r.returncode == 1, r.stderr + r.stdout


# ---------------------------------------------------------------------------
# Item 4b — the verification method bar's own worked pair proves the trailer
# is required unconditionally, even on a criterion an automated assertion
# already verifies. If the guidance ever regresses to exempting that case,
# either this pair stops existing (failing the `assert m` below) or an
# editor who keeps the pair internally consistent with a reverted rule turns
# the "Conformant" bullet into one the real gate refuses (failing the
# certifies test below) — both are ways this catches the regression.
# ---------------------------------------------------------------------------


def _worked_verification_refused_criterion() -> str:
    text = _template_text()
    m = re.search(r"Refused \(omits the trailer\): \"(- \*\*AC\d+\.\*\*.+?)\"", text, re.DOTALL)
    assert m, (
        "templates/spec.md must show a worked example of a criterion refused for omitting the verification trailer"
    )
    return m.group(1)


def _worked_verification_conformant_criterion() -> str:
    text = _template_text()
    m = re.search(r"Conformant \(states the method\): \"(- \*\*AC\d+\.\*\*.+?)\"", text, re.DOTALL)
    assert m, (
        "templates/spec.md must show a worked example of a criterion made conformant by stating the verification method"
    )
    return m.group(1)


def test_templates_verification_bar_worked_refused_criterion_is_actually_refused():
    """The 'omits the trailer' example must be a real refusal specifically for
    lacking a trailer — proving the bar applies even though the criterion is
    otherwise fine — or the pairing teaches a false contrast."""
    bullet = _worked_verification_refused_criterion()
    spec_body = f"## Acceptance Criteria\n\n{bullet}\n"
    r = _run_gate(spec_body)
    assert r.returncode == 1, r.stderr + r.stdout
    assert "carries no verification trailer" in r.stderr


def test_templates_verification_bar_worked_conformant_criterion_certifies():
    bullet = _worked_verification_conformant_criterion()
    spec_body = f"## Acceptance Criteria\n\n{bullet}\n"
    r = _run_gate(spec_body)
    assert r.returncode == 0, r.stderr + r.stdout


# ---------------------------------------------------------------------------
# The decision check and the landing repoint, run by the engine. The check
# runs inside prepare and its lines reach the reviewers; the repoint runs
# inside the accept step's write and its moves reach the operator.
# ---------------------------------------------------------------------------

SCRIPTS = CRAFT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import decisions_gate  # noqa: E402
import gauntlet_writeplan as gw  # noqa: E402

_SPEC_TOP = """\
# Spec

## Acceptance Criteria

- **AC1.** A client gets a response. *Verified by: automated assertion.*
- **AC2.** A reviewer reads the page. *Verified by: design doc review.*
"""


def _spec_with(decisions: str | None) -> str:
    body = _SPEC_TOP
    if decisions is not None:
        body += "\n## Decisions\n\n" + decisions
    return body


def test_decision_check_passes_a_spec_whose_decisions_all_land(lore, tmp_path, capsys):
    r = _prepared(lore, tmp_path, capsys, _spec_with("- **D1.** Keep it. → AC1\n- **D2.** Show it. → AC2\n"))
    assert (r.outcome, r.inputs["decision_lines"]) == ("inputs", ["decisions-check: ok"])


def test_decision_check_hands_the_reviewers_a_critical_for_a_decision_with_no_landing(lore, tmp_path, capsys):
    r = _prepared(lore, tmp_path, capsys, _spec_with("- **D1.** Keep it. → AC1\n- **D2.** Settled, nowhere.\n"))
    assert (r.outcome, r.inputs["decision_lines"]) == ("inputs", ["decision-finding: Critical D2 no-landing -"])


def test_decision_check_skips_a_spec_with_no_list_that_predates_the_cutoff(lore, tmp_path, capsys, monkeypatch):
    cutoff = datetime.now(timezone.utc) + timedelta(days=30)
    monkeypatch.setattr(decisions_gate, "DECISIONS_LIST_CUTOFF", cutoff)
    r = _prepared(lore, tmp_path, capsys, _spec_with(None))
    assert r.inputs["decision_lines"] == [
        f"decisions-check: skipped spec-predates-decision-list cutoff={cutoff.date().isoformat()}"
    ]


def test_decision_check_reports_a_missing_list_for_a_spec_created_after_the_cutoff(
    lore, tmp_path, capsys, monkeypatch
):
    monkeypatch.setattr(decisions_gate, "DECISIONS_LIST_CUTOFF", datetime.now(timezone.utc) - timedelta(days=30))
    r = _prepared(lore, tmp_path, capsys, _spec_with(None))
    assert r.inputs["decision_lines"] == ["decision-finding: Critical - missing-list -"]


def test_decision_check_refuses_the_run_with_its_own_code_while_the_cutoff_is_unset(
    lore, tmp_path, capsys, monkeypatch
):
    monkeypatch.setattr(decisions_gate, "DECISIONS_LIST_CUTOFF", None)
    r = _prepared(lore, tmp_path, capsys, _spec_with(None))
    assert (r.outcome, r.fields["reason-code"]) == ("refused", ["decisions-cutoff-unset"])


_AC1_BULLET = "- **AC1.** A client gets a response. *Verified by: automated assertion.*\n"


def _spec_edited(decisions: str, removing: str | None = None) -> str:
    """The spec after an accepted edit: `removing` bullet gone, and with the first criterion
    removed the second renumbered into its place."""
    body = _SPEC_TOP
    if removing == "AC1":
        body = body.replace(_AC1_BULLET, "").replace("**AC2.**", "**AC1.**")
    elif removing == "AC2":
        body = "\n".join(ln for ln in body.splitlines() if "**AC2.**" not in ln) + "\n"
    return body + "\n## Decisions\n\n" + decisions


def test_repoint_rewrites_a_renumbered_landing_and_reports_the_move():
    decisions = "- **D1.** Show it. → AC2\n"
    body, moves, problems = gw._repoint(_spec_with(decisions), _spec_edited(decisions, removing="AC1"))
    assert (moves, problems) == (["D1: AC2 -> AC1"], [])
    assert "- **D1.** Show it. → AC1\n" in body


def test_repoint_refuses_an_edit_that_would_leave_a_landing_pointing_at_nothing_and_rewrites_nothing():
    decisions = "- **D1.** Show it. → AC2\n"
    edited = _spec_edited(decisions, removing="AC2")
    body, moves, problems = gw._repoint(_spec_with(decisions), edited)
    assert (body, moves) == (edited, [])
    assert len(problems) == 1 and "landing of D1" in problems[0] and "pointing at nothing" in problems[0]
