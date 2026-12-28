"""Derived SQLite + FTS5 index for the lore vault.

This module provisions and maintains a **derived** global index of lore records
at ``state_dir("lore")/index.sqlite`` (WAL mode, created on first use). It is the
authoritative index store the KQL ``search`` facade reads — scalar facets
for ``WHERE`` predicates, ``record_facet`` membership edges for alias queries, and
a populated ``record_fts`` virtual table for full-text ``MATCH`` + BM25 ranking.

**Text-wins / index-derived posture:**
The git-tracked text files (``<kind>/<name>.md`` + ``<kind>/<name>.json``) are the
source of truth. The index is a cached projection — never the write target, always
rebuildable via ``rebuild(vaults, conn)``. On any partial failure the text already
on disk wins; ``lore reindex`` reconstructs the index from the vault tree.

**Schema.** Because the index is derived and ``rebuild``-able, a schema upgrade
**drops + recreates** the table rather than ALTERing — at zero
migration cost (``reindex`` repopulates):

- ``records`` — ``id TEXT PRIMARY KEY`` (``"<vault>/<kind>/<name>"``); ``vault/kind/
  name`` (``UNIQUE``); ``title/status`` NOT NULL; ``team/suite/product/repo``; the
  ISO dates; ``shared INTEGER NOT NULL`` with a **``CHECK (shared IN (0, 1))``**
  constraint so a bad trust value fails at ingest rather than silently emitting
  untrusted content unfenced; ``src_mtime REAL NOT NULL`` /
  ``src_size INTEGER NOT NULL`` for drift detection. **There is no ``body`` column** —
  body text lives only in the markdown file and is fed into ``record_fts.body``.
- ``record_facet(id REFERENCES records(id) ON DELETE CASCADE, facet, value)`` +
  ``idx_facet`` — list-valued facets, one row per value (``keywords``,
  ``related-<kind>``, ``related-phases``, ``related-files-or-folders``,
  ``related-urls``, ``supersedes``). The sidecar's nested ``related`` map flattens to
  forward ``facet='related-<kind>', value=<target name>`` rows; reverse rows are
  materialized in ``reindex`` pass 2. The top-level ``supersedes`` list (each entry a
  ``<kind>/<name>`` reference) indexes forward the same way as any other list facet;
  its reverse edge is materialized in ``reindex`` pass 2 too, but under the
  DIFFERENT facet name ``superseded-by`` (asymmetric — unlike ``related``'s
  same-name mirror, ``superseded-by:<id>`` finds what ``<id>`` supersedes, not what
  supersedes ``<id>``).
- ``record_labels(id REFERENCES records(id) ON DELETE CASCADE, key, value)`` +
  ``idx_labels`` — the indexed ``labels`` sidecar map, one row per ``(key, value)``
  pair. Unlike ``record_facet``/``record_fts``, this table uses **FK
  ``ON DELETE CASCADE``**, so ``_delete_projection`` needs no manual cleanup — the
  ``records`` delete clears the linked label rows (relies on ``PRAGMA
  foreign_keys=ON``). The ``annotations`` sidecar map is free-form and **not**
  projected into any index table.
- ``record_summary(id PRIMARY KEY REFERENCES records(id) ON DELETE CASCADE,
  created_by, updated_by, parent)`` — the scalar sidecar fields a list view shows
  that ``records`` has no column for, one row per record, NULL where the sidecar
  has none. It is a table of its own rather than new ``records`` columns because
  provisioning creates missing schema objects on open but never alters an existing
  table: an index built before this table existed gains it, empty, on its next
  open, and ``reindex`` fills it. Its list-valued companions, ``depends-on`` and
  ``child-order``, are forward ``record_facet`` rows like ``keywords``, kept in
  sidecar order. Together with ``records``,
  ``record_labels`` and the ``keywords`` facet, these let ``search --json``
  answer every summary field without opening a record file.
- ``record_link(id REFERENCES records(id) ON DELETE CASCADE, type, target_kind,
  target_name)`` + ``idx_link`` — every reference the record makes to another
  record, one row per (type, target): ``related``, ``supersedes``, ``depends_on``,
  ``parent`` and ``wikilink`` (a ``[[...]]`` in the body, outside code). Read by the
  one reference reader the health checks use, so the index and a link check agree
  on what a link is. ``target_kind`` is NULL for a bare name that pins no kind; which
  record a row points at depends on what else exists, so it is worked out when asked
  (``links_into``), never stored. **Forward rows only, on every write and in
  ``rebuild`` alike** — unlike ``record_facet``, whose ``related-<kind>`` rows also
  hold reindex's reverse edges and so cannot say which side made the link. An index
  built before this table existed gains it, empty, on its next open, and
  ``reindex`` fills it.
- ``record_fts`` — a **populated** ``fts5(title, keywords, body,
  tokenize='unicode61 remove_diacritics 2')`` table with **NO ``content=`` option**
  ``records`` has no ``body``/``keywords`` column, so
  external-content ``'rebuild'`` cannot read them; the indexer fills the table
  directly via ``INSERT INTO record_fts(rowid, title, keywords, body)`` where
  ``rowid`` aliases ``records.rowid``, ``keywords`` is the joined keyword values, and
  ``body`` is read from the record's ``.md`` file. ``'rebuild'`` is never called.
  ``bm25(record_fts, 3.0, 2.0, 1.0)`` maps weights positionally to title/keywords/body.

**MANDATORY — FK enforcement.** SQLite defaults ``PRAGMA
foreign_keys`` to OFF and does NOT persist it in the file, so ``open_index`` issues
``PRAGMA foreign_keys = ON`` on **every** connection it opens. Without it, the
``record_facet`` FK guard and ``ON DELETE CASCADE`` silently no-op.

**Invariants:**
- ``records.id`` is the primary key (``"<vault>/<kind>/<name>"``); the shared
  projection is idempotent — re-projecting a key replaces its row, forward facets,
  and FTS row in place.
- ``rebuild`` drops all rows and repopulates in a single two-pass transaction —
  the recovery path after any drift between disk and index.
- The shared projection (``_project_record``) is used by **both** the
  ``update_index`` write seam (via ``upsert_row``) and ``rebuild``: it writes the
  scalar columns, the forward ``record_facet`` rows, and the FTS row. Reverse facet
  rows are a ``reindex``-only, two-pass property.
- ``reindex`` pass 1 inserts ALL ``records`` rows across ALL vaults + forward
  facets + FTS; pass 2 inserts **reverse** ``record_facet`` edges. The FK
  ``record_facet.id REFERENCES records(id)`` is satisfied because every record row
  exists before any facet row (incl. cross-vault reverse targets ingested in a later
  vault). Reverse edges make ``related``/alias membership symmetric. The incremental
  ``update_index`` path emits **forward** edges only; full reverse symmetry is a
  documented ``reindex``-only gap — safe because the index is derived.
- ``shared`` is ``0`` (trusted, unfenced) for the user's own/owned vault and
  ``1`` (untrusted/shared — must be fenced by ``search``) otherwise. The config
  source: ``rebuild`` takes ``shared_roots`` (the set of resolved root paths
  ``config.json`` marks ``shared: true``) and derives ``shared=1`` iff the vault's
  root is in that set; when ``shared_roots`` is ``None`` it falls back to the
  owned-vault heuristic (first vault — or ``owned_vault`` — is ``shared=0``, rest
  ``1``) for vanilla no-config usage. The incremental ``upsert_row`` write path is
  passed the resolved vault's ``shared`` by ``record_store`` (default ``0``). The
  column shape (``shared`` 0/1) and the ``search`` classification are unchanged.
- ``delete_row`` removes the ``records`` row (CASCADE clears its facets) and the
  matching ``record_fts`` row; a missing key is a silent no-op (never raises).

**Concurrency.** This is ONE global database shared by every vault, so the
per-vault write lock (``lore.locking``) does NOT serialize writers in different
vaults — they meet here. Two hardenings make that safe, and both are load-bearing
(without them, concurrent first-writers in different vaults fail immediately with
``sqlite3.OperationalError: database is locked``):

1. An explicit busy timeout on every connection (``timeout=`` plus ``PRAGMA
   busy_timeout``), rather than relying on the driver default.
2. Provisioning (the ``CREATE … IF NOT EXISTS`` DDL) runs only when the schema is
   actually absent, and then under a ``BEGIN IMMEDIATE`` retry loop: DDL run
   inside an implicitly-begun deferred transaction hits an un-retryable
   lock-upgrade path that the busy handler never sees.

   The ``journal_mode=WAL`` switch is NOT gated on provisioning — it is attempted
   on every open (only when the pragma read says the file is not already WAL), so
   an index that carries the schema but a rollback journal is upgraded rather than
   left that way forever. It needs a brief exclusive lock and returns
   ``SQLITE_BUSY`` *without* consulting the busy handler, so a contended attempt
   is tolerated and retried by the next open.
"""

