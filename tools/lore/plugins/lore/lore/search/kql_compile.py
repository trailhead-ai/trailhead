"""KQL AST → SQL compiler.

Compiles a backend-agnostic KQL AST (produced by ``kql.py``) into a parameterized
SQL fragment set for execution against the realized index schema (``lore/search/index.py``).

No I/O, no sqlite execution, no imports from kql.py — takes AST node objects and
returns a :class:`CompiledQuery`. The caller executes the query.

NOTE: This module intentionally omits ``from __future__ import annotations``.  The
``@dataclass`` machinery looks up ``cls.__module__`` in ``sys.modules`` when
annotations are stored as strings (which ``from __future__ import annotations``
forces). The ``load_script`` test harness loads this module via ``importlib.util``
without registering it in ``sys.modules``, so string-annotation mode would crash
(same gotcha as ``kql.py``).

**Full-text is a SQL-composable predicate.**

The earlier design treated FTS ``MATCH`` and SQL ``WHERE`` as two independent
channels rejoined with a hard-coded top-level ``AND``. That broke boolean
composition: ``not foo`` produced a leading-``NOT`` MATCH (FTS5 syntax error) and
``foo or kind:spec`` silently dropped the OR (too-narrow result set). The fix:
compile each ``FullText(term)`` / ``Phrase(text)`` node to a SQL predicate

    records.rowid IN (SELECT rowid FROM record_fts WHERE record_fts MATCH ?)

with the sanitized single-term/phrase MATCH string as a BOUND param. ``And``/``Or``/
``Not``/``Group`` then compose these full-text predicates and the scalar/facet
predicates UNIFORMLY as SQL boolean (``(L) AND (R)``, ``(L) OR (R)``, ``NOT (X)``).
Every combination is now correct:
  - ``foo or kind:spec`` → ``(rowid IN (… MATCH ?)) OR (records.kind = ?)``
  - ``not foo``          → ``NOT (rowid IN (… MATCH ?))`` (no FTS syntax error)
  - ``kind:spec not foo`` → ``(records.kind = ?) AND (NOT (rowid IN (… MATCH ?)))``

**Exact SELECT shape:**

  SELECT records.* FROM records
  [LEFT JOIN (SELECT rowid, bm25(...) AS score FROM record_fts WHERE record_fts
    MATCH ? LIMIT -1) rank ON rank.rowid = records.rowid]  -- only when query has FTS
  WHERE <predicates — full-text predicates live inline in the tree>
  ORDER BY <ranking>
  LIMIT ?

The ``JOIN`` is present only when the query carries full-text; the full-text
MATCH predicates themselves stay inline in WHERE (see ``_FTS_PREDICATE`` — the
JOIN exists purely to compute the ranking score once, not to filter rows). The
SELECT list is ``records.*`` (not ``*``) because the JOIN puts a second relation
in scope, making an unqualified ``*`` ambiguous.

Use ``CompiledQuery.full_query()`` to obtain the assembled SQL; it is positionally
aligned with ``CompiledQuery.params``.

**Ranking (bm25 weights + sign).**

When the query carries ANY full-text term, order by bm25 with the locked weights
``(3.0, 2.0, 1.0)`` for ``(title, keywords, body)``, best-first = ASC (bm25 is
negative). The score is computed by a ``LEFT JOIN`` against a subquery that runs
the FTS ``MATCH`` and ``bm25(...)`` once, with a single bind param — never a
correlated scalar subquery re-run once per candidate row in the ``ORDER BY``:

  LEFT JOIN (
    SELECT rowid, bm25(record_fts, 3.0, 2.0, 1.0) AS score
    FROM record_fts
    WHERE record_fts MATCH ?
    LIMIT -1
  ) rank ON rank.rowid = records.rowid
  ...
  ORDER BY rank.score IS NULL, rank.score ASC, updated_at DESC, last_referenced_at DESC

**Why the inner ``LIMIT -1``.** A plain subquery here — without it — is NOT safe
from re-running per row: SQLite's query flattening optimizer folds a flattenable
``LEFT JOIN (SELECT …) rank ON …`` straight into the outer join, turning the FTS
``MATCH`` into a per-row, rowid-constrained scan (``EXPLAIN QUERY PLAN`` shows
``SCAN record_fts VIRTUAL TABLE INDEX 0:=M3 LEFT-JOIN`` — the ``=`` means the
match is constrained by the outer row's rowid). That reintroduces the exact
per-candidate-row bm25 recomputation this JOIN exists to remove, just wearing a
join instead of a correlated-subquery costume — same cost, different shape. A
subquery carrying a ``LIMIT`` is disqualified from flattening, so ``LIMIT -1``
(a no-op on the result set — a real row cap is always a non-negative integer)
forces SQLite to compute the subquery as its own materialized step exactly once
(``MATERIALIZE rank`` feeding an unconstrained ``SCAN record_fts VIRTUAL TABLE
INDEX 0:M3``). ``WITH rank AS MATERIALIZED (...)`` achieves the same query
shape but needs SQLite ≥ 3.35 (2021); this repo's ``pyproject.toml`` pins
``requires-python = ">=3.11"``, which is a language-version floor, not a
promise about the ``sqlite3`` build linked against a given interpreter (a
system/homebrew/distro Python often links whatever ``libsqlite3`` the OS
ships, which can be older) — so ``LIMIT -1``, which has forced this same
non-flattening behavior since long before 3.35, is the version-safe choice.

The ``IS NULL`` leading key pushes rows that do not match the ranking expression
(NULL score — the LEFT JOIN found no matching ``rank`` row) AFTER the matched
(negative) rows; ``updated_at DESC, last_referenced_at DESC`` is a stable
tiebreak. A PURE-FACET query (no full-text node at all) has no JOIN and orders by
``updated_at DESC, last_referenced_at DESC`` (no bm25).

**Bound-param ORDER (positionally aligned with full_query()):**
  1. The ranking-JOIN MATCH param (the OR-combined positive-full-text expr) —
     emitted ONCE, because a JOIN clause precedes WHERE positionally and the score
     is computed a single time. Only present when the query has full-text.
  2. WHERE-clause params in AST tree order (each scalar/facet value AND each
     full-text MATCH string).
  3. The ``LIMIT ?`` value, always last.

**Alias resolution:**
  ``area`` → ``related-area``,  ``phase`` → ``related-phases``,  ``keyword`` → ``keywords``
  Real keys (``related-area``, ``related-phases``, ``keywords``) pass through unchanged.

**Indexed-label selectors:**
  ``LabelEq(key, value)`` → ``EXISTS(SELECT 1 FROM record_labels WHERE id=records.id
  AND key=? AND value=?)``;  ``LabelExists(key)`` → the same EXISTS without the
  ``value`` predicate. BOTH ``key`` and ``value`` are BIND params — never
  interpolated (the dot-for-slash key decoding happens in ``kql.py``, so ``key`` is
  already the real stored key). ``annotations`` have NO selector.

**Scalar field → column mapping:**
  ``kind``, ``status``, ``repo``, ``team``, ``product``, ``suite`` (identity).

**Comparison field → column mapping:**
  ``created-at`` → ``created_at``,  ``updated-at`` → ``updated_at``,
  ``last-referenced-at`` → ``last_referenced_at``.

**Scope:**
  ``vault=X`` → ``AND records.vault = ?`` bound;  ``vault=None`` → no vault predicate.

**Security — injection defense (REQUIRED):**

  *Scalar WHERE values* (field/facet/comparison values, vault, LIMIT) are BIND
  PARAMS — never string-interpolated. SQL injection via any value is structurally
  impossible in the compiled SQL. Column names come ONLY from the fixed allowlist
  maps; an unmapped field is a generic ``ValueError`` (no reflected token).

  *Comparison op* is validated against the fixed ``{">=","<=",">","<"}`` set with a
  plain ``if … raise`` (NOT ``assert`` — ``assert`` is stripped under ``python -O``).
  The error message is generic (no reflected ``op`` value → no log injection).

  *FTS MATCH strings* are bound as ``?`` params, but the FTS5 ``MATCH`` mini-language
  interprets the string contents, so each token is run through a STRICT ALLOWLIST
  sanitizer: a token that does not fully match ``^[A-Za-z0-9_]+$`` (or that is a
  reserved bare operator ``AND``/``OR``/``NOT``) is wrapped as a quoted FTS5 string
  literal (``"…"`` with internal ``"`` stripped) so it is treated as a literal token,
  never as FTS5 syntax (``*``, ``(``, ``)``, ``NEAR(…)``, ``^``, ``col:`` filter,
  prefix ``foo*`` all become inert literals). Phrase text is ALWAYS wrapped in
  ``"…"``. A token that is empty after sanitizing raises a generic compile error
  rather than silently matching nothing.
"""

