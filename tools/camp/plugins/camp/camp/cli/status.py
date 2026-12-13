"""The status / metadata command group: ``--version``, ``--which``, ``status``.

``_cmd_version`` / ``_cmd_which`` print the resolved binary path (and, for
version, the active group if resolvable from cwd). ``_cmd_status_group_cli`` is
the group-aware status report: a per-member provision-state view with structured
0/2/3 exit codes when a slug resolves, or the fleet-wide git-status table
otherwise.
"""
from __future__ import annotations

import argparse
import os
import sys
from typing import TYPE_CHECKING

from .dispatch import _SELF, _VERSION, _slug_from_name_or_cwd
from .parser import group_verb_parser

if TYPE_CHECKING:
    from ..host.config import Host


def _cmd_version() -> None:
    print(f"camp {_VERSION}")
    print(f"binary: {_SELF}")
    _print_active_group()


def _cmd_capabilities(rest: list[str]) -> None:
    """`camp capabilities --json`: the optional features this camp supports, so a
    caller can refuse to rely on a camp that predates one."""
    import json

    from ..provision.wrapper import CAPABILITIES
    from .parser import CampParser

    parser = CampParser(verb="capabilities")
    parser.add_argument("--json", action="store_true", required=True)
    parser.parse_args(rest)
    print(json.dumps({"capabilities": list(CAPABILITIES)}))


def _print_active_group() -> None:
    """Print the active group (and slug, if any) for the --version header.

    Delegates to `_resolve_group_for_command` — the same resolver group-aware
    commands use — instead of reimplementing config loading and --group
    override parsing. That resolver raises GroupConfigError for a malformed
    config; --version reports it without exiting non-zero (printing the
    version must never hard-fail), unlike `camp status` and other group
    commands, which surface a config error as a hard failure.
    """
    import sys as _sys
    from pathlib import Path

    from .dispatch import _resolve_group_for_command

    try:
        group, _env = _resolve_group_for_command(_sys.argv[1:])
    except Exception as e:
        print(f"group: (config error: {e})")
        return
    if group is None:
        print("group: (not resolved from cwd)")
        return

    from ..group.resolve import resolve_from_cwd

    try:
        group_name, slug = resolve_from_cwd(Path.cwd(), [group])
        print(f"group: {group_name}" + (f" (slug: {slug})" if slug else " (fleet view)"))
    except Exception:
        print("group: (not resolved from cwd)")


def _cmd_which() -> None:
    print(str(_SELF))


def _parse_status_args(args: list[str]) -> argparse.Namespace:
    """Parse `camp status`'s arguments — the one declaration the local and the
    cross-host form share, so a flag one accepts the other accepts too.

    `--name` selects one workspace and `--stale` ranks the group's, so the two
    ask for different views. Both are things the operator typed, and widening
    to the fleet would answer by discarding one of them — refused here, for
    both forms.
    """
    parser = group_verb_parser("status", dry_run=True)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--name", metavar="SLUG")
    parser.add_argument("--stale", action="store_true")
    parser.add_argument("--days", metavar="N")
    parsed = parser.parse_args(args)
    if parsed.stale and parsed.name is not None:
        parser.die(
            "--name and --stale are mutually exclusive — --name selects one "
            "workspace and --stale ranks the group's"
        )
    return parsed


def _running_conversation_count(ws_dir) -> int | None:
    """How many Claude conversations are rooted at or under *ws_dir*, by the check
    `camp rm` refuses on (the caller's own lineage spared), or None when camp
    cannot tell: the process table cannot be read, or a Claude process's working
    directory cannot be read."""
    from ..launch import teardown_guard, workspace_processes

    try:
        table = workspace_processes.read_table()
    except workspace_processes.ProcessTableUnreadable:
        return None
    lineage = workspace_processes.caller_lineage(table, os.getpid())
    if teardown_guard.unlocatable_conversations(table, spared=lineage):
        return None
    return len(teardown_guard.running_conversations(ws_dir, table, spared=lineage))


