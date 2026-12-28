"""The interactive handoff: replaces this process, local or remote.

Local: the door's own outside-tmux handover (`door_argv`, ``tmux
attach-session -t =<derived name>``) — `=`-qualified through
:func:`camp.launch.tmux.target`, the one tmux invocation in camp that
bypasses the `Tmux` class itself (an interactive `exec`, which cannot go
through `subprocess.run`) but still routes its target through the seam's
own normalization. A session in this host's cmux server goes through
:func:`hand_over_to_cmux_row` instead: the app's row from a cmux terminal,
cmux's own text client from any other. Remote: one general builder,
:func:`remote_camp_argv`, composes ``ssh [-t] <destination> <camp_bin>
<camp args...>`` for any camp argument list and serves every cross-host verb
that hands this process over — the two door verbs with a terminal, attach
(:func:`remote_argv`, ``attach <ref> --group <group>``) and creation
(``new <slug> --group <group> [--dry-run]``), and ``status``, ``stop`` and
``remove`` without one, so their stdout stays apart from their stderr. It
carries the per-host camp
location the host declaration already holds and the group the operator's
own machine resolved the slug against — the far side has no group axis of
its own to resolve it from — and the same fixed connection options the
listing transport pins (``host/transport.py``) — non-interactive
authentication, strict host-identity checking, the connection timeout —
differing only by the terminal the door verbs request. The remote command reuses that
module's own quote-and-join (:func:`camp.host.transport.quote_and_join`),
never a second implementation of it: ssh joins trailing argv elements with
a space and hands the result to the far side's login shell, so an unquoted
argument is remote code execution.

This module never calls :func:`camp.host.transport.run_camp` — the listing
transport captures a remote invocation's output through an injected runner;
this handoff replaces the local process entirely and has no output to
capture.

The handoff itself is an injected seam (:data:`ExecSeam`, mirroring the
``Runner`` seam at ``host/transport.py:174`` and the ``Tmux`` seam at
``launch/tmux.py:120``) so it stays testable: a test substitutes a recorder
for the real ``os.execvp`` and asserts on the argv that would have been
exec'd, without the test process ever disappearing. What such a test can
never observe — by construction — is that the real exec actually replaces
the process image or that a pty genuinely reaches the far side; that half is
the operator's own attestation.

Security: like the listing transport, the assembled ssh argv carries every
forwarded argument — the slug, the group it resolved against, ``--dry-run``,
and the host's camp location — as plain command-line arguments, readable via
``ps`` by other local users on a multi-user machine. Every forwarded value
goes through the one quote-and-join, which quotes for a POSIX shell only; a
slug is therefore also refused locally (`cli/session.py`'s
`require_one_raw_slug`) when the far side's slug rule would refuse it.
"""
from __future__ import annotations

import os
import sys
from typing import Callable, Mapping, NoReturn, Sequence

from ..attach.prefix_warning import inside_cmux_terminal, inside_multiplexer, warn_if_nested
from ..launch.cmux import Cmux
from ..launch.recovery import printable_path
from ..launch.tmux import Tmux, server_start_dir, target
from .config import Host
from .transport import DEFAULT_CONNECT_TIMEOUT_SECONDS, quote_and_join

#: The injected exec seam. Production points this at :func:`default_exec_seam`
#: (``os.execvp``, never returning on success); a test substitutes a recorder.
ExecSeam = Callable[[Sequence[str]], None]


def door_argv(derived_name: str) -> list[str]:
    """argv for the door's outside-tmux handover: ``tmux attach-session -t
    =<derived_name>``.

    Composes the full ``attach-session`` subcommand name, matching the
    transcript ``docs/design/the-door-creates-or-connects-a-workspace-
    session.md``'s "Handing over the terminal" section pins, since it names
    both calls — ``attach-session`` and ``switch-client`` — by their full
    names side by side.

    ``derived_name`` must be the resolved workspace session's own derived
    name (:func:`~camp.launch.naming.workspace_session_name`) — never the
    harness's own session id.
    """
    return ["tmux", "attach-session", "-t", target(derived_name)]


def remote_camp_argv(
    host: Host,
    camp_args: Sequence[str],
    *,
    connect_timeout: float = DEFAULT_CONNECT_TIMEOUT_SECONDS,
    terminal: bool = True,
) -> list[str]:
    """argv for a remote camp invocation that takes over this process: ``ssh
    [-t] <dest> <camp_bin> <camp_args...>``, for any camp argument list.

    Mirrors :func:`camp.host.transport.run_camp`'s own ssh argv assembly —
    the same three fixed options (``BatchMode``, ``StrictHostKeyChecking``,
    ``ConnectTimeout``). *terminal* requests a pty (``-t``) for a verb whose
    far side the operator interacts with — a door into a tmux session. A pty
    merges the far side's stdout and stderr into one stream, so a verb whose
    stdout is read by something (the shellenv wrapper's ``cd`` after ``camp
    remove``, a script reading ``--json``) passes ``terminal=False`` and
    keeps the two streams apart. Either way ssh exits with the far side's
    own status. The remote command is composed by
    :func:`camp.host.transport.quote_and_join`, so every element of
    *camp_args* and the host's camp location reach the far side as one
    literal word each.
    """
    remote_command = quote_and_join(host.camp_bin, camp_args)
    return [
        "ssh",
        *(["-t"] if terminal else []),
        "-o", "BatchMode=yes",
        "-o", "StrictHostKeyChecking=yes",
        "-o", f"ConnectTimeout={connect_timeout:g}",
        host.ssh,
        remote_command,
    ]


