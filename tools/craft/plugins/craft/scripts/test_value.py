#!/usr/bin/env python3
"""test_value.py — the deterministic half of the execute loop's test-value review.

The loop asks a reviewer agent to judge the tests a change adds or alters, then makes one
executor dispatch to resolve each finding. This helper does everything in that flow that
needs no judgement: it finds the changed tests, reads the reviewer's reply, and checks the
resolution reply against evidence.

Usage:
    test_value.py enabled --agent-instruction-file <path>
    git diff --name-only --diff-filter=AMR base..HEAD | test_value.py changed-tests
    test_value.py findings --changed <file> [--repo <dir>] < reviewer-reply
    test_value.py matrix < commit-body
    test_value.py repo [--repo <dir>]
    test_value.py lessons load [--repo <dir>] [--agent-instruction-file <path>]
    test_value.py lessons query --label <dispatch-lesson label> [--repo <owner>/<name>]
    test_value.py review-inputs --base <rev> --head <rev> --changed <file> --out <dir> [--repo <dir>]
    test_value.py growth --base <rev> --head <rev> --changed <file> [--repo <dir>]
    test_value.py advisory (--findings <file> [--candidate] | --did-not-run <code> | --no-tests-changed)
    test_value.py resolutions --findings <file> \
        --repo <dir> --pre-resolution <40-hex-sha> < resolution-reply
    test_value.py log header
    test_value.py log matrix --task <name> [--record <file>] < duplicate-resolution-reply
    test_value.py log review --findings <file> --outcome accepted|rolled-back [--refused <file>] < resolution-reply
    test_value.py log total --record <file> --review-rows <file> --growth <file> --model <name> \
        --state ran|found-nothing|did-not-run|off|rolled-back [--code <reason-code>]

Security posture. Every input is untrusted: the reviewer's and the executor's replies are
model output that read repository text. Nothing here executes an input, evaluates it, or
follows a path it names outside the directories it was given. Stdin is capped at MAX_STDIN_BYTES and every file
input at the 2 MB source cap (over it: unreadable-input). A path from a reply must be relative, hold no
".." segment, no backslash and no leading "-", and a finding's path must be one of the
changed test files. Free text is flattened, stripped of control characters, run through
the credential scrub (over a bounded window, so scrub time does not grow with the input) and capped at MAX_TEXT_CHARS.
Text
that lands in a record (a table cell or a body) goes through record_text, which also neutralises Markdown links,
images and bare URLs, and angle brackets, so the record reader shows it as text. Git runs through an injectable
runner, with "--" ending the argument list, and never receives a reply's text; a git call that
outlives GIT_TIMEOUT_SECONDS (60) is refused as git-timeout. An id or path echoed into a refusal
goes through the same free-text clean-up.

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
empty list prints "findings: none". Every :: segment of a test name must be one its file's index records
(the class or suite path included), and a trailing parametrised row id is dropped from the printed name,
so free text in a name cannot reach a report. Beyond the shape, a finding is refused when its test name (the
last "::" segment) is not a test its judged file defines under --repo (default ".")
(test-name-not-found), when its covering test is not an existing test file under --repo, a symlink
out of it included, or does not name a test that file defines (covering-test-invalid), or when the reply holds
more than MAX_FINDINGS findings (too-many-findings), so text the reviewer read cannot ride out in a name.
A finding that fails
its own checks (invalid-finding, unsafe-path, test-name-not-found, covering-test-invalid) is dropped
alone: the rest are printed, stderr gets one "dropped: finding <position> <code>" line per drop (the
1-based position in the reply, never the id, name or reason), and the exit is 0. A reply whose every
finding is dropped is refused with the first dropped finding's code, so a reviewer that reported
something never reads as "findings: none". Reply-level failures refuse the whole reply, exit 2 with a
reason-code: empty-review, no-findings-block, multiple-findings-blocks, invalid-json, invalid-finding
(a findings value that is not a list, or every finding dropped for it), review-too-large,
too-many-findings, unreadable-input, and the code of the first dropped finding when all are dropped
(unsafe-path, test-name-not-found, covering-test-invalid).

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

resolutions reads the executor's resolution reply, one fenced json block:

    {"resolutions": [{"id": "f1",
                      "resolution": "collapsed" | "rewritten" | "kept",
                      "reason": "...", "caught_by": "path::name"}]}

and checks every finding of --findings has exactly one resolution. No resolution deletes a
test: any other resolution kind, a deletion included, is refused as invalid-resolution, and a
finding with a delete verdict is resolved as collapsed or kept (rewritten is refused as
delete-verdict-rewritten). --pre-resolution is the
commit the resolution started from: 40 lowercase hex digits, validated before use, then resolved
with "git rev-parse --verify --end-of-options <sha>^{commit}" in --repo; the resolved id is used
for every later git call.

A kept resolution needs a non-empty one-line reason, and the finding's test must still be defined
at HEAD under --repo (kept-test-missing).

A collapsed resolution must carry caught_by: a test-shaped definition at HEAD under --repo (a
Python def named test*, a Go func named Test*, a Rust fn with a test attribute, a describe/it
call; its full class or suite path matches, so a helper or a method under a class that is not
there does not count) that is not the collapsed test itself; else collapse-without-target. The
check is only that the named test exists: it is not run and its assertions are not compared with
the collapsed test's. A rewritten resolution must leave at least as many test names in its
finding's file at HEAD as at the pre-resolution commit; else rewrite-lost-tests.
The resolution commits are checked as a whole through the runner, "git rev-parse", "git ls-tree",
"git diff --name-only -z --no-renames <pre>..HEAD -- " and "git show <rev>:<path> --" in --repo.
A changed path that is neither the file of some finding nor a test-shaped caught_by file of an
accepted collapsed resolution is refused as outside-findings (an edit may reach that covering
test's file). A file that exists at a revision yet cannot be read there (a failed "git show"
whose "git ls-tree" lists the path) is refused as pre-resolution-read-failed, not skipped. For
every test file the diff touched and every finding's file, a test name that exists at the
pre-resolution commit but not at HEAD is refused as base-test-lost, whether it is a base test or
one the change added: no test vanishes except through its own finding's resolution. Only the
pre-resolution commit and HEAD are compared, so a test a build task removed before the resolution
began is not charged to it. The
exceptions are a name whose finding is collapsed or rewritten and accepted; a refused resolution
excuses nothing; a kept finding's test, and any other name, is never excused.

It prints "accepted: <id>" and "refused: <id> <code>" lines and exits 1 when anything is
refused, with one "reason-code:" line per refusal. The ids of base-test-lost are those of the
findings whose file lost a name that no resolution excuses; outside-findings, and a base-test-lost for a file no
finding names, print the id "*". Codes: missing-resolution, unknown-finding,
kept-without-reason, kept-test-missing, collapse-without-target, rewrite-lost-tests,
delete-verdict-rewritten, base-test-lost, outside-findings. A reply or input that cannot be read at all
exits 2: empty-review, no-resolutions-block, multiple-resolutions-blocks, invalid-json
(including a block nested too deeply to parse), invalid-resolution, review-too-large,
invalid-findings-file, invalid-pre-resolution, pre-resolution-read-failed,
git-timeout, unreadable-input.

growth counts, over the changed test files named in --changed, the tests a change added and the tests
it extended, and prints two lines, "added: <n>" then "extended: <n>". A test name defined at head and not
at base is added (a renamed test is added: its new name was not defined at base). A test defined at both
whose definition lines the base..head diff touched, a new case or parametrised row inside it included, is
extended; a test the diff did not touch counts in neither. Renames are followed ("git diff -M"): a file
that only moved, its definitions unchanged, counts nothing, and a moved file with one edited test counts
that test extended. A file whose rename git does not detect (heavily rewritten as it moved) reads as a new
file, so all its tests count as added. A test file deleted at head counts nothing.
A test's span is a definition range. Python files read it from ast, from the first decorator through
end_lineno, so a row added to a parametrise decorator falls inside it, and a method keeps its class
path. Any other language (and a Python file that does not parse) reads it from the test's start line to
the line before the next test start, or to the end of the file for the last one. That rule is conservative:
an edit to code after the last test's body, or between tests, counts as extending the test before it.
A describe/it test is known by its leaf name, so the same it name under two describe blocks collapses into
one test. A hunk touches a test when its old-side lines meet the test's span at base or its new-side lines
meet the span at head, so a deletion-only hunk counts when the deleted lines were inside the test. Each
file is read at most at the 500 KB index cap. growth is read-only: it runs git rev-parse, diff, show and
ls-tree through the runner. It refuses (exit 2, "reason-code:" on stderr, no count) with invalid-base,
invalid-head (not a commit, or starting with "-"), unreadable-input (the --changed list), unsafe-path,
git-failed and git-timeout.

log renders the parent task's "## Test-Value Findings" section as markdown table rows with the columns
Test | Source | Category | Verdict | Confidence | Resolution | Reason. Every mode prints only rows (and the label
line of total), one line per row, each beginning "| ", and prints nothing on a refusal.

  header prints the heading, a blank line, the column row and the separator row: what the controller writes
    when the section does not exist yet.
  matrix reads the executor's duplicate-resolution block on stdin, {"groups": [{"tests": [node ids],
    "resolution": "collapsed" | "kept" | "unresolved", "reason": "..."}]} (no other key; reason optional
    except for kept), and prints one row per test per group: source "duplicate matrix", category, verdict
    and confidence blank. The task name rides in the Reason cell as a leading "task:<name>" token (a
    lore-slug name, else invalid-task), followed by "group:<n>" (n counts the block's groups from 1) and
    the group's reason; the task token is how a later read finds a task's rows, and the lesson writer
    counts each distinct (task, group) pair as one duplicate-matrix occurrence (rows without a group
    token are counted by adjacency). Group numbers are unique per task only because --record prints
    nothing for a task already recorded, so a second block for one task is never appended. With
    --record (the parent body, read fresh) it prints nothing, exits 0 and says "rows: already
    recorded" on stderr when the record's section already holds rows of that task.
    {"groups": []} prints nothing. Refusals: no-groups-block, multiple-groups-blocks, invalid-json,
    empty-review, invalid-groups (not the documented shape), invalid-test-name, kept-without-reason,
    input-too-large, invalid-task, unreadable-input, malformed-record.
  review reads the resolutions reply on stdin (the shape resolutions reads) against --findings and prints
    one row per finding: source "reviewer", the finding's category, verdict and confidence, and the reply's
    resolution with its reason. With --outcome rolled-back stdin is not read: every finding is
    "unresolved" and its Reason is "refused: <code>", the code from the "refused: <id> <code>" lines of
    --refused (the output of resolutions) or "rolled-back" when the finding has none. Refusals: those of the
    resolutions reply (no-resolutions-block, invalid-resolution, ...), missing-resolution,
    unknown-finding, kept-without-reason, invalid-test-name, invalid-findings-file.
  total reads --record (the parent body), --review-rows (this phase's review output, empty when no review
    ran) and --growth (the two lines growth prints), and prints the run-total row (Test "(run total)",
    source "run total", Resolution "collapsed=<n> rewritten=<n> kept=<n> unresolved=<n>" counted over the
    section's "duplicate matrix" rows plus the review rows, Reason "added=<n> extended=<n> model=<name>
    state=<state>" and " code=<code>" when --code is given), then "label: craft/test-value=<n>", n being the
    number of those findings rows, zero included. A section already holding a run-total row refuses
    total-already-recorded. Other refusals: invalid-growth, invalid-review-rows, invalid-code,
    malformed-record (the section heading appears twice), unreadable-input.

Findings-row security posture. A free-text cell is flattened, stripped of control characters, run through
the credential scrub, cut to MAX_TEXT_CHARS with a trailing "…" when longer, then has "|" replaced by "¦"
and a backtick by "'", so a cell can never add a column, end its row or start a line: no content can open a
heading or a diff hunk when the rows ride a unified diff. A test name must match the node-id grammar and be
unchanged by the scrub, else invalid-test-name. A record is read only inside its Test-Value Findings
section, and only lines of exactly seven cells count as rows. An unknown mode or unparseable arguments are
refused as usage.

repo prints "repo: <owner>/<name>" from "git remote get-url origin" (--repo, default "."), read through
the git runner. The https, scp-like ("git@host:owner/name.git") and ssh:// forms are read, a trailing ".git"
is dropped, and the result must match checked_repo, the one repo-shape check ("<owner>/<name>", each side
1-100 of letters, digits, ".", "_" and "-", no ".." and no "." alone). No origin prints "repo: none" with
reason-code no-origin; a value outside the shape exits 2 as unsafe-repo. Neither prints the remote URL, which
can carry userinfo.

lessons load [--repo <dir>] [--agent-instruction-file <path>] loads the repo's test-value lessons. It reads the off
switch "enabled" reads from the file (default <repo>/CLAUDE.md); off prints "lessons-loaded: 0" with reason-code
off and runs no search. Otherwise it derives the repo as "repo" does (no origin: "lessons-loaded: 0" with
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

lessons write --record <parent body file> --task task/<parent-id> --vault <vault> [--kept <file>] [--repo <dir>] turns
a run's findings into
lessons for the next test written in the repo. It reads the record's "## Test-Value Findings" rows (_section_rows),
ignoring run-total and fallback rows, and selects patterns: each kind (the four categories, and "duplicate matrix"
for matrix rows) with two or more rows gives one recurring lesson, and each row named in --kept, a JSON list of
{"row": <1-based data-row index>, "property": "<one line>"} the controller writes, gives one kept lesson. The
index counts every data row of the section. A --kept entry is refused (invalid-kept) when its row is not a kept
finding, is out of range or named twice, or when its property is not one line of at most 200 characters or looks
like a credential; the property is then written through record_text. Every entry is validated before the first
create, so one bad entry writes nothing. --vault must be a plain vault name (invalid-vault). --task is the parent's
record id, matched against
task/<letters, digits, dot, underscore, hyphen> (invalid-task) and used whole, never derived from the record's
heading, in the title and as the "Parent task" pointer.

A lesson's title is kebab-case and deterministic on kind (or kept row), repo and the full parent task id, so
lore's slug of it is the title. A slug over 120 characters is cut to 100 and given a 12-character hash of the
full key, which keeps it under lore's filesystem name limit and the 200-character lesson-id check. Before each create
the script runs "lore record show lesson/<title> --json" and
skips the lesson when that exact record carries this repo's labels (lessons-skipped counts them); "record not
found" means absent, any other failure is write-failed. The body is a fixed template filled only from structured
fields: kind, row count, resolution and verdict tallies, repo, the parent task id, the catalogue's one-line
summary of the kind (read through _read_catalogue, omitted when the read fails or the kind has no entry) and the
directories of the judged test files (a directory with any segment outside the safe shape is dropped). A Test or
Reason cell, or any reviewer or executor text, never reaches a lesson.

Each lesson is created with the labels craft/dispatch-lesson=test-value, craft/repo=<owner>/<name> and
craft/test-value-lesson=recurring|kept, which "lessons load" (and its repo-filtered lessons query) read. It
prints "lessons-written: <n>", one "lesson: <record id>" per new lesson, then "lessons-skipped: <m>". No origin
prints "lessons-written: 0" with reason-code no-origin; no pattern prints "lessons-written: 0". A failed create stops
the writes and prints "lessons-written: write-failed" and "written-before-failure: <n>" (the lessons already written
stay), with reason-code write-failed.

Every reason-code is printed as a "reason-code: <code>" line on stderr.
"""

