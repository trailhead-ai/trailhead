#!/usr/bin/env python3
"""test_value.py — the deterministic half of the execute loop's test-value review.

The loop asks a reviewer agent to judge the tests a change adds or alters, then makes one
executor dispatch to resolve each finding. This helper does everything in that flow that
needs no judgement: it finds the changed tests, reads the reviewer's reply, snapshots the
base versions of the judged files, and checks the resolution reply against evidence.

Usage:
    test_value.py enabled --agent-instruction-file <path>
    git diff --name-only --diff-filter=AMR base..HEAD | test_value.py changed-tests
    test_value.py findings --changed <file> < reviewer-reply
    git diff -M --name-status base..HEAD > renames.txt
    test_value.py snapshot --base <rev> --renames renames.txt --out <dir> [--repo <dir>]
    test_value.py resolutions --findings <file> --base-snapshot <dir> \
        --transcripts <file> --repo <dir> --pre-resolution <sha> < resolution-reply

Security posture. Every input is untrusted: the reviewer's and the executor's replies are
model output that read repository text, and the commit bodies are free text. Nothing here
executes an input, evaluates it, or follows a path it names outside the directories it was
given. Stdin is capped at MAX_STDIN_BYTES. A path from a reply must be relative, hold no
".." segment, no backslash and no leading "-", and a finding's path must be one of the
changed test files. Free text is flattened, stripped of control characters, run through
the credential scrub and capped at MAX_TEXT_CHARS. Git runs through an injectable
runner, with "--" ending the argument list, and never receives a reply's text.

Subcommands.

enabled reads the "## Test-Value Review" section of an agent-instruction file with the
section reader the maturity declaration uses (fence-masked, case-insensitive heading, a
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
empty list prints "findings: none". Refusals exit 2 with a reason-code:
empty-review, no-findings-block, multiple-findings-blocks, invalid-json, invalid-finding,
review-too-large, unsafe-path, unreadable-input.

snapshot reads git diff -M --name-status output and writes the base version of every test
file the change touched under <out>/<HEAD-side path>: modified files, deleted files (under
their own path) and renamed or copied files (under the new path, from the old path's base),
whether the old or the new path is the test file. A file new in the change writes nothing.
It is all or nothing: the files are written to a staging directory beside <out> and renamed
onto <out> only when every one was read, so a failure leaves no <out> and no staging
directory behind and exits 2, and an <out> that already holds files is refused rather than
merged into. Failures: invalid-base, unsafe-path, base-read-failed, snapshot-write-failed.

resolutions reads the executor's resolution reply, one fenced json block:

    {"resolutions": [{"id": "f1",
                      "resolution": "collapsed" | "rewritten" | "deleted-with-proof" | "kept",
                      "reason": "...", "mutation": "...", "caught_by": "path::name"}]}

and checks every finding of --findings has exactly one resolution. --pre-resolution is the
commit the resolution started from (7 to 40 lowercase hex digits, validated before use).

A kept resolution needs a non-empty one-line reason, and the finding's test must still be defined
at HEAD under --repo (kept-test-missing). A deleted-with-proof resolution is
accepted only when all of these hold:
  - the finding has no keep_class, and mutation and caught_by are present;
  - the mutation text equals one whole entry of a "## Mutation transcript" section of
    --transcripts (the change's commit bodies), compared whitespace-normalised with any
    leading list marker stripped, and that entry names both caught_by's test and the
    deleted test (the bare last segment of each is enough, matched as a whole word), so the
    evidence says which test caught which deletion. An entry is a list item with its wrapped
    continuation lines, or a sub-heading (### or deeper) joined with its body up to the next
    heading. The section ends only at the next heading of level 2 or higher. A plain prose
    line is not an entry, and neither is a fragment of one;
  - caught_by is not itself deleted, and is a test defined under --repo: its full class or
    suite path matches and only a test-shaped definition counts (a Python def named test*, a
    Go func named Test*, a Rust fn with a test attribute, a describe/it call), so a helper or a
    method under a class that is not there does not;
  - the deleted test is new: its name appears in no file of --base-snapshot (a name in any
    snapshot file is a base test, wherever it now lives), every snapshot file can be read
    and none whose filename is test-shaped (the filename globs above, not the directory rule) yields
    zero test names (else a moved test cannot be ruled out; a conftest.py, an __init__.py or a
    fixture file is not test-shaped), and no snapshot file
    lost a name at --repo (a lost name means a possible rename, so every new name in the
    change's test files is treated as one).

Because a collapsed or rewritten resolution is not otherwise judged, the resolution commits
are checked as a whole through the runner, "git diff --name-only -z --no-renames
<pre>..HEAD -- " and "git show <rev>:<path> --" in --repo. A changed path that is neither the file
of some finding nor the file of a caught_by any resolution names is refused as outside-findings
(an edit may reach the covering test's file). For every test file the diff touched, and every
snapshot file, a test name that exists at the pre-resolution commit but not at HEAD is refused as
base-test-lost, whether it is a base test or one the change added: no test vanishes except through
its own finding's resolution. The exceptions are a name whose finding is collapsed or rewritten, or
deleted-with-proof with the proof accepted; a kept finding's test, and any other name, is never
excused.

It prints "accepted: <id>" and "refused: <id> <code>" lines and exits 1 when anything is
refused, with one "reason-code:" line per refusal. The ids of base-test-lost are those of the
findings whose file lost a name that no resolution excuses; outside-findings, and a base-test-lost for a file no
finding names, print the id "*". Codes: missing-resolution, unknown-finding,
kept-without-reason, deletion-without-proof, deletion-of-a-base-test, cover-also-deleted,
mutation-not-in-transcript, cover-missing, possible-rename, unreadable-test-names,
keep-class, kept-test-missing, base-test-lost, outside-findings. A reply or input that cannot be read at all
exits 2: empty-review, no-resolutions-block, multiple-resolutions-blocks, invalid-json
(including a block nested too deeply to parse), invalid-resolution, review-too-large,
invalid-findings-file, invalid-pre-resolution, pre-resolution-read-failed, unreadable-input.

Every reason-code is printed as a "reason-code: <code>" line on stderr.
"""

