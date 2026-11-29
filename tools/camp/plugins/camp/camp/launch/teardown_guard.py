"""The `camp rm` session guard, and the pool gatherer `camp transfer` reads.

`camp rm` refuses for one session reason: a Claude conversation is RUNNING,
in tmux or not, rooted at or under the workspace being removed. Removing the
workspace would kill it, and the operator did not say to (`--force` says so).
A PARKED conversation — a transcript with nothing running — never blocks: it
is finished work, and blocking on it made the guard fire on nearly every
workspace ever used, which teaches the operator to type `--force` and so
skips the protections that matter. :func:`parked_conversations` counts them
so the removal can say how many it discards.

DERIVED, NOT STORED. Nothing is written when a conversation starts or stops.
The answer comes from the process table (:func:`running_conversations`) each
time, so there is no second answer to disagree with the first.

The caller is never a blocker: the process running `camp rm` and its ancestors
(`caller_lineage`, the same set the kill step spares) are excluded, because a
Claude session removing its own workspace is ending the work deliberately.

A RUNNING CONVERSATION is a process that is both: rooted — its working
directory is at or under the workspace; and a Claude process — argv[0]'s
basename is `claude`, or an argv token names the Claude Code package
(`@anthropic-ai/claude-code`) or its versioned install directory
(`/claude/versions/`). Whether it runs under a tmux server does not matter: a
conversation started from a plain terminal is every bit as lost when the
workspace goes. The subtree rule is containment and nothing else: a group's `[harness] cwd`
routinely roots a launch at a member repo, which is every bit as lost when the
workspace goes.

FAIL CLOSED. When camp cannot read the process table, or cannot read the working
directory of a Claude process (:func:`unlocatable_conversations`), it does not
know whether a conversation is running here, so the caller refuses and names
`--force`;
"could not tell" is never read as "nothing running" on a destructive,
irreversible surface. `--force` remains the operator's override — the guard is
here so the destruction is chosen, not so it is impossible.

The pool gatherer (:func:`gather_pool`) is a separate seam: it reads every
harness's transcripts and live-session listing for `camp transfer`, with no
permissive branch — a nonzero exit is not "no sessions" (the listing command has
no documented exit-code contract), and a binary missing from PATH is a claim
about the caller's environment, not the machine. Every way the probe can fail
to produce a parsed listing is :class:`EnumerationUnavailable`.
"""

from __future__ import annotations

import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any, Collection, Iterable, Mapping, Sequence

from .recovery import SessionCandidate, printable_path, session_candidates
from .workspace_processes import Proc, path_under

#: The live probe's ceiling. A harness that has not answered by now has not
#: answered at all, and a `camp rm` that hangs on the question is its own
#: failure mode.
PROBE_TIMEOUT_SECONDS = 10.0

_CLAUDE_TOKENS = ("@anthropic-ai/claude-code", "/claude/versions/")


class EnumerationUnavailable(Exception):
    """Camp could not answer whether sessions are rooted in the workspace."""


def gather_pool(
    harnesses: Sequence[Any],
    *,
    env: Mapping[str, str],
) -> tuple[list, list]:
    """Read (transcripts, live records) from every *harness*, or fail closed.

    Both halves are required from every harness. Unlike the resume path — where
    a narrowed pool costs the operator a candidate and nothing more — a half
    camp could not read here is a session it cannot see, and an unseen session
    is exactly what this guard exists to refuse on.
    """
    if not harnesses:
        raise EnumerationUnavailable(
            "camp cannot name a harness for any configured group, so it cannot "
            "tell whether any session is still rooted in this workspace"
        )

    transcripts: list = []
    live: list = []
    for harness in harnesses:
        transcripts.extend(_probe_transcripts(harness, env))
        live.extend(_probe_live(harness, env))
    return transcripts, live


def gather_transcripts(harnesses: Sequence[Any], *, env: Mapping[str, str]) -> list:
    """Every transcript of every *harness*, or fail closed.

    The transcript half of :func:`gather_pool`, for a caller that has no use for
    the live listing.
    """
    if not harnesses:
        raise EnumerationUnavailable(
            "camp cannot name a harness for any configured group, so it cannot "
            "read any session transcripts"
        )
    transcripts: list = []
    for harness in harnesses:
        transcripts.extend(_probe_transcripts(harness, env))
    return transcripts


def _probe_transcripts(harness, env: Mapping[str, str]) -> list:
    try:
        rows = harness.session_transcripts(env=dict(env))
    except Exception as exc:  # noqa: BLE001 — an unreadable store is unknown, not empty
        raise EnumerationUnavailable(
            f"camp could not read the session transcripts of harness "
            f"{_display_name(harness)}: {exc}"
        ) from exc
    if rows is None:
        raise EnumerationUnavailable(
            f"harness {_display_name(harness)} keeps no session transcripts camp "
            "can read, so camp cannot tell which of its sessions are recoverable"
        )
    return list(rows)


