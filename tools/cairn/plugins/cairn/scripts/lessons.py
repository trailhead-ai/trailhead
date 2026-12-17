#!/usr/bin/env python3
"""The lesson corpus a consolidation pass walks: its lore query, and the repos that hold test-value lessons.

Usage:
    lessons.py query --label <dispatch-lesson label> [--repo <owner>/<name>]
    lessons.py repos

query prints the "lore search" query for the lessons labelled craft/dispatch-lesson=<label>, so a
consolidation pass never builds one in prose. The label must match ^[a-z0-9-]+$ (else unsafe-label).
"test-value" lessons are walked one repo at a time: that label needs --repo (else repo-required), so a
merge across repos cannot be issued. The repo must pass checked_repo (else unsafe-repo) and is always
double-quoted in the query, never escaped. For test-value it is the query craft's "test_value.py lessons
load" runs for a repo, without its tier term, so the pass walks the lessons review loads.

repos walks every page of the test-value lessons across every configured vault, reads each lesson's
craft/repo label itself, and prints one "repo: <owner>/<name> <count>" line per distinct repo that passes
checked_repo, then "skipped: <n>" counting the lessons it could not attribute (an unsafe or missing label,
a vault that is not configured, an unreadable record). A label is teammate-writable, so a refused value is
counted and never echoed. A lore call that fails is refused as lore-failed, with no repo printed.

A refusal prints "lessons: <detail>" and "reason-code: <code>" on stderr and exits 2; nothing goes to
stdout. Success exits 0. Lore runs through an injectable runner, lore_runner by default.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys

LORE_TIMEOUT_SECONDS = 60
LESSON_VAULT_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
_REPO_RE = re.compile(r"\A[A-Za-z0-9._-]{1,100}/[A-Za-z0-9._-]{1,100}\Z")


class _Refusal(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class _Parser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs) -> None:
        kwargs.setdefault("allow_abbrev", False)
        super().__init__(*args, **kwargs)

    def error(self, message: str):
        raise _Refusal("usage", message)


def lore_runner(argv: list[str], stdin: str | None = None) -> subprocess.CompletedProcess:
    kwargs = {"stdin": subprocess.DEVNULL} if stdin is None else {"input": stdin}
    return subprocess.run(
        ["lore", *argv], capture_output=True, text=True, timeout=LORE_TIMEOUT_SECONDS, shell=False, **kwargs
    )


def checked_repo(value: str) -> str:
    """The one repo-shape check: "<owner>/<name>" of letters, digits, ".", "_" and "-".

    Every subcommand that takes a repo runs it before the value reaches a lore argv or query
    string, where the value is then always double-quoted and never escaped, so a value that
    fails it is refused (unsafe-repo) and never quoted in. The refusal never repeats the value.
    """
    owner, _, name = value.partition("/")
    if not _REPO_RE.match(value) or ".." in value or "." in (owner, name):
        raise _Refusal("unsafe-repo", "the repo is not a safe <owner>/<name>")
    return value


_LABEL_RE = re.compile(r"\A[a-z0-9-]+\Z")


def lesson_query(label: str, repo: str | None = None) -> str:
    """The lore query for the dispatch lessons labelled `label`, the corpus a consolidation pass walks.

    The label is shape-checked and the repo goes through checked_repo before either reaches the
    string, where the repo is always double-quoted and never escaped. test-value lessons are
    scoped to one repo, so that label without one is refused (repo-required).
    """
    if not _LABEL_RE.match(label):
        raise _Refusal("unsafe-label", "the label must match ^[a-z0-9-]+$")
    if label == "test-value" and repo is None:
        raise _Refusal("repo-required", "test-value lessons are walked one repo at a time: pass --repo <owner>/<name>")
    query = f"kind:lesson label.craft.dispatch-lesson:{label}"
    if repo is not None:
        query += f' label.craft.repo:"{checked_repo(repo)}"'
    return query


def cmd_query(args) -> int:
    print(lesson_query(args.label, args.repo))
    return 0


REPOS_PAGE_SIZE = 50
_HIT_ID_RE = re.compile(r"(?:\A|/)([a-z0-9-]+/[A-Za-z0-9._-]+)\Z")


def _lore_json(lore, argv: list[str]) -> dict:
    try:
        done = lore(argv, None)
        data = json.loads(done.stdout) if done.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, ValueError, RecursionError):
        data = None
    if not isinstance(data, dict):
        raise _Refusal("lore-failed", "lore did not answer")
    return data


def _vault_names_by_path(lore) -> dict[str, str]:
    try:
        done = lore(["vault", "ls"], None)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise _Refusal("lore-failed", "lore did not answer") from e
    if done.returncode != 0:
        raise _Refusal("lore-failed", "lore did not answer")
    names = {}
    for line in done.stdout.splitlines():
        cells = line.split("\t")
        if len(cells) >= 3 and LESSON_VAULT_RE.match(cells[0]):
            names[cells[2]] = cells[0]
    return names


def _lesson_repo_label(lore, hit, vaults: dict[str, str]) -> str | None:
    """The checked craft/repo label of one search hit, or None when it cannot be read or is unsafe."""
    if not isinstance(hit, dict):
        return None
    ident, vault = hit.get("id"), vaults.get(hit.get("vault"))
    m = _HIT_ID_RE.search(ident) if isinstance(ident, str) else None
    if m is None or vault is None:
        return None
    try:
        done = lore(["record", "show", m.group(1), "--vault", vault, "--json"], None)
        value = json.loads(done.stdout)["sidecar"]["labels"]["craft/repo"] if done.returncode == 0 else None
        return checked_repo(value) if isinstance(value, str) else None
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError, RecursionError, _Refusal):
        return None


def cmd_repos(args) -> int:
    """Print each repo holding test-value lessons with its lesson count, then how many lessons were skipped.

    The craft/repo label is teammate-writable, so the walk reads it here, checks it with
    checked_repo, and prints only values that pass; a refused value is counted, never echoed.
    """
    query = "kind:lesson label.craft.dispatch-lesson:test-value"
    vaults = _vault_names_by_path(args.lore)
    counts: dict[str, int] = {}
    skipped = seen = offset = 0
    while True:
        query_args = ["search", query, "--json", "--limit", str(REPOS_PAGE_SIZE), "--offset", str(offset)]
        page = _lore_json(args.lore, query_args)
        hits, total = page.get("hits"), page.get("total")
        if not isinstance(hits, list) or not isinstance(total, int) or isinstance(total, bool):
            raise _Refusal("lore-failed", "lore did not answer")
        for hit in hits:
            repo = _lesson_repo_label(args.lore, hit, vaults)
            if repo is None:
                skipped += 1
            else:
                counts[repo] = counts.get(repo, 0) + 1
        seen += len(hits)
        offset += REPOS_PAGE_SIZE
        if not hits or seen >= total:
            break
    for repo in sorted(counts):
        print(f"repo: {repo} {counts[repo]}")
    print(f"skipped: {skipped}")
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="lessons.py")
    sub = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)
    p = sub.add_parser("query")
    p.add_argument("--label", required=True)
    p.add_argument("--repo")
    p.set_defaults(fn=cmd_query)
    sub.add_parser("repos").set_defaults(fn=cmd_repos)
    return parser


def main(argv: list[str], lore=lore_runner) -> int:
    try:
        args = _build_parser().parse_args(argv)
        args.lore = lore
        return args.fn(args)
    except _Refusal as refusal:
        print(f"lessons: {refusal}", file=sys.stderr)
        print(f"reason-code: {refusal.code}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