import re
from dataclasses import dataclass


# ---------------------------------------------------------------------------
# Alias + column maps (the ONLY source of SQL column names — no raw fallthrough)
# ---------------------------------------------------------------------------

_FACET_ALIAS_MAP = {
    "area": "related-area",
    "phase": "related-phases",
    "keyword": "keywords",
}

_SCALAR_COL_MAP = {
    "kind": "kind",
    "status": "status",
    "repo": "repo",
    "team": "team",
    "product": "product",
    "suite": "suite",
}

_COMPARE_COL_MAP = {
    "created-at": "created_at",
    "updated-at": "updated_at",
    "last-referenced-at": "last_referenced_at",
}

#: The ``author`` filter value standing for a record that names no author.
UNATTRIBUTED = "(unattributed)"

#: Every ``age`` filter value: days since ``updated-at``, a boundary belonging to the
#: bucket it closes; a record whose ``updated-at`` is not a date is ``undated``.
AGE_BUCKETS = ("past-week", "past-month", "past-quarter", "older", "undated")

#: Filter name → the SQL expression giving a record's value for it. The one definition
#: both narrowing by a filter and counting its values read, so a count equals the hits
#: that filter returns. Fixed text: no caller value is ever part of it.
FILTER_SQL = {
    "kind": "records.kind",
    "vault": "records.vault",
    "status": "records.status",
    "age": (
        "CASE WHEN julianday(records.updated_at) IS NULL THEN 'undated' "
        "WHEN julianday('now') - julianday(records.updated_at) <= 7 THEN 'past-week' "
        "WHEN julianday('now') - julianday(records.updated_at) <= 30 THEN 'past-month' "
        "WHEN julianday('now') - julianday(records.updated_at) <= 90 THEN 'past-quarter' "
        "ELSE 'older' END"
    ),
    "author": (
        "COALESCE((SELECT s.created_by FROM record_summary s WHERE s.id = records.id), "
        f"'{UNATTRIBUTED}')"
    ),
}

