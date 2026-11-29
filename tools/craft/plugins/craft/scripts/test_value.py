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
        --transcripts <file> --repo <dir> < resolution-reply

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
name matches test_*.py, *_test.py, *_test.go, *.test.* or *.spec.*. scripts/inert-test-gate
classifies only Python test_*.py modules, so this rule extends it rather than reusing it.

findings reads a reviewer reply holding exactly one fenced json block of the form
{"findings": [...]} and validates each finding: id; test ("path::name"); category
(redundant, change-receipt, incidental, inert); verdict (delete, rewrite, collapse);
confidence (high, medium, low); a covering_test for a redundant finding; an optional
keep_class (1-6, the catalogue's keep-on-judgement classes, refused with a delete
verdict); an optional reason. --changed names a file of repo-relative paths, one per line
(the output of changed-tests). It prints {"findings": [...]} normalized: every covering
test is {"test": ..., "verified": false} whatever the reply claimed, and unknown keys are
dropped. An empty list prints "findings: none". Refusals exit 2 with a reason-code:
empty-review, no-findings-block, multiple-findings-blocks, invalid-json, invalid-finding,
review-too-large, unsafe-path, unreadable-input.

snapshot reads git diff -M --name-status output and writes the base version of each test
file the change touched under <out>/<HEAD-side path>, following a rename or copy back to
its base path. A file new in the change writes nothing. Failures exit 2: invalid-base,
unsafe-path, base-read-failed.

resolutions reads the executor's resolution reply, one fenced json block:

    {"resolutions": [{"id": "f1",
                      "resolution": "collapsed" | "rewritten" | "deleted-with-proof" | "kept",
                      "reason": "...", "mutation": "...", "caught_by": "path::name"}]}

and checks every finding of --findings has exactly one resolution. A kept resolution needs
a non-empty one-line reason. A deleted-with-proof resolution is accepted only when the
finding has no keep_class, mutation and caught_by are present, the mutation text appears
as one whole entry of a "## Mutation transcript" section of --transcripts (the change's
commit bodies; an entry is one line or list item, compared whitespace-normalised with any
leading list marker stripped, and a fragment of an entry does not match), the
caught_by test is still defined under --repo, it is not itself deleted, and the deleted
test is new: its file is absent from --base-snapshot, or its name is absent from that
file's base version and the change removed no name from the file (a removed name means a
possible rename, so every new name in that file is treated as one). It prints
"accepted: <id>" and "refused: <id> <code>" lines and exits 1 when anything is refused,
with one "reason-code:" line per refused finding: missing-resolution, unknown-finding,
kept-without-reason, deletion-without-proof, deletion-of-a-base-test, cover-also-deleted,
mutation-not-in-transcript, cover-missing, possible-rename, keep-class. A reply that
cannot be read at all exits 2: empty-review, no-resolutions-block,
multiple-resolutions-blocks, invalid-json, invalid-resolution, review-too-large,
invalid-findings-file, unreadable-input.

Every reason-code is printed as a "reason-code: <code>" line on stderr.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import subprocess
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import maturity_resolve  # noqa: E402
from criterion_gate import scrub_credential_shaped  # noqa: E402

MAX_STDIN_BYTES = 256 * 1024
MAX_TEXT_CHARS = 300

CATEGORIES = ("redundant", "change-receipt", "incidental", "inert")
VERDICTS = ("delete", "rewrite", "collapse")
CONFIDENCES = ("high", "medium", "low")
KEEP_CLASSES = range(1, 7)
RESOLUTION_KINDS = ("collapsed", "rewritten", "deleted-with-proof", "kept")

_TEST_DIRS = {"test", "tests", "__tests__"}
_TEST_NAME_GLOBS = ("test_*.py", "*_test.py", "*_test.go", "*.test.*", "*.spec.*")
_ID_RE = re.compile(r"^[\w.:-]{1,64}$")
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
_CALL_NAME_RE = re.compile(
    r"\b(?:describe|context|it|test|specify|scenario)(?:\.\w+)*(?:\.each\([^)]*\))?\s*\(\s*"
    r"(['\"`])((?:\\.|(?!\1).)*)\1"
)
_MAX_SOURCE_BYTES = 2_000_000


class _Refusal(Exception):
    def __init__(self, code: str, message: str, exit_code: int = 2) -> None:
        super().__init__(message)
        self.code = code
        self.exit_code = exit_code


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
    if any(seg in _TEST_DIRS for seg in parts[:-1]):
        return True
    return any(fnmatch.fnmatchcase(parts[-1], g) for g in _TEST_NAME_GLOBS)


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
    except ValueError as e:
        raise _Refusal("invalid-json", f"the json block does not parse: {e}") from e
    return obj


def _clean_text(value: str) -> str:
    flat = _CONTROL_RE.sub("", " ".join(value.split()))
    return scrub_credential_shaped(flat)[:MAX_TEXT_CHARS]


def _bad(message: str) -> _Refusal:
    return _Refusal("invalid-finding", message)


def _covering(value: object) -> dict:
    raw = value.get("test") if isinstance(value, dict) else value
    parts = _split_test(raw)
    if parts is None:
        raise _bad("covering_test must be a path::name")
    if not _safe_path(parts[0]):
        raise _Refusal("unsafe-path", "covering_test path is not a safe relative path")
    return {"test": raw, "verified": False}


