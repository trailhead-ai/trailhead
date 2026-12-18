"""The workspace-lifecycle command group: ``setup``, ``sync``, ``remove``, ``rebase``.

These verbs mutate (or read the provision state of) an existing group's
workspaces: run the per-member provisioner (``setup``, plus its read-only
``--status`` mode), sync members to their base (``sync``), tear a workspace down
(``remove``, alias ``rm``), or rebase a workspace's members (``rebase``).
"""
from __future__ import annotations

import argparse

import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from .dispatch import _slug_from_name_or_cwd
from .parser import group_verb_parser

if TYPE_CHECKING:
    from ..host.config import Host


#: The branch `camp rebase` rebases onto when the operator names none.
_DEFAULT_REBASE_ONTO = "origin/main"


def _build_setup_parser():
    """The `camp setup` parser — one declaration covering both of the verb's modes.

    `--status` selects the read-only mode rather than naming a separate verb, so
    both modes share this parser and the handler branches on the parsed flag.

    `--retry` is declared although it was removed: an operator who still types it
    should reach the explanation of where the behavior went, and a flag that is
    not declared can only produce the generic unknown-flag refusal.
    """
    parser = group_verb_parser("setup", dry_run=True)
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--retry", action="store_true")
    parser.add_argument("--background", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--name", metavar="SLUG")
    parser.add_argument("slug", nargs="?")
    return parser


def _cmd_setup_group_cli(
    args: list[str],
    group: dict,
    env: dict[str, str] | None,
    dry_run: bool,
) -> None:
    """camp setup [<slug>] [--background] [--json]

    ONE code path for foreground completion and the detached provisioner:
    --background is what `camp new` spawns (start_new_session, log → setup.log); it
    runs the same per-member provisioning as the foreground invocation, flipping
    each member pending→ready or →failed under the slug-scoped .reconcile.lock.
    The slug is resolved from the positional arg, --name, or cwd.

    A member that was already ready carries a `retry` outcome, appended to its
    text line so a no-op is distinguishable from a repaired or still-broken retry:
      - `retry=none`          already ready, all tasks ok — nothing re-run
      - `retry=fixed`         outstanding tasks re-run and now all ok
      - `retry=still-failing` re-run but a task is still failed

    `camp setup` is also the documented recovery path for a FAILED
    activate-phase task (`npm ci`, a graph build, ...). That retry runs
    SYNCHRONOUSLY — this call waits for it — but never holds .reconcile.lock
    across the retried task's subprocess: see cmd_setup_group's docstring for
    the lock-scope contract.
    """
    import json as _json
    from ..provision.lifecycle import cmd_setup_group
    from ..spine import _die, _verb_line

    parsed = _build_setup_parser().parse_args(args)

    # Read-only status mode (the SessionStart hook runs `camp setup --status`).
    # Dispatched BEFORE slug resolution so `--status` is never normalized into a
    # slug. NEVER mutates (no reconcile, no worktree add, no manifest write) and
    # ALWAYS exits 0 — a non-zero SessionStart hook exit surfaces as a warning
    # every time.
    if parsed.status:
        _cmd_setup_status_cli(parsed, group, env)
        return

    # Reject the removed --retry flag with a legible error. It stays DECLARED so
    # that typing it reaches this explanation rather than the generic
    # unknown-flag refusal, which would not say where the behavior went.
    if parsed.retry:
        _die(
            "camp setup: --retry flag has been removed. "
            "Run 'camp setup' (no flag) to retry pending/failed members."
        )

    background = parsed.background
    as_json = parsed.json
    slug = _slug_from_name_or_cwd(
        group, verb="setup", name=parsed.name, positional=parsed.slug, env=env
    )

    if dry_run:
        print(f"[dry-run] would provision worktree {slug!r}", file=sys.stderr)
        return

    try:
        result = cmd_setup_group(group, slug, env=env)
    except Exception as e:
        _die(_verb_line("setup", e))

    if as_json:
        print(_json.dumps(result))
        return

    members = result.get("members", {})
    label = "provisioned (background)" if background else "provisioned"
    print(f"camp setup: {slug} — {label}", file=sys.stderr)
    for nm, info in members.items():
        line = f"  {nm}: {info.get('provision_state', '?')}"
        if info.get("reason"):
            line += f" ({info['reason']})"
        if info.get("retry"):
            line += f" [retry={info['retry']}]"
        print(line, file=sys.stderr)


def _cmd_setup_status_cli(
    parsed: "argparse.Namespace",
    group: dict,
    env: dict[str, str] | None,
) -> None:
    """camp setup --status — read-only provision-status summary for the SessionStart hook.

    Takes the namespace `_cmd_setup_group_cli` already produced rather than argv:
    both modes are spellings of one verb with one flag set, and parsing it twice
    is how the two could come to disagree about what `--name` meant.

    Resolves the slug from --name, the positional, or cwd (the hook runs in the
    workspace dir), prints a concise human-readable summary to STDOUT (so the
    hook surfaces it as session context), and ALWAYS exits 0. It never mutates:
    no reconcile, no worktree add, no manifest write, no junk dir. The structured
    0/2/3 exit codes stay on `camp status` for direct agent use, NOT on
    `--status`.
    """
    from ..provision.lifecycle import provision_status_code

    slug = _slug_from_name_or_cwd(
        group,
        verb="setup",
        name=parsed.name,
        positional=parsed.slug,
        allow_none=True,
        env=env,
    )

    if slug is None:
        print("camp setup --status: no workspace resolved from cwd")
        return

    try:
        _code, report = provision_status_code(group, slug, env=env)
    except Exception as e:
        # Read-only + never-fail contract: report the issue, still exit 0.
        print(f"camp setup --status: {slug} — status unavailable ({e})")
        return

    members = report.get("members", [])
    ready = sum(1 for m in members if m.get("provision_state") == "ready")
    print(f"camp setup --status: {slug} — {ready}/{len(members)} ready")
    for m in members:
        line = f"  {m['name']}: {m['provision_state']}"
        if m.get("reason"):
            line += f" ({m['reason']})"
        print(line)


def _cmd_sync_group_cli(
    args: list[str],
    group: dict,
    env: dict[str, str] | None,
    dry_run: bool,
) -> None:
    """camp sync [--force] [--json]"""
    import json as _json
    from ..provision.lifecycle import cmd_sync_group

    parser = group_verb_parser("sync", dry_run=True)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--json", action="store_true")
    parsed = parser.parse_args(args)
    as_json = parsed.json
    force = parsed.force

    if dry_run:
        print(f"[dry-run] would sync group {group['group']['name']!r}", file=sys.stderr)
        return

    result = cmd_sync_group(group, force=force, env=env)

    if as_json:
        print(_json.dumps(result))
        return

    status = result.get("status", "?")
    members = result.get("members", {})
    print(f"camp sync: status={status}")
    for name, info in members.items():
        print(f"  {name}: {info.get('action', '?')}")


def _refuse_on_dropped_store(config: dict, error: Exception) -> None:
    """The `_addressable_harnesses` ``on_drop`` callback `camp remove`'s
    session guard passes: a store camp cannot bind is a session it cannot
    see, so it must be raised into the SAME fail-closed refusal
    `gather_pool` reaches on a store it cannot READ — never degraded to a
    notice-and-continue the way a fail-open listing (`camp list`) is
    allowed to.
    """
    from ..launch import teardown_guard

    name = (config.get("group") or {}).get("name", "?")
    raise teardown_guard.EnumerationUnavailable(
        f"group {name!r}'s credential store could not be bound — {error}"
    )


def _ownership_notice(mpath: Path, env: dict[str, str] | None) -> str | None:
    """Return the `camp remove` ownership notice, or None when nothing is
    unknown.

    Silence is the ONLY outcome for a verified-local removal: the manifest's
    recorded owner (`owner_of`, None means never recorded) equals this
    host's declared name (`self_host_name`, None means never declared).
    Every other configuration is a comparison this host cannot vouch for —
    including the ones where the comparison cannot be made at all — and each
    gets its own distinguishable notice rather than being folded into
    silence. An unchecked workspace must never read the same as a verified
    one.

    "Never recorded" (owner_of successfully read the manifest and found no
    "owner" key) is kept distinct from "could not be determined" (either
    the manifest exists but owner_of refused it — e.g. a non-string owner
    — or no manifest exists at `mpath` at all): the first is a claim about
    the record, the second is a claim about this host's ability to produce
    one, and collapsing them would assert more than is actually known. A
    missing manifest is not proof that no owner was ever recorded — it is
    the absence of anything to read.

    This host's own name is resolved fresh from `env` each call. A
    `trailhead.paths.PathResolutionError` (an injected environment that
    cannot even resolve a config directory — e.g. no HOME set) is treated
    the same as a host that declared no name at all: the honest answer is
    "the check was skipped", never silence. A `HostConfigError` (a malformed
    `hosts.toml`) is NOT swallowed here — it propagates to the caller, which
    surfaces it as a clean fatal error rather than a raw traceback.
    """
    from trailhead.paths import PathResolutionError

    from ..group.manifest import ManifestError, owner_of, read_central_manifest
    from ..host import self_host_name

    owner: str | None = None
    unreadable_reason: str | None = None
    if mpath.is_file():
        try:
            owner = owner_of(read_central_manifest(mpath))
        except ManifestError as e:
            unreadable_reason = str(e)
    else:
        unreadable_reason = f"no manifest exists at {mpath}"

    try:
        self_name = self_host_name(env=env)
    except PathResolutionError:
        self_name = None

    if self_name is None:
        return (
            "camp remove: ownership check skipped — this host has no "
            "declared name; declare one in hosts.toml's self_name field"
        )
    if unreadable_reason is not None:
        return (
            f"camp remove: this workspace's ownership could not be "
            f"determined — {unreadable_reason}"
        )
    if owner is None:
        return "camp remove: this workspace's ownership was never recorded"
    if owner != self_name:
        return (
            f"camp remove: this workspace is owned by host {owner!r}, "
            f"not this host ({self_name!r})"
        )
    return None


def _cmd_remove_host_cli(
    args: list[str],
    host: "Host",
    *,
    dry_run: bool,
    connect_timeout: float,
) -> None:
    """camp remove <slug> --host <name> [--group <g>] [--force] [--dry-run]
    (alias: rm; `--name <slug>` in place of the positional slug) — hand this
    process to the far side's own `camp remove`.

    Everything answerable on THIS machine is decided here, before any
    machine is contacted: exactly one slug, named positionally or by
    `--name` and never both — there is no cwd to infer one from on the far
    side (`require_one_raw_slug`); the group (`resolve_cross_host_group`:
    `--group`, else the cwd's group, confinement checked); and the argument
    shape, since the parser declares only what local `camp remove` does. The
    far side then applies every check local removal applies — the session
    guard, the dirty-tree block, the ownership notice — and answers in its
    own words.

    `--force` is forwarded when given; *dry_run* is the router's single
    dry-run answer, forwarded as `--dry-run`. The handoff requests no
    terminal: the shellenv `camp()` wrapper captures `camp rm`'s stdout to
    decide where to `cd`, and a pty would merge the far side's stderr into
    it. Nothing is printed to local stdout, and the far side's own stdout
    stays empty because a fresh ssh login never sits inside the workspace
    it removes — so the wrapper never moves the shell.
    """
    from ..host.handoff import handoff, remote_camp_argv
    from .session import require_one_raw_slug, resolve_cross_host_group

    parser = group_verb_parser("remove", dry_run=True)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--name", metavar="SLUG")
    parser.add_argument("slug", nargs="?")
    parsed = parser.parse_args(args)
    slug = require_one_raw_slug(
        "remove", [s for s in (parsed.slug, parsed.name) if s is not None]
    )
    group_name = resolve_cross_host_group("remove", parsed.group, dict(os.environ))

    camp_args = ["remove", slug, "--group", group_name]
    if parsed.force:
        camp_args.append("--force")
    if dry_run:
        camp_args.append("--dry-run")
    handoff(
        remote_camp_argv(
            host, camp_args, connect_timeout=connect_timeout, terminal=False
        )
    )


def _read_process_table(workspace_processes):
    """(table, None) when the process table was read, else (None, reason)."""
    try:
        return workspace_processes.read_table(), None
    except workspace_processes.ProcessTableUnreadable as e:
        return None, f"camp could not read the process table ({e})"


def _parked_conversation_count(ws_dir: Path, env: dict[str, str]) -> int | None:
    """How many parked conversations removing *ws_dir* discards, or None when
    the transcript stores cannot be read — the count is a courtesy, so an
    unreadable store omits it rather than stopping the removal."""
    from ..launch import teardown_guard
    from .session import _addressable_harnesses, _parsable_groups

    groups = _parsable_groups()
    try:
        transcripts = teardown_guard.gather_transcripts(
            _addressable_harnesses(groups, env=env, on_drop=lambda config, error: None),
            env=env,
        )
        return len(
            teardown_guard.parked_conversations(
                ws_dir, transcripts=transcripts, groups=groups, env=env
            )
        )
    except teardown_guard.EnumerationUnavailable:
        return None


def _stop_workspace_session(group_name: str, slug: str, ws_dir: Path, *, force: bool) -> None:
    """Stop the workspace's tmux session through the engine `camp stop` uses.

    NotRunning needs nothing. A stop that could not be confirmed — tmux did not
    answer, or the session is still there — refuses the removal unless *force*.
    """
    from ..launch.stop_workspace import RefusedTmuxUnanswered, StillPresent, stop_workspace
    from ..launch.tmux import Tmux
    from ..spine import _die

    outcome = stop_workspace(
        group_name, slug, ws_dir, tmux=Tmux(), emit=lambda line: print(line, file=sys.stderr)
    )
    if isinstance(outcome, RefusedTmuxUnanswered):
        reason = f"tmux did not answer for {outcome.tmux_session}, so camp cannot tell whether it stopped"
    elif isinstance(outcome, StillPresent):
        reason = f"tmux session {outcome.tmux_session} is still present after the stop"
    else:
        return
    if not force:
        _die(f"camp remove: {reason}; re-run with --force to remove the workspace anyway")
    print(f"camp remove: {reason}; continuing (--force)", file=sys.stderr)


def _caller_inside_session(session: str, table, workspace_processes) -> bool:
    """Whether this process runs in a pane of tmux session *session*: it was
    started from a tmux client (`TMUX` is set) and it, or one of its
    ancestors, is a pane's first process."""
    from ..launch.tmux import Tmux

    if "TMUX" not in os.environ or table is None:
        return False
    panes = Tmux().pane_pids(session)
    if not panes:
        return False
    mine = workspace_processes.caller_lineage(table, os.getpid())
    return bool(mine & set(panes))


def _stop_session_last(target, *, env: dict[str, str]) -> None:
    """End the session the caller itself is running in — its tmux session, or
    its cmux row and the row's terminals. Nothing runs after it, so everything
    the caller prints is flushed first."""
    from ..launch.tmux import Tmux

    sys.stdout.flush()
    sys.stderr.flush()
    if target.cmux is not None:
        from ..launch.cmux import CALLER_TERMINAL_ENV
        from ..launch.recovery import printable_path

        why = target.cmux.kill_session(target.name, last=env.get(CALLER_TERMINAL_ENV))
        if why is not None:
            print(printable_path(f"camp remove: could not close cmux row {target.name}: {why}"), file=sys.stderr)
            sys.stderr.flush()
    else:
        Tmux().kill_session(target.name)


def _session_to_stop(group_name: str, slug: str, *, env: dict[str, str], force: bool):
    """The workspace's session as `camp stop` finds it
    (:func:`camp.launch.backend.session_to_stop`). A backend camp cannot tell
    refuses the removal unless *force*, which then stops no session (`None`)."""
    from ..launch.backend import BackendUnknown, session_to_stop
    from ..launch.tmux import Tmux
    from ..spine import _die

    try:
        return session_to_stop(group_name, slug, env=env, tmux=Tmux())
    except BackendUnknown as exc:
        if not force:
            _die(f"camp remove: {exc}; re-run with --force to remove the workspace anyway")
        print(f"camp remove: {exc}; no session is stopped (--force)", file=sys.stderr)
        return None


def _stop_cmux_row(group_name: str, slug: str, target, *, env: dict[str, str], force: bool):
    """Stop the workspace's cmux row through the engine `camp stop` uses.

    Returns *target* when the caller runs in one of the row's own terminals:
    the row is then closed last, after the teardown, as a tmux session the
    caller runs in is. A stop that could not be confirmed refuses the removal
    unless *force*.
    """
    from ..launch.cmux import CALLER_TERMINAL_ENV
    from ..launch.stop_workspace import (
        RefusedCmuxUnsettled,
        RefusedInsideSession,
        StillPresent,
        stop_cmux_session,
    )
    from ..launch.recovery import printable_path
    from ..spine import _die

    outcome = stop_cmux_session(
        group_name, slug, target.name, cmux=target.cmux, caller_terminal=env.get(CALLER_TERMINAL_ENV)
    )
    if isinstance(outcome, RefusedInsideSession):
        return target
    if isinstance(outcome, RefusedCmuxUnsettled):
        reason = f"cmux could not settle the stop of {target.name} — {outcome.reason}"
    elif isinstance(outcome, StillPresent):
        reason = f"cmux row {target.name} is still present after the stop"
    else:
        return None
    reason = printable_path(reason)
    if not force:
        _die(f"camp remove: {reason}; re-run with --force to remove the workspace anyway")
    print(f"camp remove: {reason}; continuing (--force)", file=sys.stderr)
    return None


def _reap_workspace_processes(ws_dir: Path, *, force: bool, workspace_processes) -> None:
    """Kill every process of this user still rooted in *ws_dir*."""
    from ..launch.recovery import printable_path
    from ..spine import _die

    table, error = _read_process_table(workspace_processes)
    if table is None:
        if not force:
            _die(f"camp remove: {error}; re-run with --force to remove the workspace anyway")
        print(
            f"camp remove: {error}; processes still rooted in the workspace are not reaped (--force)",
            file=sys.stderr,
        )
        return
    victims = workspace_processes.select_victims(
        ws_dir, table, uid=os.getuid(), self_pid=os.getpid()
    )
    for proc in victims:
        print(printable_path(f"camp remove: killing pid {proc.pid} ({proc.comm})"), file=sys.stderr)
    for proc in workspace_processes.kill_processes(victims):
        print(
            printable_path(f"camp remove: could not stop pid {proc.pid} ({proc.comm}); continuing"),
            file=sys.stderr,
        )


def _tmux():
    from ..launch.tmux import Tmux

    return Tmux()


def _report_removal_plan(
    group_name: str,
    slug: str,
    ws_dir: Path,
    table,
    *,
    parked,
    force: bool,
    workspace_processes,
    env: dict[str, str],
) -> None:
    """The dry-run report: the session it would stop, the processes it would
    kill (pid and command name, never arguments), the parked conversations it
    would discard, and the removal. Changes nothing."""
    from ..launch.recovery import printable_path
    from ..spine import _die

    target = _session_to_stop(group_name, slug, env=env, force=force)
    if target is not None:
        kind = "cmux" if target.cmux is not None else "tmux"
        present = (target.cmux if target.cmux is not None else _tmux()).has_session(target.name)
        if present is None and not force:
            _die(
                f"camp remove: {kind} did not answer for {target.name}, so camp cannot tell "
                "whether it would stop; re-run with --force to remove the workspace anyway"
            )
        if present:
            noun = "cmux row" if kind == "cmux" else "tmux session"
            print(printable_path(f"[dry-run] would stop {noun} {target.name}"), file=sys.stderr)
    if table is not None:
        for proc in workspace_processes.select_victims(
            ws_dir, table, uid=os.getuid(), self_pid=os.getpid()
        ):
            print(
                printable_path(f"[dry-run] would kill pid {proc.pid} ({proc.comm})"),
                file=sys.stderr,
            )
    if parked:
        noun = "conversation" if parked == 1 else "conversations"
        print(f"[dry-run] would discard {parked} parked {noun}", file=sys.stderr)
    print(f"[dry-run] would remove worktree {slug!r} for group {group_name!r}", file=sys.stderr)


def _cmd_remove_group_cli(
    args: list[str],
    group: dict,
    env: dict[str, str] | None,
    dry_run: bool,
) -> None:
    """camp remove [--force] [--name <slug>]  (alias: rm)

    No session-finalization or vault-flush call and no session lock. The one
    session precondition: without --force, removal is refused while a Claude
    conversation runs rooted in the workspace, in tmux or not (a parked conversation
    never blocks; the count it discards is reported on stderr), or when the
    process table cannot be read. Then, in order: the workspace's tmux session
    is stopped through the engine `camp stop` uses (a stop that cannot be
    confirmed refuses unless --force; when the caller itself runs in that
    session the stop would kill it, so the session is killed last, after the
    teardown and the return path are done), every process of this user still rooted
    in the workspace is killed (SIGTERM, then SIGKILL after a grace; the caller
    and its ancestors are spared), and reconcile_break tears the worktrees
    down. Every refusal reconcile_break can make (a workspace that does not
    exist, a worktree or workspace dir outside its root, and without --force a
    dirty member) is made first by preflight_break, so a refused removal has
    stopped and killed nothing; reconcile_break repeats them under the lock and
    also serializes concurrent same-slug removals on the slug reconcile lock.
    --dry-run reports what would block, the session it would stop and the
    processes it would kill (pid and command name only), and changes nothing.

    Output contract (mirrors `camp new`): stdout carries AT MOST one line — the
    absolute repo_root of the group's FIRST member, emitted only when removal
    fully succeeded AND the invoking cwd was inside the removed workspace, so
    the shellenv `camp()` wrapper can `cd "$(camp rm)"` out of the deleted
    directory. Every confirmation and diagnostic goes to stderr. On any failure
    (including partial removal) stdout is EMPTY and the exit is nonzero — the
    wrapper stays put.

    Ownership notice (stderr only, never stdout): before proceeding, this
    verb compares the workspace's recorded owner (`owner_of`, None means
    never recorded) against this host's declared name (`self_host_name`,
    None means never declared). Silence is the ONLY outcome for a verified
    match — every other configuration, including the ones where the
    comparison cannot be made at all (no declared name, or a manifest whose
    owner cannot be read), gets its own distinguishable notice (see
    `_ownership_notice`) rather than being folded into silence. This is
    a notice, not a refusal: exit code and removal behavior are unchanged in
    every case — only the operator's information changes. A malformed
    `hosts.toml` (`HostConfigError`) is surfaced as a clean fatal error here,
    same posture as every other named-error path in this CLI.
    """
    from ..group.manifest import manifest_path_for, workspace_dir
    from ..host import HostConfigError
    from ..provision.reconcile import (
        ReconcileError,
        preflight_break,
        reconcile_break,
        require_writable_worktrees_root,
    )
    from ..spine import _die, _verb_line

    parser = group_verb_parser("remove", dry_run=True)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--name", metavar="SLUG")
    parser.add_argument("slug", nargs="?")
    parsed = parser.parse_args(args)
    force = parsed.force
    slug = _slug_from_name_or_cwd(
        group, verb="remove", name=parsed.name, positional=parsed.slug, env=env
    )

    # Classify the cwd BEFORE teardown: afterwards the cwd inode may no longer
    # exist (Path.cwd() raises), and the answer decides whether stdout carries
    # the return path. Only a removal that pulls the directory out from under
    # the caller warrants teleporting their shell; `camp rm --name other` run
    # from elsewhere must leave the shell where it is.
    ws_dir = workspace_dir(group["group"]["name"], slug, env=env)
    try:
        cwd_inside_ws = Path.cwd().resolve().is_relative_to(ws_dir.resolve())
    except OSError:
        cwd_inside_ws = False

    # Ownership notice: surfaced before anything proceeds, same posture as
    # the session guard below. A malformed hosts.toml is a clean fatal error,
    # not a notice — never a raw traceback.
    mpath = manifest_path_for(group["group"]["name"], slug, env=env)
    try:
        notice = _ownership_notice(mpath, env)
    except HostConfigError as e:
        _die(f"camp remove: {e}")
    if notice:
        print(notice, file=sys.stderr)

    # Session guard: refuse BEFORE anything is stopped or killed (and before
    # the dry-run report) so a rejected removal — real or previewed — has
    # changed nothing. Only a running Claude conversation rooted in the
    # workspace, in tmux or not, blocks; the answer is read from the process table each
    # time, and a table camp could not read is a REFUSAL, never "nothing
    # running". --force skips the guard and kills what it would have refused.
    resolved_env = dict(env) if env is not None else dict(os.environ)
    from ..launch import teardown_guard, workspace_processes

    group_name = group["group"]["name"]
    table, table_error = _read_process_table(workspace_processes)
    if not force:
        if table is None:
            _die(
                f"camp remove: {table_error} — removal is irreversible, so camp "
                "refuses rather than assume no conversation is running in the "
                "workspace; re-run with --force to remove it anyway"
            )
        lineage = workspace_processes.caller_lineage(table, os.getpid())
        running = teardown_guard.running_conversations(ws_dir, table, spared=lineage)
        if running:
            print(
                teardown_guard.render_running_block(slug, running, group_name=group_name),
                file=sys.stderr,
            )
            sys.exit(1)
        unlocatable = teardown_guard.unlocatable_conversations(table, spared=lineage)
        if unlocatable:
            print(
                teardown_guard.render_unlocatable_block(slug, unlocatable, group_name=group_name),
                file=sys.stderr,
            )
            sys.exit(1)
    elif table is None:
        print(
            f"camp remove: {table_error}; processes still rooted in the workspace "
            "are not reaped (--force)",
            file=sys.stderr,
        )

    try:
        preflight_break(group_name, slug, env=env, force=force)
    except Exception as e:
        _die(_verb_line("remove", e))

    parked = _parked_conversation_count(ws_dir, resolved_env)

    if dry_run:
        _report_removal_plan(
            group_name, slug, ws_dir, table, parked=parked, force=force,
            workspace_processes=workspace_processes, env=resolved_env,
        )
        return

    try:
        require_writable_worktrees_root("remove", slug, ws_dir)
    except ReconcileError as e:
        _die(str(e))

    target = _session_to_stop(group_name, slug, env=resolved_env, force=force)
    if target is None:
        stop_last = None
    elif target.cmux is not None:
        stop_last = _stop_cmux_row(group_name, slug, target, env=resolved_env, force=force)
    else:
        stop_last = target if _caller_inside_session(target.name, table, workspace_processes) else None
        if stop_last is None:
            _stop_workspace_session(group_name, slug, ws_dir, force=force)
    _reap_workspace_processes(ws_dir, force=force, workspace_processes=workspace_processes)

    if parked:
        noun = "conversation" if parked == 1 else "conversations"
        print(
            f"camp remove: discarding {parked} parked {noun} in this workspace",
            file=sys.stderr,
        )

    try:
        # ManifestError is an Exception; the single handler covers it.
        result = reconcile_break(group, slug, env=env, force=force)
    except Exception as e:
        _die(_verb_line("remove", e))

    removed = result.get("removed", [])
    errors = result.get("errors", [])

    # Per-member removal failures come back as status="ok_with_errors" with
    # the un-removed members still listed in the manifest. Reporting "removed" +
    # exit 0 here would tell a scripted caller teardown succeeded when it did not.
    # Surface the failures on stderr, suppress the success line, and exit nonzero.
    if result.get("status") == "ok_with_errors" or errors:
        if removed:
            print(
                f"camp remove: partially removed worktree {slug!r} "
                f"(removed: {', '.join(removed)})",
                file=sys.stderr,
            )
        else:
            print(f"camp remove: failed to remove worktree {slug!r}", file=sys.stderr)
        for e in errors:
            print(f"  {e}", file=sys.stderr)
        sys.exit(1)

    print(
        f"camp remove: removed worktree {slug!r} ({', '.join(removed)})",
        file=sys.stderr,
    )

    # The caller's shell is now sitting in a deleted directory — hand it the
    # first member's repo_root as the ONLY stdout line so the shellenv wrapper
    # can cd there. Without the wrapper active (no CAMP_SHELL_INTEGRATION
    # marker) the printed path is inert; nudge once, same as `camp new`.
    if cwd_inside_ws and group["members"]:
        if "CAMP_SHELL_INTEGRATION" not in os.environ:
            print(
                '  tip: run eval "$(trailhead shellenv)" so `camp remove` returns '
                "you to the group repo automatically",
                file=sys.stderr,
            )
        print(str(group["members"][0]["repo_root"]))
    if stop_last is not None:
        _stop_session_last(stop_last, env=resolved_env)


def _cmd_rebase_group_cli(
    args: list[str],
    group: dict,
    env: dict[str, str] | None,
    dry_run: bool,
) -> None:
    """camp rebase [--onto <branch>] [--name <slug>]"""
    import subprocess
    from ..spine import _die
    from ..group.manifest import manifest_path_for, read_central_manifest

    parser = group_verb_parser("rebase", dry_run=True)
    parser.add_argument("--onto", default=_DEFAULT_REBASE_ONTO)
    parser.add_argument("--name", metavar="SLUG")
    parsed = parser.parse_args(args)
    onto = parsed.onto
    slug = _slug_from_name_or_cwd(group, verb="rebase", name=parsed.name, env=env)

    group_name = group["group"]["name"]
    mpath = manifest_path_for(group_name, slug, env=env)

    try:
        mdata = read_central_manifest(mpath)
    except Exception as e:
        _die(f"camp rebase: {e}")

    if dry_run:
        print(f"[dry-run] would rebase worktree {slug!r} onto {onto}", file=sys.stderr)
        return

    errors = []
    for m in mdata.get("members", []):
        wt_path = Path(m["worktree_path"])
        if not wt_path.is_dir():
            continue
        r = subprocess.run(
            ["git", "-C", str(wt_path), "rebase", onto],
            capture_output=True,
            text=True,
            check=False,
        )
        if r.returncode != 0:
            errors.append(f"{m['name']}: {r.stderr.strip()}")

    if errors:
        for e in errors:
            print(f"camp rebase: {e}", file=sys.stderr)
        sys.exit(1)

    print(f"camp rebase: {slug!r} rebased onto {onto}")