def _cmd_status_host_cli(
    args: list[str],
    host: "Host",
    *,
    dry_run: bool,
    connect_timeout: float,
) -> None:
    """camp status --host <name> [--group <g>] [--name <slug>] [--json]
    [--stale [--days N]] — hand this process to the far side's own
    `camp status`.

    Decided here, before any machine is contacted: the arguments parse under
    local status's own declaration (`_parse_status_args`, which also refuses
    `--name` with `--stale`), a `--name` slug is safe to forward
    (`require_one_raw_slug`), and the group resolves on this machine
    (`resolve_cross_host_group`) and is forwarded by name. Without `--name`
    the far side answers with its fleet view: its cwd is a fresh login's
    `$HOME`, which names no workspace. Every flag given is forwarded, and
    *dry_run* (the router's answer) as `--dry-run`.

    The handoff requests no terminal, so `--json` stdout stays apart from
    stderr, and ssh exits with the far side's structured status code
    (0 ready, 2 pending, 3 failed) for a script to branch on.
    """
    from ..host.handoff import handoff, remote_camp_argv
    from .session import require_one_raw_slug, resolve_cross_host_group

    parsed = _parse_status_args(args)
    if parsed.name is not None:
        require_one_raw_slug("status", [parsed.name])
    group_name = resolve_cross_host_group("status", parsed.group, dict(os.environ))

    camp_args = ["status", "--group", group_name]
    if parsed.name is not None:
        camp_args += ["--name", parsed.name]
    if parsed.json:
        camp_args.append("--json")
    if parsed.stale:
        camp_args.append("--stale")
    if parsed.days is not None:
        camp_args += ["--days", parsed.days]
    if dry_run:
        camp_args.append("--dry-run")
    handoff(
        remote_camp_argv(
            host, camp_args, connect_timeout=connect_timeout, terminal=False
        )
    )


