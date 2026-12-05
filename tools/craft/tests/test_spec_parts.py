"""spec_parts.py: each slice step reads only the parts of a spec it decides on.

Every test drives the script's `main` with an in-process `LoreRunner` over a real vault, so each read goes
through real lore. No command here writes a record: tests that say so compare each record's revision before and
after.
"""

from __future__ import annotations

import json
import stat
import sys
from pathlib import Path

import pytest

from _lore_runner import LoreRunner

_SCRIPTS = Path(__file__).resolve().parents[1] / "plugins" / "craft" / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import spec_parts as sp  # noqa: E402

CRITERIA = {
    "AC1": "First thing works. *Verified by: automated assertion.*",
    "AC2": "Second thing works. *Verified by: manual check.*",
    "AC3": "Third thing works. *Verified by: automated assertion.*",
}

ENTRY = """- **F1.** A deferred cleanup
  - status: open
  - what: a helper is duplicated
  - where: `a.py`
  - found: while building the first slice
"""


def spec_body(criteria=None, ledger=None, gauntlet=None, questions=None, followups=None, waiting=None):
    criteria = CRITERIA if criteria is None else criteria
    out = "# The spec\n\n## Acceptance Criteria\n\n"
    out += "".join(f"- **{cid}.** {text}\n" for cid, text in criteria.items())
    if questions:
        out += f"\n## Open Questions\n\n{questions}\n"
    if gauntlet:
        out += f"\n## Gauntlet\n\n{gauntlet}\n"
    if ledger is not None:
        out += "\n## Slices\n\n" + "".join(f"{line}\n" for line in ledger)
    if followups:
        out += f"\n## Follow-ups\n\n{followups}"
    if waiting:
        out += f"\n## Waiting\n\n{waiting}"
    return out


def seed_spec(lore, name, body, status="ready"):
    done = lore(["record", "create", "--kind", "spec", "--title", name, "--status", status], body)
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines()[0] == f"spec/{name}"
    return f"spec/{name}"


def seed_task(lore, title, body, status, spec, labels=("craft/slice-parent=",), parent=None):
    argv = ["record", "create", "--kind", "task", "--title", title, "--status", status, "--related", f"spec={spec}"]
    for label in labels:
        argv += ["--label", label]
    done = lore(argv, body)
    assert done.returncode == 0, done.stderr
    return done.stdout.splitlines()[0]


def seed_done_slice(lore, spec, title="first slice", covers="AC1", claim="you can do the first thing."):
    body = f"**Value claim:** {claim}\n\n**Covers:** {covers}\n"
    return seed_task(lore, title, body, "done", spec)


def revisions(lore, ids):
    """Each record's revision and sidecar (status, labels, links, update time), so a write to a label or a
    status shows as a change as a body write does."""
    out = {}
    for record_id in ids:
        shown = lore(["record", "show", "--json", record_id])
        assert shown.returncode == 0, shown.stderr
        doc = json.loads(shown.stdout)
        out[record_id] = (doc["revision"], doc["sidecar"])
    return out


def run(lore, capsys, *argv):
    rc = sp.main(list(argv), runner=lore)
    captured = capsys.readouterr()
    return rc, captured.out, captured.err


def code_of(err):
    lines = [line for line in err.splitlines() if "reason-code:" in line]
    assert lines, err
    return lines[-1].split("reason-code:")[1].strip()


@pytest.fixture
def lore(tmp_path):
    return LoreRunner(tmp_path / "lore")


@pytest.mark.parametrize(
    ("ids", "expected"),
    [
        ("AC2", "AC2: Second thing works.\n"),
        ("AC3,AC1", "AC3: Third thing works.\nAC1: First thing works.\n"),
    ],
    ids=["one", "many-in-the-order-asked"],
)
def test_criteria_prints_each_requested_criterion_by_number(ids, expected, lore, capsys):
    seed_spec(lore, "the-spec", spec_body())
    rc, out, err = run(lore, capsys, "criteria", "--spec", "the-spec", "--ids", ids)
    assert (rc, out) == (0, expected), err


