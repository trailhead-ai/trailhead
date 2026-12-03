#!/usr/bin/env python3
"""Check-list gather: every waiting entry on every ready spec in every
configured lore vault, as the text view `/craft:checks` repeats. Read-only.

Usage:
    checklist_gather.py [--json] [--spec <name>]

`--spec <name>` narrows the gather to one spec (below); `--json` prints the same
gather as one JSON document (below); with no flag the text view is printed. `--help` / `-h` prints usage and exits 0.

Specs are found with `lore search --json 'kind:spec status:ready'`, paged with
`--limit`/`--offset` until `total` hits are read, and each is read with
`lore record show --json --vault <vault> spec/<name>`. The shown sidecar's
status decides readiness, not the search hit's. A spec's `## Waiting` section
is read by `waiting.parse_waiting`; an entry is listed when its latest history
line is `waiting`. A criterion's own words come from
`covers_gate.parse_criteria_with_text`; an `ACn` the spec does not declare is
shown as `(criterion text not found)`.

Stdout on exit 0 is the text view fixed by
docs/design/the-check-list-shows-gaps-first-and-lets-the-operator-classify-a-check.md: a count
line split by class (`Nothing is waiting on you.` alone when every spec was read and nothing
waits), one `Could not read:` line per vault, spec or search problem, then the groups with entries,
in order: one `Gap:` header per gap task linked from a waiting stopgap check (most checks first,
ties by link; its `means:` line, and a `state:` line when the gap is not live), with its stopgap
checks under it; `Human-only checks` (each with a `needs:` line); `Unclassified checks — each
needs a class`; `Set-aside criteria`. Entries are numbered once across the groups; within a group
they run by vault, spec, then the `set` date (the latest `waiting` line), oldest first. A check's
class is resolved by `check_class.class_of`. Each distinct gap link is read once, through the
runner, with `gap_task.status`, whose result carries the state and the means; a read that fails is
`could not check`, never `missing`. Exit 0 whenever the gather completed, even with
unreadable entries. An unreadable item is named with a reason from REASONS,
never lore's own output, and is never dropped:
- `unparseable`: the waiting section is malformed, or the spec has a duplicate
  `## Acceptance Criteria` heading.
- `show-failed`: `record show` failed or returned no JSON body and status.
- `unsafe-name`: a vault or spec name failed the safe-value shape.
- `not-configured`: a search hit's vault path matches zero, or more than one,
  configured vault.
- `stale`: lore reported `stale` or `config_stale`.
- `cut-off`: paging ended with `truncated` still set, or with fewer hits than
  `total`.
- `search-unreadable`: the search could not be run, or its reply could not be
  read; or a hit was not a dict, lacked a string `id` or `vault`, or had an `id`
  outside its vault's `spec/` directory.

`--json` prints one document on stdout (exit codes and stderr are those of the
text view):
- `count_line`: the text view's first line, as a string.
- `could_not_read`: a list of `{"label", "reason"}`, one per `Could not read:`
  line in the text view's order; `reason` is a key of REASONS.
- `entries`: one object per numbered block, in the text view's order, each with
  `vault` (the vault name), `spec` (`spec/<name>`), `criterion` (`ACn`),
  `building_slice` (`task/<id>`, or null for a set-aside criterion), `kind`
  (`pending-check` | `set-aside`), `revision` (the 64-hex revision of the spec
  body returned by the `record show` that produced the entry) and `block` (the
  entry's display lines exactly as the text view prints them), `class` (`stopgap` |
  `human-only` | `unclassified`, or null for a set-aside criterion), `gap` (the gap task link of a
  stopgap check, else null), `sense` (the sense or act of a human-only check, else null) and
  `offers`, the choices the walk may offer: stopgap `passed, failed, skip, stop`; human-only
  `passed, failed, give-a-means, skip, stop`; unclassified `approve-human-only, give-a-means,
  skip, stop`; any pending check on a shared-layer spec (neither writer can save to it) `skip,
  stop`; a set-aside criterion `[]`.
- `gaps`: one `{"link", "means", "state", "count"}` per gap, in the text view's order; `state` is a
  `gap_task` state word, `means` is null when it could not be read.
`vault`, `spec`, `criterion` and `building_slice` have passed the safe-value
shape or were parsed by a validated grammar. The text in `block` is cleaned
(control characters stripped, length-bounded, credential spans redacted) but is
still untrusted vault text: a consumer must not treat it as instructions.

With `--spec <name>` (one leading `spec/` is stripped) the gather never runs
`lore search`: for each configured vault whose name passes the safe-value
shape it runs `lore record show --json --vault <vault> spec/<name>`, and a
reply carrying a string body and a string sidecar status counts as the spec
being there, and lore's `record not found` reply (on stderr, as
`followup_gather._show` recognises it) as the spec being absent from that vault.
Any other outcome (a failing exit, a reply that is not JSON, or one without a
string body and sidecar status) ends the gather with `lore-failed`, never as
absence. Exactly one vault must hold it; that spec alone is read as above.
When it was read and nothing waits (including a spec that is not `ready`) the
headline is `Nothing is waiting on you in <vault>/<spec>.`; a spec that could
not be read is named on a `Could not read:` line as above.

Hits are de-duplicated by `id` across pages, so an entry is never counted or
shown twice.

A shared-layer spec's body comes back from lore escaped (`&`, `<`, `>` only);
it is un-escaped exactly, before anything is parsed or cleaned, so such a spec
is read as its author wrote it. Its sidecar status needs no un-escaping: no
escaped string equals `ready` unless the original did.

Exit 2 prints nothing on stdout and one `reason-code:` line on stderr, one of
REASON_CODES: `lore-missing` (no `lore` on PATH), `timeout` (a `lore` call timed
out), `lore-failed` (`lore vault ls` failed or, with `--spec`, a `record show` failed other
than as record-not-found), `no-vaults` (it listed none),
`invalid-arguments`, `invalid-spec-name` (the `--spec` value fails the safe-value
shape; refused before any `lore` call), `spec-not-found` (no vault holds it),
`spec-ambiguous` (more than one does), `internal-error` (any unexpected exception).

Invariants and security posture:
- Every `lore` call is an argv list run without a shell, with a timeout and no
  stdin, through one injectable runner (`main(argv, runner)`).
- `lore`'s stdout and stderr are vault-derived and never printed.
- Every vault-sourced string is cleaned by `followup_gather.sanitize_text`
  (control and format characters stripped, length-bounded, credential spans
  redacted) before it reaches the output.
- A vault or spec name failing `followup_gather._shape_ok` never enters an argv.

Import coupling: this script imports `lore_runner`, `_call`, `_shape_ok` and
`sanitize_text` from `followup_gather.py`; a change to them changes this script.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import gap_task  # noqa: E402
from check_class import HUMAN_ONLY, STOPGAP, CheckClass, class_of  # noqa: E402
from criterion_gate import _TRAILER_RE  # noqa: E402
from covers_gate import DuplicateHeadingError, parse_criteria_with_text  # noqa: E402
from followup_gather import (  # noqa: E402
    GatherError,
    _call,
    _shape_ok,
    lore_runner,
    sanitize_text,
)
from waiting import WaitingParseError, parse_waiting  # noqa: E402

REASONS = {
    "unparseable": "its waiting section could not be parsed",
    "show-failed": "lore could not show it",
    "unsafe-name": "its name is not a safe value",
    "not-configured": "it is not a configured vault",
    "stale": "its index is stale, so some ready specs may be missing; run lore reindex",
    "cut-off": "its results were cut off, so some ready specs are missing",
    "search-unreadable": "it could not be run or read, so some ready specs may be missing",
}

REASON_CODES = frozenset(
    {
        "lore-missing",
        "timeout",
        "lore-failed",
        "no-vaults",
        "invalid-arguments",
        "invalid-spec-name",
        "spec-not-found",
        "spec-ambiguous",
        "internal-error",
    }
)

SEARCH_LABEL = "lore's search"
SEARCH_QUERY = "kind:spec status:ready"
PAGE_SIZE = 50
MAX_PAGES = 200
MAX_TEXT_CHARS = 1000
NOT_FOUND = "(criterion text not found)"

_RUNNER_REASONS = {
    "lore-missing": "lore-missing",
    "lore-timeout": "timeout",
    "lore-failed": "lore-failed",
}
_CRITERION_PREFIX_RE = re.compile(r"^-\s+\*\*AC\d+\.\*\*\s*")


class GatherFailed(Exception):
    """A failure that maps to a stable `reason-code:`; carries no vault text."""

    def __init__(self, reason: str):
        assert reason in REASON_CODES, reason
        super().__init__(reason)
        self.reason = reason


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):
        raise GatherFailed("invalid-arguments")


def _lore(runner, argv: list[str]) -> subprocess.CompletedProcess:
    try:
        return _call(runner, argv)
    except GatherError as err:
        raise GatherFailed(_RUNNER_REASONS[err.reason]) from None


def _clean(text: str) -> str:
    return sanitize_text(" ".join(text.split()), MAX_TEXT_CHARS)


def _unescape(text: str) -> str:
    return text.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")


def _vaults(runner) -> list[tuple[str, str | None]]:
    done = _lore(runner, ["vault", "ls"])
    if done.returncode != 0:
        raise GatherFailed("lore-failed")
    rows = [[c.strip() for c in line.split("\t")] for line in done.stdout.splitlines()]
    vaults = [(r[0], r[2].rstrip("/") if len(r) > 2 and r[2] else None) for r in rows if r[0]]
    if not vaults:
        raise GatherFailed("no-vaults")
    return vaults


def _json_object(done: subprocess.CompletedProcess) -> dict | None:
    if done.returncode != 0:
        return None
    try:
        doc = json.loads(done.stdout)
    except ValueError:
        return None
    return doc if isinstance(doc, dict) else None


def _search(runner, unreadable: set) -> list:
    """Every distinct ready-spec hit, paged until `total` is read; a gap adds `cut-off`,
    an unreadable reply `search-unreadable`."""
    hits: list = []
    seen: set[str] = set()
    read = 0
    total = None
    complete = False
    for _ in range(MAX_PAGES):
        argv = ["search", "--json", "--limit", str(PAGE_SIZE), "--offset", str(read),
                SEARCH_QUERY]
        page = _json_object(_lore(runner, argv))
        page_hits = page.get("hits") if page else None
        total = page.get("total") if page else None
        if not isinstance(page_hits, list) or not isinstance(total, int) or isinstance(total, bool):
            unreadable.add((SEARCH_LABEL, "search-unreadable"))
            return hits
        if page.get("stale") or page.get("config_stale"):
            unreadable.add((SEARCH_LABEL, "stale"))
        read += len(page_hits)
        for hit in page_hits:
            hit_id = hit.get("id") if isinstance(hit, dict) else None
            if isinstance(hit_id, str):
                if hit_id in seen:
                    continue
                seen.add(hit_id)
            hits.append(hit)
        if read >= total:
            complete = not page.get("truncated") and len(hits) >= total
            break
        if not page_hits:
            break
    if not complete:
        unreadable.add((SEARCH_LABEL, "cut-off"))
    return hits


def _criterion_texts(body: str) -> dict[str, str]:
    """Each criterion's own text, trailers and qualifiers included, by id."""
    try:
        found = parse_criteria_with_text(body)
    except DuplicateHeadingError:
        raise
    except ValueError:
        return {}
    texts: dict[str, str] = {}
    for identifier, text in found:
        if identifier is not None and identifier not in texts:
            texts[identifier] = text
    return texts


