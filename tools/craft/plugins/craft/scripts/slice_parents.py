#!/usr/bin/env python3
"""The newest slice parent of a spec, and the lore reads it takes, shared by `followup_sweep.py` and
`found_work.py restorable`.

`newest_slice_parent(runner, vault, vault_path, spec, page_size)` searches
`kind:task related-spec:<spec> has:label.craft.slice-parent`, keeps the hits in the vault whose directory is
`vault_path`, and returns `task/<id>` of the one whose sidecar `updated-at` is newest, whatever its status, or None
when the spec names none. It raises `Skip` (reason `slice-parent-unreadable` when the search or a parent's record
could not be read, `unsafe-id` when a parent's name is outside `SAFE_RE`). `vault_path(runner, name)` is the directory
of a configured vault, `Fail("unknown-vault")` when lore lists none by that name. `search` pages a query until
`offset + showing` reaches `total`.

`Fail` is a failure that ends a command with a stable reason-code from `REASON_CODES`; `Skip` is one spec skipped.
`runner(argv) -> subprocess.CompletedProcess` runs `lore <argv>`; tests inject a fake.
"""

from __future__ import annotations

import json
import re
import subprocess

REASON_CODES = frozenset(
    {
        "lore-missing",
        "timeout",
        "lore-failed",
        "no-vaults",
        "index-stale",
        "search-unreadable",
        "unknown-vault",
        "invalid-arguments",
        "invalid-root",
        "malformed-input",
        "internal-error",
    }
)
PAGE_SIZE = 50
MAX_PAGES = 1000
SAFE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")


class Fail(Exception):
    """A failure that ends the command with a stable `reason-code:`; carries no vault text."""

    def __init__(self, code: str):
        assert code in REASON_CODES, code
        super().__init__(code)
        self.code = code


class Skip(Exception):
    """One spec is skipped with this reason; the listing goes on."""

    def __init__(self, reason: str, **detail):
        super().__init__(reason)
        self.reason = reason
        self.detail = detail


def lore(runner, argv: list[str]) -> subprocess.CompletedProcess:
    try:
        return runner(argv)
    except FileNotFoundError:
        raise Fail("lore-missing") from None
    except subprocess.TimeoutExpired:
        raise Fail("timeout") from None


def json_reply(done: subprocess.CompletedProcess, code: str):
    if done.returncode != 0:
        raise Fail("lore-failed")
    try:
        return json.loads(done.stdout)
    except ValueError:
        raise Fail(code) from None


def is_count(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def search(runner, query: str, page_size: int = PAGE_SIZE) -> list:
    """Every hit of `query`, paged until `offset + showing` reaches `total`. A page whose counts cannot be
    reconciled is `search-unreadable`; a stale index is `index-stale`."""
    hits: list = []
    offset = 0
    total = None
    for _ in range(MAX_PAGES):
        argv = ["search", "--json", "--limit", str(page_size), "--offset", str(offset), query]
        doc = json_reply(lore(runner, argv), "search-unreadable")
        page = doc.get("hits") if isinstance(doc, dict) else None
        showing = doc.get("showing") if isinstance(doc, dict) else None
        page_total = doc.get("total") if isinstance(doc, dict) else None
        if not isinstance(page, list) or not is_count(showing) or not is_count(page_total):
            raise Fail("search-unreadable")
        if len(page) != showing or (total is not None and page_total != total):
            raise Fail("search-unreadable")
        if doc.get("stale") or doc.get("config_stale"):
            raise Fail("index-stale")
        total = page_total
        offset += showing
        hits.extend(page)
        if offset > total:
            raise Fail("search-unreadable")
        if offset == total:
            if doc.get("truncated"):
                raise Fail("search-unreadable")
            return hits
        if showing == 0:
            raise Fail("search-unreadable")
    raise Fail("search-unreadable")


def vault_path(runner, name: str) -> str:
    """The directory of the configured vault `name`."""
    rows = json_reply(lore(runner, ["vault", "ls", "--json"]), "lore-failed")
    if not isinstance(rows, list):
        raise Fail("lore-failed")
    found = None
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("name"), str) or not isinstance(row.get("path"), str):
            raise Fail("lore-failed")
        if row["name"] == name:
            found = row["path"].rstrip("/")
    if found is None:
        raise Fail("unknown-vault")
    return found


def _show(runner, vault: str, record: str) -> dict:
    try:
        done = lore(runner, ["record", "show", record, "--vault", vault, "--json"])
    except Fail:
        raise Skip("slice-parent-unreadable") from None
    try:
        doc = json.loads(done.stdout) if done.returncode == 0 else None
    except ValueError:
        doc = None
    sidecar = doc.get("sidecar") if isinstance(doc, dict) else None
    if not isinstance(sidecar, dict):
        raise Skip("slice-parent-unreadable")
    return sidecar


def newest_slice_parent(runner, vault: str, vault_dir: str, spec: str, page_size: int = PAGE_SIZE) -> str | None:
    try:
        hits = search(runner, f"kind:task related-spec:{spec} has:label.craft.slice-parent", page_size)
    except Fail:
        raise Skip("slice-parent-unreadable") from None
    prefix = f"{vault_dir}/task/"
    names = []
    for hit in hits:
        hit_vault = hit.get("vault") if isinstance(hit, dict) else None
        hit_id = hit.get("id") if isinstance(hit, dict) else None
        if not isinstance(hit_vault, str) or hit_vault.rstrip("/") != vault_dir:
            continue
        if not isinstance(hit_id, str) or not hit_id.startswith(prefix):
            raise Skip("slice-parent-unreadable")
        name = hit_id[len(prefix):]
        if not SAFE_RE.fullmatch(name):
            raise Skip("unsafe-id")
        names.append(name)
    newest = None
    for name in names:
        sidecar = _show(runner, vault, f"task/{name}")
        updated = sidecar.get("updated-at")
        related = sidecar.get("related")
        specs = related.get("spec") if isinstance(related, dict) else None
        if not isinstance(updated, str):
            raise Skip("slice-parent-unreadable")
        if isinstance(specs, list) and spec in specs and (newest is None or (updated, name) > newest):
            newest = (updated, name)
    return f"task/{newest[1]}" if newest else None
