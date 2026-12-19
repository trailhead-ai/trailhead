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


def _write(root: Path, rel: str, text: str = "") -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _project(tmp_path: Path) -> tuple[Path, dict[str, str], str]:
    """Four areas: b imports a, c globs every tool's evals, core names none of them."""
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
    _write(root, "tools/c/tests/test_c.py", 'CORPORA = (ROOT / "tools").glob("*/plugins/*/evals")\n')
    env = make_hermetic_git_env(os.environ, tmp_path)
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "base"]):
        subprocess.run(["git", *args], cwd=root, env=env, check=True)
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, env=env, check=True, capture_output=True, text=True)
    return root, env, base.stdout.strip()


def _select(root: Path, env: dict[str, str], base: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--config", str(root / "pyproject.toml"), "--base", base],
        cwd=root, env=env, capture_output=True, text=True,
    )


@pytest.mark.parametrize(
    ("changed", "commit", "expected"),
    [
        # A committed change to a tool's code selects it and the tool that imports it.
        ("tools/a/a/x.py", True, ["tools/a/tests", "tools/b/tests"]),
        # An uncommitted new eval case also selects the tool whose glob reads every tool's evals.
        ("tools/a/plugins/a/evals/case/case.yaml", False, ["tools/a/tests", "tools/b/tests", "tools/c/tests"]),
        # A file under no area may be read by any test, so every area runs.
        ("README.md", True, TESTPATHS),
    ],
)
def test_a_change_selects_its_area_and_the_areas_that_read_it(tmp_path, changed, commit, expected):
    root, env, base = _project(tmp_path)
    _write(root, changed, "changed\n")
    if commit:
        subprocess.run(["git", "commit", "-q", "-am", "change"], cwd=root, env=env, check=True)
    result = _select(root, env, base)
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == expected