from __future__ import annotations

import argparse
import ast
import bisect
import fnmatch
import hashlib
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
from maturity_resolve import _extract_sections  # noqa: E402

MAX_STDIN_BYTES = 256 * 1024
MAX_TEXT_CHARS = 300
MAX_FINDINGS = 50

CATEGORIES = ("redundant", "change-receipt", "incidental", "inert")
VERDICTS = ("delete", "rewrite", "collapse")
CONFIDENCES = ("high", "medium", "low")
KEEP_CLASSES = range(1, 7)
RESOLUTION_KINDS = ("collapsed", "rewritten", "kept")

_TEST_DIRS = {"test", "tests", "__tests__"}
_TEST_NAME_GLOBS = ("test_*.py", "*_test.py", "*_test.go", "*Test.java", "*.test.*", "*.spec.*")
_ID_RE = re.compile(r"\A[\w.:-]{1,64}\Z")
_SHA_RE = re.compile(r"\A[0-9a-f]{40}\Z")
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


_BARE_URL_RE = re.compile(r"(?i)(?:(https?)://|www\.)")
_NEUTRALISED = str.maketrans({"<": "‹", ">": "›", "[": "(", "]": ")", "|": "¦", "`": "'"})
_EMAIL_AT_RE = re.compile(r"(?<=[\w.+-])@(?=[\w-]+\.[\w-])")
_REDACTED = "[redacted]"
_LINK_OPENER_RE = re.compile(r"(\[redacted\])(?=[(\[:])")


