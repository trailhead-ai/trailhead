"""Tests for record.py: the controller's write path for status, decisions, answers and the
run block. Lore is the in-process LoreRunner; every repository is a real git repo under
tmp_path; run_dir.py and evidence.py are driven for real."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from _lore_runner import LoreRunner

HERE = Path(__file__).parent
SCRIPTS = HERE.parent / "plugins" / "craft" / "scripts"
GOLDEN = HERE / "fixtures" / "run_dir"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


def _load(alias, name):
    spec = importlib.util.spec_from_file_location(alias, SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[alias] = mod
    spec.loader.exec_module(mod)
    return mod


record = _load("record_under_test", "record")
run_dir = _load("run_dir_under_test_record", "run_dir")
evidence = _load("evidence_under_test_record", "evidence")
tv = _load("test_value_under_test_record", "test_value")
rb = _load("run_block_under_test_record", "run_block")

PARENT = "parent-one"
HEAD_COLUMNS = "| Task | Band | Dispatches | Status | Drift-Gate | Model | Elapsed |"
GROUPS = '{"groups": [{"tests": ["t/a.py::one", "t/a.py::two"], "resolution": "kept", "reason": "seam"}]}'
TOKEN = "token=abcd1234efgh5678ijkl"


@pytest.fixture(autouse=True)
def hermetic(monkeypatch, tmp_path):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "no-global-config"))
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", "/dev/null")
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "T")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "t@example.com")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))


def git(repo, *args):
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def commit(repo, name):
    (repo / name).write_text(name + "\n")
    git(repo, "add", name)
    git(repo, "-c", "commit.gpgsign=false", "commit", "-qm", name)
    return git(repo, "rev-parse", "HEAD")


def capture(fn, argv, **kw):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = fn(argv, **kw)
    return code, out.getvalue(), err.getvalue()


def reason(err):
    lines = [ln for ln in err.splitlines() if "reason-code:" in ln]
    assert lines, err
    return lines[-1].split("reason-code:")[1].strip()


def build_report(**head):
    text = (GOLDEN / "build.md").read_text()
    lines = text.splitlines()
    extra = [f"{k}: {v}" for k, v in head.items() if k != "tail"]
    lines[1:1] = extra
    return "\n".join(lines) + "\n" + head.get("tail", "")


class World:
    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.repo = tmp_path / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "work")
        self.base = commit(self.repo, "base.txt")
        self.lore = LoreRunner(tmp_path / "lorehome")
        self.parent_body = "# Parent one\n\n## Plan\n\nsome plan\n"

    def rec(self, *argv, stdin=b"", lore=None):
        return capture(record.main, list(argv), lore=lore or self.lore, stdin=io.BytesIO(stdin))

    def rd(self, *argv, stdin=b""):
        return capture(run_dir.main, list(argv), stdin=io.BytesIO(stdin))

    def create(self, title, status, body="# t\n", *flags):
        p = self.lore(["record", "create", "--kind", "task", "--title", title, "--status", status, *flags], body)
        assert p.returncode == 0, p.stderr

    def make_tasks(self, children=("a", "b"), chain=True, body=None):
        self.create("Parent one", "in-progress", body if body is not None else self.parent_body)
        prev = None
        for c in children:
            flags = ["--parent", PARENT]
            if prev and chain:
                flags += ["--depends-on", f"child-{prev}"]
            self.create(f"Child {c}", "ready", "# c\n", *flags)
            prev = c

    def show(self, name):
        p = self.lore(["record", "show", "--json", f"task/{name}"])
        assert p.returncode == 0, p.stderr
        return json.loads(p.stdout)

    def body(self, name=PARENT):
        return self.show(name)["body"]

    def status(self, name):
        return self.show(name)["sidecar"]["status"]

    def note(self, name):
        return self.show(name)["sidecar"].get("annotations", {}).get("craft/status-note", "")

    def ensure(self):
        code, out, err = self.rd("ensure", "--task", PARENT, "--repo", str(self.repo), "--holder-pid", str(os.getpid()))
        assert code == 0, err
        self.dir = Path(dict(ln.split(": ", 1) for ln in out.splitlines())["run-dir"])
        return self.dir

    def put(self, kind, text, child=None):
        extra = ["--child", child] if child else []
        code, _, err = self.rd("put", "--task", PARENT, "--repo", str(self.repo), *extra, "--kind", kind,
                               stdin=text.encode() if isinstance(text, str) else text)
        assert code == 0, err

    def ev(self, claim, child=None, *extra):
        d = self.dir / child if child else self.dir
        code, _, err = capture(evidence.main, [claim, "--repo", str(self.repo), "--branch", "work",
                                               "--run-dir", str(self.dir), "--out", str(d / f"evidence-{claim}.json"), *extra])
        assert code == 0, err

    def finish_child(self, child, report=None, verdict_text=None):
        child = f"child-{child}"
        sha = commit(self.repo, f"{child}.txt")
        self.put("build", report or build_report(Band="Small", Dispatches="1", Model="sonnet", Elapsed="5m"), child)
        self.ev("committed", child, "--base", self.base, "--sha", sha)
        self.ev("clean", child)
        self.put("gate", verdict_text or (GOLDEN / "gate.md").read_text(), child)
        return sha

    def finish_root(self, push=True):
        sha = commit(self.repo, "root.txt")
        self.put("gate", (GOLDEN / "gate.md").read_text())
        self.ev("committed", None, "--base", self.base, "--sha", sha)
        if push:
            bare = self.tmp / "remote.git"
            if not bare.exists():
                subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
                git(self.repo, "remote", "add", "origin", str(bare))
            git(self.repo, "push", "-q", "origin", "work")
        self.ev("pushed", None, "--attempts", "1")

    def done(self, child=None, vault=None, **kw):
        argv = ["status", "--task", f"task/{PARENT}", "--to", "done", "--repo", str(self.repo)]
        if child:
            argv += ["--child", f"task/child-{child}"]
        return self.rec(*argv, **kw)

    def log(self):
        return record.read_log(self.dir)

    def cache_dir_exists(self):
        return self.dir.exists()

    def metrics_rows(self, child):
        return [ln for ln in self.body().splitlines() if ln.startswith(f"| child-{child} | ")
                and "duplicate matrix" not in ln]

    def matrix_rows(self):
        return [ln for ln in self.body().splitlines() if "| duplicate matrix |" in ln]


@pytest.fixture
def w(tmp_path):
    return World(tmp_path)


@pytest.fixture
def solo(w):
    w.create("Parent one", "in-progress", w.parent_body)
    w.ensure()
    return w


@pytest.fixture
def ready(w):
    w.make_tasks()
    w.ensure()
    return w


# ---- status done ----------------------------------------------------------------------


def test_done_writes_status_log_entry_one_metrics_row_and_the_matrix_rows(ready):
    w = ready
    w.finish_child("a", build_report(Band="Small", Dispatches="1", Model="sonnet", Elapsed="5m", tail="\n" + "```json\n" + GROUPS + "\n" + "```\n"))
    code, out, err = w.done("a")
    assert (code, out.strip()) == (0, "recorded done; next: task/child-b"), err
    assert w.status("child-a") == "done"
    assert w.metrics_rows("a") == ["| child-a | Small | 1 | DONE | PASS | sonnet | 5m |"]
    assert len(w.matrix_rows()) == 2
    entries = [p.decode() for _, k, p in w.log() if k == "status"]
    assert len(entries) == 1 and "task: task/child-a\nstatus: done\n" in entries[0]
    assert str(w.dir / "child-a" / "evidence-committed.json") in entries[0]


def test_a_second_done_call_adds_no_rows_and_no_log_entry(ready):
    w = ready
    w.finish_child("a", build_report(tail="\n" + "```json\n" + GROUPS + "\n" + "```\n"))
    assert w.done("a")[0] == 0
    first = w.body()
    assert w.done("a")[0] == 0
    assert w.body() == first
    assert len([1 for _, k, _ in w.log() if k == "status"]) == 1


def test_a_build_report_without_the_groups_block_writes_the_not_recorded_row(ready):
    w = ready
    w.finish_child("a")
    assert w.done("a")[0] == 0
    assert w.matrix_rows() == ["| child-a | duplicate matrix | | | | unresolved | task:child-a rows not recorded (no-groups-block) |"]


def test_matrix_and_metrics_rows_are_read_back_by_the_test_value_readers(ready, tmp_path):
    w = ready
    w.finish_child("a", build_report(tail="\n" + "```json\n" + GROUPS + "\n" + "```\n"))
    assert w.done("a")[0] == 0
    body = tmp_path / "body.md"
    body.write_text(w.body())
    code, out, err = capture(tv.main, ["log", "matrix", "--task", "child-a", "--record", str(body)], stdin=GROUPS)
    assert (code, out, "rows: already recorded" in err) == (0, "", True)
    growth, review = tmp_path / "growth", tmp_path / "review"
    growth.write_text("added: 1\nextended: 0\n")
    review.write_text("")
    code, out, err = capture(tv.main, ["log", "total", "--record", str(body), "--growth", str(growth),
                                       "--review-rows", str(review), "--model", "m", "--state", "ran"])
    assert code == 0, err
    assert "kept=2" in out
    section = w.body().split("## Run Metrics")[1]
    assert HEAD_COLUMNS in section
    assert all(len(ln.strip("|").split("|")) == 7 for ln in section.splitlines() if ln.startswith("| child-a"))


def test_contradicting_evidence_writes_nothing_and_exits_1(ready):
    w = ready
    w.finish_child("a")
    ev = w.dir / "child-a" / "evidence-committed.json"
    data = json.loads(ev.read_text())
    data["ok"] = False
    ev.write_text(json.dumps(data))
    before = w.body()
    code, out, err = w.done("a")
    assert (code, reason(err)) == (1, "evidence-contradicts-report")
    assert w.body() == before and w.status("child-a") == "ready" and w.log() == []


@pytest.mark.parametrize("missing", ["gate-only", "every-report"])
def test_a_missing_report_is_refused_with_nothing_written(ready, missing):
    w = ready
    if missing == "gate-only":
        w.finish_child("a")
        (w.dir / "child-a" / "gate.md").unlink()
    before = w.body()
    code, _, err = w.done("a")
    assert (code, reason(err)) == (1, "report-invalid")
    assert w.body() == before and w.status("child-a") == "ready"


def test_a_gate_that_found_drift_is_not_a_done(ready):
    w = ready
    w.finish_child("a", verdict_text="Verdict: DRIFT\n\n## Findings\n- off\n")
    code, _, err = w.done("a")
    assert (code, reason(err)) == (1, "gate-not-pass")
    assert w.status("child-a") == "ready"


def test_done_re_runs_the_evidence_check_over_the_repo(ready):
    w = ready
    w.finish_child("a")
    git(w.repo, "checkout", "-q", "-b", "side", w.base)
    other = commit(w.repo, "other.txt")
    git(w.repo, "checkout", "-q", "work")
    ev = w.dir / "child-a" / "evidence-committed.json"
    data = json.loads(ev.read_text())
    data["detail"] = f"commits on work after base: {other}"
    ev.write_text(json.dumps(data))
    before = w.body()
    code, _, err = w.done("a")
    assert (code, reason(err)) == (1, "evidence-contradicts-report")
    assert w.body() == before and w.status("child-a") == "ready" and w.log() == []


def test_a_lore_failure_on_the_status_write_exits_nonzero_and_logs_nothing(ready):
    w = ready
    w.finish_child("a")
    w.lore.inject(lambda argv, stdin: argv[:3] == ["record", "update", "task/child-a"], returncode=1, stderr="boom")
    code, _, _ = w.done("a")
    assert code != 0
    assert w.log() == []


@pytest.mark.parametrize("to", ["open", "complete", "in_progress", ""])
def test_a_status_outside_the_allow_list_is_refused(ready, to):
    code, _, err = ready.rec("status", "--task", PARENT, "--to", to, "--child", "child-a", "--repo", str(ready.repo))
    assert (code, reason(err) if code else "") == (2, "bad-status")
    assert ready.status("child-a") == "ready"


def test_blocked_with_a_reason_and_no_report_writes_a_note_naming_the_run_dir_and_failing_kind(ready):
    w = ready
    w.put("build", "Status: BLOCKED\n\n## What I built\nx\n", "child-a")
    code, out, err = w.rec("status", "--task", PARENT, "--to", "blocked", "--child", "child-a", "--repo", str(w.repo),
                           stdin=b"cannot reach the registry")
    assert code == 0, err
    assert w.status("child-a") == "blocked"
    note = w.note("child-a")
    assert "cannot reach the registry" in note and "build" in note and str(w.dir) in note


@pytest.mark.parametrize("fault", ["rows", "status", "status-landed", "graph"])
def test_a_replay_after_a_crash_leaves_one_row_one_status_one_log_entry(ready, fault):
    w = ready
    w.finish_child("a", build_report(tail="\n" + "```json\n" + GROUPS + "\n" + "```\n"))
    if fault == "rows":
        w.lore.inject(lambda argv, s: argv[:3] == ["record", "update", f"task/{PARENT}"], times=2)
    elif fault == "status":
        w.lore.inject(lambda argv, s: argv[:3] == ["record", "update", "task/child-a"], times=1)
    elif fault == "status-landed":
        w.lore.inject(lambda argv, s: argv[:3] == ["record", "update", "task/child-a"], times=1, run_first=True)
    else:
        w.lore.inject(["task", "graph"], times=1)
    assert w.done("a")[0] != 0
    code, out, err = w.done("a")
    assert (code, out.strip()) == (0, "recorded done; next: task/child-b"), err
    assert len(w.metrics_rows("a")) == 1 and len(w.matrix_rows()) == 2
    assert w.status("child-a") == "done"
    assert len([1 for _, k, _ in w.log() if k == "status"]) == 1
    assert "committed" in w.note("child-a")


def test_a_body_ending_in_a_blank_line_takes_the_rows_and_a_block_entry_when_lore_strips_the_diff_tail(w):
    metrics = (f"## Run Metrics\n\n{HEAD_COLUMNS}\n| --- | --- | --- | --- | --- | --- | --- |\n"
               "| child-x | S | 1 | DONE | PASS | m | 1m |\n\n")
    w.make_tasks(body="# Parent one\n\n" + metrics)
    w.ensure()
    w.finish_child("a")

    def stripping(argv, stdin=None):
        if "--diff" in argv:
            stdin = stdin.rstrip(" \n") + "\n"
        return w.lore(argv, stdin)

    assert w.rec("status", "--task", PARENT, "--to", "done", "--child", "child-a", "--repo", str(w.repo), lore=stripping)[0] == 0
    assert len(w.metrics_rows("a")) == 1
    w.create("Blank tail", "in-progress", "# B\n\n" + block_text() + "\n")
    code, _, err = w.rec("block", "--task", "blank-tail", stdin=decision().encode(), lore=stripping)
    assert code == 0, err
    assert "1. **chose x**" in w.body("blank-tail")


def test_a_credential_in_the_blocked_reason_reaches_the_record_redacted(ready):
    w = ready
    code, _, err = w.rec("status", "--task", PARENT, "--to", "blocked", "--repo", str(w.repo),
                         stdin=f"the {TOKEN} was rejected".encode())
    assert code == 0, err
    assert "abcd1234efgh5678ijkl" not in w.note(PARENT) and "[redacted]" in w.note(PARENT)


def test_a_credential_in_a_build_head_value_is_redacted_in_the_metrics_row(ready):
    w = ready
    w.finish_child("a", build_report(Model=TOKEN))
    assert w.done("a")[0] == 0
    row = w.metrics_rows("a")[0]
    assert "abcd1234efgh5678ijkl" not in row and "[redacted]" in row


# ---- next child, run end --------------------------------------------------------------


def test_status_prints_the_next_runnable_child_along_a_chain_and_none_at_the_end(w):
    w.make_tasks(children=("a", "b", "c"))
    w.ensure()
    seen = []
    for c in "abc":
        w.finish_child(c)
        code, out, err = w.done(c)
        assert code == 0, err
        seen.append(out.strip())
    assert seen == ["recorded done; next: task/child-b", "recorded done; next: task/child-c", "recorded done; next: none"]


def test_a_task_with_no_children_has_no_next(w):
    w.create("Parent one", "in-progress")
    w.ensure()
    code, out, err = w.rec("status", "--task", PARENT, "--to", "in-progress", "--repo", str(w.repo))
    assert (code, out.strip()) == (0, "recorded in-progress; next: none"), err


def test_a_parents_done_needs_committed_and_pushed_evidence_and_removes_a_cache_run_dir(solo):
    w = solo
    w.finish_root()
    code, out, err = w.done()
    assert (code, out.strip()) == (0, "recorded done; next: none"), err
    assert w.status(PARENT) == "done"
    assert not w.dir.exists()


def test_a_parents_done_is_refused_when_the_remote_is_not_at_head(solo):
    w = solo
    w.finish_root()
    commit(w.repo, "later.txt")
    code, _, err = w.done()
    assert (code, reason(err)) == (1, "evidence-contradicts-report")
    assert w.status(PARENT) == "in-progress" and w.dir.exists()


def test_a_parents_done_is_refused_when_its_committed_evidence_says_the_claim_failed(solo):
    w = solo
    w.finish_root()
    ev = w.dir / "evidence-committed.json"
    data = json.loads(ev.read_text())
    data["ok"] = False
    ev.write_text(json.dumps(data))
    code, _, err = w.done()
    assert (code, reason(err)) == (1, "evidence-contradicts-report")
    assert w.status(PARENT) == "in-progress"


def test_a_blocked_write_removes_the_cache_run_dir(ready):
    w = ready
    assert w.rec("status", "--task", PARENT, "--to", "blocked", "--repo", str(w.repo), stdin=b"stuck")[0] == 0
    assert not w.dir.exists()


def test_a_workspace_placed_run_dir_is_left_after_the_run_ends(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    w = World(tmp_path)
    member = ws / "m"
    w.repo.rename(member)
    (ws / "manifest.json").write_text(json.dumps({"members": [{"worktree_path": str(member)}]}))
    w.repo = member
    w.create("Parent one", "in-progress")
    w.ensure()
    assert w.dir.parent.parent == ws
    assert w.rec("status", "--task", PARENT, "--to", "blocked", "--repo", str(member), stdin=b"stuck")[0] == 0
    assert w.dir.exists()


def test_a_failed_write_leaves_the_run_dir(ready):
    w = ready
    w.lore.inject(lambda argv, s: argv[:3] == ["record", "update", f"task/{PARENT}"], returncode=1)
    assert w.rec("status", "--task", PARENT, "--to", "blocked", "--repo", str(w.repo), stdin=b"stuck")[0] != 0
    assert w.dir.exists()


def test_a_stuck_outcome_written_through_block_removes_the_run_dir(w):
    w.create("Parent one", "in-progress", "# P\n\n" + block_text())
    w.ensure()
    code, _, err = w.rec("block", "--task", PARENT, "--repo", str(w.repo),
                         stdin=json.dumps({"entry": "outcome", "kind": "stuck"}).encode())
    assert code == 0, err
    assert not w.dir.exists()


# ---- integration ----------------------------------------------------------------------


def marks(w):
    code, out, err = w.rd("marks", "--task", PARENT, "--repo", str(w.repo))
    assert code == 0, err
    return out.splitlines()


def test_two_children_an_interruption_and_a_resume_that_skips_finished_steps(ready):
    w = ready
    w.finish_child("a")
    assert "child-a/gate done" in marks(w) and "child-a/build done" in marks(w)
    # interruption here: no status written yet; the marks tell the resume what is finished
    assert w.done("a")[1].strip() == "recorded done; next: task/child-b"
    w.finish_child("b")
    assert marks(w).count("child-b/gate done") == 1
    assert w.done("b")[1].strip() == "recorded done; next: none"
    w.finish_root()
    assert w.done()[1].strip() == "recorded done; next: none"
    assert [w.status(n) for n in ("child-a", "child-b", PARENT)] == ["done"] * 3
    assert not w.dir.exists()


def test_a_resume_with_the_run_dir_deleted_carries_on_from_the_records(ready):
    w = ready
    w.finish_child("a")
    assert w.done("a")[0] == 0
    run_dir._remove_cache_dir(Path(os.environ["XDG_CACHE_HOME"]) / "craft" / "runs", w.dir)
    assert marks(w) == ["marks: none"]
    code, out, err = w.rec("status", "--task", PARENT, "--to", "in-progress", "--child", "child-b", "--repo", str(w.repo))
    assert (code, out.strip()) == (0, "recorded in-progress; next: none"), err
    w.ensure()
    w.finish_child("b")
    assert w.done("b")[0] == 0
    w.finish_root()
    assert w.done()[0] == 0
    assert len(w.metrics_rows("a")) == 1 and len(w.metrics_rows("b")) == 1


# ---- decision and answer --------------------------------------------------------------


def test_decisions_and_answers_are_appended_in_order(ready):
    w = ready
    assert w.rec("decision", "--run-dir", str(w.dir), stdin=b"Question: q1\nChoice: c1")[0] == 0
    assert w.rec("answer", "--run-dir", str(w.dir), stdin=b"(b)")[0] == 0
    assert w.rec("decision", "--run-dir", str(w.dir), stdin=b"Question: q2")[0] == 0
    assert [(k, p) for _, k, p in w.log()] == [("decision", b"Question: q1\nChoice: c1"), ("answer", b"(b)"),
                                               ("decision", b"Question: q2")]
    assert all(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", ts) for ts, _, _ in w.log())


def test_an_answer_with_newlines_quotes_and_a_token_is_stored_byte_for_byte(ready):
    w = ready
    answer = f'line one\n"quoted" \'single\'\n{TOKEN}\n### 2026-01-01T00:00:00Z status 3\nxyz\n\n'.encode()
    assert w.rec("answer", "--run-dir", str(w.dir), stdin=answer)[0] == 0
    assert w.log()[0][1:] == ("answer", answer)
    assert [k for _, k, _ in w.log()] == ["answer"]


def test_decision_without_a_run_dir_is_refused(w, tmp_path):
    code, _, err = w.rec("decision", "--run-dir", str(tmp_path / "missing"), stdin=b"x")
    assert (code, reason(err)) == (2, "no-run-dir")


def test_the_command_line_runs_as_a_process(ready):  # inert-gate: allow seam smoke of the real entry point
    env = {**os.environ}
    p = subprocess.run([sys.executable, str(SCRIPTS / "record.py"), "decision", "--run-dir", str(ready.dir)],
                       input=b"Question: q", capture_output=True, env=env)
    assert p.returncode == 0, p.stderr
    bad = subprocess.run([sys.executable, str(SCRIPTS / "record.py"), "status", "--task", PARENT, "--to", "open"],
                         capture_output=True, env=env)
    assert bad.returncode == 2 and b"reason-code: bad-status" in bad.stderr
    assert ready.log()[0][2] == b"Question: q"


# ---- block ----------------------------------------------------------------------------


def block_text(extra=""):
    return ("## Unattended run\n\n**Format:** 1\n**Rituals:** execute (1 calls decided unattended)\n"
            "**Checkpoint:** claimed\n**Decisions:**\n**Parked questions:** none\n" + extra)


def decision(summary="chose x", **kw):
    return json.dumps({"entry": "decision", "summary": summary, "question": "which", "choice": "x",
                       "reasoning": "smaller", **kw})


def test_a_credential_in_a_block_entry_reaches_the_record_redacted_and_the_redaction_is_logged(w):
    w.create("Parent one", "in-progress", "# P\n\n" + block_text())
    code, _, err = w.rec("block", "--task", PARENT, stdin=decision(reasoning=f"because {TOKEN} said so").encode())
    assert code == 0, err
    body = w.body()
    assert "abcd1234efgh5678ijkl" not in body and "[redacted]" in body
    assert "2. **A credential-shaped value was redacted**" in body and "reasoning" in body.split("2. **A credential")[1]


@pytest.mark.parametrize("where", ["above-checkpoint", "at-block-end"])
def test_a_block_taken_over_between_read_and_write_is_not_overwritten(w, where):
    w.create("Parent one", "in-progress", "# P\n\n" + block_text())
    fired = []

    def racing(argv, stdin=None):
        if argv[:2] == ["record", "update"] and "--diff" in argv and not fired:
            fired.append(1)
            cur = w.body()
            if where == "above-checkpoint":
                taken = cur.replace("**Checkpoint:** claimed", "**Outcome:** stuck\n**Checkpoint:** taken over by a resumed run")
            else:
                taken = cur.replace("**Parked questions:** none\n", "**Parked questions:** none\n**Outcome:** stuck\n")
            assert w.lore(["record", "update", f"task/{PARENT}"], taken).returncode == 0
        return w.lore(argv, stdin)

    code, _, err = w.rec("block", "--task", PARENT, stdin=decision().encode(), lore=racing)
    assert (code, reason(err)) == (1, "block-closed")
    assert "chose x" not in w.body() and "**Outcome:** stuck" in w.body()


def test_a_block_write_that_fails_once_is_retried_and_twice_is_refused(w):
    w.create("Parent one", "in-progress", "# P\n\n" + block_text())
    w.lore.inject(lambda argv, s: argv[:3] == ["record", "update", f"task/{PARENT}"], times=1)
    assert w.rec("block", "--task", PARENT, stdin=decision().encode())[0] == 0
    assert w.body().count("chose x") == 1
    w.lore.inject(lambda argv, s: argv[:3] == ["record", "update", f"task/{PARENT}"], times=2)
    code, _, err = w.rec("block", "--task", PARENT, stdin=decision("again").encode())
    assert (code, reason(err)) == (1, "block-write-failed")
    assert "again" not in w.body()


def test_a_record_from_a_shared_layer_is_refused(w):
    w.create("Parent one", "in-progress", "# P\n\n" + block_text())
    shown = json.dumps({"body": "x", "revision": "a" * 64, "layer": "shared", "sidecar": {}})
    w.lore.inject(["record", "show"], returncode=0, stdout=shown)
    code, _, err = w.rec("block", "--task", PARENT, stdin=decision().encode())
    assert (code, reason(err)) == (2, "shared-layer-record")


def test_a_block_entry_that_is_not_json_is_refused(w):
    w.create("Parent one", "in-progress", "# P\n\n" + block_text())
    code, _, err = w.rec("block", "--task", PARENT, stdin=b"just words")
    assert (code, reason(err)) == (2, "bad-entry")
