"""The docket change commands: add, remove, top, move, attach, detach, depend, undepend, note, unnote, set-order,
vault-order.

Each takes its values as separate argv (after `--`), runs the change pipeline in `docket.sync`, and
prints one JSON result document on stdout. Exit codes: 0 saved or unchanged, 2 refused (nothing
written), 3 saved but not synced, 4 lost to remote, 1 a write that failed part way (outcome `partial`).
Any other failure is a `docket: <message>` on stderr with exit 1.

Note commands. The values are the raw argument tail after the first `--`, counted by the command (argparse reads
only the subcommand and the two flags), so a note of `--`, `-x` or `a -- b` is stored as written.

    docket note   [--expect | --expect-none] -- <REF> [<EXPECTED>] <TEXT>
    docket unnote [--expect | --expect-none] -- <REF> [<EXPECTED>]
    docket note   --stdin [--expect | --expect-none] -- <REF> [<EXPECTED>]

With --stdin (a flag, carrying no value) the TEXT is read from standard input instead of the last value, so a
session never puts free text on a command line. It is read as UTF-8, at most `STDIN_LIMIT_BYTES` bytes, before
anything is locked: input that is not UTF-8 is a usage error, input over the limit is refused `note-too-long`;
a TEXT also given on the command line is a usage error. The text is then trimmed and judged exactly as a value
is, so a trailing newline is harmless.

    docket add [--top | --before REF | --after REF] --note -- <REF>

With --note exactly one REF follows `--` (any other count is a usage error) and the note TEXT is read from stdin
as above and judged by the same rules; a refusal adds nothing. The entry and its note are one write under one
lock and one pre and post sync, so a remote copy that dropped either is `lost-to-remote`. A text empty after
trimming adds the entry with no note. An entry already on the list is `unchanged` (`already-present`) with its
stored note untouched, whatever TEXT says.

<EXPECTED> is present exactly when --expect is given; a wrong value count or a missing `--` is a usage error
(`docket:` on stderr, exit 2, no result document). The text is trimmed by `docket.note_rules`; empty after
trimming clears the note. A text that cannot be a note is refused (exit 2, nothing written) with
`"refusal": "note-too-long"`, `"note-refused-character"` or `"note-blank"` (every character shows as blank; checked
last and only on the new text of a set, never on an expected note). The entry is found whatever its record's state (no
status lookup); one not on the list is refused with status `not-found`. When an expectation is stated and the stored
note is not it (`--expect-none`: none stored; `--expect`: equal to <EXPECTED> after trimming) the change is refused
(exit 2, nothing written) with `"refusal": "note-changed"` and `"stored_note"`, the stored text or null.
Every result of these commands that is not a refusal carries `"replaced_note"`: the note stored before the change,
cleaned as a title is (a note that cleans to nothing is `""`), or null when none was stored; on `unchanged` it is
the note still stored. A refusal carries none.
Statuses: `note-set`, `note-cleared`, `note-unchanged` (outcome `unchanged`). Both commands run the full change
pipeline, move nothing, and are allowed on a list whose dependencies form a cycle. Only the results of these two
commands carry note text (`stored_note`, `replaced_note`, and each entry's `note` in a lost-to-remote
`lists`); no result puts note text in `message`. No lore command that writes a record is run.

Dependency commands. Every value is a separate argument after `--`; the first REF is the dependent.

    docket depend -- <REF> <REF>...      make the first REF depend on each following REF
    docket undepend -- <REF> <REF>...    remove those dependencies; moves no entry

Every REF must be in one vault. `depend` refuses, changing nothing, a REF in another vault or not on the
docket (each named in the message and given status `refused`) and a dependency that would form a cycle
(`"cycle": ["<vault>/<kind>/<slug>", ...]` in cycle order). Every result of these commands carries
`"dependent": "<vault>/<kind>/<slug>"`.

The ordering rule. Every change command except undepend (which moves nothing) and vault-order runs its own
operation and then one settle step, `_keep_the_rule`, so after any change every entry sits below every
unfinished entry it waits on (`docket.ranking`). The entry the caller asked to place keeps its place (the added
entry, the moved entry, the dependent, the attached or detached entry; the first of several), and the entries
carried to keep the rule are reported after the command's own entries, in their new order, as
`{"ref": ..., "status": "moved-by-dependency"}` (a target that was raised by depend is reported twice: added,
then moved). A list read out of order is put right by the next change. A set-order is validated instead,
never repaired: one that puts an entry above an unfinished entry it waits on is refused (exit 2) across every
named vault before anything is written, naming the entries in the message and in
`"out_of_order": [{"ref": "<entry above>", "waits_on": "<unfinished entry it waits on>"}, ...]`.
Statuses of the records waited on are looked up (`docket.statuses.Resolver`) after the pre-sync and before the
lock, only for entries some entry waits on and only when a change could move something; a list with no
dependencies needs no lookup. A record that is finished holds nothing; one that does not resolve, or whose
status could not be read, counts as unfinished, and when a carry rested on an unread status (or an entry not
seen when the statuses were looked up) the result carries `"status_warning": ["<ref>", ...]`.

Dependencies kept tidy. A stored dependency on an entry not in its list is dropped by the next change to that
list and reported as `{"ref": "<entry that held it>", "status": "dependency-dropped", "dependency":
"<vault>/<kind>/<slug>"}`. remove drops every dependency on a removed entry and reports each entry that
held one as `{"ref": "<dependent>", "status": "dependency-removed", "dependency": "<removed entry>"}`. While the
stored dependencies of a touched list form a cycle every change but undepend is refused (exit 2, nothing
written), the message names the cycle and says to undepend one of its links, and the result carries
`"cycle": ["<vault>/<kind>/<slug>", ...]` in cycle order (depend's refusal of a dependency that would form one
carries the same key; its message says the dependency was not added and offers `undepend` only for the cycle's
stored links).

Move command.

    docket move --before REF -- <REF>      place the entry directly before REF
    docket move --after REF -- <REF>       place the entry directly after REF

Exactly one of --before / --after; the anchor goes through the same validation as a value after `--`. The moved
entry and its anchor must both be on the docket, in one vault, and be different entries; otherwise the move is
refused (exit 2, nothing written) and the offending ref is given status `refused`. Before raises the unfinished
entries the moved entry waits on that sit below its new place to just above it; after sinks the entries that wait
on it and sit above its new place to just below it (`docket.ranking.place_before`, `place_after`), both keeping
the relative order of what they carry, reported `moved-by-dependency`. When the moved entry waits on the anchor of a
before (or the anchor waits on it in an after) it lands directly on the other side of the anchor instead, and what
else it waits on that sits below the anchor is raised above the anchor so it still lands directly beside it. The
moved entry is reported first:
`{"ref": ..., "status": "moved"}` when it landed directly before (after) the anchor,
`{"ref": ..., "status": "in-place"}` when it already stood there with nothing to carry (outcome `unchanged`),
and `{"ref": ..., "status": "placed-near", "reason": "<where it landed and why>", "blocking": "<vault>/<kind>/<slug>"}`
whenever it could not: `blocking` is the unfinished entry that kept it from the asked place (the anchor itself
when one waits on the other, else the entry that has to sit between them). The move's expectation pins the side
of the anchor it landed on, so a remote that put it on the other side is `lost-to-remote`.

Order commands. Both take every value as a separate argument after `--`.

    docket set-order -- <vault> was <REF...> now <REF...> [<vault> was <REF...> now <REF...>]...
    docket vault-order -- <vault>...

For set-order a vault is a token without a "/" and a REF always has one, so the groups need no further
separator; every REF in a group is in that group's vault. Example, reordering two vaults at once:

    docket set-order -- proj was proj/task/a proj/task/b now proj/task/b proj/task/a \\
                        other was other/task/x other/task/y now other/task/y other/task/x

Under one lock every named list is read and checked before anything is written. If any list no longer
stands as `was` says (another session changed it), the whole change is refused with exit 2, no list is
touched, and the result carries `"stale": [<vault>, ...]` naming each vault that moved so the caller can
reload and retry. A `now` that leaves out a current entry, repeats one or adds one that is not in the
list is refused the same way, without `stale`. Entry statuses are `moved` and `in-place`; `entry_count`
holds the length of each named list. A reorder keeps each entry's workspace.

vault-order stores the given vaults as the leading part of the vault order, refusing a vault that is
not configured and a vault named twice. Its result lists each vault with status `stored` and carries
`"order": [<vault>, ...]`, the effective order (the stored order, then the other vaults that have a
list, alphabetically; `docket.store.resolve_order`). `entry_count` is empty. After the second sync the
stored order is re-read; one the remote replaced is `lost-to-remote` (exit 4) and `order` shows what
stands.

Several lists are written one after another, each atomically (see `docket.store`), so a failure
between two writes leaves each file wholly old or wholly new, never partial, but the lists written
before it stay new. That is reported, never as success: outcome `partial`, exit 1, `"written": [...]`,
`"not_written": [...]` and a message naming both. Nothing is synced after a partial write; what was
written is committed by the next sync. A failure on the first write is an ordinary `docket:` error
with every list still old.

Result document:

    {"outcome": "saved" | "saved-not-synced" | "unchanged" | "refused" | "lost-to-remote",
     "command": "add",
     "message": "<one sentence>",
     "entries": [{"ref": "<vault>/<kind>/<slug>", "status": ...[, "workspace": "GROUP/SLUG"]}],
     "entry_count": {"<vault>": <entries in that vault's list>},
     ["sync_warning": "<why a sync failed>",]
     ["status_warning": [...],] ["out_of_order": [...],] ["cycle": [...],]   (see above)
     ["lists": {"<vault>": [{"kind", "slug"[, "workspace": {"group", "slug"}]}]}]}    (lost-to-remote only)

Entry statuses: added, already-present, removed, not-found, moved, already-at-top, in-place, placed-near, attached,
already-attached, detached, not-attached, dependency-added, already-depends, dependency-removed (a target of
undepend, or a dependent of a removed entry, which also carries `"dependency"`), dependency-dropped (carries
`"dependency"`), not-depending, moved-by-dependency, refused. `entry_count` counts every entry (finished or not) in each
touched vault's list after the change (as the list stands now, for lost-to-remote); whether an entry is live is
known only to the bare `docket` report (`live_count`, `over_limit`).

Commands are built by `make_commands(runner)`; the runner is how lore and git are reached, so tests
hand in a fake and the shipped table uses the real one.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import sys
import time
from typing import Any, Callable, Mapping, NamedTuple, Sequence

from docket import note_rules, ranking
from docket.clean import clean
from docket import sync as pipeline
from docket.errors import DocketError
from docket.report import LOOKUP_TIMEOUT_SECONDS, _timed_runner, ref_text
from docket.statuses import LOOKUP_BUDGET_SECONDS, LOOKUP_CAP, Lookup, Resolver
from docket.store import (
    DocketList, Entry, ListTooLargeError, Runner, Store, StoreError, UnreadableListError, UnsafeNameError,
    Workspace, default_runner, entry_doc,
)
from docket.validate import (
    Ref, Refused, check_kind, configured_vaults, parse_ref, parse_vault, parse_workspace, require_configured,
)

_DEPENDENCY_COMMANDS = ("depend", "undepend")
_NOTE_COMMANDS = ("note", "unnote")
_MOVES_NOTHING = ("undepend", *_NOTE_COMMANDS)
USAGE_EXIT = 2
STDIN_LIMIT_BYTES = 4096
PARTIAL = "partial"
EXIT_CODES = {**pipeline.EXIT_CODES, PARTIAL: 1}

Lists = dict[str, DocketList]
Looked = dict[tuple[str, pipeline.Key], Lookup]
Result = tuple[Lists, list[dict], list[pipeline.Expectation], dict[str, Any]]


class Usage(Exception):
    """The command line is not one this command takes: `docket: <message>` on stderr, exit 2, no result document."""


class NoteRefused(Refused):
    """A refusal of a note change; `extra` is merged into the result document (`refusal`, `stored_note`)."""

    def __init__(self, message: str, refusal: str, entries: Sequence[dict], **extra: Any) -> None:
        super().__init__(message, entries)
        self.extra = {"refusal": refusal, **extra}


def _entry(ref: Ref) -> Entry:
    return Entry(ref.kind, ref.slug)


def _keys(lst: DocketList) -> list[pipeline.Key]:
    return [e.key for e in lst.entries]


def _status(ref: Ref, status: str, **extra: Any) -> dict:
    return {"ref": ref.text, "status": status, **extra}


def _add(lists: Lists, p: argparse.Namespace) -> Result:
    refs: list[Ref] = p.refs
    anchor: Ref | None = p.anchor
    out = dict(lists)
    fresh: dict[str, list[Entry]] = {}
    seen = {v: set(_keys(lst)) for v, lst in lists.items()}
    entries = []
    for ref in refs:
        if ref.key in seen[ref.vault]:
            entries.append(_status(ref, "already-present"))
            continue
        if p.note_refusal is not None:
            raise p.note_refusal
        seen[ref.vault].add(ref.key)
        fresh.setdefault(ref.vault, []).append(Entry(ref.kind, ref.slug, note=p.note))
        entries.append(_status(ref, "added"))
    if anchor is not None and anchor.key not in _keys(lists[anchor.vault]):
        raise Refused(f"{anchor.text} is not in the docket, so nothing can go {p.where} it")
    expect = []
    for vault, new in fresh.items():
        current = list(lists[vault].entries)
        old_keys = _keys(lists[vault])
        new_keys = [e.key for e in new]
        if anchor is not None:
            at = old_keys.index(anchor.key) + (1 if p.where == "after" else 0)
            ahead, behind = (new_keys, [anchor.key]) if p.where == "before" else ([anchor.key], new_keys)
        elif p.where == "top":
            at, ahead, behind = 0, new_keys, old_keys
        else:
            at, ahead, behind = len(current), old_keys, new_keys
        out[vault] = DocketList(tuple(current[:at] + new + current[at:]))
        expect.append(pipeline.Expectation(vault, present=new_keys, order=new_keys, precede=[(ahead, behind)],
                                           notes={e.key: e.note for e in new if e.note is not None}))
    return out, entries, expect, {}


def _remove(lists: Lists, p: argparse.Namespace) -> Result:
    out = dict(lists)
    gone: dict[str, list[pipeline.Key]] = {}
    entries = []
    for ref in p.refs:
        if ref.key in _keys(out[ref.vault]):
            out[ref.vault] = DocketList(tuple(e for e in out[ref.vault].entries if e.key != ref.key))
            gone.setdefault(ref.vault, []).append(ref.key)
            entries.append(_status(ref, "removed"))
        else:
            entries.append(_status(ref, "not-found"))
    expect = []
    for vault, keys in gone.items():
        out[vault], lost = _strip_dependencies(out[vault], lambda d, keys=keys: d in keys)
        entries += [_status(Ref(vault, *holder), "dependency-removed", dependency=ref_text(vault, k))
                    for holder, held in lost.items() for k in held]
        expect.append(pipeline.Expectation(vault, absent=keys,
                                           dependencies={h: ((), held) for h, held in lost.items()}))
    return out, entries, expect, {}


def _strip_dependencies(lst: DocketList, drop: Callable[[pipeline.Key], bool]
                        ) -> tuple[DocketList, dict[pipeline.Key, list[pipeline.Key]]]:
    """`lst` without every stored dependency `drop` picks, and each entry that lost some mapped to what it lost."""
    lost: dict[pipeline.Key, list[pipeline.Key]] = {}
    rows = []
    for e in lst.entries:
        gone = [d for d in e.depends_on if drop(d)]
        if gone:
            lost[e.key] = gone
            e = dataclasses.replace(e, depends_on=tuple(d for d in e.depends_on if not drop(d)))
        rows.append(e)
    return DocketList(tuple(rows)), lost


def _dependent_entry(lst: DocketList, p: argparse.Namespace) -> Entry:
    return next(e for e in lst.entries if e.key == p.dependent.key)


def _with_depends_on(lst: DocketList, key: pipeline.Key, depends_on: tuple[pipeline.Key, ...]) -> DocketList:
    return DocketList(tuple(dataclasses.replace(e, depends_on=depends_on) if e.key == key else e
                            for e in lst.entries))


def _parse_dependency(args: argparse.Namespace) -> argparse.Namespace:
    refs = _refs(args.refs)
    if len(refs) < 2:
        raise Refused("expected a REF followed by one or more REFs it depends on")
    return argparse.Namespace(refs=refs, dependent=refs[0], targets=refs[1:])


def _require_one_vault(p: argparse.Namespace) -> None:
    other = [r for r in p.targets if r.vault != p.dependent.vault]
    if other:
        raise Refused(f"{', '.join(r.text for r in other)} is in another vault than {p.dependent.text}; "
                      "a dependency stays within one vault's list",
                      [_status(r, "refused") for r in other])


def _require_on_docket(lst: DocketList, refs: Sequence[Ref]) -> None:
    keys = set(_keys(lst))
    absent = [r for r in refs if r.key not in keys]
    if absent:
        raise Refused(f"{', '.join(r.text for r in absent)} is not on the docket",
                      [_status(r, "refused") for r in absent])


def _depend(lists: Lists, p: argparse.Namespace) -> Result:
    vault = p.dependent.vault
    _require_on_docket(lists[vault], p.refs)
    dependent = _dependent_entry(lists[vault], p)
    have = set(dependent.depends_on)
    entries = []
    added = []
    for target in p.targets:
        if target.key in have:
            entries.append(_status(target, "already-depends"))
        else:
            have.add(target.key)
            added.append(target.key)
            entries.append(_status(target, "dependency-added"))
    if not added:
        return lists, entries, [], {}
    changed = _with_depends_on(lists[vault], dependent.key, dependent.depends_on + tuple(added))
    expect = pipeline.Expectation(vault, present=[dependent.key], dependencies={dependent.key: (sorted(have), ())})
    return {**lists, vault: changed}, entries, [expect], {}


def _undepend(lists: Lists, p: argparse.Namespace) -> Result:
    vault = p.dependent.vault
    _require_on_docket(lists[vault], [p.dependent])
    dependent = _dependent_entry(lists[vault], p)
    gone = [k for k in dict.fromkeys(t.key for t in p.targets) if k in dependent.depends_on]
    entries = [_status(t, "dependency-removed" if t.key in gone else "not-depending") for t in p.targets]
    if not gone:
        return lists, entries, [], {}
    out = _with_depends_on(lists[vault], dependent.key, tuple(d for d in dependent.depends_on if d not in gone))
    expect = pipeline.Expectation(vault, dependencies={dependent.key: ((), gone)})
    return {**lists, vault: out}, entries, [expect], {}


def _parse_note_values(args: argparse.Namespace, name: str) -> argparse.Namespace:
    """The values are the raw argv tail after the first `--`, counted here, so argparse never reads a note value."""
    values = list(args.values)
    if args.expect and args.expect_none:
        raise Usage("--expect and --expect-none cannot be used together")
    if not values or values[0] != "--":
        raise Usage(f"{name}: the values go after --")
    tail = values[1:]
    expects = args.expect
    from_stdin = getattr(args, "stdin", False)
    shape = "REF" + (" EXPECTED" if expects else "") + (" TEXT" if name == "note" and not from_stdin else "")
    if len(tail) != len(shape.split()):
        raise Usage(f"{name}: expected {shape} after --, got {len(tail)} value(s)")
    ref = parse_ref(tail[0])
    expected = (note_rules.normalise(tail[1]),) if expects else None
    text = _read_stdin_text() if from_stdin else tail[-1] if name == "note" else ""
    return argparse.Namespace(ref=ref, expected=expected, expect_none=args.expect_none, text=text)


def _read_stdin_text() -> str:
    """The note text on stdin: UTF-8, at most STDIN_LIMIT_BYTES. Over the limit is refused `note-too-long`."""
    data = sys.stdin.buffer.read(STDIN_LIMIT_BYTES + 1)
    if len(data) > STDIN_LIMIT_BYTES:
        return "x" * (note_rules.MAX_NOTE_CODE_POINTS + 1)
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise Usage("the note on stdin is not UTF-8") from None


def _judged_note(text: str, ref: Ref) -> str | None:
    """The note `text` stands for once trimmed (None when nothing is left), or a refusal naming `ref`."""
    new = note_rules.normalise(text)
    if new is not None:
        why = note_rules.problem(new)
        if why is not None:
            message = ("the note is longer than " + str(note_rules.MAX_NOTE_CODE_POINTS) + " characters"
                       if why == note_rules.NOTE_TOO_LONG else "the note holds a character that is not allowed")
            raise NoteRefused(message + "; nothing was written", why, [_status(ref, "refused")])
        if note_rules.blank(new):
            raise NoteRefused("the note shows as blank; nothing was written", note_rules.NOTE_BLANK,
                              [_status(ref, "refused")])
    return new


def _parse_note(args: argparse.Namespace) -> argparse.Namespace:
    parsed = _parse_note_values(args, "note")
    parsed.new = _judged_note(parsed.text, parsed.ref)
    return parsed


def _parse_unnote(args: argparse.Namespace) -> argparse.Namespace:
    parsed = _parse_note_values(args, "unnote")
    parsed.new = None
    return parsed


def _note(lists: Lists, p: argparse.Namespace) -> Result:
    vault = p.ref.vault
    entry = next((e for e in lists[vault].entries if e.key == p.ref.key), None)
    if entry is None:
        raise Refused(f"{p.ref.text} is not in the docket", [_status(p.ref, "not-found")])
    wanted = None if p.expect_none else p.expected[0] if p.expected else ...
    if wanted is not ... and entry.note != wanted:
        raise NoteRefused("the stored note is not the one expected; nothing was written", "note-changed",
                          [_status(p.ref, "refused")], stored_note=entry.note)
    replaced = {"replaced_note": None if entry.note is None else clean(entry.note)}
    if entry.note == p.new:
        return lists, [_status(p.ref, "note-unchanged")], [], replaced
    changed = DocketList(tuple(dataclasses.replace(e, note=p.new) if e.key == p.ref.key else e
                               for e in lists[vault].entries))
    status = "note-set" if p.new is not None else "note-cleared"
    expect = pipeline.Expectation(vault, notes={p.ref.key: p.new})
    return {**lists, vault: changed}, [_status(p.ref, status)], [expect], replaced


def _parse_move(args: argparse.Namespace) -> argparse.Namespace:
    return argparse.Namespace(ref=parse_ref(args.ref), anchor=parse_ref(args.before or args.after),
                              where="before" if args.before else "after")


def _move(lists: Lists, p: argparse.Namespace) -> Result:
    """Validates the move; the placement itself is made by `_keep_the_rule`, which knows what is unfinished."""
    if p.anchor.vault != p.ref.vault:
        raise Refused(f"{p.anchor.text} is in another vault than {p.ref.text}; an entry moves within its own "
                      "vault's list", [_status(p.anchor, "refused")])
    if p.anchor == p.ref:
        raise Refused(f"{p.ref.text} cannot be moved relative to itself", [_status(p.ref, "refused")])
    _require_on_docket(lists[p.ref.vault], [p.ref, p.anchor])
    return lists, [], [], {}


def place_move(where: str, entries: Sequence[Entry], unfinished: set[pipeline.Key], moved: pipeline.Key,
               anchor: pipeline.Key) -> ranking.Placement:
    """Where `move --before|--after` puts `moved` in `entries`: the placement the real command applies."""
    place = ranking.place_before if where == "before" else ranking.place_after
    return place(entries, unfinished, moved, anchor)


def move_outcome(vault: str, p: argparse.Namespace, entries: Sequence[Entry], unfinished: set[pipeline.Key],
                  placement: ranking.Placement) -> tuple[dict, pipeline.Expectation]:
    """How the moved entry landed: the entry status, and the expectation that pins the side of the anchor it
    ended on. It landed where asked when it sits directly before (or after) the anchor; otherwise the entry
    nearest the lower of the two that has to stay between them is what kept them apart."""
    order = list(placement.order)
    at, anchor_at = order.index(p.ref.key), order.index(p.anchor.key)
    expect = pipeline.Expectation(vault, present=[p.ref.key],
                                  precede=[([p.ref.key], [p.anchor.key]) if at < anchor_at
                                           else ([p.anchor.key], [p.ref.key])])
    if at + 1 == anchor_at if p.where == "before" else anchor_at + 1 == at:
        unchanged = order == _keys(DocketList(tuple(entries)))
        return _status(p.ref, "in-place" if unchanged else "moved"), expect
    if placement.landed is not None:
        blocking = p.anchor.key
        waiter, waited = (p.ref, p.anchor) if p.where == "before" else (p.anchor, p.ref)
        reason = (f"{waiter.text} waits on {waited.text}, so it was placed directly "
                  f"{placement.landed} it, not {p.where}")
    else:
        top, bottom = (p.ref.key, p.anchor.key) if at < anchor_at else (p.anchor.key, p.ref.key)
        blocking = ranking.must_sit_between(entries, unfinished, order, top, bottom)[-1]
        reason = (f"{p.ref.text} could not go directly {p.where} {p.anchor.text}: {ref_text(vault, blocking)} "
                  f"has to stay between them, so it was placed as near as the dependencies allow")
    return _status(p.ref, "placed-near", reason=reason, blocking=ref_text(vault, blocking)), expect


def _lift(entries: Sequence[Entry], keys: set[pipeline.Key]) -> tuple[list[Entry], list[Entry]]:
    """The entries `keys` names in list order, and the rest in theirs: what `top` puts first and after."""
    return [e for e in entries if e.key in keys], [e for e in entries if e.key not in keys]


def place_top(entries: Sequence[Entry], unfinished: set[pipeline.Key], moved: pipeline.Key) -> ranking.Placement:
    """Where `top` puts `moved` in `entries` once the rule is kept: lifted to the top, then settled with it as the
    entry asked for, judged against the list as read."""
    lifted, rest = _lift(entries, {moved})
    return ranking.settle([*lifted, *rest], unfinished, moved, read=entries)


def _top(lists: Lists, p: argparse.Namespace) -> Result:
    out = dict(lists)
    wanted: dict[str, set[pipeline.Key]] = {}
    for ref in p.refs:
        if ref.key in _keys(lists[ref.vault]):
            wanted.setdefault(ref.vault, set()).add(ref.key)
    expect = []
    for vault, keys in wanted.items():
        current = lists[vault].entries
        moved, rest = _lift(current, keys)
        out[vault] = DocketList(tuple(moved + rest))
        moved_keys = [e.key for e in moved]
        expect.append(pipeline.Expectation(vault, present=moved_keys, order=moved_keys,
                                           precede=[(moved_keys, [e.key for e in rest])]))
    entries = []
    for ref in p.refs:
        if ref.vault not in wanted or ref.key not in wanted[ref.vault]:
            entries.append(_status(ref, "not-found"))
        else:
            entries.append(_status(ref, "moved" if out[ref.vault] != lists[ref.vault] else "already-at-top"))
    return out, entries, expect, {}


def _set_workspace(lists: Lists, ref: Ref, workspace: Workspace | None) -> tuple[Lists, bool]:
    lst = lists[ref.vault]
    if ref.key not in _keys(lst):
        raise Refused(f"{ref.text} is not in the docket", [_status(ref, "refused")])
    entries = tuple(dataclasses.replace(e, workspace=workspace) if e.key == ref.key else e
                    for e in lst.entries)
    return {**lists, ref.vault: DocketList(entries)}, entries != lst.entries


def _attach(lists: Lists, p: argparse.Namespace) -> Result:
    out, changed = _set_workspace(lists, p.ref, p.workspace)
    text = f"{p.workspace.group}/{p.workspace.slug}"
    entries = [_status(p.ref, "attached" if changed else "already-attached", workspace=text)]
    return out, entries, [pipeline.Expectation(p.ref.vault, workspaces={p.ref.key: p.workspace})], {}


def _detach(lists: Lists, p: argparse.Namespace) -> Result:
    out, changed = _set_workspace(lists, p.ref, None)
    entries = [_status(p.ref, "detached" if changed else "not-attached")]
    return out, entries, [pipeline.Expectation(p.ref.vault, workspaces={p.ref.key: None})], {}


class StaleOrder(Refused):
    """A set-order whose `was` no longer matches the stored list of each vault in `vaults`."""

    def __init__(self, vaults: Sequence[str]) -> None:
        super().__init__(f"{', '.join(vaults)} changed since it was read; reload the list and try again")
        self.vaults = list(vaults)


class VaultCycle(ranking.CycleError):
    """The stored dependencies of `vault`'s list form a cycle."""

    def __init__(self, vault: str, cycle: Sequence[pipeline.Key],
                 proposed: Sequence[tuple[pipeline.Key, pipeline.Key]] = ()) -> None:
        """`proposed` holds the dependencies the command was adding; the rest of the cycle's links are stored."""
        super().__init__(cycle)
        self.vault = vault
        path = " -> ".join(ref_text(vault, k) for k in [*self.cycle, self.cycle[0]])
        if not proposed:
            message = f"dependencies form a cycle ({path}); remove one of them with `docket undepend` to break it"
        else:
            links = zip(self.cycle, [*self.cycle[1:], self.cycle[0]])
            stored = [f"`docket undepend -- {ref_text(vault, a)} {ref_text(vault, b)}`"
                      for a, b in links if (a, b) not in proposed]
            message = f"that dependency would form a cycle ({path}), so it was not added"
            if stored:
                message += "; remove a stored dependency of the cycle with " + " or ".join(stored)
        self.args = (message,)


