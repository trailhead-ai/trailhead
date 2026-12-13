"""gauntlet_prepare.py: the gauntlet step file's `prepare` step. It refuses a spec that is not a draft spec, runs the
criterion gate, the ready gate (advisory) and the decisions check, resolves the maturity block and writes the one
private inputs file every reviewer reads in place of a record.

Every test drives the script's `main` with the in-process `LoreRunner` over a real vault, so each read goes through
real lore. The outcome is the `outcome:` line on stdout (exit 0); only a script that could not run exits 2.
"""

from __future__ import annotations

import json
import stat
import sys
from pathlib import Path

import pytest
from _lore_runner import LoreRunner
from test_spec_parts import seed_spec, seed_task, spec_body

SCRIPTS = Path(__file__).resolve().parents[1] / "plugins" / "craft" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import decisions_gate  # noqa: E402
import gauntlet_prepare  # noqa: E402
import maturity_bars  # noqa: E402

SPEC = "the-spec"
TOKEN = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
DOCUMENTED_KEYS = {"spec", "title", "revision", "body", "notes", "ready_lines", "decision_lines", "maturity"}
NO_DECISIONS = "\n## Decisions\n\nNone settled in this brainstorm.\n"


@pytest.fixture
def lore(tmp_path):
    return LoreRunner(tmp_path / "lore")


class Ran:
    def __init__(self, code, out, err, out_dir):
        self.code, self.err, self.out_dir = code, err, out_dir
        lines = out.splitlines()
        self.outcome = lines[0].removeprefix("outcome: ") if lines else None
        self.fields: dict[str, list[str]] = {}
        for line in lines[1:]:
            key, _, value = line.partition(": ")
            self.fields.setdefault(key, []).append(value)

    @property
    def inputs_path(self) -> Path:
        return self.out_dir / gauntlet_prepare.INPUTS_FILE

    @property
    def inputs(self) -> dict:
        return json.loads(self.inputs_path.read_text(encoding="utf-8"))


def run(lore, tmp_path, capsys, spec=SPEC, *extra, runner=None) -> Ran:
    out_dir = tmp_path / "run"
    out_dir.mkdir(exist_ok=True)
    capsys.readouterr()
    code = gauntlet_prepare.main(
        ["--spec", spec, "--dir", str(out_dir), "--repo", str(tmp_path), *extra], runner=runner or lore
    )
    captured = capsys.readouterr()
    return Ran(code, captured.out, captured.err, out_dir)


def draft(lore, body=None, name=SPEC) -> str:
    return seed_spec(lore, name, (spec_body() + NO_DECISIONS) if body is None else body, status="draft")


def revision_of(lore, record) -> str:
    return json.loads(lore(["record", "show", "--json", record]).stdout)["revision"]


def snapshot(lore, record):
    """A record's revision with its sidecar, so a status or label write shows as a change as a body write does."""
    doc = json.loads(lore(["record", "show", "--json", record]).stdout)
    return doc["revision"], doc["sidecar"]


# -- the inputs file -------------------------------------------------------------------------------------------


def test_a_draft_spec_yields_a_private_inputs_file_holding_exactly_the_documented_keys(lore, tmp_path, capsys):
    record = draft(lore, spec_body() + NO_DECISIONS + f"\nA stray secret {TOKEN} in the prose.\n")

    r = run(lore, tmp_path, capsys)

    assert (r.code, r.outcome) == (0, "inputs"), r.err
    assert r.fields["inputs"] == [str(r.inputs_path)]
    assert set(r.inputs) == DOCUMENTED_KEYS
    assert stat.S_IMODE(r.inputs_path.stat().st_mode) == 0o600
    assert (r.inputs["spec"], r.inputs["revision"]) == (SPEC, revision_of(lore, record))
    assert "First thing works." in r.inputs["body"]
    assert "A stray secret" in r.inputs["body"]
    assert TOKEN not in r.inputs_path.read_text(encoding="utf-8")


@pytest.mark.parametrize("spec", [SPEC, f"spec/{SPEC}"], ids=["bare", "prefixed"])
def test_the_spec_is_found_by_its_bare_or_prefixed_name(lore, tmp_path, capsys, spec):
    draft(lore)

    r = run(lore, tmp_path, capsys, spec)

    assert (r.outcome, r.inputs["spec"]) == ("inputs", SPEC)


