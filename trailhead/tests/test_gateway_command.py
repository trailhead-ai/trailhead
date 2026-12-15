"""`outpost-gateway run list` against a stub Outpost and a fake harness ancestor."""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import threading
from pathlib import Path

import pytest

from trailhead.gateway import command, outpost_http, register

from trailhead.tests._gateway_support import (
    CLIENT_ID,
    CLIENT_SECRET,
    TOKEN,
    Cut,
    StubOutpost,
    denied_socket_folder,
    gateway_socket_path,
    run_gateway_runner,
    short_state_dir,
    silent_socket,
    stale_socket,
    tcp_squatter,
    runner_env,
    write_authority,
    write_credential,
)
from trailhead.tests._harness_process_support import make_fake_harness

RUNS = [
    {"id": 1, "workspace": "trailhead/ws", "job": "unit-tests", "state": "completed",
     "result": "failure", "reason": "no runner for ubuntu-22.04", "created_at": "2026-11-10T09:00:00Z"},
    {"id": 2, "workspace": "trailhead/ws", "job": "lint", "state": "in_progress",
     "result": None, "reason": None, "created_at": "2026-11-10T09:05:00Z"},
]

DOCKET_FIXTURE = json.loads(
    (Path(__file__).resolve().parents[2] / "tools/docket/tests/fixtures/gateway-docket-workspaces.json").read_text()
)

WORKSPACE_FIXTURE = json.loads(
    (Path(__file__).resolve().parents[2] / "tools/docket/tests/fixtures/gateway-workspace-create.json").read_text()
)

SANDBOX_LINE = "outpost-gateway is running inside the sandbox; run it on its own, not piped or chained"


@pytest.fixture
def launcher(tmp_path):
    return make_fake_harness(tmp_path / "fake")


@pytest.fixture
def state():
    """Outpost's state folder, short enough that the gateway socket path under it fits in a socket address."""
    d = short_state_dir()
    yield d
    shutil.rmtree(d, ignore_errors=True)


def _run(launcher, tmp_path, state, argv=("run", "list"), *, seed=True, extra_env=None):
    return run_gateway_runner(
        launcher,
        list(argv),
        state_dir=state,
        seed=(lambda key: write_credential(state, key)) if seed is True else seed,
        extra_env=extra_env,
        scratch=tmp_path,
    )


@pytest.mark.needs_unix_socket
class TestRunList:
    def test_prints_the_stub_s_runs_as_a_table(self, launcher, tmp_path, state):
        with StubOutpost(state, workspace="trailhead/ws", runs=RUNS):
            r = _run(launcher, tmp_path, state)
        assert r.proc.returncode == 0, r.proc.stderr
        lines = r.proc.stdout.splitlines()
        assert lines[0].split() == ["ID", "JOB", "STATE", "RESULT", "REASON", "CREATED"]
        assert lines[1].split() == [
            "1", "unit-tests", "completed", "failure", "no", "runner", "for", "ubuntu-22.04", "2026-11-10T09:00:00Z"
        ]
        assert lines[2].split() == ["2", "lint", "in_progress", "-", "-", "2026-11-10T09:05:00Z"]

    def test_json_flag_prints_the_workspace_and_runs(self, launcher, tmp_path, state):
        with StubOutpost(state, workspace="trailhead/ws", runs=RUNS):
            r = _run(launcher, tmp_path, state, ("run", "list", "--json"))
        assert r.proc.returncode == 0, r.proc.stderr
        assert json.loads(r.proc.stdout) == {"workspace": "trailhead/ws", "runs": RUNS}

    def test_no_runs_line_names_the_workspace(self, launcher, tmp_path, state):
        with StubOutpost(state, workspace="acme/feature-x", runs=[]):
            r = _run(launcher, tmp_path, state)
        assert r.proc.returncode == 0, r.proc.stderr
        assert r.proc.stdout == "No runs in workspace acme/feature-x\n"

    def test_token_request_carries_the_credential_files_id_and_secret(self, launcher, tmp_path, state):
        def seed(key):
            write_credential(state, key, client_id="other-id", client_secret="other-secret")

        with StubOutpost(state, client_id="other-id", client_secret="other-secret", runs=RUNS) as stub:
            r = _run(launcher, tmp_path, state, seed=seed)
            token_req = next(q for q in stub.requests if q.path == "/broker/token")
        assert r.proc.returncode == 0, r.proc.stderr
        assert token_req.method == "POST"
        import base64

        assert token_req.headers["authorization"] == "Basic " + base64.b64encode(b"other-id:other-secret").decode()
        assert token_req.body == "grant_type=client_credentials"

    def test_runs_request_carries_the_bearer_token_the_stub_issued(self, launcher, tmp_path, state):
        with StubOutpost(state, token="a-different-token", runs=RUNS) as stub:
            r = _run(launcher, tmp_path, state)
            runs_req = next(q for q in stub.requests if q.path == "/gateway/runs")
        assert r.proc.returncode == 0, r.proc.stderr
        assert runs_req.headers["authorization"] == "Bearer a-different-token"

    def test_requests_ignore_proxy_environment(self, launcher, tmp_path, state):
        with StubOutpost(state, runs=RUNS):
            r = _run(
                launcher, tmp_path, state,
                extra_env={
                    "HTTP_PROXY": "http://127.0.0.1:9",
                    "http_proxy": "http://127.0.0.1:9",
                    "NO_PROXY": "",
                    "no_proxy": "",
                },
            )
        assert r.proc.returncode == 0, r.proc.stderr


class TestFailurePaths:
    def _fails_with(self, r, text):
        assert r.proc.returncode != 0
        assert r.proc.stdout == ""
        assert r.proc.stderr.splitlines() == [text]

    @pytest.mark.needs_unix_socket
    def test_no_harness_ancestor_says_it_is_running_in_the_sandbox(self, tmp_path, state):
        import subprocess
        import sys
        from trailhead.tests._gateway_support import GATEWAY_RUNNER, REPO_ROOT

        with StubOutpost(state, runs=RUNS) as stub:
            proc = subprocess.run(
                [sys.executable, str(GATEWAY_RUNNER), str(tmp_path / "env.json"), "run", "list"],
                capture_output=True, text=True, cwd=REPO_ROOT,
                env=runner_env(state, extra={"GATEWAY_RUNNER_NO_HARNESS": "1"}),
            )
            assert stub.requests == []
        assert proc.returncode != 0
        assert proc.stdout == ""
        assert proc.stderr.strip() == SANDBOX_LINE

    @pytest.mark.needs_unix_socket
    @pytest.mark.skipif(os.geteuid() == 0, reason="root reads mode-000 files")
    def test_unreadable_credential_file_says_it_is_running_in_the_sandbox(self, launcher, tmp_path, state):
        def seed(key):
            write_credential(state, key).chmod(0)

        with StubOutpost(state, runs=RUNS) as stub:
            r = _run(launcher, tmp_path, state, seed=seed)
            assert stub.requests == []
        self._fails_with(r, SANDBOX_LINE)

    @pytest.mark.needs_unix_socket
    def test_a_credential_file_that_is_a_symlink_is_refused_naming_it_and_no_request_is_sent(
        self, launcher, tmp_path, state
    ):
        decoy = tmp_path / "another-sessions-credential.json"
        decoy.write_text(json.dumps({"client_id": "other-id", "client_secret": "other-secret"}))
        decoy.chmod(0o600)
        links = []

        def seed(key):
            path = state / "sessions" / key / "gateway-client.json"
            path.parent.mkdir(parents=True)
            path.symlink_to(decoy)
            links.append(path)

        with StubOutpost(state, client_id="other-id", client_secret="other-secret", runs=RUNS) as stub:
            r = _run(launcher, tmp_path, state, seed=seed)
            assert stub.requests == []
        assert r.proc.returncode == 2 and r.proc.stdout == ""
        (line,) = r.proc.stderr.splitlines()
        assert str(links[0]) in line and "symbolic link" in line

    @pytest.mark.needs_unix_socket
    @pytest.mark.parametrize("mode", [0o644, 0o640, 0o660, 0o400, 0o700])
    def test_a_credential_file_whose_mode_is_not_0600_is_refused_naming_it_and_no_request_is_sent(
        self, launcher, tmp_path, state, mode
    ):
        paths = []

        def seed(key):
            paths.append(write_credential(state, key))
            paths[0].chmod(mode)

        with StubOutpost(state, runs=RUNS) as stub:
            r = _run(launcher, tmp_path, state, seed=seed)
            assert stub.requests == []
        assert r.proc.returncode == 2 and r.proc.stdout == ""
        (line,) = r.proc.stderr.splitlines()
        assert str(paths[0]) in line and f"mode {mode:04o}" in line and "0600" in line

    @pytest.mark.needs_unix_socket
    def test_a_credential_file_that_is_not_a_regular_file_is_refused_and_no_request_is_sent(
        self, launcher, tmp_path, state
    ):
        def seed(key):
            (state / "sessions" / key / "gateway-client.json").mkdir(parents=True)

        with StubOutpost(state, runs=RUNS) as stub:
            r = _run(launcher, tmp_path, state, seed=seed)
            assert stub.requests == []
        assert r.proc.returncode == 2 and r.proc.stdout == ""
        assert "not a regular file" in r.proc.stderr

    def test_a_credential_file_the_operator_does_not_own_is_refused_and_no_request_is_sent(
        self, tmp_path, state, monkeypatch
    ):
        # Running as the operator, no file can be made another user's, so the owner the command compares against is
        # injected.
        write_credential(state, "k1")
        monkeypatch.setenv("OUTPOST_STATE_DIR", str(state))
        monkeypatch.setattr(command, "_operator_uid", lambda: os.geteuid() + 1)
        with pytest.raises(command.CommandError, match=r"gateway-client\.json.*not owned by you"):
            command._read_credential("k1")

    def test_a_credential_file_the_operator_owns_with_mode_0600_is_read(self, tmp_path, state, monkeypatch):
        write_credential(state, "k1", client_id="the-id", client_secret="the-secret")
        monkeypatch.setenv("OUTPOST_STATE_DIR", str(state))
        assert command._read_credential("k1") == ("the-id", "the-secret")

    @pytest.mark.needs_unix_socket
    def test_credential_missing_refusal_is_named_by_its_reason_code(self, launcher, tmp_path, state):
        body = {"reason": "credential_missing", "message": "No credential was presented."}
        with StubOutpost(state, runs_reply=(401, body)):
            r = _run(launcher, tmp_path, state)
        self._fails_with(r, "outpost-gateway: credential_missing: No credential was presented.")

    @pytest.mark.needs_unix_socket
    def test_credential_unrecognised_refusal_is_named_by_its_reason_code(self, launcher, tmp_path, state):
        body = {"reason": "credential_unrecognised", "message": "The token is not recognised."}
        with StubOutpost(state, runs_reply=(401, body)):
            r = _run(launcher, tmp_path, state)
        self._fails_with(r, "outpost-gateway: credential_unrecognised: The token is not recognised.")

    @pytest.mark.needs_unix_socket
    def test_403_refusal_is_named_by_its_reason_code(self, launcher, tmp_path, state):
        body = {"reason": "workspace_missing", "message": "No workspace.", "kind": "operator"}
        with StubOutpost(state, runs_reply=(403, body)):
            r = _run(launcher, tmp_path, state)
        self._fails_with(r, "outpost-gateway: workspace_missing: No workspace.")

    @pytest.mark.needs_unix_socket
    def test_token_exchange_refusal_is_named_by_its_error_code(self, launcher, tmp_path, state):
        with StubOutpost(state, client_secret="not-the-seeded-secret") as stub:
            r = _run(launcher, tmp_path, state)
            assert [q.path for q in stub.requests] == ["/broker/token"]
        self._fails_with(r, "outpost-gateway: Outpost refused the credential: invalid_client")

    @pytest.mark.needs_unix_socket
    def test_token_exchange_refusal_prints_the_reason_code_and_its_next_step(self, launcher, tmp_path, state):
        refusal = {
            "error": "invalid_client",
            "error_description": "credential_revoked: This session has ended: start a new one.",
        }
        with StubOutpost(state, token_reply=(401, refusal)):
            r = _run(launcher, tmp_path, state)
        self._fails_with(
            r,
            "outpost-gateway: Outpost refused the credential: "
            "credential_revoked: This session has ended: start a new one.",
        )

    @pytest.mark.needs_process_table
    def test_no_socket_says_outpost_is_unreachable(self, launcher, tmp_path, state):
        r = _run(launcher, tmp_path, state)
        self._fails_with(r, f"outpost-gateway: Outpost is unreachable at {gateway_socket_path(state)}; is it running?")


