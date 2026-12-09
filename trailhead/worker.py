"""`trailhead worker dispatch`, `trailhead worker usage` and `trailhead worker harnesses`: the run engine's view of
the harness worker seam.

Role, kind and model come from closed allowlists; a refusal is a `WorkerError` carrying a reason code and
never a traceback. Everything harness-specific (the call that starts a worker, the transcript that holds its
usage, whether it still runs) is behind `Harness.worker_dispatch`, `worker_usage`, `worker_running` and
`session_usage`. `worker usage --session` also prints
`session_id`, the id of the session whose total it read, so the engine takes both from one call.
"""

from __future__ import annotations

import json
import os
import sys

from trailhead.harness import _ALIASES, detect_harnesses, known_harness_names

#: Craft's subagent roles, by agent name.
ROLES = (
    "advocate",
    "architect",
    "assumption-prover",
    "attacker",
    "breaker",
    "builder",
    "code-reviewer",
    "consistency-auditor",
    "council-advocate",
    "council-attacker",
    "council-breaker",
    "council-builder",
    "council-synthesizer",
    "divergence-prober",
    "doc-finder",
    "drift-gate",
    "executor",
    "followup-checker",
    "log-sifter",
    "plan-designer",
    "plan-reviser",
    "planner",
    "premise-attacker",
    "prior-art-scout",
    "researcher",
    "security-auditor",
    "simplifier",
    "slice-entry-checker",
    "slice-proposer",
    "test-runner",
    "test-value-reviewer",
    "troubleshooter",
)
KINDS = ("ordinary", "forked")
DEFAULT_MODEL = "sonnet"
#: The stronger tier, passed only when the caller says a Sonnet attempt at the step failed.
STRONGER_MODEL = "opus"
MODELS = (DEFAULT_MODEL, STRONGER_MODEL)


class WorkerError(Exception):
    """A refusal of a worker verb; ``code`` is the reason code printed with it."""

    def __init__(self, code: str, message: str):
        super().__init__(f"worker: {message} [reason: {code}]")
        self.code = code
        self.message = message


def _harness(env):
    found = detect_harnesses(env)
    if not found:
        raise WorkerError("no-harness", "no harness is installed that can start or read workers")
    return found[0]


def _check_allowed(value: str, allowed: tuple[str, ...], what: str) -> None:
    if value not in allowed:
        raise WorkerError(f"unknown-{what}", f"unknown {what} {value!r}; allowed: {', '.join(allowed)}")


def cmd_dispatch(args, env: dict[str, str]) -> dict:
    _check_allowed(args.role, ROLES, "role")
    _check_allowed(args.kind, KINDS, "kind")
    if args.model is not None:
        _check_allowed(args.model, MODELS, "model")
    if args.kind == "forked":
        if args.model is not None:
            raise WorkerError("fork-takes-no-model", "a forked worker runs on the operator's model; pass no --model")
        model = None
    else:
        model = args.model or DEFAULT_MODEL
    d = _harness(env).worker_dispatch(args.role, args.kind, model)
    if d is None:
        return {"dispatch": None}
    return {
        "dispatch": {
            "kind": d.kind,
            "role": d.role,
            "model": d.model,
            "tool": d.tool,
            "arguments": d.arguments,
            "worker_id_field": d.worker_id_field,
        }
    }


def cmd_usage(args, env: dict[str, str]) -> dict:
    harness = _harness(env)
    session_id = harness.current_session_id(env)
    if session_id is None:
        raise WorkerError("no-session-id", "this session's id is not in the environment")
    if args.session:
        return {**_usage_answer(harness.session_usage(session_id, env=env)), "session_id": session_id}
    return _usage_answer(harness.worker_usage(session_id, args.worker, env=env))


def _usage_answer(result) -> dict:
    if result is None:
        return {"unreadable": True, "reason": "unsupported-harness"}
    if hasattr(result, "reason"):
        if result.reason in ("invalid-session-id", "invalid-worker-id"):
            raise WorkerError(result.reason, f"{result.reason.replace('-', ' ')} is not a safe name")
        return {"unreadable": True, "reason": result.reason}
    return {"unreadable": False, "models": result}


def cmd_running(args, env: dict[str, str]) -> dict:
    harness = _harness(env)
    session_id = harness.current_session_id(env)
    if session_id is None:
        raise WorkerError("no-session-id", "this session's id is not in the environment")
    return {"running": harness.worker_running(session_id, args.worker, env=env)}


def cmd_harnesses(args, env: dict[str, str]) -> dict:
    return {"harnesses": known_harness_names(), "aliases": sorted(_ALIASES)}


def run(args) -> int:
    """Run the worker verb `args` names; print its JSON answer, or the refusal on stdout and stderr, exit 1."""
    env = dict(os.environ)
    try:
        if not args.json:
            raise WorkerError("json-required", f"{args.worker_command} prints JSON; pass --json")
        verbs = {"dispatch": cmd_dispatch, "usage": cmd_usage, "running": cmd_running, "harnesses": cmd_harnesses}
        verb = verbs[args.worker_command]
        answer = verb(args, env)
    except WorkerError as exc:
        print(json.dumps({"error": exc.code, "message": exc.message}))
        print(f"trailhead: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(answer))
    return 0
