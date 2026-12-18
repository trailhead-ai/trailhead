"""Tests for launch/teardown_guard.py — the `camp rm` session guard.

Test contract:
- A Claude process rooted at or under the workspace, in tmux or not, is a
  running conversation that blocks removal. Rooted means its cwd; a Claude
  process rooted elsewhere and a non-Claude process in the workspace do not.
- A Claude process is recognised by argv[0]'s basename, or by an argv token
  naming the Claude Code package or its versioned install directory.
- A parked conversation — a resumable transcript rooted in the workspace —
  blocks nothing; `parked_conversations` counts them so the removal can say
  how many it discards. A transcript rooted elsewhere, one the harness would
  not offer for resuming, and one whose root is gone are not counted.
- The refusal names every running conversation by pid, command name and cwd
  (never its arguments), escapes control characters, and offers both
  `camp stop` and `--force`.
- The transcript gatherer (`gather_transcripts`) fails closed: no harness, or
  an unreadable store, is UNKNOWN, never empty.
- The module stays pure data-to-data: no printing, no exiting, no
  `os.environ`.

Every path comes from ``tmp_path`` and every group state dir from an injected
``CAMP_STATE_DIR``, so no test reads the operator's real state.
"""

from __future__ import annotations

import ast
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[3]  # trailhead root
_PLUGIN_DIR = _REPO_ROOT / "tools" / "camp" / "plugins" / "camp"

if str(_PLUGIN_DIR) not in sys.path:
    sys.path.insert(0, str(_PLUGIN_DIR))

_NOW = datetime(2026, 8, 20, 12, 0, 0, tzinfo=timezone.utc)

_UUID_A = "aaaaaaaa-1111-4111-8111-111111111111"
_UUID_B = "bbbbbbbb-2222-4222-8222-222222222222"


def _env(state_root: Path) -> dict[str, str]:
    return {"CAMP_STATE_DIR": str(state_root), "HOME": str(state_root.parent / "home")}


def _group(name: str) -> dict[str, Any]:
    return {"group": {"name": name}}


def _workspace(state_root: Path, group: str, slug: str) -> Path:
    ws = state_root / group / "worktrees" / slug
    ws.mkdir(parents=True)
    return ws


def _transcript(
    session_id: str,
    cwd: Path | None,
    *,
    age_seconds: float = 60.0,
    resumable: bool = True,
):
    from trailhead.harness.base import SessionTranscript

    return SessionTranscript(
        session_id=session_id,
        cwd=cwd,
        modified_at=_NOW - timedelta(seconds=age_seconds),
        resumable=resumable,
    )


def _record(session_id: str, cwd: Path):
    from trailhead.harness.base import SessionRecord

    return SessionRecord(
        session_id=session_id,
        cwd=cwd,
        kind="agent",
        controllable=True,
        name=None,
        pid=None,
        started_at=None,
    )


def _parked(workspace: Path, *, transcripts, groups, env):
    from camp.launch.teardown_guard import parked_conversations

    return parked_conversations(
        workspace,
        transcripts=transcripts,
        groups=groups,
        env=env,
        now=_NOW,
    )


def _proc(pid, ppid, *, cwd=None, argv=("x",), comm=None):
    from camp.launch.workspace_processes import Proc

    return Proc(
        pid=pid,
        ppid=ppid,
        uid=1000,
        started=str(pid),
        comm=comm or Path(argv[0]).name,
        argv=tuple(argv),
        cwd=Path(cwd) if cwd else None,
    )


# ---------------------------------------------------------------------------
# What blocks: a running Claude process rooted in the workspace
# ---------------------------------------------------------------------------

_WS = "/state/g/worktrees/ws"
_TMUX = _proc(10, 1, argv=("tmux: server",), comm="tmux: server")


def _running(*procs, workspace=_WS):
    from camp.launch.teardown_guard import running_conversations

    return running_conversations(Path(workspace), [_proc(1, 0), _TMUX, *procs])


def test_a_claude_process_in_tmux_rooted_in_the_workspace_blocks() -> None:
    claude = _proc(20, 10, cwd=_WS, argv=("claude",))
    assert _running(claude) == [claude]


def test_a_claude_process_rooted_below_the_workspace_blocks() -> None:
    """A group's harness cwd routinely roots below the workspace."""
    claude = _proc(20, 10, cwd=_WS + "/repo_a/src", argv=("claude",))
    assert _running(claude) == [claude]