def _defang_url(m: re.Match) -> str:
    return "hxxp" + ("s" if m.group(1) and m.group(1).lower() == "https" else "") + "://" if m.group(1) else "www·"


def record_text(value: str) -> str:
    """Free text made safe to write into a record body, a table cell included.

    The text is whitespace-flattened, stripped of control and format characters, cut to a
    window before the credential scrub (so scrub time is bounded on any input), scrubbed,
    neutralised, then cut to MAX_TEXT_CHARS with a trailing ellipsis. The record reader renders
    Markdown links, images, reference links and bare http(s):// or www. URLs as live, fetching
    elements, so "[" and "]" become "(" and ")", the scrub's own "[redacted]" marker is kept (with a space after it when
    a "(", "[" or ":" would follow, which would turn it into a link), "<" and ">" become "‹" and "›", "http(s)://"
    becomes
    "hxxp(s)://" and "www." becomes "www·", the "@" of an email address becomes "＠" so it is no mailto autolink; "|"
    and a backtick are swapped so a cell stays one
    cell. The result stays readable as the text it was.
    """
    scrubbed = _scrubbed_text(value)
    flat = _REDACTED.join(
        _EMAIL_AT_RE.sub("＠", _BARE_URL_RE.sub(_defang_url, part)).translate(_NEUTRALISED)
        for part in scrubbed.split(_REDACTED)
    )
    flat = _LINK_OPENER_RE.sub(r"\1 ", flat)
    if len(flat) > MAX_TEXT_CHARS:
        flat = flat[: MAX_TEXT_CHARS - 1] + "…"
    return flat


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
    sections = _extract_sections(text, _REVIEW_HEADING_RE)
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


def cmd_repo(args, stdin, runner) -> int:
    repo = origin_repo(runner, args.repo)
    if repo is None:
        print("repo: none")
        print("reason-code: no-origin", file=sys.stderr)
    else:
        print(f"repo: {repo}")
    return 0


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
    sections = _extract_sections(text, _MATRIX_HEADING_RE)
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