from __future__ import annotations

import json
import random
import re
import sqlite3
import time
from pathlib import Path
from typing import Any

from ..health.model import ScannedRecord
from ..health.references import resolved_references
from ..record.model import _is_reserved_label_key

#: Busy timeout for every index connection. Generous on purpose: a writer waiting
#: on a peer in another vault must queue, never fail.
#:
#: The bound this does NOT remove: session captures take only their session-key
#: flock, so they are outside ``reindex``'s all-vault acquisition and rely on this
#: timeout alone to survive a rebuild's SQLite write lock. A rebuild that runs
#: longer than the timeout still surfaces ``database is locked`` to ``lore session
#: candidate`` — improved from SQLite's 5s default, not eliminated.
BUSY_TIMEOUT_SECONDS = 30.0

#: Wall-clock budget for the provisioning retry loop (see the module docstring).
_PROVISION_DEADLINE_SECONDS = 30.0

# ---------------------------------------------------------------------------
# Index path resolver
# ---------------------------------------------------------------------------


def _resolve_index_path(env: dict[str, str] | None = None) -> Path:
    """Return the canonical path for the SQLite index.

    Uses the same lazy-import resolver pattern as other path helpers in this
    module, substituting ``"index.sqlite"`` for the resolved state path.
    Catches ``(ImportError, SystemExit)`` so the fallback fires on any import failure.

    Args:
        env: Optional environment dict (for test isolation via XDG_STATE_HOME).
             When None, ``os.environ`` is used.
    """
    try:
        import _bootstrap

        _bootstrap.ensure_trailhead_importable()
        import trailhead.paths as _paths

        if env is not None:
            return _paths.state_dir("lore", env=env) / "index.sqlite"
        return _paths.state_dir("lore") / "index.sqlite"
    except (ImportError, SystemExit):
        # Fallback: use ~/.local/state/lore/index.sqlite
        base = Path(env.get("XDG_STATE_HOME", "")) if env else None
        if base and base.is_absolute():
            return base / "lore" / "index.sqlite"
        return Path.home() / ".local" / "state" / "lore" / "index.sqlite"


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

