#!/usr/bin/env python3
"""The craft worker guard: the rules that confine a run worker, harness-neutral and stdlib-only.

A run worker is an agent that some shipped step file (`skills/*/steps.json`) names as a worker step's
`agent`, or as the `agent` of one of a worker step's `branches` (a group step starts one worker per branch). The
harness entry (trailhead/harness/claude_code_pre_tool_use.py) resolves the calling agent to a
role and calls `decide(role, tool_name, tool_input, payload)` before every Read, Grep, Glob, Write, Edit,
MultiEdit and NotebookEdit. A role no step file names (the executor, the planner) is not judged here, nor is
any other tool. The hook's matcher also names WebSearch and WebFetch.

For a run worker the guard denies:

    vault-read            a Read, Grep or Glob whose target, search root (the working directory when
                          omitted) or glob pattern base is at, under or an ancestor of any lore vault root
                          (the vaults `lore vault ls --json` lists, the core vault included, and the roots
                          in LORE_VAULT_GUARD_ROOT, as lore's own vault write guard reads them);
    plugin-read           a read at, under or above (a search that would reach it) the craft plugin root
                          (CLAUDE_PLUGIN_ROOT, else the directory above this script), or the source copy of
                          the plugin inside the install's stamped trailhead checkout
                          (`<checkout>/tools/craft/plugins/craft`, the checkout read from
                          `provenance.json` in the state directory), other than the files the role's own steps
                          declare as their `procedure` (the union when one role serves several steps; the
                          same relative paths under either root). When the guard cannot learn the checkout
                          (no stamp) only the composed plugin root is protected: the source copy is then
                          an unprotected gap;
    write-outside-attempt a Write, Edit, MultiEdit or NotebookEdit whose target is not inside the attempt
                          folder of the open run's current worker, or when that folder is or sits under a
                          symlink; except that the roles in TREE_WRITER_ROLES (the execute build roles
                          execute-executor and execute-assumption-prover, and execute-simplifier) may also write
                          inside the working directory's repository (from a camp workspace root, which is not a
                          checkout, the member repository the run claimed, read from the run's claim result and
                          listed by the workspace manifest),
                          but never into a run directory of the placement, a vault or a `.git` folder;
    read-outside-scope    a Read, Grep or Glob whose target, search root or pattern base is not under the
                          working directory or that directory's git repository root, under the run directory
                          of the run the worker belongs to (the union of its candidate runs' directories when
                          several are open), or one of the role's declared procedure files; a worker whose
                          step holds a web tool may read only its step's declared input files in the run
                          directory, its own step's step.json, its own attempt folder and its procedure.
                          Compared after `os.path.realpath` and case-sensitively, never casefolded to allow.
                          The vault and plugin rules are judged first and keep their names;
    no-open-run           any call when no run is open for the working directory's repository;
    ambiguous-run         a write by a role that is the current worker of more than one open run of the
                          working directory's repository when its target is inside none of those runs' open
                          attempt folders, so the guard cannot tell which run it belongs to; the denial is
                          recorded in each of those runs' denials files. A write inside one of them is judged
                          against that run, and a read is judged by the read rules alone, which hold for
                          every run alike;
    no-current-worker     a write when the run's current step is not one this role is the worker of, or its
                          worker branch has no open attempt (with several runs open, the run a worker belongs
                          to is the one whose current step it is the open worker of; none such is this rule),
                          and a write inside the attempt folder of a branch of the current step that this
                          role is not the worker of;
    web-fetch             any WebFetch;
    web-query             a WebSearch by a role whose current step does not declare it in `tools`, whose
                          query carries a `:` or a word led by `-` or `+` (OR and double quotes are the only
                          syntax allowed), has a word that is neither a template word (existing, library,
                          service, product) nor a word of the title or value claim in the step's declared
                          web-safe input file (case, a trailing s and a hyphen split do not matter), or is the
                          third search of one attempt. Each search that passes the word checks appends one
                          line to WEB_COUNT_FILE in the run directory, outside every attempt folder; `search_count`
                          reads the lines of one attempt back. A denial for a word names the
                          rejected words (each distinct word once, in query order) in the reason the hook
                          returns, never in the denials log; every other cause names none;
    retired-role          any Read, Grep, Glob or write by a role no step file names that an open run started
                          (below);
    oneoff-write          any Write, Edit, MultiEdit or NotebookEdit by the one-off worker (below);
    unresolvable          a call whose paths, working directory or run state cannot be resolved.

The one-off worker. `oneoff-worker` is the agent the engine starts for an operator's one-off request in a run
(`run_engine.py oneoff`); no step file names it, and it is judged by that role name alone, before and
apart from the step-file roles above, so no rule about "a role no step file names" applies to it. It holds Read,
Grep and Glob and nothing else (the engine refuses a one-off role that holds more). Its reads obey vault-read,
plugin-read (only its own agent file is declared) and
read-outside-scope, the last scoped to the runs of the working directory's repository whose `oneoff` branch has a
worker started and not finished (with none, to the working tree alone, and a run with no open one-off is outside
its scope); every file-tool write is `oneoff-write`; WebFetch is `web-fetch` and WebSearch `web-query`. Its denials
are recorded in the runs it is scoped to. Every other role, the executor included, is untouched by it.

A group step's branches are judged by role: a role is the current worker of every open branch whose declared
agent it is, and a write is allowed inside the open attempt of any of them. The invariant is one agent per branch:
the step loader refuses a group step whose branches name one agent (`branches-share-agent`), so a branch's
worker can write only into its own attempt and a write into a sibling branch's attempt is `no-current-worker`.

The retired role. A role that no step file names and that is not the one-off worker is not judged, with one
exception: when some open run of the working directory's repository has a `worker-started` event of that role
on a step branch (a run that began before its agent was removed from the step file), the role is denied every
Read, Grep, Glob, Write, Edit, MultiEdit and NotebookEdit as `retired-role`, and the denial is recorded in each of
those runs' denials files. A role that only a one-off started (events on the `oneoff` branch), a run whose state
cannot be read and a repository with no open run leave the role unjudged. The one-off worker is judged first, by
its own rules, so this rule never reaches it.

Paths are resolved on every call: `~` and relative paths first (relative to the payload's `cwd`), then
`os.path.realpath`, so a symlink or a `..` cannot name a protected place another way. Read denials also
casefold, so a case variant cannot either; a write's real target is compared with the real attempt folder
exactly, so a case variant of the attempt folder on a case-sensitive filesystem is outside it. The guard reads
the run through run_dir.py's own reader
(the event log), so "open run" and "current worker" mean what the engine means; it never writes run state.

A deny prints one line naming role, tool and rule (never a path or content, except that a `web-query` refusal for
a word also names the agent's own rejected query words, as the web-query entry says) and appends
`<UTC time> role=<role> tool=<tool> rule=<rule>` to `<run directory>/worker-denials.log` (DENIALS_FILE), with
` log-only` appended to a line the off switch let through; `latest_denial(run, role)` reads the last blocking
line of that role back, and the run engine names it when it parks a run after the worker's second failure. A
denial with no open run has no file to go into and is only printed.

Off switch. The operator sets CRAFT_WORKER_GUARD_LOG_ONLY=1 (also true, yes, on) in the harness's
environment to make the guard log-only: a call that would be denied is allowed and its line is still
written. Every deny message names this variable. A worker cannot set it.

Not covered: a Bash call. Several run workers hold Bash (the build roles, the test runner, the drift gate and the
code and security reviewers), and nothing here judges it, so the Write boundary above does not bind what a shell
command writes or reads. Only the one-off worker is without one: it holds Read, Grep and Glob, and the engine refuses
a one-off role that holds more. A tree writer may also write configuration of the harness inside the repository
(settings, hooks and rules files in the working tree are not special to this guard). A search from a working tree
that holds a symlink into a vault is not covered either (the symlink is only followed when it is the search root or
part of the pattern base).
A vault outside the lists above is not known to the guard.
"""