class TestHygiene:
    """Recognisable secret and token values are seeded; they must appear nowhere."""

    SCENARIOS = {
        "success": dict(),
        "success-json": dict(argv=("run", "list", "--json")),
        "empty": dict(runs=[]),
        "runs-401": dict(runs_reply=(401, {"reason": "credential_revoked", "message": "Revoked."})),
        "runs-403": dict(runs_reply=(403, {"reason": "scope_missing", "message": "Nope.", "kind": "x"})),
        "token-refused": dict(token_reply=(401, {"error": "invalid_client"})),
        "token-garbage": dict(token_reply=(200, "<<not json>>")),
        "runs-garbage": dict(runs_reply=(200, "<<not json>>")),
        "runs-wrong-shape": dict(runs_reply=(200, {"workspace": 7, "runs": "x"})),
        "docket-workspaces": dict(argv=("docket", "workspaces"), docket_workspaces=DOCKET_FIXTURE["answered"]),
        "docket-workspaces-refused": dict(
            argv=("docket", "workspaces"), docket_reply=(403, {"reason": "scope_missing", "message": "Nope."})
        ),
    }

    @pytest.mark.needs_unix_socket
    @pytest.mark.parametrize("name", sorted(SCENARIOS))
    def test_secret_and_token_never_appear_in_output_or_environment(self, name, launcher, tmp_path, state):
        spec = dict(self.SCENARIOS[name])
        argv = spec.pop("argv", ("run", "list"))
        spec.setdefault("runs", RUNS)
        with StubOutpost(state, **spec):
            r = _run(launcher, tmp_path, state, argv)
        for secret in (CLIENT_SECRET, TOKEN):
            assert secret not in r.proc.stdout
            assert secret not in r.proc.stderr
            assert "Traceback" not in r.proc.stderr
            if r.env_after is not None:
                assert all(secret not in v for v in r.env_after.values())
                assert all(secret not in k for k in r.env_after)
        assert "AssertionError" not in r.proc.stderr, "the command started a subprocess"

    @pytest.mark.needs_process_table
    def test_secret_never_appears_when_outpost_is_unreachable(self, launcher, tmp_path, state):
        r = _run(launcher, tmp_path, state)
        assert r.proc.returncode != 0
        for secret in (CLIENT_SECRET, TOKEN):
            assert secret not in r.proc.stdout
            assert secret not in r.proc.stderr
            assert "Traceback" not in r.proc.stderr
            assert r.env_after is not None
            assert all(secret not in v for v in r.env_after.values())
            assert all(secret not in k for k in r.env_after)
        assert "AssertionError" not in r.proc.stderr, "the command started a subprocess"

    @pytest.mark.needs_unix_socket
    def test_a_reply_of_the_wrong_shape_is_reported_as_unreadable(self, launcher, tmp_path, state):
        with StubOutpost(state, runs_reply=(200, {"workspace": 7, "runs": "x"})):
            r = _run(launcher, tmp_path, state)
        assert r.proc.returncode != 0
        assert r.proc.stderr.strip() == "outpost-gateway: Outpost answered with a reply this command cannot read"


@pytest.mark.needs_unix_socket
class TestRedirects:
    CANNOT_READ = "outpost-gateway: Outpost answered with a reply this command cannot read"

    @pytest.mark.parametrize("route", ["token", "runs"])
    def test_a_redirect_is_not_followed_off_the_first_listener(self, route, launcher, tmp_path, state):
        with socket.socket() as second:
            second.bind(("127.0.0.1", 0))
            second.listen(8)
            second.settimeout(0.5)
            kwargs = {f"{route}_redirect": f"http://127.0.0.1:{second.getsockname()[1]}/stolen"}
            with StubOutpost(state, runs=RUNS, **kwargs):
                r = _run(launcher, tmp_path, state)
            with pytest.raises(socket.timeout):
                second.accept()
        assert r.proc.returncode != 0
        assert r.proc.stdout == ""
        assert r.proc.stderr.splitlines() == [self.CANNOT_READ]
        for secret in (CLIENT_SECRET, TOKEN):
            assert secret not in r.proc.stderr


@pytest.mark.needs_unix_socket
class TestIgnoresCallerInput:
    def _decoy(self, state, key):
        write_credential(state, key, client_id="decoy-id", client_secret="decoy-secret")

    def test_session_key_environment_variables_do_not_change_the_credential_read(self, launcher, tmp_path, state):
        decoy_key = "ws-1-1"
        self._decoy(state, decoy_key)

        env = {
            name: decoy_key
            for name in (
                "OUTPOST_SESSION_KEY",
                "OUTPOST_SESSION",
                "TRAILHEAD_SESSION_KEY",
                "SESSION_KEY",
                "CAMP_SESSION_KEY",
            )
        }
        with StubOutpost(state, runs=RUNS) as stub:
            r = _run(launcher, tmp_path, state, extra_env=env)
            token_req = next(q for q in stub.requests if q.path == "/broker/token")
        assert r.proc.returncode == 0, r.proc.stderr
        import base64

        basic = base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()
        assert token_req.headers["authorization"] == "Basic " + basic

    @pytest.mark.parametrize("flag", ["--session-key", "--session", "--key"])
    def test_a_session_key_argument_is_refused_and_nothing_is_read_or_sent(self, flag, launcher, tmp_path, state):
        self._decoy(state, "ws-1-1")
        with StubOutpost(state, runs=RUNS) as stub:
            r = _run(launcher, tmp_path, state, ("run", "list", flag, "ws-1-1"))
            assert stub.requests == []
        assert r.proc.returncode != 0
        assert r.proc.stdout == ""


class TestHelpNamesTheInvocation:
    """A session has to type the shim's absolute path, so --help says where it is."""

    @pytest.mark.parametrize("name", ["state-a", "state b"])
    def test_help_shows_the_shim_path_under_the_state_dir_in_use(self, tmp_path, monkeypatch, capsys, name):
        from trailhead.gateway.command import main

        monkeypatch.setenv("TRAILHEAD_STATE_DIR", str(tmp_path / name))
        with pytest.raises(SystemExit) as stop:
            main(["--help"])
        assert stop.value.code == 0
        assert f"run it as: {tmp_path / name / 'bin' / 'outpost-gateway'} run list" in capsys.readouterr().out


# --- run start / watch / view -------------------------------------------------------------

WORKFLOW = ".github/workflows/ci.yml"
CI_YML = """name: ci
on: [push]
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: make
  test:
    runs-on: ubuntu-latest
"""
LINT_YML = """name: lint
jobs:
  lint:
    runs-on: ubuntu-latest
"""
NOT_FOUND = (404, {"reason": "run_not_found", "message": "No run with that id."})


def view(**over):
    base = {
        "id": 7, "workspace": "trailhead/ws", "workflow": WORKFLOW, "job": "build", "matrix": None,
        "state": "completed", "result": "success", "reason": None, "cancel_reason": None,
        "created_at": "2026-11-10T09:00:00Z", "started_at": "2026-11-10T09:00:01Z",
        "finished_at": "2026-11-10T09:00:09Z", "exit_code": 0,
    }
    return {**base, **over}


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def make_workspace(camp, slug, group="g"):
    ws = camp / group / "worktrees" / slug
    ws.mkdir(parents=True)
    (ws / "manifest.json").write_text("{}")
    return ws


class HarnessFolder:
    """Where the harness process the command runs under is working: the folder Outpost derives the workspace from."""

    def __init__(self, path):
        self.path = path


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    camp = tmp_path / "camp"
    monkeypatch.setenv("CAMP_STATE_DIR", str(camp))
    return make_workspace(camp, "ws-a")


@pytest.fixture
def harness_folder(workspace, monkeypatch):
    folder = HarnessFolder(workspace)
    monkeypatch.setattr(command, "harness_cwd", lambda: folder.path)
    return folder


@pytest.fixture
def repo(workspace, hermetic_git_env):
    root = workspace / "repo"
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / "sub").mkdir()
    (root / WORKFLOW).write_text(CI_YML)
    (root / ".gitignore").write_text("ignored.log\n")
    (root / "tracked.txt").write_text("v1\n")
    (root / "gone.txt").write_text("gone\n")
    (root / "script.sh").write_text("#!/bin/sh\n")
    (root / "script.sh").chmod(0o755)
    (root / "sub" / "inner.txt").write_text("inner\n")
    git(root, "init", "-q")
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "init")
    (root / "tracked.txt").write_text("v2 edited\n")
    (root / "gone.txt").unlink()
    (root / "untracked.txt").write_text("fresh\n")
    (root / "ignored.log").write_text("noise\n")
    (root / "link").symlink_to("/etc/passwd")
    (root / "nested").mkdir()
    git(root / "nested", "init", "-q")
    (root / "nested" / "f.txt").write_text("n\n")
    return root


@pytest.fixture
def scratch_home(tmp_path):
    """The operator home the command makes its private upload folder under."""
    home = tmp_path / "scratch-home"
    home.mkdir()
    return home


HARNESS = (4242, 987654)
HARNESS_KEY = "ws-4242-987654"


@pytest.fixture
def cli(tmp_path, state, scratch_home, harness_folder, monkeypatch, capsys):
    monkeypatch.setenv("OUTPOST_STATE_DIR", str(state))
    monkeypatch.setattr(command, "session_key", lambda: "ws-test-1")
    write_credential(state, "ws-test-1")

    def call(*argv, cwd=None):
        if cwd is not None:
            monkeypatch.chdir(cwd)
        capsys.readouterr()
        rc = command.main(list(argv), scratch_home=scratch_home)
        out, err = capsys.readouterr()
        return rc, out, err

    return call


@pytest.fixture
def unregistered(tmp_path, state, monkeypatch, capsys):
    """The command run in-process by a session that has no credential file yet; the harness is a fixed one."""
    monkeypatch.setenv("OUTPOST_STATE_DIR", str(state))
    monkeypatch.setattr(command, "session_key", lambda: HARNESS_KEY)
    monkeypatch.setattr(register, "harness_process", lambda: HARNESS)

    def call(*argv, authority=True):
        if authority:
            write_authority(state)
        capsys.readouterr()
        rc = command.main(list(argv))
        out, err = capsys.readouterr()
        return rc, out, err

    return call


@pytest.fixture
def header(state, monkeypatch, capsys):
    """The headersHelper entry run in-process by a registered session."""
    monkeypatch.setenv("OUTPOST_STATE_DIR", str(state))
    monkeypatch.setattr(command, "session_key", lambda: "ws-test-1")
    write_credential(state, "ws-test-1")

    def call():
        capsys.readouterr()
        rc = command.auth_header_main([])
        out, err = capsys.readouterr()
        return rc, out, err

    return call


