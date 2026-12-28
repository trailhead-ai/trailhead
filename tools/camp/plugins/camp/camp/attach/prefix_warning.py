"""What the operator's own terminal is: the nested-multiplexer
prefix-conflict warning, and whether that terminal is a cmux one.

`camp attach` hands the operator's terminal to `tmux attach`. If the operator
is already inside a tmux session — indicated by the ``TMUX`` environment
variable tmux itself sets in every pane it starts — attaching nests a second
tmux inside the first, and the nested session's key prefix (default
``C-b``) will conflict with the outer one's: a prefix keystroke reaches
whichever tmux owns the front-most pane, not necessarily the one the
operator meant. This is not an error — nesting is a legitimate, sometimes
deliberate, workflow — so the response is a notice on stderr, never a
refusal: it does not change the exit status and never prevents the handoff.

The decision is made from the *operator's own* environment, read once,
locally, before any handoff. It is never made from a remote target's
environment: `camp attach --host` and `-a` still hand this module the
operator's own local environment, because the thing that would conflict is
the local terminal's outer tmux, not anything the target machine runs. The
target's own `TMUX` (if it happens to be set on that machine, e.g. because
the operator left a stray session running there) is irrelevant to whether
attaching from *here* nests inside a multiplexer already wrapping *this*
terminal, and the warning has no path to reach it at all: it takes exactly
one environment mapping and consults exactly one key in it.

Whether the terminal is a cmux one (:func:`inside_cmux_terminal`) is also a
local question, but inside tmux the caller's environment cannot answer it: a
pane inherits the environment of whatever started the tmux server, not of
the terminal showing it. There the answer comes from the attached tmux client,
which the operator's terminal did start.
"""

from __future__ import annotations

import os
import sys

from ..launch.tmux import Tmux
from ..launch.workspace_processes import ProcessTableUnreadable, started_with_variable

#: Set by cmux in every terminal it starts, and inherited by what runs there.
_CMUX_TERMINAL_ENV_VAR = "CMUX_TUI_TERMINAL_ID"

#: Set by tmux in every pane it starts. Its presence is the standard signal
#: that the calling process is already running inside a tmux session.
_MULTIPLEXER_ENV_VAR = "TMUX"

MESSAGE = (
    "camp: attaching from inside a tmux session — the nested session's key "
    "prefix may conflict with this one's."
)


def inside_multiplexer(env: dict[str, str] | None = None) -> bool:
    """Whether *env* (defaulting to ``os.environ``) indicates the caller is
    already inside a tmux session.

    Args:
        env: Override for the environment consulted (for hermetic tests).
             Defaults to ``os.environ`` — always the operator's own local
             process environment, never a remote target's.
    """
    if env is None:
        env = os.environ
    return bool(env.get(_MULTIPLEXER_ENV_VAR))


def _own_terminal() -> str | None:
    """The terminal device this process runs on, or ``None`` when none of its
    standard streams names one. A stream reopened from ``/dev/tty`` goes by
    that name, which does not say which terminal it is."""
    for fd in (0, 1, 2):
        try:
            name = os.ttyname(fd)
        except OSError:
            continue
        if name != "/dev/tty":
            return name
    return None


def inside_cmux_terminal(env: dict[str, str] | None = None) -> bool:
    """Whether the terminal the operator is looking at is a cmux terminal — the
    case where opening a cmux session switches the app to its row rather than
    taking over this terminal.

    Outside tmux, *env* (defaulting to ``os.environ``) says so. Inside tmux,
    the environment of the client showing this pane does. When that cannot be
    learned (no client is attached, its environment is unreadable, or this
    terminal only inherited tmux's variables and is not a pane), *env* is the
    best answer left. A client that itself runs in another tmux's pane
    is taken at its word, so its answer is that outer server's.
    """
    if env is None:
        env = os.environ
    if inside_multiplexer(env):
        # A popup has a terminal of its own that is no pane's, and no pane id.
        terminal = _own_terminal() if env.get("TMUX_PANE") else None
        client = Tmux().current_client_pid(terminal)
        if client is not None:
            try:
                return started_with_variable(client, _CMUX_TERMINAL_ENV_VAR)
            except ProcessTableUnreadable:
                pass
    return bool(env.get(_CMUX_TERMINAL_ENV_VAR))


def warn_if_nested(env: dict[str, str] | None = None) -> None:
    """Print the prefix-conflict warning to stderr if `inside_multiplexer`.

    A no-op otherwise. Never raises, never touches the exit status, and
    performs no handoff of its own — the caller emits this before handing
    off, not instead of it.
    """
    if inside_multiplexer(env):
        print(MESSAGE, file=sys.stderr)