def _pattern_spans(text: str) -> dict[tuple[str, ...], list[_Span]]:
    starts: list[tuple[int, str]] = []
    rust_names: set[int] = set()
    for m in _RUST_TEST_RE.finditer(text):
        rust_names.add(m.start(1))
        starts.append((m.start(), m.group(1)))
    for pattern in _NAME_PATTERNS:
        for m in pattern.finditer(text):
            if _TEST_FN_PREFIX_RE.match(m.group(1)) and m.start(1) not in rust_names:
                starts.append((m.start(), m.group(1)))
    for m in _CALL_NAME_RE.finditer(text):
        if m.group("kind") not in _GROUP_KINDS:
            starts.append((m.start(), _call_name(m)))
    starts.sort()
    newlines = [i for i, ch in enumerate(text) if ch == "\n"]
    last_line = text.count("\n") + 1
    found: dict[tuple[str, ...], list[_Span]] = {}
    for i, (pos, name) in enumerate(starts):
        first = bisect.bisect_left(newlines, pos) + 1
        nxt = bisect.bisect_left(newlines, starts[i + 1][0]) + 1 if i + 1 < len(starts) else last_line + 1
        found.setdefault((name,), []).append(_Span(first, max(first, nxt - 1)))
    return found


def _test_spans(text: str, path: str) -> dict[tuple[str, ...], list[_Span]]:
    """Each test a file defines, keyed like _test_index (a Python test keeps its class path), with the
    line spans of its definition. Python spans come from ast, from the first decorator through
    end_lineno; any other file, or a Python file that does not parse, runs each test from its start
    line to the line before the next test start, the last one to the end of the file."""
    text = text[:_MAX_INDEX_BYTES]
    if path.endswith(".py"):
        spans = _python_spans(text)
        if spans is not None:
            return spans
    return _pattern_spans(text)


def _source_at(runner, repo: str, rev: str, rel: str, code: str = "git-failed") -> str | None:
    """The text of rel at rev, or None when rel does not exist there. A file that exists but cannot be
    read is refused with code: a failed git show alone cannot tell the two apart."""
    what = f"{rel} at {rev}"
    data = _git_bytes(runner, ["git", "show", f"{rev}:{rel}", "--"], repo, code, what)
    if data is None:
        listed = _git_bytes(runner, ["git", "ls-tree", "-z", "--name-only", rev, "--", rel], repo, code, what)
        if listed is None or listed.strip(b"\0"):
            raise _Refusal(code, f"cannot read {what}")
        return None
    return data[:_MAX_SOURCE_BYTES].decode("utf-8", errors="replace")


def _resolve_commit(runner, repo: str, rev: str, code: str, what: str) -> str:
    """The full SHA of the commit rev names; refused with code when it starts with "-" or names none."""
    if not rev or rev.startswith("-"):
        raise _Refusal(code, f"{what} must not start with '-'")
    argv = ["git", "rev-parse", "--verify", "--end-of-options", f"{rev}^{{commit}}"]
    data = _git_bytes(runner, argv, repo, code, what)
    resolved = (data or b"").decode("utf-8", errors="replace").strip()
    if not _SHA_RE.match(resolved):
        raise _Refusal(code, f"{what} is not a commit in the repository")
    return resolved


def _renames(runner, repo: str, base: str, head: str) -> dict[str, str]:
    data = _git_bytes(
        runner,
        [
            "git",
            "diff",
            "--no-ext-diff",
            "--no-textconv",
            "--no-color",
            "-M",
            "--name-status",
            "-z",
            "--diff-filter=R",
            base,
            head,
        ],
        repo,
        "git-failed",
        "the renames",
    )
    if data is None:
        raise _Refusal("git-failed", "git could not list the renames between the base and head revisions")
    fields = data.decode("utf-8", errors="replace").split("\0")
    return {fields[i + 2]: fields[i + 1] for i in range(0, len(fields) - 2, 3) if fields[i].startswith("R")}


_HUNK_RE = re.compile(r"^@@ -(\d{1,9})(?:,(\d{1,9}))? \+(\d{1,9})(?:,(\d{1,9}))? @@", re.MULTILINE)


def _hunks(runner, repo: str, base: str, old_path: str, head: str, new_path: str):
    """The (old range, new range) of every hunk between a file at base and at head; a side with no lines
    is None."""
    data = _git_bytes(
        runner,
        [
            "git",
            "diff",
            "--no-ext-diff",
            "--no-textconv",
            "--no-color",
            "-U0",
            f"{base}:{old_path}",
            f"{head}:{new_path}",
            "--",
        ],
        repo,
        "git-failed",
        f"the diff of {new_path}",
    )
    if data is None:
        raise _Refusal("git-failed", f"git could not diff {_clean_text(new_path)} between the base and head revisions")
    out = []
    for m in _HUNK_RE.finditer(data.decode("utf-8", errors="replace")):
        old_start, old_count, new_start, new_count = (int(g) if g is not None else 1 for g in m.groups())
        old = _Span(old_start, old_start + old_count - 1) if old_count else None
        new = _Span(new_start, new_start + new_count - 1) if new_count else None
        out.append((old, new))
    return out


def _touches(spans: list[_Span], hunk: _Span | None) -> bool:
    return hunk is not None and any(s.start <= hunk.end and hunk.start <= s.end for s in spans)


def cmd_growth(args, stdin, runner) -> int:
    base = _resolve_commit(runner, args.repo, args.base, "invalid-base", "the base revision")
    head = _resolve_commit(runner, args.repo, args.head, "invalid-head", "the head revision")
    paths = [p for p in _load_safe_paths(args.changed, "the changed files") if is_test_path(p)]
    renames = _renames(runner, args.repo, base, head) if paths else {}
    added = extended = 0
    for path in paths:
        new_text = _source_at(runner, args.repo, head, path)
        if new_text is None:
            continue
        old_path = renames.get(path, path)
        old_text = _source_at(runner, args.repo, base, old_path)
        new_spans = _test_spans(new_text, path)
        old_spans = _test_spans(old_text, old_path) if old_text is not None else {}
        added += sum(1 for key in new_spans if key not in old_spans)
        shared = [key for key in new_spans if key in old_spans]
        if not shared or old_text is None:
            continue
        hunks = _hunks(runner, args.repo, base, old_path, head, path)
        extended += sum(
            1
            for key in shared
            if any(_touches(old_spans[key], old) or _touches(new_spans[key], new) for old, new in hunks)
        )
    print(f"added: {added}")
    print(f"extended: {extended}")
    return 0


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


def _judge_collapse(finding, res, ctx) -> str | None:
    caught = (res.get("caught_by") or "").strip()
    cover = _split_test(caught)
    if cover is None or cover == _split_test(finding["test"]):
        return "collapse-without-target"
    text = _read_source(ctx["repo"], cover[0])
    if text is None or not _names_test(_test_index(text, cover[0]), cover[1].split("::")):
        return "collapse-without-target"
    return None


def _judge_rewrite(finding, ctx) -> str | None:
    before, after = ctx["counts"].get(_split_test(finding["test"])[0], (0, 0))
    return "rewrite-lost-tests" if after < before else None