@pytest.fixture
def header_unregistered(state, monkeypatch, capsys):
    """The headersHelper entry run in-process by a session that has no credential file yet."""
    monkeypatch.setenv("OUTPOST_STATE_DIR", str(state))
    monkeypatch.setattr(command, "session_key", lambda: HARNESS_KEY)
    monkeypatch.setattr(register, "harness_process", lambda: HARNESS)

    def call(*, authority=True):
        if authority:
            write_authority(state)
        capsys.readouterr()
        rc = command.auth_header_main([])
        out, err = capsys.readouterr()
        return rc, out, err

    return call


def start_request(stub):
    return next(q for q in stub.requests if q.method == "POST" and q.path.startswith("/gateway/runs"))


def uploaded(stub):
    return tarfile.open(fileobj=io.BytesIO(start_request(stub).raw))


class TestRunStart:
    @pytest.mark.needs_unix_socket
    def test_upload_holds_the_working_tree_and_only_it(self, cli, repo):
        with StubOutpost() as stub:
            rc, _, err = cli("run", "start", "build", cwd=repo)
            tar = uploaded(stub)
        assert rc == 0, err
        names = set(tar.getnames())
        assert tar.extractfile("tracked.txt").read() == b"v2 edited\n"
        assert "untracked.txt" in names
        assert "sub/inner.txt" in names
        assert "ignored.log" not in names
        assert "gone.txt" not in names
        assert not any(n.startswith("nested") for n in names)
        assert not any(n.startswith(".git/") for n in names)

    @pytest.mark.needs_unix_socket
    def test_a_symlink_is_sent_as_a_link_with_no_content(self, cli, repo):
        with StubOutpost() as stub:
            cli("run", "start", "build", cwd=repo)
            member = uploaded(stub).getmember("link")
        assert member.issym()
        assert member.linkname == "/etc/passwd"
        assert member.size == 0

    @pytest.mark.needs_unix_socket
    def test_the_user_exec_bit_is_kept(self, cli, repo):
        with StubOutpost() as stub:
            cli("run", "start", "build", cwd=repo)
            tar = uploaded(stub)
        assert tar.getmember("script.sh").mode & 0o100
        assert not tar.getmember("tracked.txt").mode & 0o100

    @pytest.mark.needs_unix_socket
    def test_from_a_subfolder_the_upload_is_rooted_at_the_top_level(self, cli, repo):
        with StubOutpost() as stub:
            rc, _, err = cli("run", "start", "build", cwd=repo / "sub")
            names = set(uploaded(stub).getnames())
        assert rc == 0, err
        assert {"tracked.txt", "sub/inner.txt", WORKFLOW} <= names

    @pytest.mark.needs_unix_socket
    def test_a_top_level_that_is_a_symlink_out_of_the_workspace_is_refused_before_anything_is_sent(
        self, cli, workspace, tmp_path, hermetic_git_env
    ):
        denied = tmp_path / "denied-repo"
        denied.mkdir()
        (denied / "secret.txt").write_text("secret\n")
        git(denied, "init", "-q")
        git(denied, "add", ".")
        git(denied, "commit", "-q", "-m", "init")
        (workspace / "link").symlink_to(denied)
        with StubOutpost() as stub:
            rc, out, err = cli("run", "start", "build", "--workflow", WORKFLOW, cwd=workspace / "link")
            assert stub.requests == []
        assert rc == 2
        assert out == ""
        assert err == "outpost-gateway: the working tree is not inside this session's workspace; nothing was uploaded\n"

    @pytest.mark.needs_unix_socket
    def test_a_workspace_whose_name_is_a_prefix_of_the_trees_workspace_does_not_contain_it(
        self, cli, workspace, tmp_path, hermetic_git_env
    ):
        sibling = make_workspace(tmp_path / "camp", "ws-ab")
        other = sibling / "repo"
        other.mkdir()
        git(other, "init", "-q")
        (other / "f.txt").write_text("f\n")
        git(other, "add", ".")
        git(other, "commit", "-q", "-m", "init")
        with StubOutpost() as stub:
            rc, _, err = cli("run", "start", "build", "--workflow", WORKFLOW, cwd=other)
            assert stub.requests == []
        assert rc == 2
        assert "not inside this session's workspace" in err

    @pytest.mark.needs_unix_socket
    def test_a_tree_in_the_workspace_reached_through_a_symlink_from_elsewhere_is_uploaded(
        self, cli, repo, tmp_path
    ):
        alias = tmp_path / "alias-into-workspace"
        alias.symlink_to(repo)
        with StubOutpost() as stub:
            rc, _, err = cli("run", "start", "build", cwd=alias)
            names = set(uploaded(stub).getnames())
        assert rc == 0, err
        assert "tracked.txt" in names

    @pytest.mark.needs_unix_socket
    def test_a_workspace_that_is_itself_the_repository_is_uploaded(self, cli, workspace, hermetic_git_env):
        (workspace / ".github" / "workflows").mkdir(parents=True)
        (workspace / WORKFLOW).write_text(CI_YML)
        git(workspace, "init", "-q")
        with StubOutpost() as stub:
            rc, _, err = cli("run", "start", "build", cwd=workspace)
            names = set(uploaded(stub).getnames())
        assert rc == 0, err
        assert WORKFLOW in names

    @pytest.mark.needs_unix_socket
    def test_a_harness_that_is_in_no_camp_workspace_is_told_so_and_nothing_is_sent(
        self, cli, repo, harness_folder, tmp_path
    ):
        harness_folder.path = tmp_path
        with StubOutpost() as stub:
            rc, _, err = cli("run", "start", "build", cwd=repo)
            assert stub.requests == []
        assert rc == 2
        assert err == f"outpost-gateway: {register.NO_GATEWAY_OUTSIDE_WORKSPACE}\n"

    @pytest.mark.needs_unix_socket
    def test_a_process_with_no_harness_is_told_it_is_in_the_sandbox_and_nothing_is_sent(
        self, cli, repo, harness_folder
    ):
        harness_folder.path = None
        with StubOutpost() as stub:
            rc, _, err = cli("run", "start", "build", cwd=repo)
            assert stub.requests == []
        assert rc == 2
        assert err == f"{command.SANDBOXED}\n"

    @pytest.mark.needs_unix_socket
    def test_outside_a_git_work_tree_it_is_refused_before_anything_is_sent(self, cli, tmp_path):
        bare = tmp_path / "plain"
        bare.mkdir()
        with StubOutpost() as stub:
            rc, out, err = cli("run", "start", "build", "--workflow", WORKFLOW, cwd=bare)
            assert stub.requests == []
        assert rc == 2
        assert out == ""
        assert err == "outpost-gateway: this folder is not inside a git work tree\n"

    @pytest.mark.needs_unix_socket
    def test_prints_only_the_id_and_returns_without_following_the_run(self, cli, repo):
        with StubOutpost() as stub:
            rc, out, err = cli("run", "start", "build", cwd=repo)
            paths = [q.path.split("?")[0] for q in stub.requests]
        assert rc == 0, err
        assert out == "7\n"
        assert paths == ["/broker/token", "/gateway/runs"]

    @pytest.mark.needs_unix_socket
    def test_the_request_names_the_workflow_and_job_and_carries_the_bearer_token(self, cli, repo):
        with StubOutpost(token="t-123") as stub:
            cli("run", "start", "test", cwd=repo)
            post = start_request(stub)
        assert post.path == "/gateway/runs?workflow=.github%2Fworkflows%2Fci.yml&job=test"
        assert post.headers["authorization"] == "Bearer t-123"
        assert post.headers["content-length"] == str(len(post.raw))

    @pytest.mark.needs_unix_socket
    def test_the_matrix_combination_chosen_goes_to_stderr(self, cli, repo):
        reply = (202, {"id": 9, "state": "queued", "matrix": {"os": "linux", "node": "20"}, "not_run": 0})
        with StubOutpost(start_reply=reply):
            rc, out, err = cli("run", "start", "build", cwd=repo)
        assert (rc, out) == (0, "9\n")
        assert err == "outpost-gateway: matrix combination: os=linux, node=20\n"

    @pytest.mark.needs_unix_socket
    def test_other_combinations_not_run_are_counted_on_stderr(self, cli, repo):
        reply = (202, {"id": 9, "state": "queued", "matrix": {"os": "linux"}, "not_run": 3})
        with StubOutpost(start_reply=reply):
            _, _, err = cli("run", "start", "build", cwd=repo)
        assert "3 other matrix combinations not run" in err

    @pytest.mark.needs_unix_socket
    def test_a_single_other_combination_is_still_reported(self, cli, repo):
        reply = (202, {"id": 9, "state": "queued", "matrix": {"os": "linux"}, "not_run": 1})
        with StubOutpost(start_reply=reply):
            _, _, err = cli("run", "start", "build", cwd=repo)
        assert "1 other matrix combinations not run" in err

    @pytest.mark.needs_unix_socket
    def test_no_note_without_a_matrix(self, cli, repo):
        with StubOutpost():
            _, _, err = cli("run", "start", "build", cwd=repo)
        assert err == ""

    @pytest.mark.needs_unix_socket
    def test_the_only_workflow_defining_the_job_is_the_default(self, cli, repo):
        (repo / ".github" / "workflows" / "lint.yaml").write_text(LINT_YML)
        with StubOutpost() as stub:
            cli("run", "start", "lint", cwd=repo)
            post = start_request(stub)
        assert "workflow=.github%2Fworkflows%2Flint.yaml&job=lint" in post.path

    @pytest.mark.needs_unix_socket
    def test_several_workflows_defining_the_job_are_refused(self, cli, repo):
        (repo / ".github" / "workflows" / "lint.yml").write_text(LINT_YML.replace("lint:", "build:"))
        with StubOutpost() as stub:
            rc, out, err = cli("run", "start", "build", cwd=repo)
            assert stub.requests == []
        assert rc == 2
        assert out == ""
        assert ".github/workflows/ci.yml" in err and ".github/workflows/lint.yml" in err
        assert "--workflow" in err

    @pytest.mark.needs_unix_socket
    def test_no_workflow_defining_the_job_is_refused(self, cli, repo):
        with StubOutpost() as stub:
            rc, _, err = cli("run", "start", "deploy", cwd=repo)
            assert stub.requests == []
        assert rc == 2
        assert "no workflow under .github/workflows/ defines job deploy" in err

    @pytest.mark.needs_unix_socket
    def test_an_explicit_workflow_is_sent_as_given(self, cli, repo):
        (repo / ".github" / "workflows" / "lint.yml").write_text(LINT_YML.replace("lint:", "build:"))
        with StubOutpost() as stub:
            rc, _, err = cli("run", "start", "build", "--workflow", ".github/workflows/lint.yml", cwd=repo)
            post = start_request(stub)
        assert rc == 0, err
        assert "workflow=.github%2Fworkflows%2Flint.yml" in post.path

    @pytest.mark.needs_unix_socket
    @pytest.mark.parametrize(
        "status, body",
        [
            (422, {"reason": "upload_refused", "message": "The upload holds a path outside the tree.", "rule": "path"}),
            (501, {"reason": "runs_not_configured", "message": "runs are not configured on this host"}),
            (429, {"reason": "queue_full", "message": "Too many queued runs.", "limit": 4}),
        ],
    )
    def test_outposts_refusal_is_printed_with_its_reason_and_message(self, status, body, cli, repo):
        with StubOutpost(start_reply=(status, body)):
            rc, out, err = cli("run", "start", "build", cwd=repo)
        assert rc == 2
        assert out == ""
        assert err == f"outpost-gateway: {body['reason']}: {body['message']}\n"

    @pytest.mark.needs_unix_socket
    def test_a_start_reply_without_an_integer_id_is_refused(self, cli, repo):
        with StubOutpost(start_reply=(202, {"id": "7; rm", "state": "queued"})):
            rc, out, err = cli("run", "start", "build", cwd=repo)
        assert (rc, out) == (2, "")
        assert "cannot read" in err

    def test_an_unreachable_outpost_exits_2(self, state, cli, repo):
        rc, _, err = cli("run", "start", "build", cwd=repo)
        assert rc == 2
        assert f"Outpost is unreachable at {gateway_socket_path(state)}" in err

    @pytest.mark.needs_unix_socket
    def test_a_scratch_folder_reached_through_a_symlink_is_refused_before_anything_is_sent(
        self, cli, repo, scratch_home, tmp_path
    ):
        writable = tmp_path / "session-writable"
        writable.mkdir()
        (scratch_home / ".local").symlink_to(writable)
        with StubOutpost() as stub:
            rc, out, err = cli("run", "start", "build", cwd=repo)
            assert stub.requests == []
        assert (rc, out) == (2, "")
        assert len(err.splitlines()) == 1 and "symlink" in err

    @pytest.mark.needs_unix_socket
    def test_the_session_s_git_config_does_not_shape_the_upload(self, cli, repo, tmp_path):
        excludes = tmp_path / "excludes"
        excludes.write_text("untracked.txt\n")
        git(repo, "config", "core.excludesFile", str(excludes))
        with StubOutpost() as stub:
            rc, _, err = cli("run", "start", "build", cwd=repo)
            names = set(uploaded(stub).getnames())
        assert rc == 0, err
        assert "untracked.txt" in names


