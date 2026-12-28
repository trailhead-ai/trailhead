"""``portage`` PR subcommand: merge.

A thin consumer of ``trailhead.vcs``: it parses argv, calls ``get_provider().pr.merge``,
and reproduces the JSON output shape and exit codes. The provider owns the ordered-merge
logic and its refusals (the merge_order refusal, an invalid merge_method); the handler
surfaces those as a clean exit 2.
"""

from __future__ import annotations

import argparse
import json
import sys

from trailhead.vcs import get_provider
from trailhead.vcs.github import (
    InvalidInputError,
    ManifestReadError,
    MergeConfigError,
    MergeMethodInvalidError,
    MergeOrderRequiredError,
    PRPair,
)

from ..pairs import PairFormatError, split_pair


def add_pr_subparsers(sub) -> None:
    _add_merge(sub)


# ---------------------------------------------------------------------------
# merge
# ---------------------------------------------------------------------------


def _add_merge(sub) -> None:
    p = sub.add_parser(
        "merge",
        help="Merge camp-group PRs in dependency order.",
        description="Merge camp-group PRs in dependency order with safety checks.",
    )
    p.add_argument("--manifest", required=True, help="Path to the camp central manifest.json")
    p.add_argument("--toml", default=None, help="Path to the group TOML (for merge_order)")
    p.add_argument(
        "pairs",
        nargs="*",
        metavar="path:pr_number:member_name",
        help="One or more repo-path:pr-number:member_name pairs.",
    )
    p.set_defaults(func=cmd_merge)


def cmd_merge(args: argparse.Namespace) -> int:
    pr_pairs: list[PRPair] = []
    for pair_str in args.pairs:
        try:
            parts = split_pair(pair_str, max_parts=3)
        except PairFormatError as e:
            print(f"merge: {e}", file=sys.stderr)
            return 2
        if len(parts) < 3:
            print(
                f"merge: pair {pair_str!r} is missing member_name — expected "
                "path:pr_number:member_name (2-field basename back-fill has been removed "
                "because it silently corrupts merge_order keying)",
                file=sys.stderr,
            )
            return 2
        repo_path, pr_number, member_name = parts[0], parts[1], parts[2]
        pr_pairs.append(PRPair(repo_path=repo_path, pr_number=pr_number, member_name=member_name))

    try:
        result = get_provider().pr.merge(pr_pairs, args.manifest, toml_path=args.toml)
    except (
        InvalidInputError,
        ManifestReadError,
        MergeMethodInvalidError,
        MergeOrderRequiredError,
        MergeConfigError,
        RuntimeError,
    ) as e:
        print(str(e), file=sys.stderr)
        return 2

    print(json.dumps(result, indent=2))
    if result.get("failed") or result.get("skipped"):
        return 1
    return 0

