"""`camp stop <slug> [--json]` — end a workspace's session, in the backend it lives in.

The session is found as `camp.launch.backend.session_to_stop` finds it: in
tmux whenever tmux has it, else, on a host switched to cmux, as the cmux row
`<group>/<slug>@<host>`, which `stop_workspace.stop_cmux_session` closes. A
cmux stop has no preview and refuses when run from inside one of the row's
own terminals. The rest of this docstring describes the tmux stop.

The door's inverse (`docs/design/the-record-stays-true-reconciliation-and-
stopping.md`, "Stopping states its cost, then pays it, then checks"):
resolves the group exactly as `camp attach` does
(`camp.cli.session._resolve_group_for_attach` — `--group` if given, else
`resolve_from_cwd`), then resolves the slug against that group's own
workspace listing (`cmd_ls_group`), never the door's picker — stopping is
not a verb to pick blind, so no slug refuses outright rather than
degrading to a numbered choice (see this module's `_cmd_stop_cli`
docstring). A slug naming no workspace composes
`camp.launch.stop_workspace.RefusedNoWorkspace`'s message here, at the call
site, exactly as `camp attach`'s own slug-resolution refusals are composed
by `attach/door_target.refusal_message` rather than read back out of the
outcome type.

`stop_workspace` does the actual work (has_session, reconcile, preview,
kill, poll); this module only resolves the target, routes its single
`emit` stream to the two destinations the design doc requires, and renders
the outcome.

Routing `emit`'s single ordered stream onto two streams
------------------------------------------------------
`stop_workspace` calls one `emit(line: str)` for every line it prints,
in order: the reconciliation lines (or the one not-reconciled note) first,
then the preview body (or the one "could not list" line) — see that
function's own docstring. The engine does not tag which segment a line
belongs to, and this task must not change it to. The two segments are
told apart here by the CLOSED vocabulary `camp.launch.window_reconcile`
emits for reconciliation: every reconciliation line and every
not-reconciled reason starts with one of `_RECONCILE_LINE_PREFIXES` below
(`render_changes`' two `Change` renderings, and `reconcile_workspace_
record`'s `NotReconciled.reason` templates — a corrupt record, an
unanswered or nonexistent tmux session, a listing with unparseable rows,
and a lock that could not be acquired in time) — see that module's
source for the exhaustive set. Nothing else `stop_workspace` emits (the
preview's count line, its per-window rows, or the "could not list"
sentinel) starts with any of them, so classifying by prefix is exact
without needing the engine to distinguish the two segments itself.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

from ..launch.naming import workspace_session_name
from ..launch.recovery import printable_path
from ..launch.stop import Tmux
from ..launch.stop_workspace import (
    NotRunning,
    RefusedCmuxUnsettled,
    RefusedInsideSession,
    RefusedNoWorkspace,
    RefusedTmuxUnanswered,
    StillPresent,
    Stopped,
    exit_status,
    outcome_line,
    render_json,
    stop_workspace,
)
from ..workspace.verb_taxonomy import needs_group_message
from .parser import CampParser

if TYPE_CHECKING:
    from ..host.config import Host

#: The closed set of line prefixes `camp.launch.window_reconcile` emits —
#: see this module's docstring. `render_changes`' `Dropped`/`Renamed`
#: lines share the `"camp: window record: "` prefix; `reconcile_workspace_
#: record`'s `NotReconciled` reasons all start with `"camp: window record
#: at "`, except the unanswered-tmux and no-such-session reasons, which
#: carry their own two prefixes below. Every other line `stop_workspace`
#: emits (the preview's count line, its window rows, and the "could not
#: list" sentinel) starts with none of these.
_RECONCILE_LINE_PREFIXES = (
    "camp: window record: ",
    "camp: window record at ",
    "camp: tmux did not answer for session ",
    "camp: no such tmux session ",
)


def _is_reconcile_line(line: str) -> bool:
    return line.startswith(_RECONCILE_LINE_PREFIXES)


def _refuse(outcome, reason: str, *, as_json: bool) -> NoReturn:
    """One refusal for `camp stop`: `camp stop: <reason>` on stderr under the
    plain form, or `{"ok": false, "outcome": null, "reason": <reason>}` on
    stdout under `--json` — the same `ok`-flagged shape `camp attach`'s
    `_refuse_door` carries. No refusal renders an outcome word, so
    `outcome` is always null, and the exit status is the outcome's
    own (`stop_workspace.exit_status`) rather than a literal spelled here.
    """
    if as_json:
        print(json.dumps({"ok": False, "outcome": None, "reason": reason}))
    else:
        print(printable_path(f"camp stop: {reason}"), file=sys.stderr)
    sys.exit(exit_status(outcome))


#: The refusal for a stop with no slug, local or cross-host alike: stopping
#: is not a verb an operator picks blind, so neither form offers a picker.
_NO_SLUG = "camp stop: no slug given — name the workspace to stop; stop has no picker"


def _cmd_stop_host_cli(
    args: list[str], host: "Host", *, connect_timeout: float
) -> None:
    """`camp stop <slug> --host <name> [--group <name>] [--json]` — hand this
    process to the far side's own `camp stop`.

    Decided here, before any machine is contacted: a slug is present
    (`_NO_SLUG`, as locally) and safe to forward (`require_one_raw_slug`),
    the group resolves on this machine (`resolve_cross_host_group`) and is
    forwarded by name, and the parser declares only what local `camp stop`
    does — so `--dry-run`, which local stop never accepted, is refused here
    too. `--json` is forwarded when given. The handoff requests no terminal,
    so the far side's `--json` stdout is never merged with its stderr; its
    preview, outcome line and exit status are the far side's own.
    """
    from ..host.handoff import handoff, remote_camp_argv
    from .session import require_one_raw_slug, resolve_cross_host_group

    parser = CampParser(verb="stop")
    parser.add_argument("--group")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("slug", nargs="?")
    parsed = parser.parse_args(args)
    if not parsed.slug:
        _die(_NO_SLUG)
    slug = require_one_raw_slug("stop", [parsed.slug])
    group_name = resolve_cross_host_group("stop", parsed.group, dict(os.environ))

    camp_args = ["stop", slug, "--group", group_name]
    if parsed.json:
        camp_args.append("--json")
    handoff(
        remote_camp_argv(
            host, camp_args, connect_timeout=connect_timeout, terminal=False
        )
    )


def _cmd_stop_cli(args: list[str], env: dict[str, str] | None = None) -> None:
    """`camp stop <slug> [--group <name>] [--json]`.

    No slug and no picker: unlike `camp attach`'s bare form, a missing slug
    refuses outright, naming that a slug is required — stopping is not a
    verb an operator picks blind, so stdin is never read here even when
    interactive. No `--host` leg in this slice.
    """
    from .session import _parsable_groups, _resolve_group_for_attach

    parser = CampParser(verb="stop")
    parser.add_argument("--group")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("slug", nargs="?")
    parsed = parser.parse_args(args)

    if not parsed.slug:
        _die(_NO_SLUG)

    resolved_env = dict(env) if env is not None else dict(os.environ)
    groups = _parsable_groups()
    target_group = _resolve_group_for_attach(groups, parsed.group, env=resolved_env)
    if target_group is None:
        _die(needs_group_message("stop"))

    group_name = target_group["group"]["name"]
    tmux = Tmux()

    from ..provision.lifecycle import cmd_ls_group

    listing = cmd_ls_group(target_group, env=resolved_env, tmux=tmux)
    match = next((e for e in listing.entries if e["slug"] == parsed.slug), None)
    if match is None:
        session_name = workspace_session_name(group_name, parsed.slug)
        _refuse(
            RefusedNoWorkspace(slug=parsed.slug, group=group_name, tmux_session=session_name),
            f"no workspace named {parsed.slug} in group {group_name}",
            as_json=parsed.json,
        )

    ws_dir = Path(match["workspace_path"])

    def emit(line: str) -> None:
        if _is_reconcile_line(line):
            print(line, file=sys.stderr)
        elif not parsed.json:
            # Under --json, stdout carries exactly one JSON object and
            # nothing else — the preview lines are still true (they are
            # what the JSON's own preview fields report as data instead),
            # but printing them as human text would break "one JSON value"
            # on stdout.
            print(line)

    from ..launch import workspace_processes
    from ..launch.backend import CMUX, BackendUnknown, session_to_stop
    from ..launch.cmux import CALLER_TERMINAL_ENV
    from ..launch.stop_workspace import stop_cmux_session

    try:
        target = session_to_stop(group_name, parsed.slug, env=resolved_env, tmux=tmux)
    except BackendUnknown as exc:
        _refuse(
            RefusedTmuxUnanswered(
                slug=parsed.slug, group=group_name, tmux_session=workspace_session_name(group_name, parsed.slug)
            ),
            str(exc),
            as_json=parsed.json,
        )

    if target.backend == CMUX:
        outcome = stop_cmux_session(
            group_name,
            parsed.slug,
            target.name,
            workspace_dir=ws_dir,
            cmux=target.cmux,
            caller_terminal=resolved_env.get(CALLER_TERMINAL_ENV),
            caller_lineage=lambda: workspace_processes.caller_lineage_through_tmux(
                workspace_processes.read_table(), os.getpid(), tmux
            ),
        )
    else:
        outcome = stop_workspace(group_name, parsed.slug, ws_dir, tmux=tmux, emit=emit)

    if isinstance(outcome, RefusedCmuxUnsettled):
        _refuse(
            outcome,
            f"cmux could not settle the stop of {outcome.tmux_session} — {outcome.reason}"
            + (f"; {outcome.next_step}" if outcome.next_step else ""),
            as_json=parsed.json,
        )
    if isinstance(outcome, RefusedInsideSession):
        _refuse(
            outcome,
            f"refusing to stop {outcome.tmux_session} from inside one of {outcome.tmux_session}'s "
            "own terminals — closing it would end camp partway through; run camp stop from another row",
            as_json=parsed.json,
        )
    if isinstance(outcome, RefusedTmuxUnanswered):
        _refuse(outcome, f"tmux did not answer for {outcome.tmux_session}", as_json=parsed.json)

    assert isinstance(outcome, (Stopped, NotRunning, StillPresent))
    if parsed.json:
        print(json.dumps(render_json(outcome)))
    else:
        # `emit` has already streamed the preview to stdout, before the
        # kill; only the one line after it belongs here.
        print(outcome_line(outcome))
    sys.exit(exit_status(outcome))


def _die(message: str) -> None:
    from ..spine import _die as _spine_die

    _spine_die(message)