from __future__ import annotations

import argparse
import ast
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import NamedTuple

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from criterion_gate import scrub_credential_shaped  # noqa: E402
from maturity_resolve import _extract_sections  # noqa: E402

MAX_STDIN_BYTES = 256 * 1024
MAX_TEXT_CHARS = 300

CATEGORIES = ("redundant", "change-receipt", "incidental", "inert")
VERDICTS = ("delete", "rewrite", "collapse")
CONFIDENCES = ("high", "medium", "low")
KEEP_CLASSES = range(1, 7)
RESOLUTION_KINDS = ("collapsed", "rewritten", "deleted-with-proof", "kept")

_TEST_DIRS = {"test", "tests", "__tests__"}
_TEST_NAME_GLOBS = ("test_*.py", "*_test.py", "*_test.go", "*Test.java", "*.test.*", "*.spec.*")
_ID_RE = re.compile(r"\A[\w.:-]{1,64}\Z")
_SHA_RE = re.compile(r"\A[0-9a-f]{7,40}\Z")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})\s*([^\s`]*)\s*$")
_REVIEW_HEADING_RE = re.compile(r"^##\s+Test-Value Review\s*$", re.IGNORECASE)
_TRANSCRIPT_HEADING_RE = re.compile(r"^##\s+Mutation transcript\s*$", re.IGNORECASE)

_NAME_PATTERNS = (
    re.compile(r"\bdef\s+([A-Za-z_]\w*)\s*\("),
    re.compile(r"\bfunc\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)"),
    re.compile(r"\bfn\s+([A-Za-z_]\w*)"),
    re.compile(r"\bfunction\s+([A-Za-z_$][\w$]*)"),
)
_TEST_FN_PREFIX_RE = re.compile(r"[Tt]est")
_RUST_TEST_RE = re.compile(
    r"#\[(?:\w+::)*test\b[^\]]*\]\s*(?:#\[[^\]]*\]\s*)*(?:pub\s+)?(?:async\s+)?fn\s+([A-Za-z_]\w*)"
)
_SCOPE_RE = re.compile(r"\b(?:class|mod)\s+([A-Za-z_]\w*)")
_CALL_NAME_RE = re.compile(
    r"\b(?P<kind>describe|context|it|test|specify|scenario)(?:\.\w+)*(?:\.each\([^)]*\))?\s*\(\s*"
    r"(?P<q>['\"`])(?P<name>(?:\\.|(?!(?P=q)).)*)(?P=q)"
)
_GROUP_KINDS = ("describe", "context")
_MAX_SOURCE_BYTES = 2_000_000


class _Refusal(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):
        raise _Refusal("usage", message)


