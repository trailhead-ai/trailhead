#!/usr/bin/env python3
"""The craft worker guard: the rules that confine a run worker, harness-neutral and stdlib-only.

A run worker is an agent that some shipped step file (`skills/*/steps.json`) names as a worker step's
`agent`. The harness entry (trailhead/harness/claude_code_pre_tool_use.py) resolves the calling agent to a
role and calls `decide(role, tool_name, tool_input, payload)` before every Read, Grep, Glob, Write, Edit,
MultiEdit and NotebookEdit. A role no step file names (the executor, the planner) is not judged here, nor is
any other tool.

For a run worker the guard denies:

    vault-read            a Read, Grep or Glob whose target, search root (the working directory when
                          omitted) or glob pattern base is at, under or an ancestor of any lore vault root
                          (the vaults `lore vault ls --json` lists, the core vault included, and the roots
                          in LORE_VAULT_GUARD_ROOT, as lore's own vault write guard reads them);
    plugin-read           a read at or under the craft plugin root (CLAUDE_PLUGIN_ROOT, else the directory
                          above this script) other than the files the role's own steps declare as their
                          `procedure` (the union when one role serves several steps);
    write-outside-attempt a Write, Edit, MultiEdit or NotebookEdit whose target is not inside the attempt
                          folder of the open run's current worker, or when that folder is or sits under a
                          symlink;
    no-open-run           any call when no run is open for the working directory's repository;
    no-current-worker     a write when the run's current step is not one this role is the worker of, or its
                          worker branch has no open attempt;
    unresolvable          a call whose paths, working directory or run state cannot be resolved.

Paths are resolved on every call: `~` and relative paths first (relative to the payload's `cwd`), then
`os.path.realpath`, then casefolded, so a symlink, a case variant or a `..` cannot name a protected place
another way. A write's real target is compared with the real attempt folder, which makes the comparison the
real path of the target's nearest existing parent. The guard reads the run through run_dir.py's own reader
(the event log), so "open run" and "current worker" mean what the engine means; it never writes run state.

A deny prints one line naming role, tool and rule (never a path or content) and appends
`<UTC time> role=<role> tool=<tool> rule=<rule>` to `<run directory>/worker-denials.log` (DENIALS_FILE);
`latest_denial` reads the last such line back, and the run engine names it when it parks a run after a
worker's second failure. A denial with no open run has no file to go into and is only printed.

Off switch. The operator sets CRAFT_WORKER_GUARD_LOG_ONLY=1 (also true, yes, on) in the harness's
environment to make the guard log-only: a call that would be denied is allowed and its line is still
written. Every deny message names this variable. A worker cannot set it.

Not covered: a Bash call (a run worker has no Bash tool), and a search from a working tree that holds a
symlink into a vault (the symlink is only followed when it is the search root or part of the pattern base).
A vault outside the lists above is not known to the guard.
"""

from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import events  # noqa: E402
import run_dir  # noqa: E402

LOG_ONLY_ENV = "CRAFT_WORKER_GUARD_LOG_ONLY"
DENIALS_FILE = "worker-denials.log"
WORKER_BRANCH = "worker"
READ_TOOLS = ("Read", "Grep", "Glob")
WRITE_TOOLS = {"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path", "NotebookEdit": "notebook_path"}
ROLE_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,59}$")
TOOL_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,39}$")
DENIAL_RE = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ (role=[a-z0-9-]+ tool=[A-Za-z0-9_]+ rule=[a-z-]+)$")
GLOB_CHARS = set("*?[{")
LORE_TIMEOUT_SECONDS = 20
DENIALS_TAIL_BYTES = 1 << 16


class _Deny(Exception):
    def __init__(self, rule: str):
        super().__init__(rule)
        self.rule = rule


def _fold(path: str) -> str:
    return os.path.realpath(path).casefold()


def _within(target: str, root: str) -> bool:
    return target == root or target.startswith(root.rstrip(os.sep) + os.sep)