class TestRunWatch:
    LOG = ["step one\n", "step two\n"]

    def _watch(self, cli, stub, *flags):
        return cli("run", "watch", "7", *flags)

    @pytest.mark.needs_unix_socket
    def test_a_completed_run_replays_its_whole_log(self, cli):
        with StubOutpost(view=view(), log_steps=self.LOG) as stub:
            rc, out, err = self._watch(cli, stub)
            follow = next(q for q in stub.requests if "/log" in q.path)
        assert (rc, out) == (0, "step one\nstep two\n")
        assert follow.path == "/gateway/runs/7/log?follow=1"
        assert follow.headers["authorization"] == f"Bearer {TOKEN}"

    @pytest.mark.needs_unix_socket
    def test_lines_are_printed_as_the_stream_delivers_them(self, cli, monkeypatch):
        first_printed = threading.Event()

        class Tap(io.StringIO):
            def write(self, text):
                if "first line" in text:
                    first_printed.set()
                return super().write(text)

        tap = Tap()
        monkeypatch.setattr(outpost_http, "IDLE_TIMEOUT_SECONDS", 3.0)
        with StubOutpost(view=view(), log_steps=["first line\n", first_printed, "second line\n"]):
            monkeypatch.setattr(sys, "stdout", tap)
            rc = command.main(["run", "watch", "7"])
        assert rc == 0
        assert tap.getvalue() == "first line\nsecond line\n"

    @pytest.mark.needs_unix_socket
    @pytest.mark.parametrize(
        "name, stub_kwargs, code, stderr_has",
        [
            ("success", dict(view=view()), 0, ""),
            ("failure", dict(view=view(result="failure", exit_code=1)), 1, ""),
            (
                "did-not-execute",
                dict(view=view(result="failure", reason="no runner for macos-14", exit_code=None)),
                3,
                "no runner for macos-14",
            ),
            ("dropped-stream", dict(view=view(state="in_progress", result=None, exit_code=None)), 2, "ended before"),
        ],
    )
    def test_exit_status_maps_the_final_view(self, name, stub_kwargs, code, stderr_has, cli):
        with StubOutpost(log_steps=self.LOG, **stub_kwargs) as stub:
            rc, _, err = self._watch(cli, stub, "--exit-status")
        assert rc == code, err
        assert stderr_has in err

    def test_exit_status_is_2_when_outpost_is_unreachable(self, cli):
        rc, _, err = cli("run", "watch", "7", "--exit-status")
        assert rc == 2
        assert "Outpost is unreachable" in err

    @pytest.mark.needs_unix_socket
    def test_without_the_flag_a_failed_run_still_exits_0_once_complete(self, cli):
        with StubOutpost(view=view(result="failure", exit_code=1), log_steps=self.LOG) as stub:
            rc, _, _ = self._watch(cli, stub)
        assert rc == 0

    @pytest.mark.needs_unix_socket
    def test_without_the_flag_a_dropped_stream_exits_2(self, cli):
        with StubOutpost(view=view(state="in_progress", result=None), log_steps=self.LOG) as stub:
            rc, _, _ = self._watch(cli, stub)
        assert rc == 2

    @pytest.mark.needs_unix_socket
    @pytest.mark.parametrize(
        "bad",
        [dict(state="finished", result=None), dict(result="passed"), dict(result=None), dict(reason=5)],
        ids=["state", "result", "completed-without-result", "reason-type"],
    )
    def test_a_view_outside_the_known_values_is_refused(self, bad, cli):
        with StubOutpost(view=view(**bad), log_steps=self.LOG) as stub:
            rc, _, err = self._watch(cli, stub, "--exit-status")
        assert rc == 2
        assert "cannot read" in err

    @pytest.mark.needs_unix_socket
    def test_an_unknown_run_prints_no_run_in_this_workspace(self, cli):
        with StubOutpost(view_reply=NOT_FOUND) as stub:
            stub.log_steps = []
            rc, out, err = cli("run", "watch", "99")
        assert (rc, out) == (2, "")
        assert err == "outpost-gateway: no run 99 in this workspace\n"

    @pytest.mark.needs_unix_socket
    @pytest.mark.parametrize("flags", [("--exit-status",), ()], ids=["with-flag", "without-flag"])
    def test_a_connection_cut_mid_chunk_is_a_dropped_stream(self, flags, cli):
        with StubOutpost(view=view(), log_steps=["one\n", Cut()], log_chunked=True) as stub:
            rc, out, err = self._watch(cli, stub, *flags)
        assert rc == 2
        assert out == "one\n"
        assert "was dropped" in err

    @pytest.mark.needs_unix_socket
    def test_a_quiet_running_job_is_followed_without_repeating_output(self, cli, monkeypatch):
        monkeypatch.setattr(outpost_http, "IDLE_TIMEOUT_SECONDS", 0.3)
        running = view(state="in_progress", result=None, exit_code=None)
        with StubOutpost(
            log_connections=[["one\n", "tw", threading.Event()], ["one\n", "two\n", "three\n"]],
            view_sequence=[running, view(result="failure", exit_code=1)],
        ) as stub:
            rc, out, err = self._watch(cli, stub, "--exit-status")
            follows = [q for q in stub.requests if q.path.endswith("/log?follow=1")]
        assert out == "one\ntwo\nthree\n"
        assert rc == 1, err
        assert len(follows) == 2

    @pytest.mark.needs_unix_socket
    def test_a_quiet_stream_whose_view_cannot_be_read_exits_2(self, cli, monkeypatch):
        monkeypatch.setattr(outpost_http, "IDLE_TIMEOUT_SECONDS", 0.3)
        refused = (500, {"reason": "boom", "message": "no"})
        with StubOutpost(view_reply=refused, log_steps=["one\n", threading.Event()]) as stub:
            rc, out, _ = self._watch(cli, stub, "--exit-status")
        assert (rc, out) == (2, "one\n")

    @pytest.mark.needs_unix_socket
    def test_a_quiet_stream_of_a_completed_run_is_not_reopened(self, cli, monkeypatch):
        monkeypatch.setattr(outpost_http, "IDLE_TIMEOUT_SECONDS", 0.3)
        with StubOutpost(
            view=view(result="failure", exit_code=1), log_connections=[["one\n", threading.Event()], ["one\n"]]
        ) as stub:
            rc, out, _ = self._watch(cli, stub, "--exit-status")
            follows = [q for q in stub.requests if "/log" in q.path]
        assert (rc, out) == (1, "one\n")
        assert len(follows) == 1

    @pytest.mark.needs_unix_socket
    def test_a_non_numeric_id_is_a_usage_error(self, cli):
        with StubOutpost(), pytest.raises(SystemExit) as stop:
            cli("run", "watch", "abc")
        assert stop.value.code == 2


@pytest.mark.needs_unix_socket
class TestRunView:
    def test_a_cancelled_run_is_shown(self, cli):
        with StubOutpost(view=view(result="cancelled", exit_code=None)):
            rc, out, _ = cli("run", "view", "7")
        assert rc == 0
        assert "result:   cancelled" in out.splitlines()

    def test_a_run_cancelled_because_its_session_ended_says_so(self, cli):
        v = view(result="cancelled", exit_code=None, cancel_reason="session_ended")
        with StubOutpost(view=v):
            rc, out, _ = cli("run", "view", "7")
        assert rc == 0
        assert "result:   cancelled: the session that started it ended" in out.splitlines()

    def test_a_cancel_reason_it_does_not_know_leaves_the_result_as_plain_cancelled(self, cli):
        v = view(result="cancelled", exit_code=None, cancel_reason="something_new")
        with StubOutpost(view=v):
            _, out, _ = cli("run", "view", "7")
        assert "result:   cancelled" in out.splitlines()

    def test_a_cancel_reason_that_is_not_text_is_refused(self, cli):
        with StubOutpost(view=view(result="cancelled", exit_code=None, cancel_reason=5)):
            rc, out, err = cli("run", "view", "7")
        assert (rc, out) == (2, "")
        assert "cannot read" in err

    def test_prints_state_result_reason_job_workflow_and_matrix(self, cli):
        v = view(result="failure", reason="no runner", matrix={"os": "linux", "node": "20"}, job="test")
        with StubOutpost(view=v):
            rc, out, _ = cli("run", "view", "7")
        assert rc == 0
        assert out.splitlines() == [
            "id:       7",
            "state:    completed",
            "result:   failure",
            "reason:   no runner",
            "job:      test",
            f"workflow: {WORKFLOW}",
            "matrix:   os=linux, node=20",
        ]

    def test_empty_fields_print_a_dash(self, cli):
        with StubOutpost(view=view(state="queued", result=None)):
            _, out, _ = cli("run", "view", "7")
        assert "result:   -" in out and "reason:   -" in out and "matrix:   -" in out

    def test_an_unknown_run_prints_no_run_in_this_workspace(self, cli):
        with StubOutpost(view_reply=NOT_FOUND):
            rc, out, err = cli("run", "view", "99")
        assert (rc, out) == (2, "")
        assert err == "outpost-gateway: no run 99 in this workspace\n"

    def test_a_refusal_is_printed_with_its_reason_and_message(self, cli):
        reply = (403, {"reason": "scope_missing", "message": "No scope."})
        with StubOutpost(view_reply=reply):
            rc, _, err = cli("run", "view", "7")
        assert (rc, err) == (2, "outpost-gateway: scope_missing: No scope.\n")

    def test_a_state_outside_the_known_values_is_refused(self, cli):
        with StubOutpost(view=view(state="finished", result=None)):
            rc, out, err = cli("run", "view", "7")
        assert (rc, out) == (2, "")
        assert "cannot read" in err