def git_runner(argv: list[str], cwd: str | Path | None) -> tuple[int, bytes]:
    proc = subprocess.run(argv, cwd=cwd, capture_output=True)
    return proc.returncode, proc.stdout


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
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        raise _Refusal("unreadable-input", f"cannot read {path}: {e.strerror}") from e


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


def _clean_text(value: str) -> str:
    flat = _CONTROL_RE.sub("", _normalize_ws(value))
    return scrub_credential_shaped(flat)[:MAX_TEXT_CHARS]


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


def _normalize_finding(raw: object, changed: set[str], seen: set[str]) -> dict:
    if not isinstance(raw, dict):
        raise _bad("a finding must be an object")
    fid = raw.get("id")
    if isinstance(fid, int) and not isinstance(fid, bool):
        fid = str(fid)
    if not isinstance(fid, str) or not _ID_RE.match(fid) or not _credential_free(fid):
        raise _bad("a finding needs an id of word characters, at most 64, that is not credential-shaped")
    if fid in seen:
        raise _bad(f"duplicate finding id {fid}")
    seen.add(fid)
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
    return out


def _load_changed(path: str) -> set[str]:
    lines = [ln.strip() for ln in _read_file(path).splitlines() if ln.strip()]
    return set(lines)


def cmd_changed_tests(args, stdin, runner) -> int:
    paths = [ln.strip() for ln in _read_stdin(stdin, "input-too-large").splitlines() if ln.strip()]
    tests = [p for p in paths if is_test_path(p)]
    print("\n".join(tests) if tests else "none")
    return 0


def cmd_enabled(args, stdin, runner) -> int:
    try:
        text = Path(args.agent_instruction_file).read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    sections = _extract_sections(text, _REVIEW_HEADING_RE)
    if not sections:
        print("test-value: on")
        return 0
    value = _normalize_ws(sections[0]).strip("`*_. ").lower() if len(sections) == 1 else ""
    if value in ("on", "off"):
        print(f"test-value: {value}")
        return 0
    print("test-value: off")
    print("reason-code: ambiguous-declaration", file=sys.stderr)
    return 0


def cmd_findings(args, stdin, runner) -> int:
    changed = _load_changed(args.changed)
    obj = _reply_object(_read_stdin(stdin, "review-too-large"), "findings")
    items = obj.get("findings") if isinstance(obj, dict) else None
    if not isinstance(items, list):
        raise _bad('the block must be {"findings": [...]}')
    seen: set[str] = set()
    findings = [_normalize_finding(item, changed, seen) for item in items]
    if not findings:
        print("findings: none")
    else:
        print(json.dumps({"findings": findings}))
    return 0


def _snapshot_jobs(renames: str) -> list[tuple[str, str]]:
    jobs: list[tuple[str, str]] = []
    for line in _read_file(renames).splitlines():
        parts = line.split("\t")
        status = parts[0][:1]
        if status in ("M", "T", "D") and len(parts) >= 2:
            base_path = head_path = parts[1]
        elif status in ("R", "C") and len(parts) >= 3:
            base_path, head_path = parts[1], parts[2]
        else:
            continue
        if not (_safe_path(base_path) and _safe_path(head_path)):
            raise _Refusal("unsafe-path", f"unsafe path in the change list: {head_path}")
        if is_test_path(base_path) or is_test_path(head_path):
            jobs.append((base_path, head_path))
    return jobs


def _git_bytes(runner, argv: list[str], cwd, code: str, what: str) -> bytes | None:
    try:
        rc, data = runner(argv, cwd)
    except OSError as e:
        raise _Refusal(code, f"cannot read {what}: {e.strerror}") from e
    return data if rc == 0 else None


def cmd_snapshot(args, stdin, runner) -> int:
    base = args.base
    if not base or base.startswith("-"):
        raise _Refusal("invalid-base", "the base revision must not start with '-'")
    jobs = _snapshot_jobs(args.renames)
    if not jobs:
        return 0
    out = Path(args.out)
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        stage = Path(tempfile.mkdtemp(prefix=f".{out.name}.", dir=out.parent))
    except OSError as e:
        raise _Refusal("snapshot-write-failed", f"cannot stage the snapshot beside {out}: {e.strerror}") from e
    try:
        for base_path, head_path in jobs:
            what = f"{base_path} at {base}"
            data = _git_bytes(runner, ["git", "show", f"{base}:{base_path}", "--"], args.repo, "base-read-failed", what)
            if data is None:
                raise _Refusal("base-read-failed", f"cannot read {what}")
            dest = stage / head_path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        os.rename(stage, out)
    except BaseException as e:
        shutil.rmtree(stage, ignore_errors=True)
        if isinstance(e, OSError):
            raise _Refusal("snapshot-write-failed", f"cannot write the snapshot to {out}: {e.strerror}") from e
        raise
    return 0


