"""Which backend a host's camp sessions live in, and the one door over both.

Each host names its session backend in its own hosts.toml
(:func:`camp.host.config.session_backend`): tmux, the default, or cmux. This
module is the one place that turns that setting into the door camp's two
session-opening verbs (`camp attach`, `camp new`) go through, and into the
matching handover.

On a host using tmux nothing changes: the door is
:func:`~camp.launch.workspace_session.create_or_connect_workspace_session` and
the handover :func:`~camp.host.handoff.hand_over_to_session`, exactly as
before.

On a host switched to cmux a session may live in either backend: one started
before the switch keeps running in tmux until it ends (running tmux sessions
are not migrated). So tmux is asked first, and a session still running there
is opened there. Only a session tmux does not have — including when tmux is
not installed or not answering on a host that has moved off it — is opened
in cmux, as the row ``<group>/<slug>@<host>``, where ``<host>`` is this host's
``self_name`` (its short hostname when it declares none).

`camp stop` and `camp remove` find the session to stop the same way
(:func:`session_to_stop`): in tmux when tmux has it, else, on a host switched
to cmux, as that row.
"""

from __future__ import annotations

import shutil
import socket
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Mapping, NoReturn

from ..host.config import HostConfigError, self_host_name, session_backend
from . import workspace_session
from .cmux import Cmux, row_name
from .naming import workspace_session_name

if TYPE_CHECKING:
    from .tmux import Tmux
    from .workspace_session import DoorProbe

TMUX = "tmux"
CMUX = "cmux"


def local_host_name(env: Mapping[str, str] | None = None) -> str:
    """This host's name in a row name: its declared ``self_name``, else its
    short hostname."""
    declared = self_host_name(dict(env) if env is not None else None)
    if declared:
        return declared
    return socket.gethostname().split(".")[0].lower()


@dataclass(frozen=True)
class OpenedSession:
    """One pass through the door: the probe, and the backend it reached the
    session in (``cmux`` is set only for a cmux session)."""

    probe: "DoorProbe"
    backend: str
    cmux: Cmux | None = None


def open_workspace_session(
    group_name: str,
    slug: str,
    workspace_dir: Path,
    *,
    env: Mapping[str, str] | None,
    tmux: "Tmux",
    harness=None,
    group: dict | None,
) -> OpenedSession:
    """Create, connect or resurrect the workspace's session in this host's
    backend.

    A hosts.toml camp cannot read still connects to a session running in
    tmux, as camp did before it read the backend there; with no such session
    it refuses, naming the file, rather than guessing which backend to create
    the session in.
    """
    from .workspace_session import DoorProbe, DoorState

    env_dict = dict(env) if env is not None else None
    tmux_name = workspace_session_name(group_name, slug)
    try:
        setting = session_backend(env_dict)
        host = local_host_name(env_dict) if setting.kind == CMUX else None
    except HostConfigError as exc:
        if tmux.has_session(tmux_name):
            setting, host = None, None
        else:
            return OpenedSession(
                DoorProbe(
                    DoorState.CREATE_REFUSED,
                    tmux_name,
                    reason=f"cannot tell which backend opens {tmux_name} — {exc}",
                ),
                TMUX,
            )

    def in_tmux() -> OpenedSession:
        return OpenedSession(
            workspace_session.create_or_connect_workspace_session(
                group_name, slug, workspace_dir, env=env, tmux=tmux, harness=harness, group=group
            ),
            TMUX,
        )

    if setting is None or setting.kind == TMUX:
        return in_tmux()
    if tmux.has_session(tmux_name):
        return in_tmux()

    cmux = Cmux(setting.cmux_bin)
    probe = workspace_session.create_or_connect_cmux_session(
        group_name,
        slug,
        workspace_dir,
        row=row_name(group_name, slug, host),
        env=env,
        cmux=cmux,
        harness=harness,
        group=group,
    )
    return OpenedSession(probe, CMUX, cmux)


class BackendUnknown(Exception):
    """camp cannot tell which backend holds the session: hosts.toml cannot be
    read and tmux does not have it."""


@dataclass(frozen=True)
class StopTarget:
    """Where the session to stop lives: ``name`` is its tmux session name,
    or its cmux row name when ``cmux`` is set."""

    backend: str
    name: str
    cmux: Cmux | None = None


def session_to_stop(
    group_name: str,
    slug: str,
    *,
    env: Mapping[str, str] | None,
    tmux: "Tmux",
    which: Callable[[str], str | None] = shutil.which,
) -> StopTarget:
    """The workspace's session as a stop must find it: in tmux whenever tmux
    has it — on a host switched to cmux too, where a session started before
    the switch keeps running in tmux — and otherwise, on a host switched to
    cmux, its row ``<group>/<slug>@<host>``. A tmux that is installed but
    did not answer might still hold the session, so that raises
    :class:`BackendUnknown`; with no tmux installed (*which* finds none) no
    session can be running there.

    With no config directory to resolve there is no hosts.toml to name cmux,
    so the session is in tmux, as the listing reads it. A hosts.toml camp
    cannot read still finds a session running in tmux; with none there it
    raises :class:`BackendUnknown`, naming the file, rather than guess the
    session is not running.
    """
    from trailhead.paths import PathResolutionError

    env_dict = dict(env) if env is not None else None
    tmux_name = workspace_session_name(group_name, slug)
    try:
        setting = session_backend(env_dict)
        host = local_host_name(env_dict) if setting.kind == CMUX else None
    except PathResolutionError:
        return StopTarget(TMUX, tmux_name)
    except HostConfigError as exc:
        if tmux.has_session(tmux_name):
            return StopTarget(TMUX, tmux_name)
        raise BackendUnknown(f"cannot tell which backend holds {tmux_name} — {exc}") from exc
    if setting.kind == TMUX:
        return StopTarget(TMUX, tmux_name)
    in_tmux = tmux.has_session(tmux_name)
    if in_tmux:
        return StopTarget(TMUX, tmux_name)
    if in_tmux is None and which("tmux") is not None:
        raise BackendUnknown(
            f"tmux did not answer for {tmux_name}, so camp cannot tell whether the session "
            "still runs in tmux or is a cmux row"
        )
    return StopTarget(CMUX, row_name(group_name, slug, host), Cmux(setting.cmux_bin))


def hand_over(opened: OpenedSession, *, tmux: "Tmux", env: Mapping[str, str]) -> NoReturn:
    """Hand the opened session to the operator, in its own backend's way."""
    from ..host.handoff import hand_over_to_cmux_row, hand_over_to_session

    if opened.cmux is not None:
        hand_over_to_cmux_row(opened.cmux, opened.probe.session_name, env=env)
    hand_over_to_session(tmux, opened.probe.session_name, env=env)