def _judge(finding, res, ctx) -> str | None:
    if res is None:
        return "missing-resolution"
    if finding.get("verdict") == "delete" and res["resolution"] == "rewritten":
        return "delete-verdict-rewritten"
    if res["resolution"] == "kept":
        reason = (res.get("reason") or "").strip()
        if not reason or "\n" in reason:
            return "kept-without-reason"
        path, name = _split_test(finding["test"])
        text = _read_source(ctx["repo"], path)
        if text is None or not _names_test(_test_index(text, path), name.split("::")):
            return "kept-test-missing"
        return None
    if res["resolution"] == "collapsed":
        return _judge_collapse(finding, res, ctx)
    return _judge_rewrite(finding, ctx)


def _names_at(runner, repo: str, rev: str, rel: str) -> frozenset[str] | None:
    """The test names of rel at rev, or None when rel does not exist there."""
    text = _source_at(runner, repo, rev, rel, "pre-resolution-read-failed")
    return None if text is None else _test_index(text, rel).names


def _resolution_damage(args, runner, findings):
    """What the resolution commits did to the test files: the test names each touched test file or
    finding file had at the pre-resolution commit and lacks at HEAD, how many
    names it had before and after, and every path the commits changed."""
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
    lost: dict[str, frozenset[str]] = {}
    counts: dict[str, tuple[int, int]] = {}
    for rel in dict.fromkeys([*changed, *(f["test"].partition("::")[0] for f in findings)]):
        if not _safe_path(rel):
            continue
        before = _names_at(runner, args.repo, pre, rel)
        if before is None:
            continue
        after = _names_at(runner, args.repo, "HEAD", rel) or frozenset()
        counts[rel] = (len(before), len(after))
        if before - after:
            lost[rel] = before - after
    return lost, counts, changed


def _lost_owners(findings, by_id, codes, lost) -> dict[str, str]:
    """The finding ids charged with a test lost from their file ("*" when no finding names the
    file). A name is excused when its own finding collapsed or rewrote it; every other lost name,
    a kept finding's included, is charged."""
    excused = set()
    for f in findings:
        path, name = _split_test(f["test"])
        kind = by_id.get(f["id"], {}).get("resolution")
        if kind in ("collapsed", "rewritten") and codes[f["id"]] is None:
            excused.add((path, name.rsplit("::", 1)[-1]))
    owners: dict[str, str] = {}
    for rel, names in lost.items():
        if all((rel, n) in excused for n in names):
            continue
        ids = [f["id"] for f in findings if f["test"].partition("::")[0] == rel]
        for owner in ids or ["*"]:
            owners[owner] = "base-test-lost"
    return owners


def _allowed_cover_paths(findings, by_id, codes) -> set[str]:
    paths: set[str] = set()
    for f in findings:
        item = by_id.get(f["id"])
        if item is None or codes[f["id"]] is not None or item["resolution"] != "collapsed":
            continue
        cover = _split_test(item.get("caught_by") or "")
        if cover is not None and _safe_path(cover[0]) and is_test_path(cover[0]):
            paths.add(cover[0])
    return paths


def cmd_resolutions(args, stdin, runner) -> int:
    if not _SHA_RE.match(args.pre_resolution):
        raise _Refusal("invalid-pre-resolution", "the pre-resolution SHA must be 40 lowercase hex digits")
    findings = _load_findings_file(args.findings)
    by_id = _load_resolutions(_read_stdin(stdin, "review-too-large"))
    args.pre_resolution = _resolve_commit(
        runner, args.repo, args.pre_resolution, "pre-resolution-read-failed", "the pre-resolution commit"
    )
    ctx = {"repo": Path(args.repo)}
    lost, ctx["counts"], changed = _resolution_damage(args, runner, findings)
    codes = {f["id"]: _judge(f, by_id.get(f["id"]), ctx) for f in findings}
    allowed = {f["test"].partition("::")[0] for f in findings} | _allowed_cover_paths(findings, by_id, codes)
    outside = [p for p in changed if p not in allowed]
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
            print(f"refused: {_clean_text(rid)} unknown-finding")
    if outside:
        refused.append(("*", "outside-findings"))
        print("refused: * outside-findings")
        print(f"test-value: changed outside the findings: {_clean_text(', '.join(outside))}", file=sys.stderr)
    for _, code in refused:
        print(f"reason-code: {code}", file=sys.stderr)
    return 1 if refused else 0


FINDINGS_HEADING = "## Test-Value Findings"
FINDINGS_COLUMNS = ("Test", "Source", "Category", "Verdict", "Confidence", "Resolution", "Reason")
_FINDINGS_HEADING_RE = re.compile(r"^##\s+Test-Value Findings\s*$", re.IGNORECASE)
SOURCE_MATRIX = "duplicate matrix"
SOURCE_REVIEWER = "reviewer"
SOURCE_TOTAL = "run total"
GROUP_RESOLUTIONS = ("collapsed", "kept", "unresolved")
COUNTED_RESOLUTIONS = ("collapsed", "rewritten", "kept", "unresolved")
LOG_STATES = ("ran", "found-nothing", "did-not-run", "off", "rolled-back")
_TASK_RE = re.compile(r"\A[a-z0-9][a-z0-9._-]{0,199}\Z")
_REFUSED_LINE_RE = re.compile(r"\Arefused: (\S{1,64}) ([a-z][a-z0-9-]{0,63})\Z")
_GROWTH_RE = re.compile(r"\Aadded: ([0-9]{1,9})\nextended: ([0-9]{1,9})\n?\Z")


_GROUP_TOKEN_RE = re.compile(r"\Atask:(\S+) group:([0-9]+)(?: |\Z)")
_FALLBACK_REASON_RE = re.compile(r"\A(?:task:\S+ )?rows not recorded \([a-z0-9-]+\)\Z")


def _is_fallback_row(cells: list[str]) -> bool:
    return not any(cells[2:5]) and cells[5] == "unresolved" and _FALLBACK_REASON_RE.match(cells[6]) is not None



def _row(*cells: str) -> str:
    return "| " + " | ".join(cells) + " |"


def _checked_test_name(name: str) -> str:
    problem = _node_id_problem(name)
    if problem:
        raise _Refusal("invalid-test-name", "a test name " + problem)
    return name