class OutOfOrder(Refused):
    """A set-order that puts entries above unfinished entries they wait on; `pairs` holds (entry, waited-on)."""

    def __init__(self, pairs: Sequence[tuple[str, str]]) -> None:
        listed = "; ".join(f"{a} is above {b}, which it waits on" for a, b in pairs)
        super().__init__(f"entries out of order: {listed}")
        self.pairs = list(pairs)


class PartialWrite(DocketError):
    """Some of several lists were written before a write failed."""

    def __init__(self, written: Sequence[str], not_written: Sequence[str], cause: Exception) -> None:
        super().__init__(f"wrote {', '.join(written)} but not {', '.join(not_written)} ({cause}); "
                         "what was written is not synced yet, run docket again or lore sync")
        self.written = list(written)
        self.not_written = list(not_written)


class OrderGroup(NamedTuple):
    vault: str
    was: list[tuple[str, str]]
    now: list[tuple[str, str]]


def _set_order(lists: Lists, p: argparse.Namespace) -> Result:
    stale = [g.vault for g in p.groups if _keys(lists[g.vault]) != g.was]
    if stale:
        raise StaleOrder(stale)
    for g in p.groups:
        current = _keys(lists[g.vault])
        if len(set(g.now)) != len(g.now):
            raise Refused(f"the new order for {g.vault} names an entry more than once")
        if set(g.now) != set(current):
            missing = [f"{k}/{s}" for k, s in current if (k, s) not in set(g.now)]
            extra = [f"{k}/{s}" for k, s in g.now if (k, s) not in set(current)]
            raise Refused(f"the new order for {g.vault} must name each entry of its list exactly once"
                          + (f"; missing {', '.join(missing)}" if missing else "")
                          + (f"; not in the list: {', '.join(extra)}" if extra else ""))
    out = dict(lists)
    entries = []
    expect = []
    for g in p.groups:
        by_key = {e.key: e for e in lists[g.vault].entries}
        out[g.vault] = DocketList(tuple(by_key[k] for k in g.now))
        for i, (kind, slug) in enumerate(g.now):
            status = "in-place" if g.was[i] == (kind, slug) else "moved"
            entries.append({"ref": f"{g.vault}/{kind}/{slug}", "status": status})
        expect.append(pipeline.Expectation(g.vault, present=g.now, order=g.now))
    return out, entries, expect, {}


