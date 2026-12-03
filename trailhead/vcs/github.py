"""GitHubProvider — the GitHub backend for the VCS interface (repos/pr/ci).

Ports the pure callables out of craft's release scripts, routing every gh/git
call through ``trailhead.vcs.runner`` (shell=False, injectable). camp stays the
membership source of truth: ``repos.detect()`` consumes the manifest, it does
not own membership.

Ported sources (logic lifted, not imported — craft's copies stay in place until
the release cluster is deleted):
  - detect_repos.py          → repos.detect()
  - release_prs_sidecar.py   → pr.open() / pr.read_sidecar()
  - check_pr_status.py       → pr.status() + ci.checks()
  - pr_evaluate_status.py    → pr.evaluate()
  - merge_prs.py             → pr.merge() (ordered, with the merge safety gate)
  - wait_for_actionable.py   → ci.wait()

Safety invariants preserved: the merge gate, shell=False, option-injection
guards (pr_number digits-only, branch leading-dash / push ``--`` terminator),
no hardcoded review-bot login (a passed param). The pr_number digits-only
guard is enforced inside ``_check_status`` itself (not just at the merge call
site), so every caller — status/checks/wait reads included — is covered
before anything reaches ``gh`` argv.
"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import tomllib
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple, Sequence
from urllib.parse import quote

from trailhead.vcs import runner as rp
from trailhead.vcs.untrusted import wrap_untrusted
from trailhead.vcs.interface import (
    CISurface,
    PRSurface,
    Provider,
    ReposSurface,
)


# ---------------------------------------------------------------------------
# Exceptions (ported, re-homed under trailhead.vcs.github)
# ---------------------------------------------------------------------------


class ManifestReadError(Exception):
    """Raised on a missing or malformed camp manifest (path in the message)."""


class SidecarError(Exception):
    """Raised on a missing, malformed, or schema-invalid prs.json sidecar."""


class MergeOrderRequiredError(Exception):
    """Raised when >1 PR is queued but no merge_order is declared."""


class MergeConfigError(Exception):
    """Raised when merge_order names a member not in the manifest."""


class AutoMergeDisabledError(Exception):
    """Raised when auto_merge is absent or false in the [release] block and
    the caller did not pass operator direction.

    Fail-closed default: with auto_merge off, the operator decides when a
    merge happens. A PR approval on the host does not stand in for that
    decision — only an explicit operator direction does.
    """


class MergeMethodInvalidError(Exception):
    """Raised when merge_method in the [release] block is not one of
    merge/squash/rebase/automatic.

    Fail-closed, same posture as AutoMergeDisabledError: a merge is not
    reversible, so an unrecognized value refuses rather than falling back to
    a default.
    """


class InvalidInputError(Exception):
    """Raised on option-injection attack vectors (pr_number / branch validation)."""


@dataclass
class PRPair:
    repo_path: str
    pr_number: str
    member_name: str
    #: The head commit the caller verified. When set, the merge is pinned to it
    #: (`gh pr merge --match-head-commit`), so a later push makes the host refuse.
    expected_head: str | None = None


# ---------------------------------------------------------------------------
# Shared manifest reader (ported from manifest_read.py)
# ---------------------------------------------------------------------------


def _load_manifest(manifest_path: str) -> dict[str, Any]:
    p = Path(manifest_path)
    try:
        text = p.read_text(encoding="utf-8")
    except OSError as e:
        raise ManifestReadError(f"cannot read manifest at {manifest_path}: {e}") from e
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise ManifestReadError(f"malformed manifest at {manifest_path}: {e}") from e
    if not isinstance(data, dict):
        raise ManifestReadError(f"manifest at {manifest_path} is not a JSON object")
    return data


# ---------------------------------------------------------------------------
# repos.detect — ported from detect_repos.py
# ---------------------------------------------------------------------------


def _inspect(repo_name: str, worktree_path: str, *, runner: rp.Runner) -> dict | None:
    r = rp.run(
        ["git", "rev-parse", "--abbrev-ref", "HEAD"],
        cwd=worktree_path,
        runner=runner,
    )
    if r.returncode != 0:
        return None
    branch = r.stdout.strip()
    if not branch or branch == "main":
        return None

    ahead_r = rp.run(
        ["git", "rev-list", "origin/main..HEAD", "--count"],
        cwd=worktree_path,
        runner=runner,
    )
    ahead = int(ahead_r.stdout.strip() or "0") if ahead_r.returncode == 0 else 0

    dirty_r = rp.run(
        ["git", "status", "--porcelain"],
        cwd=worktree_path,
        runner=runner,
    )
    dirty_lines = dirty_r.stdout.splitlines() if dirty_r.returncode == 0 else []
    dirty = len([line for line in dirty_lines if line.strip()])

    if ahead == 0 and dirty == 0:
        return None

    return {
        "repo": repo_name,
        "path": worktree_path,
        "branch": branch,
        "ahead": ahead,
        "dirty": dirty,
    }


class _GitHubRepos(ReposSurface):
    def __init__(self, runner: rp.Runner) -> None:
        self._runner = runner

    def detect(self, manifest_path: str) -> list[dict]:
        data = _load_manifest(manifest_path)
        members = data.get("members", [])

        active: list[dict] = []
        for member in members:
            name = member.get("name", "")
            wt_path = member.get("worktree_path", "")

            # Graceful degrade — missing worktree_path → skip.
            if not wt_path or not Path(wt_path).exists():
                continue

            entry = _inspect(name, wt_path, runner=self._runner)
            if entry is not None:
                active.append(entry)

        return active


# ---------------------------------------------------------------------------
# gh / status helpers — ported from check_pr_status.py
# ---------------------------------------------------------------------------


def _gh(args: list[str], cwd: str, runner: rp.Runner) -> Any | None:
    r = rp.run(["gh"] + args, cwd=cwd, runner=runner)
    if r.returncode != 0:
        return None
    try:
        return json.loads(r.stdout)
    except json.JSONDecodeError:
        return None


def _get_owner_repo(cwd: str, runner: rp.Runner) -> str | None:
    r = rp.run(["git", "remote", "get-url", "origin"], cwd=cwd, runner=runner)
    if r.returncode != 0:
        return None
    url = r.stdout.strip()
    m = re.search(r"github\.com[:/](.+?)(?:\.git)?$", url)
    return m.group(1) if m else None


def _fetch_annotations(
    check: dict,
    owner_repo: str | None,
    cwd: str,
    runner: rp.Runner,
    max_annotations: int = 10,
) -> list[dict]:
    link = check.get("link", "")
    m = re.search(r"/actions/runs/(\d+)/job/(\d+)", link)
    if not m or not owner_repo:
        return []
    job_id = m.group(2)
    raw = _gh(
        [
            "api",
            f"repos/{owner_repo}/check-runs/{job_id}/annotations",
            "--paginate",
            "-q",
            '[.[] | select(.annotation_level=="failure") | {path, start_line, message: .message}]',
        ],
        cwd=cwd,
        runner=runner,
    )
    if not raw:
        return []
    annotations = raw[:max_annotations]
    # `message` is the one attacker-influenced free-text field on an annotation;
    # wrap it at the boundary. `path`/`start_line` are structural — `_evaluate`
    # gates on `path`'s truthiness, so wrapping it would flip classification.
    for ann in annotations:
        if isinstance(ann.get("message"), str):
            ann["message"] = wrap_untrusted(ann["message"], source="ci-annotation")
    if len(raw) > max_annotations:
        annotations.append({"truncated": True, "total": len(raw)})
    return annotations


def _check_status(
    repo_path: str,
    pr_number: str,
    *,
    since: str | None,
    review_bot_login: str | None,
    runner: rp.Runner,
) -> dict[str, Any]:
    validate_pr_number(pr_number)
    pr = _gh(
        ["pr", "view", pr_number, "--json", "mergeable,mergeStateStatus,isDraft,reviews"],
        cwd=repo_path,
        runner=runner,
    )
    if not pr:
        raise RuntimeError(f"check_pr_status: could not fetch PR #{pr_number} in {repo_path}")

    checks_raw = (
        _gh(
            ["pr", "checks", pr_number, "--json", "name,state,link"],
            cwd=repo_path,
            runner=runner,
        )
        or []
    )

    failing = [
        c
        for c in checks_raw
        if c.get("state")
        not in ("SUCCESS", "SKIPPED", "NEUTRAL", "PENDING", "IN_PROGRESS", "QUEUED")
    ]

    owner_repo = _get_owner_repo(repo_path, runner)
    for check in failing:
        check["annotations"] = _fetch_annotations(check, owner_repo, repo_path, runner)

    result: dict[str, Any] = {
        "mergeable": pr.get("mergeable"),
        "mergeStateStatus": pr.get("mergeStateStatus"),
        "isDraft": pr.get("isDraft", False),
        "failingChecks": failing,
    }

    if review_bot_login:
        all_reviews = pr.get("reviews", [])
        bot_reviews = [
            r
            for r in all_reviews
            if r.get("author", {}).get("login") == review_bot_login
            and (not since or r.get("submittedAt", "") > since)
        ]
        # `body` is the attacker-influenced free-text field; wrap it in place on the
        # (otherwise unprojected) review dict. `state`/`author`/`submittedAt` are
        # structural — `_bot_review_action` keys on `state`, so it stays untouched.
        for review in bot_reviews:
            if isinstance(review.get("body"), str):
                review["body"] = wrap_untrusted(review["body"], source="bot-review")
        result["botReviews"] = bot_reviews

    return result


_ROLLUP_FREE_TEXT_FIELDS = (
    # StatusContext (commit-status API)
    "context",
    "targetUrl",
    "description",
    # CheckRun (GitHub Actions / Checks API)
    "name",
    "workflowName",
    "detailsUrl",
)


def _wrap_status_check_rollup(rollup: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Marker-wrap the free-text subfields of ``statusCheckRollup`` entries.

    ``statusCheckRollup`` is a union of GitHub's ``CheckRun`` and ``StatusContext``
    GraphQL types; ``gh pr view --json statusCheckRollup`` projects each union member
    to a disjoint field set (verified against ``cli/cli``'s ``api/export_pr.go``).
    Every free-text field either member exposes is attacker-composable and wrapped;
    dispatch is by field presence (the two members' field sets are disjoint), not by
    trusting the ``__typename`` discriminator.

    - ``StatusContext`` (commit-status API entries — ``context``, ``state``,
      ``targetUrl``, ``startedAt``): ``context``, ``targetUrl``, and ``description``
      (not currently emitted by ``gh``, wrapped anyway as defense-in-depth — see
      commit history) are all set by whoever posts the commit status (``POST
      /repos/{owner}/{repo}/statuses/{sha}``) — attacker-postable by any CI Action
      with default ``statuses: write``, or any third-party status-posting
      integration. All three are wrapped. ``state`` is a GitHub-validated enum
      (``error|failure|pending|success``, rejected server-side otherwise) and stays
      structural.
    - ``CheckRun`` (native GitHub Actions / Checks-API entries — ``name``,
      ``workflowName``, ``status``, ``conclusion``, ``startedAt``, ``completedAt``,
      ``detailsUrl``): ``name`` (the job name) and ``workflowName`` (the workflow's
      top-level ``name:``) come straight from the workflow YAML. A ``pull_request``
      workflow runs in the context of the PR *merge commit* (``refs/pull/N/merge``),
      i.e. the workflow file **from the PR head** — so a fork PR that adds or edits a
      ``.github/workflows/*.yml`` ``name:`` composes these fields directly. (Only the
      separate ``pull_request_target`` trigger pins to the base-branch workflow file,
      and it does so to grant elevated permissions/secrets safely — a different
      concern, not a trust guarantee for plain ``pull_request``.) Both are wrapped.
      ``detailsUrl`` is a URL rendered as a clickable link that an agent still reads
      as a raw string, and for third-party Checks-API apps it is app-settable to an
      arbitrary value (the ``details_url`` the app supplies), so it is wrapped for
      the same reason as ``StatusContext.targetUrl``. ``status`` / ``conclusion`` are
      Checks-API-validated enums and ``startedAt`` / ``completedAt`` are
      runtime-generated timestamps — none is workflow-YAML free text, so all stay
      structural.
    """
    wrapped = []
    for entry in rollup:
        patch = {
            field: wrap_untrusted(entry[field], source="status-check")
            for field in _ROLLUP_FREE_TEXT_FIELDS
            if isinstance(entry.get(field), str)
        }
        if patch:
            entry = {**entry, **patch}
        wrapped.append(entry)
    return wrapped