def remote_argv(
    host: Host,
    ref: str,
    *,
    group: str,
    connect_timeout: float = DEFAULT_CONNECT_TIMEOUT_SECONDS,
) -> list[str]:
    """argv for the remote attach handoff: ``ssh -t <dest> <camp_bin> attach
    <ref> --group <group>``, via :func:`remote_camp_argv`.

    ``group`` is the name the operator's own machine already resolved the
    slug against (`cli/session.py`'s `_cmd_attach_host_cli`, via the same
    `_resolve_group_for_attach` a local attach uses) — the far side has no
    group axis of its own to resolve *ref* from, so the caller forwards the
    name it already has rather than leaving the far side to guess one from
    its own `$HOME`.
    """
    return remote_camp_argv(
        host, ["attach", ref, "--group", group], connect_timeout=connect_timeout
    )


def default_exec_seam(argv: Sequence[str]) -> None:
    """Actually replace this process with ``argv``. Never returns on success."""
    os.execvp(argv[0], list(argv))


def handoff(argv: Sequence[str], *, exec_seam: ExecSeam = default_exec_seam) -> None:
    """Flush this process's output, then hand it to ``argv`` via ``exec_seam``.

    The flush matters because exec replaces process memory rather than
    draining it — anything printed and not yet flushed (a prefix-conflict
    warning printed just before handoff, among others) is silently lost.

    A failure to start ``argv[0]`` (``FileNotFoundError``, an ``OSError``
    subclass) is camp's own refusal, not a traceback: ``camp: <message>`` on
    stderr, exit 1 — the same shape every other process-start site in the
    repo produces (``provision/tasks.py``'s ``_run_argv``, ``spine.py``'s
    ``_die``).
    """
    sys.stdout.flush()
    sys.stderr.flush()
    try:
        exec_seam(argv)
    except OSError as exc:
        print(f"camp: {exc}", file=sys.stderr)
        sys.exit(1)


def hand_over_to_session(
    tmux: Tmux, derived_name: str, *, env: Mapping[str, str]
) -> NoReturn:
    """Give this terminal to the workspace session *derived_name* and end the
    invocation — the door's handover, shared by `camp attach` and `camp new`.

    Two arms on two different seams, chosen by whether the caller is already
    inside tmux (``TMUX`` set, per
    :func:`camp.attach.prefix_warning.inside_multiplexer`) — see
    ``docs/design/the-door-creates-or-connects-a-workspace-session.md``'s
    "Handing over the terminal". Outside tmux, the door hands off through the
    exec seam, which blocks for the session's life and never returns on
    success. Inside tmux, it runs ``switch-client`` through the ordinary
    :class:`~camp.launch.tmux.Tmux` seam instead — never exec'd, because
    ``switch-client`` returns immediately and an exec'd one would tear down
    the calling pane, and often the whole source session, rather than moving
    the client — and exits on that call's own result, treating a tmux that
    could not be asked at all (``None``) as a failure. A nonzero result
    prints tmux's own stderr before exiting: the operator's terminal is
    still attached to the SOURCE session at this point, so this is the only
    place camp can say why the switch failed.

    The exec arm runs from :func:`camp.launch.tmux.server_start_dir`, not
    this process's cwd: ``tmux attach-session`` starts a server when none is
    running (so a tmux.conf ``new-session`` line can create sessions) and that
    server takes the client's cwd, which must outlive every workspace — on
    tmux 3.7c a deleted server cwd overrides ``-c`` for every later pane. The
    chdir is undone if the exec seam returns.

    Never returns: the exec arm's fall-through only runs when a test's
    injected exec seam returns instead of replacing the process, and even
    then the invocation must end here rather than falling back into the
    caller's remaining branches.
    """
    if inside_multiplexer(env):
        switched = tmux.switch_client(derived_name)
        if switched is None:
            sys.exit(1)
        stderr = (switched.stderr or "").strip()
        if switched.returncode != 0 and stderr:
            print(printable_path(stderr), file=sys.stderr)
        sys.exit(switched.returncode)

    start_dir = server_start_dir(env)
    try:
        previous = os.getcwd()
    except OSError:
        previous = None
    os.chdir(start_dir)
    try:
        handoff(door_argv(derived_name))
    finally:
        if previous is not None:
            os.chdir(previous)
    sys.exit(0)


def hand_over_to_cmux_row(cmux: Cmux, row: str, *, env: Mapping[str, str]) -> NoReturn:
    """Show the cmux session *row* to the operator and end the invocation —
    the door's handover for a session that lives in cmux.

    Both arms start by focusing the row in this host's cmux server. When cmux
    refuses, or cannot be asked, that is the end: its own words on stderr and
    a nonzero exit.

    From a cmux terminal (:func:`camp.attach.prefix_warning.inside_cmux_terminal`)
    the focus is the whole handover: it switches the app to the row, and the
    session is never opened inside the current terminal. From any other
    terminal the process then becomes cmux's own text client
    (:meth:`~camp.launch.cmux.Cmux.text_client_argv`), which opens on the
    focused row; without the focus it would open on whichever row was focused
    last. Text clients already attached keep the row they show. Detaching
    from the client returns to the shell and leaves the session running. In a
    tmux pane the client nests inside tmux, so the prefix warning comes first.

    Which terminal this is gets settled before the focus: in tmux the answer
    is the client last used, and switching the app's row can make a cmux tab
    showing the same tmux session count as used.
    """
    in_cmux = inside_cmux_terminal(dict(env))
    done, why = cmux.focus(row)
    if done is None:
        print(printable_path(f"camp: could not switch cmux to {row} — {why}"), file=sys.stderr)
        sys.exit(1)
    if done.returncode != 0:
        print(printable_path(f"camp: {Cmux.failure_text(done)}"), file=sys.stderr)
        sys.exit(done.returncode)
    if not in_cmux:
        warn_if_nested(dict(env))
        handoff(cmux.text_client_argv())
    sys.exit(0)