def test_the_stored_revision_changes_when_the_spec_body_changes(lore, tmp_path, capsys):
    record = draft(lore)
    first = run(lore, tmp_path, capsys).inputs["revision"]
    done = lore(["record", "update", record, "--base", first], spec_body() + NO_DECISIONS + "\nOne more line.\n")
    assert done.returncode == 0, done.stderr

    second = run(lore, tmp_path, capsys).inputs

    assert second["revision"] != first
    assert second["revision"] == revision_of(lore, record)
    assert "One more line." in second["body"]


# -- the refusals ----------------------------------------------------------------------------------------------


def seed_ready(lore):
    seed_spec(lore, SPEC, spec_body() + NO_DECISIONS, status="ready")
    return SPEC


def seed_adr(lore):
    done = lore(["record", "create", "--kind", "adr", "--title", "an adr", "--status", "draft"], "# An adr\n")
    assert done.returncode == 0, done.stderr
    return done.stdout.splitlines()[0]


def seed_task_id(lore):
    return seed_task(lore, "a task", "A task.\n", "open", f"spec/{SPEC}", labels=())


def seed_unverified_criterion(lore):
    body = spec_body({"AC1": "First thing works. *Verified by: automated assertion.*", "AC2": "No trailer here."})
    draft(lore, body + NO_DECISIONS)
    return SPEC


def seed_duplicate_heading(lore):
    draft(lore, spec_body() + "\n" + spec_body() + NO_DECISIONS)
    return SPEC


def seed_blank_body(lore):
    draft(lore, "# A spec\n\n   \n")
    return SPEC


@pytest.mark.parametrize(
    "seed, code",
    [
        (seed_ready, "status-not-draft"),
        (seed_adr, "not-a-spec"),
        (seed_task_id, "not-a-spec"),
        (seed_unverified_criterion, "integrity-violation"),
        (seed_duplicate_heading, "duplicate-acceptance-criteria-heading"),
        (seed_blank_body, "no-acceptance-criteria"),
    ],
    ids=["ready-spec", "adr", "task-id", "unverified-criterion", "duplicate-heading", "no-criteria-heading"],
)
def test_a_spec_that_cannot_be_gauntleted_is_refused_with_its_reason_code_and_no_inputs_file(
    seed, code, lore, tmp_path, capsys
):
    spec = seed(lore)

    r = run(lore, tmp_path, capsys, spec)

    assert (r.code, r.outcome) == (0, "refused"), r.err
    assert r.fields["reason-code"] == [code]
    assert r.fields["remedy"] and r.fields["remedy"][0].strip()
    assert not r.inputs_path.exists()


def test_a_refused_criterion_names_the_criterion_at_fault_in_a_scrubbed_detail_line(lore, tmp_path, capsys):
    draft(lore, spec_body({"AC1": f"Uses `{TOKEN}` and `src/gate.py` here. *Verified by: automated assertion.*"})
          + NO_DECISIONS)

    r = run(lore, tmp_path, capsys)

    assert r.outcome == "refused"
    assert "AC1" in r.fields["detail"][0]
    assert TOKEN not in "".join(r.fields["detail"])


def test_a_spec_with_no_criterion_identifiers_proceeds_with_a_note_that_the_content_bars_were_not_applied(
    lore, tmp_path, capsys
):
    draft(lore, "# Legacy\n\n## Acceptance Criteria\n\n- It works for the user.\n" + NO_DECISIONS)

    r = run(lore, tmp_path, capsys)

    assert (r.outcome, r.code) == ("inputs", 0), r.err
    assert any("criterion-content bars were not applied" in n for n in r.fields["note"])
    assert any("criterion-content bars were not applied" in n for n in r.inputs["notes"])


def test_a_spec_name_that_fails_the_safe_shape_reaches_no_lore_call(tmp_path, capsys):
    calls = []

    def runner(argv, stdin=None):
        calls.append(argv)
        raise AssertionError("lore was called")

    r = run(None, tmp_path, capsys, "../escape", runner=runner)

    assert (r.outcome, r.fields["reason-code"]) == ("refused", ["invalid-name"])
    assert calls == []
    assert not r.inputs_path.exists()


