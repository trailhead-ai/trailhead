"""The docket report: every vault's list in vault order, the All view and the finished entries, as one JSON document.

Bare `docket` and `docket report` print it. Docket itself takes no lock, never syncs and writes no
docket file to produce it. It calls `lore vault ls` and `lore record show`, and what lore does inside those
calls (for instance its own journal recovery writes) is lore's behaviour, not docket's. Bare `docket` always runs
inside the sandbox; there, camp's all-hosts listing fails and where workspaces run is unknown, unless
`--workspace-state FILE` names a file holding Outpost's gateway reply (the session skill fetches it with
`outpost-gateway docket workspaces`): then `running_on` comes from it, the hosts it could not ask are reported
unanswered, and a file that cannot be used leaves Outpost itself among the hosts that did not answer.

Document:

    {"fetched_at": "<UTC time the default vault last fetched>" | null,
     "vaults": [{"name", "entries": [entry...], "live_count", "over_limit"[, "error"]}],   # effective vault order
     "all": [entry...],        # live entries interleaved: each vault's first, then each vault's second, ...
     "finished": [entry...],   # entries whose status is done, dropped, superseded or complete
     "hosts_unanswered": [{"reason": "timed out" | "unreachable" | "did not answer", "data": {"host"}}]}

    entry = {"ref": "<vault>/<kind>/<slug>", "kind", "missing", "finished", "status_unknown",
             "workspace": {"group", "slug"} | null,
             "depends_on": [{"ref", "finished", "missing", "status_unknown"}...],
             "waiting_on": ["<vault>/<kind>/<slug>"...],
             "out_of_order": true | false,
             "data": {"title", "status"[, "note"][, "running_on": [host...] | null]}}

`depends_on` is the entry's stored dependencies that are still in the list (one naming an entry not in the
list is left out), in stored order, each with the flags of that entry's own lookup. `waiting_on` is the refs
of the unfinished entries it waits on through any chain, in list order; a record that is missing or whose
lookup failed counts as unfinished. `out_of_order` is true when the entry sits above one of them. A vault whose
dependencies form a cycle gains `cycle`, the refs in order (each waits on the next, the last on the first);
its entries are still listed, with `waiting_on` and `out_of_order` computed as usual. Without a cycle the key
is absent. Refs are validated values and sit outside `data`.

`live_count` counts the entries of a vault that are not finished; `over_limit` is true above 25. A vault
whose list file cannot be read has `error` (fixed text naming only the file's path), no entries and
live_count 0; the other vaults still report. `missing` is true only when `lore record show` exits 1 with
"record not found"; a record whose lookup failed, timed out, printed something unreadable or fell past
the lookup cap or the total time budget is `status_unknown` and stays live. `running_on` is camp's host
list for the attached workspace, or null when the state is unknown (see `docket.camp`).

`data.note` is the entry's stored note, cleaned like the title, and is present only when a note is stored: a
stored note that cleans to nothing (the store's reader still accepts one made only of blank-looking characters)
is the empty string, never null and never absent.

Everything derived from a record or from camp is cleaned (`docket.clean`) and appears only under
`data`. Each entry is looked up once and its document shared by every view that lists it.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from docket import camp, ranking
from docket.clean import clean
from docket.errors import DocketError
from docket.store import Entry, Runner, Store, StoreError, UnreadableListError
from docket.statuses import LOOKUP_BUDGET_SECONDS, LOOKUP_CAP, Lookup, Resolver
from docket.validate import configured_vaults

OVER_LIMIT = 25
LOOKUP_TIMEOUT_SECONDS = 10
CAMP_TIMEOUT_SECONDS = 30


def _timed_runner(seconds: int) -> Runner:
    def run(argv: Any) -> "subprocess.CompletedProcess[str]":
        return subprocess.run(list(argv), capture_output=True, text=True, timeout=seconds)

    return run


def ref_text(vault: str, key: tuple[str, str]) -> str:
    """An entry's ref as the commands print it: `<vault>/<kind>/<slug>`."""
    return f"{vault}/{key[0]}/{key[1]}"


def _dependency_docs(vault: str, entries: list[Entry], found: list[Lookup]) -> list[dict]:
    """Each entry's dependencies, waiting-on refs and out-of-order flag, as fields to merge into its document."""
    looked = {e.key: found[i] for i, e in enumerate(entries)}
    unfinished = {k for k, f in looked.items() if not f.finished}
    closed = ranking.closures(entries)
    late = {entry for entry, _ in ranking.out_of_order(entries, unfinished, closed)}
    docs = []
    for entry in entries:
        waits = closed[entry.key]
        docs.append({
            "depends_on": [{"ref": ref_text(vault, d), "finished": looked[d].finished, "missing": looked[d].missing,
                            "status_unknown": looked[d].unknown}
                           for d in entry.depends_on if d in looked],
            "waiting_on": [ref_text(vault, e.key) for e in entries if e.key in waits and e.key in unfinished],
            "out_of_order": entry.key in late,
        })
    return docs