@pytest.mark.needs_unix_socket
class TestRunWatchCancelled:
    CANCELLED = "outpost-gateway: run 7 was cancelled\n"

    def _watch(self, cli, stub, *flags):
        return cli("run", "watch", "7", *flags)

    def test_exit_status_exits_1_and_says_the_run_was_cancelled(self, cli):
        with StubOutpost(view=view(result="cancelled", exit_code=None), log_steps=["one\n"]) as stub:
            rc, out, err = self._watch(cli, stub, "--exit-status")
        assert (rc, out, err) == (1, "one\n", self.CANCELLED)

    def test_without_the_flag_it_says_so_and_exits_0(self, cli):
        with StubOutpost(view=view(result="cancelled", exit_code=None), log_steps=["one\n"]) as stub:
            rc, out, err = self._watch(cli, stub)
        assert (rc, out, err) == (0, "one\n", self.CANCELLED)

    def test_a_run_cancelled_because_its_session_ended_says_so_and_still_exits_1(self, cli):
        v = view(result="cancelled", exit_code=None, cancel_reason="session_ended")
        with StubOutpost(view=v, log_steps=["one\n"]) as stub:
            rc, out, err = self._watch(cli, stub, "--exit-status")
        assert (rc, out, err) == (
            1,
            "one\n",
            "outpost-gateway: run 7 was cancelled: the session that started it ended\n",
        )

    def test_a_session_ended_reason_on_a_run_that_was_not_cancelled_is_not_shown(self, cli):
        with StubOutpost(view=view(result="success", cancel_reason="session_ended"), log_steps=[]) as stub:
            _, _, err = self._watch(cli, stub)
        assert "session that started it ended" not in err

    @pytest.mark.parametrize("result", ["success", "failure"])
    def test_no_cancelled_line_for_a_run_that_was_not_cancelled(self, result, cli):
        with StubOutpost(view=view(result=result), log_steps=[]) as stub:
            _, _, err = self._watch(cli, stub)
        assert "cancelled" not in err

    def test_help_names_the_exit_code_a_cancelled_run_gets(self, cli, capsys):
        with StubOutpost(view=view(result="cancelled"), log_steps=[]) as stub:
            rc, _, _ = self._watch(cli, stub, "--exit-status")
        with pytest.raises(SystemExit):
            command.main(["--help"])
        watch_line = next(ln for ln in capsys.readouterr().out.splitlines() if "run watch" in ln)
        named = re.search(r"(\d) failed or cancelled", watch_line)
        assert named and int(named.group(1)) == rc


@pytest.mark.needs_unix_socket
class TestRunViewLog:
    def _log(self, cli, stub):
        return cli("run", "view", "7", "--log")

    def test_prints_exactly_the_bytes_the_log_route_returned_without_following(self, cli):
        log = "caf\u00e9 one\n\ttwo, no trailing newline"
        with StubOutpost(view=view(), log_steps=[log]) as stub:
            rc, out, err = self._log(cli, stub)
            asked = [q for q in stub.requests if "/log" in q.path]
        assert (rc, out, err) == (0, log, "")
        assert [q.path for q in asked] == ["/gateway/runs/7/log"]
        assert asked[0].headers["authorization"] == f"Bearer {TOKEN}"

    def test_a_running_run_s_log_so_far_is_printed_and_it_exits(self, cli):
        running = view(state="in_progress", result=None, exit_code=None)
        with StubOutpost(view=running, log_steps=["so far\n"]) as stub:
            rc, out, _ = self._log(cli, stub)
        assert (rc, out) == (0, "so far\n")

    def test_a_queued_run_has_no_log_yet_and_no_log_is_requested(self, cli):
        with StubOutpost(view=view(state="queued", result=None, exit_code=None), log_steps=["x\n"]) as stub:
            rc, out, err = self._log(cli, stub)
            asked = [q for q in stub.requests if "/log" in q.path]
        assert (rc, out) == (0, "")
        assert err == "outpost-gateway: run 7 has not started, so it has no log yet\n"
        assert asked == []

    def test_a_log_that_is_not_a_regular_file_is_a_refusal(self, cli):
        reply = (500, {"reason": "log_not_a_regular_file",
                       "message": "The run's log is not a regular file, so Outpost will not read it."})
        with StubOutpost(view=view(), log_reply=reply) as stub:
            rc, out, err = self._log(cli, stub)
        assert (rc, out) == (2, "")
        assert err == (
            "outpost-gateway: log_not_a_regular_file: The run's log is not a regular file, "
            "so Outpost will not read it.\n"
        )

    def test_a_connection_cut_mid_chunk_is_a_dropped_log(self, cli):
        with StubOutpost(view=view(), log_steps=["one\n", Cut()], log_chunked=True) as stub:
            rc, _, err = self._log(cli, stub)
        assert rc == 2
        assert "was dropped" in err

    def test_an_unknown_run_prints_no_run_in_this_workspace(self, cli):
        with StubOutpost(view_reply=NOT_FOUND) as stub:
            rc, out, err = self._log(cli, stub)
        assert (rc, out) == (2, "")
        assert err == "outpost-gateway: no run 7 in this workspace\n"

    def test_a_run_cancelled_before_it_started_says_so_instead_of_printing_nothing(self, cli):
        run = view(result="cancelled", exit_code=None, started_at=None)
        with StubOutpost(view=run, log_steps=[]) as stub:
            rc, out, err = self._log(cli, stub)
        assert (rc, out) == (0, "")
        assert err == "outpost-gateway: run 7 never started, so it has no log\n"

    def test_a_run_cancelled_while_running_still_prints_its_log(self, cli):
        with StubOutpost(view=view(result="cancelled", exit_code=None), log_steps=["so far\n"]) as stub:
            rc, out, err = self._log(cli, stub)
        assert (rc, out, err) == (0, "so far\n", "")

    def test_without_the_flag_view_still_prints_the_fields_and_asks_for_no_log(self, cli):
        with StubOutpost(view=view(), log_steps=["x\n"]) as stub:
            rc, out, _ = cli("run", "view", "7")
            asked = [q for q in stub.requests if "/log" in q.path]
        assert rc == 0 and out.startswith("id:       7\n")
        assert asked == []


class TestRunCancel:
    def _cancel(self, cli, stub):
        return cli("run", "cancel", "7")

    @pytest.mark.needs_unix_socket
    def test_a_queued_run_completes_cancelled_at_once(self, cli):
        with StubOutpost() as stub:
            rc, out, err = self._cancel(cli, stub)
            sent = next(q for q in stub.requests if q.path.endswith("/cancel"))
        assert rc == 0, err
        assert (sent.method, sent.path) == ("POST", "/gateway/runs/7/cancel")
        assert sent.headers["authorization"] == f"Bearer {TOKEN}"
        assert out.splitlines() == [
            "id:       7",
            "state:    completed",
            "result:   cancelled",
            "cancel requested; run 7 will complete as cancelled",
        ]

    @pytest.mark.needs_unix_socket
    def test_a_cancel_the_route_answers_late_is_still_a_success(self, cli):
        with StubOutpost(cancel_delay=3.5) as stub:
            rc, out, err = self._cancel(cli, stub)
        assert rc == 0, err
        assert "cancel requested; run 7 will complete as cancelled" in out

    @pytest.mark.needs_unix_socket
    def test_a_running_run_is_still_in_progress_with_no_result_yet(self, cli):
        with StubOutpost(cancel_reply=(202, {"id": 7, "state": "in_progress", "result": None})) as stub:
            rc, out, _ = self._cancel(cli, stub)
        assert rc == 0
        assert out.splitlines()[1:3] == ["state:    in_progress", "result:   -"]
        assert "will complete as cancelled" in out

    @pytest.mark.needs_unix_socket
    @pytest.mark.parametrize(
        "reply, shown",
        [
            (
                (409, {"reason": "run_completed", "result": "success",
                       "message": "Run 7 has already completed with the result success, so it cannot be cancelled."}),
                "run_completed: Run 7 has already completed with the result success, so it cannot be cancelled.",
            ),
            (
                (409, {"reason": "run_completed", "result": "cancelled",
                       "message": "Run 7 has already completed with the result cancelled, so it cannot be cancelled."}),
                "run_completed: Run 7 has already completed with the result cancelled, so it cannot be cancelled.",
            ),
            (
                (409, {"reason": "run_not_active",
                       "message": "Run 7 is not being run by this Outpost, so it cannot be cancelled."}),
                "run_not_active: Run 7 is not being run by this Outpost, so it cannot be cancelled.",
            ),
            (NOT_FOUND, "run_not_found: No run with that id."),
            ((501, {"reason": "runs_not_configured", "message": "runs are not configured on this host"}),
             "runs_not_configured: runs are not configured on this host"),
            ((401, {"reason": "credential_unrecognised", "message": "The bearer token is not recognised."}),
             "credential_unrecognised: The bearer token is not recognised."),
            ((403, {"reason": "scope_missing", "message": "No scope."}), "scope_missing: No scope."),
        ],
        ids=["completed-success", "completed-cancelled", "not-active", "not-found", "not-configured", "401", "403"],
    )
    def test_a_refusal_prints_outposts_reason_and_message_and_exits_2(self, reply, shown, cli):
        with StubOutpost(cancel_reply=reply) as stub:
            rc, out, err = self._cancel(cli, stub)
        assert (rc, out) == (2, "")
        assert err == f"outpost-gateway: {shown}\n"

    @pytest.mark.needs_unix_socket
    @pytest.mark.parametrize(
        "body",
        [
            {"id": 7, "state": "completed", "result": "aborted"},
            {"id": 7, "state": "paused", "result": None},
            {"id": 7, "state": "completed", "result": None},
            {"id": 7, "state": "in_progress", "result": "cancelled"},
        ],
        ids=["unknown-result", "unknown-state", "completed-without-result", "result-before-completion"],
    )
    def test_a_202_outside_the_known_values_is_refused_as_unreadable(self, body, cli):
        with StubOutpost(cancel_reply=(202, body)) as stub:
            rc, out, err = self._cancel(cli, stub)
        assert (rc, out) == (2, "")
        assert "cannot read" in err

    def test_an_unreachable_outpost_exits_2(self, cli):
        rc, _, err = cli("run", "cancel", "7")
        assert rc == 2
        assert "Outpost is unreachable" in err

    @pytest.mark.needs_unix_socket
    def test_a_non_numeric_id_is_a_usage_error(self, cli):
        with StubOutpost(), pytest.raises(SystemExit) as stop:
            cli("run", "cancel", "abc")
        assert stop.value.code == 2


@pytest.mark.needs_unix_socket
class TestRunListRefusals:
    def test_a_state_outside_the_known_values_is_refused_not_listed(self, cli):
        bad = [{**RUNS[1], "state": "finished"}]
        with StubOutpost(runs=bad):
            rc, out, err = cli("run", "list")
        assert (rc, out) == (2, "")
        assert "cannot read" in err

    def test_a_cancelled_run_is_listed_with_the_others(self, cli):
        runs = [*RUNS, {**RUNS[1], "id": 3, "job": "docs", "state": "completed", "result": "cancelled"}]
        with StubOutpost(runs=runs):
            rc, out, err = cli("run", "list")
        assert rc == 0, err
        rows = [ln.split() for ln in out.splitlines()[1:]]
        assert [r[0] for r in rows] == ["1", "2", "3"]
        assert rows[2][:4] == ["3", "docs", "completed", "cancelled"]

    def test_a_result_outside_the_known_values_is_refused_not_listed(self, cli):
        bad = [{**RUNS[0], "result": "aborted"}]
        with StubOutpost(runs=bad):
            rc, out, err = cli("run", "list")
        assert (rc, out) == (2, "")
        assert "cannot read" in err

    def test_every_refusal_reason_is_printed_and_exits_2(self, cli):
        reply = (501, {"reason": "runs_not_configured", "message": "runs are not configured on this host"})
        with StubOutpost(runs_reply=reply):
            rc, _, err = cli("run", "list")
        assert (rc, err) == (2, "outpost-gateway: runs_not_configured: runs are not configured on this host\n")