def test_a_task_or_adr_id_reaches_no_lore_call(tmp_path, capsys):
    calls = []

    def runner(argv, stdin=None):
        calls.append(argv)
        raise AssertionError("lore was called")

    r = run(None, tmp_path, capsys, "adr/some-adr", runner=runner)

    assert (r.outcome, r.fields["reason-code"]) == ("refused", ["not-a-spec"])
    assert calls == []


# -- the advisory and the decisions checks ---------------------------------------------------------------------


def test_ready_gate_refusals_are_input_lines_and_never_stop_the_run(lore, tmp_path, capsys):
    draft(lore)

    r = run(lore, tmp_path, capsys)

    assert r.outcome == "inputs"
    assert any("AC2" in line and "ready-no-class" in line for line in r.inputs["ready_lines"])


def test_a_decisions_finding_becomes_an_input_line_and_never_stops_the_run(lore, tmp_path, capsys):
    draft(lore, spec_body() + "\n## Decisions\n\n- **D1.** Keep it as it is → AC9\n")

    r = run(lore, tmp_path, capsys)

    assert r.outcome == "inputs", r.fields
    assert any(line.startswith("decision-finding: ") and "D1" in line for line in r.inputs["decision_lines"])


def test_a_spec_with_no_decisions_finding_carries_the_all_clear_line(lore, tmp_path, capsys):
    draft(lore, spec_body() + "\n## Decisions\n\n- **D1.** Keep it as it is → AC1\n")

    r = run(lore, tmp_path, capsys)

    assert r.inputs["decision_lines"] == ["decisions-check: ok"]


def test_an_unset_decisions_cutoff_refuses_the_run(lore, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(decisions_gate, "DECISIONS_LIST_CUTOFF", None)
    draft(lore, spec_body())

    r = run(lore, tmp_path, capsys)

    assert (r.outcome, r.fields["reason-code"]) == ("refused", ["decisions-cutoff-unset"])
    assert not r.inputs_path.exists()


# -- the maturity block ----------------------------------------------------------------------------------------


def test_the_maturity_block_is_what_the_renderer_makes_for_the_spec_stamp(lore, tmp_path, capsys):
    body = spec_body() + NO_DECISIONS + "\n## Maturity\n\n- trailhead: prototype\n"
    draft(lore, body)
    level, basis, entries = maturity_bars.resolve_level(body, None)
    expected = maturity_bars.render(level, basis, entries, *maturity_bars.find_waivers(body))

    r = run(lore, tmp_path, capsys)

    assert r.inputs["maturity"] == {"level": "prototype", "basis": "stamp", "block": expected}


def test_a_refused_stamp_refuses_the_step_with_the_stamps_own_reason_code(lore, tmp_path, capsys):
    draft(lore, spec_body() + NO_DECISIONS + "\n## Maturity\n\n- trailhead: sky-high\n")

    r = run(lore, tmp_path, capsys)

    assert (r.outcome, r.fields["reason-code"]) == ("refused", ["invalid-level"])
    assert not r.inputs_path.exists()


def test_a_spec_with_no_stamp_takes_the_repositorys_agent_instruction_file(lore, tmp_path, capsys):
    (tmp_path / "CLAUDE.md").write_text("## Project Maturity\n\nprototype\n", encoding="utf-8")
    draft(lore)

    r = run(lore, tmp_path, capsys)

    assert (r.inputs["maturity"]["level"], r.inputs["maturity"]["basis"]) == ("prototype", "agent-instruction-file")


# -- nothing is written to a record ----------------------------------------------------------------------------


def test_a_prepared_and_a_refused_run_leave_every_record_as_it_was(lore, tmp_path, capsys):
    record = draft(lore)
    seed_spec(lore, "other-spec", spec_body() + NO_DECISIONS, status="ready")
    before = snapshot(lore, record), snapshot(lore, "spec/other-spec")

    run(lore, tmp_path, capsys)
    run(lore, tmp_path, capsys, "other-spec")

    assert (snapshot(lore, record), snapshot(lore, "spec/other-spec")) == before
