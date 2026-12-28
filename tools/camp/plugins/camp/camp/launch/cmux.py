"""The cmux seam: camp's one way to drive a host's own cmux server.

On a host whose hosts.toml names ``session_backend = "cmux"``, a camp workspace
session is one cmux workspace — one sidebar row — in that host's own cmux
server, named ``<group>/<slug>@<host>`` (:func:`row_name`). This module does for
those rows the jobs :mod:`camp.launch.tmux` does for tmux sessions: create one
(with its environment stated), check whether one exists, list them, switch the
app to one, and close one.

A row IS the session only while it carries exactly the session's name: camp
finds it by that exact name, so a row the operator renamed is no longer the
session. camp never moves a row once it exists — no command here places,
groups, pins or reorders one — so a row the operator put in one of their own
sidebar groups stays there.

The same three answers as the tmux seam: a session is present, absent, or
cmux did not answer (:data:`None` from :meth:`Cmux.has_session`). A server
with nothing running at its socket is "did not answer": on a host switched to
cmux the server is expected to be up, and camp does not start one.

Every call goes through one argv, ``[<cmux_bin>, *args]``, run with
``subprocess.run`` and a timeout; the runner is injectable for tests. When the
server's socket is not where cmux would look from this shell, ``--socket`` names
it ahead of the arguments (:func:`socket_args`). The one
command camp does not run here is the text client
(:meth:`Cmux.text_client_argv`), which the handover execs in camp's place.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Collection, Mapping, Sequence

from .session import SessionEnvironment

#: Budget for a read or a focus; a create gets the wider
#: :data:`CMUX_CREATE_TIMEOUT_SECONDS` because it starts a shell.
CMUX_TIMEOUT_SECONDS = 5.0
CMUX_CREATE_TIMEOUT_SECONDS = 30.0

#: The variable cmux sets in each terminal it runs to that terminal's id. It is
#: inherited, so it can be missing or name another terminal (a tmux server keeps
#: the one it was started with): it can say camp runs inside a terminal, never
#: that it does not.
CALLER_TERMINAL_ENV = "CMUX_TUI_TERMINAL_ID"

#: The states in which cmux still lists a terminal whose process has ended.
_ENDED_LIFECYCLES = frozenset({"exited", "tombstoned"})

#: What cmux says of a terminal with nothing running in it.
_NO_PROCESS = "no live child process"

#: The ``env`` that states a new terminal's environment. Absolute, so the
#: answer does not depend on the cmux server's own PATH.
_ENV_BIN = "/usr/bin/env"

Runner = Callable[..., subprocess.CompletedProcess]


def socket_args(env: Mapping[str, str]) -> list[str]:
    """``["--socket", <path>]`` when this user's cmux server is not where cmux
    looks from a shell with *env*; else ``[]``, leaving the choice to cmux.

    cmux keeps its default session's socket in ``cmux-tui-<uid>`` under
    ``XDG_RUNTIME_DIR``, else ``TMPDIR``, else ``/tmp``, read from the
    environment of each process. A server started without a login's variables
    (by a remote cmux app, say) and an ssh login that has them therefore
    disagree, and cmux says no session is running. So when nothing is at the
    path cmux would use, camp looks in the other places a server of this user
    could have put it. Only a socket this user owns counts: ``/tmp`` is shared,
    and another user could put one there.

    A shell that names its socket in ``CMUX_TUI_SOCKET`` is left alone.
    """
    if env.get("CMUX_TUI_SOCKET"):
        return []
    uid = os.getuid()
    named = [d for d in (env.get("XDG_RUNTIME_DIR"), env.get("TMPDIR")) if d]
    default, *others = [
        Path(d) / f"cmux-tui-{uid}" / "main.sock" for d in (*named, "/tmp", f"/run/user/{uid}")
    ]
    if default.exists():
        return []
    for candidate in others:
        try:
            if candidate.lstat().st_uid == uid:
                return ["--socket", str(candidate)]
        except OSError:
            continue
    return []


def row_name(group_name: str, slug: str, host: str) -> str:
    """The sidebar row name of the session for *slug* in *group_name* on *host*."""
    return f"{group_name}/{slug}@{host}"


@dataclass(frozen=True)
class CmuxRow:
    """One cmux workspace: its id and its name."""

    id: str
    name: str


def terminal_argv(session_env: SessionEnvironment, env: Mapping[str, str]) -> list[str] | None:
    """The command a new session's terminal runs, so it starts with
    *session_env* stated: ``env -u <removal>... <name>=<value>... <shell> -l``.

    ``None`` when *session_env* states nothing: the terminal then runs cmux's
    own default shell. Only the names *session_env* removes are removed, so
    the ``CMUX_TUI_*`` variables cmux gives the terminal — which carry
    Claude's status to the row — always reach it.
    """
    if not session_env.removals and not session_env.assignments:
        return None
    argv = [_ENV_BIN]
    for name in session_env.removals:
        argv += ["-u", name]
    argv += [f"{name}={value}" for name, value in session_env.assignments]
    argv += [env.get("SHELL") or "/bin/sh", "-l"]
    return argv


class Cmux:
    """One host's cmux server, driven through its command line *binary*."""

    def __init__(
        self,
        binary: str,
        *,
        timeout: float = CMUX_TIMEOUT_SECONDS,
        runner: Runner = subprocess.run,
    ) -> None:
        self.binary = binary
        self.timeout = timeout
        self._runner = runner

    # -- the one call path -------------------------------------------------

    def _call(self, args: Sequence[str], *, timeout: float | None = None) -> subprocess.CompletedProcess:
        """Run cmux; raises ``OSError`` / ``subprocess.TimeoutExpired``."""
        return self._runner(
            [self.binary, *socket_args(os.environ), *args],
            capture_output=True,
            text=True,
            timeout=timeout if timeout is not None else self.timeout,
        )

    def _ask(self, args: Sequence[str]) -> tuple[subprocess.CompletedProcess | None, str | None]:
        """Run cmux; ``(None, why)`` when it could not be asked at all."""
        try:
            return self._call(args), None
        except (OSError, subprocess.TimeoutExpired) as exc:
            return None, str(exc)

    @staticmethod
    def failure_text(done: subprocess.CompletedProcess) -> str:
        """cmux's own words for a refused call: its error message when it
        printed its JSON error shape, else its output, else its exit code."""
        text = (done.stderr or "").strip() or (done.stdout or "").strip()
        try:
            message = json.loads(text).get("message")
        except (ValueError, AttributeError):
            message = None
        return message or text or f"cmux exited {done.returncode}"

    # -- reads -------------------------------------------------------------

    def _rows(self, args: Sequence[str]) -> tuple[list[CmuxRow] | None, str | None]:
        done, why = self._ask(["workspace", "list", *args, "--json"])
        if done is None:
            return None, why
        if done.returncode != 0:
            return None, self.failure_text(done)
        try:
            raw = json.loads(done.stdout or "[]")
            return [CmuxRow(id=str(r["id"]), name=str(r["name"])) for r in raw], None
        except (ValueError, KeyError, TypeError) as exc:
            return None, f"cmux answered something camp cannot read — {exc}"

    def list_sessions(self) -> list[CmuxRow] | None:
        """Every row in this server, or ``None`` when cmux did not answer."""
        rows, _why = self._rows([])
        return rows

    def tab_counts(self) -> tuple[dict[str, int] | None, str | None]:
        """Every row's name mapped to its tab count, or ``(None, why)`` when
        cmux did not answer. Where two rows share a name, the first one cmux
        lists is the one counted — the same row :meth:`find` acts on."""
        done, why = self._ask(["workspace", "list", "--tree", "--json"])
        if done is None:
            return None, why
        if done.returncode != 0:
            return None, self.failure_text(done)
        try:
            counts: dict[str, int] = {}
            for row in json.loads(done.stdout or "[]"):
                counts.setdefault(
                    str(row["name"]), sum(len(pane.get("tabs", [])) for pane in row.get("panes", []))
                )
            return counts, None
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            return None, f"cmux answered something camp cannot read — {exc}"

    def find(self, name: str) -> tuple[list[CmuxRow] | None, str | None]:
        """The rows named exactly *name*, or ``(None, why)`` when cmux did not answer."""
        rows, why = self._rows(["--name", name])
        if rows is None:
            return None, why
        return [r for r in rows if r.name == name], None

    def has_session_with_reason(self, name: str) -> tuple[bool | None, str | None]:
        """Whether a row named exactly *name* exists; ``None`` with cmux's
        reason when it did not answer."""
        rows, why = self.find(name)
        if rows is None:
            return None, why
        return bool(rows), None

    def has_session(self, name: str) -> bool | None:
        present, _why = self.has_session_with_reason(name)
        return present

    # -- changes -----------------------------------------------------------

    def new_session(
        self, name: str, *, cwd: Path, argv: Sequence[str] | None
    ) -> subprocess.CompletedProcess:
        """Create the row *name*: one workspace holding one terminal rooted at
        *cwd*, running *argv* (or cmux's default shell when ``None``). Placed
        where cmux puts new rows, never focused.

        Raises ``OSError`` / ``subprocess.TimeoutExpired`` like the tmux seam's
        create, so the door can report why.
        """
        args = ["workspace", "create", "--name", name, "--cwd", str(cwd), "--json"]
        if argv:
            args += ["--", *argv]
        return self._call(args, timeout=CMUX_CREATE_TIMEOUT_SECONDS)

    def _on_row(self, name: str, verb: Sequence[str]) -> tuple[subprocess.CompletedProcess | None, str | None]:
        """Run ``workspace <id> <verb>`` on the one row named *name*, by id, so
        a name cmux would read as an id or a command word cannot misroute."""
        rows, why = self.find(name)
        if rows is None:
            return None, why
        if not rows:
            return None, f"no cmux row is named {name}"
        return self._ask(["workspace", rows[0].id, *verb])

    def focus(self, name: str) -> tuple[subprocess.CompletedProcess | None, str | None]:
        """Focus the row *name* in this server: the cmux app on this host
        switches to it, and the next text client to attach opens on it."""
        return self._on_row(name, ["focus"])

    def text_client_argv(self) -> list[str]:
        """The command that shows this server in the current terminal: cmux's
        own text client. It takes no row to open; a new client opens on the
        row the server last focused, so call :meth:`focus` first."""
        return [self.binary, *socket_args(os.environ), "attach"]

    def show_in_app(
        self, row_id: str, *, wait_seconds: float = 15.0, poll_seconds: float = 0.25
    ) -> tuple[subprocess.CompletedProcess | None, str | None]:
        """Switch the cmux app to the row *row_id*, wherever it lives — a row
        in another machine's cmux server included, by the id that server
        reports. Runs the app's own Go to Workspace action; ``--focus`` is
        what lets it move the operator's view.

        A row another machine has just created reaches the app a moment after
        that machine reports it, so while the app answers that no workspace
        matches, the switch is asked again, for up to *wait_seconds*."""
        deadline = time.monotonic() + wait_seconds
        while True:
            done, why = self._ask(
                ["action", "run", "goToWorkspace", "--workspace", row_id, "--focus"]
            )
            if (
                done is None
                or done.returncode == 0
                or "No workspace matches" not in self.failure_text(done)
                or time.monotonic() >= deadline
            ):
                return done, why
            time.sleep(poll_seconds)

    def row_tabs(self, row_id: str) -> tuple[list[tuple[str, str]] | None, str | None]:
        """The row *row_id*'s terminal tabs, each as its tab id and the id of
        the terminal it shows, or ``(None, why)`` when cmux did not answer.
        Only the row cmux reports with exactly that id is read, whatever else
        its answer holds."""
        done, why = self._ask(["workspace", "list", "--id", row_id, "--tree", "--json"])
        if done is None:
            return None, why
        if done.returncode != 0:
            return None, self.failure_text(done)
        try:
            rows = [row for row in json.loads(done.stdout or "[]") if str(row["id"]) == row_id]
            if not rows:
                return None, f"cmux's answer held no row {row_id}"
            return [
                (str(tab["id"]), tab["content_id"])
                for row in rows
                for pane in row.get("panes", [])
                for tab in pane.get("tabs", [])
                if tab.get("content_kind") == "terminal" and tab.get("content_id")
            ], None
        except (ValueError, AttributeError, TypeError, KeyError) as exc:
            return None, f"cmux answered something camp cannot read — {exc}"

    def row_terminals(self, row_id: str) -> tuple[list[str] | None, str | None]:
        """The terminal ids in the row *row_id*'s tabs, or ``(None, why)``
        when cmux did not answer."""
        tabs, why = self.row_tabs(row_id)
        return (None, why) if tabs is None else ([terminal for _tab, terminal in tabs], None)

    def row_holding(self, terminal_id: str) -> tuple[str | None, str | None]:
        """The id of the row whose tabs show the terminal *terminal_id*, or
        ``(None, why)`` when cmux did not answer or no row shows it."""
        done, why = self._ask(["workspace", "list", "--tree", "--json"])
        if done is None:
            return None, why
        if done.returncode != 0:
            return None, self.failure_text(done)
        try:
            for row in json.loads(done.stdout or "[]"):
                for pane in row.get("panes", []):
                    for tab in pane.get("tabs", []):
                        if tab.get("content_id") == terminal_id:
                            return str(row["id"]), None
        except (ValueError, AttributeError, TypeError, KeyError) as exc:
            return None, f"cmux answered something camp cannot read — {exc}"
        return None, f"no cmux row shows the terminal {terminal_id}"

    def live_terminals(self) -> tuple[set[str] | None, str | None]:
        """The ids of every terminal in this server that has not ended, in a
        row or not, or ``(None, why)`` when cmux did not answer."""
        done, why = self._ask(["terminal", "list", "--json"])
        if done is None:
            return None, why
        if done.returncode != 0:
            return None, self.failure_text(done)
        try:
            listed = json.loads(done.stdout)
            if not isinstance(listed, list):
                return None, "cmux answered something camp cannot read — no list of terminals"
            return {str(t["id"]) for t in listed if t.get("lifecycle") not in _ENDED_LIFECYCLES}, None
        except (ValueError, AttributeError, TypeError, KeyError) as exc:
            return None, f"cmux answered something camp cannot read — {exc}"

    def _terminal_pid(self, terminal: str) -> tuple[int | None, str | None]:
        """The pid of the process cmux started in *terminal*, or ``(None, why)``."""
        done, why = self._ask(["terminal", terminal, "process", "show", "--json"])
        if done is None:
            return None, why
        if done.returncode != 0:
            return None, self.failure_text(done)
        try:
            return int(json.loads(done.stdout)["pid"]), None
        except (ValueError, TypeError, KeyError) as exc:
            return None, f"cmux answered something camp cannot read — {exc}"

    def terminals_running(
        self, terminals: Sequence[str], pids: Collection[int]
    ) -> tuple[list[str] | None, str | None]:
        """Those of *terminals* whose own process is one of *pids*, or
        ``(None, why)`` when cmux could not say for a terminal that may
        still hold a process. A terminal that has ended, or that cmux says has
        no live process, holds none."""
        found = []
        for terminal in terminals:
            pid, why = self._terminal_pid(terminal)
            if pid is None:
                if _NO_PROCESS in (why or ""):
                    continue
                live, list_why = self.live_terminals()
                if live is None:
                    return None, list_why
                if terminal in live:
                    return None, why
            elif pid in pids:
                found.append(terminal)
        return found, None

    def _close(self, noun: str, target: str) -> str | None:
        done, why = self._ask([noun, target, "close"])
        if done is None:
            return why
        return None if done.returncode == 0 else self.failure_text(done)

    def close_row(self, row_id: str) -> str | None:
        """Close the row *row_id*, leaving its terminals running with no tab.
        Returns ``None`` when it closed, else why not, in cmux's words."""
        return self._close("workspace", row_id)

    def close_tab(self, tab_id: str) -> str | None:
        """Close the one tab *tab_id*, as :meth:`close_row` closes a row."""
        return self._close("tab", tab_id)

    def end_terminals(
        self,
        terminals: Sequence[str],
        *,
        poll_timeout: float,
        poll_interval: float,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> dict[str, str]:
        """End *terminals* in order, each only when nothing else shows it
        (``close --if-unplaced``), and wait until cmux lists none of them as
        live.

        Returns the terminals that did not end, each with why. One cmux would
        not confirm is among them, never read as ended.
        """
        if not terminals:
            return {}
        refused: dict[str, str] = {}
        for terminal in terminals:
            done, why = self._ask(["terminal", terminal, "close", "--if-unplaced"])
            if done is None or done.returncode != 0:
                refused[terminal] = (why if done is None else self.failure_text(done)) or "cmux did not answer"
        deadline = monotonic() + poll_timeout
        while True:
            live, why = self.live_terminals()
            if live is None:
                return {t: refused.get(t) or f"cmux did not confirm it ended — {why}" for t in terminals}
            left = [t for t in terminals if t in live]
            # A terminal cmux agreed to end may be listed a moment longer; one
            # it refused to end is not waited for.
            if all(t in refused for t in left) or monotonic() >= deadline:
                return {t: refused.get(t, "it still runs after cmux was asked to end it") for t in left}
            sleep(poll_interval)
