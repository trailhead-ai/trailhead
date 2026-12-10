"""The real-forge read of ship_state: a merged pull request whose branch is deleted classifies merged.

Opt-in: under the root config the file is not collected unless TRAILHEAD_SHIP_STATE_REAL=1 (the root conftest's
opt-in gate), so a default or tier run never counts it as a skip; under the craft tool's own config the seam_real
mark keeps it out of the default selection. It also needs SHIP_STATE_REAL_REPO (owner/repo) and
SHIP_STATE_REAL_BRANCH naming a merged, deleted branch of that repository, and an authenticated gh.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "plugins" / "craft" / "scripts"))
import ship_state  # noqa: E402

PARENT = "task/p1"

pytestmark = pytest.mark.seam_real


def test_a_merged_pull_request_whose_branch_is_deleted_classifies_merged_on_the_real_forge(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "no-global-config"))
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", "/dev/null")
    repo = os.environ.get("SHIP_STATE_REAL_REPO", "")
    branch = os.environ.get("SHIP_STATE_REAL_BRANCH", "")
    if not (re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+", repo) and branch):
        pytest.skip("set SHIP_STATE_REAL_REPO (owner/repo) and SHIP_STATE_REAL_BRANCH to a merged, deleted branch")
    if subprocess.run(["gh", "auth", "status"], capture_output=True).returncode != 0:
        pytest.skip("gh is not authenticated")
    path = tmp_path / "repo"
    path.mkdir()
    for args in (["init", "-q", "-b", "main"], ["remote", "add", "origin", f"https://github.com/{repo}.git"]):
        subprocess.run(["git", *args], cwd=path, check=True, capture_output=True)
    res = ship_state.read_ship_states(path, [(PARENT, branch)], ship_state.run_gh, lambda: 0.0)
    assert res.refusal is None, res.refusal and res.refusal.detail_line()
    assert res.states == {PARENT: "merged"}
