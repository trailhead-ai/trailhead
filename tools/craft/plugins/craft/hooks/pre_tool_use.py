#!/usr/bin/env python3
"""PreToolUse hook: confines craft's run workers through the worker guard (scripts/worker_guard.py).

Composition ships only a tool's own files, so this script cannot import the trailhead package. It finds the
trailhead checkout the way the update-check hook does (the install's provenance stamp, confined under HOME),
and runs that checkout's harness entry, trailhead/harness/claude_code_pre_tool_use.py, with the hook
payload on stdin and $TRAILHEAD_GUARD_RULES (set unconditionally, whatever the environment held) pointing at
this plugin's own scripts/worker_guard.py. The entry's exit code and stderr are this hook's: exit 2 blocks
the call.

A payload with no agent_type is the operator's own session, and one whose agent_type does not start with
"craft:" is another plugin's agent: both exit 0 at once, before the entry runs or anything is imported. When
the entry cannot be run (no stamp, a stamp outside HOME, no entry file), a call by a run worker is denied (a
hook that fails without exit 2 does not block in Claude Code) and every other call is allowed; when the guard
rules themselves are missing, the same holds (a craft agent is denied only when a step file names it, when it is
the one-off worker, or when the step files cannot be read). Once the payload names a craft agent, any failure of
this hook (an entry that exits other than 0 or 2, times out or cannot start, a rules module that cannot be
imported, any exception) exits 2 with a `rule=guard-unavailable` line.

Off switch. Every deny line this hook prints names CRAFT_WORKER_GUARD_LOG_ONLY; when the operator sets it
(1, true, yes or on) the hook's own denials print their line and exit 0. An entry's own deny (exit 2) is the
guard's decision and is left as it is, the switch being honoured inside the guard.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ENTRY = Path("trailhead") / "harness" / "claude_code_pre_tool_use.py"
ENTRY_TIMEOUT_SECONDS = 25
LOG_ONLY_ENV = "CRAFT_WORKER_GUARD_LOG_ONLY"
ONEOFF_ROLE = "oneoff-worker"


def _state_dir(env) -> Path | None:
    override = env.get("TRAILHEAD_STATE_DIR", "")
    if override:
        return Path(override) if os.path.isabs(override) else None
    xdg = env.get("XDG_STATE_HOME", "")
    if xdg and os.path.isabs(xdg):
        return Path(xdg) / "trailhead"
    home = env.get("HOME")
    return Path(home) / ".local" / "state" / "trailhead" if home else None


def _checkout(env) -> Path | None:
    state = _state_dir(env)
    home = env.get("HOME") or env.get("USERPROFILE")
    if state is None or not home:
        return None
    try:
        data = json.loads((state / "provenance.json").read_text(encoding="utf-8"))
        resolved = Path(data["checkout"]).resolve()
        resolved.relative_to(Path(home).resolve())
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return resolved


def _worker_roles(plugin: Path) -> set[str] | None:
    """The agents the shipped step files name as workers (a group step's branches each name one), read without the
    rules module; None when unreadable."""
    try:
        return {
            branch["agent"]
            for path in plugin.glob("skills/*/steps.json")
            for step in json.loads(path.read_text(encoding="utf-8"))["steps"]
            if step.get("kind") == "worker"
            for branch in (step["branches"] if "branches" in step else [step])
        }
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _log_only(env) -> bool:
    return env.get(LOG_ONLY_ENV, "").strip().lower() in ("1", "true", "yes", "on")


def _deny(line: str, env) -> int:
    """Print a deny line naming the off switch; exit 2, or 0 when the operator set the switch."""
    print(
        f"trailhead pre-tool-use guard: {line}; the operator can set {LOG_ONLY_ENV}=1 to log denials without blocking",
        file=sys.stderr,
    )
    return 0 if _log_only(env) else 2


def _judge(raw: str, env) -> int:
    try:
        payload = json.loads(raw)
        agent_type = payload.get("agent_type")
        tool = payload.get("tool_name")
    except (ValueError, AttributeError):
        return _deny("the payload could not be read; rule=guard-unavailable", env)
    if not (isinstance(agent_type, str) and agent_type.startswith("craft:")):
        return 0
    plugin = Path(env.get("CLAUDE_PLUGIN_ROOT") or Path(__file__).resolve().parents[1])
    rules = plugin / "scripts" / "worker_guard.py"
    entry = None
    checkout = _checkout(env)
    if checkout is not None and (checkout / ENTRY).is_file():
        entry = checkout / ENTRY
    if entry is not None and rules.is_file():
        env["TRAILHEAD_GUARD_RULES"] = str(rules)
        try:
            done = subprocess.run(
                [sys.executable, str(entry)], input=raw, capture_output=True, text=True, env=env,
                timeout=ENTRY_TIMEOUT_SECONDS,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return _deny(f"the guard entry could not run ({type(exc).__name__}); rule=guard-unavailable", env)
        sys.stderr.write(done.stderr)
        if done.returncode in (0, 2):
            return done.returncode
        return _deny(f"the guard entry exited with code {done.returncode}; rule=guard-unavailable", env)
    if not rules.is_file():
        roles = _worker_roles(plugin)
        if roles is not None and agent_type[len("craft:") :] not in roles | {ONEOFF_ROLE}:
            return 0
        return _deny("the guard rules are missing; rule=guard-unavailable", env)
    sys.path.insert(0, str(rules.parent))
    import worker_guard

    line = worker_guard.unavailable_line(agent_type, plugin)
    if line is None:
        return 0
    shown = tool if isinstance(tool, str) and worker_guard.TOOL_RE.fullmatch(tool) else "unknown"
    return _deny(line.replace(" rule=", f" tool={shown} rule=", 1), env)


def main() -> int:
    raw = sys.stdin.read()
    if '"agent_type"' not in raw:
        return 0
    env = dict(os.environ)
    try:
        return _judge(raw, env)
    except BaseException as exc:
        return _deny(f"the guard hook failed ({type(exc).__name__}); rule=guard-unavailable", env)


if __name__ == "__main__":
    sys.exit(main())