def worker_steps(plugin_root: Path) -> list[dict]:
    """The worker steps every shipped step file declares: {"name", "agent", "procedure"} (absolute paths)."""
    out = []
    for path in sorted(Path(plugin_root).glob("skills/*/steps.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        for step in doc["steps"]:
            if step.get("kind") != "worker":
                continue
            agent, procedure = step["agent"], step["procedure"]
            if not (isinstance(agent, str) and ROLE_RE.fullmatch(agent) and isinstance(procedure, list)):
                raise ValueError(f"{path.name}: step {step.get('name')!r} has a malformed agent or procedure")
            out.append(
                {"name": step["name"], "agent": agent, "procedure": [str(Path(plugin_root) / rel) for rel in procedure]}
            )
    return out


def _plugin_root(env) -> Path:
    return Path(env.get("CLAUDE_PLUGIN_ROOT") or Path(__file__).resolve().parents[1])


def unavailable_line(agent_type, plugin_root: Path | None = None) -> str | None:
    """For a caller that cannot reach the guard's entry: the deny line for a run worker, else None."""
    if not (isinstance(agent_type, str) and agent_type.startswith("craft:")):
        return None
    role = agent_type[len("craft:") :]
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
            roots += [v["path"] for v in json.loads(done.stdout) if isinstance(v.get("path"), str) and os.path.isabs(v["path"])]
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


def _open_run(cwd: str, env, lore: _Lore, now):
    ctx = run_dir.Ctx(SimpleNamespace(vault=None), run_dir._git, env, now, lore, None, lambda: "000000")
    try:
        _, root, state, gaps = run_dir.read_run(ctx, cwd, None)
    except run_dir.Refusal as refusal:
        raise _Deny("no-open-run" if refusal.code in ("no-open-run", "not-a-repo") else "unresolvable") from None
    if gaps:
        raise _Deny("unresolvable")
    return root, state


def _write_rule(role: str, tool: str, tool_input, cwd: str, env, root: Path, state, steps: list[dict]) -> str | None:
    target = _absolute(_text(tool_input.get(WRITE_TOOLS[tool])), cwd, env)
    branch = state.branches.get(WORKER_BRANCH)
    if branch is None or not branch.open or not any(s["name"] == state.step and s["agent"] == role for s in steps):
        return "no-current-worker"
    parts = run_dir._attempt_parts(state, WORKER_BRANCH, branch.last)
    attempt = os.path.realpath(root.joinpath(*parts))
    expected = os.path.join(os.path.realpath(root), *parts)
    if attempt.casefold() != expected.casefold():
        return "write-outside-attempt"
    return None if _within(_fold(target), attempt.casefold()) else "write-outside-attempt"


# -- the decision -----------------------------------------------------------


def _record(root: Path | None, role: str, tool: str, rule: str, now) -> None:
    if root is None:
        return
    line = f"{now().astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')} role={role} tool={tool} rule={rule}\n"
    try:
        fd = os.open(root / DENIALS_FILE, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass


def latest_denial(run_root) -> str | None:
    """`role=<r> tool=<t> rule=<x>` of the last denial recorded in a run directory, or None."""
    try:
        fd = os.open(Path(run_root) / DENIALS_FILE, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - DENIALS_TAIL_BYTES))
            text = f.read().decode("utf-8", "replace")
    except OSError:
        return None
    for line in reversed(text.splitlines()):
        found = DENIAL_RE.match(line)
        if found:
            return found.group(1)
        if line.strip():
            return None
    return None


def decide(role: str, tool_name, tool_input, payload, env=None, runner=None, now=None):
    """(allow, reason) for one tool call of the agent `role`."""
    env = os.environ if env is None else env
    now = now or (lambda: datetime.now(timezone.utc))
    steps = worker_steps(_plugin_root(env))
    if role not in {s["agent"] for s in steps}:
        return True, ""
    if tool_name not in READ_TOOLS and tool_name not in WRITE_TOOLS:
        return True, ""
    lore = _Lore(runner)
    cwd = payload.get("cwd") if isinstance(payload, dict) else None
    root = state = run_rule = None
    try:
        if not (isinstance(cwd, str) and os.path.isabs(cwd) and "\x00" not in cwd):
            raise _Deny("unresolvable")
        try:
            root, state = _open_run(cwd, env, lore, now)
        except _Deny as e:
            run_rule = e.rule
        except Exception:
            run_rule = "unresolvable"
        rule = _judge(role, tool_name, tool_input, cwd, env, lore, steps, root, state, run_rule)
    except _Deny as e:
        rule = e.rule
    except Exception:
        rule = "unresolvable"
    if rule is None:
        return True, ""
    shown = tool_name if isinstance(tool_name, str) and TOOL_RE.fullmatch(tool_name) else "unknown"
    _record(root, role, shown, rule, now)
    if env.get(LOG_ONLY_ENV, "").strip().lower() in ("1", "true", "yes", "on"):
        return True, ""
    return False, (
        f"worker guard denied role={role} tool={shown} rule={rule}; "
        f"the operator can set {LOG_ONLY_ENV}=1 to log denials without blocking"
    )


def _judge(role, tool, tool_input, cwd, env, lore, steps, root, state, run_rule) -> str | None:
    if tool in READ_TOOLS:
        targets = _targets(tool, tool_input, cwd, env)
        vaults = _vault_roots(env, lore)
        if any(_touches_a_vault(t, vaults) for t in targets):
            return "vault-read"
        plugin = _fold(str(_plugin_root(env)))
        declared = {_fold(p) for s in steps if s["agent"] == role for p in s["procedure"]}
        if any(_within(t.casefold(), plugin) and t.casefold() not in declared for t in targets):
            return "plugin-read"
        return run_rule
    if not isinstance(tool_input, dict):
        raise _Deny("unresolvable")
    _text(tool_input.get(WRITE_TOOLS[tool]))
    if run_rule:
        return run_rule
    return _write_rule(role, tool, tool_input, cwd, env, root, state, steps)
