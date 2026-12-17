"""`outpost-gateway` against a stub Outpost and a fake harness ancestor."""

from __future__ import annotations

import json
import os
import shutil
import socket
import threading
from pathlib import Path

import pytest

from trailhead.gateway import command, outpost_http, register

from trailhead.tests._gateway_support import (
    CLIENT_ID,
    CLIENT_SECRET,
    TOKEN,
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


def _run(launcher, tmp_path, state, argv=("docket", "workspaces"), *, seed=True, extra_env=None):
    return run_gateway_runner(
        launcher,
        list(argv),
        state_dir=state,
        seed=(lambda key: write_credential(state, key)) if seed is True else seed,
        extra_env=extra_env,
        scratch=tmp_path,
    )


@pytest.mark.needs_unix_socket
class TestReachesOutpostThroughTheShim:
    def test_token_request_carries_the_credential_files_id_and_secret(self, launcher, tmp_path, state):
        def seed(key):
            write_credential(state, key, client_id="other-id", client_secret="other-secret")

        with StubOutpost(state, client_id="other-id", client_secret="other-secret") as stub:
            r = _run(launcher, tmp_path, state, seed=seed)
            token_req = next(q for q in stub.requests if q.path == "/broker/token")
        assert r.proc.returncode == 0, r.proc.stderr
        assert token_req.method == "POST"
        import base64

        assert token_req.headers["authorization"] == "Basic " + base64.b64encode(b"other-id:other-secret").decode()
        assert token_req.body == "grant_type=client_credentials"

    def test_requests_ignore_proxy_environment(self, launcher, tmp_path, state):
        with StubOutpost(state):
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

        with StubOutpost(state) as stub:
            proc = subprocess.run(
                [sys.executable, str(GATEWAY_RUNNER), str(tmp_path / "env.json"), "docket", "workspaces"],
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

        with StubOutpost(state) as stub:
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

        with StubOutpost(state, client_id="other-id", client_secret="other-secret") as stub:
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

        with StubOutpost(state) as stub:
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

        with StubOutpost(state) as stub:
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
        with StubOutpost(state, docket_reply=(401, body)):
            r = _run(launcher, tmp_path, state)
        self._fails_with(r, "outpost-gateway: credential_missing: No credential was presented.")

    @pytest.mark.needs_unix_socket
    def test_credential_unrecognised_refusal_is_named_by_its_reason_code(self, launcher, tmp_path, state):
        body = {"reason": "credential_unrecognised", "message": "The token is not recognised."}
        with StubOutpost(state, docket_reply=(401, body)):
            r = _run(launcher, tmp_path, state)
        self._fails_with(r, "outpost-gateway: credential_unrecognised: The token is not recognised.")

    @pytest.mark.needs_unix_socket
    def test_403_refusal_is_named_by_its_reason_code(self, launcher, tmp_path, state):
        body = {"reason": "workspace_missing", "message": "No workspace.", "kind": "operator"}
        with StubOutpost(state, docket_reply=(403, body)):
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
        "success": dict(docket_workspaces=DOCKET_FIXTURE["answered"]),
        "docket-401": dict(docket_reply=(401, {"reason": "credential_revoked", "message": "Revoked."})),
        "docket-403": dict(docket_reply=(403, {"reason": "scope_missing", "message": "Nope."})),
        "token-refused": dict(token_reply=(401, {"error": "invalid_client"})),
        "token-garbage": dict(token_reply=(200, "<<not json>>")),
        "docket-garbage": dict(docket_reply=(200, "<<not json>>")),
    }

    @pytest.mark.needs_unix_socket
    @pytest.mark.parametrize("name", sorted(SCENARIOS))
    def test_secret_and_token_never_appear_in_output_or_environment(self, name, launcher, tmp_path, state):
        spec = dict(self.SCENARIOS[name])
        with StubOutpost(state, **spec):
            r = _run(launcher, tmp_path, state)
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
        with StubOutpost(state, docket_reply=(200, "<<not json>>")):
            r = _run(launcher, tmp_path, state)
        assert r.proc.returncode != 0
        assert r.proc.stderr.strip() == "outpost-gateway: Outpost answered with a reply this command cannot read"


@pytest.mark.needs_unix_socket
class TestRedirects:
    CANNOT_READ = "outpost-gateway: Outpost answered with a reply this command cannot read"

    @pytest.mark.parametrize("route", ["token", "docket"])
    def test_a_redirect_is_not_followed_off_the_first_listener(self, route, launcher, tmp_path, state):
        with socket.socket() as second:
            second.bind(("127.0.0.1", 0))
            second.listen(8)
            second.settimeout(0.5)
            kwargs = {f"{route}_redirect": f"http://127.0.0.1:{second.getsockname()[1]}/stolen"}
            with StubOutpost(state, **kwargs):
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
        with StubOutpost(state) as stub:
            r = _run(launcher, tmp_path, state, extra_env=env)
            token_req = next(q for q in stub.requests if q.path == "/broker/token")
        assert r.proc.returncode == 0, r.proc.stderr
        import base64

        basic = base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()
        assert token_req.headers["authorization"] == "Basic " + basic

    @pytest.mark.parametrize("flag", ["--session-key", "--session", "--key"])
    def test_a_session_key_argument_is_refused_and_nothing_is_read_or_sent(self, flag, launcher, tmp_path, state):
        self._decoy(state, "ws-1-1")
        with StubOutpost(state) as stub:
            r = _run(launcher, tmp_path, state, ("docket", "workspaces", flag, "ws-1-1"))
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
        assert f"run it as: {tmp_path / name / 'bin' / 'outpost-gateway'} docket workspaces" in capsys.readouterr().out




HARNESS = (4242, 987654)
HARNESS_KEY = "ws-4242-987654"


@pytest.fixture
def cli(tmp_path, state, monkeypatch, capsys):
    monkeypatch.setenv("OUTPOST_STATE_DIR", str(state))
    monkeypatch.setattr(command, "session_key", lambda: "ws-test-1")
    write_credential(state, "ws-test-1")

    def call(*argv):
        capsys.readouterr()
        rc = command.main(list(argv))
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



class TestRegistersOnDemand:
    LIST = ("docket", "workspaces")

    @pytest.mark.needs_unix_socket
    def test_a_session_with_no_credential_registers_itself_then_makes_the_call(self, unregistered, state):
        with StubOutpost(state, on_register=lambda key: write_credential(state, key)) as stub:
            rc, out, err = unregistered(*self.LIST)
            sent = [q for q in stub.requests if q.path == "/gateway/sessions"]
            paths = [q.path for q in stub.requests]
        assert rc == 0, err
        assert out.splitlines()[0].split() == ["ID", "JOB", "STATE", "RESULT", "REASON", "CREATED"]
        assert paths == ["/gateway/sessions", "/broker/token", "/gateway/docket/workspaces"]
        (registered,) = sent
        assert json.loads(registered.body) == {"pid": HARNESS[0], "start_time": HARNESS[1]}
        assert registered.headers["authorization"] == "Bearer registration-authority-SEEDED-7d4e"

    @pytest.mark.needs_unix_socket
    def test_a_malformed_credential_file_is_registered_over(self, unregistered, state):
        def rewrite(key):
            write_credential(state, key)

        write_credential(state, HARNESS_KEY).write_text("{not json")
        with StubOutpost(state, on_register=rewrite):
            rc, out, err = unregistered(*self.LIST)
        assert rc == 0, err

    @pytest.mark.needs_unix_socket
    def test_a_session_that_already_has_a_credential_does_not_register_again(self, unregistered, state):
        write_credential(state, HARNESS_KEY)
        with StubOutpost(state) as stub:
            rc, _, err = unregistered(*self.LIST)
            paths = [q.path for q in stub.requests]
        assert rc == 0, err
        assert paths == ["/broker/token", "/gateway/docket/workspaces"]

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
            rc, out, err = cli("docket", "workspaces")
            elapsed = time.monotonic() - started
        assert (rc, out) == (2, "")
        assert err == f"outpost-gateway: Outpost is unreachable at {gateway_socket_path(state)}; is it running?\n"
        assert elapsed < 5.0

    def test_the_budget_is_one_for_registering_and_exchanging_together_not_one_per_call(
        self, unregistered, state, monkeypatch
    ):
        monkeypatch.setattr(outpost_http, "REACH_BUDGET_SECONDS", 1.2)
        with StubOutpost(
            register_delay=0.7, token_delay=0.7, on_register=lambda key: write_credential(state, key)
        ):
            rc, out, err = unregistered("docket", "workspaces")
        assert (rc, out) == (2, "")
        assert "Outpost is unreachable" in err

class TestSocketFailures:
    """Each way of not reaching Outpost's gateway socket has its own message, naming the socket."""

    def test_a_tcp_listener_on_the_cockpit_port_with_no_socket_is_sent_nothing_and_outpost_is_not_running(
        self, state, cli
    ):
        with tcp_squatter() as squatter:
            rc, out, err = cli("docket", "workspaces")
            with pytest.raises(socket.timeout):
                squatter.accept()
        assert (rc, out) == (2, "")
        assert err == f"outpost-gateway: Outpost is unreachable at {gateway_socket_path(state)}; is it running?\n"

    @pytest.mark.needs_unix_socket
    def test_a_socket_that_refuses_connections_says_outpost_is_not_running(self, state, cli):
        stale_socket(state)
        rc, out, err = cli("docket", "workspaces")
        assert (rc, out) == (2, "")
        assert err == f"outpost-gateway: Outpost is unreachable at {gateway_socket_path(state)}; is it running?\n"

    @pytest.mark.skipif(os.geteuid() == 0, reason="root passes a folder's mode check, so no folder can deny it")
    def test_a_socket_the_operating_system_denies_says_it_is_not_reachable_from_here(self, state, cli):
        with denied_socket_folder(state) as socket_path:
            rc, out, err = cli("docket", "workspaces")
        assert (rc, out) == (2, "")
        assert err == (
            f"outpost-gateway: Outpost's socket at {socket_path} is not reachable from here "
            "(permission denied)\n"
        )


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
class TestExpiredToken:
    def test_a_token_refused_as_expired_is_exchanged_again_once_and_the_call_made_again(self, cli):
        with StubOutpost(token_uses=0) as stub:
            rc, out, err = cli("docket", "workspaces")
            paths = [q.path for q in stub.requests]
        assert (rc, err) == (2, "outpost-gateway: credential_expired: This access token has expired.\n")
        assert paths == ["/broker/token", "/gateway/docket/workspaces", "/broker/token", "/gateway/docket/workspaces"]

@pytest.mark.needs_unix_socket
class TestReplacedToken:
    """Outpost keeps a few live tokens per client, so a parallel call can evict this one."""

    def test_a_token_refused_as_replaced_is_exchanged_again_once_and_the_call_made_again(self, cli):
        with StubOutpost(token_uses=0, expiry_reason="token_replaced") as stub:
            rc, _, err = cli("docket", "workspaces")
            paths = [q.path for q in stub.requests]
        assert (rc, err) == (2, "outpost-gateway: token_replaced: This access token has expired.\n")
        assert paths == ["/broker/token", "/gateway/docket/workspaces", "/broker/token", "/gateway/docket/workspaces"]

    def test_another_refusal_reason_is_not_retried(self, cli):
        with StubOutpost(token_uses=0, expiry_reason="credential_revoked") as stub:
            rc, _, err = cli("docket", "workspaces")
            exchanges = [q.path for q in stub.requests].count("/broker/token")
        assert rc == 2 and "credential_revoked" in err
        assert exchanges == 1


@pytest.mark.needs_unix_socket
class TestServerTextIsCleaned:
    def test_a_refusal_code_and_reason_with_control_characters_are_printed_cleaned(self, cli):
        body = {"reason": "cred\x1b[2Jential_missing", "message": "No\x07 credential\x9b."}
        with StubOutpost(docket_reply=(401, body)):
            rc, _, err = cli("docket", "workspaces")
        assert (rc, err) == (2, "outpost-gateway: cred[2Jential_missing: No credential.\n")

    def test_a_token_refusal_with_control_characters_is_printed_cleaned(self, cli):
        refusal = {"error": "invalid_client", "error_description": "credential_revoked: Gone\x1b[31m!"}
        with StubOutpost(token_reply=(401, refusal)):
            rc, _, err = cli("docket", "workspaces")
        assert (rc, err) == (2, "outpost-gateway: Outpost refused the credential: credential_revoked: Gone[31m!\n")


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