_DDL = """\
CREATE TABLE IF NOT EXISTS records (
    id              TEXT PRIMARY KEY,
    vault           TEXT NOT NULL,
    kind            TEXT NOT NULL,
    name            TEXT NOT NULL,
    title           TEXT NOT NULL,
    status          TEXT NOT NULL,
    team            TEXT,
    suite           TEXT,
    product         TEXT,
    repo            TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    last_referenced_at TEXT,
    shared          INTEGER NOT NULL CHECK (shared IN (0, 1)),
    src_mtime       REAL NOT NULL,
    src_size        INTEGER NOT NULL,
    UNIQUE (vault, kind, name)
);

CREATE TABLE IF NOT EXISTS record_facet (
    id      TEXT NOT NULL REFERENCES records(id) ON DELETE CASCADE,
    facet   TEXT NOT NULL,
    value   TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_facet ON record_facet(facet, value);

CREATE TABLE IF NOT EXISTS record_labels (
    id      TEXT NOT NULL REFERENCES records(id) ON DELETE CASCADE,
    key     TEXT NOT NULL,
    value   TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_labels ON record_labels(key, value);

CREATE TABLE IF NOT EXISTS record_summary (
    id          TEXT PRIMARY KEY REFERENCES records(id) ON DELETE CASCADE,
    created_by  TEXT,
    updated_by  TEXT,
    parent      TEXT
);

CREATE TABLE IF NOT EXISTS record_link (
    id          TEXT NOT NULL REFERENCES records(id) ON DELETE CASCADE,
    type        TEXT NOT NULL,
    target_kind TEXT,
    target_name TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_link ON record_link(target_name);

CREATE VIRTUAL TABLE IF NOT EXISTS record_fts USING fts5(
    title, keywords, body,
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TABLE IF NOT EXISTS index_meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""

# The same DDL as individual statements, so provisioning can run them inside one
# explicit ``BEGIN IMMEDIATE`` transaction — ``executescript`` cannot, because it
# issues a COMMIT before executing. No statement contains a literal ``;``.
_DDL_STATEMENTS: tuple[str, ...] = tuple(
    s.strip() for s in _DDL.split(";") if s.strip()
)

# Every schema object the DDL creates, DERIVED from the DDL rather than restated —
# ``_schema_is_provisioned`` compares against this, so a table added above is
# covered by the provisioning check automatically instead of silently escaping it.
_SCHEMA_OBJECTS: frozenset[str] = frozenset(
    re.findall(r"IF NOT EXISTS\s+(\w+)", _DDL)
)

# The forward list-valued facets and the sidecar keys / facet names they project to.
# ``related`` (the nested kind -> [names] map) is handled separately. ``supersedes``
# is a top-level ``list[str]`` of ``<kind>/<name>`` references, indexed forward like
# any other list facet; its reverse edge (``superseded-by``, under a DIFFERENT facet
# name — asymmetric, unlike ``related``'s same-name mirror) is materialized only in
# ``reindex`` pass 2, same reindex-only gap as the ``related-<kind>`` reverse edges.
_LIST_FACETS: tuple[tuple[str, str], ...] = (
    ("keywords", "keywords"),
    ("related-phases", "related-phases"),
    ("related-files-or-folders", "related-files-or-folders"),
    ("related-urls", "related-urls"),
    ("supersedes", "supersedes"),
    ("depends-on", "depends-on"),
    ("child-order", "child-order"),
)

#: Every link type ``record_link`` holds, in the order a reader lists them.
LINK_TYPES: tuple[str, ...] = ("related", "supersedes", "wikilink", "depends_on", "parent")

# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def open_index(env: dict[str, str] | None = None) -> sqlite3.Connection:
    """Open (creating on first use) the global lore index in WAL mode.

    The database is created at ``state_dir("lore")/index.sqlite``, honoring a
    ``XDG_STATE_HOME`` override injected via ``env`` for test isolation — no
    ``os.environ`` mutation.

    Issues ``PRAGMA foreign_keys = ON`` (MANDATORY — see module docstring) and
    provisions the realized ``records`` + ``record_facet`` + ``idx_facet`` +
    ``record_fts`` schema. The caller is responsible for ``conn.commit()`` and
    ``conn.close()``.

    Concurrency-safe against writers in OTHER vaults, which share this one
    database and are not covered by the per-vault write lock: the connection
    carries an explicit busy timeout, and provisioning is skipped when the schema
    is already present and retried under ``BEGIN IMMEDIATE`` when it is not (see
    the module docstring's Concurrency section).
    """
    index_path = _resolve_index_path(env=env)
    index_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(index_path), timeout=BUSY_TIMEOUT_SECONDS)
    conn.execute(f"PRAGMA busy_timeout = {int(BUSY_TIMEOUT_SECONDS * 1000)}")
    conn.execute("PRAGMA foreign_keys = ON")
    _ensure_wal(conn)
    _provision(conn)
    return conn


def _ensure_wal(conn: sqlite3.Connection) -> None:
    """Put the index in WAL mode, on EVERY open — not only when provisioning.

    Gating this on provisioning would leave an index that already carries the
    schema but a rollback journal (created by an older lore, or reverted by hand)
    in that mode for the life of the file — and WAL is what lets a reader work
    while another vault's writer holds the write lock.

    Reading the pragma first keeps the common case a no-op: the switch takes a
    brief exclusive lock, so it is attempted only when it would change something.
    A concurrent holder making that attempt fail is tolerated — the mode is a
    performance property, not a correctness one, and the next open retries.
    """
    if conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal":
        return
    try:
        conn.execute("PRAGMA journal_mode=WAL")
    except sqlite3.OperationalError as exc:
        if not _is_busy(exc):
            raise


def _is_busy(exc: sqlite3.OperationalError) -> bool:
    """True for SQLite's lock-contention errors (``database is locked``/``busy``)."""
    message = str(exc).lower()
    return "locked" in message or "busy" in message


def _schema_is_provisioned(conn: sqlite3.Connection) -> bool:
    """True when every schema object the DDL creates already exists.

    A pure read, so it never contends with a concurrent writer in WAL mode — and
    it is what lets the common case skip the write-locking DDL entirely.
    """
    placeholders = ",".join("?" * len(_SCHEMA_OBJECTS))
    names = sorted(_SCHEMA_OBJECTS)
    present = {
        row[0]
        for row in conn.execute(
            f"SELECT name FROM sqlite_master WHERE name IN ({placeholders})", names
        )
    }
    return present == _SCHEMA_OBJECTS


def _provision(conn: sqlite3.Connection) -> None:
    """Create the schema, tolerating concurrent provisioners.

    The DDL takes an exclusive lock that SQLite's busy handler does not cover
    (see the module docstring), so it runs under an explicit retry-with-backoff
    loop, and is skipped outright once the schema is in place. WAL is set by
    :func:`_ensure_wal` on every open, independently of this.
    """
    if _schema_is_provisioned(conn):
        return

    deadline = time.monotonic() + _PROVISION_DEADLINE_SECONDS
    backoff = 0.01
    while True:
        try:
            # Statement-at-a-time under an explicit write transaction:
            # ``executescript`` would COMMIT the BEGIN IMMEDIATE out from under us.
            conn.execute("BEGIN IMMEDIATE")
            try:
                for statement in _DDL_STATEMENTS:
                    conn.execute(statement)
                conn.commit()
            except BaseException:
                conn.rollback()
                raise
            return
        except sqlite3.OperationalError as exc:
            if not _is_busy(exc) or time.monotonic() >= deadline:
                raise
            # Another process is provisioning; it may already have finished.
            if _schema_is_provisioned(conn):
                return
            time.sleep(backoff + random.random() * backoff)
            backoff = min(backoff * 2, 0.5)


def _record_id(vault: str, kind: str, name: str) -> str:
    """The canonical ``records.id`` for a key: ``"<vault>/<kind>/<name>"``."""
    return f"{vault}/{kind}/{name}"


def _delete_projection(conn: sqlite3.Connection, record_id: str) -> None:
    """Drop a record's row, its forward facets (via CASCADE), and its FTS row.

    The ``record_fts`` table is not FK-linked, so its row is removed explicitly by
    the ``records.rowid`` that aliases ``record_fts.rowid`` — before the ``records``
    row is deleted (after which the rowid is gone).
    """
    row = conn.execute("SELECT rowid FROM records WHERE id=?", (record_id,)).fetchone()
    if row is not None:
        conn.execute("DELETE FROM record_fts WHERE rowid=?", (row[0],))
    conn.execute("DELETE FROM records WHERE id=?", (record_id,))


def _project_record(
    conn: sqlite3.Connection,
    vault: str,
    kind: str,
    name: str,
    sidecar: dict[str, Any],
    body: str,
    shared: int,
    src_mtime: float,
    src_size: int,
) -> str:
    """Project one record into ``records`` + forward ``record_facet`` rows + FTS.

    The **shared projection** used by both ``upsert_row`` (the write seam) and
    ``rebuild`` pass 1. Idempotent: any existing projection for this id is
    dropped first, so re-projecting replaces the row, its forward facets, and its FTS
    row in place. Returns the ``records.id``.

    Reverse facet edges are NOT emitted here — they are a ``reindex``-only pass-2
    property.
    """
    record_id = _record_id(vault, kind, name)
    _delete_projection(conn, record_id)

    title = sidecar.get("title") or ""
    status = sidecar.get("status") or ""

    cur = conn.execute(
        """\
        INSERT INTO records (
            id, vault, kind, name, title, status,
            team, suite, product, repo,
            created_at, updated_at, last_referenced_at,
            shared, src_mtime, src_size
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            record_id,
            vault,
            kind,
            name,
            title,
            status,
            sidecar.get("team"),
            sidecar.get("suite"),
            sidecar.get("product"),
            sidecar.get("repo"),
            sidecar.get("created-at"),
            sidecar.get("updated-at"),
            sidecar.get("last-referenced-at"),
            shared,
            src_mtime,
            src_size,
        ),
    )
    rowid = cur.lastrowid

    # Forward list-valued facets (keywords / related-phases / files / urls).
    keywords: list[str] = []
    for sidecar_key, facet in _LIST_FACETS:
        values = sidecar.get(sidecar_key)
        if not isinstance(values, list):
            continue
        for value in values:
            if not isinstance(value, str):
                continue  # corrupt entry: skip it, not the whole record
            conn.execute(
                "INSERT INTO record_facet(id, facet, value) VALUES (?, ?, ?)",
                (record_id, facet, value),
            )
            if facet == "keywords":
                keywords.append(value)

    # Forward ``related`` edges: the nested ``kind -> [names]`` map flattens to
    # ``facet='related-<kind>', value=<target name>`` rows on the source record.
    related = sidecar.get("related")
    if isinstance(related, dict):
        for rel_kind, names in related.items():
            if not isinstance(names, list):
                continue
            for target_name in names:
                conn.execute(
                    "INSERT INTO record_facet(id, facet, value) VALUES (?, ?, ?)",
                    (record_id, f"related-{rel_kind}", target_name),
                )

    # Outbound links, by type. The reader names a related edge's field
    # ``related <kind>``; the kind is already the target's.
    # Reading a body for links means setting its code aside first, the dearest step
    # of a rebuild, so a body with no ``[[`` skips it.
    scanned = ScannedRecord(vault, kind, name, None, sidecar, body if "[[" in body else "")
    for ref, parsed, _ in resolved_references(scanned):
        if parsed is None:
            continue  # not shaped like a record id: points at nothing
        link_type = ref.field.partition(" ")[0].replace("-", "_")
        conn.execute(
            "INSERT INTO record_link(id, type, target_kind, target_name) VALUES (?, ?, ?, ?)",
            (record_id, link_type, *parsed),
        )

    # FTS row — rowid aliases records.rowid; body read from the .md (caller-supplied).
    conn.execute(
        "INSERT INTO record_fts(rowid, title, keywords, body) VALUES (?, ?, ?, ?)",
        (rowid, title, " ".join(keywords), body),
    )

    # Scalar summary fields a list view shows. A string value is stored verbatim
    # (a ``parent`` reference stays unnormalized); anything else is NULL.
    def _str_or_none(key: str) -> str | None:
        value = sidecar.get(key)
        return value if isinstance(value, str) and value else None

    conn.execute(
        "INSERT INTO record_summary(id, created_by, updated_by, parent) VALUES (?, ?, ?, ?)",
        (record_id, _str_or_none("created-by"), _str_or_none("updated-by"), _str_or_none("parent")),
    )

    # Indexed labels — one row per (key, value). ``annotations`` are sidecar-only
    # and deliberately NOT projected. CASCADE-linked to ``records`` so a delete of
    # the records row clears these (FK ON DELETE CASCADE; PRAGMA foreign_keys=ON).
    labels = sidecar.get("labels")
    if isinstance(labels, dict):
        for key, value in labels.items():
            if _is_reserved_label_key(key):
                # Undo the records/record_facet/record_fts rows already inserted
                # above for this id before raising — an ingest rejection means the
                # WHOLE record is absent from the index, not partially projected.
                _delete_projection(conn, record_id)
                raise ValueError(
                    f"reserved label key {key!r} on {record_id!r} would shadow a "
                    "first-class record concept"
                )
            conn.execute(
                "INSERT INTO record_labels(id, key, value) VALUES (?, ?, ?)",
                (record_id, key, value),
            )
    return record_id


def upsert_row(
    conn: sqlite3.Connection,
    vault: str,
    kind: str,
    name: str,
    sidecar: dict[str, Any],
    body: str,
    *,
    shared: int = 0,
) -> None:
    """Project the record keyed ``(vault, kind, name)`` (the write seam).

    Thin wrapper over the shared projection: writes the scalar columns, the forward
    ``record_facet`` rows, and the FTS row in one call. Reverse edges are a
    ``reindex``-only property. ``shared`` defaults to ``0`` (trusted/unfenced)
    because the incremental write path always targets the user's own (owned) vault.

    ``src_mtime``/``src_size`` are derived from the in-memory ``body`` (the write
    just produced it; the on-disk file is fresh by construction). The caller must
    call ``conn.commit()`` to persist.
    """
    body_bytes = body.encode("utf-8")
    _project_record(
        conn,
        vault,
        kind,
        name,
        sidecar,
        body,
        shared,
        src_mtime=0.0,
        src_size=len(body_bytes),
    )


def delete_row(
    conn: sqlite3.Connection,
    vault: str,
    kind: str,
    name: str,
) -> None:
    """Remove the projection for ``(vault, kind, name)``.

    Deletes the ``records`` row (CASCADE clears its facets) and the matching FTS row.
    Silent no-op when the key does not exist. The caller must ``conn.commit()``.
    """
    _delete_projection(conn, _record_id(vault, kind, name))


def scan_vault(
    vault_root: str,
    conn: sqlite3.Connection,
    *,
    shared: int,
) -> int:
    """Scan one vault root and ``upsert_row`` each complete record pair.

    The **per-vault incremental** companion to ``rebuild`` used by ``lore vault
    add`` to fold a single (possibly already-populated) vault's records into the
    global index without dropping everything else. Scans ``<kind>/<name>.json`` +
    ``<kind>/<name>.md`` pairs under *vault_root*; only complete pairs are indexed.

    Mirrors ``rebuild``'s skip-guard: a single malformed sidecar — bad JSON,
    unreadable body, or a NOT NULL / CHECK violation at INSERT — skips that one
    record instead of aborting the scan. Each surviving record is projected via
    ``upsert_row`` (idempotent), stamped with the caller-supplied ``shared``
    flag (0 = own/trusted, 1 = untrusted/shared).

    Reverse facet edges are a ``reindex``-only, two-pass property; a one-pass
    per-vault scan emits forward edges only — acceptable because the index is derived
    and ``lore reindex`` restores full reverse symmetry.

    Args:
        vault_root: The vault root path (as a string) to scan; this exact string
                    is the ``records.vault`` value, matching ``rebuild``.
        conn:       Open SQLite connection (FK ON, schema present).
        shared:     The trust flag to stamp on every row (0 own, 1 shared).

    Returns:
        The number of record rows upserted. A missing/non-directory root → 0.
    """
    root = Path(vault_root)
    if not root.is_dir():
        return 0
    count = 0
    for kind_dir in root.iterdir():
        if not kind_dir.is_dir():
            continue
        kind = kind_dir.name
        for json_path in kind_dir.glob("*.json"):
            name = json_path.stem
            md_path = kind_dir / f"{name}.md"
            if not md_path.exists():
                continue
            try:
                sidecar = json.loads(json_path.read_text())
                body = md_path.read_text()
                upsert_row(
                    conn,
                    vault_root,
                    kind,
                    name,
                    sidecar,
                    body,
                    shared=shared,
                )
            except Exception:
                continue
            count += 1
    return count


def remove_vault(vault_root: str, conn: sqlite3.Connection) -> int:
    """Remove every row for *vault_root* from the index.

    The per-vault companion to ``delete_row`` used by ``lore vault delete``. A bulk
    ``DELETE FROM records WHERE vault=?`` would orphan the matching ``record_fts``
    rows (FTS5 is a virtual table, NOT FK-cascaded), so this selects each
    ``(kind, name)`` under the root and loops ``delete_row`` — which cleans the
    ``records`` row, its facets (CASCADE), and its FTS row per id. The caller must
    ``conn.commit()``.

    Args:
        vault_root: The vault root path (as a string), matching the stored
                    ``records.vault`` value.
        conn:       Open SQLite connection (FK ON).

    Returns:
        The number of record rows removed. No matching rows → 0 (silent).
    """
    keys = conn.execute("SELECT kind, name FROM records WHERE vault=?", (vault_root,)).fetchall()
    for kind, name in keys:
        delete_row(conn, vault_root, kind, name)
    return len(keys)


def superseding_records(conn: sqlite3.Connection, record_ref: str) -> list[tuple[str, str, str]]:
    """``(vault, kind, name)`` of every indexed record whose ``supersedes`` names *record_ref*.

    *record_ref* is ``<kind>/<name>``. Reads the forward ``supersedes`` facet,
    which every record write projects, so it needs no reindex. Ordered by vault,
    kind and name.
    """
    rows = conn.execute(
        "SELECT r.vault, r.kind, r.name FROM record_facet f "
        "JOIN records r ON r.id = f.id "
        "WHERE f.facet = 'supersedes' AND f.value = ? "
        "ORDER BY r.vault, r.kind, r.name",
        (record_ref,),
    ).fetchall()
    return [(str(v), str(k), str(n)) for v, k, n in rows]


def _first_holding(
    kinds_in: dict[str, set[str]], from_vault: str, vault_order: list[str], target_kind: str | None
) -> tuple[str, set[str]] | None:
    """The vault a link from *from_vault* points into, and the kinds it could mean there.

    *kinds_in* maps each vault to the kinds it holds under the link's name. A link names
    a record without naming its vault, so it points at the first vault holding such a
    record: the linking record's own, then *vault_order*. More than one kind means a bare
    name that vault cannot settle; ``None`` means no vault holds the record.
    """
    for candidate in (from_vault, *vault_order):
        held = kinds_in.get(candidate, set())
        if target_kind is not None:
            held = held & {target_kind}
        if held:
            return candidate, held
    return None


def links_into(
    conn: sqlite3.Connection, vault: str, kind: str, name: str, vault_order: list[str]
) -> dict[str, list[dict[str, Any]]]:
    """The records that link into ``(vault, kind, name)``, by link type.

    Every type in :data:`LINK_TYPES` is a key, empty when nothing links that way.
    Each entry is ``{vault, kind, name, title, status, shared}``, ordered by vault,
    kind and name. Reads only the index, and needs no reindex: every record write
    projects its own links.

    Which vault a link points into is :func:`_first_holding`'s rule. A bare name that
    several kinds share there points at none of them; a session record is not one of
    those kinds, since a session named like a record is chance, not a choice the link's
    author had.
    """
    kinds_in: dict[str, set[str]] = {}
    for held_vault, held_kind in conn.execute(
        "SELECT vault, kind FROM records WHERE name = ? AND (kind != 'session' OR ? = 'session')",
        (name, kind),
    ):
        kinds_in.setdefault(held_vault, set()).add(held_kind)

    found: dict[str, list[dict[str, Any]]] = {link_type: [] for link_type in LINK_TYPES}
    rows = conn.execute(
        "SELECT DISTINCT l.type, l.target_kind, r.vault, r.kind, r.name, r.title, r.status, r.shared "
        "FROM record_link l JOIN records r ON r.id = l.id "
        "WHERE l.target_name = ? AND (l.target_kind = ? OR l.target_kind IS NULL) "
        "ORDER BY r.vault, r.kind, r.name",
        (name, kind),
    )
    for link_type, target_kind, *source in rows:
        if _first_holding(kinds_in, source[0], vault_order, target_kind) != (vault, {kind}):
            continue
        entry = dict(zip(("vault", "kind", "name", "title", "status", "shared"), source))
        if entry not in found[link_type]:  # linked both bare and by kind
            found[link_type].append(entry)
    return found


def links_out_of(
    conn: sqlite3.Connection, vault: str, kind: str, name: str, vault_order: list[str]
) -> dict[str, list[dict[str, Any]]]:
    """The links ``(vault, kind, name)`` makes, by link type, in the order it makes them.

    Every type in :data:`LINK_TYPES` is a key, empty when the record makes no such link.
    Each entry is ``{target, record, ambiguous_kinds}``: *target* is the reference,
    ``<kind>/<name>`` or a bare name; *record* is the one it points at, in the shape
    :func:`links_into` returns and by the same rule, or ``None``; *ambiguous_kinds* lists,
    sorted, the kinds sharing a bare name that therefore points at none of them. No
    record and no ambiguous kinds means the target does not exist.
    """
    found: dict[str, list[dict[str, Any]]] = {link_type: [] for link_type in LINK_TYPES}
    rows = conn.execute(
        "SELECT l.type, l.target_kind, l.target_name FROM record_link l "
        "JOIN records r ON r.id = l.id WHERE r.vault = ? AND r.kind = ? AND r.name = ? "
        "ORDER BY l.rowid",
        (vault, kind, name),
    ).fetchall()
    for link_type, target_kind, target_name in rows:
        records: dict[tuple[str, str], dict[str, Any]] = {}
        for held in conn.execute(
            "SELECT vault, kind, name, title, status, shared FROM records WHERE name = ?",
            (target_name,),
        ):
            entry = dict(zip(("vault", "kind", "name", "title", "status", "shared"), held))
            records[(entry["vault"], entry["kind"])] = entry
        # A bare name means a session only when nothing else has that name.
        named = {key for key in records if key[1] != "session"} if target_kind is None else set()
        kinds_in: dict[str, set[str]] = {}
        for held_vault, held_kind in named or records:
            kinds_in.setdefault(held_vault, set()).add(held_kind)

        pointed = _first_holding(kinds_in, vault, vault_order, target_kind)
        into, kinds = pointed if pointed is not None else ("", set())
        found[link_type].append({
            "target": f"{target_kind}/{target_name}" if target_kind else target_name,
            "record": records[(into, next(iter(kinds)))] if len(kinds) == 1 else None,
            "ambiguous_kinds": sorted(kinds) if len(kinds) > 1 else [],
        })
    return found


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    """Upsert a key/value row into ``index_meta`` (config-freshness signal).

    The ``index_meta`` table records derived-index provenance the read path needs
    to detect drift it cannot see by stat alone — notably ``config_mtime``, the
    ``config.json`` mtime the index was last (re)built against. ``search`` compares
    the stored value to the current ``config.json`` mtime and warns when the index
    is older, so an out-of-band config edit (e.g. flipping a vault's ``shared``
    flag) can't silently leave rows wrong. The caller must ``conn.commit()``.
    """
    conn.execute(
        "INSERT INTO index_meta(key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, value),
    )


def get_meta(conn: sqlite3.Connection, key: str) -> str | None:
    """Return the ``index_meta`` value for *key*, or ``None`` if unset."""
    row = conn.execute("SELECT value FROM index_meta WHERE key=?", (key,)).fetchone()
    return None if row is None else row[0]


def rebuild(
    vaults: list[str],
    conn: sqlite3.Connection,
    *,
    owned_vault: str | None = None,
    shared_roots: set[str] | None = None,
) -> int:
    """Drop and two-pass repopulate the index from the vault directory trees.

    Scans each vault root for ``<kind>/<name>.json`` + ``<kind>/<name>.md`` pairs.
    Only **complete pairs** (both files present) are indexed.

    Pass 1 inserts ALL ``records`` rows across ALL vaults + forward ``record_facet``
    rows + FTS rows, and builds a ``(kind, name) -> id`` lookup. Pass 2 materializes
    the **reverse** edges: for every forward ``related-<kind>`` edge whose target name
    resolves to a known record, a symmetric reverse row is emitted on the target. The
    FK is satisfied because every record row exists before any facet row, even when a
    reverse-edge target lives in a later-ingested vault.

    **``shared`` derivation source.** Two modes:

    - **Config-sourced (preferred):** when ``shared_roots`` is given, a vault's
      rows get ``shared=1`` iff its root string ∈ ``shared_roots`` (the set of
      resolved root paths the config marks ``shared: true``), else ``shared=0``.
      This is the per-vault ``config.json`` source the spec mandates — a config edit
      that flips a vault's ``shared`` flag re-derives the column on the next reindex.
    - **Owned-vault heuristic (vanilla fallback):** when ``shared_roots`` is ``None``,
      the first vault (or the explicit ``owned_vault``) is the user's own/owned vault
      → ``shared=0``; all others → ``shared=1``. Preserves today's no-config behavior.

    Only the source changes; the ``shared`` 0/1 column shape stays.

    Args:
        vaults:        Vault root paths (as strings) to scan; first is the owned vault
                       unless ``owned_vault`` is given (owned-heuristic mode only).
        conn:          Open SQLite connection (FK ON, realized schema present).
        owned_vault:   Override which vault is own/owned (``shared=0``) — heuristic mode.
        shared_roots:  When given, switches to config-sourced ``shared``: a vault's
                       rows are ``shared=1`` iff its root ∈ this set, else ``0``.

    Returns:
        The number of record rows inserted.
    """
    conn.execute("DELETE FROM record_fts")
    conn.execute("DELETE FROM record_facet")
    conn.execute("DELETE FROM record_link")
    conn.execute("DELETE FROM records")

    if owned_vault is None and vaults:
        owned_vault = vaults[0]

    # (kind, name) -> record id, for reverse-edge target resolution in pass 2.
    name_index: dict[tuple[str, str], str] = {}
    # Forward related edges, deferred to pass 2 so all records exist first:
    #   (source_id, source_name, rel_kind, target_name)
    forward_related: list[tuple[str, str, str, str]] = []
    # Forward supersedes edges, deferred to pass 2 so all records exist first:
    #   (source_id, source_kind, source_name, target_ref) — target_ref is the raw
    #   "<kind>/<name>" string from the sidecar's `supersedes` list.
    forward_supersedes: list[tuple[str, str, str, str]] = []

    count = 0
    for vault_str in vaults:
        vault_root = Path(vault_str)
        if not vault_root.is_dir():
            continue
        if shared_roots is not None:
            shared = 1 if vault_str in shared_roots else 0
        else:
            shared = 0 if vault_str == owned_vault else 1
        for kind_dir in vault_root.iterdir():
            if not kind_dir.is_dir():
                continue
            kind = kind_dir.name
            for json_path in kind_dir.glob("*.json"):
                name = json_path.stem
                md_path = kind_dir / f"{name}.md"
                if not md_path.exists():
                    continue
                # The projection (records INSERT included) is inside the
                # skip guard so a single malformed sidecar — bad JSON, unreadable
                # body, OR a NOT NULL / CHECK violation at INSERT — skips that one
                # record instead of aborting the whole rebuild. ``reindex`` is the
                # recovery path; it must stay rebuildable even over a corrupted or
                # hand-truncated sidecar.
                try:
                    sidecar = json.loads(json_path.read_text())
                    body = md_path.read_text()
                    stat = md_path.stat()
                    record_id = _project_record(
                        conn,
                        vault_str,
                        kind,
                        name,
                        sidecar,
                        body,
                        shared,
                        src_mtime=stat.st_mtime,
                        src_size=stat.st_size,
                    )
                except Exception:
                    continue

                name_index[(kind, name)] = record_id

                related = sidecar.get("related")
                if isinstance(related, dict):
                    for rel_kind, names in related.items():
                        if not isinstance(names, list):
                            continue
                        for target_name in names:
                            forward_related.append((record_id, name, rel_kind, target_name))

                supersedes = sidecar.get("supersedes")
                if isinstance(supersedes, list):
                    for target_ref in supersedes:
                        if not isinstance(target_ref, str):
                            continue  # corrupt entry: skip it, not the whole record
                        forward_supersedes.append((record_id, kind, name, target_ref))
                count += 1

    # Pass 2 — reverse edges. For each forward ``related-<kind>`` edge whose target
    # resolves to a real record, emit a symmetric reverse row on the target so the
    # source is findable from the target's side (membership is symmetric).
    for source_id, source_name, rel_kind, target_name in forward_related:
        target_id = name_index.get((rel_kind, target_name))
        if target_id is None:
            continue  # dangling link — forward edge stands, no reverse target
        if target_id == source_id:
            continue  # self-link — forward row already covers it
        conn.execute(
            "INSERT INTO record_facet(id, facet, value) VALUES (?, ?, ?)",
            (target_id, f"related-{rel_kind}", source_name),
        )

    # Pass 2 — reverse supersedes edges. For each forward ``supersedes`` edge whose
    # target resolves to a real record, emit a ``superseded-by`` row on the TARGET
    # (an asymmetric facet name, unlike related's same-name mirror): the target is
    # what the source superseded, so it is findable via ``superseded-by:<source>``.
    for source_id, source_kind, source_name, target_ref in forward_supersedes:
        target_kind, _, target_name = target_ref.partition("/")
        target_id = name_index.get((target_kind, target_name))
        if target_id is None:
            continue  # dangling reference — forward edge stands, no reverse target
        if target_id == source_id:
            continue  # self-edge; write-time guard rejects this, defensive here too
        conn.execute(
            "INSERT INTO record_facet(id, facet, value) VALUES (?, ?, ?)",
            (target_id, "superseded-by", f"{source_kind}/{source_name}"),
        )

    return count
