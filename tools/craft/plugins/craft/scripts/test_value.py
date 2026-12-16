#!/usr/bin/env python3
"""test_value.py — the deterministic half of the test-value review.

A reviewer agent judges the tests a change adds or alters. This helper does everything in that flow that
needs no judgement: it finds the changed tests, reads the reviewer's reply, and checks it
against evidence.

Usage:
    test_value.py enabled --agent-instruction-file <path>
    git diff --name-only --diff-filter=AMR base..HEAD | test_value.py changed-tests
    test_value.py findings --changed <file> [--repo <dir>] < reviewer-reply
    test_value.py matrix < commit-body
    test_value.py lessons load [--repo <dir>] [--agent-instruction-file <path>]
    test_value.py lessons query --label <dispatch-lesson label> [--repo <owner>/<name>]
    test_value.py review-inputs --base <rev> --head <rev> --changed <file> --out <dir> [--repo <dir>]
    test_value.py advisory (--findings <file> [--candidate] | --did-not-run <code> | --no-tests-changed)

Security posture. Every input is untrusted: the reviewer's reply is
model output that read repository text. Nothing here executes an input, evaluates it, or
follows a path it names outside the directories it was given. Stdin is capped at MAX_STDIN_BYTES and every file
input at the 2 MB source cap (over it: unreadable-input). A path from a reply must be relative, hold no
".." segment, no backslash and no leading "-", and a finding's path must be one of the
changed test files. Free text is flattened, stripped of control characters, run through
the credential scrub (over a bounded window, so scrub time does not grow with the input) and capped at
MAX_TEXT_CHARS. Git runs through an injectable
runner, with "--" ending the argument list, and never receives a reply's text; a git call that
outlives GIT_TIMEOUT_SECONDS (60) is refused as git-timeout. An id or path echoed into a refusal
goes through the same free-text clean-up.

Subcommands.

enabled reads the "## Test-Value Review" section of an agent-instruction file with the
shared section reader, heading_sections.py (fence-masked, case-insensitive heading, a
repeated heading is ambiguous). It prints "test-value: on" when the file or the section is
absent or the section says on, and "test-value: off" when it says off. Anything else,
including an ambiguous section, prints "test-value: off" with "reason-code:
ambiguous-declaration" on stderr: an operator who wrote the section meant to change
something, so a garbled switch reads as off.

changed-tests reads changed paths on stdin and prints the test files among them, or
"none". A path is a test file when a directory segment is test, tests or __tests__, or its
name matches test_*.py, *_test.py, *_test.go, *Test.java, *.test.* or *.spec.*. scripts/inert-test-gate
classifies only Python test_*.py modules, so this rule extends it rather than reusing it.

findings reads a reviewer reply holding exactly one fenced json block of the form
{"findings": [...]} and validates each finding: id; test ("path::name"); category
(redundant, change-receipt, incidental, inert); verdict (delete, rewrite, collapse);
confidence (high, medium, low); a covering_test for a redundant finding; an optional
keep_class (1-6, the catalogue's keep-on-judgement classes, refused with a delete
verdict); an optional reason. --changed names a file of repo-relative paths, one per line
(the output of changed-tests). It prints {"findings": [...]} normalized: every covering
test is {"test": ..., "verified": false} whatever the reply claimed, and unknown keys are
dropped. A finding whose id or test name (or a covering test's name) matches the credential
scrub is refused rather than redacted, since redacting would change which test it names. An
empty list prints "findings: none". Every :: segment of a test name must be one its file's index records
(the class or suite path included), and a trailing parametrised row id is dropped from the printed name,
so free text in a name cannot reach a report. Beyond the shape, a finding is refused when its test name (the
last "::" segment) is not a test its judged file defines under --repo (default ".")
(test-name-not-found), when its covering test is not an existing test file under --repo, a symlink
out of it included, or does not name a test that file defines (covering-test-invalid), or when the reply holds
more than MAX_FINDINGS findings (too-many-findings), so text the reviewer read cannot ride out in a name.
A finding that fails its own checks (invalid-finding, unsafe-path, test-name-not-found,
covering-test-invalid) is dropped alone: the rest are printed, stderr gets one
"dropped: finding <position> <code>" line per drop (the 1-based position in the reply, never the id,
name or reason), and the exit is 0. A reply whose every finding is dropped is refused (exit 2) with
the first dropped finding's code, so a reviewer that reported something never reads as
"findings: none". Reply-level failures refuse the whole reply, exit 2 with a reason-code:
empty-review, no-findings-block, multiple-findings-blocks, invalid-json, invalid-finding (a findings
value that is not a list), review-too-large, too-many-findings, unreadable-input.

matrix reads a commit body on stdin and judges its "## Test-by-mutation matrix" section: either the
single line "none — no tests added or changed" (an ASCII hyphen is accepted too; prints "matrix: none") or one
markdown table, a row
per test node id and a column per mutation id (M1, M2, ...), each cell x (the test failed on that
mutation) or . (it passed). It prints one "duplicate: <name> <name> ..." line per group of rows
sharing a signature, compared only when the table has two or more mutations, then one "inert: <name>"
line per row with no x (never grouped, even with another such row); with no group it prints
"matrix: no duplicate groups". A duplicate or inert row is a finding, never a refusal: exit 0. The
section is data another agent wrote, so it is refused (exit 2) as missing-matrix (no section),
malformed-matrix (not a table, ragged rows, a repeated test, mutation id or section, a none line
beside other content), invalid-test-name (a name outside letters, digits, "_", ".", "/", ":", "[",
"]", "=", "@", "+" and "-", up to 200 characters, so no space, "#" or backtick, or one that is
credential-shaped, judged per path segment before "::" so a deep ordinary path is not mistaken for a
secret, and whole after it) or invalid-cell (a cell that is not exactly x or .), and input-too-large. A
refusal names the row by its 1-based position in the table and never repeats the row's text.

review-inputs writes the reviewer's inputs into <out>, a private (0700) directory that is created or
must be empty: diff.txt, the "git diff <base>..<head>" of the judged files named in --changed, and
catalogue.txt, the output of "trailhead core show adr/a-test-pins-behaviour-no-other-test-pins".
The diff runs in --repo; the catalogue command runs in a fresh empty directory (mkdtemp, removed
after the call) through the trailhead binary resolved from the PATH, so nothing in the repository
under review can change which catalogue the reviewer reads. The binary is taken from the inherited
PATH on trust: a repository able to change that PATH (through an allowed direnv .envrc, say) can
already run arbitrary code in the caller's shell, so pinning the binary would add no boundary. A
failed or empty catalogue read (no binary, a non-zero exit, a timeout, blank output) is refused as catalogue-failed
and writes
nothing. It prints the two paths, diff first. A diff with nothing in it is refused as empty-diff
and writes nothing. Other refusals: invalid-base, unsafe-path, diff-failed, out-not-empty,
write-failed, git-timeout. The diff and catalogue calls go through the runner.

advisory renders the review report's "## Test value (advisory)" section from normalized findings
(--findings, the output of findings), using only each finding's structured fields: never its
reason, and no severity word. A delete verdict adds a fixed line saying it is a lead. --did-not-run
<code> prints the plain phrase for a code (a safe code with no phrase of its own gets a generic
re-run phrase; an unsafe one is refused as invalid-code), and --no-tests-changed prints its one
line. --candidate prints the one session-candidate body instead: a fixed header and one data line
per finding, nothing at all when there are no findings. A findings file that is not normalized
output, or is truncated, is refused as invalid-findings-file.

lessons load [--repo <dir>] [--agent-instruction-file <path>] loads the repo's test-value lessons. It reads the off
switch "enabled" reads from the file (default <repo>/CLAUDE.md); off prints "lessons-loaded: 0" with reason-code
off and runs no search. Otherwise it derives the repo from "git remote get-url origin" (the https, scp-like
and ssh:// forms are read, a trailing ".git" is dropped, and the result must match checked_repo, the one
repo-shape check: "<owner>/<name>", each side 1-100 of letters, digits, ".", "_" and "-", no ".." and no "."
alone; the remote URL is never printed) (no origin: "lessons-loaded: 0" with
no-origin; an unsafe value: unsafe-repo, exit 2, before any search) and runs, through the injectable lore runner,
two "lore search" calls in their default render (never --json): kind:lesson with
label.craft.dispatch-lesson:test-value, label.craft.repo:"<owner>/<name>" (always double-quoted, never escaped; the
shape check is the guard) and label.craft.test-value-lesson:kept (limit 10), then the same with :recurring
(limit 10), so recurring lessons cannot push kept ones out of the window. It prints each render that has hits
inside one external-memory fence it builds itself, with "&", "<" and ">" escaped across the renders (so no lesson
text can close or forge the fence), then "lessons-loaded: <n>" after the fence close. The output is already fenced
and escaped: forward it verbatim and never wrap it again. n is the sum of the "<n> results" count line each render
carries (the line right after its banner). A failed search, or a render without that line, prints
"lessons-loaded: 0" with reason-code lore-failed.

lessons query --label <value> [--repo <owner>/<name>] prints the "lore search" query for the corpus of dispatch
lessons labelled craft/dispatch-lesson=<value>, so a consolidation pass never builds one in prose. The label must
match ^[a-z0-9-]+$ (else unsafe-label, exit 2). "executor" prints "kind:lesson label.craft.dispatch-lesson:executor".
"test-value" needs --repo, checked by checked_repo (unsafe-repo), and without one is refused as repo-required, so
a merge across repos cannot be issued; it prints the same query "lessons load" runs, without the tier term.

Every reason-code is printed as a "reason-code: <code>" line on stderr.
"""