def _section_rows(record: str) -> list[list[str]]:
    sections = _extract_sections(record, _FINDINGS_HEADING_RE)
    if len(sections) > 1:
        raise _Refusal("malformed-record", "the '## Test-Value Findings' section appears more than once")
    rows = []
    for line in (sections[0] if sections else "").splitlines():
        cells = _table_cells(line)
        if cells is None or len(cells) != len(FINDINGS_COLUMNS):
            continue
        if cells[0] == FINDINGS_COLUMNS[0] or all(_SEPARATOR_CELL_RE.match(c) for c in cells):
            continue
        rows.append(cells)
    return rows


def _log_header(args, stdin) -> list[str]:
    return [FINDINGS_HEADING, "", _row(*FINDINGS_COLUMNS), _row(*["---"] * len(FINDINGS_COLUMNS))]


def _log_matrix(args, stdin) -> list[str]:
    if not _TASK_RE.match(args.task):
        raise _Refusal("invalid-task", "the task name is not a lore slug")
    if args.record is not None:
        for cells in _section_rows(_read_file(args.record)):
            if cells[1] == SOURCE_MATRIX and cells[6].split(" ", 1)[0] == "task:" + args.task:
                print("rows: already recorded", file=sys.stderr)
                return []
    obj = _reply_object(_read_stdin(stdin, "input-too-large"), "groups")
    groups = obj.get("groups") if isinstance(obj, dict) and set(obj) == {"groups"} else None
    if not isinstance(groups, list):
        raise _Refusal("invalid-groups", 'the block must be {"groups": [...]}')
    if len(groups) > MAX_FINDINGS:
        raise _Refusal("invalid-groups", f"the block holds {len(groups)} groups; the cap is {MAX_FINDINGS}")
    rows = []
    for number, group in enumerate(groups, 1):
        ok = (
            isinstance(group, dict)
            and {"tests", "resolution"} <= set(group) <= {"tests", "resolution", "reason"}
            and group["resolution"] in GROUP_RESOLUTIONS
            and isinstance(group["tests"], list)
            and group["tests"]
            and all(isinstance(t, str) for t in group["tests"])
            and isinstance(group.get("reason", ""), str)
        )
        if not ok:
            raise _Refusal("invalid-groups", "a group is not {tests, resolution, reason} in the documented shape")
        reason = record_text(group.get("reason", ""))
        if group["resolution"] == "kept" and not reason:
            raise _Refusal("kept-without-reason", "a kept group needs a one-line reason")
        for test in group["tests"]:
            rows.append(
                _row(
                    _checked_test_name(test),
                    SOURCE_MATRIX,
                    "",
                    "",
                    "",
                    group["resolution"],
                    f"task:{args.task} group:{number} {reason}".rstrip(),
                )
            )
    return rows


def _log_review(args, stdin) -> list[str]:
    findings = _load_findings_file(args.findings)
    for f in findings:
        if (
            f.get("category") not in CATEGORIES
            or f.get("verdict") not in VERDICTS
            or f.get("confidence") not in CONFIDENCES
        ):
            raise _Refusal("invalid-findings-file", "a finding lacks a known category, verdict and confidence")
    rolled_back = args.outcome == "rolled-back"
    refusals: dict[str, str] = {}
    by_id: dict[str, dict] = {}
    if rolled_back:
        if args.refused is not None:
            for line in _read_file(args.refused).splitlines():
                m = _REFUSED_LINE_RE.match(line.strip())
                if m:
                    refusals.setdefault(m.group(1), m.group(2))
    else:
        by_id = _load_resolutions(_read_stdin(stdin, "review-too-large"))
        known = {f["id"] for f in findings}
        if any(rid not in known for rid in by_id):
            raise _Refusal("unknown-finding", "the reply resolves a finding the findings file does not hold")
    rows = []
    for f in findings:
        name = _checked_test_name(f["test"])
        if rolled_back:
            resolution, reason = "unresolved", "refused: " + refusals.get(f["id"], refusals.get("*", "rolled-back"))
        else:
            res = by_id.get(f["id"])
            if res is None:
                raise _Refusal("missing-resolution", "a finding has no resolution in the reply")
            resolution, reason = res["resolution"], record_text(res.get("reason") or "")
            if resolution == "kept" and not reason:
                raise _Refusal("kept-without-reason", "a kept resolution needs a one-line reason")
        rows.append(_row(name, SOURCE_REVIEWER, f["category"], f["verdict"], f["confidence"], resolution, reason))
    return rows


def _log_total(args, stdin) -> list[str]:
    if args.code is not None and not _CODE_RE.match(args.code):
        raise _Refusal("invalid-code", "the reason code is not a lowercase hyphenated code")
    growth = _GROWTH_RE.match(_read_file(args.growth))
    if growth is None:
        raise _Refusal("invalid-growth", "the growth file is not the two lines growth prints")
    recorded = _section_rows(_read_file(args.record))
    if any(cells[1] == SOURCE_TOTAL for cells in recorded):
        raise _Refusal("total-already-recorded", "the section already holds a run-total row")
    review = []
    for line in _read_file(args.review_rows).splitlines():
        if not line.strip():
            continue
        cells = _table_cells(line)
        if cells is None or len(cells) != len(FINDINGS_COLUMNS) or cells[1] != SOURCE_REVIEWER:
            raise _Refusal("invalid-review-rows", "the review-rows file holds a line that is not a reviewer row")
        review.append(cells)
    findings = [c for c in [*(c for c in recorded if c[1] == SOURCE_MATRIX), *review] if not _is_fallback_row(c)]
    counts = {kind: sum(1 for c in findings if c[5] == kind) for kind in COUNTED_RESOLUTIONS}
    detail = f"added={growth.group(1)} extended={growth.group(2)} model={record_text(args.model)} state={args.state}"
    if args.code is not None:
        detail += f" code={args.code}"
    total = _row("(run total)", SOURCE_TOTAL, "", "", "", " ".join(f"{k}={v}" for k, v in counts.items()), detail)
    return [total, f"label: craft/test-value={len(findings)}"]


def cmd_log(args, stdin, runner) -> int:
    lines = {"header": _log_header, "matrix": _log_matrix, "review": _log_review, "total": _log_total}[args.mode](
        args, stdin
    )
    for line in lines:
        print(line)
    return 0


LESSON_VAULT_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
MAX_PROPERTY_CHARS = 200
LESSON_TASK_RE = re.compile(r"\Atask/[A-Za-z0-9._-]+\Z")
MAX_LESSON_DIRS = 5
MAX_LESSON_DIR_SEGMENTS = 3
MAX_LESSON_DIRS_LINE = 200
KIND_DUPLICATE_MATRIX = "duplicate matrix"
KIND_LABELS = {
    "redundant": "Redundant",
    "change-receipt": "Change receipt",
    "incidental": "Incidental",
    "inert": "Inert (parser-detectable)",
}
_DIR_SEGMENT_RE = re.compile(r"\A[A-Za-z0-9_.-]{1,64}\Z")
_LESSON_ID_RE = re.compile(r"\Alesson/[a-z0-9][a-z0-9-]{0,199}\Z")
_TITLE_BUDGET = 120
_TITLE_CUT = 100
_TITLE_HASH_CHARS = 12