@pytest.mark.parametrize("ids", ["AC9", "AC1,AC9"], ids=["only-absent", "one-of-many-absent"])
def test_criteria_refuses_an_id_the_spec_does_not_hold_and_prints_nothing(ids, lore, capsys):
    seed_spec(lore, "the-spec", spec_body())
    rc, out, err = run(lore, capsys, "criteria", "--spec", "the-spec", "--ids", ids)
    assert (rc, out, code_of(err)) == (1, "", "criterion-not-found")
    assert "AC9" in err


def test_section_prints_the_named_section_alone(lore, capsys):
    seed_spec(lore, "the-spec", spec_body(questions="Is it fast?", gauntlet="long gauntlet text"))
    rc, out, err = run(lore, capsys, "section", "--spec", "the-spec", "--name", "Open Questions")
    assert (rc, out) == (0, "## Open Questions\n\nIs it fast?\n"), err


def test_section_refuses_a_heading_the_spec_does_not_have(lore, capsys):
    seed_spec(lore, "the-spec", spec_body())
    rc, out, err = run(lore, capsys, "section", "--spec", "the-spec", "--name", "Open Questions")
    assert (rc, out, code_of(err)) == (1, "", "section-not-found")


@pytest.mark.parametrize(("done_slice", "covered"), [(True, ["AC1"]), (False, [])], ids=["done-slice", "none-done"])
def test_slice_inputs_counts_a_done_slice_missing_from_the_ledger_as_covered_without_writing(
    done_slice, covered, lore, capsys, tmp_path
):
    spec = seed_spec(lore, "the-spec", spec_body(ledger=[]))
    ids = [spec]
    if done_slice:
        ids.append(seed_done_slice(lore, "the-spec"))
    before = revisions(lore, ids)
    out_file = tmp_path / "inputs.json"
    rc, _, err = run(lore, capsys, "slice-inputs", "--spec", "the-spec", "--out", str(out_file))
    assert rc == 0, err
    tokens = json.loads(out_file.read_text())["tokens"]
    assert tokens["covered"] == covered
    assert tokens["candidates"] == [c for c in CRITERIA if c not in covered]
    assert revisions(lore, ids) == before


def test_slice_inputs_extends_a_ledger_line_that_lacks_its_parents_coverage(lore, capsys, tmp_path):
    parent = seed_done_slice(lore, "the-spec", title="legacy slice")
    legacy = f"- **legacy slice** — you can do the first thing. (`{parent}`, closed {'2026-01-02'})"
    seed_spec(lore, "the-spec", spec_body(ledger=[legacy]))
    out_file = tmp_path / "inputs.json"
    rc, _, err = run(lore, capsys, "slice-inputs", "--spec", "the-spec", "--out", str(out_file))
    assert rc == 0, err
    assert json.loads(out_file.read_text())["tokens"]["covered"] == ["AC1"]


def test_snapshot_names_only_slice_parents_and_the_spec_revision(lore, capsys, tmp_path):
    spec = seed_spec(lore, "the-spec", spec_body(ledger=[]))
    parent = seed_task(lore, "open slice", "**Value claim:** x.\n", "in-progress", "the-spec")
    seed_task(lore, "a follow-up", "left over\n", "open", "the-spec", labels=())
    seed_task(lore, "a done slice", "**Value claim:** y.\n**Covers:** AC1\n", "done", "the-spec")
    out_file = tmp_path / "inputs.json"
    rc, _, err = run(lore, capsys, "slice-inputs", "--spec", "the-spec", "--out", str(out_file))
    assert rc == 0, err
    snapshot = json.loads(out_file.read_text())["snapshot"]
    assert snapshot == {
        "spec": "the-spec",
        "spec_revision": revisions(lore, [spec])[spec][0],
        "open_slice_parents": [parent.removeprefix("task/")],
    }