def _summary_inputs(
    repo_path: str,
    pr_number: str,
    *,
    runner: rp.Runner,
) -> dict[str, Any]:
    """Fetch the PR reads a summarizer needs, marker-wrapping every free-text field.

    Consolidates the three direct-``gh`` reads a PR summary otherwise makes — ``pr
    view`` (metadata), ``pr diff`` (the diff), and the inline review comments API —
    behind the VCS boundary so the untrusted-content marker covers them. The
    attacker-influenced free-text (``title``/``body``/``diff``/each comment
    ``body``/each ``statusCheckRollup`` entry's free-text fields — a
    ``StatusContext``'s ``context``/``targetUrl``/``description`` and a ``CheckRun``'s
    ``name``/``workflowName``/``detailsUrl``; see ``_wrap_status_check_rollup`` for
    the full per-union-member field breakdown) is wrapped; structural metadata
    (``state``/``mergeable``, each rollup entry's validated enums
    (``state``/``status``/``conclusion``) and runtime timestamps, each comment's
    ``path``/``line``/``author``) passes through unwrapped.
    """
    validate_pr_number(pr_number)
    view = _gh(
        ["pr", "view", pr_number, "--json", "number,title,body,state,mergeable,statusCheckRollup"],
        cwd=repo_path,
        runner=runner,
    )
    if not view:
        raise RuntimeError(f"summary_inputs: could not fetch PR #{pr_number} in {repo_path}")

    owner_repo = _get_owner_repo(repo_path, runner)
    raw_comments = (
        _gh(
            ["api", f"repos/{owner_repo}/pulls/{pr_number}/comments", "--paginate"],
            cwd=repo_path,
            runner=runner,
        )
        if owner_repo
        else None
    ) or []

    diff_r = rp.run(["gh", "pr", "diff", pr_number], cwd=repo_path, runner=runner)
    diff = diff_r.stdout if diff_r.returncode == 0 else ""

    comments = [
        {
            "path": c.get("path"),
            "line": c.get("line"),
            "author": c.get("user", {}).get("login"),
            "body": wrap_untrusted(c.get("body") or "", source="pr-review-comment"),
        }
        for c in raw_comments
    ]

    return {
        "number": view.get("number"),
        "title": wrap_untrusted(view.get("title") or "", source="pr-metadata"),
        "body": wrap_untrusted(view.get("body") or "", source="pr-metadata"),
        "state": view.get("state"),
        "mergeable": view.get("mergeable"),
        "statusCheckRollup": _wrap_status_check_rollup(view.get("statusCheckRollup", [])),
        "diff": wrap_untrusted(diff, source="pr-diff"),
        "comments": comments,
    }


# ---------------------------------------------------------------------------
# pr.evaluate — ported from pr_evaluate_status.py
# ---------------------------------------------------------------------------


def _bot_review_action(
    status: dict[str, Any], review_bot_login: str | None
) -> dict[str, Any] | None:
    """Build the "review" action when review_bot_login left blocking feedback
    (CHANGES_REQUESTED or COMMENTED), else None."""
    if not review_bot_login:
        return None
    bot_reviews = status.get("botReviews", [])
    changes = [r for r in bot_reviews if r.get("state") == "CHANGES_REQUESTED"]
    comments = [r for r in bot_reviews if r.get("state") == "COMMENTED"]
    if not (changes or comments):
        return None
    return {
        "action": "review",
        "reason": (
            f"{len(changes)} changes requested, {len(comments)} comments from {review_bot_login}"
        ),
        "details": {"reviews": bot_reviews},
    }


def _evaluate(
    status: dict[str, Any],
    *,
    review_bot_login: str | None,
    fail_count: int,
) -> dict[str, Any]:
    mergeable = status.get("mergeable", "")
    merge_state = status.get("mergeStateStatus", "")
    is_draft = status.get("isDraft", False)
    failing = status.get("failingChecks", [])

    if is_draft:
        return {"action": "wait", "reason": "PR is a draft", "details": {}}

    if mergeable == "MERGEABLE" and merge_state == "CLEAN":
        review_action = _bot_review_action(status, review_bot_login)
        if review_action is not None:
            return review_action
        return {"action": "done", "reason": "PR is mergeable and clean", "details": status}

    if mergeable == "CONFLICTING":
        return {
            "action": "rebase",
            "reason": "PR has merge conflicts — rebase and resolve",
            "details": {},
        }

    if failing:
        has_code_annotations = any(
            ann.get("path") and not ann.get("truncated")
            for check in failing
            for ann in check.get("annotations", [])
        )

        if fail_count >= 2:
            return {
                "action": "fix_ci",
                "reason": f"CI failing {fail_count + 1} times — treat as real failure",
                "details": {"checks": failing},
            }

        if has_code_annotations:
            return {
                "action": "fix_ci",
                "reason": "CI failure with code annotations — fix the code",
                "details": {"checks": failing},
            }

        run_ids: set[str] = set()
        for check in failing:
            link = check.get("link", "")
            m = re.search(r"/actions/runs/(\d+)", link)
            if m:
                run_ids.add(m.group(1))

        return {
            "action": "rerun_ci",
            "reason": "CI failure without clear code annotations — rerun failed jobs",
            "details": {
                "checks": failing,
                "commands": (
                    [f"gh run rerun {rid} --failed" for rid in sorted(run_ids)] if run_ids else []
                ),
            },
        }

    review_action = _bot_review_action(status, review_bot_login)
    if review_action is not None:
        return review_action

    return {
        "action": "wait",
        "reason": "CI still running or no actionable state yet",
        "details": status,
    }


# ---------------------------------------------------------------------------
# pr.merge — ported from merge_prs.py
# ---------------------------------------------------------------------------