def _parse_set_order(args: argparse.Namespace) -> argparse.Namespace:
    words = list(args.words)
    groups: list[OrderGroup] = []
    refs: list[Ref] = []
    i = 0

    def take(group_vault: str, stop: Callable[[str], bool]) -> list[tuple[str, str]]:
        nonlocal i
        taken = []
        while i < len(words) and not stop(words[i]):
            ref = parse_ref(words[i])
            if ref.vault != group_vault:
                raise Refused(f"{ref.text} is not in vault {group_vault!r}; every REF of a group must be in its vault")
            refs.append(ref)
            taken.append(ref.key)
            i += 1
        return taken

    while i < len(words):
        vault = parse_vault(words[i])
        if i + 1 >= len(words) or words[i + 1] != "was":
            raise Refused(f"expected 'was' after vault {vault!r}")
        i += 2
        was = take(vault, lambda w: w == "now")
        if i >= len(words):
            raise Refused(f"vault {vault!r} has no 'now' list")
        i += 1
        now = take(vault, lambda w: "/" not in w)
        if not was or not now:
            raise Refused(f"vault {vault!r} needs at least one REF after both 'was' and 'now'")
        if len(set(was)) != len(was):
            raise Refused(f"the 'was' list for {vault!r} names an entry more than once")
        if any(g.vault == vault for g in groups):
            raise Refused(f"vault {vault!r} is named more than once")
        groups.append(OrderGroup(vault, was, now))
    return argparse.Namespace(groups=groups, refs=refs)


