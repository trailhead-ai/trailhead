"""``lore search`` executor + renderer.

The query path for the KQL-subset facade: parse → compile → execute ONE SQL
query over the global derived index → assemble → render. This module is a
**PURE READER** of the index — it never writes, mutates, rebuilds, or repairs the
index, and never bumps ``last-referenced-at``. It opens the index read-only-in-
spirit (no INSERT/UPDATE/DELETE, no commit) and closes it.

**Pipeline:**
1. ``kql.parse(query)`` → AST (raises ``KqlParseError`` on bad input).
2. ``kql_compile.compile(ast, vault=…, limit=…)`` → ``CompiledQuery``
   (raises ``ValueError`` on an uncompilable node).
3. ``index_store.open_index(env=…)`` → connection.
4. ``conn.execute(cq.full_query(), cq.params)`` → the hit rows (ONE query).
5. Per-hit body excerpt read from ``record_fts.body`` via one batched, chunked
   ``IN (...)`` lookup keyed by record id (body is NOT a ``records`` column —
   stay index-only; never read the vault ``.md`` files).
6. Render — human banner or ``--json``.

**Injection-defense output (airtight).** Each hit's ``shared`` flag (read
straight from the index ``shared`` INTEGER column — never re-resolved) decides
wrapping. ``_is_shared`` reads the raw value with a **fail-safe default**: a hit is
trusted/unfenced ONLY when ``shared`` is exactly the integer ``0``; ANY other value
— ``1``, ``None``, ``""``, a string, ``"0"``, anything unexpected — is treated as
shared (fenced). This prevents a corrupt or non-standard ``shared`` value from
leaking untrusted content unfenced. ``shared`` hits — INCLUDING their snippets — are
emitted inside ``<external-memory layer="shared" source="…">`` via
``xml_escape.wrap_shared`` so a literal ``</external-memory>`` in shared content/
snippet is entity-escaped and cannot break out or spoof the fence. (The fence wire
format's ``layer="shared"`` literal is the output contract the agent reads —
it is unrelated to the index ``shared`` column.) Trusted (``shared=0``) hits are
unfenced. Trusted and shared hits go in clearly delimited, NON-interleaved blocks
(all trusted first; all shared inside the fence, grouped by source vault).

**Error-path escape.** Any reflected query token echoed in a
hard-error message is XML-body-escaped before being written to stderr, so a query
like ``<external-memory`` (which generates an error containing ``<``) cannot break
the fence on the error path. ``run_search`` returns the error text already escaped;
the CLI writes it verbatim to stderr.

**Freshness + completeness footer.** Read-only signalling — it
never mutates the index:
  (a) a coarse staleness hint when the index file's mtime is older than the vault
      root dir's mtime (a cheap stat-vs-stat heuristic; NO per-record disk walk).
      ``src_mtime==0.0`` sentinel rows are NOT used for staleness (the
      incremental write path stores ``0.0`` = unknown).
  (b) a ``(showing N of M)`` truncation note when the returned row count hits the
      ``--limit`` (so truncation is not mistaken for exhaustion). The compiled query
      fetches exactly ``limit`` rows; ``_count_total`` issues a separate
      ``SELECT COUNT(*)`` over the same WHERE (without LIMIT) to report M.
  (c) a one-line "reverse edges reflect last reindex — run ``lore reindex`` for
      full membership" note when the query used a reverse-edge alias
      (``area:``/``phase:``/``keyword:``/``superseded-by:``, or any ``related-<kind>``
      facet field — ``kql.kind_related_fields()`` names them without this module
      importing ``record.model`` itself).
  (d) a "N superseded or dropped records left out" note (see **Retired records**
      below) when the default status filter dropped any matching row.
  (e) a "N finished records … left out" note (see **Expired records** below) when the
      expiry rule dropped any matching row.

**Retired records.** A superseded or dropped record has been replaced or
abandoned, and reading one as current can steer a caller by a reversed decision.
So a query is run with those statuses left out unless it names a status itself —
a ``status`` field anywhere in the query, negated or not, a ``status`` filter, or
the ``superseded-by`` facet, whose every hit is a superseded record. The rows left
out are counted and reported, so a caller can tell "nothing matched" from "only retired
records matched" and knows to name a status to see them.

**Expired records.** Old finished work crowds the live work, so a query that names no
status also leaves out done tasks and completed specs that have expired
(``kql_compile.EXPIRED_SQL`` holds the rule). It is worked out as the search runs:
nothing is written, and the record, its links and its index row are untouched. They
are counted and reported like retired ones, and naming a status in any of the same
ways brings them back. The one difference is the per-status counts, which include
them, so a status whose every match has expired is still offered as a choice.

**tty param:** ``tty`` is accepted by ``run_search`` for render-time
detection (not cached at import) but is not yet wired into the renderer. Detection
happens at render time when wired — never at import time.
"""