@pytest.mark.needs_unix_socket
class TestHygieneAcrossVerbs:
    @pytest.mark.parametrize(
        "argv, stub_kwargs",
        [
            (("run", "start", "build"), dict()),
            (("run", "start", "build"), dict(start_reply=(422, {"reason": "upload_refused", "message": "no"}))),
            (("run", "watch", "7", "--exit-status"), dict(view=view(), log_steps=["x\n"])),
            (("run", "watch", "7", "--exit-status"), dict(view=view(result="failure", reason="r"), log_steps=[])),
            (("run", "view", "7"), dict(view=view())),
            (("run", "view", "7"), dict(view_reply=(401, {"reason": "credential_revoked", "message": "Revoked."}))),
            (("run", "list"), dict(runs=RUNS)),
            (("run", "cancel", "7"), dict()),
            (("run", "cancel", "7"), dict(cancel_reply=(401, {"reason": "credential_revoked", "message": "Revoked."}))),
            (("run", "watch", "7", "--exit-status"), dict(view=view(result="cancelled"), log_steps=["x\n"])),
            (("run", "view", "7", "--log"), dict(view=view(), log_steps=["x\n"])),
            (("run", "view", "7", "--log"), dict(view=view(state="queued", result=None))),
            (
                ("run", "view", "7", "--log"),
                dict(view=view(), log_reply=(500, {"reason": "log_not_a_regular_file", "message": "no"})),
            ),
        ],
    )
    def test_secret_and_token_appear_in_no_output_or_environment(self, argv, stub_kwargs, cli, repo):
        with StubOutpost(**stub_kwargs):
            _, out, err = cli(*argv, cwd=repo)
        for secret in (CLIENT_SECRET, TOKEN):
            assert secret not in out and secret not in err
            assert all(secret not in k and secret not in v for k, v in os.environ.items())

    def test_the_exit_code_reaches_the_process_through_the_real_entry_point(self, launcher, tmp_path, state):
        with StubOutpost(state, view=view(result="failure", exit_code=1), log_steps=["boom\n"]):
            r = _run(launcher, tmp_path, state, ("run", "watch", "7", "--exit-status"))
        assert r.proc.returncode == 1
        assert r.proc.stdout == "boom\n"


class TestRegistersOnDemand:
    LIST = ("run", "list")

    @pytest.mark.needs_unix_socket
    def test_a_session_with_no_credential_registers_itself_then_makes_the_call(self, unregistered, state):
        with StubOutpost(state, runs=RUNS, on_register=lambda key: write_credential(state, key)) as stub:
            rc, out, err = unregistered(*self.LIST)
            sent = [q for q in stub.requests if q.path == "/gateway/sessions"]
            paths = [q.path for q in stub.requests]
        assert rc == 0, err
        assert out.splitlines()[0].split() == ["ID", "JOB", "STATE", "RESULT", "REASON", "CREATED"]
        assert paths == ["/gateway/sessions", "/broker/token", "/gateway/runs"]
        (registered,) = sent
        assert json.loads(registered.body) == {"pid": HARNESS[0], "start_time": HARNESS[1]}
        assert registered.headers["authorization"] == "Bearer registration-authority-SEEDED-7d4e"

    @pytest.mark.needs_unix_socket
    def test_a_malformed_credential_file_is_registered_over(self, unregistered, state):
        def rewrite(key):
            write_credential(state, key)

        write_credential(state, HARNESS_KEY).write_text("{not json")
        with StubOutpost(state, runs=RUNS, on_register=rewrite):
            rc, out, err = unregistered(*self.LIST)
        assert rc == 0, err

    @pytest.mark.needs_unix_socket
    def test_a_session_that_already_has_a_credential_does_not_register_again(self, unregistered, state):
        write_credential(state, HARNESS_KEY)
        with StubOutpost(state, runs=RUNS) as stub:
            rc, _, err = unregistered(*self.LIST)
            paths = [q.path for q in stub.requests]
        assert rc == 0, err
        assert paths == ["/broker/token", "/gateway/runs"]

    @pytest.mark.needs_unix_socket
    @pytest.mark.parametrize(
        "status, reason",
        [
            (401, "registration_authority_required"),
            (400, "invalid_request"),
            (409, "process_mismatch"),
            (403, "host_not_allowed"),
            (500, "internal"),
        ],
    )
    def test_a_refused_registration_says_the_session_is_not_registered_with_outposts_reason_and_next_step(
        self, status, reason, unregistered
    ):
        message = f"Outpost's next step for {reason}."
        with StubOutpost(register_reply=(status, {"reason": reason, "message": message})) as stub:
            rc, out, err = unregistered(*self.LIST)
            paths = [q.path for q in stub.requests]
        assert (rc, out) == (2, "")
        assert err == f"outpost-gateway: this session is not registered: {reason}: {message}\n"
        assert paths == ["/gateway/sessions"]

    @pytest.mark.needs_unix_socket
    def test_a_reason_and_next_step_carrying_control_characters_are_printed_cleaned(self, unregistered):
        body = {"reason": "process_mismatch", "message": "Try\x1b[2J again\x07\x9b."}
        with StubOutpost(register_reply=(409, body)):
            rc, _, err = unregistered(*self.LIST)
        assert rc == 2
        assert err == "outpost-gateway: this session is not registered: process_mismatch: Try[2J again.\n"

    @pytest.mark.needs_unix_socket
    def test_a_reason_the_command_does_not_know_is_not_echoed(self, unregistered):
        with StubOutpost(register_reply=(409, {"reason": "who\x1b[31mknows", "message": "m"})):
            rc, _, err = unregistered(*self.LIST)
        assert rc == 2
        assert err.startswith("outpost-gateway: this session is not registered: unexpected_reply")
        assert "who" not in err

    @pytest.mark.needs_unix_socket
    def test_a_missing_registration_authority_says_the_session_is_not_registered_and_sends_nothing(self, unregistered):
        with StubOutpost() as stub:
            rc, _, err = unregistered(*self.LIST, authority=False)
            assert stub.requests == []
        assert rc == 2
        assert err.startswith("outpost-gateway: this session is not registered: authority_missing: ")
        assert len(err.splitlines()) == 1

    @pytest.mark.needs_unix_socket
    def test_a_session_outside_any_camp_workspace_is_told_such_sessions_have_no_gateway(self, unregistered):
        refusal = {"reason": "not_in_workspace", "message": "The process was not started in a camp workspace."}
        with StubOutpost(register_reply=(422, refusal)):
            rc, out, err = unregistered(*self.LIST)
        assert (rc, out) == (2, "")
        assert err == (
            "outpost-gateway: this session is not in a camp workspace; "
            "sessions outside any camp workspace have no gateway\n"
        )

    def test_no_credential_and_nothing_listening_says_outpost_is_unreachable(self, state, unregistered):
        rc, out, err = unregistered(*self.LIST)
        assert (rc, out) == (2, "")
        assert err == f"outpost-gateway: Outpost is unreachable at {gateway_socket_path(state)}; is it running?\n"

    @pytest.mark.needs_unix_socket
    def test_registering_but_getting_no_credential_file_is_reported(self, unregistered):
        with StubOutpost():
            rc, _, err = unregistered(*self.LIST)
        assert rc == 2
        assert err == "outpost-gateway: this session registered but Outpost left it no gateway credential\n"


@pytest.mark.needs_unix_socket
class TestDocketWorkspaces:
    ARGV = ("docket", "workspaces")

    @pytest.mark.parametrize("shape", sorted(DOCKET_FIXTURE))
    def test_prints_the_body_outpost_answered_with_as_json(self, shape, cli):
        with StubOutpost(docket_workspaces=DOCKET_FIXTURE[shape]):
            rc, out, err = cli(*self.ARGV)
        assert (rc, err) == (0, "")
        assert json.loads(out) == DOCKET_FIXTURE[shape]

    def test_asks_the_docket_route_with_the_bearer_token_the_stub_issued(self, cli):
        with StubOutpost(token="a-different-token") as stub:
            cli(*self.ARGV)
            asked = [q for q in stub.requests if q.path == "/gateway/docket/workspaces"]
        assert [(q.method, q.headers["authorization"]) for q in asked] == [("GET", "Bearer a-different-token")]

    def test_a_refusal_is_named_by_its_reason_code(self, cli):
        with StubOutpost(docket_reply=(403, {"reason": "scope_missing", "message": "Nope."})):
            rc, out, err = cli(*self.ARGV)
        assert (rc, out) == (2, "")
        assert err == "outpost-gateway: scope_missing: Nope.\n"

    @pytest.mark.parametrize("reply", ["<<not json>>", "[1, 2]", {"rows": []}, {"available": "yes"}])
    def test_a_reply_of_the_wrong_shape_is_reported_as_unreadable(self, reply, cli):
        with StubOutpost(docket_reply=(200, reply)):
            rc, out, err = cli(*self.ARGV)
        assert (rc, out) == (2, "")
        assert err == f"outpost-gateway: {command.CANNOT_READ}\n"

    def test_an_outpost_that_takes_the_token_and_never_answers_the_route_is_unreachable_within_the_budget(
        self, state, cli
    ):
        import time

        with StubOutpost(docket_delay=60):
            started = time.monotonic()
            rc, out, err = cli(*self.ARGV)
            elapsed = time.monotonic() - started
        assert (rc, out) == (2, "")
        assert err == f"outpost-gateway: Outpost is unreachable at {gateway_socket_path(state)}; is it running?\n"
        assert elapsed < 5.0

    def test_an_outpost_that_accepts_and_never_answers_is_unreachable_within_the_budget(self, state, cli):
        import time

        with silent_socket(state):
            started = time.monotonic()
            rc, out, err = cli(*self.ARGV)
            elapsed = time.monotonic() - started
        assert (rc, out) == (2, "")
        assert err == f"outpost-gateway: Outpost is unreachable at {gateway_socket_path(state)}; is it running?\n"
        assert elapsed < 5.0


@pytest.mark.needs_unix_socket
def test_a_caller_that_hangs_up_before_a_held_answer_leaves_nothing_on_stderr(state, capfd):
    import time

    with StubOutpost(state=state, docket_delay=60) as stub:
        with socket.socket(socket.AF_UNIX) as client:
            client.connect(str(stub.socket_path))
            client.sendall(
                b"GET /gateway/docket/workspaces HTTP/1.1\r\nHost: outpost\r\n"
                + f"Authorization: Bearer {stub.token}\r\n\r\n".encode()
            )
            time.sleep(0.2)
    deadline = time.monotonic() + 5
    while any(t.name.startswith("Thread-") and "process_request" in t.name for t in threading.enumerate()):
        if time.monotonic() > deadline:
            break
        time.sleep(0.05)
    time.sleep(0.3)
    assert capfd.readouterr().err == ""