def _refs(values: Sequence[str]) -> list[Ref]:
    return [parse_ref(v) for v in values]


def _parse_add(args: argparse.Namespace) -> argparse.Namespace:
    if args.note and len(args.refs) != 1:
        raise Usage(f"add --note: expected exactly one REF after --, got {len(args.refs)} value(s)")
    refs = _refs(args.refs)
    note, refusal = None, None
    if args.note:
        try:
            note = _judged_note(_read_stdin_text(), refs[0])
        except NoteRefused as e:
            refusal = e
    anchor = parse_ref(args.before or args.after) if (args.before or args.after) else None
    if anchor is not None and any(r.vault != anchor.vault for r in refs):
        raise Refused(f"{anchor.text} is in vault {anchor.vault!r}; every REF must be in the same vault")
    where = "before" if args.before else "after" if args.after else "top" if args.top else "bottom"
    return argparse.Namespace(refs=refs, anchor=anchor, where=where, note=note, note_refusal=refusal)


def _parse_refs(args: argparse.Namespace) -> argparse.Namespace:
    return argparse.Namespace(refs=_refs(args.refs))


def _parse_attach(args: argparse.Namespace) -> argparse.Namespace:
    return argparse.Namespace(ref=parse_ref(args.ref), workspace=parse_workspace(args.workspace))


