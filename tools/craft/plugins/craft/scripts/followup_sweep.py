#!/usr/bin/env python3
"""Follow-up sweep: which ready specs have follow-ups that nothing has checked yet, and where to check them.
Read-only.

Usage:
    followup_sweep.py list --root DIR [--spec spec/<id>]

`list` finds every ready spec in every configured lore vault (`lore search "kind:spec status:ready"`,
paged with `--limit`/`--offset` until `offset + showing` reaches `total`; a hit's vault directory is
matched to a vault name by exact match on the `path` of `lore vault ls --json`) and prints one JSON object
per line for each spec that has open follow-up entries. Specs with no open entry are not printed.

A spec to check has the keys `spec` (`spec/<id>`), `vault`, `parent` (`task/<id>`, its most recently
updated slice parent of any status, found with `kind:task related-spec:<id> has:label.craft.slice-parent`
and ordered by each parent's sidecar `updated-at`) and `repository` (the one repository to check it
against). A spec to skip has `spec`, `skip` and, when known, `vault`; the skip is one of:
- `unsafe-id`: the spec, its vault or a slice parent has a name outside `[A-Za-z0-9][A-Za-z0-9._-]*`;
  the name never reaches a lore argv;
- `spec-unreadable`: lore could not show the spec or a slice parent, or its follow-ups are malformed;
- `nothing-to-check`: every open entry already carries a verdict;
- `read-only-vault`: the vault's scope is not `default`, `product` or `team` (an unrecognised scope fails
  closed);
- `no-repository`: no unchecked entry's path exists in a repository;
- `several-repositories`: they exist in more than one; `repositories` names them;
- `no-slice-parent`: the spec has no slice parent.
With `--spec`, only that spec is listed; when it is not a ready spec the one line is `{"spec", "skip"}`
with `not-ready` (it exists in a vault with another status) or `not-found`.

The repositories are DIR itself when it is a git work tree (it has a `.git`), else its immediate children
that are, skipping any that is a symlink. An entry's path matches a repository only when, with a `:line`
or `:line-line` suffix removed, it is relative, has no empty, `.` or `..` segment, and its real path exists
inside the repository's real path.

Nothing is printed until the whole listing has succeeded. Exit 0 when it has. Exit 2 prints nothing on
stdout and one `reason-code:` line on stderr, one of REASON_CODES: `lore-missing`, `timeout`,
`lore-failed` (the listing search or `vault ls` failed), `no-vaults`, `index-stale` (lore reports its
index stale, so ready specs may be missing), `search-unreadable` (a search reply could not be read, or its
counts cannot be reconciled), `unknown-vault` (a hit's vault is not a configured vault),
`invalid-arguments`, `invalid-root` and `internal-error`. A lore failure on one spec's own reads skips
that spec only.

Invariants and security posture:
- Every `lore` call is an argv list run without a shell, through one injectable runner
  (`main(argv, runner=...)`).
- `lore`'s own output and vault text are never printed except as the JSON fields above; a name printed in
  an `unsafe-id` line is cleaned by `followup_gather.sanitize_text`.
- Specs are read with found_work's own entry reader, so a spec is judged by the same grammar the check
  moves use.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import found_work  # noqa: E402
from followup_gather import sanitize_text  # noqa: E402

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
        "internal-error",
    }
)
SPEC_QUERY = "kind:spec status:ready"
PAGE_SIZE = 50
MAX_PAGES = 1000
WRITABLE_SCOPES = frozenset({"default", "product", "team"})
_SAFE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
_SPEC_ARG_RE = re.compile(r"spec/([A-Za-z0-9][A-Za-z0-9._-]{0,127})")
_LINE_SUFFIX_RE = re.compile(r":[0-9]+(?:-[0-9]+)?$")
_LORE_FAILURES = frozenset({"lore-failed", "lore-missing", "timeout"})


class Fail(Exception):
    """A failure that ends the command with a stable `reason-code:`; carries no vault text."""

    def __init__(self, code: str):
        assert code in REASON_CODES, code
        super().__init__(code)
        self.code = code


class _Skip(Exception):
    """One spec is skipped with this reason; the listing goes on."""

    def __init__(self, reason: str, **detail):
        super().__init__(reason)
        self.reason = reason
        self.detail = detail


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):
        raise Fail("invalid-arguments")


def _lore(runner, argv: list[str]) -> subprocess.CompletedProcess:
    try:
        return runner(argv)
    except FileNotFoundError:
        raise Fail("lore-missing") from None
    except subprocess.TimeoutExpired:
        raise Fail("timeout") from None


def _json_reply(done: subprocess.CompletedProcess, code: str):
    if done.returncode != 0:
        raise Fail("lore-failed")
    try:
        return json.loads(done.stdout)
    except ValueError:
        raise Fail(code) from None


def _is_count(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _search(runner, query: str) -> list:
    """Every hit of `query`, paged until `offset + showing` reaches `total`. A page whose counts cannot be
    reconciled is `search-unreadable`; a stale index is `index-stale`."""
    hits: list = []
    offset = 0
    total = None
    for _ in range(MAX_PAGES):
        argv = ["search", "--json", "--limit", str(PAGE_SIZE), "--offset", str(offset), query]
        doc = _json_reply(_lore(runner, argv), "search-unreadable")
        page = doc.get("hits") if isinstance(doc, dict) else None
        showing = doc.get("showing") if isinstance(doc, dict) else None
        page_total = doc.get("total") if isinstance(doc, dict) else None
        if not isinstance(page, list) or not _is_count(showing) or not _is_count(page_total):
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


def _vaults(runner) -> dict[str, tuple[str, str | None]]:
    """Configured vaults by directory: (name, scope)."""
    rows = _json_reply(_lore(runner, ["vault", "ls", "--json"]), "lore-failed")
    if not isinstance(rows, list):
        raise Fail("lore-failed")
    by_path: dict[str, tuple[str, str | None]] = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("name"), str) or not isinstance(row.get("path"), str):
            raise Fail("lore-failed")
        scope = row.get("scope")
        by_path[row["path"].rstrip("/")] = (row["name"], scope if isinstance(scope, str) else None)
    if not by_path:
        raise Fail("no-vaults")
    return by_path


def repositories(root: Path) -> list[Path]:
    """The git work trees to check against: `root` when it is one, else its immediate children that are and
    are not symlinks."""
    if (root / ".git").exists():
        return [root]
    found = []
    for child in sorted(root.iterdir()):
        if child.is_symlink() or not child.is_dir():
            continue
        git = child / ".git"
        if git.exists() and not git.is_symlink():
            found.append(child)
    return found


def _resolves_in(path: str, repo: Path) -> bool:
    relative = _LINE_SUFFIX_RE.sub("", path)
    if not relative or any(s in ("", ".", "..") for s in relative.split("/")):
        return False
    real = (repo / relative).resolve()
    return real.is_relative_to(repo.resolve()) and real.exists()


def matching_repositories(paths, repos: list[Path]) -> list[Path]:
    """The `repos` in which at least one of `paths` exists, by the rule in the module docstring."""
    return [repo for repo in repos if any(_resolves_in(p, repo) for p in paths)]


def _show(runner, vault: str, record: str) -> dict:
    done = runner(["record", "show", record, "--vault", vault, "--json"])
    try:
        doc = json.loads(done.stdout) if done.returncode == 0 else None
    except ValueError:
        doc = None
    sidecar = doc.get("sidecar") if isinstance(doc, dict) else None
    if not isinstance(sidecar, dict):
        raise _Skip("spec-unreadable")
    return sidecar


def _newest_slice_parent(runner, vault: str, vault_path: str, spec: str) -> str | None:
    try:
        hits = _search(runner, f"kind:task related-spec:{spec} has:label.craft.slice-parent")
    except Fail as failure:
        if failure.code in _LORE_FAILURES:
            raise _Skip("spec-unreadable") from None
        raise
    prefix = f"{vault_path}/task/"
    names = []
    for hit in hits:
        hit_vault = hit.get("vault") if isinstance(hit, dict) else None
        hit_id = hit.get("id") if isinstance(hit, dict) else None
        if not isinstance(hit_vault, str) or hit_vault.rstrip("/") != vault_path:
            continue
        if not isinstance(hit_id, str) or not hit_id.startswith(prefix):
            raise Fail("search-unreadable")
        name = hit_id[len(prefix):]
        if not _SAFE_RE.fullmatch(name):
            raise _Skip("unsafe-id")
        names.append(name)
    newest = None
    for name in names:
        sidecar = _show(runner, vault, f"task/{name}")
        updated = sidecar.get("updated-at")
        related = sidecar.get("related")
        specs = related.get("spec") if isinstance(related, dict) else None
        if not isinstance(updated, str):
            raise _Skip("spec-unreadable")
        if isinstance(specs, list) and spec in specs and (newest is None or (updated, name) > newest):
            newest = (updated, name)
    return f"task/{newest[1]}" if newest else None


def _classify(runner, vault: str, vault_path: str, scope: str | None, name: str, repos: list[Path]) -> dict | None:
    """The output line for one ready spec, or None when it has no open entry."""
    try:
        entries, _, _ = found_work._read_entries(runner, f"spec/{name}", vault)
    except found_work.Refusal:
        raise _Skip("spec-unreadable") from None
    open_entries = [e for e in entries if e.status_kind == "open"]
    if not open_entries:
        return None
    unchecked = [e for e in open_entries if not e.verdicts]
    if not unchecked:
        raise _Skip("nothing-to-check")
    if scope not in WRITABLE_SCOPES:
        raise _Skip("read-only-vault")
    matched = matching_repositories([p for e in unchecked for p in e.where], repos)
    if not matched:
        raise _Skip("no-repository")
    if len(matched) > 1:
        raise _Skip("several-repositories", repositories=[str(r) for r in matched])
    parent = _newest_slice_parent(runner, vault, vault_path, name)
    if parent is None:
        raise _Skip("no-slice-parent")
    return {"spec": f"spec/{name}", "vault": vault, "parent": parent, "repository": str(matched[0])}


def _why_not_listed(runner, name: str, vaults) -> str:
    for vault, _ in vaults.values():
        if not _SAFE_RE.fullmatch(vault):
            continue
        done = runner(["record", "show", f"spec/{name}", "--vault", vault, "--json"])
        if done.returncode == 0:
            return "not-ready"
        if "record not found" not in done.stderr:
            raise Fail("lore-failed")
    return "not-found"


def list_command(args, runner) -> list[dict]:
    root = Path(args.root).absolute()
    if not root.is_dir():
        raise Fail("invalid-root")
    only = _SPEC_ARG_RE.fullmatch(args.spec).group(1) if args.spec else None
    vaults = _vaults(runner)
    hits = _search(runner, SPEC_QUERY)
    repos = repositories(root)
    lines: list[dict] = []
    seen_only = False
    for hit in hits:
        hit_id = hit.get("id") if isinstance(hit, dict) else None
        hit_vault = hit.get("vault") if isinstance(hit, dict) else None
        if not isinstance(hit_id, str) or not isinstance(hit_vault, str):
            raise Fail("search-unreadable")
        vault_path = hit_vault.rstrip("/")
        if vault_path not in vaults:
            raise Fail("unknown-vault")
        prefix = f"{vault_path}/spec/"
        if not hit_id.startswith(prefix):
            raise Fail("search-unreadable")
        name = hit_id[len(prefix):]
        vault, scope = vaults[vault_path]
        if only is not None and name != only:
            continue
        seen_only = True
        if not (_SAFE_RE.fullmatch(name) and _SAFE_RE.fullmatch(vault)):
            lines.append({"spec": sanitize_text(f"spec/{name}", 100), "skip": "unsafe-id"})
            continue
        try:
            line = _classify(runner, vault, vault_path, scope, name, repos)
        except _Skip as skip:
            line = {"spec": f"spec/{name}", "vault": vault, "skip": skip.reason, **skip.detail}
        if line is not None:
            lines.append(line)
    if only is not None and not seen_only:
        lines.append({"spec": f"spec/{only}", "skip": _why_not_listed(runner, only, vaults)})
    return lines


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="followup_sweep.py")
    commands = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)
    listing = commands.add_parser("list")
    listing.add_argument("--root", required=True)
    listing.add_argument("--spec")
    return parser


def _check_arguments(args) -> None:
    if args.command == "list" and args.spec is not None and not _SPEC_ARG_RE.fullmatch(args.spec):
        raise Fail("invalid-arguments")


def main(argv=None, runner=None) -> int:
    runner = runner or found_work.lore_runner
    try:
        args = _parser().parse_args(argv)
        _check_arguments(args)
        lines = list_command(args, runner)
    except Fail as failure:
        print(f"reason-code: {failure.code}", file=sys.stderr)
        return 2
    except Exception:
        print("reason-code: internal-error", file=sys.stderr)
        return 2
    for line in lines:
        print(json.dumps(line))
    return 0


if __name__ == "__main__":
    sys.exit(main())
