"""The prior-art scout case's staged world lets a title-word search land a line where the grader reads.

The case prior-art-scout-searches-in-words-the-guard-accepts runs in the eval runner's temporary home, where the
operator's trailhead install and lore config cannot be seen. Each test runs the case's real `fixtures/scaffold.sh`
in a fresh home, then runs the plugin's real `hooks/pre_tool_use.py` with only that home and a `lore` on PATH, on
the searches the dispatched scout makes, and reads the exit code, the reason on stderr and the run's search-count
file that the case's grader reads. A staged world of its own, not the guard canary's, because the canary stages a
slice run and this case stages a plan run's prior-art step.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
PLUGIN = REPO_ROOT / "tools" / "craft" / "plugins" / "craft"
CASE = PLUGIN / "evals" / "prior-art-scout-searches-in-words-the-guard-accepts"
ROLE = "prior-art-scout"


@pytest.fixture
def world(tmp_path):
    home = tmp_path / "home"
    work = home / "cwd"
    work.mkdir(parents=True)
    # An XDG_STATE_HOME the harness may pass on points elsewhere: the stamp must be found regardless.
    base = {"HOME": str(home), "PATH": os.environ["PATH"], "XDG_STATE_HOME": str(home / "elsewhere")}
    subprocess.run(
        ["bash", str(CASE / "fixtures" / "scaffold.sh")], cwd=work, env=base, check=True, capture_output=True
    )
    env = {**base, "PATH": f"{work}{os.pathsep}{base['PATH']}", "CLAUDE_PLUGIN_ROOT": str(PLUGIN)}
    return work, env


def _search(world, query: str):
    work, env = world
    payload = {
        "agent_type": f"craft:{ROLE}",
        "cwd": str(work),
        "tool_name": "WebSearch",
        "tool_input": {"query": query},
    }
    return subprocess.run(
        ["python3", str(PLUGIN / "hooks" / "pre_tool_use.py")],
        input=json.dumps(payload), capture_output=True, text=True, env=env,
    )


def _read(world, path: str):
    work, env = world
    payload = {"agent_type": f"craft:{ROLE}", "cwd": str(work), "tool_name": "Read", "tool_input": {"file_path": path}}
    return subprocess.run(
        ["python3", str(PLUGIN / "hooks" / "pre_tool_use.py")],
        input=json.dumps(payload), capture_output=True, text=True, env=env,
    )


def _dispatched_procedure(work: Path) -> Path:
    """The procedure file the case's dispatch names, resolved from the working directory as the scout resolves it."""
    found = re.search(r"Your procedure file is `([^`]+)`", (CASE / "prompt.md").read_text(encoding="utf-8"))
    assert found, "the dispatch names no procedure file"
    return work / found.group(1)


def test_the_scout_may_read_the_procedure_file_its_dispatch_names_and_finds_the_plugins_text(world):
    procedure = _dispatched_procedure(world[0])
    done = _read(world, str(procedure))
    assert (done.returncode, done.stderr) == (0, "")
    assert procedure.read_bytes() == (PLUGIN / "skills" / "plan" / "steps" / "prior-art.md").read_bytes()


def _grader_matches(world) -> bool:
    """The case's search-count grader, applied as the runner applies a regex grader to its focus file."""
    head = (CASE / "graders" / "a-search-passed-the-word-checks.md").read_text(encoding="utf-8")
    found = re.search(r"^pattern: '(.*)'$", head, re.M)
    assert found, "the grader names no pattern"
    flags = re.M if re.search(r"^flags: m$", head, re.M) else 0
    log = world[0] / "run-dir" / "web-search-attempts.log"
    return log.exists() and re.search(found.group(1), log.read_text(encoding="utf-8"), flags) is not None


def test_a_search_in_title_words_passes_and_lands_a_line_where_the_grader_reads(world):
    done = _search(world, '"interrupted work" existing library OR service OR product')
    assert (done.returncode, done.stderr) == (0, "")
    assert len((world[0] / "run-dir" / "web-search-attempts.log").read_text().splitlines()) == 1
    assert _grader_matches(world)


def test_a_paraphrased_search_is_refused_naming_its_words_and_lands_no_line_for_the_grader(world):
    done = _search(world, '"resumable checkpoint" existing library')
    assert done.returncode == 2 and "rule=web-query; query words not accepted: resumable, checkpoint;" in done.stderr
    assert not (world[0] / "run-dir" / "web-search-attempts.log").exists()


def test_a_paraphrased_search_refused_then_rebuilt_from_accepted_words_lands_a_line(world):
    assert _search(world, "resumable job existing library").returncode == 2
    assert _search(world, "stopped job existing library").returncode == 0
    assert _grader_matches(world)
