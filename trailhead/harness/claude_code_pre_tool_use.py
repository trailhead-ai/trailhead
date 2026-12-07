#!/usr/bin/env python3
"""Claude Code pre-tool-use entry: confines craft's subagents through craft's guard rules.

Registered by craft's hooks.json through the plugin's hooks/pre_tool_use.py, which finds this checkout
through the install's provenance stamp and runs ``python3 <repo>/trailhead/harness/claude_code_pre_tool_use.py``
with $TRAILHEAD_GUARD_RULES set to the composed plugin's own scripts/worker_guard.py.
Reads the hook payload on stdin. A payload with no ``agent_type`` key is the operator's own session:
exit 0 at once, importing nothing from trailhead. A payload that names a subagent is resolved to a
craft worker role by ``ClaudeCodeHarness.worker_role``; another plugin's agent (role None) is allowed.
Otherwise the entry calls the guard rules, and from then on ANY exception exits 2 (Claude Code treats
a hook that errors with another code as non-blocking, so a failure must be a block).

Handoff to the guard rules (craft's worker_guard.py implements it):

    rules module  : the Python file named by $TRAILHEAD_GUARD_RULES, default
                    <repo>/tools/craft/plugins/craft/scripts/worker_guard.py
    call          : decide(role: str, tool_name: str, tool_input: dict, payload: dict) -> (allow: bool, reason: str)
    allow         : exit 0.  deny: reason on stderr, exit 2.
    absent file   : there are no rules to apply, so the call is allowed (the plugin's hook checks the file first).
                    A file that exists and
                    raises (at import or in decide) exits 2.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path

_RULES_ENV = "TRAILHEAD_GUARD_RULES"
_REPO_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_RULES = _REPO_ROOT / "tools" / "craft" / "plugins" / "craft" / "scripts" / "worker_guard.py"
_PREFIX = "trailhead pre-tool-use guard:"


def _names_a_subagent(raw: str) -> bool:
    try:
        payload = json.loads(raw)
    except ValueError:
        # Unreadable stdin cannot be told apart from a subagent's; an operator payload is never broken.
        return b'"agent_type"' in raw.encode("utf-8", "replace")
    return isinstance(payload, dict) and "agent_type" in payload


def _guard(raw: str) -> int:
    sys.path.insert(0, str(_REPO_ROOT))
    from trailhead.harness import ClaudeCodeHarness

    payload = json.loads(raw)
    role = ClaudeCodeHarness().worker_role(payload)
    if role is None:
        return 0
    rules_path = Path(os.environ.get(_RULES_ENV) or _DEFAULT_RULES)
    if not rules_path.is_file():
        return 0
    spec = importlib.util.spec_from_file_location("trailhead_guard_rules", rules_path)
    rules = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rules)
    allow, reason = rules.decide(role, payload.get("tool_name"), payload.get("tool_input"), payload)
    if allow:
        return 0
    print(f"{_PREFIX} {reason}", file=sys.stderr)
    return 2


def main() -> int:
    try:
        raw = sys.stdin.read()
    except Exception:
        return 0
    if not _names_a_subagent(raw):
        return 0
    try:
        return _guard(raw)
    except BaseException as exc:
        print(f"{_PREFIX} {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