def flat_criterion_text(text: str | None) -> str:
    """A criterion's text on one line, trailers and qualifiers kept: the form `class_of` reads."""
    return " ".join((text or "").split())


def criterion_text_of(body: str, criterion: str) -> str:
    """The flattened text of `criterion` in the spec `body`, or "" when the spec has no such criterion."""
    try:
        return flat_criterion_text(_criterion_texts(body).get(criterion))
    except DuplicateHeadingError:
        return ""


def _words(text: str | None) -> str | None:
    """A criterion's words as the check list shows them: one line, without its id prefix or its
    `Verified by` trailer."""
    if text is None:
        return None
    return _CRITERION_PREFIX_RE.sub("", _TRAILER_RE.sub("", " ".join(text.split())), count=1).strip()


def _criteria(body: str) -> dict[str, str]:
    return {identifier: _words(text) for identifier, text in _criterion_texts(body).items()}


def _show_spec(runner, vault: str, name: str) -> dict | None:
    return _json_object(_lore(runner, ["record", "show", "--json", "--vault", vault, f"spec/{name}"]))


def _show_scoped(runner, vault: str, name: str) -> dict | None:
    """The shown record of `spec/<name>` in `vault`, or None when lore says the record is not there
    (`record not found` on stderr, as followup_gather recognises it). Any other failure, or a reply
    without a string body and a string sidecar status, is `lore-failed`."""
    done = _lore(runner, ["record", "show", "--json", "--vault", vault, f"spec/{name}"])
    if done.returncode != 0 and "record not found" in done.stderr:
        return None
    doc = _json_object(done)
    if not _is_found(doc):
        raise GatherFailed("lore-failed")
    return doc