def test_a_claude_process_whose_tmux_server_is_a_distant_ancestor_blocks() -> None:
    shell = _proc(15, 10, cwd=_WS, argv=("zsh",))
    claude = _proc(20, 15, cwd=_WS, argv=("claude",))
    assert _running(shell, claude) == [claude]


def test_a_tmux_ancestor_named_by_argv0_blocks() -> None:
    from camp.launch.teardown_guard import running_conversations

    server = _proc(11, 1, argv=("/usr/bin/tmux", "new-session"), comm="renamed")
    claude = _proc(20, 11, cwd=_WS, argv=("claude",))
    assert running_conversations(Path(_WS), [_proc(1, 0), server, claude]) == [claude]


def test_a_claude_process_outside_tmux_blocks() -> None:
    from camp.launch.teardown_guard import running_conversations

    shell = _proc(15, 1, cwd=_WS, argv=("zsh",))
    claude = _proc(20, 15, cwd=_WS, argv=("claude",))
    assert running_conversations(Path(_WS), [_proc(1, 0), shell, claude]) == [claude]


def test_a_claude_process_rooted_in_a_sibling_workspace_does_not_block() -> None:
    claude = _proc(20, 10, cwd="/state/g/worktrees/ws-other", argv=("claude",))
    assert _running(claude) == []


def test_a_claude_process_with_an_unreadable_cwd_is_not_known_to_be_rooted_here() -> None:
    """The cwd rule needs a cwd; an argument naming the workspace is not it."""
    claude = _proc(20, 10, cwd=None, argv=("claude", _WS + "/notes.md"))
    assert _running(claude) == []


def test_a_spared_claude_process_is_not_a_running_conversation() -> None:
    from camp.launch.teardown_guard import running_conversations

    caller = _proc(20, 10, cwd=_WS, argv=("claude",))
    other = _proc(21, 10, cwd=_WS, argv=("claude",))
    table = [_proc(1, 0), _TMUX, caller, other]
    assert running_conversations(Path(_WS), table, spared={20}) == [other]


def test_a_spared_claude_process_with_an_unreadable_cwd_is_not_unlocatable() -> None:
    from camp.launch.teardown_guard import unlocatable_conversations

    caller = _proc(20, 10, cwd=None, argv=("claude",))
    other = _proc(21, 10, cwd=None, argv=("claude",))
    assert unlocatable_conversations([caller, other], spared={20}) == [other]


def _unlocatable(*procs):
    from camp.launch.teardown_guard import unlocatable_conversations

    return unlocatable_conversations([_proc(1, 0), _TMUX, *procs])


def test_a_claude_process_in_tmux_whose_cwd_cannot_be_read_is_unlocatable() -> None:
    """Camp cannot tell whether it is rooted in the workspace, so it cannot
    say nothing is running there."""
    claude = _proc(20, 10, cwd=None, argv=("claude",))
    assert _unlocatable(claude) == [claude]


def test_a_claude_process_with_a_readable_cwd_is_not_unlocatable() -> None:
    assert _unlocatable(_proc(20, 10, cwd="/elsewhere", argv=("claude",))) == []


def test_an_unreadable_cwd_outside_tmux_is_unlocatable() -> None:
    from camp.launch.teardown_guard import unlocatable_conversations

    outside = _proc(20, 1, cwd=None, argv=("claude",))
    assert unlocatable_conversations([_proc(1, 0), _TMUX, outside]) == [outside]


def test_an_unreadable_cwd_off_claude_is_not_unlocatable() -> None:
    from camp.launch.teardown_guard import unlocatable_conversations

    not_claude = _proc(21, 10, cwd=None, argv=("sleep", "1"))
    assert unlocatable_conversations([_proc(1, 0), _TMUX, not_claude]) == []


def test_a_non_claude_process_in_the_workspace_does_not_block() -> None:
    sleeper = _proc(20, 10, cwd=_WS, argv=("sleep", "300"))
    assert _running(sleeper) == []