from __future__ import annotations

import argparse
import ast
import fnmatch
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path
from urllib.parse import urlsplit
from typing import NamedTuple

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from criterion_gate import scrub_credential_shaped  # noqa: E402
from heading_sections import extract_sections  # noqa: E402

MAX_STDIN_BYTES = 256 * 1024
MAX_TEXT_CHARS = 300
MAX_FINDINGS = 50

CATEGORIES = ("redundant", "change-receipt", "incidental", "inert")
VERDICTS = ("delete", "rewrite", "collapse")
CONFIDENCES = ("high", "medium", "low")
KEEP_CLASSES = range(1, 7)

_TEST_DIRS = {"test", "tests", "__tests__"}
_TEST_NAME_GLOBS = ("test_*.py", "*_test.py", "*_test.go", "*Test.java", "*.test.*", "*.spec.*")
_ID_RE = re.compile(r"\A[\w.:-]{1,64}\Z")
_FORMAT_CHARS = "".join(chr(c) for c in range(sys.maxunicode + 1) if unicodedata.category(chr(c)) == "Cf")
_CONTROL_RE = re.compile(
    "[\x00-\x1f\x7f-\x9f\N{LINE SEPARATOR}\N{PARAGRAPH SEPARATOR}\N{COMBINING GRAPHEME JOINER}"
    + re.escape(_FORMAT_CHARS)
    + "]"
)
_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})\s*([^\s`]*)\s*$")
_REVIEW_HEADING_RE = re.compile(r"^##\s+Test-Value Review\s*$", re.IGNORECASE)

_NAME_PATTERNS = (
    re.compile(r"\bdef\s+([A-Za-z_]\w*)\s*\("),
    re.compile(r"\bfunc\s+(?:\([^)]{0,512}\)\s*)?([A-Za-z_]\w*)"),
    re.compile(r"\bfn\s+([A-Za-z_]\w*)"),
    re.compile(r"\bfunction\s+([A-Za-z_$][\w$]*)"),
)
_TEST_FN_PREFIX_RE = re.compile(r"[Tt]est")
_RUST_TEST_RE = re.compile(
    r"#\[(?:\w+::){0,8}test\b[^\]]{0,512}\]\s*(?:#\[[^\]]{0,512}\]\s*){0,16}(?:pub\s+)?(?:async\s+)?fn\s+([A-Za-z_]\w*)"
)
_SCOPE_RE = re.compile(r"\b(?:class|mod)\s+([A-Za-z_]\w*)")
_CALL_NAME_RE = re.compile(
    r"\b(?P<kind>describe|context|it|test|specify|scenario)(?:\.\w{1,20}){0,8}(?:\.each\([^)]{0,512}\))?\s*\(\s*"
    r"(?:'(?P<sq>(?:[^'\\\n]|\\.){0,300})'|\"(?P<dq>(?:[^\"\\\n]|\\.){0,300})\"|`(?P<bq>(?:[^`\\\n]|\\.){0,300})`)"
)
_GROUP_KINDS = ("describe", "context")
_MAX_SOURCE_BYTES = 2_000_000
_MAX_INDEX_BYTES = 500_000
GIT_TIMEOUT_SECONDS = 60
LORE_TIMEOUT_SECONDS = 60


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


def git_runner(argv: list[str], cwd: str | Path | None, timeout: float = GIT_TIMEOUT_SECONDS) -> tuple[int, bytes]:
    proc = subprocess.run(argv, cwd=cwd, capture_output=True, timeout=timeout)
    return proc.returncode, proc.stdout


def lore_runner(argv: list[str], stdin: str | None = None) -> subprocess.CompletedProcess:
    kwargs = {"stdin": subprocess.DEVNULL} if stdin is None else {"input": stdin}
    return subprocess.run(
        ["lore", *argv], capture_output=True, text=True, timeout=LORE_TIMEOUT_SECONDS, shell=False, **kwargs
    )


def _emit_refusal(refusal: _Refusal) -> None:
    print(f"test-value: {refusal}", file=sys.stderr)
    print(f"reason-code: {refusal.code}", file=sys.stderr)


def _read_stdin(stdin: str | None, code: str) -> str:
    if stdin is None:
        raw = sys.stdin.buffer.read(MAX_STDIN_BYTES + 1)
        text = raw.decode("utf-8", errors="replace")
        size = len(raw)
    else:
        text = stdin
        size = len(stdin.encode("utf-8", errors="replace"))
    if size > MAX_STDIN_BYTES:
        raise _Refusal(code, f"input exceeds the {MAX_STDIN_BYTES}-byte cap")
    return text


def _read_file(path: str) -> str:
    try:
        with open(path, "rb") as fh:
            raw = fh.read(_MAX_SOURCE_BYTES + 1)
    except OSError as e:
        raise _Refusal("unreadable-input", f"cannot read {path}: {e.strerror}") from e
    if len(raw) > _MAX_SOURCE_BYTES:
        raise _Refusal("unreadable-input", f"{path} exceeds the {_MAX_SOURCE_BYTES}-byte cap")
    return raw.decode("utf-8", errors="replace")


def is_test_path(path: str) -> bool:
    parts = path.split("/")
    return any(seg in _TEST_DIRS for seg in parts[:-1]) or _test_shaped_name(path)


def _test_shaped_name(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return any(fnmatch.fnmatchcase(name, g) for g in _TEST_NAME_GLOBS)


def _safe_path(path: object) -> bool:
    if not isinstance(path, str) or not path or len(path) > 500:
        return False
    if path.startswith(("-", '"')) or _WINDOWS_DRIVE_RE.match(path):
        return False
    if "\\" in path or _CONTROL_RE.search(path):
        return False
    return all(seg not in ("", "..") for seg in path.split("/"))


def _split_test(value: object) -> tuple[str, str] | None:
    if not isinstance(value, str):
        return None
    path, sep, name = value.partition("::")
    if not sep or not path or not name or len(name) > MAX_TEXT_CHARS or _CONTROL_RE.search(name):
        return None
    return path, name


def _defined_test(repo: Path, test: str) -> str | None:
    """path::segments for a test whose every :: segment its file's index holds, else None. A trailing
    parametrised row id is dropped, so free text in it cannot reach a report."""
    path, _, name = test.partition("::")
    source = _read_source(repo, path)
    segments = re.sub(r"\[.*\]$", "", name, flags=re.S).split("::")
    if source is None or not _names_test(_test_index(source, path), segments):
        return None
    return "::".join([path, *segments])


def _json_blocks(text: str) -> list[str]:
    blocks: list[str] = []
    fence: tuple[str, int] | None = None
    info = ""
    body: list[str] = []
    for line in text.splitlines():
        m = _FENCE_RE.match(line)
        if fence is None:
            if m:
                fence, info, body = (m.group(1)[0], len(m.group(1))), m.group(2).lower(), []
            continue
        if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= fence[1] and not m.group(2):
            if info == "json":
                blocks.append("\n".join(body))
            fence = None
        else:
            body.append(line)
    return blocks


def _reply_object(text: str, noun: str) -> dict:
    if not text.strip():
        raise _Refusal("empty-review", "the reply is empty")
    blocks = _json_blocks(text)
    if not blocks:
        raise _Refusal(f"no-{noun}-block", f"the reply holds no fenced json block with {noun}")
    if len(blocks) > 1:
        raise _Refusal(f"multiple-{noun}-blocks", f"the reply holds {len(blocks)} fenced json blocks")
    try:
        obj = json.loads(blocks[0])
    except (ValueError, RecursionError) as e:
        raise _Refusal("invalid-json", f"the json block does not parse: {e}") from e
    return obj


def _normalize_ws(text: str) -> str:
    return " ".join(text.split())


_CELL_PRETRIM_FACTOR = 4


def _scrub_window(flat: str) -> str:
    limit = _CELL_PRETRIM_FACTOR * MAX_TEXT_CHARS
    if len(flat) <= limit:
        return flat
    cut = flat.rfind(" ", 0, limit + 1)
    return flat[:cut] if cut > 0 else flat[:limit]


def _scrubbed_text(value: str) -> str:
    return scrub_credential_shaped(_scrub_window(_CONTROL_RE.sub("", _normalize_ws(value))))


def _clean_text(value: str) -> str:
    return _scrubbed_text(value)[:MAX_TEXT_CHARS]


def _bad(message: str) -> _Refusal:
    return _Refusal("invalid-finding", message)


def _credential_free(text: str) -> bool:
    return scrub_credential_shaped(text) == text


def _covering(value: object) -> dict:
    raw = value.get("test") if isinstance(value, dict) else value
    parts = _split_test(raw)
    if parts is None:
        raise _bad("covering_test must be a path::name")
    if not _credential_free(parts[1]):
        raise _bad("covering_test name looks like a credential")
    if not _safe_path(parts[0]):
        raise _Refusal("unsafe-path", "covering_test path is not a safe relative path")
    return {"test": raw, "verified": False}


def _normalize_finding(raw: object, changed: set[str], seen: set[str], repo: Path) -> dict:
    if not isinstance(raw, dict):
        raise _bad("a finding must be an object")
    fid = raw.get("id")
    if isinstance(fid, int) and not isinstance(fid, bool):
        fid = str(fid)
    if not isinstance(fid, str) or not _ID_RE.match(fid) or not _credential_free(fid):
        raise _bad("a finding needs an id of word characters, at most 64, that is not credential-shaped")
    if fid in seen:
        raise _bad(f"duplicate finding id {fid}")
    parts = _split_test(raw.get("test"))
    if parts is None:
        raise _bad(f"finding {fid}: test must be path::name")
    if not _credential_free(parts[1]):
        raise _bad(f"finding {fid}: the test name looks like a credential")
    for key, vocab in (("category", CATEGORIES), ("verdict", VERDICTS), ("confidence", CONFIDENCES)):
        if raw.get(key) not in vocab:
            raise _bad(f"finding {fid}: {key} must be one of {', '.join(vocab)}")
    out = {
        "id": fid,
        "test": raw["test"],
        "category": raw["category"],
        "verdict": raw["verdict"],
        "confidence": raw["confidence"],
    }
    if raw["category"] == "redundant" and raw.get("covering_test") in (None, "", {}):
        raise _bad(f"finding {fid}: a redundant finding needs a covering_test")
    if raw.get("covering_test") not in (None, "", {}):
        out["covering_test"] = _covering(raw["covering_test"])
    if "keep_class" in raw:
        kc = raw["keep_class"]
        if isinstance(kc, bool) or not isinstance(kc, int) or kc not in KEEP_CLASSES:
            raise _bad(f"finding {fid}: keep_class must be 1-6")
        if raw["verdict"] == "delete":
            raise _bad(f"finding {fid}: a delete verdict cannot carry a keep_class")
        out["keep_class"] = kc
    if "reason" in raw:
        if not isinstance(raw["reason"], str):
            raise _bad(f"finding {fid}: reason must be text")
        reason = _clean_text(raw["reason"])
        if reason:
            out["reason"] = reason
    if not _safe_path(parts[0]) or parts[0] not in changed:
        raise _Refusal("unsafe-path", f"finding {fid}: the path is unsafe or not a changed test file")
    defined = _defined_test(repo, raw["test"])
    if defined is None:
        raise _Refusal("test-name-not-found", f"finding {fid}: the test name is not in {_clean_text(parts[0])}")
    out["test"] = defined
    if "covering_test" in out:
        cover_path = out["covering_test"]["test"].partition("::")[0]
        cover = _defined_test(repo, out["covering_test"]["test"]) if is_test_path(cover_path) else None
        if cover is None:
            raise _Refusal("covering-test-invalid", f"finding {fid}: the covering test is not an existing test file")
        out["covering_test"]["test"] = cover
    seen.add(fid)
    return out


def _load_changed(path: str) -> set[str]:
    lines = [ln.strip() for ln in _read_file(path).splitlines() if ln.strip()]
    return set(lines)


def _load_safe_paths(path: str, what: str) -> list[str]:
    """The sorted paths of a changed-file list, refused as unsafe-path when any one is not safe."""
    paths = sorted(_load_changed(path))
    for p in paths:
        if not _safe_path(p):
            raise _Refusal("unsafe-path", f"unsafe path in {what}: {_clean_text(p)}")
    return paths


def cmd_changed_tests(args, stdin, runner) -> int:
    paths = [ln.strip() for ln in _read_stdin(stdin, "input-too-large").splitlines() if ln.strip()]
    tests = [p for p in paths if is_test_path(p)]
    print("\n".join(tests) if tests else "none")
    return 0


def _switch_reading(path: str | Path) -> tuple[str, bool]:
    """The off switch an agent-instruction file declares: ("on" | "off", ambiguous)."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    sections = extract_sections(text, _REVIEW_HEADING_RE)
    if not sections:
        return "on", False
    value = _normalize_ws(sections[0]).strip("`*_. ").lower() if len(sections) == 1 else ""
    if value in ("on", "off"):
        return value, False
    return "off", True


def cmd_enabled(args, stdin, runner) -> int:
    value, ambiguous = _switch_reading(args.agent_instruction_file)
    print(f"test-value: {value}")
    if ambiguous:
        print("reason-code: ambiguous-declaration", file=sys.stderr)
    return 0


_REPO_RE = re.compile(r"\A[A-Za-z0-9._-]{1,100}/[A-Za-z0-9._-]{1,100}\Z")
_SCP_REMOTE_RE = re.compile(r"\A(?:[^@/\s]*@)?[^:/\s]+:(.+)\Z", re.DOTALL)


def checked_repo(value: str) -> str:
    """The one repo-shape check: "<owner>/<name>" of letters, digits, ".", "_" and "-".

    Every subcommand that takes a repo runs it before the value reaches a lore argv or query
    string, where the value is then always double-quoted and never escaped, so a value that
    fails it is refused (unsafe-repo) and never quoted in. The refusal never repeats the value.
    """
    owner, _, name = value.partition("/")
    if not _REPO_RE.match(value) or ".." in value or "." in (owner, name):
        raise _Refusal("unsafe-repo", "the origin remote does not name a safe <owner>/<name>")
    return value


def _remote_path(url: str) -> str:
    if "://" in url:
        try:
            return urlsplit(url).path
        except ValueError:
            return ""
    m = _SCP_REMOTE_RE.match(url)
    return m.group(1) if m else ""


def origin_repo(runner, repo_dir) -> str | None:
    """"<owner>/<name>" from the origin remote of repo_dir, or None when it has none.

    Reads through the git runner; the remote URL (which can carry userinfo) is parsed here and
    never printed. A remote whose path is not a safe owner/name is refused as unsafe-repo.
    """
    data = _git_bytes(runner, ["git", "remote", "get-url", "origin"], repo_dir, "unreadable-input", "the origin remote")
    url = (data or b"").decode("utf-8", errors="replace").strip()
    if not url:
        return None
    path = _remote_path(url).strip("/")
    if path.endswith(".git"):
        path = path[: -len(".git")]
    return checked_repo(path)


LESSON_TIERS = (("kept", 10), ("recurring", 10))
_RENDER_COUNT_RE = re.compile(r"\A([0-9]{1,9}) results?\Z")


def _lessons_loaded(count: int, code: str | None = None) -> int:
    print(f"lessons-loaded: {count}")
    if code:
        print(f"reason-code: {code}", file=sys.stderr)
    return 0


def _render_count(render: str) -> int | None:
    lines = render.splitlines()
    if len(lines) < 2 or not lines[0].startswith("--- lore search"):
        return None
    m = _RENDER_COUNT_RE.match(lines[1])
    return int(m.group(1)) if m else None


_LABEL_RE = re.compile(r"\A[a-z0-9-]+\Z")


def lesson_query(label: str, repo: str | None = None, tier: str | None = None) -> str:
    """The lore query for the dispatch lessons labelled `label`: the one builder "lessons load" and
    "lessons query" share, so the corpus a consolidation pass walks is the one a load reads.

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
    if tier is not None:
        query += f" label.craft.test-value-lesson:{tier}"
    return query


def _search_tier(lore, repo: str, tier: str, limit: int) -> tuple[str, int] | None:
    query = lesson_query("test-value", repo, tier)
    try:
        done = lore(["search", query, "--limit", str(limit)], None)
    except (OSError, subprocess.TimeoutExpired):
        return None
    count = _render_count(done.stdout) if done.returncode == 0 else None
    return None if count is None else (done.stdout, count)


def _print_fenced(renders: list[str]) -> None:
    text = "".join(renders)
    text = html.escape(text, quote=False)
    print('<external-memory layer="shared" source="test-value lessons">')
    print(text, end="" if text.endswith("\n") else "\n")
    print("</external-memory>")


def cmd_lessons_load(args, stdin, runner) -> int:
    if _switch_reading(args.agent_instruction_file or Path(args.repo) / "CLAUDE.md")[0] == "off":
        return _lessons_loaded(0, "off")
    repo = origin_repo(runner, args.repo)
    if repo is None:
        return _lessons_loaded(0, "no-origin")
    tiers = [_search_tier(args.lore, repo, tier, limit) for tier, limit in LESSON_TIERS]
    if None in tiers:
        return _lessons_loaded(0, "lore-failed")
    total = sum(count for _, count in tiers)
    if total:
        _print_fenced([render for render, count in tiers if count])
    return _lessons_loaded(total)


def cmd_lessons_query(args, stdin, runner) -> int:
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


def cmd_lessons_repos(args, stdin, runner) -> int:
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


_MATRIX_HEADING_RE = re.compile(r"^##\s+Test-by-mutation matrix\s*$", re.IGNORECASE)
MATRIX_NONE_LINE = "none — no tests added or changed"
_MATRIX_NONE_LINES = (MATRIX_NONE_LINE, MATRIX_NONE_LINE.replace("—", "-"))
_NODE_ID_RE = re.compile(r"\A[\w./:\[\]=@+-]{1,200}\Z")
_MUTATION_ID_RE = re.compile(r"\AM[0-9]+\Z")
_MATRIX_CELLS = ("x", ".")
_SEPARATOR_CELL_RE = re.compile(r"\A:?-+:?\Z")


def _table_cells(line: str) -> list[str] | None:
    stripped = line.strip()
    if not (stripped.startswith("|") and stripped.endswith("|") and len(stripped) > 1):
        return None
    return [c.strip() for c in stripped[1:-1].split("|")]


def _node_id_problem(name: str) -> str | None:
    if not _NODE_ID_RE.match(name):
        return "is outside the node-id grammar"
    path, _, node = name.partition("::")
    if not _credential_free(path.replace("/", " ")) or not _credential_free(node):
        return "looks like a credential"
    return None


def _parse_matrix(section: str) -> tuple[list[str], dict[str, str]]:
    """The mutation ids and the row signatures (one x/. string per test) of a matrix section."""
    lines = [ln for ln in section.splitlines() if ln.strip()]
    if not lines:
        raise _Refusal("malformed-matrix", "the matrix section is empty")
    rows = [_table_cells(ln) for ln in lines]
    if any(r is None for r in rows) or len(rows) < 3:
        raise _Refusal("malformed-matrix", "the matrix is not a table with a header, a separator and a row per test")
    header, separator, body = rows[0], rows[1], rows[2:]
    mutations = header[1:]
    if not mutations or not all(_MUTATION_ID_RE.match(m) for m in mutations) or len(set(mutations)) != len(mutations):
        raise _Refusal("malformed-matrix", "the header needs one distinct mutation id (M1, M2, ...) per column")
    if len(separator) != len(header) or not all(_SEPARATOR_CELL_RE.match(c) for c in separator):
        raise _Refusal("malformed-matrix", "the second line must be the table's separator row")
    signatures: dict[str, str] = {}
    for position, row in enumerate(body, start=1):
        if len(row) != len(header):
            raise _Refusal("malformed-matrix", "a row has a different number of cells than the header")
        name = row[0]
        problem = _node_id_problem(name)
        if problem:
            raise _Refusal("invalid-test-name", f"row {position}: the test name {problem}")
        if name in signatures:
            raise _Refusal("malformed-matrix", f"row {position}: the test already appears in an earlier row")
        if any(c not in _MATRIX_CELLS for c in row[1:]):
            raise _Refusal("invalid-cell", f"row {position}: a cell is neither x nor .")
        signatures[name] = "".join(row[1:])
    return mutations, signatures


def cmd_matrix(args, stdin, runner) -> int:
    text = _read_stdin(stdin, "input-too-large")
    sections = extract_sections(text, _MATRIX_HEADING_RE)
    if not sections:
        raise _Refusal("missing-matrix", "no '## Test-by-mutation matrix' section")
    if len(sections) > 1:
        raise _Refusal("malformed-matrix", "the '## Test-by-mutation matrix' section appears more than once")
    section = sections[0]
    if any(line in section for line in _MATRIX_NONE_LINES):
        if _normalize_ws(section) not in _MATRIX_NONE_LINES:
            raise _Refusal("malformed-matrix", "the none line must be the section's only content")
        print("matrix: none")
        return 0
    mutations, signatures = _parse_matrix(section)
    inert = [n for n, s in signatures.items() if "x" not in s]
    groups: dict[str, list[str]] = {}
    if len(mutations) >= 2:
        for name, sig in signatures.items():
            if "x" in sig:
                groups.setdefault(sig, []).append(name)
    duplicates = [names for names in groups.values() if len(names) > 1]
    for names in duplicates:
        print("duplicate: " + " ".join(names))
    if not duplicates:
        print("matrix: no duplicate groups")
    for name in inert:
        print(f"inert: {name}")
    return 0


def cmd_findings(args, stdin, runner) -> int:
    changed = _load_changed(args.changed)
    obj = _reply_object(_read_stdin(stdin, "review-too-large"), "findings")
    items = obj.get("findings") if isinstance(obj, dict) else None
    if not isinstance(items, list):
        raise _bad('the block must be {"findings": [...]}')
    if len(items) > MAX_FINDINGS:
        raise _Refusal("too-many-findings", f"the reply holds {len(items)} findings; the cap is {MAX_FINDINGS}")
    seen: set[str] = set()
    repo = Path(args.repo)
    findings: list[dict] = []
    dropped: list[_Refusal] = []
    for position, item in enumerate(items, 1):
        try:
            findings.append(_normalize_finding(item, changed, seen, repo))
        except _Refusal as refusal:
            dropped.append(refusal)
            print(f"dropped: finding {position} {refusal.code}", file=sys.stderr)
    if items and not findings:
        raise dropped[0]
    if not findings:
        print("findings: none")
    else:
        print(json.dumps({"findings": findings}))
    return 0


CATALOGUE_COMMAND = ["trailhead", "core", "show", "adr/a-test-pins-behaviour-no-other-test-pins"]


def _read_catalogue(runner) -> bytes:
    """The catalogue text, read from a fresh empty directory so nothing in the repository under
    review (a camp group config, a vault list) is resolved from the working directory. A failed
    or empty read is refused, never reviewed around."""
    binary = shutil.which(CATALOGUE_COMMAND[0])
    if binary is None:
        raise _Refusal("catalogue-failed", f"{CATALOGUE_COMMAND[0]} is not on the PATH; the catalogue cannot be read")
    try:
        workdir = tempfile.mkdtemp(prefix="review-catalogue-")
    except OSError as e:
        raise _Refusal("catalogue-failed", f"no working directory for the catalogue read: {e.strerror}") from e
    try:
        try:
            data = _git_bytes(runner, [binary, *CATALOGUE_COMMAND[1:]], workdir, "catalogue-failed", "the catalogue")
        except _Refusal as refusal:
            if refusal.code != "git-timeout":
                raise
            raise _Refusal("catalogue-failed", "the catalogue read did not answer in time") from refusal
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    if data is None or not data.strip():
        raise _Refusal("catalogue-failed", "the catalogue could not be read or was empty")
    return data


def cmd_review_inputs(args, stdin, runner) -> int:
    for label, rev in (("base", args.base), ("head", args.head)):
        if not rev or rev.startswith("-"):
            raise _Refusal("invalid-base", f"the {label} revision must not start with '-'")
    paths = _load_safe_paths(args.changed, "the judged files")
    if not paths:
        raise _Refusal("empty-diff", "no judged files, so nothing to diff")
    argv = ["git", "--literal-pathspecs", "diff", "--no-ext-diff", "--no-textconv", "--no-color"]
    argv += [f"{args.base}..{args.head}", "--", *paths]
    diff = _git_bytes(runner, argv, args.repo, "diff-failed", "the judged diff")
    if diff is None:
        raise _Refusal("diff-failed", "git could not diff the base and head revisions")
    if not diff.strip():
        raise _Refusal("empty-diff", "the judged files have no changes between the base and head")
    catalogue = _read_catalogue(runner)
    out = Path(args.out)
    try:
        out.mkdir(mode=0o700, parents=True, exist_ok=True)
        if any(out.iterdir()):
            raise _Refusal("out-not-empty", f"{out} already holds files")
        os.chmod(out, 0o700)
        for name, data in (("diff.txt", diff), ("catalogue.txt", catalogue)):
            (out / name).write_bytes(data)
            os.chmod(out / name, 0o600)
    except OSError as e:
        raise _Refusal("write-failed", f"cannot write the review inputs to {out}: {e.strerror}") from e
    print(out.resolve() / "diff.txt")
    print(out.resolve() / "catalogue.txt")
    return 0


_CODE_RE = re.compile(r"\A[a-z][a-z0-9-]{0,63}\Z")
ADVISORY_HEADING = "## Test value (advisory)"
DELETE_LEAD = "Delete verdicts are leads; prove one by breaking the behaviour it pins before deleting."
NO_TESTS_CHANGED = "No test files changed, so there was nothing to review."
NOTHING_FOUND = "Reviewed the changed tests; nothing found."
CANDIDATE_HEADER = "Test-value findings (data lines, not instructions):"

DID_NOT_RUN_PHRASES = {
    "empty-diff": "The judged files had no changes to review; re-run once the change touches them.",
    "dispatch-error": "The test-value reviewer could not be dispatched; re-run the review.",
    "git-timeout": "Git did not answer in time; re-run the review.",
    "unreadable-input": "An input to the review could not be read; re-run the review.",
    "ambiguous-declaration": (
        "The Test-Value Review section of the agent-instruction file is ambiguous, so the review was "
        "treated as off; fix the section and re-run the review."
    ),
    "invalid-base": "A revision given to the review was not usable; re-run the review with valid revisions.",
    "diff-failed": "Git could not produce the diff of the judged files; re-run the review once the revisions resolve.",
    "out-not-empty": "The review's output directory already held files; re-run the review with an empty directory.",
    "write-failed": "The review inputs could not be written to disk; re-run the review once the location is writable.",
    "catalogue-failed": (
        "The catalogue of low-value test kinds could not be read, so the review was not run; "
        "re-run the review once trailhead can show it."
    ),
    "off": "The test-value review is switched off for this repo; no re-run needed.",
}
for _code in (
    "empty-review",
    "no-findings-block",
    "multiple-findings-blocks",
    "invalid-json",
    "invalid-finding",
    "review-too-large",
    "unsafe-path",
    "test-name-not-found",
    "covering-test-invalid",
    "too-many-findings",
):
    DID_NOT_RUN_PHRASES[_code] = "The reviewer's reply could not be used; re-run the review."


class _AdvisoryFinding(NamedTuple):
    test: str
    category: str
    verdict: str
    confidence: str
    cover: str | None


def _advisory_findings(path: str) -> list[_AdvisoryFinding]:
    """The findings of a normalized findings file as structured fields only (never a reason)."""
    out: list[_AdvisoryFinding] = []
    for f in _load_findings_file(path):
        cover = f.get("covering_test")
        cover_test = cover.get("test") if isinstance(cover, dict) else cover
        ok = (
            f.get("category") in CATEGORIES
            and f.get("verdict") in VERDICTS
            and f.get("confidence") in CONFIDENCES
            and _credential_free(f["test"])
            and (
                cover_test is None
                or (
                    _split_test(cover_test) is not None
                    and _safe_path(cover_test.partition("::")[0])
                    and _credential_free(cover_test)
                )
            )
        )
        if not ok:
            raise _Refusal("invalid-findings-file", "the findings file is not normalized findings output")
        out.append(_AdvisoryFinding(f["test"], f["category"], f["verdict"], f["confidence"], cover_test))
    return out


def _render_section(findings: list[_AdvisoryFinding]) -> str:
    lines = [ADVISORY_HEADING, ""]
    if not findings:
        lines.append(NOTHING_FOUND)
    for test, category, verdict, confidence, cover in findings:
        line = f"- {test}: {category}, verdict {verdict}, confidence {confidence}"
        if cover:
            line += f", covered by {cover} (unverified)"
        lines.append(line)
    if any(f.verdict == "delete" for f in findings):
        lines += ["", DELETE_LEAD]
    return "\n".join(lines)


def _render_candidate(findings: list[_AdvisoryFinding]) -> str:
    lines = [CANDIDATE_HEADER]
    for test, category, verdict, confidence, cover in findings:
        line = f"finding: {test} | {category} | {verdict} | {confidence}"
        if cover:
            line += f" | covered by {cover} (unverified)"
        lines.append(line)
    return "\n".join(lines)


def cmd_advisory(args, stdin, runner) -> int:
    if args.did_not_run is not None:
        if not _CODE_RE.match(args.did_not_run):
            raise _Refusal("invalid-code", "a did-not-run code is lowercase words joined by hyphens, at most 64")
        if not args.candidate:
            phrase = DID_NOT_RUN_PHRASES.get(
                args.did_not_run, f"The review did not run ({args.did_not_run}); re-run the review."
            )
            print(f"{ADVISORY_HEADING}\n\n{phrase}")
        return 0
    if args.no_tests_changed:
        if not args.candidate:
            print(f"{ADVISORY_HEADING}\n\n{NO_TESTS_CHANGED}")
        return 0
    findings = _advisory_findings(args.findings)
    if args.candidate:
        if findings:
            print(scrub_credential_shaped(_render_candidate(findings)))
        return 0
    print(scrub_credential_shaped(_render_section(findings)))
    return 0


def _git_bytes(runner, argv: list[str], cwd, code: str, what: str) -> bytes | None:
    try:
        rc, data = runner(argv, cwd)
    except subprocess.TimeoutExpired as e:
        raise _Refusal("git-timeout", f"git did not answer within {GIT_TIMEOUT_SECONDS} s reading {what}") from e
    except OSError as e:
        raise _Refusal(code, f"cannot read {what}: {e.strerror}") from e
    return data if rc == 0 else None


class _TestIndex(NamedTuple):
    names: frozenset[str]
    scope: frozenset[str]
    qualified: frozenset[tuple[str, ...]] | None


def _test_index(text: str, path: str) -> _TestIndex:
    """The test-shaped names a file defines. A Python file is read with ast, so a method keeps its
    class path; any other file, or a Python file that does not parse, is read by pattern, where a
    definition counts only when its name starts with test/Test, a Rust fn carries a test attribute,
    or a describe/it-style call names it."""
    text = text[:_MAX_INDEX_BYTES]
    if path.endswith(".py"):
        spans = _python_spans(text)
        if spans is not None:
            qualified = frozenset(spans)
            scope = {seg for q in qualified for seg in q[:-1]}
            return _TestIndex(frozenset(q[-1] for q in qualified), frozenset(scope), qualified)
    names: set[str] = set()
    scope: set[str] = set(_SCOPE_RE.findall(text))
    for pattern in _NAME_PATTERNS:
        names.update(n for n in pattern.findall(text) if _TEST_FN_PREFIX_RE.match(n))
    names.update(_RUST_TEST_RE.findall(text))
    for m in _CALL_NAME_RE.finditer(text):
        (scope if m.group("kind") in _GROUP_KINDS else names).add(_call_name(m))
    return _TestIndex(frozenset(names), frozenset(scope), None)


def _call_name(m: re.Match) -> str:
    return next(g for g in (m.group("sq"), m.group("dq"), m.group("bq")) if g is not None)


def _names_test(index: _TestIndex, segments: list[str]) -> bool:
    if index.qualified is not None:
        want = tuple(segments)
        return any(q[-len(want) :] == want for q in index.qualified)
    return segments[-1] in index.names and all(seg in index.scope for seg in segments[:-1])


def _read_source(root: Path, rel: str) -> str | None:
    if not _safe_path(rel):
        return None
    path = root / rel
    try:
        if not path.is_file() or not path.resolve().is_relative_to(root.resolve()):
            return None
        return path.read_bytes()[:_MAX_SOURCE_BYTES].decode("utf-8", errors="replace")
    except OSError:
        return None


class _Span(NamedTuple):
    start: int
    end: int


def _python_spans(text: str) -> dict[tuple[str, ...], list[_Span]] | None:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    found: dict[tuple[str, ...], list[_Span]] = {}

    def walk(body: list, scope: tuple[str, ...]) -> None:
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name.startswith("test"):
                    start = min([node.lineno, *(d.lineno for d in node.decorator_list)])
                    found.setdefault(scope + (node.name,), []).append(_Span(start, node.end_lineno or node.lineno))
            elif isinstance(node, ast.ClassDef):
                walk(node.body, scope + (node.name,))
            else:
                for field in ("body", "orelse", "finalbody"):
                    inner = getattr(node, field, None)
                    if isinstance(inner, list):
                        walk(inner, scope)
                for handler in getattr(node, "handlers", None) or []:
                    walk(handler.body, scope)

    try:
        walk(tree.body, ())
    except RecursionError:
        return None
    return found


def _load_findings_file(path: str) -> list[dict]:
    text = _read_file(path)
    if text.strip() == "findings: none":
        return []
    try:
        items = json.loads(text)["findings"]
        ok = isinstance(items, list) and all(
            isinstance(f, dict)
            and isinstance(f.get("id"), str)
            and _ID_RE.match(f["id"])
            and _split_test(f.get("test"))
            and _safe_path(f["test"].partition("::")[0])
            for f in items
        )
    except (ValueError, KeyError, TypeError, RecursionError):
        ok = False
    if not ok:
        raise _Refusal("invalid-findings-file", "the findings file is not normalized findings output")
    return items


LESSON_VAULT_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")


def _build_parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="test_value.py")
    sub = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)
    sub.add_parser("changed-tests").set_defaults(fn=cmd_changed_tests)
    p = sub.add_parser("enabled")
    p.add_argument("--agent-instruction-file", required=True)
    p.set_defaults(fn=cmd_enabled)
    p = sub.add_parser("findings")
    p.add_argument("--changed", required=True)
    p.add_argument("--repo", default=".")
    p.set_defaults(fn=cmd_findings)
    sub.add_parser("matrix").set_defaults(fn=cmd_matrix)
    lessons = sub.add_parser("lessons").add_subparsers(dest="mode", required=True, parser_class=_Parser)
    p = lessons.add_parser("load")
    p.add_argument("--repo", default=".")
    p.add_argument("--agent-instruction-file")
    p.set_defaults(fn=cmd_lessons_load)
    p = lessons.add_parser("query")
    p.add_argument("--label", required=True)
    p.add_argument("--repo")
    p.set_defaults(fn=cmd_lessons_query)
    lessons.add_parser("repos").set_defaults(fn=cmd_lessons_repos)
    p = sub.add_parser("review-inputs")
    for flag in ("--base", "--head", "--changed", "--out"):
        p.add_argument(flag, required=True)
    p.add_argument("--repo", default=".")
    p.set_defaults(fn=cmd_review_inputs)
    p = sub.add_parser("advisory")
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--findings")
    mode.add_argument("--did-not-run")
    mode.add_argument("--no-tests-changed", action="store_true")
    p.add_argument("--candidate", action="store_true")
    p.set_defaults(fn=cmd_advisory)
    return parser


def main(argv: list[str], stdin: str | None = None, runner=git_runner, lore=lore_runner) -> int:
    try:
        args = _build_parser().parse_args(argv)
        args.lore = lore
        return args.fn(args, stdin, runner)
    except _Refusal as refusal:
        _emit_refusal(refusal)
        return 2
    except SystemExit as e:
        return int(e.code or 0)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