def test_a_loose_search_hit_for_an_unlabelled_task_is_not_an_open_slice(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[]))
    parent = seed_task(lore, "open slice", "**Value claim:** x.\n", "in-progress", "the-spec")
    seed_task(lore, "a follow-up", "left over\n", "open", "the-spec", labels=())
    loose = lore(["search", "kind:task related-spec:the-spec", "--json", "--limit", "100"])
    lore.inject(["search"], returncode=0, stdout=loose.stdout)
    out_file = tmp_path / "inputs.json"
    rc, _, err = run(lore, capsys, "slice-inputs", "--spec", "the-spec", "--out", str(out_file))
    assert rc == 0, err
    assert json.loads(out_file.read_text())["snapshot"]["open_slice_parents"] == [parent.removeprefix("task/")]


@pytest.mark.parametrize("spec", ["../escape", "-flag", "has space"], ids=["dotdot", "leading-dash", "space"])
def test_a_spec_name_failing_the_safe_shape_stops_before_any_lore_call(spec, lore, capsys, tmp_path):
    rc, out, err = run(lore, capsys, "slice-inputs", f"--spec={spec}", "--out", str(tmp_path / "x.json"))
    assert (rc, out, code_of(err)) == (2, "", "invalid-name")
    assert lore.calls == []


@pytest.mark.parametrize("vault", ["../escape", "-flag", "has space"], ids=["dotdot", "leading-dash", "space"])
def test_a_vault_name_failing_the_safe_shape_stops_before_any_lore_call(vault, lore, capsys, tmp_path):
    out_file = str(tmp_path / "x.json")
    rc, out, err = run(lore, capsys, "slice-inputs", "--spec", "the-spec", f"--vault={vault}", "--out", out_file)
    assert (rc, out, code_of(err)) == (2, "", "invalid-name")
    assert lore.calls == []


def test_a_task_name_from_lore_failing_the_safe_shape_never_reaches_a_command(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[]))
    vault_dir = lore(["vault", "ls"]).stdout.split("\t")[2].strip()
    hit = {"id": f"{vault_dir}/task/bad name", "vault": vault_dir, "kind": "task"}
    lore.inject(["search"], returncode=0, stdout=json.dumps({"hits": [hit], "truncated": False}))
    rc, _, err = run(lore, capsys, "slice-inputs", "--spec", "the-spec", "--out", str(tmp_path / "x.json"))
    assert (rc, code_of(err)) == (2, "invalid-name")
    assert not any("bad name" in " ".join(argv) for argv, _ in lore.calls)


def test_the_inputs_file_holds_only_the_listed_parts(lore, capsys, tmp_path):
    long_gauntlet = "\n".join(f"GAUNTLET-LINE-{i} a finding" for i in range(40))
    parent = seed_done_slice(lore, "the-spec", claim="LEDGER-CLAIM-TEXT slice")
    ledger = [f"- **first slice** — LEDGER-CLAIM-TEXT slice. (`{parent}`, closed 2026-01-02, covers AC1)"]
    spec_text = spec_body(
        ledger=ledger, gauntlet=long_gauntlet, questions="Should it be fast?", followups=ENTRY
    )
    seed_spec(lore, "the-spec", spec_text)
    out_file = tmp_path / "inputs.json"
    rc, _, err = run(lore, capsys, "slice-inputs", "--spec", "the-spec", "--out", str(out_file))
    assert rc == 0, err
    text = out_file.read_text()
    inputs = json.loads(text)
    assert sorted(inputs) == [
        "basis", "close_stuck", "entries", "left", "open_questions", "snapshot", "spec", "tokens",
    ]
    assert "GAUNTLET-LINE" not in text and "LEDGER-CLAIM-TEXT" not in text
    assert inputs["open_questions"] == "Should it be fast?"
    assert [e["id"] for e in inputs["entries"]] == ["F1"]
    assert inputs["left"] == {"AC2": "Second thing works.", "AC3": "Third thing works."}
    assert stat.S_IMODE(out_file.stat().st_mode) == 0o600


def test_the_inputs_file_refuses_a_symlink_as_its_target(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[]))
    target = tmp_path / "real.json"
    target.write_text("{}")
    link = tmp_path / "inputs.json"
    link.symlink_to(target)
    rc, _, err = run(lore, capsys, "slice-inputs", "--spec", "the-spec", "--out", str(link))
    assert (rc, code_of(err)) == (2, "unsafe-output")
    assert target.read_text() == "{}"