def _normalize_finding(raw: object, changed: set[str], seen: set[str]) -> dict:
    if not isinstance(raw, dict):
        raise _bad("a finding must be an object")
    fid = raw.get("id")
    if isinstance(fid, int) and not isinstance(fid, bool):
        fid = str(fid)
    if not isinstance(fid, str) or not _ID_RE.match(fid):
        raise _bad("a finding needs an id of word characters, at most 64")
    if fid in seen:
        raise _bad(f"duplicate finding id {fid}")
    seen.add(fid)
    parts = _split_test(raw.get("test"))
    if parts is None:
        raise _bad(f"finding {fid}: test must be path::name")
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
    sections = maturity_resolve.extract_sections(text, _REVIEW_HEADING_RE)
    if not sections:
        print("test-value: on")
        return 0
    value = " ".join(sections[0].split()).strip("`*_. ").lower() if len(sections) == 1 else ""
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


def cmd_snapshot(args, stdin, runner) -> int:
    base = args.base
    if not base or base.startswith("-"):
        raise _Refusal("invalid-base", "the base revision must not start with '-'")
    jobs: list[tuple[str, str]] = []
    for line in _read_file(args.renames).splitlines():
        parts = line.split("\t")
        status = parts[0][:1]
        if status in ("M", "T") and len(parts) >= 2:
            base_path = head_path = parts[1]
        elif status in ("R", "C") and len(parts) >= 3:
            base_path, head_path = parts[1], parts[2]
        else:
            continue
        if not (_safe_path(base_path) and _safe_path(head_path)):
            raise _Refusal("unsafe-path", f"unsafe path in the change list: {head_path}")
        if is_test_path(head_path):
            jobs.append((base_path, head_path))
    out = Path(args.out)
    for base_path, head_path in jobs:
        code, data = runner(["git", "show", f"{base}:{base_path}", "--"], args.repo)
        if code != 0:
            raise _Refusal("base-read-failed", f"cannot read {base_path} at {base}")
        dest = out / head_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    return 0


def _defined_names(text: str) -> set[str]:
    names: set[str] = set()
    for pattern in _NAME_PATTERNS:
        names.update(pattern.findall(text))
    names.update(m.group(2) for m in _CALL_NAME_RE.finditer(text))
    return names


def _name_in(name: str, names: set[str]) -> bool:
    return name in names or name.rsplit("::", 1)[-1] in names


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


def _normalize_ws(text: str) -> str:
    return " ".join(text.split())


_LIST_MARKER_RE = re.compile(r"^(?:[-*+]|\d+[.)])\s+")


def _transcript_entries(sections: list[str]) -> set[str]:
    entries = set()
    for line in "\n".join(sections).splitlines():
        entry = _normalize_ws(_LIST_MARKER_RE.sub("", line.strip()))
        if entry:
            entries.add(entry)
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
    except (ValueError, KeyError, TypeError):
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


def _judge_deletion(finding, res, ctx) -> str | None:
    mutation = _normalize_ws(res.get("mutation") or "")
    caught = (res.get("caught_by") or "").strip()
    if not mutation or not caught:
        return "deletion-without-proof"
    if finding.get("keep_class") is not None:
        return "keep-class"
    if _LIST_MARKER_RE.sub("", mutation) not in ctx["transcript"]:
        return "mutation-not-in-transcript"
    if caught in ctx["deleted"]:
        return "cover-also-deleted"
    cover = _split_test(caught)
    cover_text = _read_source(ctx["repo"], cover[0]) if cover else None
    if cover is None or cover_text is None or not _name_in(cover[1], _defined_names(cover_text)):
        return "cover-missing"
    path, name = _split_test(finding["test"])
    base_text = _read_source(ctx["snap"], path)
    if base_text is None:
        return None
    base_names = _defined_names(base_text)
    if _name_in(name, base_names):
        return "deletion-of-a-base-test"
    current = _read_source(ctx["repo"], path)
    if base_names - (_defined_names(current) if current is not None else set()):
        return "possible-rename"
    return None


def _judge(finding, res, ctx) -> str | None:
    if res is None:
        return "missing-resolution"
    if res["resolution"] == "kept":
        reason = (res.get("reason") or "").strip()
        return None if reason and "\n" not in reason else "kept-without-reason"
    if res["resolution"] == "deleted-with-proof":
        return _judge_deletion(finding, res, ctx)
    return None


def cmd_resolutions(args, stdin, runner) -> int:
    findings = _load_findings_file(args.findings)
    transcripts = _read_file(args.transcripts)
    by_id = _load_resolutions(_read_stdin(stdin, "review-too-large"))
    sections = maturity_resolve.extract_sections(transcripts, _TRANSCRIPT_HEADING_RE)
    ctx = {
        "transcript": _transcript_entries(sections),
        "repo": Path(args.repo),
        "snap": Path(args.base_snapshot),
        "deleted": {
            f["test"]
            for f in findings
            if by_id.get(f["id"], {}).get("resolution") == "deleted-with-proof"
        },
    }
    refused: list[tuple[str, str]] = []
    for f in findings:
        code = _judge(f, by_id.get(f["id"]), ctx)
        if code is None:
            print(f"accepted: {f['id']}")
        else:
            refused.append((f["id"], code))
            print(f"refused: {f['id']} {code}")
    known = {f["id"] for f in findings}
    for rid in by_id:
        if rid not in known:
            refused.append((rid, "unknown-finding"))
            print(f"refused: {rid} unknown-finding")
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
    for flag in ("--findings", "--base-snapshot", "--transcripts", "--repo"):
        p.add_argument(flag, required=True)
    p.set_defaults(fn=cmd_resolutions)
    return parser


def main(argv: list[str], stdin: str | None = None, runner=git_runner) -> int:
    try:
        args = _build_parser().parse_args(argv)
        return args.fn(args, stdin, runner)
    except _Refusal as refusal:
        _emit_refusal(refusal)
        return refusal.exit_code
    except SystemExit as e:
        return int(e.code or 0)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