def _entry_doc(vault: str, entry: Entry, found: Lookup, state: camp.CampState) -> dict:
    status = found.status
    data: dict[str, Any] = {"title": found.title, "status": status}
    if entry.note is not None:
        data["note"] = clean(entry.note)
    workspace = None
    if entry.workspace is not None:
        workspace = {"group": entry.workspace.group, "slug": entry.workspace.slug}
        hosts = camp.running_on(state, entry.workspace.group, entry.workspace.slug)
        data["running_on"] = None if hosts is None else [clean(h) for h in hosts]
    return {"ref": ref_text(vault, entry.key), "kind": entry.kind, "missing": found.missing,
            "finished": found.finished,
            "status_unknown": found.unknown, "workspace": workspace, "data": data}


def _fetched_at(vault_path: Path) -> str | None:
    try:
        mtime = (vault_path / ".git" / "FETCH_HEAD").stat().st_mtime
    except OSError:
        return None
    return datetime.fromtimestamp(mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _interleave(columns: list[list[dict]]) -> list[dict]:
    longest = max((len(c) for c in columns), default=0)
    return [c[i] for i in range(longest) for c in columns if i < len(c)]


def _lookup_all(resolver: Resolver, lists: dict[str, list[Entry] | None]) -> dict[tuple[str, int], Lookup]:
    """Look every entry up once, tier by tier across the vaults, so a tight budget starves the deepest entries."""
    found: dict[tuple[str, int], Lookup] = {}
    longest = max((len(entries) for entries in lists.values() if entries), default=0)
    for tier in range(longest):
        for vault, entries in lists.items():
            if entries and tier < len(entries):
                found[vault, tier] = resolver.lookup(vault, entries[tier].key)
    return found


def build_report(runner: Runner, camp_runner: Runner, *, budget: float = LOOKUP_BUDGET_SECONDS,
                 cap: int = LOOKUP_CAP, clock: Callable[[], float] = time.monotonic,
                 workspace_state: str | None = None) -> dict:
    vaults = configured_vaults(runner)
    store = Store(vaults.default_path)
    try:
        order = store.effective_order()
    except UnreadableListError:
        raise DocketError(f"cannot read the vault order file under {vaults.default_path}/sites/docket") from None
    state = camp.fetch(camp_runner)
    if state.rows is None and workspace_state is not None:
        state = camp.from_outpost(workspace_state)
    resolver = Resolver(runner, budget, cap, clock)
    lists: dict[str, list[Entry] | None] = {}
    for vault in order:
        try:
            lists[vault] = list(store.read_list(vault).entries)
        except StoreError:
            lists[vault] = None
    found = _lookup_all(resolver, lists)
    docs: list[dict] = []
    columns: list[list[dict]] = []
    for vault in order:
        doc: dict[str, Any] = {"name": vault}
        if lists[vault] is not None:
            listed = lists[vault]
            looked = [found[vault, i] for i in range(len(listed))]
            entries = [{**_entry_doc(vault, e, looked[i], state), **extra}
                       for i, (e, extra) in enumerate(zip(listed, _dependency_docs(vault, listed, looked)))]
            cycle = ranking.find_cycle(listed)
            if cycle is not None:
                doc["cycle"] = [ref_text(vault, k) for k in cycle]
        else:
            doc.update(entries=[], live_count=0, over_limit=False,
                       error=f"cannot read {store.vault_root}/sites/docket/lists/{vault}.json")
            docs.append(doc)
            columns.append([])
            continue
        live = [e for e in entries if not e["finished"]]
        doc.update(entries=entries, live_count=len(live), over_limit=len(live) > OVER_LIMIT)
        docs.append(doc)
        columns.append(live)
    return {
        "fetched_at": _fetched_at(vaults.default_path),
        "vaults": docs,
        "all": _interleave(columns),
        "finished": [e for d in docs for e in d["entries"] if e["finished"]],
        "hosts_unanswered": [{"reason": u.reason, "data": {"host": clean(u.host)}} for u in state.unanswered],
    }


def make_command(runner: Runner | None = None, **options: Any) -> Any:
    """The `report` command; `runner` (default: real lore and camp, each call under a timeout) reaches lore and camp."""
    from docket.cli import Command

    def add_arguments(parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--workspace-state", metavar="FILE",
                            help="a file holding Outpost's gateway reply, used for where workspaces run "
                                 "when camp cannot run")

    def run(args: argparse.Namespace) -> int:
        report = build_report(runner or _timed_runner(LOOKUP_TIMEOUT_SECONDS),
                              runner or _timed_runner(CAMP_TIMEOUT_SECONDS),
                              workspace_state=args.workspace_state, **options)
        print(json.dumps(report, indent=2))
        return 0

    return Command("Print every vault's docket list, the All view and the finished entries as JSON.",
                   add_arguments, run)