from __future__ import annotations

import json
import os
import re
import stat
import sys
import unicodedata
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import events  # noqa: E402
import run_dir  # noqa: E402
import steps  # noqa: E402

LOG_ONLY_ENV = "CRAFT_WORKER_GUARD_LOG_ONLY"
DENIALS_FILE = "worker-denials.log"
WORKER_BRANCH = "worker"
ADVISOR_BRANCH = steps.ADVISOR_BRANCH
CLAIM_RESULT_FILE = "claim-result.json"
TREE_WRITER_ROLES = frozenset({"execute-executor", "execute-assumption-prover", "execute-simplifier"})
ONEOFF_ROLE = "oneoff-worker"
WEB_DOMAIN_FILTERS = ("allowed_domains", "blocked_domains")
ONEOFF_BRANCH = "oneoff"
READ_TOOLS = ("Read", "Grep", "Glob")
WEB_FETCH = "WebFetch"
WEB_SEARCH = "WebSearch"
WEB_TEMPLATE_WORDS = frozenset({"existing", "library", "service", "product"})
WEB_QUERY_KEYS = ("title", "value_claim")
WEB_SEARCHES_PER_ATTEMPT = 2
WEB_COUNT_FILE = "web-search-attempts.log"
WORD_RE = re.compile(r"[^\W_]+")
WRITE_TOOLS = {"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path", "NotebookEdit": "notebook_path"}
ROLE_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,59}$")
TOOL_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,39}$")
DENIAL_RE = re.compile(
    r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ (role=([a-z0-9-]+) tool=[A-Za-z0-9_]+ rule=[a-z-]+)( log-only)?$"
)
LOG_ONLY_MARK = " log-only"
FAILURE_DENIALS_FOLDER = "failure-denials"
FAILURE_DENIAL_MAX_BYTES = 512
_FAILURE_DENIAL_RE = re.compile(r"role=([a-z0-9-]+) tool=([A-Za-z0-9_]+) rule=([a-z-]+)")
PROVENANCE_FILE = "provenance.json"
PLUGIN_SOURCE = Path("tools") / "craft" / "plugins" / "craft"
GLOB_CHARS = set("*?[{")
LORE_TIMEOUT_SECONDS = 20
DENIALS_TAIL_BYTES = 1 << 16


