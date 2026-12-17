"""``portage`` PR subcommands: merge and summarize.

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
from pathlib import Path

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
from ..eval_gate import merge_check
from ..eval_gate.setting import gate_enabled
from ..pairs import PairFormatError, split_pair


def add_pr_subparsers(sub) -> None:
    _add_merge(sub)
    _add_summarize(sub)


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
            "or through the host. When the change touches a merge-only or split-procedure eval case, the merge "
            "is refused (exit 2) unless --eval-state names a current merge-tier eval-gate "
            "state for that repo whose head is the PR's current head; --operator-directed "
            "does not waive it, and the merge is pinned to that head. When the group's "
            "[release].eval_gate is not true, a repo given no --eval-state is exempt."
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
        "--eval-state",
        action="append",
        default=[],
        metavar="repo_path=state_dir",
        help=(
            "The eval-gate state directory (from `portage eval-gate plan --tier merge`, run, "
            "and verified by `verdict`) for a repo. Repeatable, one per repo."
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


def _eval_gate_pins(pr_pairs: list[PRPair], eval_states: dict, provider, gate_on: bool = True) -> bool:
    """Run the merge-tier backstop over every pair; on success pin each verified pair to its head.

    Prints each refusal to stderr and returns False when any pair is refused, so nothing merges.
    """
    refusals = []
    for pair in pr_pairs:
        state = eval_states.get(str(Path(pair.repo_path).resolve()))
        refusal, head = merge_check.check_pair(
            pair.repo_path,
            state,
            lambda pair=pair: provider.pr.head_commit(pair.repo_path, pair.pr_number),
            gate_on,
        )
        if refusal:
            refusals.append(merge_check.format_refusal(pair.repo_path, refusal))
        pair.expected_head = head
    for text in refusals:
        print(text, file=sys.stderr)
    return not refusals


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
        eval_states = merge_check.parse_eval_states(args.eval_state)
    except ValueError as e:
        print(f"merge: {e}", file=sys.stderr)
        return 2

    provider = get_provider()
    refusal = _held_branch_refusal(pr_pairs, provider)
    if refusal:
        print(refusal, file=sys.stderr)
        return 2

    if not _eval_gate_pins(pr_pairs, eval_states, provider, gate_enabled(args.toml)):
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


# ---------------------------------------------------------------------------
# summarize
# ---------------------------------------------------------------------------


def _add_summarize(sub) -> None:
    p = sub.add_parser(
        "summarize",
        help="Fetch a PR's summarizer inputs through the VCS boundary.",
        description=(
            "Fetch a PR's summarizer inputs (metadata/diff/comments) through "
            "trailhead.vcs, with untrusted free-text fields marker-wrapped."
        ),
    )
    p.add_argument("repo_path")
    p.add_argument("pr_number")
    p.set_defaults(func=cmd_summarize)


def cmd_summarize(args: argparse.Namespace) -> int:
    if not Path(args.repo_path).is_dir():
        print(json.dumps({"error": f"not a directory: {args.repo_path}"}))
        return 1
    try:
        result = get_provider().pr.summary_inputs(args.repo_path, args.pr_number)
    except (RuntimeError, InvalidInputError) as e:
        print(json.dumps({"error": str(e)}))
        return 1
    print(json.dumps(result, indent=2))
    return 0