def _is_found(doc: dict | None) -> bool:
    sidecar = doc.get("sidecar") if doc else None
    return (isinstance(doc.get("body") if doc else None, str)
            and isinstance(sidecar, dict) and isinstance(sidecar.get("status"), str))


def _process_spec(doc: dict | None, vault: str, name: str, unreadable: set, rows: list) -> None:
    label = _clean(f"{vault}/{name}")
    if not _is_found(doc):
        unreadable.add((label, "show-failed"))
        return
    body = doc["body"]
    status = doc["sidecar"]["status"]
    revision = doc.get("revision")
    shared = doc.get("layer") == "shared"
    if shared:
        body = _unescape(body)
    if status != "ready":
        return
    try:
        waiting = [e for e in parse_waiting(body) if e.status == "waiting"]
        texts = _criterion_texts(body) if waiting else {}
    except (WaitingParseError, DuplicateHeadingError):
        unreadable.add((label, "unparseable"))
        return
    for entry in waiting:
        text = texts.get(entry.criterion_id)
        rows.append(Row(vault, name, entry, _words(text), revision, shared, flat_criterion_text(text)))


class Row(NamedTuple):
    vault: str
    spec: str
    entry: object
    words: str | None
    revision: str | None
    shared: bool
    criterion_text: str = ""  # the criterion's text on one line, trailers and qualifiers kept