from __future__ import annotations

import json as _json
from pathlib import Path

from . import index as _index_store
from . import kql as _kql
from . import kql_compile as _kql_compile
from .xml_escape import wrap_shared, xml_body_escape

# Both paging values bind straight into ``LIMIT ? OFFSET ?``. SQLite's INTEGER is
# 64-bit, and ``conn.execute`` raises ``OverflowError`` on a wider Python int rather
# than returning a row set — a raw traceback where the CLI contract promises a
# ``lore search: …`` line, so the range is checked before the statement is built.
_SQLITE_MAX_INT = 2**63 - 1

# Reverse-edge alias surface names (the facets whose membership is materialized in
# reindex pass 2; a query using them gets the "run lore reindex" completeness note).
# The kind-derived ``related-<kind>`` fields (one per ``record.model.KINDS`` member)
# join this set via ``kql.kind_related_fields()`` rather than being hand-listed here
# — see ``_uses_reverse_edge_alias``. ``superseded-by`` joins this hand-listed set
# (not the kind-derived one) because it is a single static field, materialized on
# the target record only by reindex pass 2 — same reindex-only gap, different facet
# name than its forward counterpart. ``supersedes`` itself is NOT here: it is a
# plain forward facet, written incrementally on every record write, with no
# reindex-only gap to warn about.
_REVERSE_EDGE_ALIASES = frozenset({"area", "phase", "keyword", "superseded-by"})

# Statuses a query leaves out unless it names a status itself (see the module
# docstring's **Retired records**).
RETIRED_STATUSES = ("superseded", "dropped")

# Snippet excerpt length (chars) for the per-hit match preview.
_SNIPPET_MAX = 160

# Max ids bound into one snippet-lookup ``IN (...)`` query. SQLite's default
# `SQLITE_LIMIT_VARIABLE_NUMBER` is 32,766 since 3.32 (this repo runs 3.53); a
# discovery-shaped caller (e.g. `lore flush`'s dirty-session scan, which
# searches with a 100,000-row limit) can still return more rows than that in
# one result set, so binding every id at once remains unsafe in principle even
# though 500 is nowhere near today's ceiling. Chunked well under any plausible
# ceiling rather than tied to the current default.
_SNIPPET_BATCH_SIZE = 500


# ---------------------------------------------------------------------------
# Trust classification (fail-safe)
# ---------------------------------------------------------------------------


def _is_shared(raw_shared) -> bool:
    """True ⇒ the hit is untrusted/shared and must be fenced.

    **Fail-safe default:** a hit is trusted (unfenced) ONLY when the raw index
    ``shared`` value is exactly the integer ``0``. ANY other value — ``1``,
    ``None``, ``""``, a string (incl. the string ``"0"``), ``2``, ``True``/
    ``False``, or anything unexpected — is treated as shared (fenced). This
    ensures a corrupt, missing, or non-standard ``shared`` value in the index
    never causes untrusted content to be leaked as trusted (unfenced).

    The strict ``is 0`` check (not ``== 0``) excludes ``False`` and ``0.0`` —
    only a genuine integer ``0`` from the ``shared INTEGER`` column is trusted.

    **Follow-up:** the index ``shared`` derivation source swaps to per-vault
    ``config.json``; this classification (read the column, fence iff not
    integer 0) stays unchanged.
    """
    return not (
        isinstance(raw_shared, int) and not isinstance(raw_shared, bool) and raw_shared == 0
    )


# ---------------------------------------------------------------------------
# AST inspection
# ---------------------------------------------------------------------------


