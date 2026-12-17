#!/usr/bin/env python3
"""The record read and write primitives shared by the spec writers (`ready_flip.py`,
`human_only.py`). A module, not a command.

    check_names(*names)               refuses a spec, parent or vault name with an unusable shape
                                      (`invalid-name`) before any lore call
    read_record(runner, vault, id, missing_code, personal_only=True)
                                      (sidecar, body, revision, layer) of a record, read through
                                      `lore record show --json`; a shared-layer record is refused
                                      (`shared-layer-prior`) unless `personal_only` is False, because
                                      `show` XML-escapes shared bodies
    append_to_section(body, heading, duplicate_code, new_lines, separated=False)
                                      `new_lines` at the end of a section, creating it at the end
                                      of the body when absent
    write_record, update_argv, refuse_if_base_rejected, revision_changed
                                      write a record with `--base <revision read>`, refuse a lore
                                      whose `record update` has no `--base`, and tell a concurrent
                                      change (a changed revision) from a failed write

A lore that rejects `--base` as an unrecognised argument is `lore-too-old` (exit 2), not a failed
write. Every refusal is a `gate_plumbing.Refusal`.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import lore_read  # noqa: E402
import markdown_section  # noqa: E402
from gate_plumbing import Refusal  # noqa: E402

_BASE_REJECTED_RE = re.compile(r"unrecogni[sz]ed arguments?:.*--base")


def check_names(*names: str | None) -> None:
    for name in names:
        if name is not None and not lore_read._shape_ok(name):
            raise Refusal(
                "a spec, parent or vault name has a shape that cannot be used",
                "invalid-name",
                2,
            )


def refusal_from(err: lore_read.LoreReadError, exit_code: int = 2) -> Refusal:
    return Refusal(f"lore could not be read: {err.reason}", err.reason, exit_code)


def read_record(runner, vault: str, record_id: str, missing_code: str, *, personal_only: bool = True):
    """(sidecar, body, revision, layer) of `record_id`."""
    try:
        done = lore_read._call(runner, ["record", "show", "--json", "--vault", vault, record_id])
        if done.returncode != 0:
            if "record not found" in done.stderr:
                raise Refusal(f"{record_id} was not found in the vault", missing_code, 1)
            raise Refusal(f"lore could not show {record_id}", "lore-failed", 2)
        sidecar = lore_read._parse_sidecar(done.stdout)
    except lore_read.LoreReadError as err:
        raise refusal_from(err)
    doc = json.loads(done.stdout)
    body, revision, layer = doc.get("body"), doc.get("revision"), doc.get("layer")
    if not isinstance(body, str) or not isinstance(revision, str) or not revision:
        raise Refusal(f"lore's reply for {record_id} is malformed", "malformed-sidecar", 2)
    if personal_only and layer != "personal":
        raise Refusal(
            f"{record_id} is not in a personal-layer vault: in a shared vault 'show' "
            "XML-escapes the body, so a body composed from it would write escaped text",
            "shared-layer-prior",
            2,
        )
    return sidecar, body, revision, layer


def append_to_section(
    body: str, heading: str, duplicate_code: str, new_lines: list[str], *, separated: bool = False
) -> str:
    """`body` with `new_lines` after the last non-blank line of its `heading` section (after
    a blank line when `separated`), or under a new `heading` at the end of the body when it
    has none."""
    lines, masked = markdown_section.split_body(body)
    located = markdown_section.section_range(lines, masked, heading, duplicate_code)
    if located is None:
        return body.rstrip("\n") + "\n\n" + heading + "\n\n" + "\n".join(new_lines) + "\n"
    start, end = located
    last = start
    for i in range(start + 1, end):
        if lines[i].strip():
            last = i
    lines[last + 1 : last + 1] = ([""] if separated else []) + new_lines
    return "\n".join(lines)


def write_record(runner, argv: list[str], stdin: str):
    try:
        return runner(argv, stdin=stdin)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None


def update_argv(record_id: str, vault: str, revision: str) -> list[str]:
    return ["record", "update", record_id, "--vault", vault, "--base", revision]


def refuse_if_base_rejected(done) -> None:
    if done is not None and done.returncode != 0 and _BASE_REJECTED_RE.search(done.stderr or ""):
        raise Refusal("this lore's 'record update' has no --base, so nothing was written", "lore-too-old", 2)


def revision_changed(runner, vault: str, record_id: str, revision: str, missing: str) -> bool:
    try:
        return read_record(runner, vault, record_id, missing)[2] != revision
    except Refusal:
        return False
