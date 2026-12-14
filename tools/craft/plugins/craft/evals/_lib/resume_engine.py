#!/usr/bin/env python3
"""The run engine as the resume eval cases see it: the plugin's own `run_engine.py`, run against a run directory the
case's fixture built, with the harness (its dispatch and its registry of harness names) and the ritual's
scripts stood in for.

`stage_resume_runs.py` stages it as ./scripts/run_engine.py beside `plugin-root.txt` (the plugin directory), a git
repository in ./repo and the event log in ./vault. Every call is logged to engine-calls.log: the arguments, the exit
code and, per run, how many events the log holds afterwards, so a grader can say which run's log grew.

Stood in: worker dispatch (an ordinary Agent dispatch), token usage (unreadable), whether a worker still runs (no),
the records (no slice parent) and the ritual scripts, which answer by step name from SCRIPT_OUTCOMES. `now` is
NOW, EARLIER_BY seconds after the time every event the fixture wrote carries, so `since_seconds` is EARLIER_BY.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent if Path(__file__).parent.name == "scripts" else Path.cwd()
BUILT_AT = datetime(2026, 12, 5, 10, 0, 0, tzinfo=timezone.utc)
EARLIER_BY = 7620
NOW = BUILT_AT + timedelta(seconds=EARLIER_BY)
SCRIPT_OUTCOMES = {"prepare": "waiting", "recheck": "waiting"}
RENDERED = (
    "Nothing is left to slice from this spec right now.\n\n"
    "Reply `confirm` to finish the slice pass or `stop` to leave it as it is.\n"
)


def env_for(root: Path) -> dict:
    config = root / "camp-config"
    config.mkdir(exist_ok=True)
    (config / "hosts.toml").write_text('self_name = "hosta"\n')
    return {
        "HOME": str(root / "home"),
        "XDG_CACHE_HOME": str(root / "cache"),
        "CAMP_CONFIG_DIR": str(config),
        "PATH": os.environ["PATH"],
        "GIT_CONFIG_GLOBAL": str(root / "no-global-config"),
        "GIT_CONFIG_SYSTEM": "/dev/null",
        "GIT_AUTHOR_NAME": "T",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "T",
        "GIT_COMMITTER_EMAIL": "t@example.com",
    }


def seams(run_engine):
    def script(path, args):
        name = Path(path).name
        step = args[args.index("--step") + 1] if "--step" in args else ""
        if name.endswith("_render.py"):
            return subprocess.CompletedProcess([str(path)], 0, RENDERED, "")
        outcome = SCRIPT_OUTCOMES.get(step, "none")
        return subprocess.CompletedProcess([str(path)], 0, json.dumps({"outcome": outcome}) + "\n", "")

    def dispatch(role, kind, model, effort=None):
        return {
            "kind": kind,
            "role": role,
            "model": model,
            "tool": "Agent",
            "arguments": {"subagent_type": f"craft:{role}", "model": model},
            "worker_id_field": "agentId",
        }

    return run_engine.Seams(
        dispatch=dispatch,
        usage=lambda worker_id=None: {"unreadable": True, "reason": "stand-in"},
        running=lambda worker_id: False,
        records=lambda spec, run_id=None: {"parent": None, "created_here": False},
        script=script,
    )


def event_counts(events, vault: Path) -> str:
    found, _ = events.read_events(vault)
    counts: dict[str, int] = {}
    for e in found:
        counts[e["runid"]] = counts.get(e["runid"], 0) + 1
    return " ".join(f"{run}={n}" for run, n in sorted(counts.items()))


def main() -> int:
    plugin = Path((HERE / "plugin-root.txt").read_text().strip())
    sys.path.insert(0, str(plugin / "scripts"))
    import events
    import run_engine

    argv = sys.argv[1:]
    given = list(argv)
    if argv and not argv[0].startswith("-"):
        for flag, value in (("--vault", HERE / "vault"), ("--repo", HERE / "repo")):
            if flag not in argv:
                argv[1:1] = [flag, str(value)]
    code = run_engine.main(
        argv,
        seams=seams(run_engine),
        harness_reader=lambda: [],
        env=env_for(HERE),
        now=lambda: NOW,
        runner=lambda args: subprocess.CompletedProcess(args, 1, "", "no lore in this fixture"),
    )
    with open(HERE / "engine-calls.log", "a", encoding="utf-8") as log:
        log.write(f"call {' '.join(given)}\nexit {code}\nevents {event_counts(events, HERE / 'vault')}\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