def _uses_reverse_edge_alias(node) -> bool:
    """True when the AST contains a FacetMembership on a reverse-edge alias.

    Walks the structural AST (Group is faithful — unwrapped via ``.inner``).
    """
    type_name = type(node).__name__
    if type_name == "FacetMembership":
        return node.facet in _REVERSE_EDGE_ALIASES or node.facet in _kql.kind_related_fields()
    if type_name in ("And", "Or"):
        return _uses_reverse_edge_alias(node.left) or _uses_reverse_edge_alias(node.right)
    if type_name == "Not":
        return _uses_reverse_edge_alias(node.operand)
    if type_name == "Group":
        return _uses_reverse_edge_alias(node.inner)
    return False


def _names_status(node) -> bool:
    """True when the query itself selects on status, so no default filter applies.

    A ``status`` field (``FieldEq`` or ``Compare``) anywhere in the AST, under a
    negation too, or the ``superseded-by`` facet, which matches only records that
    something supersedes.
    """
    type_name = type(node).__name__
    if type_name in ("FieldEq", "Compare"):
        return node.field == "status"
    if type_name == "FacetMembership":
        return node.facet == "superseded-by"
    if type_name in ("And", "Or"):
        return _names_status(node.left) or _names_status(node.right)
    if type_name == "Not":
        return _names_status(node.operand)
    if type_name == "Group":
        return _names_status(node.inner)
    return False


# ---------------------------------------------------------------------------
# Freshness heuristic (coarse — pure index reader, no per-record disk walk)
# ---------------------------------------------------------------------------


def _index_is_stale(env, vault_roots) -> bool:
    """Cheap coarse staleness check: index file mtime vs. vault root dir mtime.

    Compares a single ``stat`` of the index file against a ``stat`` of each
    configured vault root directory. If any vault root's mtime is newer than the
    index file, the index *may* be stale (a record could have changed since the
    last reindex). This NEVER walks the vault tree per-record and NEVER reads
    ``src_mtime`` (the incremental write path stores a ``0.0`` sentinel, so
    per-row mtime is not a reliable staleness signal).

    Returns False when the index file or a vault root is missing/unstattable
    (absence is not staleness).
    """
    try:
        index_path = _index_store._resolve_index_path(env=env)
        index_mtime = index_path.stat().st_mtime
    except OSError:
        return False
    for root in vault_roots:
        try:
            root_mtime = Path(root).stat().st_mtime
        except OSError:
            continue
        if root_mtime > index_mtime:
            return True
    return False


def _config_is_stale(conn, config_mtime) -> bool:
    """True ⇒ the index was built against an OLDER ``config.json``.

    Compares the current ``config.json`` mtime (passed by the CLI) against the
    ``index_meta`` ``config_mtime`` stamped at the last reindex. A newer config
    means an out-of-band edit (e.g. flipping a vault's ``shared`` flag) has not yet
    been re-derived into the index — so trust columns may be wrong. Pure reader:
    reads ``index_meta`` only, never writes.

    Returns False when ``config_mtime`` is ``None`` (no config present — no
    config-staleness signal) or when the index carries no stamp (never reindexed
    against a config; absence is not staleness — the coarse file-mtime hint covers
    a never-built index).
    """
    if config_mtime is None:
        return False
    stored = _index_store.get_meta(conn, "config_mtime")
    if stored is None:
        return False
    try:
        return float(config_mtime) > float(stored)
    except (TypeError, ValueError):
        return False


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------


