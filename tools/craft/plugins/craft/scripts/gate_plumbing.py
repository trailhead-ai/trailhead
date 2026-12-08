#!/usr/bin/env python3
"""Plumbing shared by the section write gates (`followups_gate`, `waiting_gate`).

    Refusal         an exception carrying a stable reason code and an exit code
    safe(text)      control-character neutralizer, then credential scrub
    safe_keeping_paths(text)
                    `safe`, except that a file path of short segments is kept (see its docstring)
    clip(text, n)   text cut to n characters, so a scrub never sees unbounded input
    load_prior(p)   (body, revision) from a `lore record show <spec> --json` file
    read_stdin()    the proposed body, capped, UTF-8, non-empty
    emit_refusal(prog, r) -> int
                    prints the `reason:` / `reason-code:` stderr pair, returns
                    the refusal's exit code

Exit 1 is a violation of the gate's rules; exit 2 means the gate could not
certify (stdin or prior unusable). This module has no CLI.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from criterion_gate import (  # noqa: E402
    _neutralize_control_chars,
    _scrub_credential_shaped,
)

MAX_BYTES = 256 * 1024
ECHO_CHARS = 60
MAX_REASON_CHARS = 1000
_REVISION_RE = re.compile(r"[0-9a-f]{64}")


class Refusal(Exception):
    def __init__(self, message: str, reason_code: str, exit_code: int):
        self.reason_code = reason_code
        self.exit_code = exit_code
        super().__init__(message)


def clip(text: str, limit: int = ECHO_CHARS) -> str:
    return text if len(text) <= limit else text[:limit] + "..."


def safe(text: str) -> str:
    return _scrub_credential_shaped(_neutralize_control_chars(text))


_DIR_SEGMENT_RE = re.compile(r"[a-z0-9._-]{1,31}")
_FILE_SEGMENT_RE = re.compile(r"[A-Za-z0-9_-]{1,31}\.[a-z0-9]{1,8}")
_PATH_EDGE_RE = re.compile(r"\(?(?P<core>[^()]*?)[,;)]*")
_SECRET_NAMES = frozenset(
    {"secret", "token", "password", "passwd", "api_key", "apikey", "bearer", "auth", "credential", "credentials"})


def _is_path(token: str) -> bool:
    """True for a plain file path: a token (a leading `(` and trailing `,`, `;` or `)` aside) that holds a `/`,
    whose every segment but the last is 1 to 31 lowercase characters of `[a-z0-9._-]`, and whose last segment is
    that same shape or a filename with an extension (`[A-Za-z0-9_-]{1,31}.[a-z0-9]{1,8}`), and is not the name of a
    credential (with or without an extension); a segment `_scrub_credential_shaped` would change is never kept."""
    edges = _PATH_EDGE_RE.fullmatch(token)
    if edges is None or "/" not in edges.group("core"):
        return False
    core = edges.group("core")
    *dirs, last = core.split("/")
    if not all(_DIR_SEGMENT_RE.fullmatch(d) for d in dirs):
        return False
    if not (_DIR_SEGMENT_RE.fullmatch(last) or _FILE_SEGMENT_RE.fullmatch(last)):
        return False
    if last.split(".")[0].lower() in _SECRET_NAMES:
        return False
    return all(_scrub_credential_shaped(segment) == segment for segment in (*dirs, last))


def safe_keeping_paths(text: str) -> str:
    """`safe(text)`, except that a plain file path (see `_is_path`) is kept: `safe` redacts any path of about 30
    characters or more as a credential-shaped run. Each whitespace-delimited token is judged on its own. The kept
    tokens are swapped for one fixed word that equals no token of `text` and holds a digit, so the rules that redact
    a digit-bearing value after a key or an arrow treat it as they would the path, `safe` runs once over the whole
    text so its rules that span tokens (a key and its value, `Bearer` and its token) still see their context, and
    the kept tokens go back in the places that word still holds. When the word was redacted or merged by a rule, so that
    the places no longer match the kept tokens, the result is `safe(text)` unchanged."""
    text = _neutralize_control_chars(text)
    parts = re.split(r"(\s+)", text)
    kept = [i for i in range(0, len(parts), 2) if _is_path(parts[i])]
    if not kept:
        return _scrub_credential_shaped(text)
    taken = set(parts[::2])
    mask = "x0" * 4
    while mask in taken:
        mask += "x0"
    masked = list(parts)
    for i in kept:
        masked[i] = mask
    out = re.split(r"(\s+)", _scrub_credential_shaped("".join(masked)))
    slots = [j for j in range(0, len(out), 2) if out[j] == mask]
    if len(slots) != len(kept):
        return _scrub_credential_shaped(text)
    for j, i in zip(slots, kept):
        out[j] = parts[i]
    return "".join(out)


def load_prior(path_str: str) -> tuple[str, str]:
    """(body, revision) from the `--prior` document."""
    try:
        with Path(path_str).open("rb") as f:
            raw = f.read(MAX_BYTES + 1)
    except OSError as e:
        raise Refusal(f"--prior file {clip(path_str)!r} could not be read: {e}", "unreadable-prior", 2)
    if len(raw) > MAX_BYTES:
        raise Refusal(
            f"--prior file {clip(path_str)!r} exceeds the {MAX_BYTES}-byte cap", "unreadable-prior", 2
        )
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as e:
        raise Refusal(
            f"--prior is not valid UTF-8 JSON ({type(e).__name__}) — pass the output of "
            "'lore record show spec/<n> --json'",
            "malformed-prior",
            2,
        )
    fields = ("body", "revision", "layer")
    if not isinstance(data, dict) or not all(isinstance(data.get(k), str) for k in fields):
        raise Refusal(
            "--prior must be a JSON object with string 'body', 'revision' and 'layer' — "
            "pass the output of 'lore record show spec/<n> --json'",
            "malformed-prior",
            2,
        )
    if not _REVISION_RE.fullmatch(data["revision"]):
        raise Refusal(
            "--prior 'revision' is not a 64-character lowercase hex digest — "
            "pass the output of 'lore record show spec/<n> --json'",
            "malformed-prior",
            2,
        )
    if data["layer"] != "personal":
        raise Refusal(
            "--prior is not from a personal-layer vault: in a shared vault 'show' "
            "XML-escapes the body, so a body composed from it would write escaped text",
            "shared-layer-prior",
            2,
        )
    return data["body"], data["revision"]


def read_stdin() -> str:
    raw = sys.stdin.buffer.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise Refusal(
            f"proposed body on stdin exceeds the {MAX_BYTES}-byte cap", "stdin-too-large", 2
        )
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as e:
        raise Refusal(f"proposed body on stdin is not valid UTF-8: {e}", "non-utf8-stdin", 2)
    if not text.strip():
        raise Refusal("proposed body on stdin is empty", "empty-stdin", 2)
    return text


def emit_refusal(prog: str, r: Refusal) -> int:
    # Every vault-sourced value in a message is already repr'd, which escapes
    # every character the neutralizer would; safe() is a second layer.
    print(f"{prog}: reason: {safe(clip(str(r), MAX_REASON_CHARS))}", file=sys.stderr)
    print(f"{prog}: reason-code: {r.reason_code}", file=sys.stderr)
    return r.exit_code