@pytest.mark.needs_unix_socket
class TestWorkspaceNew:
    ARGV = ("workspace", "new", "--group", "grp-a", "--slug", "fresh")
    REFUSALS = (
        "invalid_request",
        "outside_reach",
        "account_unknown",
        "workspace_exists",
        "workspace_cap_reached",
        "setup_not_confined",
        "timeline_unwritable",
        "account_has_no_hub",
    )
    SETUP_FAILURES = ("camp_new_failed", "camp_new_timed_out", "camp_status_unknown")

    @pytest.mark.parametrize("shape", ["created", "existing"])
    def test_prints_the_path_outpost_answered_with_and_exits_zero(self, shape, cli):
        answer = WORKSPACE_FIXTURE[shape]
        with StubOutpost(workspace_reply=(answer["status"], answer["body"])):
            rc, out, err = cli(*self.ARGV)
        assert (rc, err) == (0, "")
        assert json.loads(out) == answer["body"]

    def test_posts_the_group_and_slug_with_the_bearer_token_the_stub_issued(self, cli):
        answer = WORKSPACE_FIXTURE["created"]
        with StubOutpost(token="a-different-token", workspace_reply=(answer["status"], answer["body"])) as stub:
            cli(*self.ARGV)
            asked = [q for q in stub.requests if q.path == WORKSPACE_FIXTURE["request"]["path"]]
        assert [(q.method, q.headers["authorization"], json.loads(q.body)) for q in asked] == [
            (WORKSPACE_FIXTURE["request"]["method"], "Bearer a-different-token", WORKSPACE_FIXTURE["request"]["body"])
        ]

    @pytest.mark.parametrize("shape", REFUSALS)
    def test_a_refusal_prints_its_reason_and_message_and_exits_nonzero(self, shape, cli):
        answer = WORKSPACE_FIXTURE[shape]
        with StubOutpost(workspace_reply=(answer["status"], answer["body"])):
            rc, out, err = cli(*self.ARGV)
        assert (rc, out) == (2, "")
        assert err == f"outpost-gateway: {answer['body']['reason']}: {answer['body']['message']}\n"

    @pytest.mark.parametrize("shape", SETUP_FAILURES)
    def test_a_setup_failure_names_where_the_workspace_folder_is_when_it_exists(self, shape, cli):
        answer = WORKSPACE_FIXTURE[shape]
        body = answer["body"]
        with StubOutpost(workspace_reply=(answer["status"], body)):
            rc, out, err = cli(*self.ARGV)
        assert (rc, out) == (2, "")
        assert err.startswith(f"outpost-gateway: {body['reason']}: {body['message']}")
        assert (f"path: {body['path']}" in err) == body["workspace_exists"]

    def test_an_outpost_without_the_route_is_too_old_and_the_operator_is_given_camp_new(self, cli):
        with StubOutpost():
            rc, out, err = cli(*self.ARGV)
        assert (rc, out) == (2, "")
        assert err == (
            "outpost-gateway: this Outpost is too old to create workspaces; update it, "
            "or run `! camp new fresh --group grp-a`\n"
        )

    @pytest.mark.parametrize(
        ("group", "slug", "complaint"),
        [
            ("grp-a", "Fresh", "slug must be"),
            ("grp-a", "-fresh", "slug must be"),
            ("grp-a", "fresh-", "slug must be"),
            ("grp-a", "a" * 64, "slug must be"),
            ("grp-a", "fre sh", "slug must be"),
            ("grp-a", "fresh\n", "slug must be"),
            ("Grp", "fresh", "group must be"),
            ("-grp", "fresh", "group must be"),
            ("grp-", "fresh", "group must be"),
            ("a" * 65, "fresh", "group must be"),
            ("grp/../x", "fresh", "group must be"),
        ],
    )
    def test_a_slug_or_group_outside_outposts_rules_is_refused_before_any_request(self, group, slug, complaint, cli):
        with StubOutpost(workspace_reply=(200, WORKSPACE_FIXTURE["created"]["body"])) as stub:
            rc, out, err = cli("workspace", "new", f"--group={group}", f"--slug={slug}")
            assert stub.requests == []
        assert (rc, out) == (2, "")
        assert err.startswith(f"outpost-gateway: {complaint}")
        assert len(err.splitlines()) == 1

    @pytest.mark.parametrize("group, slug", [("a", "b"), ("a" * 64, "z" * 63), ("g1-x", "0-9")])
    def test_the_longest_and_shortest_names_outpost_accepts_are_sent(self, group, slug, cli):
        with StubOutpost(workspace_reply=(200, WORKSPACE_FIXTURE["created"]["body"])) as stub:
            rc, _, err = cli("workspace", "new", "--group", group, "--slug", slug)
            sent = [json.loads(q.body) for q in stub.requests if q.path == "/gateway/workspaces"]
        assert (rc, err) == (0, "")
        assert sent == [{"group": group, "slug": slug}]

    def test_a_session_with_no_gateway_credential_is_told_the_command_runs_only_inside_a_workspace(self, unregistered):
        refusal = {"reason": "not_in_workspace", "message": "The process was not started in a camp workspace."}
        created = WORKSPACE_FIXTURE["created"]["body"]
        with StubOutpost(register_reply=(422, refusal), workspace_reply=(200, created)) as stub:
            rc, out, err = unregistered(*self.ARGV)
            assert [q for q in stub.requests if q.path == "/gateway/workspaces"] == []
        assert (rc, out) == (2, "")
        assert err == "outpost-gateway: workspace new runs only inside a camp workspace; this session is not in one\n"

    @pytest.mark.parametrize(
        "reply",
        ["<<not json>>", "[1, 2]", {"created": True}, {"path": "", "created": True}, {"path": "/x", "created": "yes"}],
    )
    def test_a_reply_of_the_wrong_shape_is_reported_as_unreadable(self, reply, cli):
        with StubOutpost(workspace_reply=(200, reply)):
            rc, out, err = cli(*self.ARGV)
        assert (rc, out) == (2, "")
        assert err == f"outpost-gateway: {command.CANNOT_READ}\n"

    def test_waits_for_setup_longer_than_outposts_own_create_timeout(self, cli, monkeypatch):
        seen = []
        real = command.outpost_http.request

        def spy(method, path, **kwargs):
            seen.append((path, kwargs.get("timeout")))
            return real(method, path, **kwargs)

        monkeypatch.setattr(command.outpost_http, "request", spy)
        answer = WORKSPACE_FIXTURE["created"]
        with StubOutpost(workspace_reply=(answer["status"], answer["body"])):
            cli(*self.ARGV)
        (timeout,) = [t for p, t in seen if p == "/gateway/workspaces"]
        assert timeout > 480

    def test_an_outpost_that_does_not_answer_in_time_is_reported_with_where_to_look(self, cli, monkeypatch):
        monkeypatch.setattr(command, "WORKSPACE_NEW_TIMEOUT_SECONDS", 0.5)
        with StubOutpost(workspace_reply=(200, WORKSPACE_FIXTURE["created"]["body"]), workspace_delay=30):
            rc, out, err = cli(*self.ARGV)
        assert (rc, out) == (2, "")
        assert err == (
            "outpost-gateway: Outpost did not answer in time; the workspace may still be being created, "
            "so check with `docket` before running `! camp new fresh --group grp-a`\n"
        )


@pytest.mark.needs_unix_socket
class TestReachingOutpost:
    def test_an_outpost_that_accepts_and_never_answers_is_unreachable_in_under_five_seconds(self, state, cli):
        import time

        with silent_socket(state):
            started = time.monotonic()
            rc, out, err = cli("run", "list")
            elapsed = time.monotonic() - started
        assert (rc, out) == (2, "")
        assert err == f"outpost-gateway: Outpost is unreachable at {gateway_socket_path(state)}; is it running?\n"
        assert elapsed < 5.0

    def test_the_budget_is_one_for_registering_and_exchanging_together_not_one_per_call(
        self, unregistered, state, monkeypatch
    ):
        monkeypatch.setattr(outpost_http, "REACH_BUDGET_SECONDS", 1.2)
        with StubOutpost(
            runs=RUNS, register_delay=0.7, token_delay=0.7, on_register=lambda key: write_credential(state, key)
        ):
            rc, out, err = unregistered("run", "list")
        assert (rc, out) == (2, "")
        assert "Outpost is unreachable" in err

    def test_calls_after_outpost_has_answered_are_not_cut_off_by_what_is_left_of_the_budget(self, cli, monkeypatch):
        monkeypatch.setattr(outpost_http, "REACH_BUDGET_SECONDS", 0.5)
        monkeypatch.setattr(outpost_http, "IDLE_TIMEOUT_SECONDS", 0.8)
        with StubOutpost(
            view=view(result="failure", exit_code=1), log_connections=[["one\n", threading.Event()]]
        ):
            rc, out, err = cli("run", "watch", "7", "--exit-status")
        assert (rc, out) == (1, "one\n"), err


class TestSocketFailures:
    """Each way of not reaching Outpost's gateway socket has its own message, naming the socket."""

    def test_a_tcp_listener_on_the_cockpit_port_with_no_socket_is_sent_nothing_and_outpost_is_not_running(
        self, state, cli
    ):
        with tcp_squatter() as squatter:
            rc, out, err = cli("run", "list")
            with pytest.raises(socket.timeout):
                squatter.accept()
        assert (rc, out) == (2, "")
        assert err == f"outpost-gateway: Outpost is unreachable at {gateway_socket_path(state)}; is it running?\n"

    @pytest.mark.needs_unix_socket
    def test_a_socket_that_refuses_connections_says_outpost_is_not_running(self, state, cli):
        stale_socket(state)
        rc, out, err = cli("run", "list")
        assert (rc, out) == (2, "")
        assert err == f"outpost-gateway: Outpost is unreachable at {gateway_socket_path(state)}; is it running?\n"

    @pytest.mark.skipif(os.geteuid() == 0, reason="root passes a folder's mode check, so no folder can deny it")
    def test_a_socket_the_operating_system_denies_says_it_is_not_reachable_from_here(self, state, cli):
        with denied_socket_folder(state) as socket_path:
            rc, out, err = cli("run", "list")
        assert (rc, out) == (2, "")
        assert err == (
            f"outpost-gateway: Outpost's socket at {socket_path} is not reachable from here "
            "(permission denied)\n"
        )

    def test_the_headers_helper_says_why_on_stderr_when_the_socket_is_denied(self, state, header, monkeypatch):
        from trailhead.gateway import outpost_http as http

        def denied(*args, **kwargs):
            raise http.SocketNotReachable(gateway_socket_path(state))

        monkeypatch.setattr(http, "request", denied)
        rc, out, err = header()
        assert (rc, json.loads(out)) == (0, {})
        assert f"Outpost's socket at {gateway_socket_path(state)} is not reachable from here" in err


class TestReplyTimeout:
    """What an unanswered call is called depends on whether the request got out."""

    @pytest.mark.needs_unix_socket
    def test_a_request_sent_to_an_outpost_that_never_answers_raises_reply_timed_out(self, state, monkeypatch):
        monkeypatch.setenv("OUTPOST_STATE_DIR", str(state))
        with silent_socket(state):
            with pytest.raises(outpost_http.ReplyTimedOut):
                outpost_http.request("POST", "/x", timeout=0.3)

    def test_a_request_with_no_socket_is_unreachable_not_a_reply_timeout(self, state, monkeypatch):
        monkeypatch.setenv("OUTPOST_STATE_DIR", str(state))
        with pytest.raises(outpost_http.OutpostUnreachable) as raised:
            outpost_http.request("POST", "/x", timeout=0.3)
        assert not isinstance(raised.value, outpost_http.ReplyTimedOut)


@pytest.mark.needs_unix_socket
class TestReachBudgetAndTheTar:
    def test_a_slow_tar_build_does_not_spend_the_budget_for_reaching_outpost(self, cli, repo, monkeypatch):
        import time

        monkeypatch.setattr(outpost_http, "REACH_BUDGET_SECONDS", 0.5)
        real = command.tree_upload.write_tar

        def slow(tree, spool):
            time.sleep(0.8)
            return real(tree, spool)

        monkeypatch.setattr(command.tree_upload, "write_tar", slow)
        with StubOutpost():
            rc, out, err = cli("run", "start", "build", cwd=repo)
        assert (rc, out) == (0, "7\n"), err

    def test_an_outpost_that_never_answers_a_run_start_is_still_unreachable_within_the_budget(
        self, state, cli, repo, monkeypatch
    ):
        import time

        monkeypatch.setattr(outpost_http, "REACH_BUDGET_SECONDS", 0.5)
        with silent_socket(state):
            started = time.monotonic()
            rc, _, err = cli("run", "start", "build", cwd=repo)
            elapsed = time.monotonic() - started
        assert rc == 2 and "Outpost is unreachable" in err
        assert elapsed < 3.0