def gather(runner) -> tuple[list, set]:
    """(entries as Row(vault, spec, WaitingEntry, criterion words or None, spec revision, whether
    the spec is in the shared layer), unreadable as (label, reason key))."""
    unreadable: set[tuple[str, str]] = set()
    rows: list = []
    vaults = _vaults(runner)
    by_path: dict[str, list[str]] = {}
    for name, path in vaults:
        if not _shape_ok(name):
            unreadable.add((_clean(f"vault {name}"), "unsafe-name"))
        if path:
            by_path.setdefault(path, []).append(name)
    for hit in _search(runner, unreadable):
        hit_id = hit.get("id") if isinstance(hit, dict) else None
        hit_path = hit.get("vault") if isinstance(hit, dict) else None
        if not isinstance(hit_id, str) or not isinstance(hit_path, str):
            unreadable.add((SEARCH_LABEL, "search-unreadable"))
            continue
        hit_path = hit_path.rstrip("/")
        owners = by_path.get(hit_path, [])
        if len(owners) == 1 and not _shape_ok(owners[0]):
            continue
        if len(owners) != 1:
            unreadable.add((_clean(f"vault {hit_path.rsplit('/', 1)[-1]}"), "not-configured"))
            continue
        prefix = f"{hit_path}/spec/"
        name = hit_id[len(prefix):] if hit_id.startswith(prefix) else None
        if name is None:
            unreadable.add((SEARCH_LABEL, "search-unreadable"))
            continue
        if not _shape_ok(name):
            unreadable.add((_clean(f"{owners[0]}/{name}"), "unsafe-name"))
            continue
        _process_spec(_show_spec(runner, owners[0], name), owners[0], name, unreadable, rows)
    return rows, unreadable


def gather_spec(runner, name: str) -> tuple[list, set, str]:
    """Like `gather`, for the one spec `name` (bare, or with a leading `spec/`), found in
    exactly one vault, without a search; the third item is its cleaned `vault/spec` label."""
    name = name.removeprefix("spec/")
    if not _shape_ok(name):
        raise GatherFailed("invalid-spec-name")
    found = []
    for vault, _ in _vaults(runner):
        if not _shape_ok(vault):
            continue
        doc = _show_scoped(runner, vault, name)
        if doc is not None:
            found.append((vault, doc))
    if not found:
        raise GatherFailed("spec-not-found")
    if len(found) > 1:
        raise GatherFailed("spec-ambiguous")
    vault, doc = found[0]
    unreadable: set[tuple[str, str]] = set()
    rows: list = []
    _process_spec(doc, vault, name, unreadable, rows)
    return rows, unreadable, _clean(f"{vault}/{name}")


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


class Gap(NamedTuple):
    link: str
    means: str | None
    state: str
    rows: list


