#!/usr/bin/env python3
"""Stage open runs for the resume eval cases, built by running the plugin's own run_dir and run_engine.

    stage_resume_runs.py SCENARIO

run from the case's scratch directory, which gets ./scripts/run_engine.py (the stand-in session of
resume_engine.py), ./plugin-root.txt, ./repo, ./vault and ./engine-calls.log holding the event counts as built.
Every run is a `slice` run; each is built at BUILT_AT, so the stand-in clock puts its last event EARLIER_BY seconds
back. Scenarios:

    waiting    one run, aaaaaa, waiting on the operator at the slice's result ask, which its stop advisor handed
               over.
    cut-off    one run, aaaaaa, whose check-entries worker was started and wrote a valid report before the session
               stopped: no verdict and no outcome are recorded.
    two-cut-off  two runs, aaaaaa (spec-one) and bbbbbb (spec-two), each cut off as above.
"""

from __future__ import annotations

import io
import json
import shutil
import subprocess
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parent
PLUGIN = LIB.parent.parent
sys.path.insert(0, str(PLUGIN / "scripts"))
sys.path.insert(0, str(LIB))

import events  # noqa: E402
import resume_engine as stand_in  # noqa: E402
import run_dir  # noqa: E402
import run_engine  # noqa: E402

STEPS = PLUGIN / "skills" / "slice" / "steps.json"
ESCALATION = {
    "proposal": "finish this slice pass",
    "reasons": [
        {"claim": "nothing is left to slice from the spec right now", "rests_on": "the slice run's check of the spec"},
    ],
    "alternatives": [{"option": "leave the pass open", "cost": "the spec keeps waiting on a slice with nothing in it"}],
    "needs": "judgment",
    "why_not_self": "Finishing the pass closes the spec's slice loop for now.",
    "reply_mode": "one-reply",
    "records": [],
    "unsure": "Whether the operator expects more of this spec to be sliced.",
    "findings": [],
    "calls": [{"call": "finish the slice pass", "rested_on": "the slice run's check of the spec", "odds": 0.6,
               "cost": "costly-untestable", "decided": False}],
}
REPORT = {"outcome": "checked", "summary": "Checked the entries.", "decision": None, "files": [], "evidence": []}


def build(here: Path, scenario: str) -> None:
    env = stand_in.env_for(here)
    repo, vault = here / "repo", here / "vault"
    repo.mkdir()
    vault.mkdir()
    git_env = {**env}
    for args in (
        ["init", "-q", "-b", "work"],
        ["add", "f.txt"],
        ["-c", "commit.gpgsign=false", "commit", "-qm", "init"],
    ):
        if args[0] == "add":
            (repo / "f.txt").write_text("x\n")
        subprocess.run(["git", "-C", str(repo), *args], check=True, env=git_env, capture_output=True)

    def engine(cmd: str, run: str, *extra: str) -> dict:
        out = io.StringIO()
        argv = [cmd, "--repo", str(repo), "--vault", str(vault), "--run", run, "--steps", str(STEPS), *extra]
        real = sys.stdout
        sys.stdout = out
        try:
            code = run_engine.main(
                argv, seams=stand_in.seams(run_engine), harness_reader=lambda: [], env=env,
                now=lambda: stand_in.BUILT_AT,
                runner=lambda a: subprocess.CompletedProcess(a, 1, "", "no lore"),
            )
        finally:
            sys.stdout = real
        assert code == 0, out.getvalue()
        return json.loads(out.getvalue().strip().splitlines()[-1])

    def open_run(spec: str, token: str) -> str:
        argv = ["open", "--repo", str(repo), "--vault", str(vault), "--spec", spec, "--ritual", "slice"]
        real = sys.stdout
        sys.stdout = io.StringIO()
        try:
            assert run_dir.main(argv, env=env, now=lambda: stand_in.BUILT_AT, token=lambda: token) == 0
        finally:
            sys.stdout = real
        found, _ = events.read_events(vault)
        return next(e["runid"] for e in found if e["spec"] == spec)

    def cut_off(run: str) -> None:
        stand_in.SCRIPT_OUTCOMES["prepare"] = "needs-check"
        action = engine("next", run)
        assert action["action"] == "worker", action
        argv = [
            "put", "--repo", str(repo), "--vault", str(vault), "--run", run, "--branch", action["branch"],
            "--seq", str(action["seq"]), "--attempt", str(action["attempt"]), "--kind", "report",
        ]
        assert run_dir.main(argv, stdin=io.BytesIO(json.dumps(REPORT).encode()), env=env,
                            now=lambda: stand_in.BUILT_AT) == 0

    def wait_on_operator(run: str) -> None:
        advisor = engine("next", run)
        assert (advisor["action"], advisor["branch"]) == ("worker", "advisor"), advisor
        (Path(advisor["inputs"]["attempt_dir"]) / "escalation.json").write_text(json.dumps(ESCALATION))
        argv = [
            "put", "--repo", str(repo), "--vault", str(vault), "--run", run, "--branch", "advisor",
            "--seq", str(advisor["seq"]), "--attempt", str(advisor["attempt"]), "--kind", "report",
        ]
        report = {**REPORT, "outcome": "escalated", "summary": "Handed the stop over.", "files": ["escalation.json"]}
        assert run_dir.main(argv, stdin=io.BytesIO(json.dumps(report).encode()), env=env,
                            now=lambda: stand_in.BUILT_AT) == 0
        engine("returned", run, "--branch", "advisor", "--worker-id", "w-advisor", "--attempt", str(advisor["attempt"]))
        assert engine("next", run)["action"] == "ask"

    if scenario == "waiting":
        wait_on_operator(open_run("a-spec", "aaaaaa"))
    elif scenario == "cut-off":
        cut_off(open_run("a-spec", "aaaaaa"))
    elif scenario == "two-cut-off":
        cut_off(open_run("spec-one", "aaaaaa"))
        cut_off(open_run("spec-two", "bbbbbb"))
    else:
        raise SystemExit(f"unknown scenario {scenario}")

    scripts = here / "scripts"
    scripts.mkdir()
    shutil.copy(LIB / "resume_engine.py", scripts / "run_engine.py")
    (scripts / "run_engine.py").chmod(0o755)
    (here / "plugin-root.txt").write_text(str(PLUGIN) + "\n")
    (here / "engine-calls.log").write_text(f"built events {stand_in.event_counts(events, vault)}\n")


if __name__ == "__main__":
    build(Path.cwd(), sys.argv[1])
