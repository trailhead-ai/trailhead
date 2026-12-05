"""Tests for evidence.py — committed / pushed / clean-tree claims written as
evidence files into a run directory.

Exit-code contract: 0 the claim holds, 1 it does not, 2 fail-closed with a
`reason-code:` line on stderr. Every repository is a real git repo under
tmp_path; the remote is a real bare repo. --run-dir is the run root and --out names a
file under it, as for an attempt's evidence/ folder.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).parent.parent
SCRIPT = REPO_ROOT / "plugins" / "craft" / "scripts" / "evidence.py"

sys.path.insert(0, str(SCRIPT.parent))
_spec = importlib.util.spec_from_file_location("evidence", SCRIPT)
evidence = importlib.util.module_from_spec(_spec)
sys.modules["evidence"] = evidence
_spec.loader.exec_module(evidence)

KEYS = {"claim", "ok", "repo", "branch", "head", "base", "checked_at", "detail"}


@pytest.fixture(autouse=True)
def hermetic_git(monkeypatch, tmp_path):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "no-global-config"))
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", "/dev/null")
    monkeypatch.setenv("GIT_AUTHOR_NAME", "T")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "t@example.com")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "T")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "t@example.com")


def git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    assert r.returncode == 0, f"git {args} failed: {r.stderr}"
    return r.stdout.strip()


def commit(repo: Path, name: str, text: str = "x\n") -> str:
    (repo / name).write_text(text)
    git(repo, "add", name)
    git(repo, "-c", "commit.gpgsign=false", "commit", "-qm", f"add {name}")
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path) -> Path:
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q", "-b", "work")
    commit(r, "base.txt")
    return r


@pytest.fixture
def run_dir(tmp_path) -> Path:
    d = tmp_path / "run"
    d.mkdir()
    (d / "run.json").write_text(json.dumps({"runid": "20261104T120000Z-a1b2c3"}))
    return d


@pytest.fixture
def remote(tmp_path, repo) -> Path:
    """A bare repo reached through origin, whose URL is not a local path."""
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    git(repo, "remote", "add", "origin", "https://example.invalid/remote.git")
    set_upstream(repo, "origin")
    return bare


def via(bare: Path):
    """A git whose ls-remote reads the bare repo; every other call is the real git."""

    def wrapper(args, cwd):
        if args[0] == "ls-remote":
            args = [args[0], str(bare), *args[2:]]
        return evidence._git(args, cwd)

    return wrapper


def push(repo: Path, bare: Path, *extra: str) -> None:
    git(repo, "push", "-q", *extra, str(bare), "work")


def set_upstream(repo: Path, remote_name: str) -> None:
    git(repo, "config", "branch.work.remote", remote_name)
    git(repo, "config", "branch.work.merge", "refs/heads/work")


def evidence_out(claim):
    return f"steps/0001-build/a/attempt-1/evidence/{claim}.json"


def run(claim, repo, run_dir, *extra, out=None, branch="work"):
    cmd = [
        sys.executable,
        str(SCRIPT),
        claim,
        "--repo",
        str(repo),
        f"--branch={branch}",
        "--run-dir",
        str(run_dir),
        "--out",
        str(run_dir / (out or evidence_out(claim))),
        *extra,
    ]
    return subprocess.run(cmd, capture_output=True, text=True)


def run_pushed(repo, run_dir, git_fn, *extra):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = evidence.main(
            [
                "pushed",
                "--repo",
                str(repo),
                "--branch=work",
                "--run-dir",
                str(run_dir),
                "--out",
                str(run_dir / evidence_out("pushed")),
                *extra,
            ],
            git=git_fn,
            sleep=lambda s: None,
        )
    return subprocess.CompletedProcess([], rc, out.getvalue(), err.getvalue())


def written(run_dir) -> list[Path]:
    return sorted(run_dir.glob("steps/*/*/attempt-*/evidence/*.json"))


def read(run_dir) -> dict:
    (path,) = written(run_dir)
    return json.loads(path.read_text())


# committed


def test_committed_holds_for_a_commit_after_base(repo, run_dir):
    base = git(repo, "rev-parse", "HEAD")
    sha = commit(repo, "new.txt")
    r = run("committed", repo, run_dir, "--base", base, "--sha", sha)
    assert r.returncode == 0, r.stdout + r.stderr
    ev = read(run_dir)
    assert set(ev) == KEYS
    assert ev["claim"] == "committed" and ev["ok"] is True
    assert ev["head"] == sha and ev["base"] == base and ev["branch"] == "work"
    assert sha in ev["detail"]


def test_committed_fails_for_a_commit_on_another_branch_even_when_head_has_it(repo, run_dir):
    base = git(repo, "rev-parse", "HEAD")
    commit(repo, "new.txt")
    git(repo, "checkout", "-q", "-b", "other", base)
    stray = commit(repo, "stray.txt")
    r = run("committed", repo, run_dir, "--base", base, "--sha", stray)
    assert r.returncode == 1
    ev = read(run_dir)
    assert ev["ok"] is False and stray in ev["detail"]


def test_committed_fails_for_a_branch_commit_not_reachable_from_head(repo, run_dir):
    base = git(repo, "rev-parse", "HEAD")
    ahead = commit(repo, "new.txt")
    git(repo, "checkout", "-q", "--detach", base)
    r = run("committed", repo, run_dir, "--base", base, "--sha", ahead)
    assert r.returncode == 1
    assert ahead in read(run_dir)["detail"]


def test_committed_fails_for_the_base_commit_itself(repo, run_dir):
    base = git(repo, "rev-parse", "HEAD")
    commit(repo, "new.txt")
    r = run("committed", repo, run_dir, "--base", base, "--sha", base)
    assert r.returncode == 1
    assert read(run_dir)["ok"] is False


def test_committed_fails_for_a_commit_before_base(repo, run_dir):
    first = git(repo, "rev-parse", "HEAD")
    base = commit(repo, "second.txt")
    commit(repo, "third.txt")
    r = run("committed", repo, run_dir, "--base", base, "--sha", first)
    assert r.returncode == 1
    assert read(run_dir)["ok"] is False


def test_committed_requires_every_named_sha(repo, run_dir):
    base = git(repo, "rev-parse", "HEAD")
    good = commit(repo, "new.txt")
    r = run("committed", repo, run_dir, "--base", base, "--sha", good, "--sha", base)
    assert r.returncode == 1
    ev = read(run_dir)
    assert good in ev["detail"] and base in ev["detail"]


def test_committed_unknown_sha_is_bad_ref(repo, run_dir):
    base = git(repo, "rev-parse", "HEAD")
    r = run("committed", repo, run_dir, "--base", base, "--sha", "f" * 40)
    assert r.returncode == 2
    assert "reason-code: bad-ref" in r.stderr
    assert not written(run_dir)


def test_a_missing_git_is_fail_closed_with_a_reason_code(repo, run_dir, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PATH", str(tmp_path / "no-bin"))
    rc = evidence.main(
        [
            "clean",
            "--repo",
            str(repo),
            "--branch",
            "work",
            "--run-dir",
            str(run_dir),
            "--out",
            str(run_dir / evidence_out("clean")),
        ]
    )
    assert rc == 2
    assert "reason-code: not-a-repo" in capsys.readouterr().err
    assert not written(run_dir)


def test_not_a_repo_is_fail_closed(tmp_path, run_dir):
    plain = tmp_path / "plain"
    plain.mkdir()
    r = run("clean", plain, run_dir)
    assert r.returncode == 2
    assert "reason-code: not-a-repo" in r.stderr


# pushed


def test_pushed_holds_when_remote_head_equals_local(repo, run_dir, remote):
    push(repo, remote)
    r = run_pushed(repo, run_dir, via(remote))
    assert r.returncode == 0, r.stdout + r.stderr
    ev = read(run_dir)
    assert ev["ok"] is True and ev["head"] == git(repo, "rev-parse", "HEAD")


def test_pushed_without_remote_checks_the_branchs_upstream_remote(repo, run_dir, tmp_path):
    bare = tmp_path / "mirror.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    git(repo, "remote", "add", "mirror", "git@example.invalid:team/mirror.git")
    set_upstream(repo, "mirror")
    push(repo, bare)
    r = run_pushed(repo, run_dir, via(bare))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "mirror" in read(run_dir)["detail"]


@pytest.mark.parametrize("how", ["relative-path-to-a-bare-repo", "configured-remote-that-is-not-the-upstream"])
def test_pushed_refuses_a_remote_that_is_not_the_branchs_upstream_and_writes_nothing(
    repo, run_dir, remote, tmp_path, how
):
    push(repo, remote)
    if how == "relative-path-to-a-bare-repo":
        named = "inside.git"
        subprocess.run(["git", "init", "-q", "--bare", str(repo / named)], check=True)
        git(repo, "push", "-q", named, "work")
    else:
        git(repo, "remote", "add", "mirror", "https://example.invalid/mirror.git")
        named = "mirror"
    r = run("pushed", repo, run_dir, "--remote", named)
    assert r.returncode == 2
    assert "reason-code: remote-not-upstream" in r.stderr
    assert not written(run_dir)


def test_pushed_refuses_a_branch_with_no_configured_upstream_and_writes_nothing(repo, run_dir, remote):
    push(repo, remote)
    git(repo, "config", "--unset", "branch.work.remote")
    r = run("pushed", repo, run_dir)
    assert r.returncode == 2
    assert "reason-code: remote-not-upstream" in r.stderr
    assert not written(run_dir)


def test_pushed_refuses_an_upstream_remote_that_is_not_configured_and_writes_nothing(repo, run_dir):
    set_upstream(repo, "ghost")
    r = run("pushed", repo, run_dir)
    assert r.returncode == 2
    assert "reason-code: remote-not-configured" in r.stderr
    assert not written(run_dir)


def test_pushed_fails_for_an_unpushed_local_commit(repo, run_dir, remote):
    push(repo, remote)
    commit(repo, "new.txt")
    r = run_pushed(repo, run_dir, via(remote))
    assert r.returncode == 1
    assert read(run_dir)["ok"] is False


def test_pushed_ignores_a_stale_tracking_ref(repo, run_dir, remote):
    push(repo, remote)
    new = commit(repo, "new.txt")
    git(repo, "update-ref", "refs/remotes/origin/work", new)
    r = run_pushed(repo, run_dir, via(remote))
    assert r.returncode == 1
    assert read(run_dir)["ok"] is False


def test_pushed_missing_remote_branch_names_it(repo, run_dir, remote):
    r = run_pushed(repo, run_dir, via(remote))
    assert r.returncode == 1
    ev = read(run_dir)
    assert ev["ok"] is False and "work" in ev["detail"]


def test_pushed_unreachable_remote_is_remote_unreadable(repo, run_dir, tmp_path):
    git(repo, "remote", "add", "origin", "https://example.invalid/gone.git")
    set_upstream(repo, "origin")
    r = run_pushed(repo, run_dir, via(tmp_path / "does-not-exist.git"), "--attempts", "2", "--retry-delay", "0")
    assert r.returncode == 2
    assert "reason-code: remote-unreadable" in r.stderr
    assert not written(run_dir)


@pytest.mark.parametrize(
    "url",
    ["{bare}", "file://{bare}", "https://example.invalid/r.git", "../relative/remote.git"],
    ids=["absolute-path", "file-url", "insteadof-onto-a-local-path", "relative-path"],
)
def test_pushed_refuses_an_upstream_whose_url_is_a_local_path_and_writes_nothing(repo, run_dir, tmp_path, url):
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    git(repo, "remote", "add", "origin", url.format(bare=bare))
    if url.startswith("https://"):
        git(repo, "config", f"url.{bare}.insteadOf", "https://example.invalid/r.git")
    set_upstream(repo, "origin")
    push(repo, bare)
    r = run("pushed", repo, run_dir)
    assert r.returncode == 2
    assert "reason-code: remote-local" in r.stderr
    assert not written(run_dir)


@pytest.mark.parametrize(
    "url",
    ["https://example.invalid/r.git", "ssh://git@example.invalid/r.git", "git@example.invalid:team/r.git"],
)
def test_pushed_holds_for_a_non_local_upstream_url(repo, run_dir, tmp_path, url):
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    git(repo, "remote", "add", "origin", url)
    set_upstream(repo, "origin")
    push(repo, bare)
    r = run_pushed(repo, run_dir, via(bare))
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.parametrize(
    ("url", "local"),
    [
        ("/tmp/a://b", True),
        ("://host/x", True),
        ("file:///srv/r.git", True),
        ("https://example.com/r.git", False),
        ("ssh://git@host/r", False),
        ("git@host:r", False),
    ],
)
def test_is_local_url_reads_local_paths_containing_a_scheme_separator_as_local(url, local):
    assert evidence._is_local_url(url) is local


def _flaky(real, fail_first: int):
    calls = {"ls-remote": 0}

    def wrapper(args, cwd):
        if "ls-remote" in args:
            calls["ls-remote"] += 1
            if calls["ls-remote"] <= fail_first:
                return subprocess.CompletedProcess(args, 128, "", "network down")
        return real(args, cwd)

    return wrapper, calls


def _main(repo, run_dir, git_fn, attempts):
    return evidence.main(
        [
            "pushed",
            "--repo",
            str(repo),
            "--branch",
            "work",
            "--run-dir",
            str(run_dir),
            "--out",
            str(run_dir / evidence_out("pushed")),
            "--attempts",
            str(attempts),
            "--retry-delay",
            "0",
        ],
        git=git_fn,
        sleep=lambda s: None,
    )


def test_pushed_retries_then_gives_the_real_verdict(repo, run_dir, remote):
    push(repo, remote)
    flaky, calls = _flaky(via(remote), fail_first=1)
    assert _main(repo, run_dir, flaky, attempts=3) == 0
    assert calls["ls-remote"] == 2
    assert read(run_dir)["ok"] is True


def test_pushed_gives_up_after_the_attempt_count(repo, run_dir, remote):
    flaky, calls = _flaky(via(remote), fail_first=99)
    assert _main(repo, run_dir, flaky, attempts=3) == 2
    assert calls["ls-remote"] == 3


# clean


def test_clean_holds_for_an_unchanged_tree(repo, run_dir):
    r = run("clean", repo, run_dir)
    assert r.returncode == 0, r.stdout + r.stderr
    assert read(run_dir)["ok"] is True


def test_clean_fails_for_an_untracked_file_and_lists_it(repo, run_dir):
    (repo / "stray.txt").write_text("s\n")
    r = run("clean", repo, run_dir)
    assert r.returncode == 1
    ev = read(run_dir)
    assert ev["ok"] is False and "stray.txt" in ev["detail"]


def test_clean_fails_for_a_modified_tracked_file_and_lists_it(repo, run_dir):
    (repo / "base.txt").write_text("changed\n")
    r = run("clean", repo, run_dir)
    assert r.returncode == 1
    assert "base.txt" in read(run_dir)["detail"]


@pytest.mark.parametrize("allow", [[], ["notes/"], ["a.txt", "b/"]])
def test_clean_evidence_records_the_allow_list_it_was_taken_with(repo, run_dir, allow):
    extra = [arg for entry in allow for arg in ("--allow", entry)]
    assert run("clean", repo, run_dir, *extra).returncode == 0
    assert read(run_dir)["allow"] == allow


def test_only_clean_evidence_carries_an_allow_list(repo, run_dir, remote):
    push(repo, remote)
    assert run_pushed(repo, run_dir, via(remote)).returncode == 0
    assert "allow" not in read(run_dir)


def test_clean_ignores_an_allowed_path_but_not_others(repo, run_dir):
    (repo / "allowed.txt").write_text("a\n")
    r = run("clean", repo, run_dir, "--allow", "allowed.txt")
    assert r.returncode == 0, r.stdout + r.stderr
    (repo / "other.txt").write_text("o\n")
    r = run("clean", repo, run_dir, "--allow", "allowed.txt")
    assert r.returncode == 1
    detail = read(run_dir)["detail"]
    assert "other.txt" in detail and "allowed.txt" not in detail


def test_clean_allow_directory_prefix_covers_files_beneath(repo, run_dir):
    (repo / "out").mkdir()
    (repo / "out" / "a.txt").write_text("a\n")
    r = run("clean", repo, run_dir, "--allow", "out/")
    assert r.returncode == 0, r.stdout + r.stderr


def test_clean_allow_entry_without_a_trailing_slash_is_an_exact_path_not_a_prefix(repo, run_dir):
    (repo / "outside.txt").write_text("o\n")
    r = run("clean", repo, run_dir, "--allow", "out")
    assert r.returncode == 1
    assert "outside.txt" in read(run_dir)["detail"]


# evidence file and containment


@pytest.mark.parametrize(
    "meta",
    [None, "not json", "[1]", json.dumps({"runid": "run-one"}), json.dumps({"other": 1})],
    ids=["no-run-json", "not-json", "not-an-object", "runid-wrong-shape", "no-runid"],
)
def test_a_run_dir_that_is_not_a_run_root_is_refused_and_nothing_is_written(repo, tmp_path, meta):
    plain = tmp_path / "plain"
    plain.mkdir()
    if meta is not None:
        (plain / "run.json").write_text(meta)
    r = run("clean", repo, plain)
    assert r.returncode == 2
    assert "reason-code: bad-run-dir" in r.stderr
    assert not written(plain)


def test_the_evidence_folder_is_created_0700(repo, run_dir):
    out = run_dir / "steps" / "0001-build" / "a" / "attempt-1" / "evidence" / "clean.json"
    r = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "clean",
            "--repo",
            str(repo),
            "--branch",
            "work",
            "--run-dir",
            str(run_dir),
            "--out",
            str(out),
        ],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert stat.S_IMODE(os.stat(out.parent).st_mode) == 0o700


def test_evidence_file_is_mode_0600(repo, run_dir):
    run("clean", repo, run_dir)
    (path,) = written(run_dir)
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


@pytest.mark.parametrize("previous", [None, '{"old": true}\n'])
def test_failed_rename_leaves_target_untouched_and_no_temp_file(tmp_path, previous):
    target = tmp_path / "ev.json"
    if previous is not None:
        target.write_text(previous)

    def failing_replace(src, dst):
        raise OSError("rename refused")

    with pytest.raises(OSError, match="rename refused"):
        evidence._write_atomic(target, {"new": True}, replace=failing_replace)

    if previous is None:
        assert not target.exists()
    else:
        assert target.read_text() == previous
    assert sorted(p.name for p in tmp_path.iterdir()) == ([] if previous is None else ["ev.json"])


def test_out_outside_run_dir_is_refused_before_any_git_call(repo, run_dir, tmp_path):
    outside = tmp_path / "elsewhere.json"
    calls = []

    def spy_git(args, cwd):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")

    rc = evidence.main(
        ["clean", "--repo", str(repo), "--branch", "work", "--run-dir", str(run_dir), "--out", str(outside)],
        git=spy_git,
    )
    assert rc == 2 and calls == [] and not outside.exists()


def test_out_through_a_symlink_out_of_run_dir_is_refused(repo, run_dir, tmp_path):
    target = tmp_path / "target"
    target.mkdir()
    (run_dir / "link").symlink_to(target)
    r = run("clean", repo, run_dir, out="link/ev.json")
    assert r.returncode == 2
    assert "reason-code: out-outside-run-dir" in r.stderr
    assert not (target / "ev.json").exists()


@pytest.mark.parametrize(
    "out",
    [
        "ev.json",
        "run.json",
        "steps/0001-build/a/attempt-1/report.json",
        "steps/0001-build/a/attempt-1/evidence/pushed.json",
        "steps/0001-build/a/attempt-1/evidence/nested/clean.json",
        "steps/0001-build/a/evidence/clean.json",
        "steps/0001-build/attempt-1/evidence/clean.json",
        "steps/0001-build/a/b/attempt-1/evidence/clean.json",
        "steps/0001-build/a/attempt-/evidence/clean.json",
        "steps/0001-build/a/attempt-x/evidence/clean.json",
        "steps/0001-build/a/attempt-1/evidence/clean.json.bak",
    ],
)
def test_out_must_be_the_claims_file_in_an_attempts_evidence_folder(repo, run_dir, out):
    before = (run_dir / "run.json").read_text()
    r = run("clean", repo, run_dir, out=out)
    assert r.returncode == 2
    assert "reason-code: out-outside-run-dir" in r.stderr
    assert not written(run_dir) and not (run_dir / "ev.json").exists()
    assert (run_dir / "run.json").read_text() == before


@pytest.mark.parametrize("claim", ["clean", "committed"])
def test_each_claim_is_written_to_its_own_file_in_the_attempts_evidence_folder(repo, run_dir, claim):
    extra = (
        ["--base", git(repo, "rev-parse", "HEAD"), "--sha", git(repo, "rev-parse", "HEAD")]
        if claim == "committed"
        else []
    )
    r = run(claim, repo, run_dir, *extra)
    assert r.returncode in (0, 1), r.stderr
    assert [p.name for p in written(run_dir)] == [f"{claim}.json"]


@pytest.mark.parametrize("branch", ["a/../b", "-bad", "--upload-pack=x", "bad branch", ""])
def test_unsafe_branch_value_is_refused(repo, run_dir, branch):
    r = run("clean", repo, run_dir, branch=branch)
    assert r.returncode == 2
    assert "reason-code: unsafe-value" in r.stderr
    assert not written(run_dir)