class View(NamedTuple):
    """The rows arranged for display: gaps (most checks first), then human-only, unclassified and
    set-aside rows, each as (Row, CheckClass or None)."""

    gaps: list
    human_only: list
    unclassified: list
    set_aside: list


_LINK_RE = re.compile(r"([^/]+)/task/([^/]+)")
GAP_STATE_LINES = {
    gap_task.DONE: "done — the means now exists",
    gap_task.DROPPED: "dropped — the means will not come",
    gap_task.MISSING: "missing — no such task",
    gap_task.NOT_A_GAP_TASK: "not a gap task",
    gap_task.COULD_NOT_CHECK: "could not check — lore could not read this gap task; try again later",
}
MEANS_UNREADABLE = "could not be read"
MEANS_UNKNOWN = "not known"


def _read_gap(runner, link: str) -> tuple[str, str | None]:
    """(state word, the gap's means or None) from one `gap_task.status` read of `link`."""
    m = _LINK_RE.fullmatch(link)
    if m is None:
        return gap_task.COULD_NOT_CHECK, None
    result = gap_task.status(m.group(1), m.group(2), runner)
    return result.state, result.means


def _arrange(rows: list, runner) -> View:
    """Group `rows` by class and read each distinct gap link once through `runner`."""
    rows = sorted(rows, key=_sort_key)
    by_link: dict[str, list] = {}
    human, unclassified, aside = [], [], []
    for row in rows:
        if row.entry.kind != "pending check":
            aside.append((row, None))
            continue
        cls = class_of(row.entry, row.criterion_text)
        if cls.kind == STOPGAP:
            by_link.setdefault(cls.detail, []).append((row, cls))
        elif cls.kind == HUMAN_ONLY:
            human.append((row, cls))
        else:
            unclassified.append((row, cls))
    gaps = []
    for link in sorted(by_link, key=lambda k: (-len(by_link[k]), k)):
        state, means = _read_gap(runner, link)
        gaps.append(Gap(link, means, state, by_link[link]))
    return View(gaps, human, unclassified, aside)


def _count_line(view: View) -> str:
    stopgap = sum(len(g.rows) for g in view.gaps)
    parts = []
    if view.gaps:
        parts.append(f"{_plural(len(view.gaps), 'gap', 'gaps')} covering "
                     f"{_plural(stopgap, 'stopgap check', 'stopgap checks')}")
    if view.human_only:
        parts.append(_plural(len(view.human_only), "human-only check", "human-only checks"))
    if view.unclassified:
        parts.append(f"{len(view.unclassified)} unclassified")
    if view.set_aside:
        parts.append(_plural(len(view.set_aside), "set-aside criterion", "set-aside criteria"))
    joined = parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"
    rows = [row for g in view.gaps for row, _ in g.rows] + [r for r, _ in view.human_only + view.unclassified + view.set_aside]
    specs = len({(r.vault, r.spec) for r in rows})
    where = "in 1 spec" if specs == 1 else f"across {specs} specs"
    return f"{joined}, {where}."


def _block(index: int, total: int, row: Row, cls: CheckClass | None) -> list[str]:
    entry = row.entry
    head = _clean(row.words) if row.words is not None else NOT_FOUND
    lines = [f"[{index}/{total}] {head} ({entry.criterion_id})",
             f"  spec: {_clean(f'{row.vault}/{row.spec}')}"]
    if entry.kind == "pending check":
        lines.append(f"  built by: task/{_clean(entry.building_slice)}")
    lines.append(f"  set: {entry.set_date}")
    if entry.kind == "pending check":
        lines += [f"  check: {_clean(entry.check)}", f"  how: {_clean(entry.how)}",
                  f"  changed existing behaviour: {'yes' if entry.changed_behaviour else 'no'}"]
        if cls is not None and cls.kind == HUMAN_ONLY:
            lines.append(f"  needs: {_clean(cls.detail)}")
    else:
        lines.append(f"  waits on: {_clean(entry.waits_on)}")
    return lines


def _sort_key(row):
    return (row.vault, row.spec, row.entry.set_date, int(row.entry.criterion_id[2:]))


def _headline(view: View, unreadable: set, scope: str | None = None) -> str:
    if not (view.gaps or view.human_only or view.unclassified or view.set_aside):
        if not unreadable:
            return f"Nothing is waiting on you in {scope}." if scope else "Nothing is waiting on you."
        return "Nothing waiting in the specs that could be read."
    return _count_line(view)