def _parse_detach(args: argparse.Namespace) -> argparse.Namespace:
    return argparse.Namespace(ref=parse_ref(args.ref))


def _refs_of(p: argparse.Namespace) -> list[Ref]:
    refs = list(getattr(p, "refs", [])) or [p.ref]
    anchor = getattr(p, "anchor", None)
    return refs + ([anchor] if anchor else [])


def _finished(looked: Looked, vault: str, key: pipeline.Key) -> bool:
    found = looked.get((vault, key))
    return found is not None and found.finished


def _refuse_cycles(lists: Lists) -> None:
    for vault, lst in lists.items():
        cycle = ranking.find_cycle(lst.entries)
        if cycle is not None:
            raise VaultCycle(vault, cycle)


def _drop_dangling(lists: Lists) -> tuple[Lists, list[dict], list[pipeline.Expectation]]:
    """Drop every stored dependency on an entry that is not in its list; report each one."""
    out = dict(lists)
    notes: list[dict] = []
    expect = []
    for vault, lst in lists.items():
        keys = set(_keys(lst))
        stripped, dropped = _strip_dependencies(lst, lambda d, keys=keys: d not in keys)
        if dropped:
            out[vault] = stripped
            notes += [{"ref": ref_text(vault, holder), "status": "dependency-dropped",
                       "dependency": ref_text(vault, d)} for holder, gone in dropped.items() for d in gone]
            expect.append(pipeline.Expectation(vault, dependencies={h: ((), g) for h, g in dropped.items()}))
    return out, notes, expect


