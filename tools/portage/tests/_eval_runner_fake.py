"""A fake ``claude`` eval runner and the workspace it runs in, shared by the eval core's and the gate's tests.

``Env.fake`` installs an executable that logs every invocation (``Env.calls``; the canary is the call whose argv
carries ``--eval-dir``), writes a result JSON composed from real runner output (``fixtures/eval_runner``) and
exits with the code the real runner showed. It never touches the real ``claude``. ``Env.decide`` runs one case
through the eval core the way the ``portage eval`` worker does.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import _portage_cli  # noqa: F401  (prepends the plugin root onto sys.path)

from portage.eval_core import decide_case, execute
from portage.eval_core.run import pin, runner_override

FIXTURES = Path(__file__).parent / "fixtures" / "eval_runner"
RUNNER = {"model": "sonnet", "allow_tools": ["Read", "Bash(git:*)"], "max_cost_usd": 2.0}


def _fixture(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text())


def _run_of(name: str) -> dict:
    return copy.deepcopy(_fixture(name)["cases"][0]["arms"]["with"][0])


PASS, FAIL, ERR = _run_of("scored_pass"), _run_of("scored_fail"), _run_of("unrunnable_timeout")


def _result(runs: list[dict], **top) -> dict:
    doc = _fixture("scored_pass")
    doc["cases"][0]["arms"]["with"] = copy.deepcopy(runs)
    doc.update(top)
    return doc


FAKE = """#!{python}
import json, os, shutil, subprocess, sys, time
LOG = {log!r}
CANARY = "--eval-dir" in sys.argv
open(LOG + ".started", "w").write("1")
json.dump({{"argv": sys.argv, "env": dict(os.environ), "cwd": os.getcwd()}}, open(LOG + ".seen", "w"))
open(LOG + ".calls", "a").write(json.dumps(
    {{"canary": CANARY, "argv": sys.argv, "env": dict(os.environ),
      "tmpdir_exists": os.path.isdir(os.environ.get("TMPDIR", "")),
      "tmpdir_mode": (os.stat(os.environ["TMPDIR"]).st_mode & 0o777) if os.environ.get("TMPDIR") else None}}) + "\\n")
payload, code, sleep = ({canary_payload!r}, {canary_code!r}, {canary_sleep!r}) if CANARY else (
    {payload!r}, {code!r}, {sleep!r})
POOL = {pool!r}
if POOL and not CANARY:
    doc = json.load(open(POOL))
    pool = doc["cases"][0]["arms"]["with"]
    off = int(open(LOG + ".off").read()) if os.path.exists(LOG + ".off") else 0
    asked = int(sys.argv[sys.argv.index("--runs") + 1])
    doc["cases"][0]["arms"]["with"] = pool[off:off + asked]
    for i, r in enumerate(doc["cases"][0]["arms"]["with"]):
        if r.get("tracePath") == "TRACE":
            t = os.path.join(os.environ["TMPDIR"], "run%d" % (off + i), "out", "trace.jsonl")
            os.makedirs(os.path.dirname(t))
            open(t, "w").write("trace of run %d\\n" % (off + i + 1))
            r["tracePath"] = t
            if "--keep-temp" not in sys.argv:
                shutil.rmtree(os.path.dirname(os.path.dirname(t)))
    open(LOG + ".off", "w").write(str(off + asked))
    payload = LOG + ".pooled"
    json.dump(doc, open(payload, "w"))
SEQ = {seq!r}
if SEQ and not CANARY:
    N = sum(1 for l in open(LOG + ".calls") if not json.loads(l)["canary"]) - 1
    payload = SEQ[min(N, len(SEQ) - 1)]
if {grandchild!r} and not CANARY:
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    open(LOG + ".pid", "w").write(str(p.pid))
if payload:
    out = sys.argv[sys.argv.index("--json") + 1]
    os.makedirs(os.path.dirname(out), exist_ok=True)
    if payload == "garbage":
        open(out, "w").write("{{not json")
    else:
        shutil.copy(payload, out)
if sleep:
    time.sleep(sleep)
