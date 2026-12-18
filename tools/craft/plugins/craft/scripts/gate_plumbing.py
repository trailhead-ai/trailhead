#!/usr/bin/env python3
"""Plumbing shared by the spec write commands (`human_only`, `ready_flip`).

    Refusal         an exception carrying a stable reason code and an exit code
    safe(text)      control-character neutralizer, then credential scrub
    clip(text, n)   text cut to n characters, so a scrub never sees unbounded input
    emit_refusal(prog, r) -> int
                    prints the `reason:` / `reason-code:` stderr pair, returns
                    the refusal's exit code

Exit 1 is a violation of the command's rules; exit 2 means it could not
complete. This module has no CLI.
"""

from __future__ import annotations

import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from criterion_gate import (  # noqa: E402
    _neutralize_control_chars,
    _scrub_credential_shaped,
)

ECHO_CHARS = 60
MAX_REASON_CHARS = 1000


class Refusal(Exception):
    def __init__(self, message: str, reason_code: str, exit_code: int):
        self.reason_code = reason_code
        self.exit_code = exit_code
        super().__init__(message)


def clip(text: str, limit: int = ECHO_CHARS) -> str:
    return text if len(text) <= limit else text[:limit] + "..."


def safe(text: str) -> str:
    return _scrub_credential_shaped(_neutralize_control_chars(text))


def emit_refusal(prog: str, r: Refusal) -> int:
    # Every vault-sourced value in a message is already repr'd, which escapes
    # every character the neutralizer would; safe() is a second layer.
    print(f"{prog}: reason: {safe(clip(str(r), MAX_REASON_CHARS))}", file=sys.stderr)
    print(f"{prog}: reason-code: {r.reason_code}", file=sys.stderr)
    return r.exit_code