def _asked(name: str, p: argparse.Namespace, vault: str, before: DocketList) -> pipeline.Key | None:
    """The entry the caller asked to place in `vault`: it keeps its place when the rule is kept. With several,
    the first (an added entry in the order given, a moved one in list order)."""
    if name == "add":
        present = set(_keys(before))
        fresh = [r.key for r in p.refs if r.vault == vault and r.key not in present]
        return fresh[0] if fresh else None
    if name == "top":
        wanted = {r.key for r in p.refs if r.vault == vault}
        return next((e.key for e in before.entries if e.key in wanted), None)
    if name == "depend":
        return p.dependent.key
    if name in ("attach", "detach", "move"):
        return p.ref.key
    return None


def _with(result: Result, notes: list[dict], expect: list[pipeline.Expectation]) -> Result:
    lists, entries, expected, extra = result
    return lists, [*entries, *notes], [*expected, *expect], extra


def _exempt(expect: list[pipeline.Expectation], vault: str, carried: Sequence[pipeline.Key],
            closed: Mapping[pipeline.Key, frozenset[pipeline.Key]],
            order: Sequence[pipeline.Key]) -> list[pipeline.Expectation]:
    """The operation's own ordering expectations hold of every entry it did not have to carry or keep above an
    entry that waits on it: what a moved entry waits on and that sits above it in `order`, the result."""
    pos = {k: i for i, k in enumerate(order)}

    def trimmed(first: Sequence[pipeline.Key], second: Sequence[pipeline.Key]) -> tuple[list, list]:
        held = set(carried).union(*({w for w in closed[k] if pos[w] < pos[k]} for k in first))
        return [k for k in first if k not in held], [k for k in second if k not in held]

    return [dataclasses.replace(x, precede=[trimmed(a, b) for a, b in x.precede]) if x.vault == vault else x
            for x in expect]


def _keep_the_rule(name: str, p: argparse.Namespace, before: Lists, result: Result, looked: Looked) -> Result:
    """The one settle step every change command goes through, after its own operation. A list with an entry
    above an unfinished entry it waits on (the operation made it so, or it was read that way) is put right by
    raising what is waited on, the asked entry keeping its place; each entry carried is reported
    `moved-by-dependency` after the command's own entries. A set-order is validated instead, never repaired.
    undepend, note and unnote move nothing. Unfinished is every entry whose record `looked` did not find finished."""
    after, entries, expect, extra = result
    if name in _MOVES_NOTHING:
        return result
    out = dict(after)
    entries = list(entries)
    expect = list(expect)
    unknown: list[str] = []
    out_of_order: list[tuple[str, str]] = []
    for vault, lst in after.items():
        unfinished = {e.key for e in lst.entries if not _finished(looked, vault, e.key)}
        if name == "set-order":
            out_of_order += [(ref_text(vault, a), ref_text(vault, b))
                             for a, b in ranking.out_of_order(lst.entries, unfinished)]
            continue
        asked = _asked(name, p, vault, before[vault])
        try:
            if name == "move":
                placement = place_move(p.where, lst.entries, unfinished, p.ref.key, p.anchor.key)
            else:
                placement = ranking.settle(lst.entries, unfinished, asked, read=before[vault].entries)
        except ranking.CycleError as exc:
            proposed = [(p.dependent.key, t.key) for t in p.targets] if name == "depend" else []
            raise VaultCycle(vault, exc.cycle, proposed) from exc
        by_key = {e.key: e for e in lst.entries}
        out[vault] = DocketList(tuple(by_key[k] for k in placement.order))
        closed = ranking.closures(lst.entries)
        expect = _exempt(expect, vault, placement.carried, closed, placement.order)
        if name == "move":
            status, pinned = move_outcome(vault, p, lst.entries, unfinished, placement)
            entries.insert(0, status)
            expect.append(pinned)
        waited_on = set().union(*closed.values())
        for k in placement.carried:
            entries.append({"ref": ref_text(vault, k), "status": "moved-by-dependency"})
            rests_on = k if k in waited_on else asked
            if rests_on is not None and ((vault, rests_on) not in looked or looked[(vault, rests_on)].unknown):
                unknown.append(ref_text(vault, k))
        if asked is not None:
            waited = closed.get(asked, frozenset()) & unfinished
            if waited:
                expect.append(pipeline.Expectation(vault, precede=[(sorted(waited), [asked])]))
    if out_of_order:
        raise OutOfOrder(out_of_order)
    extra = dict(extra)
    if unknown:
        extra["status_warning"] = unknown
    return out, entries, expect, extra


