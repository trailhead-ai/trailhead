"""`camp pick`: the cmux picker over every camp session on every host.

A cmux key binding opens a temporary workspace on this Mac running `camp
pick`. The picker is an fzf list over the cross-host session listing (`camp
list -ag --json`), one row per session named ``<group>/<slug>@<host>``:

- What the operator types is matched by fzf's own fuzzy matcher (``fzf
  --filter``), so the list ranks the way fzf ranks; Enter opens the row at
  the top, the one fzf has selected.
- When the typed text parses as ``[group/]slug[@host]`` and no listed session
  has that name, a ``Create group/slug@host`` row follows the matches. It is
  the first row, so the one Enter takes, only when nothing else matches. A
  name with no host means this host; a name with no group lists as ``Create
  slug@host`` and asks for the group from a second fzf list of camp's
  groups before anything is created.

The list the operator sees is this module's own list step
(:func:`list_rows`), re-run on every keystroke through fzf's ``reload``
(fzf's own filtering is off): fzf ranks, this module adds the Create row.

Opening goes through camp's own verbs, run as a child of the picker:

- A session in cmux, or a session created on a host that uses cmux: ``camp
  attach`` / ``camp new`` run in the picker's own terminal, which switch the
  app to the session's row (on another host, through that host's camp).
- A session in tmux, or one created on a host that uses tmux: a new row on
  this Mac named after the session runs ``camp attach`` / ``camp new``, which
  hands that row's terminal to the tmux session. A row of that name already
  here is switched to instead of opened twice.

Once the app has switched rows, the picker closes its own workspace and ends
its terminal. When camp refused, its words stay on screen until Enter.

Which backend a host uses is read from this host's camp configuration for
this host, and inferred from the listing for another host: a host with any
session listed in cmux uses cmux. A host that uses cmux but lists no session
yet reads as tmux, so a session created there opens through a new row here
that is left behind once the app has switched to the far side's row.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Mapping, Sequence

CREATE_PREFIX = "Create "
CMUX = "cmux"
TMUX = "tmux"

#: ``[group/]slug[@host]``. A slug follows camp's own slug rule; a group or
#: host is any run of characters with no slash, at sign or space. None of the
#: three may start with a dash, which camp would read as an option.
_TYPED_RE = re.compile(
    r"^(?:(?P<group>[^-/@\s][^/@\s]*)/)?(?P<slug>[a-z0-9][a-z0-9-]*)(?:@(?P<host>[^-/@\s][^/@\s]*))?$"
)

Matcher = Callable[[str, Sequence[str]], list[str]]
Runner = Callable[..., subprocess.CompletedProcess]


@dataclass(frozen=True)
class Session:
    """One listed camp session and the backend it lives in."""

    group: str
    slug: str
    host: str
    backend: str

    @property
    def name(self) -> str:
        return f"{self.group}/{self.slug}@{self.host}"


@dataclass(frozen=True)
class Typed:
    """What the operator typed, read as a session name. *host* is always set:
    a name typed with none means this host."""

    group: str | None
    slug: str
    host: str

    @property
    def label(self) -> str:
        if self.group is None:
            return f"{self.slug}@{self.host}"
        return f"{self.group}/{self.slug}@{self.host}"


@dataclass(frozen=True)
class Plan:
    """How to open a choice: the camp arguments to run and, for a session in
    tmux, the name of the new row on this Mac to run them in (``None``:
    run them in the picker's own terminal)."""

    camp_args: list[str]
    row: str | None


def parse_typed(text: str, *, self_host: str) -> Typed | None:
    """*text* as ``[group/]slug[@host]``, or ``None`` when it does not parse."""
    match = _TYPED_RE.match(text.strip())
    if match is None:
        return None
    return Typed(match["group"], match["slug"], match["host"] or self_host)


def sessions_from_listing(rows: Iterable[Mapping], *, self_host: str) -> list[Session]:
    """The sessions in a ``camp list -ag --json`` answer, each once, sorted by
    name. A row that is not a workspace (``ok`` false: a host or group that
    did not answer) is left out; a row naming no host is this host's."""
    found: dict[str, Session] = {}
    for row in rows:
        if not isinstance(row, Mapping) or not row.get("ok", True):
            continue
        group, slug = row.get("group"), row.get("slug")
        if not isinstance(group, str) or not isinstance(slug, str):
            continue
        host = row.get("host") or self_host
        backend = CMUX if row.get("backend") == CMUX else TMUX
        session = Session(group, slug, str(host), backend)
        found.setdefault(session.name, session)
    return sorted(found.values(), key=lambda s: s.name)


def _names(typed: Typed, sessions: Sequence[Session]) -> list[Session]:
    """The sessions that carry the typed name: any group when none was typed."""
    return [
        s
        for s in sessions
        if s.slug == typed.slug
        and s.host == typed.host
        and (typed.group is None or s.group == typed.group)
    ]


def create_row(
    text: str, sessions: Sequence[Session], *, self_host: str, known_hosts: Iterable[str]
) -> str | None:
    """The Create row for *text*: when it parses, names a host camp knows, and
    no listed session has that name."""
    typed = parse_typed(text, self_host=self_host)
    if typed is None or typed.host not in set(known_hosts) | {self_host}:
        return None
    if _names(typed, sessions):
        return None
    return CREATE_PREFIX + typed.label


def list_rows(
    query: str,
    sessions: Sequence[Session],
    *,
    self_host: str,
    known_hosts: Iterable[str],
    matcher: Matcher,
) -> list[str]:
    """The picker's rows for *query*, top first: the sessions *matcher* finds,
    in its order, then the Create row when there is one."""
    names = [s.name for s in sessions]
    rows = matcher(query, names) if query.strip() else names
    create = create_row(query, sessions, self_host=self_host, known_hosts=known_hosts)
    return rows + ([create] if create else [])


def fzf_filter(
    query: str, lines: Sequence[str], *, fzf: str = "fzf", runner: Runner = subprocess.run
) -> list[str]:
    """The *lines* fzf matches *query* against, best first (``fzf --filter``)."""
    done = runner(
        [fzf, "--filter", query],
        input="".join(f"{line}\n" for line in lines),
        capture_output=True,
        text=True,
    )
    # fzf exits 1 when nothing matches: an empty answer, not a failure.
    if done.returncode not in (0, 1):
        raise RuntimeError(f"fzf --filter failed: {(done.stderr or '').strip()}")
    return [line for line in (done.stdout or "").splitlines() if line]


def _host_backend(host: str, sessions: Sequence[Session], *, self_host: str, local_backend: str) -> str:
    if host == self_host:
        return local_backend
    return CMUX if any(s.host == host and s.backend == CMUX for s in sessions) else TMUX


def _target_args(verb: str, slug: str, group: str, host: str, *, self_host: str) -> list[str]:
    args = [verb, slug, "--group", group]
    return args + (["--host", host] if host != self_host else [])


def plan_for(
    row: str,
    query: str,
    sessions: Sequence[Session],
    *,
    self_host: str,
    local_backend: str,
    choose_group: Callable[[], str | None],
) -> Plan | None:
    """How to open the chosen *row*; ``None`` when nothing is to be opened
    (a row the picker did not offer, or no group chosen for a Create row).

    *choose_group* is asked only for a Create row whose name has no group.
    """
    if row.startswith(CREATE_PREFIX):
        typed = parse_typed(query, self_host=self_host)
        if typed is None or CREATE_PREFIX + typed.label != row:
            return None
        group = typed.group or choose_group()
        if not group:
            return None
        args = _target_args("new", typed.slug, group, typed.host, self_host=self_host)
        backend = _host_backend(typed.host, sessions, self_host=self_host, local_backend=local_backend)
        name = f"{group}/{typed.slug}@{typed.host}"
        return Plan(args, None if backend == CMUX else name)
    for session in sessions:
        if session.name == row:
            args = _target_args("attach", session.slug, session.group, session.host, self_host=self_host)
            return Plan(args, None if session.backend == CMUX else session.name)
    return None


# ---------------------------------------------------------------------------
# The interactive picker
# ---------------------------------------------------------------------------


def _camp_command() -> list[str]:
    """This camp, run by this interpreter: what a reload, a new row and the
    open step run, so none of them depends on what PATH a terminal has."""
    return [sys.executable, str(Path(sys.argv[0]).resolve())]


def _write_state(path: Path, sessions: Sequence[Session], self_host: str, known_hosts: Sequence[str]) -> None:
    path.write_text(
        json.dumps(
            {
                "self_host": self_host,
                "known_hosts": list(known_hosts),
                "sessions": [s.__dict__ for s in sessions],
            }
        ),
        encoding="utf-8",
    )


def print_rows(state_file: str, query: str, *, fzf: str = "fzf") -> None:
    """``camp pick --rows <state> <query>``: print the rows for *query*, the
    step fzf reloads on every keystroke."""
    state = json.loads(Path(state_file).read_text(encoding="utf-8"))
    sessions = [Session(**s) for s in state["sessions"]]
    rows = list_rows(
        query,
        sessions,
        self_host=state["self_host"],
        known_hosts=state["known_hosts"],
        matcher=lambda q, lines: fzf_filter(q, lines, fzf=fzf),
    )
    sys.stdout.write("".join(f"{row}\n" for row in rows))


def _choose(fzf: str, rows: Sequence[str], prompt: str, extra: Sequence[str] = ()) -> subprocess.CompletedProcess:
    return subprocess.run(
        [fzf, "--layout=reverse", "--height=100%", f"--prompt={prompt}", *extra],
        input="".join(f"{row}\n" for row in rows),
        stdout=subprocess.PIPE,
        text=True,
        env={**os.environ, "SHELL": "/bin/sh"},
    )


def _pause(message: str) -> None:
    print(message, file=sys.stderr)
    try:
        input("Press Enter to close. ")
    except EOFError:
        pass


def _close_own_row(cmux, env: Mapping[str, str]) -> None:
    terminal = env.get("CMUX_TUI_TERMINAL_ID")
    if not terminal:
        return
    row_id, _why = cmux.row_holding(terminal)
    if row_id is None:
        return
    terminals, _why = cmux.row_terminals(row_id)
    if cmux.close_row(row_id) is None:
        # Its own terminal last: ending it ends the picker.
        others = [t for t in terminals or [] if t != terminal]
        cmux.end_terminals([*others, terminal], poll_timeout=0, poll_interval=0)


def _open(plan: Plan, cmux, camp: list[str], env: Mapping[str, str]) -> str | None:
    """Open *plan*; ``None`` once the app shows the session, else why not."""
    if plan.row is None:
        done = subprocess.run([*camp, *plan.camp_args])
        return None if done.returncode == 0 else f"camp exited {done.returncode}"
    rows, why = cmux.find(plan.row)
    if rows is None:
        return f"cmux did not answer — {why}"
    if not rows:
        try:
            created = cmux.new_session(
                plan.row, cwd=Path(env.get("HOME") or "/"), argv=[*camp, *plan.camp_args]
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return f"cmux could not open {plan.row} — {exc}"
        if created.returncode != 0:
            return cmux.failure_text(created)
    done, why = cmux.focus(plan.row)
    if done is None:
        return why
    return None if done.returncode == 0 else cmux.failure_text(done)


def run(env: Mapping[str, str] | None = None) -> int:
    """Run the picker in this terminal; the exit status of ``camp pick``."""
    from ..host.config import HostConfigError, load_hosts, session_backend
    from ..launch.backend import local_host_name
    from ..launch.cmux import Cmux

    env = dict(os.environ if env is None else env)
    fzf = shutil.which("fzf", path=env.get("PATH"))
    if fzf is None:
        _pause("camp pick: needs fzf on PATH (brew install fzf)")
        return 1
    try:
        self_host = local_host_name(env)
        backend = session_backend(env)
        known_hosts = list(load_hosts())
    except HostConfigError as exc:
        _pause(f"camp pick: {exc}")
        return 1
    cmux = Cmux(backend.cmux_bin)
    camp = _camp_command()

    print("camp pick: reading every host's sessions…", file=sys.stderr)
    listed = subprocess.run([*camp, "list", "-ag", "--json"], capture_output=True, text=True)
    try:
        listing = json.loads(listed.stdout or "[]")
    except ValueError:
        listing = []
    sessions = sessions_from_listing(listing, self_host=self_host)
    if not sessions and listed.returncode != 0:
        _pause(f"camp pick: camp list -ag failed — {(listed.stderr or '').strip()}")
        _close_own_row(cmux, env)
        return 1

    with tempfile.TemporaryDirectory(prefix="camp-pick-") as scratch:
        state = Path(scratch) / "state.json"
        _write_state(state, sessions, self_host, known_hosts)
        reload = shlex.join([*camp, "pick", "--rows", str(state)]) + " {q}"
        # Enter is plain accept: one pressed while a reload is still running
        # comes back with no row (fzf exits 1, "no match"), and the top row is
        # then worked out from the final query below. After each reload the cursor goes back to the
        # top, so Enter takes the top row.
        picked = _choose(
            fzf,
            [s.name for s in sessions],
            "camp> ",
            [
                "--disabled",
                "--print-query",
                "--header=Enter opens · group/slug@host creates",
                f"--bind=change:reload~{reload}~+first",
            ],
        )
        if picked.returncode in (0, 1):
            lines = (picked.stdout or "").split("\n")
            query, row = lines[0], (lines[1] if len(lines) > 1 else "")
            if not row:
                top = list_rows(
                    query,
                    sessions,
                    self_host=self_host,
                    known_hosts=known_hosts,
                    matcher=lambda q, names: fzf_filter(q, names, fzf=fzf),
                )
                row = top[0] if top else ""
    if picked.returncode not in (0, 1) or not row:
        _close_own_row(cmux, env)
        return 0

    def choose_group() -> str | None:
        groups = subprocess.run([*camp, "groups", "--json"], capture_output=True, text=True)
        try:
            names = [g["name"] for g in json.loads(groups.stdout or "[]")]
        except (ValueError, KeyError, TypeError):
            names = []
        if not names:
            _pause(f"camp pick: camp groups listed no group — {(groups.stderr or '').strip()}")
            return None
        chosen = _choose(fzf, names, f"group for {query.strip()}> ")
        return chosen.stdout.strip() if chosen.returncode == 0 else None

    plan = plan_for(
        row, query, sessions, self_host=self_host, local_backend=backend.kind, choose_group=choose_group
    )
    if plan is None:
        _close_own_row(cmux, env)
        return 0
    failure = _open(plan, cmux, camp, env)
    if failure is not None:
        _pause(f"camp pick: {failure}")
    _close_own_row(cmux, env)
    return 0 if failure is None else 1


def run_cli(args: list[str]) -> None:
    """``camp pick`` (the picker) or ``camp pick --rows <state> <query>``
    (its list step)."""
    if args[:1] == ["--rows"] and len(args) in (2, 3):
        print_rows(args[1], args[2] if len(args) == 3 else "", fzf=shutil.which("fzf") or "fzf")
        return
    if args:
        print("camp pick: takes no arguments", file=sys.stderr)
        sys.exit(2)
    sys.exit(run())