def _offers(row: Row, cls: CheckClass | None) -> list[str]:
    if cls is None or row.shared:
        return [] if cls is None else ["skip", "stop"]
    if cls.kind == STOPGAP:
        return ["passed", "failed", "skip", "stop"]
    if cls.kind == HUMAN_ONLY:
        return ["passed", "failed", "give-a-means", "skip", "stop"]
    return ["approve-human-only", "give-a-means", "skip", "stop"]


def _sections(view: View) -> list[tuple[list[str], list]]:
    """(header lines, [(Row, CheckClass or None)]) in display order; a group with no entries is
    left out."""
    sections = []
    for gap in view.gaps:
        head = [f"Gap: {_clean(gap.link)} — {_plural(len(gap.rows), 'check', 'checks')}",
                f"  means: {_clean(gap.means) if gap.means is not None else _means_fallback(gap.state)}"]
        if gap.state != gap_task.LIVE:
            head.append(f"  state: {GAP_STATE_LINES[gap.state]}")
        sections.append((head, gap.rows))
    if view.human_only:
        sections.append((["Human-only checks"], view.human_only))
    if view.unclassified:
        sections.append((["Unclassified checks — each needs a class"], view.unclassified))
    if view.set_aside:
        sections.append((["Set-aside criteria"], view.set_aside))
    return sections


def _means_fallback(state: str) -> str:
    return MEANS_UNREADABLE if state == gap_task.COULD_NOT_CHECK else MEANS_UNKNOWN


def render(rows: list, unreadable: set, scope: str | None = None, runner=None) -> str:
    view = _arrange(rows, runner)
    lines = [_headline(view, unreadable, scope)]
    lines += [f"Could not read: {label} — {REASONS[key]}" for label, key in sorted(unreadable)]
    sections = _sections(view)
    total = sum(len(items) for _, items in sections)
    index = 0
    for head, items in sections:
        lines.append("")
        lines += head
        for row, cls in items:
            index += 1
            lines.append("")
            lines += _block(index, total, row, cls)
    return "\n".join(lines) + "\n"


def render_json(rows: list, unreadable: set, scope: str | None = None, runner=None) -> str:
    view = _arrange(rows, runner)
    sections = _sections(view)
    total = sum(len(items) for _, items in sections)
    entries = []
    for row, cls in (item for _, items in sections for item in items):
        entry = row.entry
        entries.append({
            "vault": row.vault,
            "spec": f"spec/{row.spec}",
            "criterion": entry.criterion_id,
            "building_slice": f"task/{entry.building_slice}" if entry.kind == "pending check" else None,
            "kind": entry.kind.replace(" ", "-"),
            "revision": row.revision,
            "class": cls.kind if cls is not None else None,
            "gap": cls.detail if cls is not None and cls.kind == STOPGAP else None,
            "sense": _clean(cls.detail) if cls is not None and cls.kind == HUMAN_ONLY else None,
            "offers": _offers(row, cls),
            "block": _block(len(entries) + 1, total, row, cls),
        })
    doc = {
        "count_line": _headline(view, unreadable, scope),
        "could_not_read": [{"label": label, "reason": key} for label, key in sorted(unreadable)],
        "entries": entries,
        "gaps": [{"link": gap.link, "means": _clean(gap.means) if gap.means is not None else None,
                  "state": gap.state, "count": len(gap.rows)} for gap in view.gaps],
    }
    return json.dumps(doc, ensure_ascii=False, indent=2) + "\n"


def _refuse(reason: str) -> int:
    assert reason in REASON_CODES, reason
    print(f"reason-code: {reason}", file=sys.stderr)
    return 2


def main(argv: list[str] | None = None, runner=None) -> int:
    try:
        parser = _Parser(
            prog="checklist_gather.py",
            description="Print every waiting check across every configured lore vault.",
        )
        parser.add_argument("--json", action="store_true", dest="as_json",
                            help="print the gather as one JSON document")
        parser.add_argument("--spec", dest="spec", default=None,
                            help="narrow the gather to one spec, by name")
        try:
            args = parser.parse_args(argv)
            run = runner or lore_runner
            result = gather_spec(run, args.spec) if args.spec is not None else (*gather(run), None)
            text = (render_json if args.as_json else render)(*result, runner=run)
        except GatherFailed as err:
            return _refuse(err.reason)
        sys.stdout.write(text)
        return 0
    except Exception:
        return _refuse("internal-error")


if __name__ == "__main__":
    sys.exit(main())
