#!/usr/bin/env python3
"""Lore reads the craft scripts share: list the configured vaults, read a record's
sidecar, and resolve a spec name to the one vault that holds it.

Every `lore` call goes through a runner, `runner(argv, stdin=None) ->
CompletedProcess`; `lore_runner` is the production one, and callers and tests pass
their own. A failure raises LoreReadError, whose `reason` is one of REASON_CODES
and carries no vault text.

Invariants and security posture:
- Every `lore` call is an argv list run without a shell, with a timeout and
  no stdin unless a body is given.
- A vault whose name fails the shape check (`^[A-Za-z0-9._/-]+$`, no leading
  `-`, no `..` segment) is skipped: never queried and never returned.
- A sidecar that is valid JSON but lacks `kind` or `status` is a failed read.
"""

from __future__ import annotations

import json
import re
import subprocess

REASON_CODES = frozenset(
    {
        "no-vaults",
        "spec-not-found",
        "spec-ambiguous",
        "not-a-spec",
        "malformed-sidecar",
        "empty-sidecar",
        "lore-missing",
        "lore-timeout",
        "lore-failed",
        "lore-output-not-json",
    }
)

NAME_RE = re.compile(r"[A-Za-z0-9._/-]+")
LORE_TIMEOUT_SECONDS = 30


class LoreReadError(Exception):
    """A failure that maps to a stable `reason-code:`; carries no vault text."""

    def __init__(self, reason: str):
        assert reason in REASON_CODES, reason
        super().__init__(reason)
        self.reason = reason


def lore_runner(argv: list[str], stdin: str | None = None) -> subprocess.CompletedProcess:
    """Run `lore <argv>` with no shell and a timeout. `stdin` is piped as the body
    when given; otherwise stdin is closed, since a metadata-only `lore record
    update` errors on a stdin that is open but silent. May raise
    FileNotFoundError (no `lore` on PATH) or subprocess.TimeoutExpired."""
    kwargs = {"stdin": subprocess.DEVNULL} if stdin is None else {"input": stdin}
    return subprocess.run(
        ["lore", *argv],
        capture_output=True,
        text=True,
        timeout=LORE_TIMEOUT_SECONDS,
        shell=False,
        **kwargs,
    )


def _call(runner, argv: list[str]) -> subprocess.CompletedProcess:
    try:
        return runner(argv)
    except FileNotFoundError:
        raise LoreReadError("lore-missing") from None
    except subprocess.TimeoutExpired:
        raise LoreReadError("lore-timeout") from None


def _vault_rows(runner) -> list[list[str]]:
    done = _call(runner, ["vault", "ls"])
    if done.returncode != 0:
        raise LoreReadError("lore-failed")
    rows = [[c.strip() for c in line.split("\t")] for line in done.stdout.splitlines()]
    rows = [r for r in rows if r[0] and _shape_ok(r[0])]
    if not rows:
        raise LoreReadError("no-vaults")
    return rows


def list_vaults(runner) -> list[str]:
    return [row[0] for row in _vault_rows(runner)]


def _parse_sidecar(stdout: str) -> dict:
    try:
        doc = json.loads(stdout)
    except ValueError:
        raise LoreReadError("lore-output-not-json") from None
    if not isinstance(doc, dict):
        raise LoreReadError("lore-output-not-json")
    sidecar = doc.get("sidecar")
    if not sidecar:
        raise LoreReadError("empty-sidecar")
    if not isinstance(sidecar, dict) or "kind" not in sidecar or "status" not in sidecar:
        raise LoreReadError("malformed-sidecar")
    return sidecar


def _show(runner, vault: str, record_id: str) -> dict | None:
    """The sidecar of `record_id` in `vault`, or None when it is not there."""
    done = _call(runner, ["record", "show", "--json", "--vault", vault, record_id])
    if done.returncode != 0:
        if "record not found" in done.stderr:
            return None
        raise LoreReadError("lore-failed")
    return _parse_sidecar(done.stdout)


def resolve_spec(runner, name: str) -> tuple[str, dict]:
    """Return (vault, sidecar) for `spec/<name>`, found in exactly one vault."""
    found: list[tuple[str, dict]] = []
    for vault in list_vaults(runner):
        sidecar = _show(runner, vault, f"spec/{name}")
        if sidecar is not None:
            found.append((vault, sidecar))
    if not found:
        raise LoreReadError("spec-not-found")
    if len(found) > 1:
        raise LoreReadError("spec-ambiguous")
    vault, sidecar = found[0]
    if sidecar["kind"] != "spec":
        raise LoreReadError("not-a-spec")
    return vault, sidecar


def _labels(sidecar: dict) -> dict:
    labels = sidecar.get("labels")
    return labels if isinstance(labels, dict) else {}


def _call_json(runner, argv: list[str]):
    done = _call(runner, argv)
    if done.returncode != 0:
        raise LoreReadError("lore-failed")
    try:
        return json.loads(done.stdout)
    except ValueError:
        raise LoreReadError("lore-output-not-json") from None


def _shape_ok(name: str) -> bool:
    return (
        NAME_RE.fullmatch(name) is not None
        and not name.startswith("-")
        and ".." not in name.split("/")
    )
