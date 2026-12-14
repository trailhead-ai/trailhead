"""`trailhead worker dispatch`, `trailhead worker usage` and `trailhead worker harnesses`: the run engine's view of
the harness worker seam.

Role comes from craft's agent files, kind, model and effort from closed allowlists; a refusal is a `WorkerError`
carrying a reason code and never a traceback. Everything harness-specific (the call that starts a worker, the
transcript that holds its usage, whether it still runs) is behind `Harness.worker_dispatch`, `worker_usage`,
`worker_running` and `session_usage`. `worker usage --session` also prints
`session_id`, the id of the session whose total it read, so the engine takes both from one call.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from trailhead.harness import _ALIASES, detect_harnesses, known_harness_names

#: Craft's agent files. A role is the name of one of them, so an agent added there is dispatchable with no
#: second list to keep in step, and a name with no file is refused `unknown-role`.
CRAFT_AGENTS_DIR = Path(__file__).resolve().parents[1] / "tools" / "craft" / "plugins" / "craft" / "agents"


def roles(agents_dir: Path = CRAFT_AGENTS_DIR) -> tuple[str, ...]:
    """Craft's subagent roles: the stem of every `*.md` agent file in `agents_dir`, sorted."""
    return tuple(sorted(p.stem for p in agents_dir.glob("*.md") if p.is_file()))


KINDS = ("ordinary", "forked")
DEFAULT_MODEL = "sonnet"
#: The stronger tier, passed only when the caller says a Sonnet attempt at the step failed.
STRONGER_MODEL = "opus"
#: The model of the run engine's stop advisor.
ADVISOR_MODEL = "fable"
MODELS = (DEFAULT_MODEL, STRONGER_MODEL, ADVISOR_MODEL)
#: The reasoning efforts an ordinary worker may be started at; none named leaves the harness's own default.
EFFORTS = ("low", "medium", "high")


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
    _check_allowed(args.role, roles(), "role")
    _check_allowed(args.kind, KINDS, "kind")
    if args.model is not None:
        _check_allowed(args.model, MODELS, "model")
    effort = args.effort
    if effort is not None:
        _check_allowed(effort, EFFORTS, "effort")
    if args.kind == "forked":
        if args.model is not None:
            raise WorkerError("fork-takes-no-model", "a forked worker runs on the operator's model; pass no --model")
        if effort is not None:
            raise WorkerError("fork-takes-no-effort", "a forked worker runs at the operator's effort; pass no --effort")
        model = None
    else:
        model = args.model or DEFAULT_MODEL
    d = _harness(env).worker_dispatch(args.role, args.kind, model, effort)
    if d is None:
        return {"dispatch": None}
    return {
        "dispatch": {
            "kind": d.kind,
            "role": d.role,
            "model": d.model,
            "effort": d.effort,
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