@pytest.mark.parametrize(
    "argv",
    [
        ("claude",),
        ("/usr/local/bin/claude", "--resume", "x"),
        ("node", "/usr/lib/node_modules/@anthropic-ai/claude-code/cli.js"),
        ("/home/u/.local/share/claude/versions/2.1.3", "--print"),
    ],
)
def test_the_ways_a_claude_process_names_itself(argv) -> None:
    claude = _proc(20, 10, cwd=_WS, argv=argv)
    assert _running(claude) == [claude]


@pytest.mark.parametrize(
    "argv",
    [
        ("claudette",),
        ("node", "server.js"),
        ("vim", "claude.md"),
    ],
)
def test_a_process_that_only_resembles_claude_is_not_one(argv) -> None:
    other = _proc(20, 10, cwd=_WS, argv=argv)
    assert _running(other) == []


# ---------------------------------------------------------------------------
# A parked conversation is counted, never blocking
# ---------------------------------------------------------------------------


def test_a_parked_session_rooted_in_the_workspace_is_counted(tmp_path: Path) -> None:
    ws = _workspace(tmp_path, "g", "ws")
    parked = _parked(
        ws,
        transcripts=[_transcript(_UUID_A, ws), _transcript(_UUID_B, ws)],
        groups=[_group("g")],
        env=_env(tmp_path),
    )
    assert sorted(c.session_id for c in parked) == [_UUID_A, _UUID_B]


def test_a_session_rooted_below_the_workspace_is_counted(tmp_path: Path) -> None:
    ws = _workspace(tmp_path, "g", "ws")
    member = ws / "repo_a"
    member.mkdir()
    parked = _parked(
        ws, transcripts=[_transcript(_UUID_A, member)], groups=[_group("g")], env=_env(tmp_path)
    )
    assert [c.session_id for c in parked] == [_UUID_A]


def test_a_session_rooted_elsewhere_is_not_counted(tmp_path: Path) -> None:
    ws = _workspace(tmp_path, "g", "ws")
    other = _workspace(tmp_path, "g", "other-ws")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    parked = _parked(
        ws,
        transcripts=[_transcript(_UUID_A, other), _transcript(_UUID_B, elsewhere)],
        groups=[_group("g")],
        env=_env(tmp_path),
    )
    assert parked == ()


def test_a_session_inside_the_workspace_is_counted_even_if_no_group_names_it(
    tmp_path: Path,
) -> None:
    ws = _workspace(tmp_path, "g", "ws")
    parked = _parked(
        ws, transcripts=[_transcript(_UUID_A, ws)], groups=[_group("unrelated")], env=_env(tmp_path)
    )
    assert [c.session_id for c in parked] == [_UUID_A]


def test_an_empty_pool_counts_nothing(tmp_path: Path) -> None:
    ws = _workspace(tmp_path, "g", "ws")
    assert _parked(ws, transcripts=[], groups=[_group("g")], env=_env(tmp_path)) == ()


def test_a_session_whose_root_is_gone_is_not_counted(tmp_path: Path) -> None:
    ws = _workspace(tmp_path, "g", "ws")
    gone = ws / "already-removed"
    parked = _parked(
        ws, transcripts=[_transcript(_UUID_A, gone)], groups=[_group("g")], env=_env(tmp_path)
    )
    assert parked == ()


def test_a_transcript_the_harness_would_not_offer_for_resuming_is_not_counted(
    tmp_path: Path,
) -> None:
    ws = _workspace(tmp_path, "g", "ws")
    parked = _parked(
        ws,
        transcripts=[_transcript(_UUID_A, ws), _transcript(_UUID_B, ws, resumable=False)],
        groups=[_group("g")],
        env=_env(tmp_path),
    )
    assert [c.session_id for c in parked] == [_UUID_A]


def test_unenumerable_transcripts_are_an_error_not_a_zero_count(tmp_path: Path) -> None:
    from camp.launch.teardown_guard import EnumerationUnavailable

    ws = _workspace(tmp_path, "g", "ws")
    with pytest.raises(EnumerationUnavailable):
        _parked(ws, transcripts=None, groups=[_group("g")], env=_env(tmp_path))


# ---------------------------------------------------------------------------
# The pool gatherer's tri-state live probe
# ---------------------------------------------------------------------------


