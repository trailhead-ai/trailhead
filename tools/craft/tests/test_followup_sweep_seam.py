"""Seam: followup_sweep.py list runs as a real process against the real lore CLI over a throwaway vault."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from _lore_runner import LoreRunner, seam_env

pytestmark = pytest.mark.seam_real

_SCRIPT = Path(__file__).resolve().parents[1] / "plugins" / "craft" / "scripts" / "followup_sweep.py"

BODY = (
    "# Spec\n\n## Follow-ups\n\n"
    "- **F1.** Tidy the parser\n  - status: open\n  - what: it is slow\n  - where: `src/a.py`\n"
    "  - found: while building\n"
)


# inert-gate: allow wiring smoke: real lore, real script
def test_the_listing_prints_the_spec_to_check_with_its_parent_and_repository(tmp_path):
    lore = LoreRunner(tmp_path / "lore")
    env = seam_env(lore, tmp_path)
    for argv, body in (
        (["record", "create", "--kind", "spec", "--title", "seam-spec", "--status", "ready", "--vault", "default"], BODY),
        (["record", "create", "--kind", "task", "--title", "seam-parent", "--status", "done", "--vault", "default",
          "--label", "craft/slice-parent=", "--related", "spec=seam-spec"], "# Parent\n"),
    ):
        assert lore(argv, body).returncode == 0
    repo = tmp_path / "ws" / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / "src").mkdir()
    (repo / "src" / "a.py").write_text("x\n")

    done = subprocess.run([sys.executable, str(_SCRIPT), "list", "--root", str(tmp_path / "ws")],
                          capture_output=True, text=True, env=env)

    assert done.returncode == 0, done.stderr
    assert [json.loads(line) for line in done.stdout.splitlines()] == [
        {"spec": "spec/seam-spec", "vault": "default", "parent": "task/seam-parent", "repository": str(repo)}
    ]