def _prepare(name: str, p: argparse.Namespace, touched: Sequence[str], runner: Runner,
             clock: Callable[[], float]) -> Callable[[Store], Looked]:
    """Look up, after the pre-sync and before the lock, the record status of every entry some entry waits on
    in a touched list, the target of a new dependency included. Nothing is looked up for a list that holds no
    dependency, nor for undepend, note, unnote or a depend that adds nothing, nor for a change that cannot
    reorder (remove, attach, detach) of a list already in order with every entry taken as unfinished."""
    if name in _MOVES_NOTHING:
        return lambda _store: {}

    def prepare(store: Store) -> Looked:
        wanted: list[tuple[str, pipeline.Key]] = []
        for vault in touched:
            entries = store.read_list(vault).entries
            keys = {e.key for e in entries}
            targets = [d for e in entries for d in e.depends_on if d in keys]
            reorders = name in ("add", "top", "set-order", "move")
            if name == "depend":
                dependent = next((e for e in entries if e.key == p.dependent.key), None)
                new = [t.key for t in p.targets if dependent and t.key in keys and t.key not in dependent.depends_on]
                if not new:
                    continue
                targets = new + targets
                reorders = True
            if targets and (reorders or ranking.out_of_order(entries, keys)):
                wanted += [(vault, k) for k in dict.fromkeys(targets)]
        if not wanted:
            return {}
        resolver = Resolver(runner, LOOKUP_BUDGET_SECONDS, LOOKUP_CAP, clock)
        return {(vault, key): resolver.lookup(vault, key) for vault, key in wanted}

    return prepare


def _entry_count(lists: Lists, touched: Sequence[str]) -> dict[str, int]:
    return {v: len(lists[v].entries) for v in touched}


_MESSAGES = {
    pipeline.SAVED: "Saved and synced.",
    pipeline.UNCHANGED: "Nothing changed.",
    pipeline.SAVED_NOT_SYNCED: "Saved on this host, but not synced to the remote; run docket again or lore sync.",
    pipeline.LOST_TO_REMOTE: "The change did not survive the sync because another writer changed the same list; "
                             "the list now stands as shown.",
}


def _execute(name: str, args: argparse.Namespace, runner: Runner, store_kwargs: dict[str, Any],
             lookup_runner: Runner, lookup_clock: Callable[[], float]) -> int:
    parse, op = _OPS[name]
    doc: dict[str, Any] = {"command": name}
    try:
        parsed = parse(args)
        if name in _DEPENDENCY_COMMANDS:
            doc["dependent"] = parsed.dependent.text
            _require_one_vault(parsed)
        touched = list(dict.fromkeys(r.vault for r in _refs_of(parsed)))
        vaults = configured_vaults(runner)
        require_configured(vaults, touched)
        if name == "add":
            for ref in parsed.refs:
                check_kind(runner, ref)
        store = Store(vaults.default_path, **store_kwargs)

        prepare = _prepare(name, parsed, touched, lookup_runner, lookup_clock)

        def apply(s: Store, looked: Looked) -> pipeline.Applied:
            current = {v: s.read_list(v) for v in touched}
            if name not in _MOVES_NOTHING:
                _refuse_cycles(current)
            cleaned, notes, dropped = _drop_dangling(current)
            result = op(cleaned, parsed)
            if (name in _DEPENDENCY_COMMANDS or name in _NOTE_COMMANDS) and result[0] == cleaned:
                after, entries, expect, extra = current, result[1], [], result[3]
            else:
                after, entries, expect, extra = _keep_the_rule(
                    name, parsed, cleaned, _with(result, notes, dropped), looked)
            todo = [v for v in touched if after[v] != current[v]]
            for n, vault in enumerate(todo):
                try:
                    s.update_list(vault, lambda _c, new=after[vault]: new)
                except (OSError, StoreError) as exc:
                    if n:
                        raise PartialWrite(todo[:n], todo[n:], exc) from exc
                    if isinstance(exc, StoreError):
                        raise
                    raise StoreError(f"cannot write {vault}: {exc.strerror or exc}") from exc
            changed = bool(todo)
            return pipeline.Applied(changed, entries, {v: after[v] for v in touched}, expect, extra)

        report = pipeline.run_pipeline(runner, store, vaults.default_name, apply, prepare)
        doc.update(_result(report, report.outcome, _entry_count(report.lists, touched)))
        if report.outcome == pipeline.LOST_TO_REMOTE:
            with_notes = name in _NOTE_COMMANDS or (name == "add" and args.note)
            doc["lists"] = {v: [_listed(e, with_notes) for e in lst.entries] for v, lst in report.lists.items()}
    except OutOfOrder as exc:
        doc.update(_refused(exc))
        doc["out_of_order"] = [{"ref": a, "waits_on": b} for a, b in exc.pairs]
    except Refused as exc:
        doc.update(_refused(exc))
        if isinstance(exc, StaleOrder):
            doc["stale"] = exc.vaults
        doc.update(getattr(exc, "extra", {}))
    except Usage as exc:
        print(f"docket: {exc}", file=sys.stderr)
        return USAGE_EXIT
    except VaultCycle as exc:
        doc.update(_refused(exc))
        doc["cycle"] = [ref_text(exc.vault, key) for key in exc.cycle]
    except PartialWrite as exc:
        doc.update(outcome=PARTIAL, message=str(exc), entries=[], entry_count={}, written=exc.written,
                   not_written=exc.not_written)
    except (UnreadableListError, ListTooLargeError, UnsafeNameError) as exc:
        doc.update(_refused(exc))
    return _emit(doc)


def _listed(entry: Entry, with_notes: bool) -> dict:
    """An entry of a lost-to-remote `lists`; only note, unnote and add --note results carry note text."""
    doc = entry_doc(entry)
    if not with_notes:
        doc.pop("note", None)
    return doc


def _result(report: pipeline.Report, outcome: str, entry_count: dict[str, int], **extra: Any) -> dict[str, Any]:
    doc: dict[str, Any] = dict(outcome=outcome, message=_MESSAGES[outcome], entries=report.applied.entries,
                               entry_count=entry_count, **extra)
    if report.sync_warning:
        doc["sync_warning"] = report.sync_warning
    doc.update(report.applied.extra)
    return doc


def _refused(exc: Exception) -> dict[str, Any]:
    entries = exc.entries if isinstance(exc, Refused) else []
    return dict(outcome=pipeline.REFUSED, message=str(exc), entries=entries, entry_count={})