def _probe_live(harness, env: Mapping[str, str]) -> list:
    argv = harness.session_enumerate(None)
    if not argv:
        raise EnumerationUnavailable(
            f"harness {_display_name(harness)} has no way to report its live "
            "sessions, so camp cannot tell whether one is running here"
        )
    # A `camp.launch.profile.HarnessStore` carries the environment ITS store's
    # queries must run under (`.env`) — the same binding `_probe_transcripts`
    # already gets for free through `session_transcripts`'s override. This is
    # the live probe's half of that: without reading `.env` here, every store
    # would be probed under the one shared *env* the caller passed in, so a
    # session running right now under a SECOND declared account would never
    # be seen. A bare `Harness` with no `.env` (every other caller of this
    # module) falls back to *env* unchanged.
    store_env = getattr(harness, "env", env)
    try:
        completed = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            env=dict(store_env),
            timeout=PROBE_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise EnumerationUnavailable(
            f"camp could not ask harness {_display_name(harness)} which sessions "
            f"are live: {exc}"
        ) from exc
    if completed.returncode != 0:
        raise EnumerationUnavailable(
            f"harness {_display_name(harness)}'s live session listing exited "
            f"{completed.returncode}, so camp does not know what is running here"
        )
    try:
        return list(harness.parse_session_list(completed.stdout))
    except Exception as exc:  # noqa: BLE001 — an unparsable answer is no answer
        raise EnumerationUnavailable(
            f"camp could not read harness {_display_name(harness)}'s live session "
            f"listing: {exc}"
        ) from exc


def _display_name(harness) -> str:
    return getattr(harness, "name", None) or type(harness).__name__


def is_claude(proc: Proc) -> bool:
    if proc.argv and Path(proc.argv[0]).name == "claude":
        return True
    return any(token in arg for arg in proc.argv for token in _CLAUDE_TOKENS)


def running_conversations(
    workspace: Path | str, table: Sequence[Proc], *, spared: Collection[int] = ()
) -> list[Proc]:
    """Every Claude process in *table* rooted at or under *workspace*, except
    the pids in *spared* (the caller's lineage: see
    :func:`~camp.launch.workspace_processes.caller_lineage`)."""
    root = Path(workspace)
    resolved = root.resolve()
    return [
        p
        for p in table
        if p.pid not in spared
        and p.cwd is not None
        and (path_under(p.cwd, root) or path_under(p.cwd, resolved))
        and is_claude(p)
    ]


def unlocatable_conversations(
    table: Sequence[Proc], *, spared: Collection[int] = ()
) -> list[Proc]:
    """Every Claude process in *table* whose working directory camp could not
    read, so it cannot tell whether it is rooted in a workspace, except the pids
    in *spared*."""
    return [p for p in table if p.pid not in spared and p.cwd is None and is_claude(p)]


def parked_conversations(
    workspace: Path | str,
    *,
    transcripts: Iterable[Any] | None,
    groups: Iterable[dict[str, Any]],
    env: Mapping[str, str],
    now: datetime | None = None,
) -> tuple[SessionCandidate, ...]:
    """Every recoverable transcript rooted at or under *workspace*.

    ``None`` is the unanswerable case and raises :class:`EnumerationUnavailable`;
    it is never read as an empty pool. A candidate whose root camp could not
    read, whose root is already gone, or that the harness reports as not
    resumable is not counted: there is nothing there the operator could resume.
    """
    if transcripts is None:
        raise EnumerationUnavailable(
            "camp could not enumerate this harness's transcripts, so it cannot "
            "count the conversations parked in this workspace"
        )

    root = Path(workspace).resolve()
    return tuple(
        candidate
        for candidate in session_candidates(
            transcripts=transcripts,
            live_records=[],
            groups=groups,
            env=env,
            now=now,
        )
        if candidate.resumable and _rooted_in(candidate, root)
    )


def _rooted_in(candidate: SessionCandidate, workspace: Path) -> bool:
    if candidate.root is None or candidate.root_missing:
        return False
    resolved = candidate.root.resolve()
    return resolved == workspace or resolved.is_relative_to(workspace)


def render_unlocatable_block(slug: str, procs: Sequence[Proc], *, group_name: str) -> str:
    """Render the refusal for Claude processes whose cwd camp could not read."""
    lines = [
        f"camp remove: camp could not read the working directory of {len(procs)} Claude "
        f"process(es), so it cannot tell whether any is in workspace {slug!r}:"
    ]
    for proc in procs:
        lines.append(f"  pid {proc.pid}  {proc.comm}")
    lines.append(
        f"  re-run `camp remove {slug} --group {group_name} --force` to remove the workspace anyway"
    )
    return "\n".join(printable_path(line) for line in lines)


def render_running_block(slug: str, running: Sequence[Proc], *, group_name: str) -> str:
    """Render the refusal, naming every running conversation the removal would kill.

    Each row carries pid, command name and cwd — never the arguments, which
    can hold credentials. Every line goes through :func:`printable_path`, so a
    control character in a cwd cannot split one row into two.
    """
    count = len(running)
    noun = "conversation" if count == 1 else "conversations"
    them = "it" if count == 1 else "them"
    lines = [
        f"camp remove: workspace {slug!r} has {count} Claude {noun} running; "
        f"removing it would kill {them}:"
    ]
    for proc in running:
        lines.append(f"  pid {proc.pid}  {proc.comm}  {proc.cwd}")
    lines.append(
        f"  stop {them} first with `camp stop {slug} --group {group_name}`, or "
        f"re-run `camp remove {slug} --group {group_name} --force` to kill "
        f"{them} and remove the workspace"
    )
    return "\n".join(printable_path(line) for line in lines)