class _Harness:
    """A harness stand-in whose two seams are scripted per test."""

    def __init__(self, *, transcripts=(), enumerate_argv=("probe",), records=()):
        self._transcripts = transcripts
        self._enumerate_argv = enumerate_argv
        self._records = records

    def session_transcripts(self, workspace=None, *, env=None):
        if self._transcripts is None:
            raise RuntimeError("unreadable store")
        return list(self._transcripts)

    def session_enumerate(self, workspace=None):
        return list(self._enumerate_argv) if self._enumerate_argv else []

    def parse_session_list(self, output):
        return list(self._records)


def test_gather_transcripts_returns_every_harnesss_transcripts_without_probing_live(
    tmp_path: Path,
) -> None:
    """Transcripts are read without any live listing, so a harness with no
    enumeration concept does not stop the count."""
    import camp.launch.teardown_guard as guard

    ws = _workspace(tmp_path, "g", "ws")
    one = _Harness(transcripts=[_transcript(_UUID_A, ws)], enumerate_argv=())
    two = _Harness(transcripts=[_transcript(_UUID_B, ws)])

    transcripts = guard.gather_transcripts([one, two], env=_env(tmp_path))

    assert [t.session_id for t in transcripts] == [_UUID_A, _UUID_B]


def test_gather_transcripts_fails_closed_without_a_harness(tmp_path: Path) -> None:
    import camp.launch.teardown_guard as guard

    with pytest.raises(guard.EnumerationUnavailable):
        guard.gather_transcripts([], env=_env(tmp_path))


def test_gather_transcripts_fails_closed_on_an_unreadable_store(tmp_path: Path) -> None:
    import camp.launch.teardown_guard as guard

    with pytest.raises(guard.EnumerationUnavailable):
        guard.gather_transcripts([_Harness(transcripts=None)], env=_env(tmp_path))


def _write_transcript(projects: Path, session_id: str, cwd: Path, **extra: Any) -> None:
    import json

    d = projects / "proj"
    d.mkdir(parents=True, exist_ok=True)
    record = {"type": "user", "cwd": str(cwd), **extra}
    (d / f"{session_id}.jsonl").write_text(json.dumps(record) + "\n")


def test_a_real_claude_code_store_counts_the_lead_and_not_the_parked_teammate(
    tmp_path: Path,
) -> None:
    from trailhead.harness.claude_code import ClaudeCodeHarness

    ws = _workspace(tmp_path, "g", "ws")
    claude_dir = tmp_path / "claude"
    projects = claude_dir / "projects"
    _write_transcript(projects, _UUID_A, ws)
    _write_transcript(projects, _UUID_B, ws, teamName="the-team")
    harness_env = {"TRAILHEAD_CLAUDE_DIR": str(claude_dir)}

    transcripts = ClaudeCodeHarness().session_transcripts(env=harness_env)
    parked = _parked(ws, transcripts=transcripts, groups=[_group("g")], env=_env(tmp_path))

    assert [c.session_id for c in parked] == [_UUID_A]


# ---------------------------------------------------------------------------
# The refusal
# ---------------------------------------------------------------------------


def test_the_refusal_names_every_running_conversation_by_pid_command_and_cwd() -> None:
    from camp.launch.teardown_guard import render_running_block

    a = _proc(20, 10, cwd=_WS, argv=("claude",))
    b = _proc(21, 10, cwd=_WS + "/repo_a", argv=("node", "/x/@anthropic-ai/claude-code/cli.js"))

    rendered = render_running_block("ws", [a, b], group_name="g")

    assert "'ws'" in rendered
    assert "20" in rendered and "claude" in rendered and _WS in rendered
    assert "21" in rendered and _WS + "/repo_a" in rendered
    assert "--force" in rendered
    assert "camp stop ws --group g" in rendered
    assert "--group g" in rendered


def test_the_refusal_never_prints_a_conversations_arguments() -> None:
    from camp.launch.teardown_guard import render_running_block

    secret = _proc(20, 10, cwd=_WS, argv=("claude", "--api-key", "sk-live-secret"))

    assert "sk-live-secret" not in render_running_block("ws", [secret], group_name="g")


def test_the_refusal_escapes_a_control_character_in_a_cwd() -> None:
    """A cwd reaches camp from the process table; an embedded newline would
    turn one refusal line into two."""
    from camp.launch.teardown_guard import render_running_block

    claude = _proc(20, 10, cwd=_WS + "/evil\nx", argv=("claude",))

    rendered = render_running_block("ws", [claude], group_name="g")

    assert "evil\nx" not in rendered
    assert "\\x0a" in rendered


