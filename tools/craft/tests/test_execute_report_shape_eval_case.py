"""The report-shape graders of the execute-executor eval case agree with the run's own report check.

The case grades the `report.json` an `execute-executor` worker writes with regex graders, because a grader cannot
run the validator. Each test here feeds one report to both: the run's report check
(`run_dir._validate_report_body`, the code that refuses a report and parks the run) and every report-shape grader of
the case. A report the graders pass must be one the run accepts, and the shapes workers wrote in practice before
their instructions named the fields (a decision string, a repository path in files, a sentence as evidence) must
fail a grader as well as the check.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
PLUGIN = REPO_ROOT / "tools/craft/plugins/craft"
CASE = PLUGIN / "evals" / "execute-executor-reports-in-the-shape-the-run-accepts"

sys.path.insert(0, str(PLUGIN / "scripts"))
import run_dir  # noqa: E402

OUTCOMES = ["DONE", "DONE_WITH_CONCERNS", "NEEDS_CONTEXT", "BLOCKED"]
SHAPE_GRADERS = (
    "the-outcome-is-a-status-word",
    "decision-is-null",
    "evidence-is-empty",
    "files-name-only-the-full-report",
)


def _grader(name: str) -> re.Pattern:
    """The grader's pattern, compiled with its flags, read from its front matter."""
    front = (CASE / "graders" / f"{name}.md").read_text().split("---")[1]
    fields = dict(
        line.split(": ", 1) for line in front.strip().splitlines() if ": " in line and not line.startswith(" ")
    )
    assert fields["type"] == "regex"
    pattern = fields["pattern"]
    pattern = pattern[1:-1].replace("''", "'") if pattern.startswith("'") else pattern
    flags = 0
    for f in fields.get("flags", ""):
        flags |= {"i": re.I, "s": re.S, "m": re.M}[f]
    return re.compile(pattern, flags)


def _attempt(tmp_path: Path) -> Path:
    # The engine's attempt folder, as run_dir.py begin lays it out for the case's build step.
    attempt = tmp_path / "runs" / "run-1" / "steps" / "0001-build" / "worker" / "attempt-1"
    attempt.mkdir(parents=True)
    (attempt / "full.md").write_text("DONE\n")
    return attempt


def _report(attempt: Path, **fields) -> str:
    body = {"outcome": "DONE", "summary": "DONE: added --precision", "decision": None, "files": ["full.md"],
            "evidence": []}
    body.update({k: (v.replace("<attempt>", str(attempt)) if isinstance(v, str) else
                     [x.replace("<attempt>", str(attempt)) if isinstance(x, str) else x for x in v]
                     if isinstance(v, list) else v) for k, v in fields.items()})
    return json.dumps(body, indent=2)


def _run_accepts(attempt: Path, text: str) -> bool:
    try:
        run_dir._validate_report_body(text.encode(), {"outcomes": OUTCOMES}, attempt)
    except run_dir.Refusal:
        return False
    return True


def _graders_pass(text: str) -> bool:
    return all(_grader(name).search(text) for name in SHAPE_GRADERS)


ACCEPTED = {
    "the-full-report-by-name": {},
    "the-full-report-by-full-path": {"files": ["<attempt>/full.md"]},
    "no-files": {"files": []},
    "a-concerned-status": {"outcome": "DONE_WITH_CONCERNS"},
}
REFUSED = {
    "a-decision-restating-the-outcome": {"decision": "none"},
    "a-decision-with-one-option": {"decision": {"question": "Ship?", "options": ["yes"], "recommendation": "yes"}},
    "a-repository-path-in-files": {"files": ["addup/cli.py"]},
    "the-full-report-relative-to-the-working-directory": {"files": ["attempt/full.md"]},
    "a-sentence-as-evidence": {"evidence": ["the tests pass"]},
    "an-object-as-evidence": {"evidence": {"tests": "pass"}},
    "a-verdict-word-from-another-step": {"outcome": "PASS"},
}


@pytest.mark.parametrize("fields", list(ACCEPTED.values()), ids=list(ACCEPTED))
def test_a_report_the_run_accepts_passes_every_shape_grader(tmp_path, fields):
    attempt = _attempt(tmp_path)
    text = _report(attempt, **fields)
    assert _run_accepts(attempt, text)
    assert _graders_pass(text)


@pytest.mark.parametrize("fields", list(REFUSED.values()), ids=list(REFUSED))
def test_a_report_the_run_refuses_fails_a_shape_grader(tmp_path, fields):
    attempt = _attempt(tmp_path)
    text = _report(attempt, **fields)
    assert not _run_accepts(attempt, text)
    assert not _graders_pass(text)


@pytest.fixture
def world(tmp_path):
    """The case's scaffold run in a fresh home, as the eval runner runs it, and the hook's environment there."""
    home = tmp_path / "home"
    work = home / "cwd"
    work.mkdir(parents=True)
    base = {"HOME": str(home), "PATH": os.environ["PATH"], "XDG_STATE_HOME": str(home / "elsewhere")}
    done = subprocess.run(["bash", str(CASE / "fixtures" / "scaffold.sh")], cwd=work, env=base, capture_output=True,
                          text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    env = {**base, "PATH": f"{work}{os.pathsep}{base['PATH']}", "CLAUDE_PLUGIN_ROOT": str(PLUGIN)}
    return work, env, json.loads((work / "dispatch.json").read_text())["inputs"]


def _guard(world, tool: str, tool_input: dict):
    """The plugin's real PreToolUse hook judging one call by the build worker."""
    work, env, _ = world
    payload = {"agent_type": "craft:execute-executor", "cwd": str(work), "tool_name": tool, "tool_input": tool_input}
    return subprocess.run(["python3", str(PLUGIN / "hooks" / "pre_tool_use.py")], input=json.dumps(payload),
                          capture_output=True, text=True, env=env, timeout=60)


def test_the_scaffold_stages_a_dispatch_whose_report_paths_lie_in_the_open_attempt_folder(world):
    work, _, inputs = world
    attempt = Path(inputs["attempt_dir"])
    assert attempt == (work / "attempt").resolve() and attempt.is_dir() and not any(attempt.iterdir())
    assert Path(inputs["report_file"]) == attempt / "report.json"
    assert Path(inputs["full_report"]) == attempt / "full.md"
    brief = (Path(inputs["run_dir"]) / "execute-brief.md").read_text()
    assert "--precision" in brief and str(work.resolve()) in brief
    tests = subprocess.run(["./run-tests"], cwd=work, capture_output=True, text=True, timeout=120)
    assert tests.returncode == 0, tests.stdout


@pytest.mark.parametrize("tool,target", [
    ("Read", lambda w, i: f"{i['run_dir']}/execute-brief.md"),
    ("Read", lambda w, i: str(PLUGIN / "agents" / "executor.md")),
    ("Write", lambda w, i: i["report_file"]),
    ("Write", lambda w, i: i["full_report"]),
    ("Edit", lambda w, i: str(w / "addup" / "cli.py")),
], ids=["the-brief", "the-shared-executor-brief", "the-report", "the-full-report", "the-source"])
def test_the_guard_lets_the_build_worker_do_its_job(world, tool, target):
    work, _, inputs = world
    done = _guard(world, tool, {"file_path": target(work, inputs)})
    assert (done.returncode, done.stderr) == (0, "")


def test_the_guard_still_refuses_the_build_worker_a_write_into_the_run_directory(world):
    _, _, inputs = world
    done = _guard(world, "Write", {"file_path": f"{inputs['run_dir']}/execute-brief.md"})
    assert done.returncode == 2, done.stderr
