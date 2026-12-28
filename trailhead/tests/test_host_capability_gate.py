"""The host-capability gate: tests that need an operation the Claude Code sandbox denies are left out
of a run that cannot do it, and the run says so.

The probes are exercised with injected collaborators (a socket factory, a process runner), and the
pytest wiring is observed through a real pytest subprocess whose scratch conftest injects each
capability's probe answer, so the answer varies and the run's selection and closing line are what is
asserted.
"""

from __future__ import annotations

import os
import subprocess
import textwrap
from pathlib import Path

import pytest

import host_capability_gate as gate

from ._tier_runs import REPO, run_pytest

CAPS = ("unix_socket", "process_table", "tmux", "local_ssh", "linux_proc", "cmux")
SCRATCH_TESTS = """
import pytest

def test_plain():
    pass

@pytest.mark.needs_unix_socket
def test_socket():
    pass

@pytest.mark.needs_process_table
def test_ps():
    pass

@pytest.mark.needs_tmux
def test_tmux():
    pass

@pytest.mark.needs_unix_socket
@pytest.mark.needs_tmux
def test_socket_and_tmux():
    pass

@pytest.mark.needs_local_ssh
def test_ssh():
    pass

@pytest.mark.needs_linux_proc
def test_proc():
    pass
"""


def _ungated_env() -> dict[str, str]:
    gates = ("TRAILHEAD_SHIP_STATE_REAL",)
    return {**{k: v for k, v in os.environ.items() if k not in gates}, "PYTHONPATH": str(REPO)}


def _scratch(tmp_path: Path, present: dict[str, bool], tests: str = SCRATCH_TESTS) -> Path:
    present = {**dict.fromkeys(CAPS, True), **present}
    (tmp_path / "test_scratch.py").write_text(textwrap.dedent(tests))
    calls = tmp_path / "probe-calls"
    (tmp_path / "conftest.py").write_text(
        textwrap.dedent(
            f"""
            import host_capability_gate as gate

            def _probe(name, answer):
                def probe():
                    with open({str(calls)!r}, "a") as fh:
                        fh.write(name + "\\n")
                    return answer
                return probe

            for _name, _answer in {present!r}.items():
                gate.PROBES[_name] = _probe(_name, _answer)
            """
        )
    )
    return tmp_path


def _config_args(area: str) -> list[str]:
    if area == "root":
        return ["-c", str(REPO / "pyproject.toml"), "-p", "host_capability_gate", "-p", "tier_closing_line"]
    return ["-c", str(REPO / "tools" / area / "pyproject.toml")]


def _run(tmp_path: Path, area: str, *extra: str) -> subprocess.CompletedProcess[str]:
    return run_pytest(
        *_config_args(area), "--rootdir", str(tmp_path), "-rA", "-q", *extra, str(tmp_path / "test_scratch.py"),
        cwd=tmp_path, env=_ungated_env(),
    )


def _outcomes(out: str) -> dict[str, str]:
    seen = {}
    for line in out.splitlines():
        for verdict in ("PASSED", "FAILED"):
            if line.startswith(verdict + " ") and "::" in line:
                seen[line.split("::")[1].split()[0]] = verdict
    return seen


def _sandbox_line(out: str) -> str | None:
    lines = [line for line in out.splitlines() if line.startswith(gate.CLOSING_PREFIX)]
    return lines[0] if lines else None


AREAS = ["root", "camp", "craft", "lore"]


@pytest.mark.parametrize("area", AREAS)
def test_a_test_needing_a_missing_capability_is_left_out_and_the_rest_run(tmp_path, area):
    _scratch(tmp_path, {"unix_socket": False, "process_table": True, "tmux": True})
    result = _run(tmp_path, area)
    assert result.returncode == 0, result.stdout
    assert _outcomes(result.stdout) == {
        "test_plain": "PASSED", "test_ps": "PASSED", "test_tmux": "PASSED", "test_ssh": "PASSED", "test_proc": "PASSED"
    }
    assert "2 deselected" in result.stdout