sys.exit(code)
"""


class Env:
    def __init__(self, tmp_path, monkeypatch):
        self.tmp = tmp_path
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        self.root = Path(tempfile.mkdtemp(dir="/tmp", prefix="pg"))
        self.home = self.root / "h"
        (self.home / ".claude").mkdir(parents=True)
        self.log = str(tmp_path / "fake")
        self.repo = tmp_path / "repo"
        self.repo.mkdir()
        self.state = tmp_path / "state"
        self.state.mkdir()
        self.state.chmod(0o700)
        self.mp = monkeypatch
        self.git_exe = shutil.which("git")
        (self.bin / "git").symlink_to(self.git_exe)
        monkeypatch.setenv("HOME", str(self.home))
        monkeypatch.setenv("PATH", str(self.bin))
        monkeypatch.delenv("PORTAGE_CACHE_DIR", raising=False)
        monkeypatch.setenv("USER", "tester")
        monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
        monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
        monkeypatch.setenv("TMPDIR", str(tmp_path / "inherited-tmp"))
        self.cases = [{"plugin_root": "plugins/p", "case": "c1", "runs": 3, "pass_at": 2,
                       "runner": RUNNER, "new_runner_grants": False}]

    def git(self, *args: str) -> str:
        return subprocess.run(
            [self.git_exe, "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@t",
             "-c", "commit.gpgsign=false", *args],
            check=True, capture_output=True, text=True).stdout.strip()

    def commit(self) -> str:
        """Commit whatever the repo holds (initialising it first) and return the new HEAD."""
        if not (self.repo / ".git").exists():
            self.git("init", "-q", "-b", "main")
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "c")
        return self.git("rev-parse", "HEAD")

    def plan(self, **over) -> None:
        """Write plan.json for the repo as committed now (committing any pending change first)."""
        dirty = not (self.repo / ".git").exists() or self.git("status", "--porcelain")
        head = self.commit() if dirty else self.git("rev-parse", "HEAD")
        doc = {"schema_version": 1, "status": "cases-selected", "repo": str(self.repo),
               "head": head, "cases": self.cases}
        doc.update(over)
        (self.state / "plan.json").write_text(json.dumps(doc))

    def _payload(self, doc: dict | str | None, name: str) -> str:
        if isinstance(doc, dict):
            f = self.tmp / name
            f.write_text(json.dumps(doc))
            return str(f)
        return doc or ""

    def fake(self, doc: dict | str | None = None, code: int = 0, sleep: float = 0,
             grandchild: bool = False, canary: dict | str | None = "pass", canary_code: int = 0,
             canary_sleep: float = 0, path: Path | None = None,
             seq: list[dict] | None = None, pool: dict | None = None) -> Path:
        """Install the fake runner; the canary (any call with ``--eval-dir``) passes by default.

        ``seq`` gives the result JSON of the 1st, 2nd, ... case call (the last repeats).
        ``pool`` is one result JSON whose runs the fake hands out in order, as many per call as
        that call's ``--runs`` asks for."""
        if canary == "pass":
            canary = _result([PASS])
        exe = path or self.bin / "claude"
        exe.write_text(FAKE.format(
            python=sys.executable, log=self.log, payload=self._payload(doc, "payload.json"),
            code=code, sleep=sleep, grandchild=grandchild,
            canary_payload=self._payload(canary, "canary-payload.json"),
            canary_code=canary_code, canary_sleep=canary_sleep,
            pool=self._payload(pool, "pool.json"),
            seq=[self._payload(d, f"payload-{i}.json") for i, d in enumerate(seq or [])]))
        exe.chmod(0o755)
        return exe

    @property
    def case_calls(self) -> list[dict]:
        return [c for c in self.calls if not c["canary"]]

    def asked(self, call: dict, flag: str) -> str:
        return call["argv"][call["argv"].index(flag) + 1]

    @property
    def calls(self) -> list[dict]:
        f = Path(self.log + ".calls")
        return [json.loads(line) for line in f.read_text().splitlines()] if f.exists() else []

    def seed_canary(self, verdict="pass") -> None:
        (self.state / "canary.json").write_text(json.dumps(
            {"case": "sandbox-write", "verdict": verdict, "passed": 1, "failed": 0, "errored": 0,
             "reason": None, "runs": []}))

    def decide(self, *, timeout: float = 540, skip_canary: bool = False, **over) -> dict:
        """Decide ``self.cases[0]`` through the eval core as the ``portage eval`` worker does: the real
        ``PORTAGE_EVAL_RUNNER`` resolution and pin, this process's environment, the first detected harness and a
        canary run on every call (``skip_canary`` answers it with a pass instead). ``over`` replaces any argument."""
        case = self.cases[0]
        kw = dict(plugin_dir=self.repo / case["plugin_root"], case=case["case"], runs=case["runs"],
                  pass_at=case["pass_at"], runner=case["runner"], output_dir=self.state / "runs",
                  timeout_seconds=timeout, work_dir=self.state, execute=execute,
                  resolve_runner=runner_override, pin=pin, env=dict(os.environ))
        if skip_canary:
            kw["canary"] = lambda run, timeout: dict(PASSED_CANARY)
        kw.update(over)
        return decide_case(**kw)

    def run(self, case="c1", *extra) -> int:
        from portage.cli import dispatch

        return dispatch.main(["eval-gate", "run", "--state", str(self.state), "--case", case,
                              *extra])

    @property
    def started(self) -> bool:
        return os.path.exists(self.log + ".started")

    @property
    def seen(self) -> dict:
        return json.loads(Path(self.log + ".seen").read_text())

    def result(self, case="c1") -> dict:
        return json.loads((self.state / "results" / f"{case}.json").read_text())


PASSED_CANARY = {"case": "sandbox-write", "verdict": "pass", "passed": 1, "failed": 0, "errored": 0,
                 "reason": None, "runs": []}
