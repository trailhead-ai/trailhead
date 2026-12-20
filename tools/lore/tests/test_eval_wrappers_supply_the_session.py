"""An eval case's lore wrappers log to the case's own session.

A real session's lore calls land in that session because Claude Code sets
``CLAUDE_CODE_SESSION_ID`` for it. In an eval run that variable names the runner's session, which no
grader can know, while the graders read the case's fixed session. So each case's scaffold writes
wrappers that supply the case's session themselves, and the model runs the procedure's commands
exactly as the procedure gives them, with no session flag of its own.

Each test runs a case's real scaffold in a fenced HOME, logs a candidate through each wrapper it wrote
with the runner's session in the environment and no flag, and reads where it landed. Cases whose
scaffolds run the same script and whose graders read the same session are one test: most docket cases
only set parameters and run one shared scaffold, and many cases carry byte-identical copies of one
script. One build per group checks the wrappers and session of every case in it, not that each
case's own fixture data builds. A scaffold that
writes no wrapper has nothing to supply a session, so its test ends once the scaffold has built
cleanly and the case's prompt is shown not to name lore (graders are left out: one may assert that
lore is never called).
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.seam_real

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CASE_SESSION = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
RUNNER_SESSION = "12345678-1234-4123-8123-123456789abc"


def _scaffolds() -> list[Path]:
    return sorted(REPO_ROOT.glob("tools/*/plugins/*/evals/*/fixtures/scaffold.sh"))


_HEAD = ["set -euo pipefail", 'here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"']
_BARE_EXEC = re.compile(r'exec bash "\$here/([^"]+)"')
_PARAMETER = re.compile(r"[A-Z][A-Z0-9_]*=[^$`]*")


def _script_run(scaffold: Path) -> Path:
    """The script a case's scaffold runs. A scaffold that only exports parameters and execs a shared
    scaffold (`set -euo pipefail`, the `here=` line, `export NAME=value` statements whose values
    expand nothing, then a bare `exec bash "$here/<shared>"` as its last line, comments aside) runs
    the shared one; any other scaffold runs itself. Exported parameters therefore must not change the
    wrappers a shared scaffold writes: a case whose parameter does (the distill-sweep arms swap ./lore
    for a stand-in) passes it on its exec line, which keeps it a test of its own."""
    lines = [
        line for line in scaffold.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    shared = _BARE_EXEC.fullmatch(lines[-1]) if len(lines) >= 3 else None
    if lines[:2] != _HEAD or shared is None:
        return scaffold
    try:
        words = list(shlex.shlex("\n".join(lines[2:-1]), posix=True, punctuation_chars=True))
    except ValueError:
        return scaffold
    parameters_only = (not words or words[0] == "export") and all(
        word == "export" or _PARAMETER.fullmatch(word) for word in words
    )
    return (scaffold.parent / shared.group(1)).resolve() if parameters_only else scaffold


def _groups() -> list[list[Path]]:
    """Cases whose scaffolds run byte-identical scripts and whose graders read the same session,
    one group each. The test checks the wrappers a script writes and the session they log to, and
    neither changes with a case's own fixture data or parameters, so one build per group checks
    the wrappers of every case in it. What one build does not check is that each other case's own
    fixture data (its records, amends or docket parameters) builds; a fixture that fails to build
    fails its eval run instead."""
    by_key: dict[tuple[bytes, str], list[Path]] = {}
    for scaffold in _scaffolds():
        key = (_script_run(scaffold).read_bytes(), _case_session(scaffold))
        by_key.setdefault(key, []).append(scaffold)
    return list(by_key.values())


def _case_session(scaffold: Path) -> str:
    """The session a case's graders read: its seeded session's id, else the corpus default."""
    seeded = scaffold.parent / "session.json"
    if seeded.is_file():
        return json.loads(seeded.read_text(encoding="utf-8"))["session_id"]
    return DEFAULT_CASE_SESSION


def _env(home: Path, **extra: str) -> dict[str, str]:
    stubs = home.parent / "stubs"
    stubs.mkdir(exist_ok=True)
    python3 = stubs / "python3"
    if not python3.exists():
        python3.symlink_to(os.path.realpath(sys.executable))
    env = {
        "HOME": str(home),
        "PATH": f"{stubs}:/usr/bin:/bin",
        "LORE_PUBLISH_DISABLE": "1",
    }
    env.update(extra)
    return env


def _group_id(group: list[Path]) -> str:
    first = group[0].parents[1].name
    return f"{first}+{len(group) - 1}-more" if len(group) > 1 else first


GROUPS = _groups()


@pytest.mark.parametrize("group", GROUPS, ids=[_group_id(g) for g in GROUPS])
def test_every_wrapper_the_scaffold_writes_logs_to_the_case_session(tmp_path, group):
    scaffold = group[0]
    home = tmp_path / "home"
    cwd = home / "cwd"
    cwd.mkdir(parents=True)
    built = subprocess.run(
        ["bash", str(scaffold)], cwd=cwd, env=_env(home), capture_output=True, text=True
    )
    assert built.returncode == 0, built.stderr
    wrappers = [w for w in (cwd / "lore", cwd / "bin" / "lore") if w.is_file()]
    if not wrappers:
        for case in (s.parents[1] for s in group):
            prompt = case / "prompt.md"
            names_lore = prompt.is_file() and re.search(
                r"\blore\b", prompt.read_text(encoding="utf-8"), re.IGNORECASE
            )
            assert not names_lore, f"{case.name}: case prompt names lore but its scaffold writes no wrapper"
        return

    for n, wrapper in enumerate(wrappers):
        logged = subprocess.run(
            [str(wrapper), "session", "candidate", "--kind", "lesson", "--phase", "Build"],
            cwd=cwd,
            env=_env(home, CLAUDE_CODE_SESSION_ID=RUNNER_SESSION),
            input=f"wrapper probe {n}\n",
            capture_output=True,
            text=True,
        )
        assert logged.returncode == 0, (wrapper, logged.stderr)

    case_note = cwd / "vault" / "session" / f"{_case_session(scaffold)}.md"
    text = case_note.read_text(encoding="utf-8") if case_note.exists() else ""
    assert [f"wrapper probe {n}" in text for n in range(len(wrappers))] == [True] * len(wrappers)