@pytest.mark.parametrize("area", AREAS)
def test_every_test_runs_when_every_capability_is_present(tmp_path, area):
    _scratch(tmp_path, dict.fromkeys(CAPS, True))
    result = _run(tmp_path, area)
    assert result.returncode == 0, result.stdout
    assert len(_outcomes(result.stdout)) == 7
    assert _sandbox_line(result.stdout) is None


def test_a_marked_test_that_fails_for_its_own_reason_stays_red_when_its_capability_is_present(tmp_path):
    _scratch(
        tmp_path,
        dict.fromkeys(CAPS, True),
        "import pytest\n\n@pytest.mark.needs_unix_socket\ndef test_socket():\n    assert 1 == 2\n",
    )
    result = _run(tmp_path, "root")
    assert result.returncode == 1
    assert _outcomes(result.stdout) == {"test_socket": "FAILED"}


def test_an_unmarked_test_that_fails_stays_red_when_a_capability_is_missing(tmp_path):
    _scratch(
        tmp_path,
        {"unix_socket": False, "process_table": False, "tmux": False},
        "def test_plain():\n    assert 1 == 2\n",
    )
    result = _run(tmp_path, "root")
    assert result.returncode == 1
    assert _outcomes(result.stdout) == {"test_plain": "FAILED"}


def test_the_closing_line_names_each_missing_capability_with_its_count_and_where_the_tests_run(tmp_path):
    _scratch(tmp_path, {"unix_socket": False, "process_table": False, "tmux": True})
    result = _run(tmp_path, "root")
    line = _sandbox_line(result.stdout)
    assert line is not None, result.stdout
    assert "unix_socket (2 tests)" in line and "process_table (1 test)" in line
    assert "tmux" not in line
    assert "3 tests left out" in line
    assert "run from a host terminal (outside the sandbox)" in line
    assert "linux_proc" not in line


def test_a_run_missing_only_linux_proc_names_linux_and_never_the_sandbox(tmp_path):
    _scratch(tmp_path, {"linux_proc": False})
    result = _run(tmp_path, "root")
    line = _sandbox_line(result.stdout)
    assert line is not None, result.stdout
    assert "linux_proc (1 test)" in line and "1 test left out" in line
    assert "run on Linux (CI runs them)" in line
    assert "sandbox" not in line and "host terminal" not in line
    ran = {"test_plain", "test_socket", "test_ps", "test_tmux", "test_socket_and_tmux", "test_ssh"}
    assert _outcomes(result.stdout).keys() == ran


def test_a_run_missing_both_kinds_says_where_each_kind_runs(tmp_path):
    _scratch(tmp_path, {"unix_socket": False, "linux_proc": False})
    line = _sandbox_line(_run(tmp_path, "root").stdout)
    assert line is not None
    assert "unix_socket (2 tests) run from a host terminal (outside the sandbox)" in line
    assert "linux_proc (1 test) run on Linux (CI runs them)" in line
    assert "3 tests left out in all" in line


def test_the_sandbox_line_comes_before_the_tier_line_so_the_tier_line_stays_last(tmp_path):
    _scratch(tmp_path, {"unix_socket": False, "process_table": True, "tmux": True})
    result = _run(tmp_path, "root")
    nonblank = [line for line in result.stdout.splitlines() if line.strip()]
    assert nonblank[-1].startswith("deselected tiers: ")
    assert nonblank[-2].startswith(gate.CLOSING_PREFIX)


def test_a_missing_capability_whose_tests_the_selection_already_excluded_adds_no_line(tmp_path):
    _scratch(tmp_path, {"unix_socket": False, "process_table": True, "tmux": True})
    result = _run(tmp_path, "root", "-k", "test_plain or test_ps")
    assert result.returncode == 0
    assert _sandbox_line(result.stdout) is None


def test_each_probe_runs_once_however_many_tests_need_it(tmp_path):
    many = "import pytest\n" + "".join(
        f"\n@pytest.mark.needs_unix_socket\ndef test_s{i}():\n    pass\n" for i in range(6)
    )
    _scratch(tmp_path, {"unix_socket": False, "process_table": True, "tmux": True}, many)
    _run(tmp_path, "root")
    assert (tmp_path / "probe-calls").read_text().split().count("unix_socket") == 1