class _TestIndex(NamedTuple):
    names: frozenset[str]
    scope: frozenset[str]
    qualified: frozenset[tuple[str, ...]] | None


def _python_tests(text: str) -> frozenset[tuple[str, ...]] | None:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    found: set[tuple[str, ...]] = set()

    def walk(body: list, scope: tuple[str, ...]) -> None:
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name.startswith("test"):
                    found.add(scope + (node.name,))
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
    return frozenset(found)


def _test_index(text: str, path: str) -> _TestIndex:
    """The test-shaped names a file defines. A Python file is read with ast, so a method keeps its
    class path; any other file, or a Python file that does not parse, is read by pattern, where a
    definition counts only when its name starts with test/Test, a Rust fn carries a test attribute,
    or a describe/it-style call names it."""
    if path.endswith(".py"):
        qualified = _python_tests(text)
        if qualified is not None:
            scope = {seg for q in qualified for seg in q[:-1]}
            return _TestIndex(frozenset(q[-1] for q in qualified), frozenset(scope), qualified)
    names: set[str] = set()
    scope: set[str] = set(_SCOPE_RE.findall(text))
    for pattern in _NAME_PATTERNS:
        names.update(n for n in pattern.findall(text) if _TEST_FN_PREFIX_RE.match(n))
    names.update(_RUST_TEST_RE.findall(text))
    for m in _CALL_NAME_RE.finditer(text):
        (scope if m.group("kind") in _GROUP_KINDS else names).add(m.group("name"))
    return _TestIndex(frozenset(names), frozenset(scope), None)


def _name_in(name: str, names) -> bool:
    return name in names or name.rsplit("::", 1)[-1] in names


def _names_test(index: _TestIndex, segments: list[str]) -> bool:
    if index.qualified is not None:
        want = tuple(segments)
        return any(q[-len(want):] == want for q in index.qualified)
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


_LIST_MARKER_RE = re.compile(r"^(?:[-*+]|\d+[.)])\s+")
_LIST_ITEM_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.*)$")
_ATX_RE = re.compile(r"^ {0,3}(#{1,6})\s+(.*?)\s*#*\s*$")


def _transcript_entries(sections: list[str]) -> set[str]:
    entries: set[str] = set()
    for section in sections:
        lines = section.splitlines()
        for i, line in enumerate(lines):
            head = _ATX_RE.match(line)
            item = _LIST_ITEM_RE.match(line)
            if not head and not item:
                continue
            parts = [head.group(2) if head and len(head.group(1)) >= 3 else item.group(1) if item else ""]
            if not parts[0]:
                continue
            for nxt in lines[i + 1 :]:
                stop = _ATX_RE.match(nxt) if head else _ATX_RE.match(nxt) or _LIST_ITEM_RE.match(nxt) or not nxt.strip()
                if stop:
                    break
                parts.append(nxt)
            entries.add(_normalize_ws(" ".join(parts)))
    return entries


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


def _load_resolutions(text: str) -> dict[str, dict]:
    obj = _reply_object(text, "resolutions")
    items = obj.get("resolutions") if isinstance(obj, dict) else None
    if not isinstance(items, list):
        raise _Refusal("invalid-resolution", 'the block must be {"resolutions": [...]}')
    by_id: dict[str, dict] = {}
    for item in items:
        ok = (
            isinstance(item, dict)
            and isinstance(item.get("id"), str)
            and _ID_RE.match(item["id"])
            and item.get("resolution") in RESOLUTION_KINDS
            and all(item.get(k) is None or isinstance(item.get(k), str) for k in ("reason", "mutation", "caught_by"))
        )
        if not ok or item["id"] in by_id:
            raise _Refusal("invalid-resolution", "a resolution is malformed or repeats an id")
        by_id[item["id"]] = item
    return by_id


def _names_the_test(entry: str, test_name: str) -> bool:
    bare = test_name.rsplit("::", 1)[-1]
    return re.search(r"(?<!\w)" + re.escape(bare) + r"(?!\w)", entry) is not None


