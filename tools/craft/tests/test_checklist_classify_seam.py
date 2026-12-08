"""Seam: the class writer runs as a real process against the real lore CLI.

    checklist_gather.py --json -> checklist_classify.py -> gap_task ensure -> lore record create|update
    -> checklist_gather.py

Every `lore` call is a subprocess of lore's real CLI pointed at a temp vault; the scripts run as
subprocesses, with the production runner (no injected `runner`).
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from _lore_runner import LoreRunner, seam_env

pytestmark = pytest.mark.seam_real

_SCRIPTS = Path(__file__).resolve().parents[1] / "plugins" / "craft" / "scripts"
TODAY = "2026-11-16"

SPEC_BODY = """# Seam spec

Prose.

## Acceptance Criteria

- **AC1.** The first thing works.
- **AC2.** The banner shows the count.

## Slices

- **Parent** — claim (`task/build-it`, closed 2026-11-08, covers AC1, partially covers AC2)

## Waiting

- **AC2.** pending check — task/build-it
  - check: the banner shows 3
  - how: open the app
  - changed behaviour: no
  - 2026-11-08 waiting: set by slice
"""


def _run(env, script, *args):
    return subprocess.run([sys.executable, str(_SCRIPTS / script), *args], capture_output=True, text=True,
                          env=env)


# inert-gate: allow wiring smoke: real lore, real scripts
def test_a_gathered_entry_given_a_means_is_saved_as_a_stopgap_naming_a_new_gap_task(tmp_path):
    lore = LoreRunner(tmp_path / "lore", vaults=("default", "trailhead"))
    env = seam_env(lore, tmp_path)
    env["CRAFT_WAITING_GATE_TODAY"] = TODAY
    made = lore(["record", "create", "--kind", "spec", "--title", "seam-spec", "--status", "ready",
                 "--vault", "default"], SPEC_BODY)
    assert made.returncode == 0, made.stderr
    (entry,) = json.loads(_run(env, "checklist_gather.py", "--json").stdout)["entries"]
    mktemp_dir = tmp_path / "mktemp"
    mktemp_dir.mkdir()
    env["TMPDIR"] = str(mktemp_dir)
    (mktemp_dir / "claude-1000").mkdir()
    means = mktemp_dir / "claude-1000" / "means.txt"
    means.write_text("a way to read the banner count in CI\n", encoding="utf-8")

    done = _run(env, "checklist_classify.py", "--vault", entry["vault"], "--spec", entry["spec"],
                "--criterion", entry["criterion"], "--slice", entry["building_slice"], "--base", entry["revision"],
                "--means-file", str(means), "--create-in", "trailhead")

    assert done.returncode == 0, done.stderr
    saved, revision = done.stdout.splitlines()
    link = saved.split()[3]
    assert saved == f"saved: AC2 stopgap {link} created" and link.startswith("trailhead/task/")
    assert not means.exists()
    shown = json.loads(lore(["record", "show", "--json", "--vault", "default", "spec/seam-spec"]).stdout)
    assert f"  - class: stopgap — {link}\n  - 2026-11-08 waiting: set by slice\n" in shown["body"]
    assert revision == f"revision: {shown['revision']}"
    task = json.loads(lore(["record", "show", "--json", "--vault", "trailhead", link.split("/", 1)[1]]).stdout)
    assert "**Means:** a way to read the banner count in CI" in task["body"].splitlines()

    again = _run(env, "checklist_classify.py", "--vault", "default", "--spec", entry["spec"], "--criterion", "AC2",
                 "--slice", "task/build-it", "--base", entry["revision"], "--human-only", "--words-file",
                 str(means))
    assert (again.returncode, again.stdout) == (1, "")
    assert "reason-code: stale" in again.stderr
