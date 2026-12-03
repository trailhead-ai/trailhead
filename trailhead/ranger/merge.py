"""ranger merge: merge a hold-free pull request as the merge identity, pinned to the head that was checked.

merge_pull_request is the callable the CLI wraps. Order matters: the group's automatic-merging gate runs
before anything is read, so a group with it off makes no forge call. The hold check then runs; any hold
code not covered by an override refuses. An override covers only the head commit it was given against, so
a later push re-holds. The merge itself is checkout-free (repository by owner/name), carries
--match-head-commit with the checked head and never an admin bypass. A refusal that is not a hold is
`merge-refused` with the forge's reason, plus `head-moved` when the forge says the head changed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from trailhead.paths import config_dir
from trailhead.ranger.holds import Hold, MergeCheck
from trailhead.vcs import github
from trailhead.vcs import runner as rp
from trailhead.vcs.untrusted import wrap_untrusted

AUTOMATIC_MERGING_OFF = "automatic-merging-off"
MERGE_REFUSED = "merge-refused"
HEAD_MOVED = "head-moved"
_GROUP_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")


class MergeConfigError(Exception):
    """The group file names a merge method the hub cannot merge with."""


@dataclass
class MergeResult:
    merged: bool
    head: str | None = None
    strategy: str | None = None
    branch_deleted: bool = False
    codes: list[str] = field(default_factory=list)
    holds: list[Hold] = field(default_factory=list)
    reason: str | None = None

    def as_json(self) -> dict:
        if self.merged:
            return {"merged": True, "head": self.head, "strategy": self.strategy, "branch_deleted": self.branch_deleted}
        return {
            "merged": False, "head": self.head, "codes": self.codes, "reason": self.reason,
            "holds": [h.as_json() for h in self.holds],
        }


def group_release(group: str, env: dict[str, str]) -> Path:
    if not _GROUP_NAME.fullmatch(group):
        raise ValueError(f"{group!r} is not a group name")
    return config_dir("camp", env=env) / "groups" / f"{group}.toml"


def _forge_text(text: str) -> str:
    """Text the forge (and so whoever wrote it) supplied, fenced for the hub."""
    return wrap_untrusted(text, source="forge-refusal")


def _refused(code: str, reason: str, head: str | None = None, *, also: tuple[str, ...] = ()) -> MergeResult:
    return MergeResult(False, head=head, codes=[code, *also], reason=reason)


def merge_pull_request(
    repo: str,
    pr: int,
    *,
    group_toml: Path,
    check,
    overrides: frozenset[str],
    override_head: str | None,
    runner: rp.Runner,
) -> MergeResult:
    """Merge repo#pr, or say why not.

    *check* is a zero-argument callable returning the MergeCheck (run only once automatic merging is on).
    Raises ForgeReadError or HoldCheckError when a read cannot be completed, MergeConfigError when the group's
    merge_method is not one the hub can merge with.
    """
    if not github._load_auto_merge(str(group_toml)):
        return _refused(AUTOMATIC_MERGING_OFF, "the group's [release].auto_merge is not true; the hub never merges")
    try:
        method = github._load_merge_method(str(group_toml))
        github.resolve_merge_strategy(method, frozenset())
    except github.MergeMethodInvalidError as exc:
        raise MergeConfigError(str(exc)) from None
    try:
        refusal = github.repository_merge_identity_refusal(repo, runner=runner)
    except github.ForgeReadError as exc:
        refusal = (repo, f"could not tell its role: {_forge_text(str(exc))}")
    if refusal is not None:
        return _refused(MERGE_REFUSED, f"the merge identity is over-privileged on {refusal[0]}: {refusal[1]}")
    checked: MergeCheck = check()
    applied = overrides if override_head == checked.head else frozenset()
    remaining = [h for h in checked.holds if h.code not in applied]
    if remaining:
        return MergeResult(False, head=checked.head, codes=[h.code for h in remaining], holds=remaining)
    try:
        state = github.pull_request_mergeability(repo, pr, runner)
    except github.ForgeReadError as exc:
        return _refused(MERGE_REFUSED, _forge_text(str(exc)), checked.head)
    if (
        state["state"] != "open"
        or state["draft"]
        or state["mergeable"] is not True
        or state["mergeable_state"] != "clean"
    ):
        reason = (
            f"not ready: state={state['state']}, draft={state['draft']}, mergeable={state['mergeable']}, "
            f"mergeState={state['mergeable_state']}"
        )
        return _refused(MERGE_REFUSED, reason, checked.head)
    permitted = (
        github.repository_merge_strategies(repo, runner) if method == github.AUTOMATIC_MERGE_METHOD else frozenset()
    )
    series = github.repository_commit_series(repo, pr, runner) if github._series_decides(method, permitted) else None
    strategy, _ = github.resolve_merge_strategy(method, permitted, series)
    ok, reason = github.merge_repository_pull_request(repo, pr, strategy, checked.head, runner)
    if not ok:
        return _refused(
            MERGE_REFUSED, _forge_text(reason), checked.head, also=(HEAD_MOVED,) if github.head_moved(reason) else ()
        )
    same_repo = state["head_repo"] is not None and state["head_repo"] == state["base_repo"]
    deleted = same_repo and github.delete_repository_branch(repo, state["branch"], runner)
    return MergeResult(True, head=checked.head, strategy=strategy, branch_deleted=deleted)
