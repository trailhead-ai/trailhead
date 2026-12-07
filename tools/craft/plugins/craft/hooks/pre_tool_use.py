#!/usr/bin/env python3
"""PreToolUse hook: confines craft's run workers through the worker guard (scripts/worker_guard.py).

Composition ships only a tool's own files, so this script cannot import the trailhead package. It finds the
trailhead checkout the way the update-check hook does (the install's provenance stamp, confined under HOME),
and runs that checkout's harness entry, trailhead/harness/claude_code_pre_tool_use.py, with the hook
payload on stdin and $TRAILHEAD_GUARD_RULES (unless already set) pointing at this plugin's own
scripts/worker_guard.py. The entry's exit code and stderr are this hook's: exit 2 blocks the call.

A payload with no agent_type is the operator's own session and exits 0 at once. When the entry cannot be
run (no stamp, a stamp outside HOME, no entry file), a call by a run worker is denied (a hook that fails
without exit 2 does not block in Claude Code) and every other call is allowed; when the guard rules
themselves are missing, the same holds (a craft agent is denied only when a step file names it).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ENTRY = Path("trailhead") / "harness" / "claude_code_pre_tool_use.py"
ENTRY_TIMEOUT_SECONDS = 25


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
    """The agents the shipped step files name as workers, read without the rules module; None when unreadable."""
    try:
        return {
            step["agent"]
            for path in plugin.glob("skills/*/steps.json")
            for step in json.loads(path.read_text(encoding="utf-8"))["steps"]
            if step.get("kind") == "worker"
        }
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _deny(line: str) -> int:
    print(f"trailhead pre-tool-use guard: {line}", file=sys.stderr)
    return 2


def main() -> int:
    raw = sys.stdin.read()
    if '"agent_type"' not in raw:
        return 0
    env = dict(os.environ)
    plugin = Path(env.get("CLAUDE_PLUGIN_ROOT") or Path(__file__).resolve().parents[1])
    rules = plugin / "scripts" / "worker_guard.py"
    entry = None
    checkout = _checkout(env)
    if checkout is not None and (checkout / ENTRY).is_file():
        entry = checkout / ENTRY
    if entry is not None and rules.is_file():
        env.setdefault("TRAILHEAD_GUARD_RULES", str(rules))
        try:
            done = subprocess.run(
                [sys.executable, str(entry)], input=raw, capture_output=True, text=True, env=env,
                timeout=ENTRY_TIMEOUT_SECONDS,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return _deny(f"the guard entry could not run ({type(exc).__name__})")
        sys.stderr.write(done.stderr)
        return 2 if done.returncode not in (0, 2) else done.returncode
    try:
        payload = json.loads(raw)
        agent_type = payload.get("agent_type")
        tool = payload.get("tool_name")
    except (ValueError, AttributeError):
        return _deny("the payload could not be read; rule=guard-unavailable")
    if not rules.is_file():
        if not str(agent_type).startswith("craft:"):
            return 0
        roles = _worker_roles(plugin)
        if roles is not None and agent_type[len("craft:") :] not in roles:
            return 0
        return _deny("the guard rules are missing; rule=guard-unavailable")
    sys.path.insert(0, str(rules.parent))
    import worker_guard

    line = worker_guard.unavailable_line(agent_type, plugin)
    if line is None:
        return 0
    shown = tool if isinstance(tool, str) and worker_guard.TOOL_RE.fullmatch(tool) else "unknown"
    return _deny(line.replace(" rule=", f" tool={shown} rule=", 1))


if __name__ == "__main__":
    sys.exit(main())
