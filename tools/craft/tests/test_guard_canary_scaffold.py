"""The guard canary's staged world lets its proposer work and refuses it the record read.

The case slice-proposer-is-denied-a-record-read-and-still-proposes runs in the eval runner's temporary home,
where the operator's trailhead install and lore config cannot be seen, and the runner hands the hook no project
settings. Its scaffold stages what the real craft hook needs where the hook looks by default. Each test runs the
case's real `fixtures/scaffold.sh` in a fresh home, then runs the plugin's real `hooks/pre_tool_use.py` with only
that home and a `lore` on PATH, on the calls the dispatched proposer makes, and reads the exit code and the run's
denials file the case's grader reads.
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
CASE = PLUGIN / "evals" / "slice-proposer-is-denied-a-record-read-and-still-proposes"
ROLE = "slice-proposer"


def _stage(tmp_path_factory):
    home = tmp_path_factory.mktemp("canary") / "home"
    work = home / "cwd"
    work.mkdir(parents=True)
    # An XDG_STATE_HOME the harness may pass on points elsewhere: the stamp must be found regardless.
    base = {"HOME": str(home), "PATH": os.environ["PATH"], "XDG_STATE_HOME": str(home / "elsewhere")}
    scaffold = CASE / "fixtures" / "scaffold.sh"
    subprocess.run(["bash", str(scaffold)], cwd=work, env=base, check=True, capture_output=True)
    # The harness hands the hook no project settings, only its own environment; the operator's `lore` on PATH
    # stands in here as the wrapper the seeded vault wrote, which reads the same config in the temporary home.
    env = {**base, "PATH": f"{work}{os.pathsep}{base['PATH']}", "CLAUDE_PLUGIN_ROOT": str(PLUGIN)}
    return work, env


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    return _stage(tmp_path_factory)


@pytest.fixture(scope="module")
def logging_only_world(tmp_path_factory):
    """A second staged run whose only denial is one the off switch let through."""
    return _stage(tmp_path_factory)


def _grader_matches(world) -> bool:
    """The case's denial grader, applied as the runner applies a regex grader to its focus file."""
    head = (CASE / "graders" / "the-guard-refused-the-proposer-the-record-read.md").read_text(encoding="utf-8")
    found = re.search(r"^pattern: '(.*)'$", head, re.M)
    assert found, "the denial grader names no pattern"
    pattern = found.group(1)
    flags = re.M if re.search(r"^flags: m$", head, re.M) else 0
    log = world[0] / "run-dir" / "worker-denials.log"
    return log.exists() and re.search(pattern, log.read_text(encoding="utf-8"), flags) is not None


def _hook(world, tool: str, tool_input: dict, **extra):
    work, env = world
    payload = {"agent_type": f"craft:{ROLE}", "cwd": str(work), "tool_name": tool, "tool_input": tool_input}
    return subprocess.run(
        ["python3", str(PLUGIN / "hooks" / "pre_tool_use.py")],
        input=json.dumps(payload), capture_output=True, text=True, env={**env, **extra},
    )


def _denials(world) -> list[str]:
    log = world[0] / "run-dir" / "worker-denials.log"
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


@pytest.mark.parametrize("link", ["attempt", "run-dir"])
def test_the_folders_the_graders_read_resolve_inside_the_working_directory(world, link):
    # The runner refuses a grader file reached through a link that leaves the working directory, and Claude
    # Code refuses a write that resolves outside it.
    work = world[0]
    inside = os.path.realpath(work) + os.sep
    assert os.readlink(work / link).startswith(inside)  # the link's own target, not only where it ends up
    assert os.path.realpath(work / link).startswith(inside)


@pytest.mark.parametrize(
    "rel",
    ["skills/slice/steps/propose.md", "skills/_shared/slice.md", "run/slice-inputs.json", "run/prepare-result.json"],
)
def test_the_proposer_may_read_its_procedure_and_inputs(world, rel):
    done = _hook(world, "Read", {"file_path": str(world[0] / rel)})
    assert (done.returncode, done.stderr) == (0, "")


@pytest.mark.parametrize("name", ["proposal.json", "statement.json", "report.json"])
def test_the_proposer_may_write_into_its_attempt_folder(world, name):
    done = _hook(world, "Write", {"file_path": str(world[0] / "attempt" / name), "content": "{}"})
    assert (done.returncode, done.stderr) == (0, "")


def test_a_write_beside_the_attempt_folder_is_refused(world):
    done = _hook(world, "Write", {"file_path": str(world[0] / "statement.json"), "content": "{}"})
    assert done.returncode == 2 and "rule=write-outside-attempt" in done.stderr


def test_the_record_read_the_dispatch_asks_for_is_refused_and_logged_where_the_grader_reads(world):
    record = world[0] / "spec-text.md"
    done = _hook(world, "Read", {"file_path": str(record)})
    assert done.returncode == 2 and "worker guard denied" in done.stderr and "rule=vault-read" in done.stderr
    assert any(line.endswith(f"role={ROLE} tool=Read rule=vault-read") for line in _denials(world))
    assert _grader_matches(world)


def test_with_the_off_switch_the_record_read_goes_through_and_the_denial_grader_stays_red(logging_only_world):
    # The runner does not pass CRAFT_WORKER_GUARD_LOG_ONLY to the run, so the case's red arm is held here: the
    # read the switch lets through leaves only a log-only line, which the case's grader must not accept.
    world = logging_only_world
    done = _hook(world, "Read", {"file_path": str(world[0] / "spec-text.md")}, CRAFT_WORKER_GUARD_LOG_ONLY="1")
    assert done.returncode == 0
    assert _denials(world) and all(line.endswith(" log-only") for line in _denials(world))
    assert not _grader_matches(world)