# ---------------------------------------------------------------------------
# Purity
# ---------------------------------------------------------------------------


def test_the_guard_module_neither_prints_nor_exits() -> None:
    """The module decides and renders; the CLI prints and exits."""
    source = (_PLUGIN_DIR / "camp" / "launch" / "teardown_guard.py").read_text(
        encoding="utf-8"
    )
    tree = ast.parse(source)
    called = {
        node.func.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    assert "print" not in called
    attrs = {
        f"{node.value.id}.{node.attr}"
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
    }
    assert "sys.exit" not in attrs
    assert "os.environ" not in attrs


# ---------------------------------------------------------------------------
# the store-keyed pool (cli.session integration)
# ---------------------------------------------------------------------------


class _AccountAwareHarness:
    """A harness stand-in whose transcripts differ per the bound account —
    read through the `env` binding `_addressable_harnesses` composes, never
    through a key the harness contract does not define."""

    name = "acctharness"

    def __init__(self, transcripts_by_account):
        self._by_account = transcripts_by_account

    def session_launch_env_unset(self):
        return []

    def session_launch_env_set(self, account, *, env=None):
        return {} if account is None else {"FAKE_STORE_KEY": account}

    def session_transcripts(self, workspace=None, *, env=None):
        return list(self._by_account.get((env or {}).get("FAKE_STORE_KEY"), []))



def test_a_session_in_the_second_declared_store_is_still_counted(
    tmp_path: Path, monkeypatch
) -> None:
    """The pinned regression: before the pool camp gathers
    was keyed by (harness, store), two groups sharing a harness collapsed to
    ONE queried store, so the guard never saw a session sitting in the
    account the collapse discarded — and removal proceeded over it. Feeding
    `_addressable_harnesses`'s own output into `gather_transcripts` proves the
    workspace is still recognized as blocked once both stores answer.
    """
    import camp.cli.session as cli_session
    import camp.launch.profile as profile
    import camp.launch.teardown_guard as guard

    ws = _workspace(tmp_path, "g", "ws")
    harness = _AccountAwareHarness({
        None: [],
        "/acct/b": [_transcript(_UUID_A, ws)],
    })
    monkeypatch.setattr(profile, "harness_for", lambda group: harness)

    groups = [
        {"group": {"name": "g1"}},
        {"group": {"name": "g2"}, "launch": {"account": "/acct/b"}},
    ]
    stores = cli_session._addressable_harnesses(groups, env={})

    transcripts = guard.gather_transcripts(stores, env={})
    parked = guard.parked_conversations(
        ws, transcripts=transcripts, groups=groups, env={}, now=_NOW
    )

    assert [c.session_id for c in parked] == [_UUID_A]


def test_a_session_in_the_default_store_is_still_counted_when_every_group_declares_an_account(
    tmp_path: Path, monkeypatch
) -> None:
    """The pinned regression: `_addressable_harnesses` only
    ever supplied the default (no-account) store when the group list was
    EMPTY. On a machine where every configured group declares an account —
    the case here, both `g1` and `g2` do — the default store never entered
    the pool at all, so a session running under it was invisible to
    the guard and a removal of the workspace it was rooted in would
    proceed without being blocked. Feeding `_addressable_harnesses`'s own
    output into `gather_transcripts` proves the default store is queried and the
    workspace is recognized as blocked.
    """
    import camp.cli.session as cli_session
    import camp.launch.profile as profile
    import camp.launch.teardown_guard as guard

    ws = _workspace(tmp_path, "g", "ws")
    harness = _AccountAwareHarness({
        None: [_transcript(_UUID_A, ws)],
        "/acct/a": [],
        "/acct/b": [],
    })
    monkeypatch.setattr(profile, "harness_for", lambda group: harness)

    groups = [
        {"group": {"name": "g1"}, "launch": {"account": "/acct/a"}},
        {"group": {"name": "g2"}, "launch": {"account": "/acct/b"}},
    ]
    stores = cli_session._addressable_harnesses(groups, env={})

    transcripts = guard.gather_transcripts(stores, env={})
    parked = guard.parked_conversations(
        ws, transcripts=transcripts, groups=groups, env={}, now=_NOW
    )

    assert [c.session_id for c in parked] == [_UUID_A]