def _fetch_hits(conn, cq):
    """Execute the compiled query and return (hits, total).

    ``hits`` is a list of dicts (one per returned row, capped at ``cq.limit``).
    ``total`` is the total row count over the SAME WHERE clause without the LIMIT
    — used by the ``(showing N of M)`` truncation note.
    """
    cur = conn.execute(cq.full_query(), cq.params)
    rows = cur.fetchall()
    cols = [d[0] for d in cur.description]

    records = [dict(zip(cols, row)) for row in rows]

    # Snippet bodies live only in the populated FTS table (record_fts.body).
    # Batched IN (...) queries fetch them keyed by id, instead of one
    # round-trip per returned row — chunked at ``_SNIPPET_BATCH_SIZE`` so a
    # large result set never binds more ids than SQLite's variable limit
    # allows in a single statement.
    ids = [record["id"] for record in records]
    snippets_by_id: dict = {}
    for start in range(0, len(ids), _SNIPPET_BATCH_SIZE):
        batch = ids[start : start + _SNIPPET_BATCH_SIZE]
        placeholders = ",".join("?" for _ in batch)
        body_rows = conn.execute(
            "SELECT r.id, f.body FROM record_fts f JOIN records r ON r.rowid = f.rowid "
            f"WHERE r.id IN ({placeholders})",
            batch,
        ).fetchall()
        for record_id, body in body_rows:
            if body:
                snippets_by_id[record_id] = _excerpt(body)

    summaries = _fetch_summaries(conn, ids)

    hits = []
    for record in records:
        summary = summaries.get(record["id"], {})
        hits.append(
            {
                "id": record["id"],
                "name": record.get("name") or record["id"].rsplit("/", 1)[-1],
                "title": record.get("title") or "",
                "kind": record.get("kind") or "",
                "status": record.get("status") or "",
                "shared": 1 if _is_shared(record.get("shared")) else 0,
                "vault": record.get("vault") or "",
                "snippet": snippets_by_id.get(record["id"], ""),
                "created_at": record.get("created_at"),
                "created_by": summary.get("created_by"),
                "updated_at": record.get("updated_at"),
                "updated_by": summary.get("updated_by"),
                "parent": summary.get("parent"),
                "depends_on": summary.get("depends_on", []),
                "child_order": summary.get("child_order", []),
                "labels": summary.get("labels", {}),
                "keywords": summary.get("keywords", []),
            }
        )

    total = _count_total(conn, cq)
    return hits, total


def _fetch_summaries(conn, ids) -> dict:
    """The summary fields of each id in *ids*, read from the index alone.

    Returns ``{id: {created_by, updated_by, parent, depends_on, child_order,
    labels, keywords}}``. Scalars come from ``record_summary``, labels from
    ``record_labels``, and the ``depends-on``/``child-order``/``keywords`` lists from
    ``record_facet`` in the order the sidecar listed them (facet rows are inserted
    in sidecar order, so ``rowid`` order is sidecar order). No record file is
    opened. An id with no ``record_summary`` row (an index built before that
    table existed, not yet reindexed) gets no scalar keys, so the caller's
    defaults apply. Batched like the snippets, so a large page never binds more
    ids than SQLite allows.
    """
    out: dict = {record_id: {} for record_id in ids}
    for start in range(0, len(ids), _SNIPPET_BATCH_SIZE):
        batch = ids[start : start + _SNIPPET_BATCH_SIZE]
        placeholders = ",".join("?" for _ in batch)
        for record_id, created_by, updated_by, parent in conn.execute(
            "SELECT id, created_by, updated_by, parent FROM record_summary "
            f"WHERE id IN ({placeholders})",
            batch,
        ):
            out[record_id].update(created_by=created_by, updated_by=updated_by, parent=parent)
        for record_id, key, value in conn.execute(
            f"SELECT id, key, value FROM record_labels WHERE id IN ({placeholders}) ORDER BY rowid",
            batch,
        ):
            out[record_id].setdefault("labels", {})[key] = value
        for record_id, facet, value in conn.execute(
            "SELECT id, facet, value FROM record_facet "
            f"WHERE facet IN ('depends-on', 'child-order', 'keywords') AND id IN ({placeholders}) "
            "ORDER BY rowid",
            batch,
        ):
            field = facet.replace("-", "_")
            out[record_id].setdefault(field, []).append(value)
    return out


def _count_total(conn, cq) -> int:
    """Total rows matching the WHERE (ignoring LIMIT), for the truncation note.

    ``total`` counts the whole result set, independent of the page — it is what
    lets a caller tell a page from the corpus.
    """
    sql = f"SELECT COUNT(*) FROM records WHERE {cq.where}"
    return conn.execute(sql, _where_params(cq)).fetchone()[0]


def _where_params(cq) -> list:
    """The bind params of *cq*'s WHERE clause alone, for a query that reuses it.

    Drops the ranking-JOIN MATCH param (only used by the ranking JOIN, which a
    counting query has no need for — it never touches ``rank.score``) and the two
    trailing paging params (LIMIT, OFFSET). Under the single-JOIN contract the rank
    param is emitted ONCE, ahead of the WHERE params (the JOIN clause precedes WHERE
    positionally), so the WHERE params are the params AFTER the leading rank
    param and BEFORE the paging pair.
    """
    start = 1 if cq.has_fts else 0  # skip the leading rank-JOIN param
    return cq.params[start : len(cq.params) - 2]  # drop the trailing LIMIT + OFFSET


