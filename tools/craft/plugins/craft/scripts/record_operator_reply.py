#!/usr/bin/env python3
"""The confirmation record: what the operator typed, kept where the agent cannot write it.

Claude Code runs this script as craft's `UserPromptSubmit` hook, with the submitted prompt as a JSON payload on
stdin (`session_id`, `prompt`). It records ONLY confirmation-code-shaped tokens from the prompt (see `CODE_SHAPE`),
never the prompt text: one line per submitted prompt, `<timestamp ns>[ <code>...]`, appended with a single
`O_APPEND` write to `<state>/craft/operator-replies/<session id>.log` (directory 0700, file 0600). A prompt that
carries no code still leaves its timestamp line, so a session that has one reads as "the hook is firing" and a
session with no file reads as "the hook is absent or not firing". `found_work.py` reads this record to decide
whether the operator typed the code it issued for a security drop; `guard_confirmation_record.py` keeps the agent's
own tools from writing it.

After recording the prompt the hook also makes sure the secret `found_work.py` keys a security finding's ref with
(`found-work-ref-secret`, owner-only) exists in the same state directory: `found_work.py` runs in the Bash sandbox, which
cannot write there, so it only reads the secret and one operator prompt is what creates it. A failure to create it is
logged as a skip like any other.

Session files older than `TTL_SECONDS` are swept on every invocation.

Posture and its named limit. The hook runs outside the Bash sandbox, so the record sits under the craft state
directory, which no launch profile makes sandbox-writable; the PreToolUse guard denies the file tools and any Bash
command that names the directory. The record is protected by that guard and that sandbox, NOT by cryptography: a
session that disables craft's hooks, or a process outside Claude Code, could still write it. Removing the hook
entry from `hooks/hooks.json` makes every security drop refuse `no-operator-prompt-recorded`, so the channel fails
closed.

The hook never blocks a prompt: a payload it cannot read, a session id that cannot name a file, or a record it
cannot write is logged as `skipped` (a timestamp and a reason, never prompt text) to
`<state>/craft/record-operator-reply.log`, and it exits 0 with nothing on stdout or stderr (a prompt-submit hook's
output reaches the model).

The state directory follows `trailhead/paths.py` `state_dir("craft")`, resolved standalone because a composed
plugin script cannot import the `trailhead` package: `$XDG_STATE_HOME/craft` when set and absolute, else
`~/.local/state/craft`. Every function takes an injectable `env` and clock.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import sys
import time
from pathlib import Path
from typing import Callable, Mapping

# `confirm-f<n>-<spec tag>-<80 random bits>`: the entry and a digest of the spec are part of the code the operator
# types. Lowercase throughout because tokens are lowercased before matching; whole-token matched, so a partial
# code or a code inside a longer token never matches.
CODE_SHAPE = re.compile(r"confirm-f[1-9][0-9]*-[0-9a-f]{8}(?:-[0-9a-f]{5}){4}")
RECORD_DIRNAME = "operator-replies"
REF_SECRET_NAME = "found-work-ref-secret"
TTL_SECONDS = 7 * 24 * 3600
_SESSION_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
_EDGE_PUNCTUATION = "\"'`.,;:!?()[]{}<>*"


def is_session_id(value: object) -> bool:
    return isinstance(value, str) and _SESSION_ID_RE.fullmatch(value) is not None


def state_dir(env: Mapping[str, str]) -> Path | None:
    xdg = env.get("XDG_STATE_HOME", "")
    if xdg and os.path.isabs(xdg):
        return Path(xdg) / "craft"
    home = env.get("HOME", "")
    return Path(home) / ".local" / "state" / "craft" if home else None


def record_dir(env: Mapping[str, str]) -> Path | None:
    base = state_dir(env)
    return base / RECORD_DIRNAME if base else None


def skipped_log(env: Mapping[str, str]) -> Path | None:
    base = state_dir(env)
    return base / "record-operator-reply.log" if base else None


def record_path(directory: Path, session_id: str) -> Path:
    return directory / f"{session_id}.log"


def normalize_token(raw: str) -> str:
    """`raw` as the record keeps a token: trimmed of surrounding punctuation and lowercased."""
    return raw.strip(_EDGE_PUNCTUATION).lower()


def ensure_ref_secret(env: Mapping[str, str]) -> None:
    """Create the secret `found_work.py` keys a security finding's ref with, owner-only in the state directory, when
    it does not exist yet. The create stages a private file and links it into place, so concurrent callers end with
    one secret. Raises OSError when the directory cannot be written."""
    base = state_dir(env)
    if base is None:
        raise OSError("no state directory resolves")
    path = base / REF_SECRET_NAME
    if path.exists():
        return
    base.mkdir(parents=True, mode=0o700, exist_ok=True)
    staged = base / f".{REF_SECRET_NAME}.{os.getpid()}.{secrets.token_hex(4)}"
    fd = os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(secrets.token_hex(32).encode("ascii"))
        try:
            os.link(staged, path)
        except FileExistsError:
            pass
    finally:
        staged.unlink()


def tokens_in(prompt: str) -> list[str]:
    """The whole code-shaped tokens of `prompt`, in order, each once. Tokens are whitespace-separated, trimmed of
    surrounding punctuation and lowercased; anything else in the prompt is dropped."""
    found: list[str] = []
    for raw in prompt.split():
        token = normalize_token(raw)
        if CODE_SHAPE.fullmatch(token) and token not in found:
            found.append(token)
    return found


def _sweep(directory: Path, now_s: float) -> None:
    for path in directory.glob("*.log"):
        try:
            if path.is_file() and now_s - path.stat().st_mtime > TTL_SECONDS:
                path.unlink()
        except OSError:
            continue


def append_prompt(directory: Path, session_id: str, prompt: str, clock: Callable[[], int] = time.time_ns) -> None:
    """Record `prompt`'s code-shaped tokens for the session as one line, in one write."""
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    line = " ".join([str(clock()), *tokens_in(prompt)]) + "\n"
    fd = os.open(record_path(directory, session_id), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, line.encode("ascii"))
    finally:
        os.close(fd)


