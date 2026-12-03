"""merge-check: the hold conditions on a pull request, read from the forge as the merge identity.

check_pull_request is the callable the merge command and the CLI share. It returns the head commit the
reads were made against, the hold codes each with its evidence, and the text other people wrote on the
pull request: the operator's own labelled as theirs, everyone else's wrapped by vcs.untrusted. Text by the
merge identity is left out. Every forge read reads every page; a read that cannot be completed raises
ForgeReadError and never degrades to "no holds".
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from trailhead.ranger.forge_identity import MergeIdentity, MergeLogins
from trailhead.ranger.read_outcome import RECORD_NAME_PATTERN
from trailhead.vcs import github
from trailhead.vcs import runner as rp
from trailhead.vcs.untrusted import wrap_untrusted

AREA_NOT_IN_PLAN = "area-not-in-plan"
CI_OR_DEPLOY_CONFIG = "ci-or-deploy-config"
PERMISSION_SANDBOX_CREDENTIAL = "permission-sandbox-credential"
UNRESOLVED_REVIEW_FINDING = "unresolved-review-finding"
PARKED_QUESTION_CLOSED_UNANSWERED = "parked-question-closed-unanswered"
GREEN_ONLY_ON_RERUN = "green-only-on-rerun"
HOLD_CODES = (
    AREA_NOT_IN_PLAN,
    CI_OR_DEPLOY_CONFIG,
    PERMISSION_SANDBOX_CREDENTIAL,
    UNRESOLVED_REVIEW_FINDING,
    PARKED_QUESTION_CLOSED_UNANSWERED,
    GREEN_ONLY_ON_RERUN,
)

_CI_DEPLOY_PATTERNS = tuple(
    re.compile(p)
    for p in (
        r"^\.github/(workflows|actions)/",
        r"^\.(circleci|buildkite)/",
        r"(^|/)\.gitlab-ci\.ya?ml$",
        r"(^|/)jenkinsfile",
        r"(^|/)azure-pipelines",
        r"(^|/)dockerfile",
        r"(^|/)docker-compose[^/]*\.ya?ml$",
        r"(^|/)(deploy|deployment|helm|k8s|kubernetes|terraform)/",
        r"\.tf$",
        r"(^|/)(wrangler\.(toml|jsonc?)|fly\.toml|vercel\.json|netlify\.toml|procfile|serverless\.ya?ml)$",
    )
)
_PERMISSION_PATTERNS = tuple(
    re.compile(p)
    for p in (
        r"(^|/)\.claude/",
        r"(^|/)codeowners$",
        r"(^|/)\.env($|\.)",
        r"credential",
        r"secret",
        r"sandbox",
        r"permission",
        r"forge_identity",
        r"\.(pem|key|p12|pfx)$",
        r"(^|/)\.(npmrc|netrc|pypirc)$",
    )
)
_NOT_A_FAILURE = frozenset({"success", "neutral", "skipped"})
_ACTIONS_APP = "github-actions"
_RUN_BLOCK = Path(__file__).resolve().parents[2] / "tools/craft/plugins/craft/scripts/run_block.py"
_RUN_BLOCK_TIMEOUT_SECONDS = 30


class HoldCheckError(Exception):
    """The check could not be completed; the message says why and never holds a token."""


@dataclass(frozen=True)
class Plan:
    """What the slice's tasks say: their Files text, and each record body a run block may sit in."""

    files_lines: tuple[str, ...] = ()
    records: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Hold:
    code: str
    reason: str
    evidence: list[str]

    def as_json(self) -> dict:
        return {"code": self.code, "reason": self.reason, "evidence": self.evidence}


@dataclass(frozen=True)
class Text:
    author: str
    kind: str
    url: str
    text: str