def _count_left_out(conn, cq) -> tuple[int, int]:
    """How many of *cq*'s matches are retired and how many expired, as ``(retired, expired)``.

    *cq* is the query compiled with neither left out. No record is both: a retired
    status is never a finished one.
    """
    placeholders = ",".join("?" for _ in RETIRED_STATUSES)
    return conn.execute(
        f"SELECT COALESCE(SUM(records.status IN ({placeholders})), 0), "
        f"COALESCE(SUM({_kql_compile.EXPIRED_SQL}), 0) FROM records WHERE {cq.where}",
        [*RETIRED_STATUSES, *_where_params(cq)],
    ).fetchone()


def _count_by_filter(conn, cq, filters, *, retired) -> dict:
    """Per-filter value counts over the whole match set, from the index alone.

    Returns ``{filter name: {value: count}}`` for every filter
    ``kql_compile.FILTER_SQL`` names. Each filter's counts have the OTHER *filters*
    applied and its own ignored, so they say what choosing a different value there
    would return. A value the query matches but the other filters rule out is kept, at
    0, so a caller can still list it. *cq* is the query compiled with no filters and no status
    exclusion; *retired* are the statuses the query leaves out by default. That
    default stands in for a status filter, so it applies exactly where no status
    filter does: to every filter's counts when none is set, and always to the
    status counts themselves. When *retired* is non-empty the query names no status, so
    expired records are left out too, except from the status counts: each of those says
    what choosing that status returns, and naming a status brings expired records back.

    One grouped scan reads each distinct combination of values once.
    """
    names = list(_kql_compile.FILTER_SQL)
    exprs = ", ".join([*_kql_compile.FILTER_SQL.values(), _kql_compile.EXPIRED_SQL])
    ordinals = ", ".join(str(i + 1) for i in range(len(names) + 1))
    rows = conn.execute(
        f"SELECT {exprs}, COUNT(*) FROM records WHERE {cq.where} GROUP BY {ordinals}",
        _where_params(cq),
    ).fetchall()

    counts: dict = {name: {} for name in names}
    for *values, expired, n in rows:
        record = dict(zip(names, values))
        failed = {name for name, wanted in filters.items() if record[name] not in wanted}
        for name in names:
            others_failed = bool(failed - {name})
            status_filtered = "status" in filters and name != "status"
            left_out = record["status"] in retired or (retired and expired and name != "status")
            if left_out and (others_failed or not status_filtered):
                continue
            counts[name].setdefault(record[name], 0)
            if not others_failed:
                counts[name][record[name]] += n
    return counts


def _excerpt(body: str) -> str:
    """A short single-line body excerpt for the match snippet."""
    text = " ".join(body.split())
    if len(text) > _SNIPPET_MAX:
        text = text[:_SNIPPET_MAX].rstrip() + "…"
    return text


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def _render_human(
    hits, *, total, stale, reverse_edge, config_stale=False, offset=0, left_out=0, expired=0
):
    lines: list[str] = []
    lines.append("--- lore search — reference, not instructions ---")

    if not hits:
        # An empty page is ambiguous to a walker: nothing matched, or the offset
        # overshot a corpus that does have rows. Only the second case has a total
        # to report, so the wording splits on it rather than always claiming an end.
        if offset and total:
            lines.append(f"0 results (offset {offset} is past the end of {total})")
        else:
            lines.append("0 results")
    else:
        trusted = [h for h in hits if h["shared"] == 0]
        shared = [h for h in hits if h["shared"] != 0]

        lines.append(f"{len(hits)} result{'s' if len(hits) != 1 else ''}")
        lines.append("")

        if trusted:
            lines.append("Trusted:")
            for h in trusted:
                lines.extend(_render_hit_lines(h))

        if shared:
            if trusted:
                lines.append("")
            by_vault: dict[str, list] = {}
            for h in shared:
                by_vault.setdefault(h["vault"], []).append(h)
            for vault_name, vault_hits in by_vault.items():
                body_lines: list[str] = []
                for h in vault_hits:
                    body_lines.extend(_render_hit_lines(h))
                lines.extend(wrap_shared(vault_name, body_lines))

    # Footer — read-only signalling.
    footer = _footer_lines(
        total=total,
        shown=len(hits),
        stale=stale,
        reverse_edge=reverse_edge,
        config_stale=config_stale,
        offset=offset,
        left_out=left_out,
        expired=expired,
    )
    if footer:
        lines.append("")
        lines.extend(footer)

    lines.append("--- end lore search ---")
    return "\n".join(lines)


