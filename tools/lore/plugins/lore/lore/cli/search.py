"""``lore search`` — the KQL-subset query facade over the derived index."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from .common import _resolve_config_path, _resolve_groups_dir


def cmd_search(args) -> int:
    """Run a KQL-subset query over the global derived index (the search facade).

    Parses → compiles → executes ONE read-only SQL query → renders. ``search`` is
    a PURE READER — it never writes, mutates, repairs, or rebuilds the index, and
    never bumps ``last-referenced-at``.

    Error hygiene: a parse/compile error prints ``lore search: <msg>`` on stderr
    (the reflected query token already XML-body-escaped by ``search.run_search``)
    and exits non-zero — never a traceback, never a silent empty result.

    ``--with-sidecar`` / ``--with-body`` (``--json`` only; otherwise exit 2) enrich
    each hit with the sidecar/body ``record show --json`` would return, so a bulk
    reader needs one search per page rather than one ``record show`` per record. A VALID
    query with zero matches prints an empty-result banner and exits 0.

    ``--filter NAME=VALUE`` narrows the hits (repeatable; a malformed one exits 2) and
    ``--counts`` (``--json`` only) reports each filter's value counts over the whole
    match set. Both are answered from the index, opening no record file.
    """
    from ..search import engine as search_mod
    from ..search import kql_compile as kql_compile_mod
    from ..vault import config as vault_config_mod
    from ..vault import layers as layers_mod

    # Vault root(s) for the coarse staleness stat (best-effort; never fail search).
    # Search always spans the resolved layers (personal + any shared/group vaults);
    # it never takes an arbitrary path — vault access stays CLI-resolved.
    vault_roots: list[str] = []
    try:
        try:
            all_layers = layers_mod.resolve_layers(
                cwd=Path.cwd(),
                groups_dir=_resolve_groups_dir(),
            )
            vault_roots = [str(lay.root.resolve()) for lay in all_layers]
        except Exception:
            vault_roots = []
        if not vault_roots:
            vault_roots = [str(Path(vault_config_mod.resolve_active_vault()))]
    except Exception:
        vault_roots = []

    # Config-freshness signal: pass the current config.json mtime so
    # run_search can warn when the index was built against an older config. No
    # config → None → no config-staleness note (vanilla).
    config_mtime = None
    config_path = _resolve_config_path()
    if config_path.exists():
        try:
            config_mtime = config_path.stat().st_mtime
        except OSError:
            config_mtime = None

    with_body = getattr(args, "with_body", False)
    with_sidecar = getattr(args, "with_sidecar", False) or with_body
    if with_sidecar and not getattr(args, "json", False):
        print("lore search: --with-sidecar and --with-body require --json", file=sys.stderr)
        return 2

    with_counts = getattr(args, "counts", False)
    if with_counts and not getattr(args, "json", False):
        print("lore search: --counts requires --json", file=sys.stderr)
        return 2

    filters: dict[str, list[str]] = {}
    for raw in getattr(args, "filters", []):
        name, sep, value = raw.partition("=")
        if not sep or name not in kql_compile_mod.FILTER_SQL:
            names = ", ".join(kql_compile_mod.FILTER_SQL)
            print(f"lore search: --filter takes NAME=VALUE, NAME one of {names}", file=sys.stderr)
            return 2
        if name == "age" and value not in kql_compile_mod.AGE_BUCKETS:
            buckets = ", ".join(kql_compile_mod.AGE_BUCKETS)
            print(f"lore search: --filter age takes one of {buckets}", file=sys.stderr)
            return 2
        filters.setdefault(name, []).append(value)

    text, code = search_mod.run_search(
        args.query,
        env=dict(os.environ),
        vault=None,
        vault_roots=vault_roots or None,
        limit=args.limit,
        offset=args.offset,
        as_json=getattr(args, "json", False),
        config_mtime=config_mtime,
        filters=filters,
        with_counts=with_counts,
    )
    if code == 0 and with_sidecar:
        text = _attach_sidecars(text, with_body=with_body)
    if code == 0:
        print(text)
    else:
        print(text, file=sys.stderr)
    return code


def _attach_sidecars(text: str, *, with_body: bool) -> str:
    """Add ``record_id``/``name``/``sidecar`` (and ``body``) to each JSON hit.

    Reads each hit through the helper ``record show --json`` uses; a record that
    can no longer be read gets ``null`` rather than failing the whole search.
    """
    import json

    from .record import read_record_for_search

    payload = json.loads(text)
    for hit in payload["hits"]:
        name = hit["id"].rsplit("/", 1)[-1]
        record_id = f"{hit['kind']}/{name}"
        hit["record_id"] = record_id
        hit["name"] = name
        read = read_record_for_search(record_id, hit["vault"])
        hit["sidecar"] = read[0] if read else None
        if with_body:
            hit["body"] = read[1] if read else None
    return json.dumps(payload, indent=2)


def add_search_subparser(sub) -> None:
    """Register the ``search`` command parser."""
    p_search = sub.add_parser(
        "search",
        help="Query the global lore index with the KQL-subset facade",
    )
    p_search.add_argument(
        "query",
        help="KQL-subset query string (e.g. 'kind:spec and area:billing')",
    )
    p_search.add_argument(
        "--json",
        action="store_true",
        default=False,
        help="Emit structured JSON instead of the human banner",
    )
    p_search.add_argument(
        "--with-sidecar",
        action="store_true",
        default=False,
        help=(
            "With --json: add record_id and the record's sidecar (as "
            "`record show --json` returns it) to each hit; null when the record "
            "can no longer be read"
        ),
    )
    p_search.add_argument(
        "--with-body",
        action="store_true",
        default=False,
        help="With --json: also add each hit's body (implies --with-sidecar); null when unreadable",
    )
    p_search.add_argument(
        "--filter",
        dest="filters",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help=(
            "Keep only results with this value; NAME is kind, vault (the path a hit "
            "reports), status, age (past-week, past-month, past-quarter, older, undated; "
            "by last update) or author ('(unattributed)' for none). Repeat it: several "
            "values of one NAME widen it, different NAMEs all apply"
        ),
    )
    p_search.add_argument(
        "--counts",
        action="store_true",
        default=False,
        help=(
            "With --json: add counts, how many results each kind, vault, status, age and "
            "author value has over every match (not just this page), with the other "
            "--filter NAMEs applied and its own ignored. Unless a status is named, every "
            "count leaves out superseded and dropped records, and every count but the "
            "status ones leaves out done tasks and completed specs that have expired "
            "(30 days without an update, and no unfinished spec or parent)"
        ),
    )
    p_search.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Maximum number of results (default 20)",
    )
    p_search.add_argument(
        "--offset",
        type=int,
        default=0,
        help=(
            "Skip this many results (default 0). With --limit, walks a result "
            "set in bounded pages; the ordering is total, so pages neither skip "
            "nor repeat rows."
        ),
    )
    p_search.set_defaults(func=cmd_search)
