"""An install whose config names cairn carries its skills, agents and scripts, and the scripts run from
the composed tree with no other plugin beside it. The config is resolved and composed the way
`trailhead install` does, into tmp_path; no harness is registered."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from trailhead.capabilities import load_manifest
from trailhead.compose import apply_plan, compose_plan
from trailhead.install_config import resolve_config
from trailhead.wire import default_manifest_paths


def _install(tmp_path: Path, plugins: list[str]) -> Path:
    config = tmp_path / "cfg.toml"
    config.write_text("plugins = [" + ", ".join(f'"{p}"' for p in plugins) + "]\n")
    resolved = resolve_config(config_path=config, detected_harnesses=["claude_code"])
    composed = tmp_path / "composed" / "plugins"
    for plugin in resolved.harnesses[0].plugins:
        manifest = load_manifest(default_manifest_paths()[plugin.name])
        apply_plan(compose_plan(manifest, plugin.subagents, plugin.skills, composed / plugin.name))
    return composed


def test_cairn_skills_run_from_a_cairn_only_install(tmp_path):
    composed = _install(tmp_path, ["cairn"])
    assert sorted(p.name for p in composed.iterdir()) == ["cairn"]
    skills = sorted(p.name for p in (composed / "cairn" / "skills").iterdir())
    assert skills == ["_shared", "consolidate", "retire-evals"]

    repo = tmp_path / "repo"
    evals = repo / "tools" / "x" / "plugins" / "x" / "evals"
    (evals / "orphan").mkdir(parents=True)
    (evals / "eval-gate.json").write_text(json.dumps({"cases": {"orphan": {"measures": ["skills/gone/SKILL.md"]}}}))
    script = composed / "cairn" / "scripts" / "eval_retire.py"
    done = subprocess.run([sys.executable, str(script), "list", "--root", str(repo)],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    rows = [json.loads(line) for line in done.stdout.splitlines()]
    assert [(r["plugin"], r["case"], r["why"]) for r in rows if r["kind"] == "candidate"] == [
        ("x", "orphan", "measured-prose-gone")
    ]

    agents = sorted(p.name for p in (composed / "cairn" / "agents").iterdir())
    assert agents == ["curation-judge.md", "curation-reader.md", "curation-reviewer.md"]
    curation = composed / "cairn" / "scripts" / "curation.py"
    done = subprocess.run([str(curation), "unread", "--vault", "bad vault", "--limit", "1"],
                          capture_output=True, text=True, timeout=60)
    assert (done.returncode, done.stderr.splitlines()[-1]) == (2, "reason-code: usage")