def test_a_probe_is_not_run_for_a_capability_no_collected_test_needs(tmp_path):
    _scratch(
        tmp_path,
        {"unix_socket": False, "process_table": False, "tmux": False},
        "def test_plain():\n    pass\n",
    )
    _run(tmp_path, "root")
    assert not (tmp_path / "probe-calls").exists()


def test_a_parallel_run_still_leaves_the_tests_out_and_the_controller_prints_the_line(tmp_path):
    _scratch(tmp_path, {"unix_socket": False, "process_table": True, "tmux": False})
    result = _run(tmp_path, "root", "-n", "2")
    assert result.returncode == 0, result.stdout
    assert _outcomes(result.stdout) == {
        "test_plain": "PASSED", "test_ps": "PASSED", "test_ssh": "PASSED", "test_proc": "PASSED"
    }
    line = _sandbox_line(result.stdout)
    assert line is not None, result.stdout
    assert "unix_socket (2 tests)" in line and "tmux (2 tests)" in line
    assert "3 tests left out" in line


def test_missing_capabilities_probes_each_once_and_reports_the_ones_that_answer_false():
    calls = []

    def probe(name, answer):
        def run():
            calls.append(name)
            return answer
        return run

    probes = {"unix_socket": probe("unix_socket", False), "process_table": probe("process_table", True)}
    cache: dict[str, bool] = {}
    assert gate.is_available("unix_socket", probes=probes, cache=cache) is False
    assert gate.is_available("unix_socket", probes=probes, cache=cache) is False
    assert gate.is_available("process_table", probes=probes, cache=cache) is True
    assert calls == ["unix_socket", "process_table"]


class _DenyingSocket:
    def __init__(self, *args, **kwargs):
        pass

    def bind(self, path):
        raise PermissionError(1, "Operation not permitted")

    def close(self):
        pass


def test_the_socket_probe_reports_denial_and_leaves_no_directory_behind(tmp_path):
    assert gate.probe_unix_socket(tmp_root=tmp_path, socket_factory=_DenyingSocket) is False
    assert list(tmp_path.iterdir()) == []


def _refused_socket(*args, **kwargs):
    raise PermissionError(1, "Operation not permitted")


def test_a_host_that_refuses_to_create_the_socket_reports_denial(tmp_path):
    assert gate.probe_unix_socket(tmp_root=tmp_path, socket_factory=_refused_socket) is False
    assert list(tmp_path.iterdir()) == []


@pytest.mark.needs_unix_socket
def test_the_socket_probe_binds_a_real_socket_when_nothing_denies_it_and_cleans_up():
    bound = []

    import shutil
    import socket
    import tempfile

    short_root = Path(tempfile.mkdtemp(prefix="hs"))

    class _Recording(socket.socket):
        def bind(self, path):
            bound.append(path)
            super().bind(path)

    try:
        result = gate.probe_unix_socket(tmp_root=short_root, socket_factory=_Recording)
        assert result is True
        assert len(bound) == 1 and bound[0].startswith(str(short_root))
        assert list(short_root.iterdir()) == []
    finally:
        shutil.rmtree(short_root)


def test_the_socket_probe_does_not_swallow_an_error_that_is_not_a_denial(tmp_path):
    class _Broken(_DenyingSocket):
        def bind(self, path):
            raise OSError(36, "File name too long")

    with pytest.raises(OSError, match="too long"):
        gate.probe_unix_socket(tmp_root=tmp_path, socket_factory=_Broken)


@pytest.mark.parametrize(("code", "expected"), [(0, True), (1, False)])
def test_the_process_table_probe_follows_the_exit_status_of_ps(code, expected):
    seen = []

    def runner(argv, **kwargs):
        seen.append(argv)
        return subprocess.CompletedProcess(argv, code, "", "")

    assert gate.probe_process_table(runner=runner) is expected
    assert seen[0][0] == "ps"


def test_the_process_table_probe_reports_unavailable_when_ps_cannot_be_executed():
    def runner(argv, **kwargs):
        raise PermissionError(1, "Operation not permitted", "ps")

    assert gate.probe_process_table(runner=runner) is False


