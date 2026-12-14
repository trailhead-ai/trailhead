#!/usr/bin/env python3
"""The change's tier: trivial, normal or sensitive, the one measure every craft gate reads to decide whether it runs.

A tier says how careful a change must be, by what a mistake would cost:

    trivial    no behaviour changes, or one obvious change that is cheap to undo
    normal     new or changed behaviour that is reversible and caught by tests
    sensitive  a mistake would lose data, leak something, cost money, or be hard to undo

Most of the call is mechanical. Each repository has a sensitive-surfaces list in the vault, the record
`area/sensitive-surfaces-<repo>`, whose body holds one fenced `json` block:

    {"surfaces": [{"surface": "<the surface in plain words>", "paths": ["<pattern>", ...]}, ...]}

The operator owns that list. A pattern covers a path when the path, or any directory above it, matches it as an
`fnmatch` pattern (`*` also crosses `/`), so `services/auth` covers everything under that directory and nothing
under `services/authorization`. An entry with no paths names a surface a path cannot show ("anything that emails
real users"); the classifier never matches it, and the stop advisor reads it from the record to raise the tier.

`classify` decides from three things, and the highest tier wins:

- a file the diff touches (either side of a rename) under a surface's pattern makes the change sensitive, and the
  reason names the surface and the paths;
- no record, or a record whose block is missing or malformed, makes every change sensitive: when what a mistake
  costs is unknown, it is treated as costly;
- the tier the work stated when it was captured (a `Tier: <tier> — <reason>` line in the task or spec body, outside
  its `## Decisions` section, which is set aside; two such headings are an error) is a
  floor, so a diff never lowers it. Stated trivial stays trivial only while the diff is one small change (at most
  TRIVIAL_LINES changed lines over at most TRIVIAL_FILES files; a pure rename counts no lines); past that it is
  normal. With nothing stated, a change that touches no surface is normal.

A run keeps its tier in `tier.json` in the run directory. `raise_to` only ever raises it, keeping the reason for
each raise; lowering a tier is done by changing the stated line with a reason, never by a later diff.

CLI (exit 0 with `key: value` lines; a named error exits 2 with `tier: <message>` on stderr):

    tier.py classify --repo DIR --base REF [--head REF] [--stated-file FILE] [--vault NAME]
        -> tier: <tier> / reason: <one line> / surfaces: <names, or none>
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import markdown_section  # noqa: E402
from covers_gate import DuplicateHeadingError  # noqa: E402

TIERS = ("trivial", "normal", "sensitive")
TIER_FILE = "tier.json"
SURFACES_PREFIX = "area/sensitive-surfaces-"
TRIVIAL_LINES, TRIVIAL_FILES = 30, 2
LORE_TIMEOUT_SECONDS = 60
STATED = re.compile(
    r"^[ \t]*(?:[-*][ \t]*)?\*{0,2}Tier(?:\*{0,2}:|:\*{0,2})[ \t]*\*{0,2}[ \t]*(trivial|normal|sensitive)\b\*{0,2}"
    r"[ \t]*(?:[—–:-][ \t]*)?(.*?)[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
JSON_FENCE = re.compile(r"^```json[ \t]*\n(.*?)^```[ \t]*$", re.MULTILINE | re.DOTALL | re.IGNORECASE)


class TierError(Exception):
    """A named failure the CLI prints as `tier: <message>` and exits 2 on."""


@dataclass(frozen=True)
class Surface:
    name: str
    paths: tuple[str, ...]


@dataclass(frozen=True)
class Change:
    paths: tuple[str, ...]
    lines: int


@dataclass(frozen=True)
class Verdict:
    tier: str
    reason: str
    surfaces: tuple[str, ...]


def rank(tier: str) -> int:
    return TIERS.index(tier)


def lore_runner(argv: list[str], stdin: str | None = None) -> subprocess.CompletedProcess:
    kwargs = {"stdin": subprocess.DEVNULL} if stdin is None else {"input": stdin}
    try:
        return subprocess.run(
            ["lore", *argv], capture_output=True, text=True, timeout=LORE_TIMEOUT_SECONDS, shell=False, **kwargs
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        return subprocess.CompletedProcess(argv, 127, "", str(e))


def parse_surfaces(body: str) -> list[Surface]:
    """The surfaces a list record's body holds; ValueError naming what is wrong when it holds no usable list."""
    blocks = JSON_FENCE.findall(body)
    if len(blocks) != 1:
        raise ValueError(f"the body holds {len(blocks)} fenced json blocks, not one")
    found = json.loads(blocks[0])
    items = found.get("surfaces") if isinstance(found, dict) else None
    if not isinstance(items, list):
        raise ValueError('the json block has no "surfaces" list')
    out = []
    for item in items:
        name = item.get("surface") if isinstance(item, dict) else None
        paths = item.get("paths", []) if isinstance(item, dict) else None
        if not isinstance(name, str) or not name.strip():
            raise ValueError("a surface has no name")
        if not isinstance(paths, list) or not all(isinstance(p, str) and p.strip() for p in paths):
            raise ValueError(f"the surface {name!r} has a paths entry that is not a pattern")
        out.append(Surface(name.strip(), tuple(p.strip().rstrip("/") for p in paths)))
    return out