class _Deny(Exception):
    def __init__(self, rule: str, roots: list | None = None, candidates: list | None = None):
        super().__init__(rule)
        self.rule = rule
        self.roots = roots or []
        self.candidates = candidates or []


def _fold(path: str) -> str:
    return os.path.realpath(path).casefold()


def _within(target: str, root: str) -> bool:
    return target == root or target.startswith(root.rstrip(os.sep) + os.sep)


def worker_steps(plugin_root: Path) -> list[dict]:
    """The worker branches every shipped step file declares, one entry per branch: {"name" (the step), "branch",
    "agent", "procedure" (absolute paths), "tools", "inputs" (the lists the step declares, None when it declares
    none)}. A worker step without `branches` has the one branch `worker`; every ask step has the one worker branch
    `advisor`, the advisor it declares or else the shared stop advisor."""
    out = []
    for path in sorted(Path(plugin_root).glob("skills/*/steps.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        for step in doc["steps"]:
            if step.get("kind") == "ask":
                declared = [{**steps.advisor_of(step), "name": ADVISOR_BRANCH}]
            elif step.get("kind") != "worker":
                continue
            else:
                declared = step["branches"] if "branches" in step else [{**step, "name": WORKER_BRANCH}]
            for branch in declared:
                agent, procedure = branch["agent"], branch["procedure"]
                if not (isinstance(agent, str) and ROLE_RE.fullmatch(agent) and isinstance(procedure, list)):
                    raise ValueError(f"{path.name}: step {step.get('name')!r} has a malformed agent or procedure")
                out.append(
                    {
                        "name": step["name"],
                        "branch": branch["name"],
                        "agent": agent,
                        "procedure": [str(Path(plugin_root) / rel) for rel in procedure],
                        "tools": branch.get("tools"),
                        "inputs": branch.get("inputs"),
                    }
                )
    return out


def _plugin_root(env) -> Path:
    return Path(env.get("CLAUDE_PLUGIN_ROOT") or Path(__file__).resolve().parents[1])


def unavailable_line(agent_type, plugin_root: Path | None = None) -> str | None:
    """For a caller that cannot reach the guard's entry: the deny line for a run worker, else None."""
    if not (isinstance(agent_type, str) and agent_type.startswith("craft:")):
        return None
    role = agent_type[len("craft:") :]
    if role == ONEOFF_ROLE:
        return f"worker guard denied role={role} rule=guard-unavailable"
    try:
        named = {s["agent"] for s in worker_steps(plugin_root or _plugin_root(os.environ))}
    except Exception:
        return f"worker guard denied role={role} rule=guard-unavailable"
    return f"worker guard denied role={role} rule=guard-unavailable" if role in named else None


# -- resolving paths --------------------------------------------------------


def _home(env) -> str:
    home = env.get("HOME", "")
    if not os.path.isabs(home):
        raise _Deny("unresolvable")
    return home


def _text(value, *, optional: bool = False):
    if value is None and optional:
        return None
    if not isinstance(value, str) or not value or "\x00" in value:
        raise _Deny("unresolvable")
    return value


def _absolute(raw: str, cwd: str, env) -> str:
    if raw == "~" or raw.startswith("~/"):
        raw = _home(env) + raw[1:]
    elif raw.startswith("~"):
        raise _Deny("unresolvable")
    return raw if os.path.isabs(raw) else os.path.join(cwd, raw)


def _pattern_base(pattern: str, root: str, env) -> str:
    """The longest leading part of a glob pattern with no glob character, as an absolute path."""
    if pattern == "~" or pattern.startswith("~/"):
        pattern = _home(env) + pattern[1:]
    parts = pattern.split("/")
    keep = []
    for part in parts:
        if GLOB_CHARS & set(part):
            break
        keep.append(part)
    base = "/".join(keep)
    if os.path.isabs(pattern):
        return base or "/"
    return os.path.join(root, base) if base else root


def _targets(tool: str, tool_input, cwd: str, env) -> list[str]:
    """The real paths a read tool call reaches: its target, search root and pattern base."""
    if not isinstance(tool_input, dict):
        raise _Deny("unresolvable")
    if tool == "Read":
        return [os.path.realpath(_absolute(_text(tool_input.get("file_path")), cwd, env))]
    given = _text(tool_input.get("path"), optional=True)
    root = os.path.realpath(_absolute(given, cwd, env)) if given else os.path.realpath(cwd)
    pattern = _text(tool_input.get("pattern")) if tool == "Glob" else _text(tool_input.get("glob"), optional=True)
    found = [root]
    if tool == "Grep":
        _text(tool_input.get("pattern"))
    if pattern:
        found.append(os.path.realpath(_pattern_base(pattern, root, env)))
    return found


# -- vault roots ------------------------------------------------------------


def _state_dir(env) -> Path | None:
    override = env.get("TRAILHEAD_STATE_DIR", "")
    if override and os.path.isabs(override):
        return Path(override)
    xdg = env.get("XDG_STATE_HOME", "")
    if xdg and os.path.isabs(xdg):
        return Path(xdg) / "trailhead"
    home = env.get("HOME", "")
    return Path(home) / ".local" / "state" / "trailhead" if os.path.isabs(home) else None


class _Lore:
    """One `lore vault ls --json` answer per call of the guard, shared by the vault list and the run reader."""

    def __init__(self, runner):
        self.runner = runner or events.lore_runner
        self.answers = {}

    def __call__(self, argv, stdin=None):
        key = tuple(argv)
        if key not in self.answers:
            self.answers[key] = self.runner(argv)
        return self.answers[key]


def _vault_roots(env, lore: _Lore) -> list[str]:
    roots = [r for r in env.get("LORE_VAULT_GUARD_ROOT", "").split("\n") if os.path.isabs(r)]
    try:
        done = lore(["vault", "ls", "--json"])
        if done.returncode == 0:
            listed = json.loads(done.stdout)
            roots += [v["path"] for v in listed if isinstance(v.get("path"), str) and os.path.isabs(v["path"])]
    except Exception:
        pass
    state = _state_dir(env)
    if state is not None:
        roots.append(str(state / "core-vault"))
    if not roots:
        raise _Deny("unresolvable")
    return sorted({_fold(r) for r in roots})


def _touches_a_vault(target: str, roots: list[str]) -> bool:
    folded = target.casefold()
    return any(_within(folded, r) or _within(r, folded) for r in roots)


# -- the open run -----------------------------------------------------------


def _open_branches(state, role: str, steps: list[dict]) -> list[str]:
    """The branches of the run's current step this role is the worker of and that have an open attempt."""
    return [
        s["branch"]
        for s in steps
        if s["name"] == state.step
        and s["agent"] == role
        and state.branches.get(s["branch"]) is not None
        and state.branches[s["branch"]].open
    ]


def _is_current_worker(state, role: str, steps: list[dict]) -> bool:
    return bool(_open_branches(state, role, steps))


def _open_run_reads(cwd: str, env, lore: _Lore, now, skip_empty: bool = False) -> list:
    """`run_dir.read_run`'s (runid, run root, state, gaps) for every open run of the working directory's repository,
    raising `run_dir.Refusal` as run_dir does. With skip_empty, a runs folder that holds no run folder answers none
    without the event log being read."""
    ctx = run_dir.Ctx(SimpleNamespace(vault=None), run_dir._git, env, now, lore, None, lambda: "000000")
    pl = run_dir._place(ctx.git, cwd, env)
    if skip_empty and not _holds_a_run_folder(pl.runs_root):
        return []
    return [run_dir.read_run(ctx, cwd, o["runid"]) for o, _ in run_dir._open_runs(ctx, pl)]


def _open_run(role: str, cwd: str, env, lore: _Lore, now, steps: list[dict]):
    """(run root, state) of the run `role` is working for: the one open run, else the open run whose current
    step has this role's worker branch open. More than one such run is ambiguous-run, carrying each one's
    (run root, state, gaps) as candidates for a write to be placed by its target."""
    try:
        reads = _open_run_reads(cwd, env, lore, now)
    except run_dir.Refusal as refusal:
        raise _Deny("no-open-run" if refusal.code in ("no-open-run", "not-a-repo") else "unresolvable") from None
    if not reads:
        raise _Deny("no-open-run")
    if len(reads) > 1:
        reads = [r for r in reads if _is_current_worker(r[2], role, steps)]
        if not reads:
            raise _Deny("no-current-worker")
        if len(reads) > 1:
            raise _Deny("ambiguous-run", [r[1] for r in reads], [r[1:] for r in reads])
    _, root, state, gaps = reads[0]
    if gaps:
        raise _Deny("unresolvable")
    return root, state


def _oneoff_is_open(state) -> bool:
    here = [e["type"] for e in state.events if e["branch"] == ONEOFF_BRANCH]
    return sum(t.endswith(".worker-started.v1") for t in here) > sum(t.endswith(".worker-finished.v1") for t in here)


def _oneoff_runs(cwd: str, env, lore: _Lore, now) -> list:
    """(run root, state) of every open run of the working directory's repository with a one-off worker started on
    its `oneoff` branch and not yet finished; none when no run is open."""
    try:
        reads = _open_run_reads(cwd, env, lore, now)
    except run_dir.Refusal as refusal:
        if refusal.code in ("no-open-run", "not-a-repo"):
            return []
        raise _Deny("unresolvable") from None
    mine = [r for r in reads if _oneoff_is_open(r[2])]
    if any(r[3] for r in mine):
        raise _Deny("unresolvable")
    return [(r[1], r[2]) for r in mine]


def _holds_a_run_folder(runs_root: Path) -> bool:
    """Whether runs_root holds any directory: every run is opened with its folder, so none means no open run,
    and the event log need not be read to know it."""
    try:
        with os.scandir(runs_root) as entries:
            return any(e.is_dir(follow_symlinks=False) for e in entries)
    except OSError:
        return False


def _retired_run_roots(role: str, cwd, env, lore: _Lore, now) -> list:
    """The run directories of the open runs of the working directory's repository that started `role` on a step
    branch; none when no run is open, a run's state cannot be read, or only a one-off started it."""
    if not (isinstance(cwd, str) and os.path.isabs(cwd) and "\x00" not in cwd):
        return []
    try:
        reads = _open_run_reads(cwd, env, lore, now, skip_empty=True)
    except Exception:
        return []
    started = [
        r
        for r in reads
        if not r[3]
        and any(
            e["type"].endswith(".worker-started.v1") and e["branch"] != ONEOFF_BRANCH and e["data"].get("role") == role
            for e in r[2].events
        )
    ]
    return [r[1] for r in started]


def _claimed_member(cwd: str, root: Path) -> str | None:
    """The real path of the repository the run claimed, when `cwd` is a camp workspace root: the `target` of the
    run's claim result, accepted only when it is a member the workspace manifest lists directly under that root.
    None when `cwd` is not a workspace root, no claim is written or the claim names anything else."""
    found = run_dir.workspace_root(cwd)
    if found is None:
        return None
    try:
        named = json.loads(run_dir.read_regular_text(root / CLAIM_RESULT_FILE))["fields"]["target"][0]
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return None
    if not isinstance(named, str) or not os.path.isabs(named):
        return None
    member = os.path.realpath(named)
    members = run_dir._member_paths(found[0])
    listed = members is not None and member in members[1] and Path(member).parent == found[0]
    return member if listed and os.path.exists(os.path.join(member, ".git")) else None


def _tree_write_allowed(real: str, cwd: str, env, lore: _Lore, root: Path) -> bool:
    """Whether a build role (TREE_WRITER_ROLES) may write `real` (a real path): inside the working directory's
    repository (at a camp workspace root, which is not a checkout, inside the member repository the run claimed, and
    nowhere when it claimed none: the ancestor repository walk is never made from a workspace root),
    outside every run directory of the placement (the parent of this run's directory), outside any vault and
    outside any `.git` folder."""
    top = _claimed_member(cwd, root) if run_dir.workspace_root(cwd) is not None else _repository_root(cwd)
    if top is None or not _within(real, top):
        return False
    if _within(_fold(real), _fold(str(root.parent))) or _touches_a_vault(real.casefold(), _vault_roots(env, lore)):
        return False
    return not any(part.casefold() == ".git" for part in Path(os.path.relpath(real, top)).parts)


def _write_rule(
    role: str, tool: str, tool_input, cwd: str, env, root: Path, state, steps: list[dict], lore: _Lore
) -> str | None:
    target = _absolute(_text(tool_input.get(WRITE_TOOLS[tool])), cwd, env)
    if not _is_current_worker(state, role, steps):
        return "no-current-worker"
    real = os.path.realpath(target)
    mine = _open_branches(state, role, steps)
    for branch in mine:
        parts = run_dir._attempt_parts(state, branch, state.branches[branch].last)
        attempt = os.path.realpath(root.joinpath(*parts))
        if attempt == os.path.join(os.path.realpath(root), *parts) and _within(real, attempt):
            return None
    if role in TREE_WRITER_ROLES and _tree_write_allowed(real, cwd, env, lore, root):
        return None
    for branch in state.branches:
        if branch not in mine:
            folder = run_dir._attempt_parts(state, branch, 1)[:3]
            if _within(real, os.path.join(os.path.realpath(root), *folder)):
                return "no-current-worker"
    return "write-outside-attempt"


# -- the decision -----------------------------------------------------------


def _record(roots: list, role: str, tool: str, rule: str, now, log_only: bool) -> None:
    mark = LOG_ONLY_MARK if log_only else ""
    stamp = now().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    line = f"{stamp} role={role} tool={tool} rule={rule}{mark}\n"
    for root in roots:
        try:
            fd = os.open(root / DENIALS_FILE, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(line)
        except OSError:
            pass


def denials_size(run_root) -> int:
    """The byte length of a run directory's denial log (0 when there is none): a mark for `latest_denial`'s `since`."""
    try:
        return (Path(run_root) / DENIALS_FILE).stat().st_size
    except OSError:
        return 0


def latest_denial(run_root, role: str, since: int = 0) -> str | None:
    """`role=<r> tool=<t> rule=<x>` of the last denial of `role` that blocked a call in a run directory, or None.

    Another role's lines and the lines the off switch let through are not that role's blocking denials. With
    `since`, only lines written after that many bytes of the log (a `denials_size` mark) are read."""
    try:
        fd = os.open(Path(run_root) / DENIALS_FILE, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(since, f.tell() - DENIALS_TAIL_BYTES))
            text = f.read().decode("utf-8", "replace")
    except OSError:
        return None
    for line in reversed(text.splitlines()):
        found = DENIAL_RE.match(line)
        if found:
            if found.group(2) == role and not found.group(3):
                return found.group(1)
        elif line.strip():
            return None
    return None


def stored_failure_denial(run_root, seq: int) -> tuple[str, str, str] | None:
    """(role, tool, rule) of the denial the run engine stored when the worker step entered at `seq` went on past its
    final failure (`FAILURE_DENIALS_FOLDER`, files `<seq>-denial-<n>.txt`; the highest `n` counts), or None when it
    stored none or the file does not read as one denial."""
    folder = Path(run_root) / FAILURE_DENIALS_FOLDER
    try:
        if folder.is_symlink() or not folder.is_dir():
            return None
        names = [p for p in folder.glob(f"{seq:04d}-denial-*.txt") if p.stem.rsplit("-", 1)[1].isdecimal()]
        newest = max(names, key=lambda p: int(p.stem.rsplit("-", 1)[1]))
        fd = os.open(newest, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return None
            raw = os.read(fd, FAILURE_DENIAL_MAX_BYTES + 1)
        finally:
            os.close(fd)
        if len(raw) > FAILURE_DENIAL_MAX_BYTES:
            return None
        found = _FAILURE_DENIAL_RE.fullmatch(raw.decode("utf-8").strip())
    except (OSError, ValueError):
        return None
    return found.groups() if found else None


def search_count(run_root, key: str) -> int:
    """How many searches WEB_COUNT_FILE in a run directory holds for one attempt key (0 when there is no file).

    The file is read with `run_dir.read_regular_text`: a symlink, a FIFO or any other file that is not a regular
    file, or one that cannot be opened, counts as none."""
    try:
        text = run_dir.read_regular_text(Path(run_root) / WEB_COUNT_FILE)
    except (OSError, UnicodeDecodeError):
        return 0
    return sum(1 for line in text.splitlines() if line.split(" ")[0] == key)


def decide(role: str, tool_name, tool_input, payload, env=None, runner=None, now=None):
    """(allow, reason) for one tool call of the agent `role`."""
    env = os.environ if env is None else env
    now = now or (lambda: datetime.now(timezone.utc))
    steps = worker_steps(_plugin_root(env))
    oneoff = role == ONEOFF_ROLE
    unnamed = not oneoff and role not in {s["agent"] for s in steps}
    if tool_name not in READ_TOOLS and tool_name not in WRITE_TOOLS and tool_name not in (WEB_FETCH, WEB_SEARCH):
        return True, ""
    lore = _Lore(runner)
    cwd = payload.get("cwd") if isinstance(payload, dict) else None
    if unnamed:
        retired = _retired_run_roots(role, cwd, env, lore, now)
        if not retired:
            return True, ""
        return _verdict("retired-role", role, tool_name, retired, env, now)
    root = state = run_rule = None
    record_roots: list = []
    candidates: list = []
    try:
        if not (isinstance(cwd, str) and os.path.isabs(cwd) and "\x00" not in cwd):
            raise _Deny("unresolvable")
        if oneoff:
            runs = _oneoff_runs(cwd, env, lore, now)
            record_roots = [r for r, _ in runs]
            rule = _judge_oneoff(tool_name, tool_input, cwd, env, lore, steps, runs)
        else:
            try:
                root, state = _open_run(role, cwd, env, lore, now, steps)
                record_roots = [root]
            except _Deny as e:
                run_rule, record_roots, candidates = e.rule, e.roots, e.candidates
            except Exception:
                run_rule = "unresolvable"
            rule = _judge(role, tool_name, tool_input, cwd, env, lore, steps, root, state, run_rule, candidates)
    except _Deny as e:
        rule = e.rule
    except Exception:
        rule = "unresolvable"
    if rule is None:
        return True, ""
    return _verdict(rule, role, tool_name, record_roots, env, now)


def _verdict(rule: str, role: str, tool_name, record_roots: list, env, now):
    shown = tool_name if isinstance(tool_name, str) and TOOL_RE.fullmatch(tool_name) else "unknown"
    log_only = env.get(LOG_ONLY_ENV, "").strip().lower() in ("1", "true", "yes", "on")
    _record(record_roots, role, shown, rule, now, log_only)
    if log_only:
        return True, ""
    named = getattr(rule, "words", None)
    refused = f"; query words not accepted: {', '.join(named)}" if named else ""
    return False, (
        f"worker guard denied role={role} tool={shown} rule={rule}{refused}; "
        f"the operator can set {LOG_ONLY_ENV}=1 to log denials without blocking"
    )


def _stamped_checkout(env) -> Path | None:
    state = _state_dir(env)
    if state is None:
        return None
    try:
        data = json.loads((state / PROVENANCE_FILE).read_text(encoding="utf-8"))
        checkout = data["checkout"]
        return Path(checkout) if isinstance(checkout, str) and os.path.isabs(checkout) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _repository_root(cwd: str) -> str | None:
    here = os.path.realpath(cwd)
    while True:
        if os.path.exists(os.path.join(here, ".git")):
            return here
        parent = os.path.dirname(here)
        if parent == here:
            return None
        here = parent


def _declared_procedure(role: str, steps: list[dict], env) -> set[str]:
    """The real paths of the files the role's steps declare as procedure, under the composed plugin and the stamped
    source copy."""
    plugin = _plugin_root(env)
    roots = [plugin]
    checkout = _stamped_checkout(env)
    if checkout is not None:
        roots.append(checkout / PLUGIN_SOURCE)
    return {
        os.path.realpath(str(root / os.path.relpath(p, plugin)))
        for root in roots
        for s in steps
        if s["agent"] == role
        for p in s["procedure"]
    }


def _holds_web_tool(role: str, state, steps: list[dict]) -> bool:
    mine = [s for s in steps if s["agent"] == role]
    here = [s for s in mine if state is not None and s["name"] == state.step] or mine
    return any(WEB_SEARCH in (s["tools"] or []) for s in here)


def reads_outside_scope(role: str, targets: list[str], cwd: str, env, steps: list[dict], runs: list) -> bool:
    """Whether a read of `targets` (real paths) reaches beyond what a worker of `role` may read.

    `runs` is a list of (run directory, run state) the worker belongs to. The scope is the union over the runs."""
    procedure = _declared_procedure(role, steps, env)
    trees, run_roots, files = [], [], set()
    for root, state in runs:
        real = os.path.realpath(root)
        if not _holds_web_tool(role, state, steps):
            run_roots.append(real)
            continue
        here = [s for s in steps if s["agent"] == role and state is not None and s["name"] == state.step]
        for entry in here:
            files.update(os.path.realpath(os.path.join(real, name)) for name in entry["inputs"] or [])
            step_file = os.path.join(real, run_dir.STEPS_DIR, f"{state.seq:04d}-{state.step}", run_dir.STEP_FILE)
            files.add(os.path.realpath(step_file))
            branch = state.branches.get(entry["branch"])
            if branch is not None and branch.open:
                parts = run_dir._attempt_parts(state, entry["branch"], branch.last)
                run_roots.append(os.path.join(real, *parts))
    if not any(_holds_web_tool(role, state, steps) for _, state in runs):
        trees = [os.path.realpath(cwd)]
        top = _repository_root(cwd)
        if top is not None:
            trees.append(top)
    allowed = trees + run_roots
    return not all(t in procedure or t in files or any(_within(t, a) for a in allowed) for t in targets)


def _reads_plugin(role: str, targets: list[str], steps: list[dict], env) -> bool:
    """Whether a read reaches, or could reach, an undeclared file of the composed plugin or its source copy."""
    plugin = _plugin_root(env)
    roots = [plugin]
    checkout = _stamped_checkout(env)
    if checkout is not None:
        roots.append(checkout / PLUGIN_SOURCE)
    for root in roots:
        declared = {
            _fold(str(root / rel))
            for s in steps
            if s["agent"] == role
            for rel in (os.path.relpath(p, plugin) for p in s["procedure"])
        }
        folded = _fold(str(root))
        for t in targets:
            low = t.casefold()
            if _within(folded, low) or (_within(low, folded) and low not in declared):
                return True
    return False


def _words(text: str) -> list[str]:
    return WORD_RE.findall(unicodedata.normalize("NFKC", text))


def _same_word(a: str, b: str) -> bool:
    a, b = a.casefold(), b.casefold()
    return a == b or a.removesuffix("s") == b or a == b.removesuffix("s")


def _input_words(root: Path, entry: dict) -> list[str]:
    """The words of the title and value claim in the input files the scout's step declares as web-safe."""
    found = []
    for name in entry["inputs"] or []:
        data = json.loads((root / name).read_text(encoding="utf-8"))
        for key in WEB_QUERY_KEYS:
            if isinstance(data.get(key), str):
                found += _words(data[key])
    return found


def _query_has_plain_shape(query) -> bool:
    """A non-blank string with no NUL, no `:` and no word led by `-` or `+`: only OR and double quotes as syntax."""
    if not isinstance(query, str) or not query.strip() or "\x00" in query:
        return False
    text = unicodedata.normalize("NFKC", query)
    return ":" not in text and not any(t[0] in "-+" for t in text.split())


def _rejected_words(query, allowed_words: list[str]) -> list[str]:
    """The distinct words of a query the word rule refused, in query order; none for any other cause."""
    if not _query_has_plain_shape(query):
        return []
    found: dict[str, str] = {}
    for w in _words(query):
        if w == "OR" or w.casefold() in WEB_TEMPLATE_WORDS or any(_same_word(w, a) for a in allowed_words):
            continue
        found.setdefault(w.casefold(), w)
    return list(found.values())


def _query_is_allowed(query, allowed_words: list[str]) -> bool:
    return _query_has_plain_shape(query) and bool(_words(query)) and not _rejected_words(query, allowed_words)


class _WordRefusal(str):
    """The rule name `web-query` for a refusal over words, carrying the rejected words for the returned reason only."""

    words: list[str]


def _count_search(root: Path, key: str) -> bool:
    """Append one line for this search and say whether it is among the first WEB_SEARCHES_PER_ATTEMPT of its attempt.

    The line is appended before anything is read back and carries a nonce, so the order of the lines in the file
    (O_APPEND puts each at the end) decides which caller came first: two concurrent callers cannot both see a count
    below the limit."""
    nonce = uuid.uuid4().hex
    fd = os.open(root / WEB_COUNT_FILE, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+", encoding="utf-8") as f:
        f.write(f"{key} {nonce}\n")
        f.flush()
        f.seek(0)
        mine = [line.split(" ")[1].strip() for line in f.read().splitlines() if line.split(" ")[0] == key]
    return mine.index(nonce) < WEB_SEARCHES_PER_ATTEMPT


def _web_rule(role, tool, tool_input, steps, root, state, run_rule) -> str | None:
    if tool == WEB_FETCH:
        return "web-fetch"
    if run_rule:
        return run_rule
    open_here = _open_branches(state, role, steps)
    mine = [s for s in steps if s["name"] == state.step and s["agent"] == role and s["branch"] in open_here]
    if not mine:
        return "no-current-worker"
    entry = mine[0]
    if WEB_SEARCH not in (entry["tools"] or []):
        return "web-query"
    if isinstance(tool_input, dict) and any(k in tool_input and tool_input[k] != [] for k in WEB_DOMAIN_FILTERS):
        return "web-query"
    query = tool_input.get("query") if isinstance(tool_input, dict) else None
    allowed_words = _input_words(root, entry)
    if not _query_is_allowed(query, allowed_words):
        refusal = _WordRefusal("web-query")
        refusal.words = _rejected_words(query, allowed_words)
        return refusal
    parts = run_dir._attempt_parts(state, entry["branch"], state.branches[entry["branch"]].last)
    return None if _count_search(root, "/".join(parts)) else "web-query"


def _judge_oneoff(tool, tool_input, cwd, env, lore, steps, runs) -> str | None:
    """The one-off worker is judged by its role name, not by a step file: it has no step, no attempt folder and
    no writes. Its agent file is its only declared procedure."""
    if tool == WEB_FETCH:
        return "web-fetch"
    if tool == WEB_SEARCH:
        return "web-query"
    if tool in WRITE_TOOLS:
        return "oneoff-write"
    own = [
        {
            "name": ONEOFF_BRANCH,
            "branch": WORKER_BRANCH,
            "agent": ONEOFF_ROLE,
            "procedure": [str(_plugin_root(env) / "agents" / f"{ONEOFF_ROLE}.md")],
            "tools": None,
            "inputs": None,
        }
    ]
    targets = _targets(tool, tool_input, cwd, env)
    if any(_touches_a_vault(t, _vault_roots(env, lore)) for t in targets):
        return "vault-read"
    if _reads_plugin(ONEOFF_ROLE, targets, own, env):
        return "plugin-read"
    return "read-outside-scope" if reads_outside_scope(ONEOFF_ROLE, targets, cwd, env, own, runs) else None


def _judge(role, tool, tool_input, cwd, env, lore, steps, root, state, run_rule, candidates=()) -> str | None:
    if tool in (WEB_FETCH, WEB_SEARCH):
        return _web_rule(role, tool, tool_input, steps, root, state, run_rule)
    if tool in READ_TOOLS:
        targets = _targets(tool, tool_input, cwd, env)
        vaults = _vault_roots(env, lore)
        if any(_touches_a_vault(t, vaults) for t in targets):
            return "vault-read"
        if _reads_plugin(role, targets, steps, env):
            return "plugin-read"
        if run_rule == "ambiguous-run":
            runs = [(c[0], c[1]) for c in candidates]
        elif run_rule:
            return run_rule
        else:
            runs = [(root, state)]
        return "read-outside-scope" if reads_outside_scope(role, targets, cwd, env, steps, runs) else None
    if not isinstance(tool_input, dict):
        raise _Deny("unresolvable")
    _text(tool_input.get(WRITE_TOOLS[tool]))
    if run_rule == "ambiguous-run":
        placed = [
            c for c in candidates if _write_rule(role, tool, tool_input, cwd, env, c[0], c[1], steps, lore) is None
        ]
        if len(placed) != 1:
            return run_rule
        return "unresolvable" if placed[0][2] else None
    if run_rule:
        return run_rule
    return _write_rule(role, tool, tool_input, cwd, env, root, state, steps, lore)
