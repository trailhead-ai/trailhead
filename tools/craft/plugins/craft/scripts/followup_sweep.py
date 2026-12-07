#!/usr/bin/env python3
"""Follow-up sweep: which ready specs have follow-ups that nothing has checked yet, where to check them, and
writing the checker's verdicts for each.

Usage:
    followup_sweep.py list --root DIR [--spec spec/<id>]
    followup_sweep.py apply --spec spec/<id> --vault NAME --parent task/<id> --dir DIR [--session-id ID] [--dry-run]
    followup_sweep.py summary --dir SWEEPDIR

`list` is read-only. `apply` and `summary` are described after it.

`list` finds every ready spec in every configured lore vault (`lore search "kind:spec status:ready"`,
paged with `--limit`/`--offset` until `offset + showing` reaches `total`; a hit's vault directory is
matched to a vault name by exact match on the `path` of `lore vault ls --json`) and prints one JSON object
per line for each spec that has open follow-up entries. Specs with no open entry are not printed, unless one is asked
for with `--spec`.

A spec to check has the keys `spec` (`spec/<id>`), `vault`, `parent` (`task/<id>`, its most recently
updated slice parent of any status, found with `kind:task related-spec:<id> has:label.craft.slice-parent`
and ordered by each parent's sidecar `updated-at`) and `repository` (the one repository to check it
against). A spec to skip has `spec`, `skip` and, when known, `vault`; the skip is one of:
- `unsafe-id`: the spec, its vault or a slice parent has a name outside `[A-Za-z0-9][A-Za-z0-9._-]*`;
  the name never reaches a lore argv;
- `spec-unreadable`: lore could not show the spec or its follow-ups are malformed; with `--spec`, also lore failing
  to say whether the spec exists;
- `slice-parent-unreadable`: the search for the spec's slice parents failed or could not be read, or lore could
  not show one of them;
- `nothing-to-check`: every open entry already carries a verdict;
- `no-open-entries`: only with `--spec`: the spec is ready and has no open entry;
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

`apply` writes one spec's verdicts through found_work's public `apply_moves`, in process, as one `check`
move pinned to the revision `found_work.py check-files` read. DIR is the spec's directory inside the sweep
directory and its name is a number n written with ASCII digits only: it holds `read.json` (written by `check-files`)
and `rows.json` (the
output of `found_work.py verdicts`, saved as it was printed: one JSON row per line). It refuses with exit 1 and
`reason-code: malformed-input` (nothing read from lore, nothing written) when DIR or a file in it is a
symlink or is not a regular file, when either file is unreadable, when `read.json` names another spec than
`--spec`, or when a row or the revision is malformed; `--vault`, `--parent`, `--spec` and `--session-id`
that are not plain names are refused `unsafe-id`. When the spec has moved since it was read (`stale-base`,
whether refused before the capture or at write time, or an entry of it refused `entry-already-checked` or
`entry-not-open`) it is re-read once, only the rows whose entries are still
open with no verdict and whose merge targets are still open are kept, and the write is tried once more against
the new revision; if that is refused too, or the re-read fails, nothing is written and the spec is left
unchecked. Exit codes are found_work's: 0 done, 1 refused, 2 the decision lines could not be captured or a
lookup failed, 3 the write failed. When the write landed and only the result lines could not be captured, the exit
is 2 and the status is `written`; when it landed and only the read back that confirms it failed (`readback-failed`),
the exit is 3, the status is `written` and the block says the write was not confirmed. Its output is one block:

    spec/<id>
    Checker drops and merges:        (non-held drops and merges, with the checker run id)
    Awaiting your answer:            (held or security entries the checker gave a drop or merge verdict)
    Unchecked:                       (entries the checker gave no usable verdict, or an unsafe merge)
    status: written | nothing-written | left-unchecked <reason-code>

Reasons are those found_work cleaned of control and invisible characters and scrubbed; a security entry shows
only the location-only text. `--dry-run` prints the block from the rows (status `nothing-written`) without
calling `check`. When the result file cannot be saved after the write, the block is still printed with a line saying
so before its status line, and the exit is 2 unless found_work's was higher. The result is also written to
`DIR/../result-<n>.json`
with the keys spec, vault, status, reason_code, sent (rows), unchecked (rows that ended unchecked; every sent row when
the spec ended left-unchecked, since nothing of it landed), run_ids (none for a dry run, which wrote nothing to
restore) and block.

`summary` matches results to the listing by vault and spec together. It reads every `result-<n>.json` of SWEEPDIR
and, when present, `listing.jsonl` (the output of `list`),
and prints a `Warning:` line first when more than half the items sent came back unchecked, then each block,
then every skipped or left-unchecked spec with its reason and next step, every spec of the listing to check that
has no result file (its check or apply did not finish), then every checker run id. An
unreadable result or listing is exit 2 with `reason-code: malformed-input`.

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
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import NoReturn

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import followups  # noqa: E402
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
        "malformed-input",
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
    try:
        done = _lore(runner, ["record", "show", record, "--vault", vault, "--json"])
    except Fail:
        raise _Skip("slice-parent-unreadable") from None
    try:
        doc = json.loads(done.stdout) if done.returncode == 0 else None
    except ValueError:
        doc = None
    sidecar = doc.get("sidecar") if isinstance(doc, dict) else None
    if not isinstance(sidecar, dict):
        raise _Skip("slice-parent-unreadable")
    return sidecar


def _newest_slice_parent(runner, vault: str, vault_path: str, spec: str) -> str | None:
    try:
        hits = _search(runner, f"kind:task related-spec:{spec} has:label.craft.slice-parent")
    except Fail:
        raise _Skip("slice-parent-unreadable") from None
    prefix = f"{vault_path}/task/"
    names = []
    for hit in hits:
        hit_vault = hit.get("vault") if isinstance(hit, dict) else None
        hit_id = hit.get("id") if isinstance(hit, dict) else None
        if not isinstance(hit_vault, str) or hit_vault.rstrip("/") != vault_path:
            continue
        if not isinstance(hit_id, str) or not hit_id.startswith(prefix):
            raise _Skip("slice-parent-unreadable")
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
            raise _Skip("slice-parent-unreadable")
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
        done = _lore(runner, ["record", "show", f"spec/{name}", "--vault", vault, "--json"])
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
        if line is None and only is not None:
            line = {"spec": f"spec/{name}", "vault": vault, "skip": "no-open-entries"}
        if line is not None:
            lines.append(line)
    if only is not None and not seen_only:
        try:
            why = _why_not_listed(runner, only, vaults)
        except Fail as failure:
            if failure.code not in _LORE_FAILURES:
                raise
            why = "spec-unreadable"
        lines.append({"spec": f"spec/{only}", "skip": why})
    return lines


_RUN_RE = re.compile(r"chk-[0-9a-f]{8}")
_UNSAFE_MERGE_RE = re.compile(r"record: \S+#(F[1-9][0-9]*) \| check: unchecked bad-merge-target \(([a-z ]+)\)")
_REASON_CODE_RE = re.compile(r"reason-code: ([a-z0-9-]+)\s*$", re.MULTILINE)
_RESULT_NAME_RE = re.compile(r"result-([0-9]+)\.json")
_UNCONFIRMED = "readback-failed"
_CHANGED_SINCE_READ = frozenset({"stale-base", "entry-already-checked", "entry-not-open"})
_STATUSES = frozenset({"written", "nothing-written", "left-unchecked"})
_NEXT_STEPS = {
    "unsafe-id": "rename the record so its id uses only letters, digits, '.', '_' and '-'",
    "spec-unreadable": "run the sweep again; if it persists, read the spec with lore to see what is wrong with it",
    "slice-parent-unreadable": (
        "run the sweep again; if it persists, check that lore can search and show the spec's slice parent tasks"
    ),
    "nothing-to-check": "nothing to do: every open entry already carries a verdict",
    "no-open-entries": "nothing to do: the spec has no open follow-up entry",
    "read-only-vault": "check it from a workspace whose vault you can write",
    "no-repository": "run the sweep from the workspace that holds its repository",
    "several-repositories": "run the sweep from a workspace holding only one of those repositories",
    "no-slice-parent": "run /craft:slice on the spec so it has a slice parent, then sweep again",
    "not-ready": "the spec is not ready; the sweep only checks ready specs",
    "not-found": "no such spec in any configured vault; check the id",
}
_LEFT_UNCHECKED_STEPS = {
    "stale-base": "the spec changed while it was being checked: run the sweep again on it",
    "capture-failed": "the decision lines could not be logged and nothing was written: run the sweep again on it",
}
_NO_RESULT_STEP = (
    "its check did not finish or its result could not be saved: read its follow-ups to see whether verdicts were "
    "written, then run the sweep again on it"
)
_LEFT_UNCHECKED_DEFAULT = "nothing was confirmed written: read the spec back, then run the sweep again on it"


def _refuse(message: str, code: str = "malformed-input") -> NoReturn:
    raise found_work.Refusal(message, code)


def _plain(value: str, pattern: str, what: str) -> None:
    if not re.fullmatch(pattern, value):
        _refuse(f"{what} must be a plain name", "unsafe-id")


def _regular(path: Path, what: str) -> None:
    if path.is_symlink() or not path.is_file():
        _refuse(f"{what} must be an existing regular file, not a symlink")


def _read_inputs(args) -> tuple[int, list[dict], str]:
    """(n, the rows, the revision) from DIR, after every shape and symlink check."""
    _plain(args.vault, _SAFE_RE.pattern, "--vault")
    _plain(args.spec, _SPEC_ARG_RE.pattern, "--spec")
    _plain(args.parent, r"task/" + _SAFE_RE.pattern, "--parent")
    if args.session_id is not None:
        _plain(args.session_id, _SAFE_RE.pattern, "--session-id")
    directory = Path(args.dir)
    if directory.is_symlink() or not directory.is_dir():
        _refuse("--dir must be an existing directory, not a symlink")
    if not re.fullmatch(r"[0-9]+", directory.name):
        _refuse("--dir must be named by the number of the spec in the sweep")
    _regular(directory / "read.json", "read.json")
    _regular(directory / "rows.json", "rows.json")
    try:
        read = json.loads((directory / "read.json").read_text(encoding="utf-8"))
        rows = [json.loads(line) for line in (directory / "rows.json").read_text(encoding="utf-8").splitlines()
                if line.strip()]
    except (OSError, ValueError):
        _refuse("read.json or rows.json is not readable JSON")
    if not isinstance(read, dict) or read.get("spec") != args.spec:
        _refuse("read.json does not name the spec being applied")
    revision = read.get("revision")
    if not (isinstance(revision, str) and found_work._REVISION_RE.fullmatch(revision)):
        _refuse("read.json must carry the 64-character revision check-files read")
    return int(directory.name), rows, revision


def _failure_code(code: int, text: str) -> str:
    if text.startswith("capture-failed"):
        return "capture-failed"
    return next((c for c in reversed(_REASON_CODE_RE.findall(text)) if c != "none"), "write-failed")


def _attempt(spec, moves, revision, runner, session_id, vault) -> tuple[int, str | None, str]:
    """(exit code, failure reason-code or None, result text) of one pinned write."""
    try:
        code, text = found_work.apply_moves(
            spec, moves, runner, session_id, vault=vault, phase=found_work.PHASE_OF["slice"], base_revision=revision
        )
    except found_work.Refusal as refusal:
        lookup = refusal.reason_code in found_work.LOOKUP_CODES
        return (found_work.EXIT_LOOKUP_FAILED if lookup else found_work.EXIT_REFUSED), refusal.reason_code, ""
    if code == found_work.EXIT_CAPTURE_FAILED and not text.startswith("capture-failed"):
        failed = [c for c in _REASON_CODE_RE.findall(text) if c != "none"]
        return code, (failed[-1] if failed else None), text
    return code, (_failure_code(code, text) if code else None), text


def _reread(runner, spec: str, vault: str) -> tuple[str, dict[str, followups.Entry]] | None:
    try:
        done = runner(["record", "show", spec, "--json", f"--vault={vault}"])
        doc = json.loads(done.stdout) if done.returncode == 0 else None
        if (
            not isinstance(doc, dict)
            or not isinstance(doc.get("revision"), str)
            or not isinstance(doc.get("body"), str)
        ):
            return None
        return doc["revision"], {e.id: e for e in followups.parse_followups(doc["body"])}
    except (OSError, ValueError, subprocess.TimeoutExpired, followups.FollowupsError, followups.DuplicateHeadingError):
        return None


def _still_valid(moves, entries: dict[str, followups.Entry]) -> list:
    def open_unchecked(entry_id):
        e = entries.get(entry_id)
        return e is not None and e.status_kind == "open" and not e.verdicts

    def open_entry(entry_id):
        e = entries.get(entry_id)
        return e is not None and e.status_kind == "open"

    return [
        m for m in moves
        if open_unchecked(m.entry_id) and (m.row.kind != "merge" or open_entry(m.row.merge_into))
    ]


def _final_rows(moves, text: str) -> list[dict]:
    """One dict per row as it ended: an unchecked row the checker script or the check turned from an unsafe merge
    carries its shape."""
    unsafe = dict(_UNSAFE_MERGE_RE.findall(text))
    rows = []
    for m in moves:
        r = m.row
        info = {"id": m.entry_id, "kind": r.kind, "reason": r.reason, "merge_into": r.merge_into, "run": r.run,
                "held": r.held or r.security, "security": r.security, "code": r.code}
        if r.kind == "unchecked" and r.shape:
            info["code"] = f"{r.code} ({r.shape})"
        if m.entry_id in unsafe:
            info.update(kind="unchecked", code=f"bad-merge-target ({unsafe[m.entry_id]})")
        rows.append(info)
    return rows


def _block(spec: str, rows: list[dict], status: str, code: str | None, dry_run: bool) -> str:
    lines = [spec]
    if dry_run:
        lines.append("Dry run: the spec was not changed; the checker run was still logged to the session.")
    if status == "left-unchecked":
        lines.append(
            "Left unchecked: it changed while it was being checked, so nothing was written."
            if code == "stale-base" else f"Left unchecked: the write did not go through ({code})."
        )
    else:
        if code == _UNCONFIRMED:
            lines.append(
                "Written, but reading the spec back did not confirm it (readback-failed): "
                "read the spec to see what landed."
            )
        drops = [r for r in rows if r["kind"] in ("drop", "merge") and not r["held"]]
        awaiting = [r for r in rows if r["kind"] in ("drop", "merge") and r["held"]]
        unchecked = [r for r in rows if r["kind"] == "unchecked"]
        if drops:
            lines.append("Checker drops and merges:")
            for r in drops:
                what = f"merged into {r['merge_into']}" if r["kind"] == "merge" else "dropped"
                lines.append(f"  {r['id']} {what} (checker {r['run']}): {r['reason']}")
        if awaiting:
            lines.append("Awaiting your answer:")
            for r in awaiting:
                lines.append(f"  {r['id']} {r['kind']} (checker {r['run']}): {r['reason']}")
        if unchecked:
            lines.append("Unchecked:")
            lines += [f"  {r['id']}: {r['code']}" for r in unchecked]
    lines.append(f"status: {status}" + (f" {code}" if status == "left-unchecked" else ""))
    return "\n".join(lines)


def _write_result(directory: Path, n: int, record: dict) -> None:
    target = directory.parent / f"result-{n}.json"
    if target.is_symlink():
        _refuse("the result file must not be a symlink")
    fd, tmp = tempfile.mkstemp(dir=directory.parent, prefix=".result.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(record))
        os.replace(tmp, target)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _save_result(directory: Path, n: int, record: dict, code: int) -> tuple[int, str]:
    """(exit code, the block to print): the block as saved, or with a line before its status line saying the result
    file was not saved, which makes the exit 2 so the written spec is not read as a clean run."""
    try:
        _write_result(directory, n, record)
    except (OSError, found_work.Refusal):
        *rest, status = record["block"].split("\n")
        note = "The result file was not saved: the summary will not show this block; the spec itself is as above."
        return code or found_work.EXIT_CAPTURE_FAILED, "\n".join([*rest, note, status])
    return code, record["block"]


def _result(spec: str, vault: str, status: str, reason: str | None, sent: int, final: list[dict], block: str) -> dict:
    return {
        "spec": spec, "vault": vault, "status": status, "reason_code": reason, "sent": sent,
        "unchecked": sent if status == "left-unchecked" else sum(1 for r in final if r["kind"] == "unchecked"),
        "run_ids": sorted({r["run"] for r in final if r["run"]}), "block": block,
    }


def apply_command(args, runner) -> tuple[int, str]:
    """(exit code, the block to print); refusals raise found_work.Refusal."""
    n, rows, revision = _read_inputs(args)
    _, moves, _ = found_work.build_moves(json.dumps(
        {"transition": "check", "parent": args.parent, "spec": args.spec, "verdicts": rows, "revision": revision}
    ))
    sent = len(moves)
    if args.dry_run:
        final = _final_rows(moves, "")
        block = _block(args.spec, final, "nothing-written", None, True)
        record = {**_result(args.spec, args.vault, "nothing-written", None, sent, final, block), "run_ids": []}
        return _save_result(Path(args.dir), n, record, 0)
    code, reason, text = _attempt(args.spec, moves, revision, runner, args.session_id, args.vault)
    kept = moves
    if reason in _CHANGED_SINCE_READ:
        read = _reread(runner, args.spec, args.vault)
        kept = _still_valid(moves, read[1]) if read else None
        if read is None:
            code, reason = found_work.EXIT_REFUSED, "stale-base"
        elif not kept:
            code, reason, text = 0, None, ""
        else:
            code, reason, text = _attempt(args.spec, kept, read[0], runner, args.session_id, args.vault)
    final = _final_rows(moves if kept is None else kept, text)
    if reason and reason != _UNCONFIRMED:
        status = "left-unchecked"
    else:
        status = "written" if any(r["kind"] != "unchecked" for r in final) else "nothing-written"
    block = _block(args.spec, final, status, reason, False)
    return _save_result(Path(args.dir), n, _result(args.spec, args.vault, status, reason, sent, final, block), code)


def _read_results(sweep_dir: Path) -> tuple[list[dict], list[dict], list[tuple[str, str]]]:
    if not sweep_dir.is_dir():
        raise Fail("malformed-input")
    results = []
    def result_number(p):
        m = _RESULT_NAME_RE.fullmatch(p.name)
        return int(m.group(1)) if m else -1

    for path in sorted(sweep_dir.glob("result-*.json"), key=result_number):
        if not _RESULT_NAME_RE.fullmatch(path.name):
            continue
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise Fail("malformed-input") from None
        ok = (
            isinstance(doc, dict) and isinstance(doc.get("spec"), str) and isinstance(doc.get("vault"), str)
            and doc.get("status") in _STATUSES
            and _is_count(doc.get("sent")) and _is_count(doc.get("unchecked")) and isinstance(doc.get("block"), str)
            and isinstance(doc.get("run_ids"), list)
            and all(isinstance(r, str) and _RUN_RE.fullmatch(r) for r in doc["run_ids"])
            and isinstance(doc.get("reason_code"), (str, type(None)))
        )
        if not ok:
            raise Fail("malformed-input")
        results.append(doc)
    skips = []
    to_check = []
    listing = sweep_dir / "listing.jsonl"
    if listing.exists():
        try:
            for line in listing.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    doc = json.loads(line)
                    if not isinstance(doc, dict) or not isinstance(doc.get("spec"), str):
                        raise ValueError
                    if "skip" in doc:
                        skips.append(doc)
                    elif isinstance(doc.get("vault"), str):
                        to_check.append((doc["vault"], doc["spec"]))
                    else:
                        raise ValueError
        except (OSError, ValueError):
            raise Fail("malformed-input") from None
    return results, skips, to_check


def summary_command(args) -> str:
    results, skips, to_check = _read_results(Path(args.dir))
    sent = sum(r["sent"] for r in results)
    unchecked = sum(r["unchecked"] for r in results)
    lines: list[str] = []
    if sent and unchecked * 2 > sent:
        lines += [f"Warning: {unchecked} of {sent} items sent to the checker came back unchecked.", ""]
    for r in results:
        lines += [r["block"], ""]
    not_done = []
    for s in skips:
        reason = s["skip"] if isinstance(s["skip"], str) else "unknown"
        step = _NEXT_STEPS.get(reason, "see the listing for why")
        if reason == "several-repositories" and isinstance(s.get("repositories"), list):
            step += ": " + ", ".join(sanitize_text(str(p), 200) for p in s["repositories"])
        not_done.append(f"{sanitize_text(s['spec'], 100)}: skipped ({sanitize_text(reason, 50)}): {step}")
    for r in results:
        if r["status"] == "left-unchecked":
            code = r["reason_code"] or "unknown"
            step = _LEFT_UNCHECKED_STEPS.get(code, _LEFT_UNCHECKED_DEFAULT)
            not_done.append(f"{sanitize_text(r['spec'], 100)}: left unchecked ({sanitize_text(code, 50)}): {step}")
    written = {(r["vault"], r["spec"]) for r in results}
    for vault, spec in to_check:
        if (vault, spec) not in written:
            not_done.append(
                f"{sanitize_text(spec, 100)} in {sanitize_text(vault, 100)}: "
                f"no result was written for it ({_NO_RESULT_STEP})"
            )
    if not_done:
        lines += ["Not checked:", *not_done, ""]
    runs = sorted({run for r in results for run in r["run_ids"]})
    if runs:
        lines += ["Checker runs (restore one run at a time): " + ", ".join(runs)]
    return "\n".join(lines).rstrip("\n")


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="followup_sweep.py")
    commands = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)
    listing = commands.add_parser("list")
    listing.add_argument("--root", required=True)
    listing.add_argument("--spec")
    applying = commands.add_parser("apply")
    for flag in ("--spec", "--vault", "--parent", "--dir"):
        applying.add_argument(flag, required=True)
    applying.add_argument("--session-id")
    applying.add_argument("--dry-run", action="store_true")
    summarizing = commands.add_parser("summary")
    summarizing.add_argument("--dir", required=True)
    return parser


def _check_arguments(args) -> None:
    if args.command == "list" and args.spec is not None and not _SPEC_ARG_RE.fullmatch(args.spec):
        raise Fail("invalid-arguments")


def main(argv=None, runner=None) -> int:
    runner = runner or found_work.lore_runner
    try:
        args = _parser().parse_args(argv)
        _check_arguments(args)
        if args.command == "apply":
            code, text = apply_command(args, runner)
            print(text)
            return code
        if args.command == "summary":
            text = summary_command(args)
            print(text)
            return 0
        lines = list_command(args, runner)
    except found_work.Refusal as refusal:
        print(f"reason: {refusal}", file=sys.stderr)
        print(f"reason-code: {refusal.reason_code}", file=sys.stderr)
        lookup = refusal.reason_code in found_work.LOOKUP_CODES
        return found_work.EXIT_LOOKUP_FAILED if lookup else found_work.EXIT_REFUSED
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