#: Days without an update after which finished work expires, the same in every vault.
EXPIRY_DAYS = 30

#: 1 for an **expired** record, else 0: a done task or completed spec last updated
#: :data:`EXPIRY_DAYS` ago or more that belongs to no unfinished spec or parent. A task
#: belongs to its parent and to every spec it links to as related; a spec belongs to its
#: parent only. Only the owner named directly counts, not that owner's own parent. A date
#: that cannot be read never expires a record.
#:
#: Links are read from ``record_link``, whose rows are the links a record makes itself: the
#: ``related-<kind>`` facets also hold the reverse edges a reindex adds, so a spec's link to
#: a task would read as the task's. A link names no vault, so an unfinished record of that
#: kind and name in any vault counts as the owner: when unsure, a record stays visible.
#: The ``IN`` subquery does not refer to the outer row, so SQLite runs it once per search,
#: and ``CROSS JOIN`` starts it from the few unfinished records instead of every link.
#: Fixed text: no caller value is ever part of it.
EXPIRED_SQL = (
    "((records.kind, records.status) IN (VALUES ('task', 'done'), ('spec', 'complete')) "
    f"AND COALESCE(julianday('now') - julianday(records.updated_at) >= {EXPIRY_DAYS}, 0) "
    "AND records.id NOT IN ("
    "SELECT member.id FROM records owner "
    "CROSS JOIN record_link l ON l.target_name = owner.name AND l.target_kind = owner.kind "
    "JOIN records member ON member.id = l.id "
    "WHERE owner.status NOT IN ('done', 'complete', 'dropped', 'superseded') "
    "AND (l.type = 'parent' "
    "OR (l.type = 'related' AND owner.kind = 'spec' AND member.kind = 'task'))))"
)