def _judge_deletion(finding, res, ctx) -> str | None:
    mutation = _normalize_ws(res.get("mutation") or "")
    caught = (res.get("caught_by") or "").strip()
    if not mutation or not caught:
        return "deletion-without-proof"
    if finding.get("keep_class") is not None:
        return "keep-class"
    cover = _split_test(caught)
    entry = _LIST_MARKER_RE.sub("", mutation)
    deleted = _split_test(finding["test"])
    if (
        entry not in ctx["transcript"]
        or (cover is not None and not _names_the_test(entry, cover[1]))
        or (deleted is not None and not _names_the_test(entry, deleted[1]))
    ):
        return "mutation-not-in-transcript"
    if caught in ctx["deleted"]:
        return "cover-also-deleted"
    cover_text = _read_source(ctx["repo"], cover[0]) if cover else None
    if cover is None or cover_text is None:
        return "cover-missing"
    if not _names_test(_test_index(cover_text, cover[0]), cover[1].split("::")):
        return "cover-missing"
    name = _split_test(finding["test"])[1]
    if ctx["unreadable"]:
        return "unreadable-test-names"
    if _name_in(name, ctx["snap_names"]):
        return "deletion-of-a-base-test"
    if ctx["snap_lost"]:
        return "possible-rename"
    return None


def _judge(finding, res, ctx) -> str | None:
    if res is None:
        return "missing-resolution"
    if res["resolution"] == "kept":
        reason = (res.get("reason") or "").strip()
        if not reason or "\n" in reason:
            return "kept-without-reason"
        path, name = _split_test(finding["test"])
        text = _read_source(ctx["repo"], path)
        if text is None or not _names_test(_test_index(text, path), name.split("::")):
            return "kept-test-missing"
        return None
    if res["resolution"] == "deleted-with-proof":
        return _judge_deletion(finding, res, ctx)
    return None