def covers(pattern: str, path: str) -> bool:
    parts = path.split("/")
    return any(fnmatch.fnmatchcase("/".join(parts[:i]), pattern) for i in range(1, len(parts) + 1))


def stated(body: str) -> tuple[str, str] | None:
    """(tier, reason) of the first `Tier:` line in a record body outside its `## Decisions` section, or None.

    A Decisions entry is a record of a call, never a statement of the work's tier, so the section is set aside first.
    """
    try:
        text = markdown_section.excise_section(body or "", "## Decisions", "duplicate-decisions-heading")
    except DuplicateHeadingError as exc:
        raise TierError("the body has more than one `## Decisions` heading") from exc
    found = STATED.search(text)
    return (found.group(1).lower(), found.group(2).strip()) if found else None


def repo_name(repo: str) -> str:
    """The repository's name: the last segment of its origin URL without `.git`, else its top-level directory's name."""
    url = _git(repo, ["remote", "get-url", "origin"])
    if url.returncode == 0 and url.stdout.strip():
        last = re.split(r"[/:]", url.stdout.strip().rstrip("/"))[-1]
        return last.removesuffix(".git")
    top = _git(repo, ["rev-parse", "--show-toplevel"])
    return Path(top.stdout.strip() if top.returncode == 0 else repo).name


def changes(repo: str, base: str, head: str = "HEAD") -> list[Change]:
    """One Change per file the diff touches, with both sides of a rename; a binary file counts no lines."""
    done = _git(repo, ["-c", "core.quotePath=false", "diff", "--numstat", "-M", "-z", base, head])
    if done.returncode != 0:
        raise TierError(f"git diff {base} {head} failed: {done.stderr.strip()}")
    tokens = done.stdout.split("\0")
    out, i = [], 0
    while i < len(tokens) and tokens[i]:
        added, deleted, path = tokens[i].split("\t", 2)
        lines = sum(int(n) for n in (added, deleted) if n.isdigit())
        if path:
            out.append(Change((path,), lines))
            i += 1
        else:
            out.append(Change((tokens[i + 1], tokens[i + 2]), lines))
            i += 3
    return out


def read_surfaces(lore, repo: str, vault: str | None = None) -> tuple[list[Surface] | None, str]:
    """(the surfaces, "") from the repository's list record, or (None, why) when there is no usable list."""
    rid = SURFACES_PREFIX + repo
    argv = ["record", "show", "--json", *(["--vault", vault] if vault else []), rid]
    done = lore(argv)
    if done.returncode != 0:
        return None, f"{rid} could not be read"
    try:
        return parse_surfaces(json.loads(done.stdout)["body"]), ""
    except (ValueError, KeyError, TypeError) as e:
        return None, f"{rid} holds no usable list: {e}"