_VALID_OPS = frozenset({">=", "<=", ">", "<"})


# ---------------------------------------------------------------------------
# FTS token sanitizers (strict allowlist)
# ---------------------------------------------------------------------------

# A token that fully matches this is a safe bare FTS5 term. Hyphen and dot are
# excluded even though unicode61 splits on them at the tokenizer level: FTS5's
# *query-expression* grammar re-parses an unquoted hyphenated/dotted bareword as a
# column-filter reference (e.g. "auth-service" -> "no such column: service",
# "phi-scrubber.v2" -> "fts5: syntax error near \".\""), so such tokens must fall
# through to the quoted-literal path instead.
_FTS_BARE_SAFE = re.compile(r"^[A-Za-z0-9_]+$")

# Reserved bare FTS5 operators — must be wrapped even though they pass the regex.
_FTS5_RESERVED_OPS = frozenset({"AND", "OR", "NOT"})


def _clean_for_literal(raw: str) -> str:
    """Strip characters that cannot live inside an FTS5 quoted literal.

    Interior double quotes would terminate the literal; backslashes have no role in
    FTS5 — both are removed so what remains is inert literal text.
    """
    return raw.replace('"', "").replace("\\", "")


def _sanitize_bare_term(raw: str) -> str:
    """Sanitize a bare ``FullText`` term into a single-token MATCH string.

    Strict allowlist: a token that fully matches ``^[A-Za-z0-9_]+$`` and is not a
    reserved bare operator is emitted as-is (so ``foo`` → ``foo`` per the
    MATCH encoding). Anything else is wrapped as a quoted FTS5 string literal so it
    is treated as a literal token, never FTS5 syntax. Raises ``ValueError`` on a
    token that is empty after stripping interior quotes (generic message — no
    reflected raw token).
    """
    if _FTS_BARE_SAFE.match(raw) and raw.upper() not in _FTS5_RESERVED_OPS:
        return raw
    cleaned = _clean_for_literal(raw)
    if not cleaned.strip():
        raise ValueError("empty full-text term after sanitizing")
    return f'"{cleaned}"'


def _sanitize_phrase_text(raw: str) -> str:
    """Sanitize a ``Phrase`` text token — ALWAYS a quoted FTS5 phrase literal.

    Interior double quotes are stripped so they cannot break the outer quoting.
    Raises ``ValueError`` if the phrase is empty after stripping (generic message).
    """
    cleaned = _clean_for_literal(raw)
    if not cleaned.strip():
        raise ValueError("empty phrase after sanitizing")
    return f'"{cleaned}"'


# ---------------------------------------------------------------------------
# CompiledQuery
# ---------------------------------------------------------------------------