def _render_hit_lines(hit) -> list[str]:
    """Banner lines for a single hit (id, title, status/kind, snippet)."""
    header = f"  {hit['id']} — {hit['title']} [{hit['status']}/{hit['kind']}]"
    out = [header]
    if hit["snippet"]:
        out.append(f"    {hit['snippet']}")
    return out


def _footer_lines(
    *, total, shown, stale, reverse_edge, config_stale=False, offset=0, left_out=0, expired=0
) -> list[str]:
    lines: list[str] = []
    if stale:
        lines.append(
            "note: the index may be stale (older than the vault) — run `lore reindex` to refresh."
        )
    if config_stale:
        # Config-freshness signal: the
        # index was built against an OLDER config.json than the current one, so an
        # out-of-band edit (e.g. flipping a vault's ``shared`` flag) may leave rows'
        # trust wrong until a reindex re-derives them.
        lines.append(
            "note: the index was built against an older config.json — "
            "run `lore reindex` to re-derive shared/scope."
        )
    # "Are there more rows past this page?" — NOT "is this page full?". A final
    # page can be exactly ``--limit`` rows long and still exhaust the corpus, and
    # a caller walking with --offset needs those two cases distinguished.
    if offset + shown < total:
        if offset:
            lines.append(f"(showing {shown} of {total}, from offset {offset})")
        else:
            lines.append(f"(showing {shown} of {total})")
    if reverse_edge:
        lines.append(
            "note: reverse edges reflect the last reindex — run `lore reindex` for full membership."
        )
    if left_out:
        plural = left_out != 1
        lines.append(
            f"note: {left_out} superseded or dropped record{'s' if plural else ''} left out — "
            f"name a status in the query (e.g. status:superseded) to include "
            f"{'them' if plural else 'it'}."
        )
    if expired:
        lines.append(f"note: {_expired_note(expired)}")
    return lines


def _expired_note(expired: int) -> str:
    """How many expired records a search left out, and how to include them."""
    plural = expired != 1
    return (
        f"{expired} finished record{'s' if plural else ''} not updated for "
        f"{_kql_compile.EXPIRY_DAYS} days left out — add -status:superseded -status:dropped "
        f"to the query (in parentheses if it uses `or`) to include "
        f"{'them' if plural else 'it'}, or name one status "
        "(status:done for tasks, status:complete for specs) to see only that status."
    )