class _WriteFailed(Exception):
    pass


class _Pattern(NamedTuple):
    title: str
    tier: str
    kind: str
    rows: list
    detail: str | None


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _lesson_title(tier: str, kind: str, row_no: int | None, repo: str, task: str) -> str:
    """The lesson's title: kebab-case, at most _TITLE_BUDGET characters, deterministic on the full key.

    The readable slug is cut to _TITLE_CUT characters and given a hash of the full key (tier, kind,
    row, repo, task id). The hash keeps two keys whose slugs coincide (the slug maps "/" and "."
    to "-", so "acme/my.repo" and "acme/my-repo" read alike) or differ only past the cut apart,
    and the cut keeps a long repo or parent id from reaching lore's filesystem name limit or the
    lesson-id check. The title is already lore's own slug of itself.
    """
    if tier == "kept":
        slug = f"test-value-{_slug(kind)}-kept-row-{row_no}-{_slug(repo)}-{_slug(task)}"
    else:
        slug = f"test-value-{_slug(kind)}-recurring-{_slug(repo)}-{_slug(task)}"
    key = "\0".join([tier, kind, str(row_no), repo, task])
    digest = hashlib.sha256(key.encode()).hexdigest()[:_TITLE_HASH_CHARS]
    return f"{slug[:_TITLE_CUT].rstrip('-')}-{digest}"


def _row_kind(cells: list[str]) -> str | None:
    if cells[1] == SOURCE_MATRIX:
        return KIND_DUPLICATE_MATRIX
    if cells[1] == SOURCE_REVIEWER and cells[2] in CATEGORIES:
        return cells[2]
    return None


def _read_kept(path: str, rows: list[list[str]]) -> list[tuple[int, str]]:
    def invalid(why: str) -> _Refusal:
        return _Refusal("invalid-kept", "the --kept file " + why)

    try:
        entries = json.loads(_read_file(path))
    except (ValueError, RecursionError) as e:
        raise invalid("is not JSON") from e
    if not isinstance(entries, list):
        raise invalid("must be a JSON list of {row, property}")
    kept: list[tuple[int, str]] = []
    for entry in entries:
        if not (isinstance(entry, dict) and set(entry) == {"row", "property"}):
            raise invalid("holds an entry that is not {row, property}")
        row, prop = entry["row"], entry["property"]
        if not (isinstance(row, int) and not isinstance(row, bool) and 1 <= row <= len(rows)):
            raise invalid("names a row that is not in the findings section")
        cells = rows[row - 1]
        if cells[5] != "kept" or _row_kind(cells) is None or _is_fallback_row(cells):
            raise invalid("names a row that is not a kept finding")
        if any(r == row for r, _ in kept):
            raise invalid("names a row twice")
        one_line = isinstance(prop, str) and "\n" not in prop and "\r" not in prop
        if not isinstance(prop, str) or not prop.strip() or len(prop) > MAX_PROPERTY_CHARS or not one_line:
            raise invalid(f"holds a property that is not one line of 1 to {MAX_PROPERTY_CHARS} characters")
        if not _credential_free(prop):
            raise invalid("holds a property that looks like a credential")
        kept.append((row, record_text(prop)))
    return kept


def _catalogue_summaries(runner) -> dict[str, str]:
    try:
        text = _read_catalogue(runner).decode("utf-8", errors="replace")
    except _Refusal:
        return {}
    found = {}
    for kind, label in KIND_LABELS.items():
        m = re.search(r"^\*\*" + re.escape(label) + r"\.\*\*\s+(.+?[.!?])(?=\s|$)", text, re.MULTILINE)
        if m:
            found[kind] = record_text(m.group(1))
    return found


def _judged_dirs(rows: list[list[str]]) -> list[str]:
    dirs = set()
    for cells in rows:
        directory = cells[0].split("::", 1)[0].rpartition("/")[0]
        segments = directory.split("/")
        if directory and all(_DIR_SEGMENT_RE.match(s) and ".." not in s and s != "." for s in segments):
            dirs.add("/".join(segments[:MAX_LESSON_DIR_SEGMENTS]))
    return sorted(dirs)[:MAX_LESSON_DIRS]


def _tally(values, names) -> str:
    return " ".join(f"{n}={sum(1 for v in values if v == n)}" for n in names)


def _lesson_body(pattern: _Pattern, repo: str, task: str, summary: str | None) -> str:
    rows = pattern.rows
    lines = []
    if pattern.detail is not None:
        lines.append(f"- Property: {pattern.detail}")
    if summary:
        lines.append(f"- Summary: {summary}")
    lines.append(f"- Kind: {pattern.kind}")
    if pattern.tier == "kept":
        lines.append("- Pattern: kept for a repo property")
    else:
        lines.append("- Pattern: recurring kind")
    lines += [f"- Repo: {repo}", f"- Parent task: {task}", f"- Rows: {len(rows)}"]
    lines.append("- Resolutions: " + _tally([c[5] for c in rows], COUNTED_RESOLUTIONS))
    if any(c[3] for c in rows):
        lines.append("- Verdicts: " + _tally([c[3] for c in rows], VERDICTS))
    dirs = _judged_dirs(rows)
    if dirs:
        lines.append(("- Judged directories: " + ", ".join(dirs))[:MAX_LESSON_DIRS_LINE])
    return "\n".join(lines) + "\n"


def _recurring_kinds(findings) -> dict[str, list]:
    """The findings rows grouped by kind, keeping only the kinds with two or more rows."""
    by_kind: dict[str, list] = {}
    for _, cells in findings:
        by_kind.setdefault(_row_kind(cells), []).append(cells)
    return {kind: rows for kind, rows in by_kind.items() if _occurrences(kind, findings) >= 2}