def typed_status(directory: Path | None, session_id: str, code: str, issued_at_ns: int) -> str:
    """`typed` when a prompt submitted after `issued_at_ns` carried `code`; `not-typed` when the session has a
    record without it; `no-record` when the session has none (the hook is absent or not firing)."""
    if directory is None or not is_session_id(session_id):
        return "no-record"
    try:
        text = record_path(directory, session_id).read_text(encoding="ascii", errors="replace")
    except OSError:
        return "no-record"
    seen = False
    for line in text.splitlines():
        parts = line.split(" ")
        if not parts[0].isdigit():
            continue
        seen = True
        if int(parts[0]) > issued_at_ns and code in parts[1:]:
            return "typed"
    return "not-typed" if seen else "no-record"


def _done(env: Mapping[str, str], reason: str, clock: Callable[[], int]) -> int:
    """Log `reason` as a skip and return the hook's exit code, 0: a hook must never block the prompt."""
    path = skipped_log(env)
    if path is None:
        return 0
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, f"{clock()} skipped: {reason}\n".encode("ascii", errors="replace"))
        finally:
            os.close(fd)
    except OSError:
        pass
    return 0


def main(argv=None, *, stdin: str | None = None, env: Mapping[str, str] | None = None, clock=None) -> int:
    env = os.environ if env is None else env
    clock = clock or time.time_ns
    try:
        raw = sys.stdin.read() if stdin is None else stdin
        try:
            doc = json.loads(raw)
        except ValueError:
            return _done(env, "the payload is not JSON", clock)
        if not isinstance(doc, dict):
            return _done(env, "the payload is not a JSON object", clock)
        session_id, prompt = doc.get("session_id"), doc.get("prompt")
        if not is_session_id(session_id):
            return _done(env, "the payload carries no usable session id", clock)
        if not isinstance(prompt, str):
            return _done(env, "the payload carries no prompt text", clock)
        directory = record_dir(env)
        if directory is None:
            return _done(env, "no state directory resolves", clock)
        try:
            directory.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            directory.mkdir(mode=0o700, exist_ok=True)
            _sweep(directory, time.time())
            append_prompt(directory, session_id, prompt, clock)
        except OSError as e:
            _done(env, f"the record could not be written ({type(e).__name__})", clock)
        try:
            ensure_ref_secret(env)
        except OSError as e:
            _done(env, f"the ref secret could not be created ({type(e).__name__})", clock)
    except Exception as e:  # a hook must never block the prompt
        return _done(env, f"unexpected {type(e).__name__}", clock)
    return 0


if __name__ == "__main__":
    sys.exit(main())