def _cmd_status_group_cli(
    args: list[str],
    group: dict,
    env: dict[str, str] | None,
    dry_run: bool,
) -> None:
    """camp status [--name <slug>] [--json]

    Scoped (a slug resolvable via --name or cwd): emit the per-member
    provision-state report with STRUCTURED EXIT CODES so the in-session agent can
    branch programmatically — 0=all ready, 2=some pending, 3=some failed. These
    codes are driven by boot-readiness (provision_state) ALONE, never by
    work-readiness — a workspace whose members are boot-ready but still
    installing dependencies exits 0. --json prints the stable report shape on
    stdout, which additionally carries `work_code` — the same 0/2/3-style
    rollup over work-readiness, exposed for a consumer that reads only the
    exit code and wants that fact too without it ever changing the exit code.
    Each member in the JSON report also carries the branch-drift facts the
    text suffix below is rendered from — `branch`, `base`, `ahead`, `behind`
    (`null` when the worktree is absent or `base` does not resolve locally),
    and `upstream` (`ok` / `gone` / `none`) — always present on this path.
    The report also carries a top-level `running_conversations`: how many Claude
    conversations are rooted at or under the workspace, counted as `camp rm`
    counts them with the caller's own process lineage spared, or `null` when
    camp cannot tell (the process table cannot be read, or a Claude process's
    working directory cannot be read). The text output carries no such line.

    Text output is line-oriented and STABLE for agent parsing, workspace
    rollup first, then per-member, then per-task detail:
        camp status: <slug> — <header>
          <member>: <provision_state> / work: <work_state>[ (<reason>)][ [behind N]][ [ahead N]][ [upstream gone]]
            <task-name>: <state>          # one per task, manifest insertion order

    The bracketed drift suffix appears only for a member that actually has
    drift — `behind`/`ahead` > 0, or `upstream == "gone"` — in that order; a
    clean member's line renders exactly as before. Drift never changes the
    exit code.

    <header> is derived from both facts (see provision.lifecycle.status_header):
    "ready", "ready, work pending", "ready, work failed", "provisioning", or
    "failed" — never the old hardcoded "provisioning" regardless of state.

    Each member line is indented two spaces; its per-task sub-lines are indented
    four spaces and appear in the member's manifest task-insertion order. A
    member with no tasks emits no sub-lines. Per-task detail never changes the
    exit code — a ready member with a failed OPTIONAL task stays exit 0 with the
    failed task listed. Task-level failure reasons are omitted from the text
    (they may be multi-line stderr excerpts); read --json for the full map.

    Fleet view (no slug): the git-status table across all worktrees (exit 0).

    `--stale` is a fleet question — it ranks the group's workspaces by idleness
    — so it answers in the fleet view even when the current directory sits in a
    workspace, annotating each row with `idle_days` against a `--days`
    threshold. Paired with an explicit `--name` it refuses instead: that is two
    typed flags asking for different views, and widening would drop one.
    """
    import json as _json
    from ..provision.lifecycle import cmd_status_group, provision_status_code, status_header

    parsed = _parse_status_args(args)
    as_json = parsed.json

    # Resolve a slug from --name or cwd; if found, emit the provision-state view.
    slug = _slug_from_name_or_cwd(
        group, verb="status", name=parsed.name, allow_none=True, env=env
    )

    # A slug resolved from cwd is an inference, not an instruction: `--stale`
    # widens past it to the fleet the flag is about. Nothing the operator typed
    # is dropped doing so — the explicit collision is already refused above.
    if slug is not None and not parsed.stale:
        try:
            code, report = provision_status_code(group, slug, env=env, drift=True)
        except Exception as e:
            print(f"camp status: {e}", file=sys.stderr)
            sys.exit(1)

        if as_json:
            from ..group.manifest import workspace_dir

            report["running_conversations"] = _running_conversation_count(
                workspace_dir(group["group"]["name"], slug, env=env)
            )
            print(_json.dumps(report))
        else:
            print(f"camp status: {slug} — {status_header(report)}")
            for m in report["members"]:
                line = f"  {m['name']}: {m['provision_state']} / work: {m['work_state']}"
                if m.get("reason"):
                    line += f" ({m['reason']})"
                if m.get("behind"):
                    line += f" [behind {m['behind']}]"
                if m.get("ahead"):
                    line += f" [ahead {m['ahead']}]"
                if m.get("upstream") == "gone":
                    line += " [upstream gone]"
                print(line)
                for task_name, info in (m.get("tasks") or {}).items():
                    print(f"    {task_name}: {info.get('state', '?')}")
        sys.exit(code)

    from ..spine import stale_days_or_die

    # Validated whether or not --stale was passed, matching the standalone path:
    # a malformed --days is a typo worth reporting either way.
    stale_days = stale_days_or_die(parsed.days) if parsed.stale else None
    if not parsed.stale:
        stale_days_or_die(parsed.days)

    try:
        result = cmd_status_group(group, slug=None, env=env, stale_days=stale_days)
    except Exception as e:
        print(f"camp status: {e}", file=sys.stderr)
        sys.exit(1)

    if as_json:
        print(_json.dumps(result))
        return

    worktrees = result.get("worktrees", [])
    if not worktrees:
        print("camp status: no active worktrees — use 'camp <slug>' to create one")
        return

    print(f"{'SLUG':<24}  {'BRANCH':<30}  MEMBERS")
    print("-" * 72)
    for wt in worktrees:
        slug = wt.get("slug", "?")
        branch = wt.get("branch", "")
        members = wt.get("members", [])
        parts = []
        for m in members:
            name_str = m.get("name", "?")
            if not m.get("present", True):
                parts.append(f"{name_str}[MISSING]")
            else:
                dirty = m.get("dirty_files", 0)
                ahead = m.get("unpushed_commits", 0)
                flags = ""
                if dirty:
                    flags += f" +{dirty}dirty"
                if ahead:
                    flags += f" +{ahead}ahead"
                parts.append(f"{name_str}{flags}")
        repo_str = "  ".join(parts) if parts else "(no members)"
        stale_marker = f"  [STALE {wt.get('idle_days', 0)}d]" if wt.get("stale") else ""
        print(f"{slug:<24}  {branch:<30}  {repo_str}{stale_marker}")