def classify(changed: list[Change], surfaces: list[Surface] | None, why_none: str, said=None) -> Verdict:
    """The tier of a change from the files it touches, the repository's surfaces (None when it has no usable list)
    and the tier the work stated, `said` as (tier, reason) or None."""
    hits: dict[str, list[str]] = {}
    for surface in surfaces or []:
        for change in changed:
            for path in change.paths:
                if any(covers(p, path) for p in surface.paths) and path not in hits.setdefault(surface.name, []):
                    hits[surface.name].append(path)
    hits = {name: paths for name, paths in hits.items() if paths}
    lines, files = sum(c.lines for c in changed), len(changed)
    size = f"{lines} lines over {files} files"
    floor, floor_why = said if said else (None, "")
    stated_note = f"stated at capture ({floor_why})" if floor_why else "stated at capture"
    if hits:
        touched = "; ".join(f"{name} ({', '.join(paths[:5])})" for name, paths in hits.items())
        return Verdict("sensitive", f"Sensitive: touches {touched}", tuple(hits))
    if surfaces is None:
        return Verdict("sensitive", f"Sensitive: {why_none}, so every change is treated as sensitive", ())
    if floor == "sensitive":
        return Verdict(
            "sensitive",
            f"Sensitive: {stated_note}; the diff touches no sensitive surface, so lowering it needs a stated reason",
            (),
        )
    if floor == "trivial" and lines <= TRIVIAL_LINES and files <= TRIVIAL_FILES:
        return Verdict("trivial", f"Trivial: {stated_note}; {size}, no sensitive surface", ())
    if floor == "trivial":
        return Verdict(
            "normal", f"Normal: stated trivial, but {size} is more than one small change; no sensitive surface", ()
        )
    shown = ", ".join(c.paths[-1] for c in changed[:3]) + (", ..." if files > 3 else "")
    return Verdict("normal", f"Normal: touches {shown or 'nothing'}, no sensitive surface", ())


def classify_diff(lore, repo: str, base: str, head: str = "HEAD", body: str = "", vault: str | None = None) -> Verdict:
    """The tier of `base..head` in `repo`, with the floor `body` states and the repository's list read through lore."""
    name = repo_name(repo)
    surfaces, why = read_surfaces(lore, name, vault)
    return classify(changes(repo, base, head), surfaces, why, stated(body))


def current(run_root) -> dict | None:
    try:
        found = json.loads((Path(run_root) / TIER_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) and found.get("tier") in TIERS else None


def raise_to(run_root, tier: str, reason: str) -> dict:
    """The run's tier after raising it to `tier` for `reason`; a tier no higher than the run's leaves it as it is."""
    if tier not in TIERS:
        raise TierError(f"unknown tier {tier!r}")
    held = current(run_root)
    if held is not None and rank(tier) <= rank(held["tier"]):
        return held
    state = {"tier": tier, "reason": reason, "raises": [*((held or {}).get("raises") or []), [tier, reason]]}
    path = Path(run_root) / TIER_FILE
    scratch = path.with_suffix(".tmp")
    scratch.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    scratch.replace(path)
    return state


def _git(repo: str, args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)


def main(argv: list[str] | None = None, stdin: str | None = None, lore=None) -> int:
    parser = argparse.ArgumentParser(prog="tier.py")
    sub = parser.add_subparsers(dest="command", required=True)
    cl = sub.add_parser("classify", help="the tier of a diff")
    cl.add_argument("--repo", required=True)
    cl.add_argument("--base", required=True)
    cl.add_argument("--head", default="HEAD")
    cl.add_argument("--stated-file", help="a task or spec body whose Tier: line is the floor")
    cl.add_argument("--vault", help="read the surfaces list from this vault only")
    args = parser.parse_args(argv)
    try:
        body = Path(args.stated_file).read_text(encoding="utf-8") if args.stated_file else ""
        verdict = classify_diff(lore or lore_runner, args.repo, args.base, args.head, body, args.vault)
    except (TierError, OSError) as e:
        print(f"tier: {e}", file=sys.stderr)
        return 2
    print(f"tier: {verdict.tier}")
    print(f"reason: {verdict.reason}")
    print(f"surfaces: {'; '.join(verdict.surfaces) or 'none'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