def _snapshot_index(snap: Path) -> tuple[dict[str, _TestIndex], set[str]]:
    """The test names of every snapshot file, and the files that cannot be trusted to have been
    read: unreadable, or test-shaped by filename yet yielding no name."""
    index: dict[str, _TestIndex] = {}
    unreadable: set[str] = set()
    if not snap.is_dir():
        return index, unreadable
    for p in sorted(snap.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(snap).as_posix()
        text = _read_source(snap, rel)
        if text is None:
            unreadable.add(rel)
            continue
        index[rel] = _test_index(text, rel)
        if not index[rel].names and _test_shaped_name(rel):
            unreadable.add(rel)
    return index, unreadable
    for p in sorted(snap.rglob("*")):
        rel = p.relative_to(snap).as_posix()
        text = _read_source(snap, rel) if p.is_file() else None
        if text is not None:
            index[rel] = _test_index(text, rel)
    return index


def _names_at(runner, repo: str, rev: str, rel: str) -> frozenset[str] | None:
    data = _git_bytes(
        runner, ["git", "show", f"{rev}:{rel}", "--"], repo, "pre-resolution-read-failed", f"{rel} at {rev}"
    )
    if data is None:
        return None
    return _test_index(data[:_MAX_SOURCE_BYTES].decode("utf-8", errors="replace"), rel).names


def _resolution_damage(args, runner, findings, snap_index, cover_paths) -> tuple[dict[str, frozenset[str]], list[str]]:
    """What the resolution commits did beyond the findings: the test names each touched test file
    (or snapshot file) had at the pre-resolution commit and lacks at HEAD, and the changed paths
    that are neither a finding's file nor a file a resolution's caught_by names."""
    pre = args.pre_resolution
    raw = _git_bytes(
        runner,
        ["git", "diff", "--name-only", "-z", "--no-renames", f"{pre}..HEAD", "--"],
        args.repo,
        "pre-resolution-read-failed",
        f"the diff from {pre}",
    )
    if raw is None:
        raise _Refusal("pre-resolution-read-failed", f"cannot diff {pre}..HEAD")
    changed = [p for p in raw.decode("utf-8", errors="replace").split("\0") if p]
    allowed = {f["test"].partition("::")[0] for f in findings} | cover_paths
    outside = [p for p in changed if p not in allowed]
    lost: dict[str, frozenset[str]] = {}
    for rel in dict.fromkeys([*snap_index, *changed]):
        if not _safe_path(rel):
            continue
        before = _names_at(runner, args.repo, pre, rel)
        if before is None:
            continue
        gone = before - (_names_at(runner, args.repo, "HEAD", rel) or frozenset())
        if gone:
            lost[rel] = gone
    return lost, outside


def _lost_owners(findings, by_id, codes, lost) -> dict[str, str]:
    """The finding ids charged with a test lost from their file ("*" when no finding names the
    file). A name is excused when its own finding collapsed or rewrote it, or deleted it with an
    accepted proof; every other lost name, a kept finding's included, is charged."""
    excused = set()
    for f in findings:
        path, name = _split_test(f["test"])
        kind = by_id.get(f["id"], {}).get("resolution")
        if kind in ("collapsed", "rewritten") or (kind == "deleted-with-proof" and codes[f["id"]] is None):
            excused.add((path, name.rsplit("::", 1)[-1]))
    owners: dict[str, str] = {}
    for rel, names in lost.items():
        if all((rel, n) in excused for n in names):
            continue
        ids = [f["id"] for f in findings if f["test"].partition("::")[0] == rel]
        for owner in ids or ["*"]:
            owners[owner] = "base-test-lost"
    return owners


def cmd_resolutions(args, stdin, runner) -> int:
    if not _SHA_RE.match(args.pre_resolution):
        raise _Refusal("invalid-pre-resolution", "the pre-resolution SHA must be 7 to 40 lowercase hex digits")
    findings = _load_findings_file(args.findings)
    transcripts = _read_file(args.transcripts)
    by_id = _load_resolutions(_read_stdin(stdin, "review-too-large"))
    sections = _extract_sections(transcripts, _TRANSCRIPT_HEADING_RE)
    snap_index, unreadable = _snapshot_index(Path(args.base_snapshot))
    repo = Path(args.repo)
    lost_here = False
    for rel, index in snap_index.items():
        text = _read_source(repo, rel)
        if index.names - (_test_index(text, rel).names if text is not None else frozenset()):
            lost_here = True
    ctx = {
        "transcript": _transcript_entries(sections),
        "repo": repo,
        "unreadable": bool(unreadable),
        "snap_names": {n for index in snap_index.values() for n in index.names},
        "snap_lost": lost_here,
        "deleted": {
            f["test"]
            for f in findings
            if by_id.get(f["id"], {}).get("resolution") == "deleted-with-proof"
        },
    }
    cover_paths = set()
    for item in by_id.values():
        cover = _split_test(item.get("caught_by") or "")
        if cover is not None and _safe_path(cover[0]):
            cover_paths.add(cover[0])
    lost, outside = _resolution_damage(args, runner, findings, snap_index, cover_paths)
    codes = {f["id"]: _judge(f, by_id.get(f["id"]), ctx) for f in findings}
    owners = _lost_owners(findings, by_id, codes, lost)
    lost = owners
    refused: list[tuple[str, str]] = []
    for f in findings:
        code = codes[f["id"]] or lost.get(f["id"])
        if code is None:
            print(f"accepted: {f['id']}")
        else:
            refused.append((f["id"], code))
            print(f"refused: {f['id']} {code}")
    if "*" in lost:
        refused.append(("*", "base-test-lost"))
        print("refused: * base-test-lost")
    known = {f["id"] for f in findings}
    for rid in by_id:
        if rid not in known:
            refused.append((rid, "unknown-finding"))
            print(f"refused: {rid} unknown-finding")
    if outside:
        refused.append(("*", "outside-findings"))
        print("refused: * outside-findings")
        print(f"test-value: changed outside the findings: {_clean_text(', '.join(outside))}", file=sys.stderr)
    for _, code in refused:
        print(f"reason-code: {code}", file=sys.stderr)
    return 1 if refused else 0


def _build_parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="test_value.py")
    sub = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)
    sub.add_parser("changed-tests").set_defaults(fn=cmd_changed_tests)
    p = sub.add_parser("enabled")
    p.add_argument("--agent-instruction-file", required=True)
    p.set_defaults(fn=cmd_enabled)
    p = sub.add_parser("findings")
    p.add_argument("--changed", required=True)
    p.set_defaults(fn=cmd_findings)
    p = sub.add_parser("snapshot")
    p.add_argument("--base", required=True)
    p.add_argument("--renames", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--repo", default=".")
    p.set_defaults(fn=cmd_snapshot)
    p = sub.add_parser("resolutions")
    for flag in ("--findings", "--base-snapshot", "--transcripts", "--repo", "--pre-resolution"):
        p.add_argument(flag, required=True)
    p.set_defaults(fn=cmd_resolutions)
    return parser


def main(argv: list[str], stdin: str | None = None, runner=git_runner) -> int:
    try:
        args = _build_parser().parse_args(argv)
        return args.fn(args, stdin, runner)
    except _Refusal as refusal:
        _emit_refusal(refusal)
        return 2
    except SystemExit as e:
        return int(e.code or 0)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