@dataclass
class CompiledQuery:
    """Output of ``compile(ast)``.

    Attributes:
        where:       The SQL WHERE clause fragment (without the ``WHERE`` keyword).
                     Full-text predicates (``records.rowid IN (SELECT rowid FROM
                     record_fts WHERE record_fts MATCH ?)``) are inline in the tree.
        params:      Ordered bind params, positionally aligned with ``full_query()``:
                     the ranking-JOIN MATCH param (once, only when ``has_fts`` —
                     the JOIN precedes WHERE positionally), then WHERE params (tree
                     order incl. each MATCH string), then the LIMIT value.
        order_by:    The ORDER BY clause string (without the ``ORDER BY`` keyword).
                     Always ends in the unique ``records.id`` tiebreak, making it a
                     TOTAL order — the precondition for OFFSET paging to be sound.
        limit:       The LIMIT value (int).
        offset:      The OFFSET value (int, >= 0). Rows to skip in the total order.
        has_fts:     True when the query contains at least one full-text node.
        rank_match:  The OR-combined POSITIVE full-text MATCH expression used by the
                     bm25 ranking JOIN (empty string for a pure-facet query).
        join_clause: The ``LEFT JOIN (...) rank ON ...`` clause computing the bm25
                     score once per matching row (empty string when ``has_fts`` is
                     False — a pure-facet query has no JOIN at all).
    """

    where: str
    params: list
    order_by: str
    limit: int
    offset: int
    has_fts: bool
    rank_match: str
    join_clause: str = ""

    def full_query(self) -> str:
        """Assemble the full SELECT statement.

        ``records.*`` (not ``*``) because the optional ranking JOIN puts a second
        relation in scope, making an unqualified ``*`` ambiguous.

        Returns a SQL string with ``?`` placeholders positionally aligned with
        ``self.params``.
        """
        parts = ["SELECT records.* FROM records"]
        if self.join_clause:
            parts.append(self.join_clause)
        if self.where:
            parts.append(f"WHERE {self.where}")
        parts.append(f"ORDER BY {self.order_by}")
        parts.append("LIMIT ? OFFSET ?")
        return "\n".join(parts)


# ---------------------------------------------------------------------------
# Internal compiler state
# ---------------------------------------------------------------------------

_FTS_PREDICATE = "records.rowid IN (SELECT rowid FROM record_fts WHERE record_fts MATCH ?)"

# Recency first, then the unique `records.id` tiebreak. Records written in one
# batch share a timestamp, so recency narrows ties but does not break them; the
# id makes the key a TOTAL order, which is what OFFSET paging needs to be free
# of skips and repeats. Every ORDER BY the compiler emits ends in this tail.
_ORDER_TAIL = "updated_at DESC, last_referenced_at DESC, records.id ASC"