def _occurrences(kind: str, findings) -> int:
    """How many times a kind came up: one per row, except a duplicate-matrix group counts once.

    The matrix writes one row per test of a duplicate group. A row whose Reason cell starts
    "task:<task> group:<n>" belongs to the group (task, n), and each distinct pair counts once. A row
    without that token keeps the older reading: a run of adjacent rows sharing a resolution and reason is
    one group. An older row whose free-text reason happens to begin "task:<task> group:<digits>" followed by
    a space or the end reads exactly like a token row, and counts as that (task, group) pair, not by adjacency.
    """
    rows = [(i, c) for i, c in findings if _row_kind(c) == kind]
    if kind != KIND_DUPLICATE_MATRIX:
        return len(rows)
    tokens: set[tuple[str, str]] = set()
    groups, last = 0, None
    for i, cells in rows:
        token = _GROUP_TOKEN_RE.match(cells[6])
        if token:
            tokens.add(token.groups())
            continue
        if last is None or last[0] != i - 1 or last[1][5:] != cells[5:]:
            groups += 1
        last = (i, cells)
    return groups + len(tokens)


def _lesson_patterns(recurring, findings, kept, repo: str, task: str) -> list[_Pattern]:
    patterns = [
        _Pattern(_lesson_title("recurring", kind, None, repo, task), "recurring", kind, rows, None)
        for kind, rows in recurring.items()
    ]
    for row_no, prop in kept:
        cells = dict(findings)[row_no]
        kind = _row_kind(cells)
        title = _lesson_title("kept", kind, row_no, repo, task)
        patterns.append(_Pattern(title, "kept", kind, [cells], prop))
    return patterns


def _existing_lesson(lore, vault: str, pattern: _Pattern, repo: str) -> bool:
    try:
        done = lore(["record", "show", f"lesson/{pattern.title}", "--vault", vault, "--json"], None)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise _WriteFailed from e
    if done.returncode != 0:
        if "record not found" in done.stderr:
            return False
        raise _WriteFailed
    try:
        labels = json.loads(done.stdout)["sidecar"]["labels"]
    except (ValueError, KeyError, TypeError) as e:
        raise _WriteFailed from e
    return labels.get("craft/dispatch-lesson") == "test-value" and labels.get("craft/repo") == repo


def _create_lesson(lore, vault: str, pattern: _Pattern, repo: str, body: str) -> str:
    argv = ["record", "create", "--kind", "lesson", "--title", pattern.title, "--vault", vault]
    for label in ("craft/dispatch-lesson=test-value", f"craft/repo={repo}", f"craft/test-value-lesson={pattern.tier}"):
        argv += ["--label", label]
    try:
        done = lore(argv, body)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise _WriteFailed from e
    lines = done.stdout.strip().splitlines()
    if done.returncode != 0 or not lines or not _LESSON_ID_RE.match(lines[0]):
        raise _WriteFailed
    return lines[0]


def cmd_lessons_write(args, stdin, runner) -> int:
    if not LESSON_TASK_RE.match(args.task):
        raise _Refusal(
            "invalid-task", "--task must be task/<id> with an id of letters, digits, dot, underscore or hyphen"
        )
    if not LESSON_VAULT_RE.match(args.vault):
        raise _Refusal("invalid-vault", "the vault name is not a plain vault name")
    record = _read_file(args.record)
    rows = _section_rows(record)
    findings = [(i, c) for i, c in enumerate(rows, 1) if _row_kind(c) is not None and not _is_fallback_row(c)]
    kept = _read_kept(args.kept, rows) if args.kept else []
    recurring = _recurring_kinds(findings)
    if not kept and not recurring:
        print("lessons-written: 0")
        return 0
    repo = origin_repo(runner, args.repo)
    if repo is None:
        print("lessons-written: 0")
        print("reason-code: no-origin", file=sys.stderr)
        return 0
    task = args.task
    patterns = _lesson_patterns(recurring, findings, kept, repo, task)
    needs_summaries = any(p.tier == "recurring" and p.kind in KIND_LABELS for p in patterns)
    summaries = _catalogue_summaries(runner) if needs_summaries else {}
    written: list[str] = []
    skipped = 0
    try:
        for pattern in patterns:
            if _existing_lesson(args.lore, args.vault, pattern, repo):
                skipped += 1
                continue
            summary = summaries.get(pattern.kind) if pattern.tier == "recurring" else None
            body = _lesson_body(pattern, repo, task, summary)
            written.append(_create_lesson(args.lore, args.vault, pattern, repo, body))
    except _WriteFailed:
        print("lessons-written: write-failed")
        print(f"written-before-failure: {len(written)}")
        for rid in written:
            print(f"lesson: {rid}")
        print("reason-code: write-failed", file=sys.stderr)
        return 0
    print(f"lessons-written: {len(written)}")
    for rid in written:
        print(f"lesson: {rid}")
    print(f"lessons-skipped: {skipped}")
    return 0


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
    p = sub.add_parser("repo")
    p.add_argument("--repo", default=".")
    p.set_defaults(fn=cmd_repo)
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
    p = lessons.add_parser("write")
    p.add_argument("--record", required=True)
    p.add_argument("--task", required=True)
    p.add_argument("--vault", required=True)
    p.add_argument("--kept")
    p.add_argument("--repo", default=".")
    p.set_defaults(fn=cmd_lessons_write)
    for name, fn, extra in (("review-inputs", cmd_review_inputs, ("--out",)), ("growth", cmd_growth, ())):
        p = sub.add_parser(name)
        for flag in ("--base", "--head", "--changed", *extra):
            p.add_argument(flag, required=True)
        p.add_argument("--repo", default=".")
        p.set_defaults(fn=fn)
    p = sub.add_parser("advisory")
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--findings")
    mode.add_argument("--did-not-run")
    mode.add_argument("--no-tests-changed", action="store_true")
    p.add_argument("--candidate", action="store_true")
    p.set_defaults(fn=cmd_advisory)
    p = sub.add_parser("resolutions")
    for flag in ("--findings", "--repo", "--pre-resolution"):
        p.add_argument(flag, required=True)
    p.set_defaults(fn=cmd_resolutions)
    log = sub.add_parser("log").add_subparsers(dest="mode", required=True)
    log.add_parser("header").set_defaults(fn=cmd_log)
    p = log.add_parser("matrix")
    p.add_argument("--task", required=True)
    p.add_argument("--record")
    p.set_defaults(fn=cmd_log)
    p = log.add_parser("review")
    p.add_argument("--findings", required=True)
    p.add_argument("--outcome", required=True, choices=("accepted", "rolled-back"))
    p.add_argument("--refused")
    p.set_defaults(fn=cmd_log)
    p = log.add_parser("total")
    for flag in ("--record", "--review-rows", "--growth", "--model"):
        p.add_argument(flag, required=True)
    p.add_argument("--state", required=True, choices=LOG_STATES)
    p.add_argument("--code")
    p.set_defaults(fn=cmd_log)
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