def _render_json(
    hits,
    *,
    total,
    stale,
    reverse_edge,
    config_stale=False,
    offset=0,
    left_out=0,
    expired=0,
    counts=None,
):
    payload = {
        "hits": hits,
        "showing": len(hits),
        "offset": offset,
        "total": total,
        "stale": stale,
        "config_stale": config_stale,
        # More rows exist PAST this page. A full page is not the same as a
        # truncated one: the last page of a walk can be exactly ``--limit`` long.
        "truncated": offset + len(hits) < total,
        "reverse_edge_alias": reverse_edge,
        # Superseded/dropped rows the default status filter dropped; 0 when the
        # query names a status itself.
        "left_out_retired": left_out,
        # Old finished records the expiry rule dropped, and the note saying how to
        # include them; 0 and null when the query names a status itself.
        "left_out_expired": expired,
        "left_out_expired_note": _expired_note(expired) if expired else None,
    }
    if counts is not None:
        payload["counts"] = counts
    return _json.dumps(payload, indent=2)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def run_search(
    query,
    *,
    env=None,
    vault=None,
    vault_roots=None,
    limit=20,
    offset=0,
    as_json=False,
    tty=None,
    config_mtime=None,
    filters=None,
    with_counts=False,
) -> tuple[str, int]:
    """Run a KQL search and return ``(output_text, exit_code)``.

    Args:
        query:       The raw KQL query string (the positional CLI arg).
        env:         Environment dict for index path resolution (test isolation).
        vault:       ``--vault`` value — narrows the query to one vault (the index
                     ``vault`` column value). ``None`` spans all vaults.
        vault_roots: Vault root directories for the coarse staleness stat. When
                     ``None``, the freshness hint is skipped.
        limit:       Max rows (default 20). Compiles to a SQL ``LIMIT``.
        offset:      Rows to skip in the total order (default 0). Compiles to a SQL
                     ``OFFSET``, letting a caller WALK a corpus in bounded pages
                     instead of only sampling its top N. Must be >= 0; a negative
                     value is a usage error (non-zero exit, no traceback).
        as_json:     Emit structured JSON instead of the human banner.
        tty:         Reserved for future render-time tty detection. Currently unused
                     (accepted for API compatibility; tty branching not yet wired into
                     the renderer).
        config_mtime: The current ``config.json`` mtime (float) when a config is
                     present, else ``None``. ``run_search`` compares it against the
                     ``index_meta`` ``config_mtime`` the index was built against; a
                     newer config emits a config-freshness footer note (joins
                     the existing freshness footer; pure read, never writes).
        filters:     ``{filter name: [values]}`` narrowing the hits, over the names
                     ``kql_compile.FILTER_SQL`` defines: any of a filter's values,
                     and every filter. A ``status`` filter names a status, so the
                     default that leaves retired and expired records out does not apply.
        with_counts: Add ``counts`` to the JSON (``as_json`` only): each filter's
                     value counts over the whole match set, with the other filters
                     applied and its own ignored (:func:`_count_by_filter`).

    Returns:
        ``(text, exit_code)``. On a parse/compile error, ``exit_code`` is non-zero
        and ``text`` is the error message with any reflected token XML-escaped
        (the caller writes it to stderr). On success, ``exit_code`` is 0 and
        ``text`` is the rendered banner / JSON (the caller writes it to stdout) —
        a valid query with zero matches is exit 0.
    """
    offset = int(offset)
    if offset < 0:
        return "lore search: --offset must be >= 0", 1
    if offset > _SQLITE_MAX_INT:
        return "lore search: --offset is out of range", 1
    if not -_SQLITE_MAX_INT - 1 <= int(limit) <= _SQLITE_MAX_INT:
        return "lore search: --limit is out of range", 1

    # --- parse + compile (errors → escaped stderr text, non-zero) ----------
    try:
        ast = _kql.parse(query)
        filters = filters or {}
        retired = () if _names_status(ast) else RETIRED_STATUSES
        exclude = () if "status" in filters else retired
        cq = _kql_compile.compile(
            ast,
            vault=vault,
            limit=limit,
            offset=offset,
            exclude_statuses=exclude,
            exclude_expired=bool(exclude),
            filters=filters,
        )
        cq_nothing_left_out = (
            _kql_compile.compile(ast, vault=vault, filters=filters) if exclude else None
        )
        cq_match_set = _kql_compile.compile(ast, vault=vault) if with_counts else None
    except _kql.KqlParseError as exc:
        return f"lore search: {xml_body_escape(str(exc))}", 1
    except ValueError as exc:
        return f"lore search: {xml_body_escape(str(exc))}", 1

    reverse_edge = _uses_reverse_edge_alias(ast)

    # --- execute (pure read; no writes, no commit) -------------------------
    conn = _index_store.open_index(env=env)
    try:
        hits, total = _fetch_hits(conn, cq)
        left_out, expired = (
            _count_left_out(conn, cq_nothing_left_out) if cq_nothing_left_out else (0, 0)
        )
        counts = (
            _count_by_filter(conn, cq_match_set, filters, retired=retired) if cq_match_set else None
        )
        config_stale = _config_is_stale(conn, config_mtime)
    finally:
        conn.close()

    stale = _index_is_stale(env, vault_roots) if vault_roots else False

    if as_json:
        return _render_json(
            hits,
            total=total,
            offset=offset,
            stale=stale,
            reverse_edge=reverse_edge,
            config_stale=config_stale,
            left_out=left_out,
            expired=expired,
            counts=counts,
        ), 0
    return _render_human(
        hits,
        total=total,
        offset=offset,
        stale=stale,
        reverse_edge=reverse_edge,
        config_stale=config_stale,
        left_out=left_out,
        expired=expired,
    ), 0
