#!/usr/bin/env python3
"""PreToolUse guard: the agent's own tools cannot write the operator-confirmation record.

Claude Code runs this before Write, Edit, MultiEdit, NotebookEdit and Bash (the matcher in `hooks/hooks.json`),
with the tool call as a JSON payload on stdin. It denies, by exit code 2 and a stderr line the model sees, any
call that could add to the directory `record_operator_reply.py` keeps (`<state>/craft/operator-replies`):

- a file tool whose `file_path` / `notebook_path` resolves, through symlinks and `..` segments and relative to the
  payload's working directory, to the directory or anything under it (compared casefolded, as lore's vault guard
  does, so an alternate-case spelling on a case-insensitive filesystem is denied too);
- a Bash command that names the directory: its absolute path, or the directory's own name (`operator-replies`),
  which also catches `$XDG_STATE_HOME/craft/operator-replies`, `~/.local/state/craft/operator-replies` and a
  `cd` followed by a relative path. The name is checked even when the state directory cannot be resolved.

Everything else is allowed. A payload it cannot read is allowed too (exit 0, nothing printed): the guard protects
one narrow directory and must not brick every tool call over a parse failure, the posture of lore's vault guard.

Named limit: this is a textual guard backed by the Bash sandbox, not cryptography. A command that builds the
directory name indirectly (string concatenation, a glob) names nothing the guard can see; the record is protected
by the guard and the sandbox together, and removing craft's hooks leaves every security drop refused
`no-operator-prompt-recorded` rather than open.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Mapping

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import record_operator_reply as replies  # noqa: E402

FILE_TOOLS = {"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path", "NotebookEdit": "notebook_path"}
DENIAL = (
    "craft: the operator-confirmation record is written only by craft's prompt-submit hook; "
    "ask the operator to type the confirmation code themselves instead of writing it"
)


def _real(path: str) -> str:
    return os.path.realpath(path).casefold()


def _under(target: str, root: str) -> bool:
    return target == root or target.startswith(root + os.sep)


def _file_target_denied(raw: str, cwd: str | None, directory: Path | None) -> bool:
    if directory is None:
        return False
    path = raw if os.path.isabs(raw) or not cwd else os.path.join(cwd, raw)
    return _under(_real(path), _real(str(directory)))


def _command_denied(command: str, directory: Path | None) -> bool:
    folded = command.casefold()
    if replies.RECORD_DIRNAME in folded:
        return True
    return directory is not None and any(form.casefold() in folded for form in {str(directory), _real(str(directory))})


def main(argv=None, *, stdin: str | None = None, env: Mapping[str, str] | None = None) -> int:
    env = os.environ if env is None else env
    try:
        doc = json.loads(sys.stdin.read() if stdin is None else stdin)
        tool, tool_input = doc["tool_name"], doc["tool_input"]
        if not isinstance(tool, str) or not isinstance(tool_input, dict):
            return 0
        directory = replies.record_dir(env)
        cwd = doc.get("cwd") if isinstance(doc.get("cwd"), str) else None
        if tool in FILE_TOOLS:
            target = tool_input.get(FILE_TOOLS[tool])
            denied = isinstance(target, str) and _file_target_denied(target, cwd, directory)
        elif tool == "Bash":
            command = tool_input.get("command")
            denied = isinstance(command, str) and _command_denied(command, directory)
        else:
            denied = False
    except (ValueError, KeyError, TypeError, AttributeError, OSError):
        return 0
    if denied:
        print(DENIAL, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
