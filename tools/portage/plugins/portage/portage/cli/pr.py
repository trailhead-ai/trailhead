"""``portage`` PR subcommand: merge.

All are thin consumers of ``trailhead.vcs``: each parses argv, calls the matching
``get_provider().pr`` method, and reproduces the JSON output shape + exit codes.
The provider owns the ordered-merge logic and the safety gates (the merge_order
refusal and the fail-closed ``auto_merge`` gate, which only ``--operator-directed``
passes when auto_merge is off); the ``merge`` handler surfaces those refusals as a
clean exit 2.
"""

from __future__ import annotations

import argparse
import json
import sys

from trailhead.vcs import get_provider
from trailhead.vcs.github import (
    AutoMergeDisabledError,
    InvalidInputError,
    ManifestReadError,
    MergeConfigError,
    MergeMethodInvalidError,
    MergeOrderRequiredError,
    PRPair,
)

from .. import holds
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
        description=(
            "Merge camp-group PRs in dependency order with safety checks. A PR whose head "
            "branch is held (`portage hold`) is refused before any merge, whatever "
            "--operator-directed says; a hold is local to this machine's portage state "
            "directory and the repo's real path, so it does not bind a merge made by hand "
            "or through the host."
        ),
    )
    p.add_argument("--manifest", required=True, help="Path to the camp central manifest.json")
    p.add_argument("--toml", default=None, help="Path to the group TOML (for merge_order)")
    p.add_argument(
        "--operator-directed",
        action="store_true",
        help=(
            "The operator explicitly told the caller to merge these PRs. Required "
            "to merge when [release].auto_merge is unset/false; a PR approval on "
            "the host does not substitute for it. Never pass it on your own judgment."
        ),
    )
    p.add_argument(
        "pairs",
        nargs="*",
        metavar="path:pr_number:member_name",
        help="One or more repo-path:pr-number:member_name pairs.",
    )
    p.set_defaults(func=cmd_merge)


def _held_branch_refusal(pr_pairs: list[PRPair], provider) -> str | None:
    """Refusal message for the first pair whose head branch is held, else None.

    Runs before the merge. A repo with no hold at all is never asked about its
    PR. Otherwise the PR's own head branch decides (a camp worktree may have any
    branch checked out), read through the provider's runner; when it cannot be
    determined, the pair is refused rather than guessed at.
    """
    for pair in pr_pairs:
        if not holds.has_any_hold(pair.repo_path):
            continue
        branch = provider.pr.head_branch(pair.repo_path, pair.pr_number)
        if branch is not None and holds.BRANCH_PATTERN.fullmatch(branch):
            if not holds.is_held(pair.repo_path, branch):
                continue
        shown = branch or "<unreadable>"
        return (
            f"portage: merge refused — branch '{shown}' of {pair.repo_path} is held "
            "(`portage hold`), so it is never merged from here. An operator lifts it with: "
            f"portage release {pair.repo_path} {shown}"
        )
    return None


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

    provider = get_provider()
    refusal = _held_branch_refusal(pr_pairs, provider)
    if refusal:
        print(refusal, file=sys.stderr)
        return 2

    try:
        result = provider.pr.merge(
            pr_pairs,
            args.manifest,
            toml_path=args.toml,
            operator_directed=args.operator_directed,
        )
    except (
        AutoMergeDisabledError,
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

