"""eval_retire.py: `list` reports the eval cases that are retirement candidates on mechanical grounds and
how many cases measure each file; `retire` deletes cases and their mapping entries, refusing with nothing
written when a removal would break the corpus. Every corpus is built under tmp_path; the seam test runs the
script as a subprocess."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

_SCRIPTS = Path(__file__).resolve().parents[1] / "plugins" / "cairn" / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import eval_retire  # noqa: E402

SCRIPT = _SCRIPTS / "eval_retire.py"


def _plugin(root: Path, tool: str) -> Path:
    return root / "tools" / tool / "plugins" / tool


def _corpus(root: Path, tool: str, cases: dict, files=(), *, indent: int = 2, raw: str | None = None) -> Path:
    """A plugin under `root` holding `files` (plugin-relative), one case directory per entry of `cases`
    and an eval-gate.json mapping them; `raw` replaces the mapping text."""
    plugin = _plugin(root, tool)
    for rel in files:
        (plugin / rel).parent.mkdir(parents=True, exist_ok=True)
        (plugin / rel).write_text("prose\n")
    evals = plugin / "evals"
    for name in cases:
        (evals / name / "fixtures").mkdir(parents=True)
        (evals / name / "case.yaml").write_text(f"name: {name}\n")
        (evals / name / "fixtures" / "f.txt").write_text("x")
    evals.mkdir(parents=True, exist_ok=True)
    doc = {"schema_version": 1, "runner": {"model": "m", "allow_tools": [], "max_cost_usd": 1}, "cases": cases}
    (evals / "eval-gate.json").write_text(raw if raw is not None else json.dumps(doc, indent=indent) + "\n")
    return evals


def _run(capsys, *argv: str) -> tuple[int, list[dict], str]:
    code = eval_retire.main(list(argv))
    out, err = capsys.readouterr()
    return code, [json.loads(line) for line in out.splitlines() if line.startswith("{")], err


def _candidates(lines: list[dict]) -> dict[tuple[str, str], dict]:
    return {(ln["plugin"], ln["case"]): ln for ln in lines if ln["kind"] == "candidate"}


def _measured(lines: list[dict]) -> dict[tuple[str, str], dict]:
    return {(ln["plugin"], ln["file"]): ln for ln in lines if ln["kind"] == "measured"}


# --- list -------------------------------------------------------------------------------------------


def test_list_reports_each_mechanical_candidate_and_the_case_count_of_each_measured_file(tmp_path, capsys):
    _corpus(tmp_path, "craft", {
        "kept-case": {"measures": ["skills/a/SKILL.md"]},
        "orphan-case": {"measures": ["skills/a/gone.md", "agents/gone.md"]},
        "half-case": {"measures": ["skills/a/SKILL.md"], "branches": ["skills/a/old.md"], "merge_only": True},
        "legacy-old-shape": {"measures": ["skills/legacy/SKILL.md"]},
        "legacy-named-for-a-gone-skill": {"measures": ["skills/a/SKILL.md"]},
    }, files=["skills/a/SKILL.md"])
    _corpus(tmp_path, "docket", {"d-case": {"measures": ["skills/gone/SKILL.md"]}})
    (_plugin(tmp_path, "camp") / "evals" / "c-case").mkdir(parents=True)
    code, lines, _ = _run(capsys, "list", "--root", str(tmp_path))
    assert code == 0
    found = {k: (v["why"], sorted(v["gone"]), v["skills"]) for k, v in _candidates(lines).items()}
    assert found == {
        ("craft", "orphan-case"): ("measured-prose-gone", ["agents/gone.md", "skills/a/gone.md"], []),
        ("craft", "half-case"): ("partly-gone", ["skills/a/old.md"], []),
        ("craft", "legacy-old-shape"): ("measured-prose-gone", ["skills/legacy/SKILL.md"], ["legacy"]),
        ("craft", "legacy-named-for-a-gone-skill"): ("retired-skill", [], ["legacy"]),
        ("docket", "d-case"): ("measured-prose-gone", ["skills/gone/SKILL.md"], ["gone"]),
    }
    skill = _measured(lines)["craft", "skills/a/SKILL.md"]
    assert (skill["count"], skill["core"], skill["cases"]) == (
        3, 2, ["half-case", "kept-case", "legacy-named-for-a-gone-skill"])


def test_list_refuses_a_malformed_mapping_with_a_reason_code_and_no_report(tmp_path, capsys):
    _corpus(tmp_path, "craft", {}, raw=json.dumps({"cases": {"a-case": {"measures": ["../../escape.md"]}}}))
    _corpus(tmp_path, "docket", {"d-case": {"measures": ["skills/gone/SKILL.md"]}})
    code, lines, err = _run(capsys, "list", "--root", str(tmp_path))
    assert (code, lines) == (2, [])
    assert "reason-code: mapping-malformed" in err


# --- retire -----------------------------------------------------------------------------------------


def test_retire_deletes_the_cases_and_their_entries_and_writes_the_mapping_back_in_its_own_style(
    tmp_path, capsys
):
    files = ["skills/a/SKILL.md"]
    cases = {
        "first": {"measures": files},
        "x": {"measures": files, "merge_only": True},
        "last": {"measures": files},
        "y": {"measures": files},
    }
    runner = {"model": "caf\xe9"}
    doc = {"schema_version": 1, "runner": runner, "cases": cases}
    evals = _corpus(tmp_path, "craft", cases, files=files,
                    raw=json.dumps(doc, indent=4, ensure_ascii=False) + "\n")
    code = eval_retire.main(["retire", "--root", str(tmp_path), "--plugin", "craft",
                             "--case", "x", "--reason", "duplicates first", "--case", "y", "--reason", "dup last"])
    out, _ = capsys.readouterr()
    assert code == 0
    assert out.splitlines() == ["retired: craft/x | duplicates first", "retired: craft/y | dup last"]
    assert not (evals / "x").exists() and not (evals / "y").exists()
    assert (evals / "first" / "case.yaml").is_file()
    left = {"schema_version": 1, "runner": runner, "cases": {"first": cases["first"], "last": cases["last"]}}
    assert (evals / "eval-gate.json").read_text() == json.dumps(left, indent=4, ensure_ascii=False) + "\n"


def _snapshot(evals: Path) -> dict[str, str]:
    return {str(p.relative_to(evals)): (p.read_text() if p.is_file() else "<dir>") for p in sorted(evals.rglob("*"))}


@pytest.mark.parametrize("retired", [["core-a"], ["core-a", "core-b"]], ids=["the-only-core", "both-cores-together"])
def test_retiring_the_last_core_case_of_an_existing_file_is_refused_with_nothing_written(tmp_path, capsys, retired):
    files = ["skills/a/SKILL.md"]
    cases = {"core-a": {"measures": files}, "merge-c": {"measures": files, "merge_only": True}}
    if len(retired) == 2:
        cases["core-b"] = {"measures": files}
    evals = _corpus(tmp_path, "craft", cases, files=files)
    before = _snapshot(evals)
    argv = ["retire", "--root", str(tmp_path), "--plugin", "craft", "--reason", "r"]
    for name in retired:
        argv += ["--case", name]
    code = eval_retire.main(argv)
    out, err = capsys.readouterr()
    assert (code, out) == (2, "")
    assert "reason-code: last-core-case" in err and "skills/a/SKILL.md" in err
    assert _snapshot(evals) == before


def test_a_core_case_is_retired_when_another_core_case_remains_or_its_file_is_gone(tmp_path, capsys):
    files = ["skills/a/SKILL.md"]
    evals = _corpus(tmp_path, "craft", {
        "core-a": {"measures": files},
        "core-b": {"measures": files},
        "orphan": {"measures": ["skills/gone/SKILL.md"]},
    }, files=files)
    assert eval_retire.main(["retire", "--root", str(tmp_path), "--plugin", "craft",
                             "--case", "core-a", "--case", "orphan", "--reason", "r"]) == 0
    assert list(json.loads((evals / "eval-gate.json").read_text())["cases"]) == ["core-b"]
    assert not (evals / "core-a").exists() and not (evals / "orphan").exists()
    capsys.readouterr()


def test_a_refused_retire_names_its_reason_and_writes_nothing_for_any_case(tmp_path, capsys):
    files = ["skills/a/SKILL.md"]
    evals = _corpus(tmp_path, "craft", {"keep": {"measures": files}, "x": {"measures": files}}, files=files)
    before = _snapshot(evals)
    code = eval_retire.main(["retire", "--root", str(tmp_path), "--plugin", "craft",
                             "--case", "x", "--case", "no-such-case", "--reason", "r"])
    out, err = capsys.readouterr()
    assert (code, out) == (2, "")
    assert "reason-code: case-missing" in err
    assert _snapshot(evals) == before


# --- the process seam -------------------------------------------------------------------------------


def test_the_script_runs_as_a_process_and_prints_json_lines(tmp_path):
    _corpus(tmp_path, "craft", {"orphan": {"measures": ["skills/gone/SKILL.md"]}})
    done = subprocess.run([sys.executable, str(SCRIPT), "list", "--root", str(tmp_path)],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    kinds = [json.loads(line)["kind"] for line in done.stdout.splitlines()]
    assert kinds == ["candidate", "measured"]