class _Compiler:
    """Walks the AST and builds a single uniform SQL predicate channel.

    Each ``_compile_*`` returns ``(sql_frag, params)``. Full-text nodes compile to
    the ``_FTS_PREDICATE`` with their sanitized MATCH string as a bound param, so
    the boolean nodes (And/Or/Not/Group) compose them with scalar/facet predicates
    uniformly. Positive (non-negated) full-text MATCH strings are collected in
    ``self.positive_fts`` for the bm25 ranking subquery; ``self._negated`` tracks
    whether the current subtree sits under an odd number of ``Not`` nodes.
    """

    def __init__(self):
        self.positive_fts: list = []
        self._negated = False

    def _compile_node(self, node) -> tuple:
        type_name = type(node).__name__
        handler = {
            "FieldEq": self._compile_field_eq,
            "FacetMembership": self._compile_facet_membership,
            "LabelEq": self._compile_label_eq,
            "LabelExists": self._compile_label_exists,
            "FullText": self._compile_fulltext,
            "Phrase": self._compile_phrase,
            "Compare": self._compile_compare,
            "And": self._compile_and,
            "Or": self._compile_or,
            "Not": self._compile_not,
            "Group": self._compile_group,
        }.get(type_name)
        if handler is None:
            raise ValueError("unknown AST node type")
        return handler(node)

    # -- leaf nodes ----------------------------------------------------------

    def _compile_field_eq(self, node) -> tuple:
        col = _SCALAR_COL_MAP.get(node.field)
        if col is None:
            col = _COMPARE_COL_MAP.get(node.field)
        if col is None:
            # Columns come ONLY from the fixed allowlist maps — no raw fallthrough
            # (structural injection guard). Generic message: no reflected field.
            raise ValueError("unknown field")
        return f"records.{col} = ?", [node.value]

    def _compile_facet_membership(self, node) -> tuple:
        facet = _FACET_ALIAS_MAP.get(node.facet, node.facet)
        # NOTE: ``facet`` is passed as a BIND param (``f.facet = ?``) — it is a VALUE,
        # not a SQL column name, so a facet name need not be allowlisted (unlike the
        # column-name fallthroughs above, which were removed). Do not "fix" this into
        # an allowlist lookup: an unmapped facet name is a safe literal here.
        sql = (
            "EXISTS (SELECT 1 FROM record_facet f "
            "WHERE f.id = records.id AND f.facet = ? AND f.value = ?)"
        )
        return sql, [facet, node.value]

    def _compile_label_eq(self, node) -> tuple:
        # NOTE: ``key`` and ``value`` are BIND params (``key = ? AND value = ?``) —
        # both are VALUES, never SQL column names, so a label key/value containing
        # SQL metachars is structurally inert (mirrors FacetMembership). Do NOT
        # string-interpolate either — this is a hard security requirement.
        sql = "EXISTS (SELECT 1 FROM record_labels WHERE id = records.id AND key = ? AND value = ?)"
        return sql, [node.key, node.value]

    def _compile_label_exists(self, node) -> tuple:
        # ``key`` is a BIND param (existence-only — no value predicate).
        sql = "EXISTS (SELECT 1 FROM record_labels WHERE id = records.id AND key = ?)"
        return sql, [node.key]

    def _compile_fulltext(self, node) -> tuple:
        match_str = _sanitize_bare_term(node.term)
        if not self._negated:
            self.positive_fts.append(match_str)
        return _FTS_PREDICATE, [match_str]

    def _compile_phrase(self, node) -> tuple:
        match_str = _sanitize_phrase_text(node.text)
        if not self._negated:
            self.positive_fts.append(match_str)
        return _FTS_PREDICATE, [match_str]

    def _compile_compare(self, node) -> tuple:
        op = node.op
        if op not in _VALID_OPS:
            # Generic message — must NOT reflect the raw op value (log injection).
            # Plain `if`, not `assert` (assert is stripped under `python -O`).
            raise ValueError("invalid comparison operator")
        col = _COMPARE_COL_MAP.get(node.field)
        if col is None:
            col = _SCALAR_COL_MAP.get(node.field)
        if col is None:
            raise ValueError("unknown field")
        return f"records.{col} {op} ?", [node.value]

    # -- boolean nodes -------------------------------------------------------

    def _compile_and(self, node) -> tuple:
        ls, lp = self._compile_node(node.left)
        rs, rp = self._compile_node(node.right)
        return _combine_sql(ls, rs, "AND"), lp + rp

    def _compile_or(self, node) -> tuple:
        ls, lp = self._compile_node(node.left)
        rs, rp = self._compile_node(node.right)
        return _combine_sql(ls, rs, "OR"), lp + rp

    def _compile_not(self, node) -> tuple:
        prev = self._negated
        self._negated = not prev
        inner_sql, inner_params = self._compile_node(node.operand)
        self._negated = prev
        sql_frag = f"NOT ({inner_sql})" if inner_sql else ""
        return sql_frag, inner_params

    def _compile_group(self, node) -> tuple:
        inner_sql, inner_params = self._compile_node(node.inner)
        sql_frag = f"({inner_sql})" if inner_sql else ""
        return sql_frag, inner_params