def test_the_proc_probe_reads_the_given_root_and_reports_whether_it_has_a_self_entry(tmp_path):
    (tmp_path / "self").mkdir()
    (tmp_path / "self" / "stat").write_text("1 (init) S 0")
    assert gate.probe_linux_proc(proc_root=tmp_path) is True
    assert gate.probe_linux_proc(proc_root=tmp_path / "absent") is False


@pytest.mark.parametrize(
    ("installed", "mode", "expected"),
    [("cmux-tui", 0o755, True), ("cmux-tui", 0o644, False), (None, 0, False)],
    ids=["executable", "not-executable", "absent"],
)
def test_the_cmux_probe_answers_whether_a_default_cmux_binary_can_be_run(tmp_path, installed, mode, expected):
    candidates = gate.cmux_candidates(home=str(tmp_path))[1:]
    if installed:
        binary = tmp_path / ".local" / "bin" / installed
        binary.parent.mkdir(parents=True)
        binary.write_text("#!/bin/sh\n")
        binary.chmod(mode)
    assert gate.probe_cmux(candidates=candidates) is expected


def test_the_proc_probe_reports_unavailable_when_the_entry_cannot_be_read(tmp_path):
    (tmp_path / "self" / "stat").mkdir(parents=True)
    assert gate.probe_linux_proc(proc_root=tmp_path) is False


def test_the_tmux_probe_leaves_tmux_tests_to_their_own_guard_when_tmux_is_not_installed(tmp_path):
    def runner(argv, **kwargs):
        raise AssertionError("tmux must not be started when it is not installed")

    assert gate.probe_tmux(runner=runner, which=lambda name: None, tmp_root=tmp_path) is True


@pytest.mark.parametrize(("start_code", "expected"), [(0, True), (1, False)])
def test_the_tmux_probe_uses_its_own_socket_and_kills_that_server(tmp_path, start_code, expected):
    seen = []

    def runner(argv, **kwargs):
        seen.append(list(argv))
        return subprocess.CompletedProcess(argv, start_code if "new-session" in argv else 0, "", "")

    assert gate.probe_tmux(runner=runner, which=lambda name: "/usr/bin/tmux", tmp_root=tmp_path) is expected
    assert all(argv[1] == "-S" and argv[2].startswith(str(tmp_path)) for argv in seen)
    assert "new-session" in seen[0] and seen[-1][-1] == "kill-server"
    assert list(tmp_path.iterdir()) == []


def _connecting_runner(seen, *, connect, error=None):
    def runner(argv, **kwargs):
        seen.append(list(argv))
        if connect:
            import socket

            socket.create_connection(("127.0.0.1", int(argv[argv.index("-p") + 1])), timeout=2).close()
        if error:
            raise error
        return subprocess.CompletedProcess(argv, 255, "", "")

    return runner


@pytest.mark.parametrize("connect", [True, False])
def test_the_local_ssh_probe_reports_whether_ssh_reached_its_loopback_listener(connect):
    seen = []
    runner = _connecting_runner(seen, connect=connect)
    assert gate.probe_local_ssh(runner=runner, which=lambda name: "/usr/bin/ssh") is connect
    assert seen[0][0] == "/usr/bin/ssh" and seen[0][-2] == "127.0.0.1"


def test_the_local_ssh_probe_counts_a_connection_made_by_an_ssh_that_then_timed_out():
    runner = _connecting_runner([], connect=True, error=subprocess.TimeoutExpired("ssh", 1))
    assert gate.probe_local_ssh(runner=runner, which=lambda name: "/usr/bin/ssh") is True


def test_the_local_ssh_probe_leaves_ssh_tests_to_their_own_guard_when_ssh_is_not_installed():
    def runner(argv, **kwargs):
        raise AssertionError("ssh must not be started when it is not installed")

    assert gate.probe_local_ssh(runner=runner, which=lambda name: None) is True


def test_a_run_without_local_ssh_leaves_the_ssh_tests_out_and_groups_them_with_the_host_terminal_ones(tmp_path):
    _scratch(tmp_path, {"local_ssh": False, "tmux": False})
    result = _run(tmp_path, "camp")
    assert "test_ssh" not in _outcomes(result.stdout)
    line = _sandbox_line(result.stdout)
    assert line is not None and "local_ssh (1 test), tmux (2 tests) run from a host terminal" in line, line
