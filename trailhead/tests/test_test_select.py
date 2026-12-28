"""scripts/test-select: the test paths a change touches."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from ._git_support import make_hermetic_git_env
from ._tier_runs import REPO

SCRIPT = REPO / "scripts" / "test-select"
TESTPATHS = ["core/tests", "tools/a/tests", "tools/b/tests", "tools/c/tests"]
EVERY_AREA = TESTPATHS


def _write(root: Path, rel: str, text: str = "") -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _project(tmp_path: Path) -> tuple[Path, dict[str, str], str]:
    """Four areas: b imports a; core's code and one of c's test files read every tool."""
    root = tmp_path / "repo"
    listed = ", ".join(f'"{p}"' for p in TESTPATHS)
    _write(root, "pyproject.toml", f"[tool.pytest.ini_options]\ntestpaths = [{listed}]\n")
    _write(root, "README.md", "readme\n")
    _write(root, "core/core/main.py", "VALUE = 1\n")
    _write(root, "core/tests/test_core.py", "from core.main import VALUE\n")
    _write(root, "tools/a/a/x.py", "VALUE = 1\n")
    _write(root, "tools/a/tests/test_a.py", "from a.x import VALUE\n")
    _write(root, "tools/b/b/y.py", "from a.x import VALUE\n")
    _write(root, "tools/b/tests/test_b.py", "from b.y import VALUE\n")
    _write(root, "tools/c/tests/test_c.py", 'TOOLS = ROOT / "tools"\nCORPORA = TOOLS.glob("*/plugins/*/evals")\n')
    _write(root, "tools/c/tests/test_c_own.py", "VALUE = 1\n")
    # core's own code reads every tool, so a tool's change selects all of core's tests.
    _write(root, "core/core/wire.py", 'MANIFESTS = (ROOT / "tools").glob("*/capabilities.toml")\n')
    env = make_hermetic_git_env(os.environ, tmp_path)
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "base"]):
        subprocess.run(["git", *args], cwd=root, env=env, check=True)
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, env=env, check=True, capture_output=True, text=True)
    return root, env, base.stdout.strip()


@pytest.mark.parametrize(
    ("committed", "untracked", "expected"),
    [
        # A tool's code: the tool, the tool that imports it, and the one test file reading every tool.
        (["tools/a/a/x.py"], [], ["core/tests", "tools/a/tests", "tools/b/tests", "tools/c/tests/test_c.py"]),
        # A new test, not yet committed: no tool's content changed, so the tools reader stays out.
        ([], [("tools/a/tests/test_new.py", "")], ["tools/a/tests", "tools/b/tests"]),
        # A file under no area may be read by any test.
        (["README.md"], [], EVERY_AREA),
        # An empty untracked file under no area (a sandbox placeholder) does not widen the run.
        (["tools/b/b/y.py"], [(".bashrc", "")], ["core/tests", "tools/b/tests", "tools/c/tests/test_c.py"]),
        # A new script, not yet committed, is a change under no area like any other.
        (["tools/b/b/y.py"], [("scripts/new", "#!/bin/sh\n")], EVERY_AREA),
    ],
)
def test_a_change_selects_its_area_and_the_tests_that_read_it(tmp_path, committed, untracked, expected):
    root, env, base = _project(tmp_path)
    for path in committed:
        _write(root, path, "changed\n")
    if committed:
        subprocess.run(["git", "add", "-A"], cwd=root, env=env, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "change"], cwd=root, env=env, check=True)
    for path, text in untracked:
        _write(root, path, text)
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--config", str(root / "pyproject.toml"), "--base", base],
        cwd=root, env=env, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == expected