def _combine_sql(left_sql: str, right_sql: str, op: str) -> str:
    """Combine two SQL fragments with a boolean operator, each side parenthesized."""
    if left_sql and right_sql:
        return f"({left_sql}) {op} ({right_sql})"
    return left_sql or right_sql


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def compile(
    ast, *, vault=None, limit=20, offset=0, exclude_statuses=(), exclude_expired=False, filters=None
) -> CompiledQuery:
    """Compile a KQL AST to a parameterized SQL fragment set.

    Args:
        ast:   Root AST node produced by ``kql.parse()``.
        vault: When provided, add ``records.vault = ?`` to the WHERE; ``None`` adds
               no vault predicate (all vaults).
        limit: Maximum rows to return (default 20, per spec lock). Coerced to int.
        offset: Rows to skip in the total order (default 0). Coerced to int.
                Sound only because ``order_by`` is a total order — see
                :class:`CompiledQuery`.
        exclude_statuses: Statuses whose records the WHERE leaves out
                (``records.status NOT IN (...)``, each status a bound param).
                Empty adds no status predicate.
        exclude_expired: Leave out expired records (:data:`EXPIRED_SQL`).
        filters: ``{filter name: [values]}`` over :data:`FILTER_SQL`'s names. A record
                passes a filter when it has any of its values, and must pass every
                filter. Values are bound params; an unknown name is a ``ValueError``.

    Returns:
        A :class:`CompiledQuery` whose ``params`` is positionally aligned with
        ``full_query()`` (the rank-JOIN MATCH param once when full-text is present,
        then WHERE params, then the LIMIT value, then the OFFSET value).
    """
    limit = int(limit)
    offset = int(offset)

    compiler = _Compiler()
    sql_frag, where_params = compiler._compile_node(ast)

    has_fts = bool(compiler.positive_fts)

    final_params: list = []

    if has_fts:
        rank_match = " OR ".join(compiler.positive_fts)
        # The JOIN computes bm25 ONCE via a single unconstrained scan of
        # record_fts. A plain subquery here would be flattened by SQLite's query
        # optimizer straight into the outer join, turning the MATCH into a
        # per-row, rowid-constrained scan (EXPLAIN QUERY PLAN shows
        # `SCAN record_fts ... 0:=M3 LEFT-JOIN`) — the exact per-candidate-row
        # re-run this JOIN exists to avoid, just wearing a join instead of a
        # correlated-subquery costume. The inner `LIMIT -1` is a no-op on the
        # result (a real LIMIT would be a positive integer) but it disqualifies
        # the subquery from flattening, so SQLite must compute it as its own
        # materialized step (EXPLAIN QUERY PLAN shows `MATERIALIZE rank` +
        # `SCAN record_fts ... 0:M3`, no `=`). This works on any SQLite version
        # — unlike `WITH rank AS MATERIALIZED (...)`, which needs 3.35+ and
        # isn't a version this repo's stdlib-only `sqlite3` can guarantee is
        # linked. The JOIN clause precedes WHERE positionally, so its param is
        # bound first.
        join_clause = (
            "LEFT JOIN (\n"
            "    SELECT rowid, bm25(record_fts, 3.0, 2.0, 1.0) AS score\n"
            "    FROM record_fts WHERE record_fts MATCH ?\n"
            "    LIMIT -1\n"
            ") rank ON rank.rowid = records.rowid"
        )
        final_params.append(rank_match)
        # NULL (unmatched) rows sort LAST (the LEFT JOIN found no `rank` row);
        # matched (negative) rows sort ASC = best first.
        order_by = f"rank.score IS NULL, rank.score ASC, {_ORDER_TAIL}"
    else:
        rank_match = ""
        join_clause = ""
        order_by = _ORDER_TAIL

    where_parts = []

    if sql_frag:
        where_parts.append(f"({sql_frag})")
        final_params.extend(where_params)

    if vault is not None:
        where_parts.append("records.vault = ?")
        final_params.append(vault)

    if exclude_statuses:
        placeholders = ",".join("?" for _ in exclude_statuses)
        where_parts.append(f"records.status NOT IN ({placeholders})")
        final_params.extend(exclude_statuses)

    if exclude_expired:
        where_parts.append(f"NOT {EXPIRED_SQL}")

    for filter_name, values in (filters or {}).items():
        if filter_name not in FILTER_SQL:
            raise ValueError("unknown filter")
        placeholders = ",".join("?" for _ in values)
        where_parts.append(f"{FILTER_SQL[filter_name]} IN ({placeholders})")
        final_params.extend(values)

    where = " AND ".join(where_parts) if where_parts else "1"

    final_params.append(limit)
    final_params.append(offset)

    return CompiledQuery(
        where=where,
        params=final_params,
        order_by=order_by,
        limit=limit,
        offset=offset,
        has_fts=has_fts,
        rank_match=rank_match,
        join_clause=join_clause,
    )