@dataclass
class MergeCheck:
    head: str
    holds: list[Hold] = field(default_factory=list)
    operator_text: list[Text] = field(default_factory=list)
    untrusted: list[Text] = field(default_factory=list)

    def as_json(self) -> dict:
        def entry(t: Text) -> dict:
            return {"author": t.author, "kind": t.kind, "url": t.url, "text": t.text}

        return {
            "head": self.head,
            "holds": [h.as_json() for h in self.holds],
            "operator_text": [entry(t) for t in self.operator_text],
            "untrusted": [entry(t) for t in self.untrusted],
        }


_LORE_TIMEOUT_SECONDS = 60
_RECORD_NAME = re.compile(RECORD_NAME_PATTERN)
_GRAPH_CHILD = re.compile(r"^\s+([a-z0-9][a-z0-9-]*) \[")
_LABEL = re.compile(r"\*\*[^*]+:\*\*")


def _lore(argv: list[str], env: dict[str, str]) -> str:
    lore = shutil.which("lore", path=env.get("PATH", ""))
    if lore is None:
        raise HoldCheckError("lore is not on PATH; the slice's plan cannot be read")
    try:
        done = subprocess.run(
            [lore, *argv], capture_output=True, text=True, env=env, timeout=_LORE_TIMEOUT_SECONDS,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise HoldCheckError(f"lore {' '.join(argv[:2])} could not run: {exc}") from exc
    if done.returncode != 0:
        reason = (done.stderr.strip().splitlines() or ["no output"])[0]
        raise HoldCheckError(f"lore {' '.join(argv[:2])} failed: {reason}")
    return done.stdout


def files_lines(body: str) -> list[str]:
    """The text of each Files label in *body*: from the label to the next blank line or label."""
    lines, found, current = body.split("\n"), [], None
    for line in lines:
        if line.startswith("**Files:**"):
            current = [line[len("**Files:**") :]]
            found.append(current)
        elif current is not None and (not line.strip() or _LABEL.match(line)):
            current = None
        elif current is not None:
            current.append(line)
    return ["\n".join(parts) for parts in found]


def read_plan(task: str, vault: str | None, env: dict[str, str]) -> Plan:
    """The slice parent's Plan: every descendant task's Files text, and the bodies a run block may sit in."""
    parent = task.removeprefix("task/")
    if not _RECORD_NAME.fullmatch(parent):
        raise HoldCheckError(f"{task!r} is not a task record name")
    scope = ["--vault", vault] if vault else []
    graph = _lore(["task", "graph", parent, *scope], env).splitlines()
    children = [m.group(1) for line in graph[1:] if (m := _GRAPH_CHILD.match(line))]
    records, lines = [], []
    for name in [parent, *children]:
        shown = json.loads(_lore(["record", "show", f"task/{name}", "--json", *scope], env) or "null")
        if not isinstance(shown, dict) or not isinstance(shown.get("body"), str):
            raise HoldCheckError(f"task/{name} could not be read")
        records.append((f"task/{name}", shown["body"]))
        if name != parent:
            lines.extend(files_lines(shown["body"]))
    return Plan(files_lines=tuple(lines), records=tuple(records))


def _plan_paths(files_lines, repo_name: str) -> list[str]:
    """The repo-relative paths the Files lines name for repo_name (a Files path leads with the repository's name)."""
    paths: list[str] = []
    for line in files_lines:
        for token in re.split(r"[\s,;()`]+", line):
            token = token.split("::")[0].rstrip(".:")
            if "/" in token and token.split("/")[0] == repo_name:
                paths.append(token[len(repo_name) + 1 :])
    return paths


def _covered(path: str, plan_paths: list[str]) -> bool:
    """A path naming only the repository directory (empty once the repository is stripped) covers nothing."""
    return any(path == p.rstrip("/") or path.startswith(p.rstrip("/") + "/") for p in plan_paths)


def _fenced_path(path: str) -> str:
    """A changed file's name is whatever the pull request's author chose, so it reaches the hub fenced."""
    return wrap_untrusted(path, source="changed-path")


def _path_holds(changed: list[str], plan: Plan, repo: str) -> list[Hold]:
    holds: list[Hold] = []
    named = _plan_paths(plan.files_lines, repo.split("/")[1])
    outside = [p for p in changed if not _covered(p, named)]
    if outside:
        holds.append(Hold(
            AREA_NOT_IN_PLAN, f"{len(outside)} changed path(s) lie under no path the slice's tasks name in Files",
            [_fenced_path(p) for p in outside],
        ))
    for code, patterns, reason in (
        (CI_OR_DEPLOY_CONFIG, _CI_DEPLOY_PATTERNS, "the pull request changes CI or deploy configuration"),
        (
            PERMISSION_SANDBOX_CREDENTIAL,
            _PERMISSION_PATTERNS,
            "the pull request changes permission, sandbox or credential handling",
        ),
    ):
        hit = [p for p in changed if any(rx.search(p.lower()) for rx in patterns)]
        if hit:
            holds.append(Hold(code, reason, [_fenced_path(p) for p in hit]))
    return holds


def _author(item: dict) -> str:
    """The login of whoever wrote a comment or review; "ghost" when the forge names no one."""
    return ((item.get("user") or {}).get("login")) or "ghost"


def _review_holds(
    threads: list[dict], reviews: list[dict], run_logins: set[str], bot: str | None, pr_url: str
) -> list[Hold]:
    evidence: list[str] = []
    for thread in threads:
        resolver = thread["resolved_by"]
        resolved = thread["resolved"] and resolver is not None and resolver.lower() != (bot or "").lower()
        answered = (thread["last_author"] or "").lower() in run_logins
        if not resolved and not answered:
            evidence.append(thread["url"] or pr_url)
    standing: dict[str, dict] = {}
    for review in reviews:
        who = _author(review).lower()
        if review.get("state") in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
            standing[who] = review
    for who, review in standing.items():
        if review["state"] == "CHANGES_REQUESTED" and who not in run_logins:
            evidence.append(review.get("html_url") or pr_url)
    if not evidence:
        return []
    return [
        Hold(
            UNRESOLVED_REVIEW_FINDING,
            "a review finding is unresolved or a reviewer's changes are still requested",
            evidence,
        )
    ]


def _report_questions(report: str) -> tuple[int, str, list[tuple[int, int]]]:
    """(blocks, latest outcome, [(question, block)] unanswered) from run_block's report, skipping its data fences."""
    blocks, outcome, open_questions = 0, "none", []
    fence: str | None = None
    for line in report.splitlines():
        if fence is not None:
            if line == fence:
                fence = None
            continue
        opener = re.fullmatch(r"(`{3,})vault-data", line)
        if opener:
            fence = opener.group(1)
        elif line.startswith("blocks: "):
            blocks = int(line.split()[1])
        elif line.startswith("latest-outcome: "):
            outcome = line.split()[1]
        else:
            m = re.fullmatch(r"question: Q(\d+) block=(\d+) status=unanswered .*", line)
            if m:
                open_questions.append((int(m.group(1)), int(m.group(2))))
    return blocks, outcome, open_questions


def _parked_question_hold(plan: Plan) -> list[Hold]:
    evidence: list[str] = []
    for record_id, body in plan.records:
        try:
            done = subprocess.run(
                [sys.executable, str(_RUN_BLOCK)],
                input=body,
                capture_output=True,
                text=True,
                timeout=_RUN_BLOCK_TIMEOUT_SECONDS,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise HoldCheckError(f"the run block reader could not run on {record_id}: {exc}") from exc
        if done.returncode != 0:
            raise HoldCheckError(
                f"the run block reader refused {record_id}: {(done.stderr or done.stdout).strip()[:200]}"
            )
        blocks, outcome, unanswered = _report_questions(done.stdout)
        for n, block in unanswered:
            if block < blocks or outcome != "none":
                evidence.append(f"{record_id}: Q{n}")
    if not evidence:
        return []
    return [
        Hold(PARKED_QUESTION_CLOSED_UNANSWERED, "a parked question was left unanswered when its run ended", evidence)
    ]


def _rerun_hold(repo: str, head: str, check_runs: list[dict], runner: rp.Runner) -> list[Hold]:
    evidence: list[str] = []
    for run in github.head_workflow_runs(repo, head, runner):
        attempt = run.get("run_attempt")
        if run.get("conclusion") != "success" or not isinstance(attempt, int) or attempt < 2:
            continue
        for n in range(1, attempt):
            earlier = github.workflow_run_attempt(repo, run["id"], n, runner)
            if earlier.get("conclusion") not in _NOT_A_FAILURE:
                evidence.append(earlier.get("html_url") or run.get("html_url") or "")
                break
    by_check: dict[tuple[str, str], list[dict]] = {}
    for cr in check_runs:
        app = ((cr.get("app") or {}).get("slug")) or ""
        if app != _ACTIONS_APP:
            by_check.setdefault((app, cr.get("name") or ""), []).append(cr)
    for runs in by_check.values():
        runs.sort(key=lambda c: c.get("id") or 0)
        for i, later in enumerate(runs):
            if later.get("conclusion") != "success":
                continue
            failed = next((e for e in runs[:i] if e.get("conclusion") not in _NOT_A_FAILURE | {None}), None)
            if failed is not None:
                evidence.append(failed.get("html_url") or "")
                break
    if not evidence:
        return []
    return [Hold(GREEN_ONLY_ON_RERUN, "a check failed on the head commit and passed on a rerun", evidence)]


def _texts(raw: dict, check_runs: list[dict], identity: MergeIdentity | MergeLogins) -> tuple[list[Text], list[Text]]:
    entries: list[Text] = []
    for kind, items in (
        ("pr-comment", raw["comments"]),
        ("pr-review", raw["reviews"]),
        ("pr-review-comment", raw["review_comments"]),
    ):
        for item in items:
            body = item.get("body")
            if isinstance(body, str) and body.strip():
                entries.append(Text(_author(item), kind, item.get("html_url") or "", body))
    for cr in check_runs:
        output = cr.get("output") or {}
        summary = "\n".join(s for s in (output.get("title"), output.get("summary")) if isinstance(s, str) and s)
        if summary:
            entries.append(
                Text(
                    ((cr.get("app") or {}).get("slug")) or "unknown-app",
                    "check-output",
                    cr.get("html_url") or "",
                    summary,
                )
            )
    operator, untrusted = [], []
    for entry in entries:
        who = entry.author.lower()
        if entry.kind == "check-output":
            untrusted.append(Text(entry.author, entry.kind, entry.url, wrap_untrusted(entry.text, source=entry.kind)))
            continue
        if who == identity.login.lower():
            continue
        if who == identity.operator_login.lower():
            operator.append(entry)
        else:
            untrusted.append(Text(entry.author, entry.kind, entry.url, wrap_untrusted(entry.text, source=entry.kind)))
    return operator, untrusted


def check_pull_request(
    repo: str, pr: int, *, plan: Plan, identity: MergeIdentity | MergeLogins, bot_login: str | None, runner: rp.Runner
) -> MergeCheck:
    """The head commit, hold codes with evidence and other people's text for repo#pr.

    Raises ForgeReadError or HoldCheckError when any read cannot be completed.
    """
    head, changed = github.pull_request_head_and_files(repo, pr, runner)
    run_logins = {identity.login.lower()} | ({bot_login.lower()} if bot_login else set())
    raw = github.pull_request_texts(repo, pr, runner)
    check_runs = github.head_check_runs(repo, head, runner)
    holds = (
        _path_holds(changed, plan, repo)
        + _review_holds(
            github.pull_request_review_threads(repo, pr, runner),
            raw["reviews"],
            run_logins,
            bot_login,
            f"https://github.com/{repo}/pull/{pr}",
        )
        + _parked_question_hold(plan)
        + _rerun_hold(repo, head, check_runs, runner)
    )
    holds.sort(key=lambda h: HOLD_CODES.index(h.code))
    operator, untrusted = _texts(raw, check_runs, identity)
    return MergeCheck(head=head, holds=holds, operator_text=operator, untrusted=untrusted)