def _emit(doc: dict[str, Any]) -> int:
    print(json.dumps(doc, indent=2))
    return EXIT_CODES[doc["outcome"]]


def _execute_vault_order(args: argparse.Namespace, runner: Runner, store_kwargs: dict[str, Any]) -> int:
    doc: dict[str, Any] = {"command": "vault-order"}
    try:
        names = [parse_vault(v) for v in args.vaults]
        if len(set(names)) != len(names):
            raise Refused("a vault is named more than once")
        vaults = configured_vaults(runner)
        require_configured(vaults, names)
        store = Store(vaults.default_path, **store_kwargs)

        def apply(s: Store) -> pipeline.Applied:
            try:
                change = s.update_order(lambda _current: names)
            except OSError as exc:
                raise StoreError(f"cannot write the vault order: {exc.strerror or exc}") from exc
            return pipeline.Applied(change.changed, [{"ref": n, "status": "stored"} for n in names], {})

        report = pipeline.run_pipeline(runner, store, vaults.default_name, apply)
        outcome = report.outcome
        extra: dict[str, Any] = {}
        try:
            with store.locked():
                stands = list(store.read_order())
                extra["order"] = store.effective_order()
        except (OSError, StoreError) as exc:
            if outcome in (pipeline.SAVED, pipeline.SAVED_NOT_SYNCED):
                outcome = pipeline.SAVED_NOT_SYNCED
            note = f"could not re-read the stored order after the sync: {exc}"
            report.sync_warning = f"{report.sync_warning}; {note}" if report.sync_warning else note
        else:
            if outcome in (pipeline.SAVED, pipeline.SAVED_NOT_SYNCED) and stands != names:
                outcome = pipeline.LOST_TO_REMOTE
        doc.update(_result(report, outcome, {}, **extra))
    except (Refused, UnreadableListError, UnsafeNameError) as exc:
        doc.update(_refused(exc))
    return _emit(doc)


def _values(parser: argparse.ArgumentParser, dest: str = "refs", metavar: str = "REF") -> None:
    parser.add_argument(dest, nargs="+", metavar=metavar, help="values, after --")


def _add_arguments(parser: argparse.ArgumentParser) -> None:
    where = parser.add_mutually_exclusive_group()
    where.add_argument("--top", action="store_true", help="add at the top instead of the bottom")
    where.add_argument("--before", metavar="REF", help="add just before this entry")
    where.add_argument("--after", metavar="REF", help="add just after this entry")
    parser.add_argument("--note", action="store_true", help="read the entry's note TEXT from stdin")
    _values(parser)


def _words(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("words", nargs="+", metavar="WORD",
                        help="<vault> was <REF...> now <REF...>, repeated per vault; after --")


def _vault_order_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("vaults", nargs="+", metavar="VAULT", help="vault names in the order wanted, after --")


def _attach_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("ref", metavar="REF")
    parser.add_argument("workspace", metavar="GROUP/SLUG")


def _move_arguments(parser: argparse.ArgumentParser) -> None:
    where = parser.add_mutually_exclusive_group(required=True)
    where.add_argument("--before", metavar="REF", help="place the entry directly before this entry")
    where.add_argument("--after", metavar="REF", help="place the entry directly after this entry")
    parser.add_argument("ref", metavar="REF", help="the entry to move, after --")


def _note_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--expect", action="store_true", help="the stored note must equal EXPECTED")
    parser.add_argument("--expect-none", action="store_true", help="the entry must have no stored note")
    parser.add_argument("values", nargs=argparse.REMAINDER, metavar="-- REF [EXPECTED] [TEXT]",
                        help="the values, read verbatim after --")


def _set_note_arguments(parser: argparse.ArgumentParser) -> None:
    _note_arguments(parser)
    parser.add_argument("--stdin", action="store_true", help="read TEXT from stdin instead of the last value")


def _detach_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("ref", metavar="REF")


_OPS: dict[str, tuple[Callable[[argparse.Namespace], argparse.Namespace], Callable[..., Result]]] = {
    "add": (_parse_add, _add),
    "remove": (_parse_refs, _remove),
    "top": (_parse_refs, _top),
    "depend": (_parse_dependency, _depend),
    "undepend": (_parse_dependency, _undepend),
    "attach": (_parse_attach, _attach),
    "detach": (_parse_detach, _detach),
    "set-order": (_parse_set_order, _set_order),
    "move": (_parse_move, _move),
    "note": (_parse_note, _note),
    "unnote": (_parse_unnote, _note),
}

_HELP = {
    "add": "Add records to the docket (bottom by default); prints a JSON result.",
    "remove": "Remove entries from the docket; prints a JSON result.",
    "top": "Move entries to the top of their vault's list; prints a JSON result.",
    "depend": "Make the first REF depend on each following REF; prints a JSON result.",
    "undepend": "Remove the first REF's dependency on each following REF; prints a JSON result.",
    "attach": "Attach a camp workspace GROUP/SLUG to an entry; prints a JSON result.",
    "detach": "Detach an entry's workspace; prints a JSON result.",
    "set-order": "Reorder whole lists, refused if any moved since read; prints a JSON result.",
    "move": "Move an entry directly before or after another entry of its vault's list; prints a JSON result.",
    "vault-order": "Store the order of the vaults; prints a JSON result.",
    "note": "Set an entry's note (empty text clears it); prints a JSON result.",
    "unnote": "Clear an entry's note; prints a JSON result.",
}

_ARGUMENTS: dict[str, Callable[[argparse.ArgumentParser], None]] = {
    "add": _add_arguments,
    "remove": _values,
    "top": _values,
    "depend": _values,
    "undepend": _values,
    "attach": _attach_arguments,
    "detach": _detach_arguments,
    "set-order": _words,
    "move": _move_arguments,
    "note": _set_note_arguments,
    "unnote": _note_arguments,
    "vault-order": _vault_order_arguments,
}


def make_commands(runner: Runner = default_runner, lookup_clock: Callable[[], float] = time.monotonic,
                  **store_kwargs: Any) -> dict[str, Any]:
    """The change commands as a name -> `docket.cli.Command` table, reaching lore and git through `runner`."""
    from docket.cli import Command

    lookup_runner = _timed_runner(LOOKUP_TIMEOUT_SECONDS) if runner is default_runner else runner

    def build(name: str) -> Any:
        return Command(_HELP[name], _ARGUMENTS[name],
                       lambda args, name=name: _execute(name, args, runner, store_kwargs, lookup_runner,
                                                        lookup_clock))

    commands = {name: build(name) for name in _OPS}
    commands["vault-order"] = Command(_HELP["vault-order"], _ARGUMENTS["vault-order"],
                                      lambda args: _execute_vault_order(args, runner, store_kwargs))
    return commands