@pytest.mark.needs_unix_socket
class TestExpiredToken:
    def test_a_token_refused_as_expired_is_exchanged_again_once_and_the_call_made_again(self, cli):
        with StubOutpost(runs=RUNS, token_uses=0) as stub:
            rc, out, err = cli("run", "list")
            paths = [q.path for q in stub.requests]
        assert (rc, err) == (2, "outpost-gateway: credential_expired: This access token has expired.\n")
        assert paths == ["/broker/token", "/gateway/runs", "/broker/token", "/gateway/runs"]

    def test_an_expired_token_is_replaced_even_when_the_first_call_is_a_view(self, cli):
        with StubOutpost(token_uses=0, view=view()) as stub:
            rc, _, err = cli("run", "view", "7")
            views = [q for q in stub.requests if q.path == "/gateway/runs/7"]
        assert rc == 2
        assert "credential_expired" in err
        assert len(views) == 2

    def test_a_watch_whose_token_expires_between_calls_keeps_following_until_the_run_completes(self, cli, monkeypatch):
        monkeypatch.setattr(outpost_http, "IDLE_TIMEOUT_SECONDS", 0.3)
        running = view(state="in_progress", result=None, exit_code=None)
        with StubOutpost(
            token_uses=1,
            log_connections=[["one\n", "tw", threading.Event()], ["one\n", "two\n", "three\n"]],
            view_sequence=[running, view(result="failure", exit_code=1)],
        ) as stub:
            rc, out, err = cli("run", "watch", "7", "--exit-status")
            exchanges = [q.path for q in stub.requests].count("/broker/token")
            follows = [q for q in stub.requests if q.path.endswith("/log?follow=1")]
        assert out == "one\ntwo\nthree\n"
        assert rc == 1, err
        assert exchanges >= 2
        assert follows[-1].headers["authorization"] != follows[0].headers["authorization"]

    def test_a_cancel_refused_as_expired_is_made_again_with_a_new_token(self, cli):
        with StubOutpost(token_uses=0) as stub:
            rc, _, err = cli("run", "cancel", "7")
            exchanges = [q.path for q in stub.requests].count("/broker/token")
        assert rc == 2
        assert "credential_expired" in err
        assert exchanges == 2


@pytest.mark.needs_unix_socket
class TestReplacedToken:
    """Outpost keeps a few live tokens per client, so a parallel call can evict this one."""

    def test_a_token_refused_as_replaced_is_exchanged_again_once_and_the_call_made_again(self, cli):
        with StubOutpost(runs=RUNS, token_uses=0, expiry_reason="token_replaced") as stub:
            rc, _, err = cli("run", "list")
            paths = [q.path for q in stub.requests]
        assert (rc, err) == (2, "outpost-gateway: token_replaced: This access token has expired.\n")
        assert paths == ["/broker/token", "/gateway/runs", "/broker/token", "/gateway/runs"]

    def test_a_watch_whose_token_was_replaced_reconnects_with_a_new_token(self, cli, monkeypatch):
        monkeypatch.setattr(outpost_http, "IDLE_TIMEOUT_SECONDS", 0.3)
        with StubOutpost(
            token_uses=1,
            expiry_reason="token_replaced",
            log_connections=[["one\n", threading.Event()], ["one\n", "two\n"]],
            view_sequence=[view(state="in_progress", result=None, exit_code=None), view(result="failure", exit_code=1)],
        ):
            rc, out, err = cli("run", "watch", "7", "--exit-status")
        assert (rc, out) == (1, "one\ntwo\n"), err

    def test_another_refusal_reason_is_not_retried(self, cli):
        with StubOutpost(runs=RUNS, token_uses=0, expiry_reason="credential_revoked") as stub:
            rc, _, err = cli("run", "list")
            exchanges = [q.path for q in stub.requests].count("/broker/token")
        assert rc == 2 and "credential_revoked" in err
        assert exchanges == 1


@pytest.mark.needs_unix_socket
class TestServerTextIsCleaned:
    def test_a_log_viewed_whole_reaches_stdout_with_no_control_sequence_and_keeps_newlines_and_tabs(self, cli):
        log = "ok \x1b[31mred\x1b[0m\x1b]0;title\x07\tafter tab\r\nsecond \u009b31m line\x00\x7f\n"
        with StubOutpost(view=view(), log_steps=[log]):
            rc, out, err = cli("run", "view", "7", "--log")
        assert rc == 0, err
        assert out == "ok [31mred[0m]0;title\tafter tab\nsecond 31m line\n"

    def test_a_watched_log_reaches_stdout_with_no_control_sequence_and_keeps_newlines_and_tabs(self, cli):
        log = "ok \x1b[31mred\x1b]0;title\x07\tafter tab\r\nsecond \u009b31m line\x00\x7f\n"
        with StubOutpost(view=view(), log_steps=[log]):
            rc, out, err = cli("run", "watch", "7")
        assert rc == 0, err
        assert out == "ok [31mred]0;title\tafter tab\nsecond 31m line\n"

    def test_a_log_line_split_across_reads_is_cleaned_whole(self, cli):
        with StubOutpost(view=view(), log_steps=["a\x1b", "[2Jb\n"]):
            rc, out, _ = cli("run", "watch", "7")
        assert (rc, out) == (0, "a[2Jb\n")

    def test_a_refusal_code_and_reason_with_control_characters_are_printed_cleaned(self, cli):
        body = {"reason": "cred\x1b[2Jential_missing", "message": "No\x07 credential\x9b."}
        with StubOutpost(runs_reply=(401, body)):
            rc, _, err = cli("run", "list")
        assert (rc, err) == (2, "outpost-gateway: cred[2Jential_missing: No credential.\n")

    def test_a_token_refusal_with_control_characters_is_printed_cleaned(self, cli):
        refusal = {"error": "invalid_client", "error_description": "credential_revoked: Gone\x1b[31m!"}
        with StubOutpost(token_reply=(401, refusal)):
            rc, _, err = cli("run", "list")
        assert (rc, err) == (2, "outpost-gateway: Outpost refused the credential: credential_revoked: Gone[31m!\n")


class TestCancelTimeout:
    @pytest.mark.needs_unix_socket
    def test_a_cancel_that_sent_its_request_and_got_no_answer_says_it_was_requested_not_that_outpost_is_unreachable(
        self, cli, monkeypatch
    ):
        monkeypatch.setattr(command, "CANCEL_TIMEOUT_SECONDS", 0.3)
        with StubOutpost(cancel_delay=1.5) as stub:
            rc, out, err = cli("run", "cancel", "7")
            sent = [q for q in stub.requests if q.path.endswith("/cancel")]
        assert len(sent) == 1
        assert (rc, out) == (2, "")
        assert err == "outpost-gateway: cancel requested; check run view 7\n"
        assert "unreachable" not in err

    def test_a_cancel_with_no_socket_is_still_unreachable(self, state, cli):
        rc, _, err = cli("run", "cancel", "7")
        assert rc == 2
        assert f"Outpost is unreachable at {gateway_socket_path(state)}" in err


@pytest.mark.needs_unix_socket
class TestTheSessionCommandHasNoTokenVerb:
    """``outpost-gateway`` runs outside the sandbox, so what it prints reaches the session's transcript."""

    def test_auth_header_is_refused_before_any_token_is_asked_for(self, cli, capsys):
        with StubOutpost() as stub:
            with pytest.raises(SystemExit) as refused:
                cli("auth-header")
            requests = list(stub.requests)
        out, err = capsys.readouterr()
        assert refused.value.code == 2
        assert requests == []
        assert TOKEN not in out + err and CLIENT_SECRET not in out + err


class TestAuthHeader:
    """The auth-header entry: the Outpost plugin's tool-server headersHelper. It never fails the connection."""

    ARGV = ()

    @pytest.mark.needs_unix_socket
    def test_prints_only_the_authorization_header_for_the_session_s_token(self, header):
        with StubOutpost():
            rc, out, err = header()
        assert rc == 0, err
        assert json.loads(out) == {"Authorization": f"Bearer {TOKEN}"}
        assert out.count("\n") == 1
        assert CLIENT_SECRET not in out + err and CLIENT_ID not in out

    @pytest.mark.needs_unix_socket
    def test_a_session_with_no_credential_registers_itself_and_prints_the_header_it_got(
        self, header_unregistered, state
    ):
        with StubOutpost(state, on_register=lambda key: write_credential(state, key)) as stub:
            rc, out, err = header_unregistered()
            paths = [q.path for q in stub.requests]
        assert rc == 0, err
        assert json.loads(out) == {"Authorization": f"Bearer {TOKEN}"}
        assert paths == ["/gateway/sessions", "/broker/token"]

    @pytest.mark.needs_unix_socket
    def test_a_credential_written_after_a_run_with_none_is_used_by_the_next_run(self, header_unregistered, state):
        with StubOutpost(state):
            first = header_unregistered(authority=False)
            write_credential(state, HARNESS_KEY)
            second = header_unregistered(authority=False)
        assert (first[0], json.loads(first[1])) == (0, {})
        assert (second[0], json.loads(second[1])) == (0, {"Authorization": f"Bearer {TOKEN}"})

    @pytest.mark.needs_unix_socket
    @pytest.mark.parametrize(
        "stub_kwargs, authority, says",
        [
            (dict(), False, "not registered"),
            (
                dict(token_reply=(401, {"error": "invalid_client", "error_description": "credential_revoked: ended"})),
                True,
                "credential_revoked",
            ),
            (dict(token_reply=(200, "<<not json>>")), True, "cannot read"),
        ],
    )
    def test_a_session_that_cannot_get_a_token_exits_0_with_an_empty_header_and_says_why_on_stderr(
        self, stub_kwargs, authority, says, header_unregistered, state
    ):
        if authority:
            write_credential(state, HARNESS_KEY)
        with StubOutpost(state, **stub_kwargs):
            rc, out, err = header_unregistered(authority=False)
        assert (rc, json.loads(out)) == (0, {})
        assert says in err
        assert CLIENT_SECRET not in out + err and TOKEN not in out + err

    def test_unreachable_outpost_exits_0_with_an_empty_header(self, state, header):
        rc, out, err = header()
        assert (rc, json.loads(out)) == (0, {})
        assert f"Outpost is unreachable at {gateway_socket_path(state)}" in err

    @pytest.mark.needs_unix_socket
    def test_an_outpost_that_accepts_and_never_answers_gives_up_within_the_reach_budget(self, state, header):
        import time

        with silent_socket(state):
            started = time.monotonic()
            rc, out, err = header()
            elapsed = time.monotonic() - started
        assert (rc, json.loads(out)) == (0, {})
        assert "Outpost is unreachable" in err
        assert elapsed < 5.0

    @pytest.mark.needs_unix_socket
    def test_the_reach_budget_ends_with_the_helper_so_a_later_call_is_not_cut_off_by_it(self, header, monkeypatch):
        import time

        monkeypatch.setattr(outpost_http, "REACH_BUDGET_SECONDS", 0.05)
        with StubOutpost():
            rc, _, err = header()
            time.sleep(0.1)
            later = outpost_http.request("GET", "/nothing-here")
        assert rc == 0, err
        assert later.status == 404

    @pytest.mark.needs_unix_socket
    def test_the_header_reaches_a_real_process_through_the_entry_point_with_nothing_in_its_arguments(
        self, launcher, tmp_path, state
    ):
        with StubOutpost(state):
            r = _run(launcher, tmp_path, state, self.ARGV, extra_env={"GATEWAY_RUNNER_ENTRY": "auth_header"})
        assert r.proc.returncode == 0, r.proc.stderr
        assert json.loads(r.proc.stdout) == {"Authorization": f"Bearer {TOKEN}"}
        assert r.env_after is not None and all(TOKEN not in v for v in r.env_after.values())