def _load_merge_order(toml_path: str | None) -> list[str] | None:
    if not toml_path:
        return None
    p = Path(toml_path)
    if not p.is_file():
        return None
    try:
        raw = tomllib.loads(p.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError:
        return None
    release = raw.get("release")
    if not isinstance(release, dict):
        return None
    order = release.get("merge_order")
    if isinstance(order, list) and all(isinstance(x, str) for x in order):
        return order
    return None


def _load_auto_merge(toml_path: str | None) -> bool:
    if not toml_path:
        return False
    p = Path(toml_path)
    if not p.is_file():
        return False
    try:
        raw = tomllib.loads(p.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError:
        return False
    release = raw.get("release")
    if not isinstance(release, dict):
        return False
    return release.get("auto_merge") is True


#: One-for-one with the three strategy flags `gh pr merge` itself exposes
#: (`-m`/`--merge`, `-s`/`--squash`, `-r`/`--rebase`). `--author-email` is not
#: scoped to a strategy in that flag list, so it stays on the argv unchanged
#: for all three. Automatic selection has no entry here — it is a
#: configuration-only value with no `gh` flag of its own.
_MERGE_METHOD_FLAGS = {"merge": "--merge", "squash": "--squash", "rebase": "--rebase"}

#: Sentinel returned by `_load_merge_method` for automatic selection —
#: distinct from `None`, which signals a configuration that could not be
#: read or understood at all. Shares its literal with the TOML value that
#: names it explicitly.
AUTOMATIC_MERGE_METHOD = "automatic"

#: Accepted configuration vocabulary: the three concrete strategies `gh`
#: exposes flags for, plus automatic selection.
_MERGE_METHOD_VALUES = frozenset(_MERGE_METHOD_FLAGS) | {AUTOMATIC_MERGE_METHOD}

#: The setting value that restores the prior squashing behaviour, named in
#: the automatic-selection notice and used as the safe-direction fallback
#: for a configuration that could not be read or understood. Looked up in
#: `_MERGE_METHOD_FLAGS` — the loader's accepted vocabulary — rather than a
#: second literal, so a vocabulary change that drops or renames "squash"
#: breaks this lookup immediately instead of leaving the notice naming a
#: value `_load_merge_method` would reject.
_RESTORE_SQUASH_METHOD = next(v for v in _MERGE_METHOD_FLAGS if v == "squash")


def _load_merge_method(toml_path: str | None) -> str | None:
    """Return the configured merge_method.

    Returns one of the three concrete strategies (``merge``/``squash``/
    ``rebase``) when named explicitly, ``AUTOMATIC_MERGE_METHOD`` when the
    configuration is readable and well-formed and either names automatic
    selection explicitly or omits the ``merge_method`` key, and ``None`` when
    the configuration could not be read or understood at all — a missing
    toml_path, an unreadable file, undecodable TOML, or a [release] block
    that isn't a table. The caller resolves ``None`` to the safe direction.

    Raises MergeMethodInvalidError if the key is present but not one of
    merge/squash/rebase/automatic — fail-closed, same posture as auto_merge.
    """
    if not toml_path:
        return None
    p = Path(toml_path)
    if not p.is_file():
        return None
    try:
        raw = tomllib.loads(p.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError:
        return None
    release = raw.get("release")
    if not isinstance(release, dict):
        return None
    value = release.get("merge_method")
    if value is None:
        return AUTOMATIC_MERGE_METHOD
    if not isinstance(value, str) or value not in _MERGE_METHOD_VALUES:
        raise MergeMethodInvalidError(
            f"invalid [release] merge_method {value!r} — accepted values are "
            f"'merge', 'squash', 'rebase', 'automatic'"
        )
    return value


def validate_pr_number(pr_number: str) -> None:
    """Validate ``pr_number`` is all-digits; raise InvalidInputError otherwise.

    Public (not underscore-prefixed) so callers outside this module — e.g.
    ``tools/portage``'s ``portage.pairs`` — can share this one validation rule
    instead of re-deriving their own digit regex.
    """
    if not re.fullmatch(r"\d+", pr_number):
        raise InvalidInputError(f"pr_number must be all digits, got: {pr_number!r}")


def _resolve_author_email(runner: rp.Runner) -> str:
    r = rp.run(["git", "config", "user.email"], runner=runner)
    email = r.stdout.strip()
    if r.returncode != 0 or not email:
        raise RuntimeError(
            "git config user.email is unset — set it with: "
            "git config --global user.email you@example.com"
        )
    return email


def _get_pr_state(repo_path: str, pr_number: str, runner: rp.Runner) -> dict | None:
    r = rp.run(
        [
            "gh",
            "pr",
            "view",
            pr_number,
            "--json",
            "mergeable,mergeStateStatus,isDraft,state,headRefName",
        ],
        cwd=repo_path,
        runner=runner,
    )
    if r.returncode != 0:
        return None
    try:
        return json.loads(r.stdout)
    except json.JSONDecodeError:
        return None


#: The `commits` connection's `first:` ceiling is 250 (verified live against
#: this repository's own PR #207: `first: 250` succeeds, `first: 251` fails
#: with `EXCESSIVE_PAGINATION` and returns `"pullRequest": null` for the
#: *entire* selection — which would take out the stack-entry and capability
#: reads sharing this query, not just the commit series). Never raise this
#: past 250.
_STACK_ENTRY_QUERY = (
    "query($owner: String!, $name: String!, $number: Int!) {"
    " repository(owner: $owner, name: $name) {"
    "  mergeCommitAllowed"
    "  squashMergeAllowed"
    "  rebaseMergeAllowed"
    "  pullRequest(number: $number) {"
    "   stackEntry { stack { number size } }"
    "   commits(first: 250) {"
    "    totalCount"
    "    nodes { commit { message additions deletions parents { totalCount } } }"
    "   }"
    "  }"
    " }"
    "}"
)

#: `_STACK_ENTRY_QUERY` minus the `commits` selection, for a caller that
#: already knows the commit series will never be read — a group with an
#: explicitly configured `merge_method`, whose strategy resolves on
#: `resolve_merge_strategy`'s first rung.
#:
#: The selection is the whole payload, measured against this repository on
#: 2026-09-10: a 23-commit pull request answers 116KB with it and 190 bytes
#: without, because each node carries a full commit message body alongside
#: its diffstat. Round-trip count is identical either way — this is payload,
#: not latency from an extra call.
_STACK_ENTRY_QUERY_NO_COMMITS = (
    "query($owner: String!, $name: String!, $number: Int!) {"
    " repository(owner: $owner, name: $name) {"
    "  mergeCommitAllowed"
    "  squashMergeAllowed"
    "  rebaseMergeAllowed"
    "  pullRequest(number: $number) {"
    "   stackEntry { stack { number size } }"
    "  }"
    " }"
    "}"
)


def _fetch_repository_query(
    repo_path: str,
    pr_number: str,
    runner: rp.Runner,
    cache: dict[tuple[str, str, bool], dict | None] | None = None,
    include_commits: bool = True,
) -> dict | None:
    """Issue ``_STACK_ENTRY_QUERY`` and return the response's ``repository``
    object, or None when the repository itself could not be resolved.

    Deliberately does not route through ``_gh``: ``gh api graphql`` exits
    non-zero on any GraphQL error entry in the response body, even when the
    body still carries valid data for an unrelated sub-selection (e.g. a bad
    PR number nulls only ``pullRequest``, leaving the repository-level
    merge-capability fields intact) — and ``_gh`` discards stdout whenever
    the exit code is non-zero. Parsing stdout independently of the exit code
    keeps a pull-request-side error from masquerading as a repository-level
    lookup failure. A genuinely null ``repository`` (owner/name unresolvable)
    is the real "could not ask" signal, and that's the case this returns
    None for.

    A caller that needs more than one signal off this query for the same
    pull request (e.g. both ``_get_stack_entry`` and
    ``get_permitted_merge_strategies``) passes a shared ``cache`` dict so the
    second read is served from the first fetch instead of issuing its own
    ``gh api graphql`` call. Keyed by ``(repo_path, pr_number)``; omitted
    (the default), every call fetches fresh, exactly as before.
    """
    key = (repo_path, pr_number, include_commits)
    if cache is not None and key in cache:
        return cache[key]

    def _query() -> dict | None:
        owner_repo = _get_owner_repo(repo_path, runner)
        if not owner_repo:
            return None
        owner, sep, name = owner_repo.partition("/")
        if not sep or not owner or not name:
            return None
        query = _STACK_ENTRY_QUERY if include_commits else _STACK_ENTRY_QUERY_NO_COMMITS
        return _graphql_repository(query, owner, name, pr_number, repo_path, runner)

    result = _query()
    if cache is not None:
        cache[key] = result
    return result


def _graphql_repository(
    query: str, owner: str, name: str, pr_number: str | int, cwd: str | None, runner: rp.Runner
) -> dict | None:
    """The `repository` object *query* answers for owner/name#pr_number, or None when the answer has none."""
    r = rp.run(
        ["gh", "api", "graphql", "-f", f"query={query}", "-F", f"owner={owner}", "-F", f"name={name}",
         "-F", f"number={pr_number}"],
        cwd=cwd,
        runner=runner,
    )
    try:
        body = json.loads(r.stdout)
    except json.JSONDecodeError:
        return None
    if not isinstance(body, dict):
        return None
    data = body.get("data")
    if not isinstance(data, dict):
        return None
    repository = data.get("repository")
    return repository if isinstance(repository, dict) else None


def _get_stack_entry(
    repo_path: str,
    pr_number: str,
    runner: rp.Runner,
    cache: dict[tuple[str, str, bool], dict | None] | None = None,
    include_commits: bool = True,
) -> dict | None:
    """Return the stack a PR belongs to, or None if it isn't a stack member.

    Stack membership (GitHub stacked PRs, public preview 2026-07-30) is not
    exposed by ``gh pr view --json`` — confirmed against the CLI's own
    supported field list (no ``stack``/``stackEntry`` entry as of gh 2.96.0).
    It IS exposed by the GraphQL API's ``PullRequest.stackEntry`` field
    (confirmed via GraphQL schema introspection), so that's the surface this
    reads. Returns None — treated as "not a stack member" — both when the PR
    genuinely isn't stacked and when the signal can't be resolved (owner/repo
    unresolvable, API error, unexpected shape); this call is best-effort
    on top of the mergeable/mergeState/isDraft gates that already run, not a
    replacement for them.

    Pass a shared ``cache`` to reuse a fetch already made by
    ``get_permitted_merge_strategies`` (or vice versa) for the same pull
    request, so a caller that needs both signals costs one query, not two.
    """
    repository = _fetch_repository_query(
        repo_path, pr_number, runner, cache=cache, include_commits=include_commits
    )
    if repository is None:
        return None
    pr = repository.get("pullRequest")
    if not isinstance(pr, dict):
        return None
    entry = pr.get("stackEntry")
    if not isinstance(entry, dict):
        return None
    stack = entry.get("stack")
    return stack if isinstance(stack, dict) else None


#: Sentinel returned by `get_commit_series` when the pull request's commit
#: series could not be read at all — an unresolvable repository, a missing
#: or malformed `commits` field, or a commit reporting a non-integer size.
#: Distinct from `COMMIT_SERIES_TRUNCATED` (a genuine truncation, not a read
#: failure) and from `[]` (a read that succeeded on a pull request with zero
#: commits). Mirrors `PERMITTED_STRATEGIES_LOOKUP_FAILED`'s convention of a
#: plain string sentinel rather than `None` or an exception — but its value
#: is deliberately distinct from `PERMITTED_STRATEGIES_LOOKUP_FAILED`'s, so
#: the two can never be confused by a comparison against the wrong sentinel
#: in a scope (`resolve_merge_strategy`) that holds both at once.
COMMIT_SERIES_LOOKUP_FAILED = "series-lookup-failed"

#: Sentinel returned by `get_commit_series` when the pull request has more
#: commits than the query's `first: 250` page can carry — `totalCount`
#: exceeds `len(nodes)`. Never resolved to a silently short series: a
#: 300-commit branch judged on its first 250 commits is exactly the failure
#: mode this exists to prevent. Distinct from `COMMIT_SERIES_LOOKUP_FAILED`.
COMMIT_SERIES_TRUNCATED = "truncated"


def get_commit_series(
    repo_path: str,
    pr_number: str,
    runner: rp.Runner,
    cache: dict[tuple[str, str, bool], dict | None] | None = None,
) -> list[tuple[str, int]] | str:
    """Return the pull request's commit series as ordered
    ``(subject, change_size)`` summaries, off the `commits` connection
    folded into `_STACK_ENTRY_QUERY` alongside the existing
    `pullRequest { stackEntry }` and repository-capability selections — so
    this adds no additional round trip to the hosting provider beyond the
    query the merge path already issues per pull request.

    ``subject`` is the first line of the commit's full ``message``, never
    ``messageHeadline`` — the provider truncates that field at roughly 72
    characters with a trailing ellipsis, which would make two subjects that
    differ only past the truncation point indistinguishable.
    ``change_size`` is ``additions + deletions``.

    A commit reporting more than one parent (a merge-from-mainline commit)
    is dropped from the series; the remaining commits keep their relative
    order.

    Returns `COMMIT_SERIES_LOOKUP_FAILED` when the repository couldn't be
    resolved, the pull request or its `commits` field is missing or the
    wrong shape, `totalCount` isn't an integer, or any commit's message,
    size, or parent-count fields are missing or the wrong shape. Returns
    `COMMIT_SERIES_TRUNCATED` when `totalCount` exceeds the number of nodes
    returned — the page-size ceiling was hit, so what's in `nodes` is not
    the whole series and must never be read as though it were. An empty
    list means the read succeeded and the pull request has zero commits (or
    zero after merge commits are dropped) — distinct from both sentinels.

    Pass a shared ``cache`` to reuse a fetch already made by
    `_get_stack_entry` / `get_permitted_merge_strategies` for the same pull
    request, so a caller that needs more than one of these signals costs
    one query, not several.
    """
    return _series_of(_fetch_repository_query(repo_path, pr_number, runner, cache=cache))


def repository_commit_series(repo: str, pr: int, runner: rp.Runner) -> list[tuple[str, int]] | str:
    """get_commit_series for a pull request named by owner/name, with no checkout."""
    _checked_pull_request(repo, pr)
    owner, name = repo.split("/")
    return _series_of(_graphql_repository(_STACK_ENTRY_QUERY, owner, name, pr, None, runner))


def _series_of(repository: dict | None) -> list[tuple[str, int]] | str:
    if repository is None:
        return COMMIT_SERIES_LOOKUP_FAILED
    pr = repository.get("pullRequest")
    if not isinstance(pr, dict):
        return COMMIT_SERIES_LOOKUP_FAILED
    commits = pr.get("commits")
    if not isinstance(commits, dict):
        return COMMIT_SERIES_LOOKUP_FAILED
    total_count = commits.get("totalCount")
    nodes = commits.get("nodes")
    if not isinstance(total_count, int) or isinstance(total_count, bool):
        return COMMIT_SERIES_LOOKUP_FAILED
    if not isinstance(nodes, list):
        return COMMIT_SERIES_LOOKUP_FAILED
    if total_count != len(nodes):
        return COMMIT_SERIES_TRUNCATED

    series: list[tuple[str, int]] = []
    for node in nodes:
        if not isinstance(node, dict):
            return COMMIT_SERIES_LOOKUP_FAILED
        commit = node.get("commit")
        if not isinstance(commit, dict):
            return COMMIT_SERIES_LOOKUP_FAILED
        message = commit.get("message")
        additions = commit.get("additions")
        deletions = commit.get("deletions")
        if not isinstance(message, str):
            return COMMIT_SERIES_LOOKUP_FAILED
        if not isinstance(additions, int) or isinstance(additions, bool):
            return COMMIT_SERIES_LOOKUP_FAILED
        if not isinstance(deletions, int) or isinstance(deletions, bool):
            return COMMIT_SERIES_LOOKUP_FAILED

        parents = commit.get("parents")
        if not isinstance(parents, dict):
            return COMMIT_SERIES_LOOKUP_FAILED
        parent_count = parents.get("totalCount")
        if not isinstance(parent_count, int) or isinstance(parent_count, bool):
            return COMMIT_SERIES_LOOKUP_FAILED
        if parent_count > 1:
            continue

        subject = message.split("\n", 1)[0]
        series.append((subject, additions + deletions))
    return series


#: The change-size threshold (in changed lines: additions + deletions) a
#: fix-up-marked or work-in-progress-marked commit must not exceed to count
#: toward fix-up dominance (AC18).
#:
#: Calibrated against this repository's last 100 merged pull requests
#: (2026-08-12 to 2026-09-10, 85 of them multi-commit): at 10, 20, 30 and 50
#: changed lines, every one of those 85 human-labelled-deliberately-separated
#: branches classifies identically — not fix-up-dominated. The first real
#: branch to flip is at 75. That means the real-branch evidence pins a safe
#: *ceiling*, not a specific point inside it — 50 is the most permissive
#: value inside the band the data actually rules out, not a value the data
#: singled out on its own. See `tests/fixtures/fixup_dominance_calibration.json`
#: for the measured branches this was checked against.
FIXUP_CHANGE_SIZE_THRESHOLD = 50

#: Fix-up marker prefixes recognised verbatim at the start of a commit
#: subject: git's own interactive-rebase markers plus this project's `[fix]`
#: convention. Checked case-sensitively, matching how these markers are
#: conventionally written.
_FIXUP_MARKER_PREFIXES = ("fixup!", "squash!", "amend!", "[fix]")

#: The conventional-commit `fix` type, bare (`fix:`) or scoped
#: (`fix(scope):`). Admitted to the marker vocabulary only in combination
#: with `FIXUP_CHANGE_SIZE_THRESHOLD` — see the threshold's docstring: this
#: project's own history carries only this spelling among the seven, and
#: every occurrence measured is a mix of small tidy-ups and substantial
#: work, so the size gate is the discriminator, not this pattern alone.
_CONVENTIONAL_FIX_MARKER = re.compile(r"^fix(\([^)]*\))?:")

#: A work-in-progress marker at the start of a subject — `WIP`, `wip:`,
#: `WIP: `, etc. Matched case-insensitively, on a word boundary so it never
#: matches a subject merely starting with the letters ("wiped up ...").
_WIP_MARKER = re.compile(r"^wip\b", re.IGNORECASE)


def _has_fixup_marker(subject: str) -> bool:
    """True when `subject` opens with one of the pinned marker spellings —
    a git fix-up marker, the project's `[fix]`, the conventional-commit
    `fix:` / `fix(scope):` type, or a work-in-progress marker."""
    return (
        subject.startswith(_FIXUP_MARKER_PREFIXES)
        or bool(_CONVENTIONAL_FIX_MARKER.match(subject))
        or bool(_WIP_MARKER.match(subject))
    )


class FixupDominance(NamedTuple):
    """The verdict `classify_fixup_dominance` returns, carrying the counts
    a caller needs to explain the verdict (AC4) without retelling any commit
    subject — `fixup_count` and `series_length` are safe to interpolate into
    an operator-facing reason; commit text is not."""

    dominated: bool
    fixup_count: int
    series_length: int


def classify_fixup_dominance(series: list[tuple[str, int]]) -> FixupDominance:
    """Classify a pull request's commit series as fix-up-dominated or not
    (AC4), purely from the series itself — no subprocess call, no provider
    read; call `get_commit_series` first and hand this the result.

    A commit counts as a fix-up when it carries a marker recognised by
    `_has_fixup_marker`, or shares its subject exactly with another commit
    in this series (every member of a duplicated group counts, not only the
    second and later occurrences) — **and**, either way, its reported
    `change_size` does not exceed `FIXUP_CHANGE_SIZE_THRESHOLD` (AC18). A
    marked or repeated commit above the threshold is real work and is
    excluded, not counted.

    The series is fix-up-dominated when strictly more than half its commits
    count as fix-ups — a series split exactly evenly is not dominated. An
    empty series is not dominated (there is nothing to dominate it with).

    Deliberately refuses a `get_commit_series` sentinel (`str`) rather than
    silently misreporting on it: a sentinel means the series could not be
    read at all, and folding that into "not dominated" would hide a lookup
    failure behind an ordinary-looking verdict. Resolving what a sentinel
    means for the merge outcome is the resolver's job, not this classifier's
    — check for `COMMIT_SERIES_LOOKUP_FAILED` / `COMMIT_SERIES_TRUNCATED`
    before calling this.

    Known limit of the calibration: this repository's own history contains
    zero genuine multi-commit fix-up piles, so no real branch has ever
    exercised the "catches an actual pile" direction of this rule — only
    synthetic tests pin that direction. The measured branches only prove
    the "must never over-collapse a deliberately-separated branch" side.

    Second known limit: `tests/fixtures/fixup_dominance_calibration.json`
    was exported from `gh pr view --json commits`, whose per-commit subject
    is the truncated `messageHeadline` (a trailing `…` on anything past
    roughly 72 characters), never the untruncated `message` this function's
    caller actually reads. The fixture can exercise the size-threshold and
    marker-spelling directions fine, but it can never exercise the
    exact-subject-repeat rule against a real branch where two subjects
    differ only past that truncation point — the fixture's own subjects
    can't distinguish that case from a real repeat.
    """
    if not isinstance(series, list):
        raise TypeError(
            "classify_fixup_dominance expects a resolved commit series (a "
            "list of (subject, change_size) pairs) from get_commit_series, "
            "not one of its sentinel values (COMMIT_SERIES_LOOKUP_FAILED / "
            "COMMIT_SERIES_TRUNCATED) — check for those first"
        )

    subject_counts = Counter(subject for subject, _ in series)
    fixup_count = 0
    for subject, change_size in series:
        is_duplicated = subject_counts[subject] > 1
        if (
            _has_fixup_marker(subject) or is_duplicated
        ) and change_size <= FIXUP_CHANGE_SIZE_THRESHOLD:
            fixup_count += 1

    series_length = len(series)
    dominated = fixup_count * 2 > series_length
    return FixupDominance(
        dominated=dominated, fixup_count=fixup_count, series_length=series_length
    )


#: Maps the GraphQL Repository object's permitted-merge-method booleans to
#: the same strategy names `_MERGE_METHOD_FLAGS` uses for that strategy.
_MERGE_CAPABILITY_FIELDS = {
    "mergeCommitAllowed": "merge",
    "squashMergeAllowed": "squash",
    "rebaseMergeAllowed": "rebase",
}

#: Sentinel returned by `get_permitted_merge_strategies` when the
#: repository's permitted merge strategies could not be determined — distinct
#: from `frozenset()`, which means the query succeeded and the repository
#: permits none. Shares `AUTOMATIC_MERGE_METHOD`'s convention of a plain
#: string sentinel exported for callers outside this module to compare
#: against, rather than overloading `None` (which `_load_merge_method`
#: already uses for a different meaning: an unreadable configuration).
PERMITTED_STRATEGIES_LOOKUP_FAILED = "lookup-failed"


def get_permitted_merge_strategies(
    repo_path: str,
    pr_number: str,
    runner: rp.Runner,
    cache: dict[tuple[str, str, bool], dict | None] | None = None,
) -> frozenset[str] | str:
    """Return the merge strategies the target repository permits.

    Reads the repository-level `mergeCommitAllowed`/`squashMergeAllowed`/
    `rebaseMergeAllowed` fields folded into `_STACK_ENTRY_QUERY` alongside
    the existing `pullRequest { stackEntry }` selection, so this adds no
    additional round trip to the hosting provider beyond the query the merge
    path already issues per pull request.

    Returns a `frozenset` of zero or more of "merge"/"squash"/"rebase" —
    empty means the repository genuinely permits none of them — or
    `PERMITTED_STRATEGIES_LOOKUP_FAILED` when the repository itself couldn't
    be resolved, or the response's capability fields are missing or not
    booleans. The two are never conflated: a caller resolving automatic
    selection needs to fall back differently for "permits nothing" than for
    "we could not ask".

    A branch-level ruleset can still refuse a strategy this reports as
    permitted for a given target branch — this reflects the repository's own
    settings only, not what any particular branch will accept.

    Pass a shared ``cache`` to reuse a fetch already made by
    ``_get_stack_entry`` (or vice versa) for the same pull request, so a
    caller that needs both signals costs one query, not two.
    """
    repository = _fetch_repository_query(repo_path, pr_number, runner, cache=cache)
    if repository is None:
        return PERMITTED_STRATEGIES_LOOKUP_FAILED
    permitted: set[str] = set()
    for field, strategy in _MERGE_CAPABILITY_FIELDS.items():
        value = repository.get(field)
        if not isinstance(value, bool):
            return PERMITTED_STRATEGIES_LOOKUP_FAILED
        if value:
            permitted.add(strategy)
    return frozenset(permitted)


#: One prefix per resolution cause `resolve_merge_strategy` and
#: `describe_merge_refusal` can report, keyed by cause name. Pinned in one
#: table so two different causes can never render as near-identical text.
#: Every prefix used by either function below is drawn from this dict; its
#: values are pairwise distinct, and none is a substring of another.
RESOLUTION_REASON_PREFIXES: dict[str, str] = {
    "explicit_configured": "explicit-configured",
    "auto_rebase_permitted": "auto-rebase-permitted",
    "auto_sole_permitted": "auto-sole-permitted",
    "auto_series_dominated": "auto-series-dominated",
    "auto_series_not_dominated": "auto-series-not-dominated",
    "auto_series_lookup_failed": "auto-series-lookup-failed",
    "auto_series_truncated": "auto-series-truncated",
    "auto_lookup_failed": "auto-lookup-failed",
    "auto_none_permitted": "auto-none-permitted",
    "merge_refused": "merge-refused",
}


def _series_decides(configured_method: str, permitted: frozenset[str] | str) -> bool:
    """True for exactly the one rung of `resolve_merge_strategy`'s ladder
    that consults ``series``: automatic selection, a resolved permitted set,
    rebasing forbidden, and two or more other strategies permitted. Every
    other rung decides without the series.

    `resolve_merge_strategy` guards that rung with this predicate and
    `_merge_prs` pays for the series read only where it holds, so the
    condition has a single definition the two cannot drift apart from — and
    the read is never issued for a decision that would ignore its result.
    """
    return (
        configured_method == AUTOMATIC_MERGE_METHOD
        and permitted != PERMITTED_STRATEGIES_LOOKUP_FAILED
        and "rebase" not in permitted
        and len(permitted - {"rebase"}) >= 2
    )


def resolve_merge_strategy(
    configured_method: str,
    permitted: frozenset[str] | str,
    series: list[tuple[str, int]] | str | None = None,
) -> tuple[str, str]:
    """Resolve a configured merge_method plus a repository's permitted
    merge strategies (and, in one branch, its commit series) to exactly one
    strategy and a reason.

    Total by construction: every ``(configured_method, permitted, series)``
    triple resolves to a ``(strategy, reason)`` pair. There is no undecided
    verdict and no caller-side branch for one — the returned strategy is
    always one of `_MERGE_METHOD_FLAGS`'s keys, ready to look up a `gh pr
    merge` flag directly. Pure: makes no subprocess or network call and
    consults only the values it is given.

    ``configured_method`` is a value from `_MERGE_METHOD_VALUES` — one of
    the three concrete strategies, or `AUTOMATIC_MERGE_METHOD`. When it
    names a concrete strategy, that strategy is returned unconditionally:
    ``permitted`` and ``series`` are never inspected, so a
    `PERMITTED_STRATEGIES_LOOKUP_FAILED` signal alongside an explicit
    strategy changes nothing.

    ``series`` defaults to `None`, meaning "not consulted" — every branch
    below except the rebase-forbidden, two-permitted one ignores it
    entirely, so existing callers that never pass it keep working exactly
    as before. It is a `get_commit_series` result: an ordered list of
    ``(subject, change_size)`` pairs, or one of that function's sentinels
    (`COMMIT_SERIES_LOOKUP_FAILED` / `COMMIT_SERIES_TRUNCATED`).

    When ``configured_method`` is `AUTOMATIC_MERGE_METHOD`:
      - `permitted == PERMITTED_STRATEGIES_LOOKUP_FAILED` resolves to
        squashing.
      - otherwise rebasing is returned whenever ``permitted`` contains it —
        ``series`` is not consulted.
      - otherwise, when the remaining permitted strategies name exactly
        one, that one is returned regardless of any other rule — ``series``
        is not consulted.
      - otherwise (rebasing forbidden and more than one other strategy
        permitted), this is driven by ``series`` (AC2, AC3, AC10):
          - `series is None` or `series == COMMIT_SERIES_LOOKUP_FAILED`
            resolves to squashing, the same safe direction a lookup
            failure takes elsewhere in this function, under its own
            reason.
          - `series == COMMIT_SERIES_TRUNCATED` resolves to squashing
            under a further distinct reason — a truncated series is not
            the whole series and must never be judged as though it were.
          - otherwise ``series`` is a resolved list, classified with
            `classify_fixup_dominance`: a fix-up-dominated series resolves
            to squashing; otherwise to a merge commit. Either reason
            carries `FixupDominance.fixup_count` and `.series_length` —
            counts only, never any commit subject text (AC11), so a
            reader can check the verdict from scrollback without echoing
            any pull request author's content into an operator-facing
            string.
      - the degenerate case of ``permitted == frozenset()`` (the
        repository reports no permitted strategy at all) also resolves to
        squashing, under its own reason, keeping the function total for
        every value its declared parameter type accepts.

    Every returned reason is non-empty and starts with one of the pinned,
    pairwise-distinct prefixes in `RESOLUTION_REASON_PREFIXES` — one per
    resolution cause — so a lookup failure, a sole-permitted-strategy
    outcome, and each series-driven outcome can never render as
    near-identical text.

    The returned strategy is always a key of `_MERGE_METHOD_FLAGS`, so it
    can always be handed to `_do_merge`. `_MERGE_METHOD_VALUES` is wider
    than that map — it also carries automatic selection, a configuration
    value with no merge flag — so a `configured_method` that is neither
    automatic selection nor a mergeable strategy raises
    `MergeMethodInvalidError` here rather than being returned and failing
    at the merge call.
    """
    if configured_method != AUTOMATIC_MERGE_METHOD:
        if configured_method not in _MERGE_METHOD_FLAGS:
            raise MergeMethodInvalidError(
                f"cannot merge with [release].merge_method {configured_method!r} — "
                f"mergeable strategies are {sorted(_MERGE_METHOD_FLAGS)}"
            )
        prefix = RESOLUTION_REASON_PREFIXES["explicit_configured"]
        return configured_method, (
            f"{prefix}: [release].merge_method='{configured_method}'"
        )

    if permitted == PERMITTED_STRATEGIES_LOOKUP_FAILED:
        prefix = RESOLUTION_REASON_PREFIXES["auto_lookup_failed"]
        return "squash", f"{prefix}: repository capability lookup failed"

    if "rebase" in permitted:
        prefix = RESOLUTION_REASON_PREFIXES["auto_rebase_permitted"]
        return "rebase", f"{prefix}: repository permits rebasing"

    remaining = permitted - {"rebase"}
    if len(remaining) == 1:
        (only,) = remaining
        prefix = RESOLUTION_REASON_PREFIXES["auto_sole_permitted"]
        return only, f"{prefix}: repository permits only '{only}'"

    if _series_decides(configured_method, permitted):
        if series is None or series == COMMIT_SERIES_LOOKUP_FAILED:
            prefix = RESOLUTION_REASON_PREFIXES["auto_series_lookup_failed"]
            return "squash", f"{prefix}: commit series lookup failed"
        if series == COMMIT_SERIES_TRUNCATED:
            prefix = RESOLUTION_REASON_PREFIXES["auto_series_truncated"]
            return "squash", f"{prefix}: commit series truncated"

        dominance = classify_fixup_dominance(series)
        if dominance.dominated:
            prefix = RESOLUTION_REASON_PREFIXES["auto_series_dominated"]
            return "squash", (
                f"{prefix}: {dominance.fixup_count} of {dominance.series_length} "
                "commits are fix-ups"
            )
        prefix = RESOLUTION_REASON_PREFIXES["auto_series_not_dominated"]
        return "merge", (
            f"{prefix}: {dominance.fixup_count} of {dominance.series_length} "
            "commits are fix-ups"
        )

    prefix = RESOLUTION_REASON_PREFIXES["auto_none_permitted"]
    return "squash", f"{prefix}: repository reports no permitted merge strategy"


def describe_merge_refusal(strategy: str, refusal: str) -> str:
    """Describe a merge refused at merge time for a strategy the
    permitted-strategies lookup reported as available.

    Pure and total: given any strategy name and any refusal text, returns
    exactly one non-empty string naming the strategy and carrying
    ``refusal`` verbatim. Never attributes the refusal to a branch rule, a
    ruleset, or any other specific cause — the provider's merge-refusal
    status is a shared bucket covering every "cannot merge" reason, and
    the refusal text alone cannot disambiguate which one applied.

    `_merge_prs` calls this on a refused merge to build the message it
    records as that pull request's failure and prints to the diagnostic
    stream. Recording a refusal — rather than silently retrying with a
    different strategy, or letting an exception escape — is the caller's
    contract; neither is reachable from here, since this function neither
    loops nor recurses and its only decision is which literal string to
    return.

    ``refusal`` is **not** passed through ``wrap_untrusted``, unlike every
    other free-text ingress in this module. It is provider-composed error
    text about a merge that was refused — not a template interpolating any
    pull-request author's content — so the threat the marker exists for does
    not reach it. That reasoning depends on the provider's error text staying
    free of submitted content: if it ever echoes any, this becomes an
    unwrapped path onto an agent-consumed surface and needs the marker.
    """
    prefix = RESOLUTION_REASON_PREFIXES["merge_refused"]
    return f"{prefix}: {strategy} refused — {refusal}"


_COMMIT_SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")


def validate_commit_sha(sha: object) -> str:
    """Return ``sha`` when it is a full lowercase hex commit id, else raise InvalidInputError.

    Public so a caller can vet a value read from an untrusted file before it is
    compared with a remote head or reaches a ``gh`` argv.
    """
    if not isinstance(sha, str) or not _COMMIT_SHA.fullmatch(sha):
        raise InvalidInputError("a commit id must be 40 (or 64) lowercase hex characters")
    return sha


def _do_merge(
    repo_path: str,
    pr_number: str,
    author_email: str,
    merge_method: str,
    runner: rp.Runner,
    expected_head: str | None = None,
) -> tuple[bool, str]:
    argv = _merge_argv(pr_number, merge_method, expected_head, author_email=author_email)
    return _run_merge(argv, repo_path, runner)


def _merge_argv(
    pr_number: str,
    merge_method: str,
    expected_head: str | None,
    *,
    author_email: str | None = None,
    repo: str | None = None,
) -> list[str]:
    argv = ["gh", "pr", "merge", pr_number]
    if repo is not None:
        argv += ["--repo", repo]
    argv.append(_MERGE_METHOD_FLAGS[merge_method])
    if author_email is not None:
        argv += ["--author-email", author_email]
    if expected_head is not None:
        argv += ["--match-head-commit", expected_head]
    return argv


def _run_merge(argv: list[str], cwd: str | None, runner: rp.Runner) -> tuple[bool, str]:
    r = rp.run(argv, cwd=cwd, runner=runner)
    if r.returncode != 0:
        return False, r.stderr.strip() or "gh pr merge failed"
    return True, ""


def merge_repository_pull_request(
    repo: str, pr: int, merge_method: str, expected_head: str, runner: rp.Runner
) -> tuple[bool, str]:
    """Merge repo#pr by owner/name with no checkout, pinned to expected_head; (False, the forge's reason) on refusal.

    Never passes an admin bypass: a pull request the forge will not merge stays unmerged.
    """
    _checked_pull_request(repo, pr)
    validate_commit_sha(expected_head)
    return _run_merge(_merge_argv(str(pr), merge_method, expected_head, repo=repo), None, runner)


def head_moved(reason: str) -> bool:
    """Whether a merge refusal says the pinned head is no longer the branch's head."""
    lowered = reason.lower()
    return "http 409" in lowered and "head branch was modified" in lowered


def _deletable_branch(branch: str) -> bool:
    return bool(branch) and branch not in ("main", "master") and not branch.startswith("-")


def delete_repository_branch(repo: str, branch: str, runner: rp.Runner) -> bool:
    """Delete repo's branch through the API (no checkout); True when the forge deleted it."""
    _checked_pull_request(repo, 1)
    if not _deletable_branch(branch):
        return False
    r = rp.run(
        ["gh", "api", "-X", "DELETE", f"repos/{repo}/git/refs/heads/{quote(branch, safe='/')}"],
        runner=runner,
    )
    return r.returncode == 0


def _full_name(repo: object) -> str | None:
    name = repo.get("full_name") if isinstance(repo, dict) else None
    return name.lower() if isinstance(name, str) else None


def pull_request_mergeability(repo: str, pr: int, runner: rp.Runner) -> dict:
    """{state, draft, mergeable, mergeable_state, branch, head_repo, base_repo} of repo#pr,
    as the forge reports it now."""
    base = _checked_pull_request(repo, pr)
    view = _gh_api(f"{base}/pulls/{pr}", None, runner)
    try:
        return {
            "state": view["state"],
            "draft": view["draft"],
            "mergeable": view["mergeable"],
            "mergeable_state": view["mergeable_state"],
            "branch": view["head"]["ref"],
            "head_repo": _full_name(view["head"].get("repo")),
            "base_repo": _full_name(view["base"].get("repo")),
        }
    except (KeyError, TypeError) as exc:
        raise ForgeReadError("gh-failed", f"{base}/pulls/{pr} did not report its mergeability") from exc


def repository_merge_strategies(repo: str, runner: rp.Runner) -> frozenset[str] | str:
    """The merge strategies repo permits, or PERMITTED_STRATEGIES_LOOKUP_FAILED when the forge cannot say."""
    _checked_pull_request(repo, 1)
    try:
        view = _gh_api(f"repos/{repo}", None, runner)
    except ForgeReadError:
        return PERMITTED_STRATEGIES_LOOKUP_FAILED
    fields = {"allow_merge_commit": "merge", "allow_squash_merge": "squash", "allow_rebase_merge": "rebase"}
    if not isinstance(view, dict) or not all(isinstance(view.get(f), bool) for f in fields):
        return PERMITTED_STRATEGIES_LOOKUP_FAILED
    return frozenset(s for f, s in fields.items() if view[f])


def _delete_remote_branch(repo_path: str, branch: str, runner: rp.Runner) -> None:
    if not _deletable_branch(branch):
        return
    rp.run(
        ["git", "-C", repo_path, "push", "origin", "--delete", "--", branch],
        runner=runner,
    )


def _skip_remaining(
    ordered: list[PRPair],
    merged: list[str],
    failed: dict[str, str],
    skipped: dict[str, str],
    failed_pair: PRPair,
) -> None:
    failed_key = f"{failed_pair.repo_path}:{failed_pair.pr_number}"
    for pair in ordered:
        key = f"{pair.repo_path}:{pair.pr_number}"
        if key not in merged and key not in failed and key not in skipped:
            skipped[key] = f"blocked by {failed_key}"


def _merge_method_notice(merge_method: str | None) -> str | None:
    """Return the pre-merge diagnostic notice for a loaded `merge_method`,
    or `None` when no notice is warranted.

    `_load_merge_method`'s three-way contract maps to three distinguishable
    outcomes here: `None` (the configuration could not be read or
    understood — the malformed-input case, resolving to squash as the safe
    direction) and `AUTOMATIC_MERGE_METHOD` (a readable, well-formed
    configuration that omits the key or names automatic selection
    explicitly) each get their own notice text, so a corrupt file is never
    read as a deliberate choice. Any concrete strategy (`merge`/`squash`/
    `rebase`) is an explicit configuration and gets no notice at all.

    The `None` branch is reached from `_merge_prs` only on an
    operator-directed run: `_load_auto_merge` reads the same file and
    returns False on the same four conditions that make
    `_load_merge_method` return `None`, so without operator direction the
    auto-merge gate refuses such a run before this notice is reached.
    """
    if merge_method is None:
        return (
            "portage merge: [release].merge_method could not be read — "
            f"defaulting to {_RESTORE_SQUASH_METHOD} — check the group "
            "TOML's [release] block for a missing file, invalid TOML, or a "
            "malformed table."
        )
    if merge_method == AUTOMATIC_MERGE_METHOD:
        return (
            "portage merge: [release].merge_method is automatic selection "
            "— merges will use whichever strategy the target repository "
            "permits, preferring rebase."
        )
    return None


#: The resolution reasons that mean something went wrong rather than that
#: automatic selection made an ordinary choice: a lookup that failed, a
#: series too long to read, and a repository reporting no permitted
#: strategy at all. `_restore_squashing_hint` withholds its opt-out from any
#: run carrying one of these.
_FAULT_RESOLUTION_PREFIXES = frozenset(
    RESOLUTION_REASON_PREFIXES[key]
    for key in (
        "auto_series_lookup_failed",
        "auto_series_truncated",
        "auto_lookup_failed",
        "auto_none_permitted",
    )
)


def _restore_squashing_hint(reasons: list[str]) -> str | None:
    """Return the end-of-run instruction for opting out of automatic
    selection, or `None` when this run must not carry one.

    The opt-out is withheld from any run in which a pull request resolved
    through a fault rung (`_FAULT_RESOLUTION_PREFIXES`). The instruction is
    individually accurate wherever it appears — automatic selection *is*
    configured, and that *is* how to opt out — so the risk it carries is
    co-occurrence, not wrong text: a reader who meets an unexpected
    fallback and a standing "pin merge_method" instruction in the same
    stream can pin the whole group's configuration in response to a one-off
    provider fault. Withholding it is the only remedy that removes the
    correlation; rewording it in place does not.

    This is why the hint runs at the end rather than beside the top-of-run
    disclosure: only a summary that has seen every outcome can tell an
    ordinary automatic choice from a fault. A run that resolved nothing at
    all (every pull request skipped, or a refusal before the first
    resolution) also gets no hint — there is no choice to opt out of.
    """
    if not reasons:
        return None
    if any(reason.split(":", 1)[0] in _FAULT_RESOLUTION_PREFIXES for reason in reasons):
        return None
    return (
        "portage merge: automatic selection chose the strategy for this run "
        f'— add `[release] merge_method = "{_RESTORE_SQUASH_METHOD}"` to the '
        "group TOML to always squash instead."
    )


def _merge_prs(
    pr_pairs: list[PRPair],
    manifest_path: str,
    toml_path: str | None,
    runner: rp.Runner,
    *,
    operator_directed: bool = False,
) -> dict[str, Any]:
    for pair in pr_pairs:
        validate_pr_number(pair.pr_number)
        if pair.expected_head is not None:
            validate_commit_sha(pair.expected_head)

    manifest_data = _load_manifest(manifest_path)
    member_names = {m["name"] for m in manifest_data.get("members", [])}

    merge_order = _load_merge_order(toml_path)

    # auto_merge gate — fail-closed: refuse before any subprocess call unless
    # [release].auto_merge is explicitly true or the operator directed this
    # merge. With auto_merge off the operator owns the timing of every merge;
    # `operator_directed` is the caller's attestation that they did, and is
    # not something this layer can verify. Only the auto_merge gate yields to
    # it — merge_order, merge_method, and per-PR readiness still apply.
    if not operator_directed and not _load_auto_merge(toml_path):
        raise AutoMergeDisabledError(
            "refusing to merge — auto_merge is unset/false, so merges wait for the "
            "operator's direction. Pass --operator-directed only when the operator "
            "has told you to merge these PRs; to merge without asking, add "
            "`[release] auto_merge = true` to the group TOML."
        )

    # merge_method gate — fail-closed on an unrecognized value, before any
    # subprocess call. A malformed or unreadable configuration resolves to
    # squash, the safe direction; a well-formed configuration that names
    # automatic selection explicitly, or omits the key, is left as
    # AUTOMATIC_MERGE_METHOD for the per-pull-request resolver below rather
    # than collapsed here. Either case announces itself on stderr rather
    # than switching silently, and the two announce distinguishably —
    # `_merge_method_notice` picks the text. The notice itself is printed
    # below, after the merge_order gates, so a refused run never announces
    # a merge method it never used.
    merge_method = _load_merge_method(toml_path)
    merge_method_notice = _merge_method_notice(merge_method)
    if merge_method is None:
        merge_method = _RESTORE_SQUASH_METHOD

    # Merge safety gate
    if len(pr_pairs) > 1 and not merge_order:
        n = len(pr_pairs)
        raise MergeOrderRequiredError(
            f"refusing to merge {n} PRs with no merge_order declared — "
            f"add merge_order = [...] to the [release] block of your group TOML"
        )

    if merge_order:
        for entry in merge_order:
            if entry not in member_names:
                raise MergeConfigError(
                    f"merge_prs: merge_order entry '{entry}' not in manifest members (known: {sorted(member_names)})"
                )

    if merge_method_notice is not None:
        print(merge_method_notice, file=sys.stderr)

    if merge_order:
        pair_by_name = {p.member_name: p for p in pr_pairs}
        ordered: list[PRPair] = []
        for name in merge_order:
            if name in pair_by_name:
                ordered.append(pair_by_name[name])
        covered = {p.member_name for p in ordered}
        for pair in pr_pairs:
            if pair.member_name not in covered:
                ordered.append(pair)
    else:
        ordered = list(pr_pairs)

    author_email = _resolve_author_email(runner)

    merged: list[str] = []
    failed: dict[str, str] = {}
    skipped: dict[str, str] = {}
    resolution_reasons: list[str] = []

    for pair in ordered:
        key = f"{pair.repo_path}:{pair.pr_number}"

        state = _get_pr_state(pair.repo_path, pair.pr_number, runner)
        if state is None:
            failed[key] = "gh pr view failed"
            _skip_remaining(ordered, merged, failed, skipped, pair)
            break

        if state.get("state") == "MERGED":
            skipped[key] = "already merged"
            continue

        if state.get("isDraft"):
            failed[key] = "draft PR — not ready to merge"
            _skip_remaining(ordered, merged, failed, skipped, pair)
            break

        mergeable = state.get("mergeable")
        merge_state = state.get("mergeStateStatus")
        if mergeable != "MERGEABLE" or merge_state != "CLEAN":
            failed[key] = f"not ready: mergeable={mergeable}, mergeState={merge_state}"
            _skip_remaining(ordered, merged, failed, skipped, pair)
            break

        # One shared fetch per pull request: the stack-entry read below and
        # the capability read that follows it (when selection is automatic)
        # both key off this cache, so a caller needing both signals for the
        # same pull request costs one repository query, not two.
        query_cache: dict[tuple[str, str, bool], dict | None] = {}

        # An explicitly configured strategy resolves on the resolver's first
        # rung, so the commit series is never read — and the `commits`
        # selection is the whole payload of this query. Decided here, before
        # the first call, because `merge_method` is known up front while the
        # permitted set is not.
        include_commits = merge_method == AUTOMATIC_MERGE_METHOD
        stack = _get_stack_entry(
            pair.repo_path,
            pair.pr_number,
            runner,
            cache=query_cache,
            include_commits=include_commits,
        )
        if stack is not None:
            stack_number = stack.get("number", "?")
            failed[key] = (
                f"PR #{pair.pr_number} is a member of stacked-PR chain #{stack_number} — "
                "refusing to merge: legacy merge endpoints (`gh pr merge`) cannot merge "
                "a stacked PR and a single merge call would cascade lower PRs in the "
                "stack past the human-approval gate"
            )
            _skip_remaining(ordered, merged, failed, skipped, pair)
            break

        if merge_method == AUTOMATIC_MERGE_METHOD:
            permitted = get_permitted_merge_strategies(pair.repo_path, pair.pr_number, runner, cache=query_cache)
        else:
            permitted = frozenset()

        # Read the series only where the resolver will actually consult it
        # (`_series_decides`); paying for the read anywhere else is a wasted
        # round trip. `series` stays `None` for every other case — never
        # resolved here — so `resolve_merge_strategy` never receives its own
        # "not consulted" default in the one branch where that default is
        # indistinguishable from a genuine provider failure.
        series: list[tuple[str, int]] | str | None = None
        if _series_decides(merge_method, permitted):
            series = get_commit_series(pair.repo_path, pair.pr_number, runner, cache=query_cache)

        strategy, reason = resolve_merge_strategy(merge_method, permitted, series=series)
        resolution_reasons.append(reason)

        print(
            f"portage merge: PR #{pair.pr_number} ({pair.member_name}): strategy '{strategy}' — {reason}",
            file=sys.stderr,
        )

        ok, err = _do_merge(pair.repo_path, pair.pr_number, author_email, strategy, runner, pair.expected_head)
        if not ok:
            described = describe_merge_refusal(strategy, err)
            failed[key] = described
            print(f"portage merge: {described}", file=sys.stderr)
            _skip_remaining(ordered, merged, failed, skipped, pair)
            break

        merged.append(key)
        branch = state.get("headRefName", "")
        _delete_remote_branch(pair.repo_path, branch, runner)

    if merge_method == AUTOMATIC_MERGE_METHOD:
        hint = _restore_squashing_hint(resolution_reasons)
        if hint is not None:
            print(hint, file=sys.stderr)

    return {"merged": merged, "failed": failed, "skipped": skipped}


HUMAN_APPROVED_LABEL = "human-approved"

#: The review states that change where a reviewer stands. `COMMENTED` (and
#: `PENDING`) leave a standing approval untouched — GitHub itself keeps the
#: approval when the same reviewer later leaves a plain comment — so only
#: these three ever supersede an earlier review.
_DECISIVE_REVIEW_STATES = frozenset({"APPROVED", "CHANGES_REQUESTED", "DISMISSED"})


def _latest_decisive_reviews(reviews: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return each `User` reviewer's most recent decisive review, in first-seen order.

    The reviews API returns every review a PR ever collected, including
    approvals their author has since withdrawn, so "any APPROVED anywhere in
    the list" is not the reviewer's current position. Collapsing to the
    latest decisive state per reviewer mirrors the label path's
    last-event-wins rule below: a later `CHANGES_REQUESTED` or a dismissal
    supersedes the earlier `APPROVED`, and a later approval supersedes an
    earlier objection. Sorted by `submitted_at` first (with the API's own
    order as the tiebreak) so an out-of-order page cannot invert the result.
    """
    ordered = sorted(
        enumerate(reviews),
        key=lambda pair: (str((pair[1] or {}).get("submitted_at") or ""), pair[0]),
    )
    latest: dict[str, dict[str, Any]] = {}
    for _index, review in ordered:
        user = (review or {}).get("user") or {}
        if user.get("type") != "User":
            continue
        if review.get("state") not in _DECISIVE_REVIEW_STATES:
            continue
        latest[str(user.get("login"))] = review
    return list(latest.values())


def _head_commit(owner_repo: str, repo_path: str, pr_number: str, *, runner: rp.Runner) -> tuple[str, str]:
    """Return the PR's ``(head_sha, head_committed_at)``.

    Both halves are what pins an approval to a commit. The SHA comes from the
    PR object; the timestamp comes from the PR's own commits list — the
    mechanism chosen over the timeline's `committed` events because the
    commits list is a plain, paginated, always-present collection whose
    entries carry the SHA and the commit date together, so the head can be
    matched exactly rather than inferred from event ordering.

    A head commit absent from that list means the answer could not be
    determined (a PR beyond the commits endpoint's cap, or a force-push
    racing this read). That raises rather than degrading to "not stale":
    every caller of this function is a merge gate, and a gate that guesses
    is the vulnerability it exists to close.
    """
    pr = _gh(["api", f"repos/{owner_repo}/pulls/{pr_number}"], cwd=repo_path, runner=runner)
    head_sha = ((pr or {}).get("head") or {}).get("sha") if isinstance(pr, dict) else None
    if not head_sha:
        raise RuntimeError(
            f"approval: could not read the head SHA of PR #{pr_number} in {repo_path} — "
            "an approval cannot be pinned to a commit without it"
        )

    commits = _gh(
        ["api", f"repos/{owner_repo}/pulls/{pr_number}/commits", "--paginate"],
        cwd=repo_path,
        runner=runner,
    )
    if not isinstance(commits, list):
        raise RuntimeError(f"approval: could not fetch the commits of PR #{pr_number} in {repo_path}")

    for commit in commits:
        if (commit or {}).get("sha") == head_sha:
            date = (((commit.get("commit") or {}).get("committer") or {}).get("date")) or ""
            if date:
                return head_sha, date
            break

    raise RuntimeError(
        f"approval: head commit {head_sha} of PR #{pr_number} in {repo_path} carries no "
        "readable timestamp in the PR's commits list — cannot tell whether the "
        "`human-approved` label predates it"
    )


def _check_approval(repo_path: str, pr_number: str, *, runner: rp.Runner) -> dict[str, Any]:
    """Read-only check: does this PR carry a human-authored approval signal *for its head*?

    Checked in order: a `User` (non-bot) reviewer whose *latest* decisive
    review is `APPROVED` (see :func:`_latest_decisive_reviews` — a withdrawn
    or dismissed approval never counts); then the `human-approved` label,
    current-state-per-timeline, applied by a `User` actor with no
    `performed_via_github_app`. Both paths are last-event-wins, deliberately:
    a signal its author has taken back is not a signal. The label path exists
    because GitHub 422s an approving review by the PR's own author, so a
    self-authored PR can never satisfy the review signal.

    **Every signal is pinned to the PR's current head commit.** GitHub does
    not dismiss reviews on a new push unless branch protection is configured
    to, and it never un-applies a label, so an unpinned check answers
    "approved" for code no human ever saw: approve at commit A, push commit
    B, merge B. A review therefore counts only when its ``commit_id`` is the
    head SHA, and a label only when its `labeled` event postdates the head
    commit's own timestamp (inclusive — a label stamped in the same second as
    the push was not applied before it).

    A signal that exists but predates the head is its own answer, distinct
    from having none: the result carries ``stale: True`` with the source and
    actor that produced it, so the operator is told to re-approve after
    reviewing the new commits rather than to go find an approver.
    """
    validate_pr_number(pr_number)
    owner_repo = _get_owner_repo(repo_path, runner)
    if not owner_repo:
        raise RuntimeError(f"approval: could not resolve owner/repo for {repo_path}")

    head_sha, head_committed_at = _head_commit(owner_repo, repo_path, pr_number, runner=runner)

    reviews = _gh(
        ["api", f"repos/{owner_repo}/pulls/{pr_number}/reviews", "--paginate"],
        cwd=repo_path,
        runner=runner,
    )
    if reviews is None:
        raise RuntimeError(f"approval: could not fetch reviews for PR #{pr_number} in {repo_path}")

    # A stale signal is remembered, not returned yet: a *fresh* signal from
    # the other path still approves the PR, so the label check below gets to
    # run before staleness becomes the answer.
    stale: dict[str, Any] | None = None

    for review in _latest_decisive_reviews(reviews):
        if review.get("state") != "APPROVED":
            continue
        user = review.get("user") or {}
        signal_sha = review.get("commit_id")
        if signal_sha == head_sha:
            return {
                "approved": True,
                "stale": False,
                "source": "review",
                "actor": user.get("login"),
                "head_sha": head_sha,
                "signal_sha": signal_sha,
            }
        if stale is None:
            stale = {
                "approved": False,
                "stale": True,
                "source": "review",
                "actor": user.get("login"),
                "head_sha": head_sha,
                "signal_sha": signal_sha,
            }

    timeline = _gh(
        ["api", f"repos/{owner_repo}/issues/{pr_number}/timeline", "--paginate"],
        cwd=repo_path,
        runner=runner,
    )
    if timeline is None:
        raise RuntimeError(f"approval: could not fetch timeline for PR #{pr_number} in {repo_path}")

    label_events = [
        e
        for e in timeline
        if e.get("event") in ("labeled", "unlabeled") and (e.get("label") or {}).get("name") == HUMAN_APPROVED_LABEL
    ]
    label_events.sort(key=lambda e: e.get("created_at") or "")

    if label_events:
        last = label_events[-1]
        if last.get("event") == "labeled":
            actor = last.get("actor") or {}
            if actor.get("type") == "User" and last.get("performed_via_github_app") is None:
                labeled_at = str(last.get("created_at") or "")
                # ISO-8601 UTC timestamps, as GitHub returns them, order
                # correctly as plain strings — no parsing, no timezone
                # arithmetic, and no dependency on a clock this process reads.
                fresh = bool(labeled_at) and labeled_at >= head_committed_at
                result = {
                    "approved": fresh,
                    "stale": not fresh,
                    "source": "label",
                    "actor": actor.get("login"),
                    "head_sha": head_sha,
                    "signal_at": labeled_at,
                    "head_committed_at": head_committed_at,
                }
                if fresh:
                    return result
                stale = result

    if stale is not None:
        return stale

    return {
        "approved": False,
        "stale": False,
        "source": None,
        "actor": None,
        "head_sha": head_sha,
    }


# ---------------------------------------------------------------------------
# prs.json sidecar — ported from release_prs_sidecar.py
# ---------------------------------------------------------------------------


def _sidecar_write(path: Path | str, prs: list[dict[str, str]]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)

    data: dict[str, Any] = {
        "schema_version": 1,
        "prs": prs,
        "external_tracker": None,
    }

    fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=".prs-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, str(p))
        os.chmod(str(p), 0o600)
    except Exception as e:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise SidecarError(f"release_prs_sidecar: write failed at {p}: {e}") from e


def _sidecar_read(path: Path | str) -> dict[str, Any]:
    p = Path(path)

    try:
        text = p.read_text(encoding="utf-8")
    except OSError as e:
        raise SidecarError(f"release_prs_sidecar: cannot read sidecar at {p}: {e}") from e

    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise SidecarError(f"release_prs_sidecar: malformed JSON in sidecar at {p}: {e}") from e

    if not isinstance(data, dict):
        raise SidecarError(f"release_prs_sidecar: sidecar at {p} is not a JSON object")

    if "prs" not in data:
        raise SidecarError(f"release_prs_sidecar: sidecar at {p} is missing required 'prs' field")

    return data


# ---------------------------------------------------------------------------
# Surface bindings
# ---------------------------------------------------------------------------


class _GitHubPR(PRSurface):
    def __init__(self, runner: rp.Runner) -> None:
        self._runner = runner

    def open(self, sidecar_path: Path | str, prs: list[dict[str, str]]) -> None:
        _sidecar_write(sidecar_path, prs)

    def read_sidecar(self, sidecar_path: Path | str) -> dict[str, Any]:
        """Read the prs.json sidecar (the read half of pr.open's write)."""
        return _sidecar_read(sidecar_path)

    def status(
        self,
        repo_path: str,
        pr_number: str,
        *,
        since: str | None = None,
        review_bot_login: str | None = None,
    ) -> dict[str, Any]:
        return _check_status(
            repo_path,
            pr_number,
            since=since,
            review_bot_login=review_bot_login,
            runner=self._runner,
        )

    def evaluate(
        self,
        status: dict[str, Any],
        *,
        review_bot_login: str | None = None,
        fail_count: int = 0,
    ) -> dict[str, Any]:
        return _evaluate(status, review_bot_login=review_bot_login, fail_count=fail_count)

    def summary_inputs(self, repo_path: str, pr_number: str) -> dict[str, Any]:
        return _summary_inputs(repo_path, pr_number, runner=self._runner)

    def merge(
        self,
        pr_pairs: Sequence[PRPair],
        manifest_path: str,
        *,
        toml_path: str | None = None,
        operator_directed: bool = False,
    ) -> dict[str, Any]:
        return _merge_prs(
            list(pr_pairs),
            manifest_path,
            toml_path,
            self._runner,
            operator_directed=operator_directed,
        )

    def approval(self, repo_path: str, pr_number: str) -> dict[str, Any]:
        return _check_approval(repo_path, pr_number, runner=self._runner)

    def head_commit(self, repo_path: str, pr_number: str) -> str:
        validate_pr_number(pr_number)
        owner_repo = _get_owner_repo(repo_path, self._runner)
        if not owner_repo:
            raise RuntimeError(f"head commit: could not resolve owner/repo for {repo_path}")
        pr = _gh(["api", f"repos/{owner_repo}/pulls/{pr_number}"], cwd=repo_path, runner=self._runner)
        head_sha = ((pr or {}).get("head") or {}).get("sha") if isinstance(pr, dict) else None
        if not head_sha:
            raise RuntimeError(f"head commit: could not read the head SHA of PR #{pr_number} in {repo_path}")
        return head_sha

    def head_branch(self, repo_path: str, pr_number: str) -> str | None:
        validate_pr_number(pr_number)
        state = _get_pr_state(repo_path, pr_number, self._runner)
        branch = state.get("headRefName") if state else None
        return branch or None


class _GitHubCI(CISurface):
    def __init__(self, runner: rp.Runner, pr: _GitHubPR) -> None:
        self._runner = runner
        self._pr = pr

    def checks(
        self,
        repo_path: str,
        pr_number: str,
        *,
        since: str | None = None,
        review_bot_login: str | None = None,
    ) -> dict[str, Any]:
        # Deliberate same-underlying-read alias of pr.status: ci.checks and pr.status
        # both fetch the current PR check state; they exist as separate surface methods
        # so callers can route through the appropriate surface (CI vs PR concern).
        return _check_status(
            repo_path,
            pr_number,
            since=since,
            review_bot_login=review_bot_login,
            runner=self._runner,
        )

    def wait(
        self,
        pr_pairs: Sequence[tuple[str, str]],
        *,
        since: str | None = None,
        timeout: int = 1800,
        interval: int = 30,
        review_bot_login: str | None = None,
    ) -> dict[str, Any]:
        elapsed = 0

        while elapsed < timeout:
            actionable: dict[str, Any] = {}
            waiting: dict[str, Any] = {}

            for repo, pr in pr_pairs:
                key = f"{repo}:{pr}"
                try:
                    status = self._pr.status(
                        repo,
                        pr,
                        since=since,
                        review_bot_login=review_bot_login,
                    )
                    result = self._pr.evaluate(
                        status,
                        review_bot_login=review_bot_login,
                        fail_count=0,
                    )
                except Exception as e:
                    result = {"action": "error", "reason": str(e)}

                if result.get("action") == "wait":
                    waiting[key] = result
                else:
                    actionable[key] = result

            if actionable:
                return {"actionable": actionable, "waiting": waiting}

            sleep_for = min(interval, timeout - elapsed)
            time.sleep(sleep_for)
            elapsed += sleep_for

        return {"timeout": True, "elapsed_seconds": elapsed}


class GitHubProvider(Provider):
    """GitHub backend implementing the repos/pr/ci surfaces."""

    def __init__(self, runner: rp.Runner | None = None) -> None:
        effective = runner if runner is not None else rp._default_runner
        self._runner = effective
        self.repos = _GitHubRepos(effective)
        self.pr = _GitHubPR(effective)
        self.ci = _GitHubCI(effective, self.pr)


# ---------------------------------------------------------------------------
# Forge reads as the bot identity
# ---------------------------------------------------------------------------

REASON_NO_PULL_REQUEST_RULE = "no-pull-request-rule"
REASON_NO_REQUIRED_CHECKS = "no-required-checks"
REASON_BOT_CAN_BYPASS = "bot-can-bypass"
REASON_NO_OWNER_APPROVAL = "no-owner-approval-on-sensitive-paths"
PR_STATES = ("open", "merged", "closed", "none")


class ForgeReadError(Exception):
    """A forge read that could not be answered; `code` is the fixed error code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


_RULESET_PAGE_SIZE = 100
_STATUS_PROBE_SHA = "0" * 40


def merge_identity_refusal(repo_path: str, *, runner: rp.Runner) -> tuple[str, str] | None:
    """Why the identity `runner` authenticates as may not merge for *repo_path*'s repository, or None.

    Returns `(owner/repo, reason)`. The identity must read the repository and must hold neither admin nor
    maintain on it; push is required to merge and is never refused. A status write to a commit that does not
    exist answers 422 for an identity that can write statuses and 403 or 404 for one that cannot, so 422 (or
    a write that succeeds) refuses, and any answer the probe cannot read refuses too.
    """
    return _identity_refusal(_forge_repo(repo_path, runner), repo_path, runner)


def repository_merge_identity_refusal(repo: str, *, runner: rp.Runner) -> tuple[str, str] | None:
    """merge_identity_refusal for a repository named owner/name, with no checkout."""
    _checked_pull_request(repo, 1)
    return _identity_refusal(repo, None, runner)


def _identity_refusal(repo: str, repo_path: str | None, runner: rp.Runner) -> tuple[str, str] | None:
    try:
        read = rp.run(["gh", "api", f"repos/{repo}"], cwd=repo_path, runner=runner)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return repo, f"could not tell whether it can read the repository: {exc}"
    if read.returncode != 0:
        return repo, "it cannot read the repository, so its role could not be read"
    try:
        permissions = json.loads(read.stdout)["permissions"]
        admin, maintain, pull = permissions["admin"], permissions["maintain"], permissions["pull"]
    except (json.JSONDecodeError, KeyError, TypeError):
        return repo, "could not tell its role: the forge answered no permissions"
    if admin:
        return repo, "it holds the admin role on the repository"
    if maintain:
        return repo, "it holds the maintain role on the repository"
    if not pull:
        return repo, "it cannot read the repository, so its role could not be read"
    try:
        probe = rp.run(
            [
                "gh",
                "api",
                "--method",
                "POST",
                f"repos/{repo}/statuses/{_STATUS_PROBE_SHA}",
                "-f",
                "state=success",
                "-f",
                "context=trailhead-merge-identity-probe",
            ],
            cwd=repo_path,
            runner=runner,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return repo, f"could not tell its status rights: {exc}"
    answer = probe.stderr or ""
    if probe.returncode == 0 or "HTTP 422" in answer:
        return repo, "it can write a commit status"
    if ("HTTP 403" in answer and "not accessible by" in answer) or "HTTP 404" in answer:
        return None
    return repo, "could not tell its status rights: the forge's answer to a status write was unexpected"


_CODEOWNERS_LOCATIONS = (".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS")


def _gh_api(path: str, repo_path: str, runner: rp.Runner, *, absent_is_none: bool = False) -> Any:
    """One `gh api` read; any failure is a :class:`ForgeReadError`, a 404 is None when asked."""
    try:
        r = rp.run(["gh", "api", path], cwd=repo_path, runner=runner)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ForgeReadError("gh-failed", f"gh could not run for {path}: {exc}") from exc
    if r.returncode != 0:
        detail = (r.stderr or "").strip().splitlines()
        if absent_is_none and "HTTP 404" in (r.stderr or ""):
            return None
        raise ForgeReadError("gh-failed", f"gh api {path} failed: {detail[0] if detail else 'no output'}")
    try:
        return json.loads(r.stdout)
    except json.JSONDecodeError as exc:
        raise ForgeReadError("gh-failed", f"gh api {path} answered something unparseable") from exc


def _gh_api_list(path: str, repo_path: str, runner: rp.Runner) -> list[dict]:
    sep = "&" if "?" in path else "?"
    items: list[dict] = []
    page = 1
    while True:
        batch = _gh_api(f"{path}{sep}per_page={_RULESET_PAGE_SIZE}&page={page}", repo_path, runner)
        if not isinstance(batch, list):
            raise ForgeReadError("gh-failed", f"gh api {path} did not answer a list")
        items.extend(i for i in batch if isinstance(i, dict))
        if len(batch) < _RULESET_PAGE_SIZE:
            return items
        page += 1


def _forge_repo(repo_path: str, runner: rp.Runner) -> str:
    owner_repo = _get_owner_repo(repo_path, runner)
    if not owner_repo:
        raise ForgeReadError("repository-unresolved", f"{repo_path} has no github.com origin remote")
    return owner_repo


_PR_PAGE_SIZE = 100
_REPO_NAME = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
_REVIEW_THREADS_QUERY = (
    "query($owner:String!,$name:String!,$number:Int!,$cursor:String){repository(owner:$owner,name:$name)"
    "{pullRequest(number:$number){reviewThreads(first:100,after:$cursor){totalCount nodes{isResolved "
    "resolvedBy{login} comments(last:1){nodes{author{login} url}}} pageInfo{hasNextPage endCursor}}}}}"
)


def _checked_pull_request(repo: str, pr: int) -> str:
    if (
        not _REPO_NAME.fullmatch(repo)
        or {".", ".."} & set(repo.split("/"))
        or not isinstance(pr, int)
        or isinstance(pr, bool)
        or pr < 1
    ):
        raise InvalidInputError("a pull request is named by an owner/name repository and a positive number")
    return f"repos/{repo}"


def _gh_api_counted(path: str, key: str, runner: rp.Runner) -> list[dict]:
    """Every item of a `{total_count, <key>: [...]}` read; fewer items than the total is a failed read."""
    sep = "&" if "?" in path else "?"
    items: list[dict] = []
    page = 1
    while True:
        body = _gh_api(f"{path}{sep}per_page={_PR_PAGE_SIZE}&page={page}", None, runner)
        if (
            not isinstance(body, dict)
            or not isinstance(body.get(key), list)
            or not isinstance(body.get("total_count"), int)
        ):
            raise ForgeReadError("gh-failed", f"gh api {path} did not answer a counted list of {key}")
        batch = body[key]
        items.extend(i for i in batch if isinstance(i, dict))
        if len(batch) < _PR_PAGE_SIZE:
            break
        page += 1
    if len(items) != body["total_count"]:
        raise ForgeReadError("gh-failed", f"gh api {path} returned {len(items)} of {body['total_count']} {key}")
    return items


def pull_request_head_and_files(repo: str, pr: int, runner: rp.Runner) -> tuple[str, list[str]]:
    """The head commit and every path the pull request changes, a rename's old path included.

    The file list is cross-checked against the count the forge reports, so a list the forge cut short
    (it stops at 3000 files) is a failed read.
    """
    base = _checked_pull_request(repo, pr)
    view = _gh_api(f"{base}/pulls/{pr}", None, runner)
    try:
        head = validate_commit_sha(view["head"]["sha"])
        expected = view["changed_files"]
    except (KeyError, TypeError, InvalidInputError) as exc:
        raise ForgeReadError("gh-failed", f"{base}/pulls/{pr} did not name a head commit and a file count") from exc
    files = _gh_api_list(f"{base}/pulls/{pr}/files", None, runner)
    if len(files) != expected:
        raise ForgeReadError("gh-failed", f"{base}/pulls/{pr}/files returned {len(files)} of {expected} files")
    paths: list[str] = []
    for entry in files:
        for field_name in ("filename", "previous_filename"):
            value = entry.get(field_name)
            if isinstance(value, str) and value and value not in paths:
                paths.append(value)
    return head, paths


def pull_request_texts(repo: str, pr: int, runner: rp.Runner) -> dict[str, list[dict]]:
    """The pull request's conversation comments, reviews and inline review comments, every page of each."""
    base = _checked_pull_request(repo, pr)
    return {
        "comments": _gh_api_list(f"{base}/issues/{pr}/comments", None, runner),
        "reviews": _gh_api_list(f"{base}/pulls/{pr}/reviews", None, runner),
        "review_comments": _gh_api_list(f"{base}/pulls/{pr}/comments", None, runner),
    }


def pull_request_review_threads(repo: str, pr: int, runner: rp.Runner) -> list[dict]:
    """Every review thread as `{resolved, resolved_by, last_author, url}`; a null resolver or no comment is None."""
    _checked_pull_request(repo, pr)
    owner, name = repo.split("/")
    threads: list[dict] = []
    cursor: str | None = None
    while True:
        argv = [
            "gh",
            "api",
            "graphql",
            "-f",
            f"query={_REVIEW_THREADS_QUERY}",
            "-f",
            f"owner={owner}",
            "-f",
            f"name={name}",
            "-F",
            f"number={pr}",
        ]
        if cursor is not None:
            argv += ["-f", f"cursor={cursor}"]
        try:
            r = rp.run(argv, runner=runner)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ForgeReadError("gh-failed", f"gh could not run the review thread read: {exc}") from exc
        if r.returncode != 0:
            detail = (r.stderr or "").strip().splitlines()
            raise ForgeReadError("gh-failed", f"the review thread read failed: {detail[0] if detail else 'no output'}")
        try:
            body = json.loads(r.stdout)
            connection = body["data"]["repository"]["pullRequest"]["reviewThreads"]
            nodes, info, total = connection["nodes"], connection["pageInfo"], connection["totalCount"]
            for node in nodes:
                last = (node["comments"]["nodes"] or [None])[-1]
                threads.append(
                    {
                        "resolved": bool(node["isResolved"]),
                        "resolved_by": (node["resolvedBy"] or {}).get("login"),
                        "last_author": ((last or {}).get("author") or {}).get("login"),
                        "url": (last or {}).get("url"),
                    }
                )
            more, cursor = bool(info["hasNextPage"]), info["endCursor"]
        except (json.JSONDecodeError, KeyError, TypeError, AttributeError) as exc:
            raise ForgeReadError("gh-failed", "the review thread read answered something unreadable") from exc
        if not more:
            break
        if not isinstance(cursor, str) or not cursor:
            raise ForgeReadError("gh-failed", "the review thread read has another page but no cursor to reach it")
    if len(threads) != total:
        raise ForgeReadError("gh-failed", f"the review thread read returned {len(threads)} of {total} threads")
    return threads


def head_check_runs(repo: str, sha: str, runner: rp.Runner) -> list[dict]:
    """Every check run on *sha*, superseded ones included (`filter=all`)."""
    base = _checked_pull_request(repo, 1)
    return _gh_api_counted(f"{base}/commits/{validate_commit_sha(sha)}/check-runs?filter=all", "check_runs", runner)


def head_workflow_runs(repo: str, sha: str, runner: rp.Runner) -> list[dict]:
    """Every Actions workflow run on *sha*, each at its latest attempt."""
    base = _checked_pull_request(repo, 1)
    return _gh_api_counted(f"{base}/actions/runs?head_sha={validate_commit_sha(sha)}", "workflow_runs", runner)


def workflow_run_attempt(repo: str, run_id: int, attempt: int, runner: rp.Runner) -> dict:
    """One attempt of a workflow run; an attempt the forge does not answer is a failed read."""
    base = _checked_pull_request(repo, 1)
    result = _gh_api(f"{base}/actions/runs/{int(run_id)}/attempts/{int(attempt)}", None, runner)
    if not isinstance(result, dict):
        raise ForgeReadError("gh-failed", f"attempt {attempt} of run {run_id} did not answer a run")
    return result


_CI_CONFIG_PROBES = (".github/workflows/x.yml", ".github/x")


def _codeowners_pattern(pattern: str) -> re.Pattern[str]:
    """A CODEOWNERS (gitignore-style) pattern as a regex over a whole repo-relative path."""
    anchored = pattern.startswith("/") or "/" in pattern.rstrip("/")
    body = pattern.strip("/")
    out = []
    i = 0
    while i < len(body):
        if body.startswith("**", i):
            out.append(".*")
            i += 2
        elif body[i] == "*":
            out.append("[^/]*")
            i += 1
        elif body[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(body[i]))
            i += 1
    return re.compile(("" if anchored else "(?:.*/)?") + "".join(out))


def _codeowners_owner_of(rules: list[tuple[re.Pattern[str], bool]], path: str) -> bool:
    """Whether the last rule matching *path* (or one of its parent directories) names an owner."""
    parts = path.split("/")
    candidates = ["/".join(parts[:n]) for n in range(1, len(parts) + 1)]
    owned = False
    for pattern, has_owner in rules:
        if any(pattern.fullmatch(c) for c in candidates):
            owned = has_owner
    return owned


def _owns_sensitive_paths(codeowners_text: str, location: str) -> bool:
    """Whether CODEOWNERS, with last-match-wins, gives an owner to the CI configuration
    directory (.github/ and everything under it) and to the CODEOWNERS file itself."""
    rules = []
    for line in codeowners_text.splitlines():
        fields = line.split("#", 1)[0].split()
        if fields:
            rules.append((_codeowners_pattern(fields[0]), len(fields) >= 2))
    return all(_codeowners_owner_of(rules, p) for p in (*_CI_CONFIG_PROBES, location))


def _codeowners_text(owner_repo: str, branch: str, repo_path: str, runner: rp.Runner) -> tuple[str, str] | None:
    for location in _CODEOWNERS_LOCATIONS:
        found = _gh_api(
            f"repos/{owner_repo}/contents/{location}?ref={quote(branch, safe='')}",
            repo_path,
            runner,
            absent_is_none=True,
        )
        if isinstance(found, dict) and found.get("encoding") == "base64":
            try:
                return location, base64.b64decode(found.get("content", "")).decode("utf-8", "replace")
            except ValueError as exc:
                raise ForgeReadError("gh-failed", f"{location} is not decodable") from exc
    return None


def forge_rules(repo_path: str, *, runner: rp.Runner) -> dict[str, Any]:
    """Which forge rules the repository at *repo_path* lacks, as fixed reason codes.

    Only rulesets count: classic branch protection cannot be read without admin. A rule counts
    when it comes from an active ruleset (a rule item naming no ruleset is kept). The bot can
    bypass when any ruleset supplying the pull-request or required-checks rule reports
    `current_user_can_bypass` as anything but `never`; a rule item naming no ruleset is
    checked against every active branch ruleset.
    """
    owner_repo = _forge_repo(repo_path, runner)
    repo = _gh_api(f"repos/{owner_repo}", repo_path, runner)
    branch = repo.get("default_branch") if isinstance(repo, dict) else None
    if not isinstance(branch, str) or not branch:
        raise ForgeReadError("gh-failed", f"repos/{owner_repo} did not name a default branch")
    items = _gh_api_list(f"repos/{owner_repo}/rules/branches/{quote(branch, safe='')}", repo_path, runner)
    rulesets = _gh_api_list(f"repos/{owner_repo}/rulesets?includes_parents=true", repo_path, runner)
    active = {
        r.get("id"): r for r in rulesets if r.get("enforcement") == "active" and r.get("target", "branch") == "branch"
    }
    live = [i for i in items if i.get("ruleset_id") is None or i.get("ruleset_id") in active]
    pull_requests = [i for i in live if i.get("type") == "pull_request"]
    checks = [
        i
        for i in live
        if i.get("type") == "required_status_checks" and (i.get("parameters") or {}).get("required_status_checks")
    ]
    reasons: list[str] = []
    if not pull_requests:
        reasons.append(REASON_NO_PULL_REQUEST_RULE)
    if not checks:
        reasons.append(REASON_NO_REQUIRED_CHECKS)
    guarding: set[Any] = set()
    for item in (*pull_requests, *checks):
        guarding.update(active if item.get("ruleset_id") is None else [item["ruleset_id"]])
    if any(active[i].get("current_user_can_bypass") != "never" for i in guarding):
        reasons.append(REASON_BOT_CAN_BYPASS)
    review_required = any((p.get("parameters") or {}).get("require_code_owner_review") is True for p in pull_requests)
    codeowners = _codeowners_text(owner_repo, branch, repo_path, runner)
    owned = codeowners is not None and _owns_sensitive_paths(codeowners[1], codeowners[0])
    if (pull_requests and not review_required) or not owned:
        reasons.append(REASON_NO_OWNER_APPROVAL)
    return {"repo": owner_repo, "ok": not reasons, "reasons": reasons}


def pr_state(repo_path: str, branch: str, *, runner: rp.Runner) -> dict[str, Any]:
    """The state of *branch*'s pull request: open, merged (with its merge commit), closed or none.

    When a branch has had several pull requests an open one outranks a merged one, which
    outranks a closed one; among equals the newest wins.
    """
    owner_repo = _forge_repo(repo_path, runner)
    owner = owner_repo.split("/", 1)[0]
    head = quote(f"{owner}:{branch}", safe="")
    pulls = _gh_api(
        f"repos/{owner_repo}/pulls?head={head}&state=all&sort=created&direction=desc&per_page=100",
        repo_path,
        runner,
    )
    if not isinstance(pulls, list) or not all(isinstance(p, dict) for p in pulls):
        raise ForgeReadError("gh-failed", "the pull request list was not a list of pull requests")

    def kind(pull: dict) -> str:
        if pull.get("state") == "open":
            return "open"
        return "merged" if pull.get("merged_at") else "closed"

    chosen = None
    for wanted in ("open", "merged", "closed"):
        chosen = next((p for p in pulls if kind(p) == wanted), None)
        if chosen:
            break
    if chosen is None:
        return {"repo": owner_repo, "branch": branch, "state": "none", "number": None, "merge_commit": None}
    state = kind(chosen)
    return {
        "repo": owner_repo,
        "branch": branch,
        "state": state,
        "number": chosen.get("number"),
        "merge_commit": chosen.get("merge_commit_sha") if state == "merged" else None,
    }
