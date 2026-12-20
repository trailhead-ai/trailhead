#!/usr/bin/env python3
"""curation.py — the deterministic half of a chunked, resumable curation backlog.

A lore vault's active lessons and decisions drift: duplicates, rulings that were overtaken, lessons
that are really decisions. Curating them is judgement work done by agents, in chunks small enough to
finish, so that any account can resume it. This helper does everything in that flow that needs no
judgement: it chunks the reading pass, records each reader's one-line digests on the records, groups
the digested records into a backlog of lore tasks, hands out the groups one at a time, records each
outcome and closes a group.

Usage:
    curation.py unread  --vault V --limit N
    curation.py digest  --vault V < reader-reply
    curation.py plan    --vault V [--group-size 100]
    curation.py next    --vault V
    curation.py outcome --vault V --task <group-task> --member <kind>/<name> --outcome <outcome>
    curation.py close   --vault V --task <group-task>
    curation.py export  --vault V --out <dir> (--unread --limit N | --task <group-task>)

Corpus. The corpus is the records of ONE vault (--vault, which must be a configured vault) of kind lesson or
decision whose status is active (a lesson with status conditional counts too). Membership, labels, annotations
and related edges all come from "lore search --json --with-sidecar" (plus --with-body where a body is needed:
export and the group tasks), paged SEARCH_PAGE hits at a time until the result set is exhausted, the hits of
other vaults dropped, so reading the whole corpus costs total/SEARCH_PAGE lore calls, not one per record; one
record is read with "lore record show --json" only where a single task is wanted. Progress lives on the
records, as the annotation craft/decision-point: a record without one is unread, so the pass resumes from any
account and needs no state file. The task vocabulary used is lore's: open, in-progress, done (a backlog is
"live" while its parent has any status other than done, dropped or superseded).

Security posture. Every input is untrusted: a reader's reply is model output that read record text, and
record text, titles and annotations are data another agent wrote. Nothing here executes an input. All
vault access goes through the lore CLI through an injected runner, every write passes --vault <name>
explicitly, and every record id or name that came from the vault or the command line is shape-checked
(^[a-z0-9][a-z0-9._-]*$ for names; kind in lesson or decision, or the target kinds an outcome names)
before it reaches an argv. Free text (a decision point) is flattened to one line, stripped of control
characters, run through the credential scrub and capped at MAX_TEXT_CHARS; text that lands in a task
body goes through record_text, which also neutralises Markdown links, images, bare URLs and angle
brackets. A refusal prints "reason-code: <code>" on stderr and exits 2. Stdin is capped at
MAX_STDIN_BYTES. export is the one place record bodies are copied as-is: they are data the reading
agents treat as untrusted, and the scrub is not applied there.

unread prints one "record: <kind>/<name>" line per corpus record with no craft/decision-point, ordered by
kind then name, at most --limit of them, then "remaining: <total unread>".

digest reads a reader's reply holding exactly one fenced json block
{"digests": [{"id": "lesson/<name>", "decision_point": "<one line>", "area": "<area>"|null}]} and
validates each entry: the id's shape, that the record is in the corpus, a non-empty decision point
(cleaned as above), and that a given area is an existing area record of the vault (else it is treated as
null and counted). A valid entry is written with "lore record update <id> --vault V --annotation
craft/decision-point=<text>" and, when the area is set and not already a related area, "--related
area=<area>". It prints "digested: <n>", "unknown-area: <n>", "rejected: <n>" and one "rejected:
<id-or-position> <reason>" per rejection (the 1-based position when the id has no safe shape). A reply
that is not exactly one well-formed block refuses with nothing written: empty-review, no-digests-block,
multiple-digests-blocks, invalid-json, invalid-digests.

plan refuses while any corpus record lacks a decision point (unread-remaining) or while the vault holds a
live backlog parent labelled craft/curation=backlog (backlog-exists). Records are put in buckets, in this
priority order: one bucket per craft/dispatch-lesson label value (lessons carrying it; the test-value
bucket is split per craft/repo label value, one bucket per repo, and a test-value lesson with no valid
repo label goes to the "test-value (no repo)" bucket, because a merge across repos is never allowed for
those lessons), then all other lessons, then decisions. Within a bucket, records are clustered by
content: each decision point is normalised (lowercased, split on non-alphanumerics, stopwords and
tokens under 3 characters dropped, a crude suffix stem) and two records whose token sets have Jaccard
similarity >= CLUSTER_THRESHOLD are united (union-find, so similarity is transitive). A cluster larger
than --group-size is split by area (the first related area, else "none") and then by name order, into
pieces of at most --group-size: this is the one place a cluster is split. Clusters are packed into
groups of at most --group-size records, never splitting a cluster (next-fit, in order of dominant area,
then size descending, so records of one area stay together where possible); a group holds records of one bucket only.
The backlog is one parent task "Curation backlog: <V>" (label craft/curation=backlog) and one child task
per group (--parent the parent, label craft/curation=group, annotation craft/curation-order=<NNN>),
titled "Curation group <NNN> of <V>: <bucket> — <top areas>". A child body has a "## Members" section of
"### Cluster <k>" headings each followed by "- <kind>/<name> — <decision point>" lines, and an empty
"## Outcomes" section; the parent body holds the counts per bucket and the group list. If a write fails
midway, the parent is dropped so the next plan is not blocked. It prints "groups: <n>", "records: <n>"
and "parent: task/<name>". Refusals: unread-remaining, backlog-exists, empty-corpus, lore-failed.

next prints the group in progress, else claims the lowest-order open group (status in-progress) and
prints it: "group: task/<name>", then per cluster "cluster: <k>" and per member "member: <kind>/<name>",
a member no longer in the corpus or already carrying an outcome line printing instead as "skip:
<kind>/<name> <gone|done>". When no group is open or in progress it prints "backlog: complete" and "next:
rewrite area profiles for <V>"; with no backlog at all it refuses (no-backlog).

outcome appends exactly one "- <kind>/<name>: <outcome>" line under "## Outcomes" of the group task,
as a unified diff piped to "lore record update --diff" so a concurrent write to the task is never
clobbered (a stale hunk fails and refuses as lore-failed). An outcome is keep, retired, rewritten,
merged:<kind>/<survivor> or converted:<kind>/<name>. Refusals: invalid-member, invalid-outcome,
not-a-group, member-not-in-group, outcome-exists.

close refuses (outcomes-missing, one "missing: <id>" line each on stderr) unless every member that still
exists has an outcome line; otherwise it appends "## Counts" (kept, retired, merged, rewritten, converted,
gone — a member with no outcome that left the corpus) and sets the task done, then prints the counts and
what next would claim ("next: task/<name>" or "backlog: complete" and the area-profile line), without
claiming it. A closed group refuses (already-closed).

export writes one file per record to --out, <kind>__<name>.json, holding id, title, status, labels,
annotations, related, related_files and body as lore record show --json gave them, so an agent that can
run neither lore nor a shell can read them, plus index.json {"vault", "records", "areas": [{"name",
"title"}]}. --unread selects what unread would print; --task selects the group's members that still
exist and have no outcome. With --task it also writes neighbours/<kind>__<name>.json for corpus records
outside the group whose decision point has Jaccard similarity >= NEIGHBOUR_THRESHOLD with a member's,
at most NEIGHBOUR_LIMIT per member, best first, and index.json gains "clusters": [{"cluster", "members",
"neighbours"}] taken from the group's Members section. --out must not exist or be an empty directory
(out-not-empty); it is created mode 0700 and nothing is written outside it. It prints "exported: <n>"
and "dir: <dir>". The refusals of every subcommand also include usage, unknown-vault, lore-failed.
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import subprocess
import sys
import unicodedata
from collections import Counter
from pathlib import Path
from typing import NamedTuple

CLUSTER_THRESHOLD = 0.5
NEIGHBOUR_THRESHOLD = 0.3
NEIGHBOUR_LIMIT = 5
SEARCH_PAGE = 200
DEFAULT_GROUP_SIZE = 100
MAX_GROUP_SIZE = 1000

DECISION_POINT = "craft/decision-point"
KINDS = ("lesson", "decision")
OUTCOME_TARGET_KINDS = ("lesson", "decision", "adr", "spec")
LIVE_TASK_EXCLUDED = ("done", "dropped", "superseded")
OPEN_STATUSES = ("open", "ready")

_NAME_RE = re.compile(r"\A[a-z0-9][a-z0-9._-]*\Z")
_LABEL_VALUE_RE = re.compile(r"\A[a-z0-9-]+\Z")
_VAULT_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
_HIT_RE = re.compile(r"/([a-z]+)/([a-z0-9][a-z0-9._-]*)\Z")
_MEMBER_LINE_RE = re.compile(r"^- ((?:lesson|decision)/[a-z0-9][a-z0-9._-]*) — ")
_OUTCOME_LINE_RE = re.compile(r"^- ((?:lesson|decision)/[a-z0-9][a-z0-9._-]*): (\S+)$")
_CLUSTER_RE = re.compile(r"^### Cluster (\d+)\s*$")
_SIMPLE_OUTCOMES = ("keep", "retired", "rewritten")
_COUNT_KEYS = ("kept", "retired", "merged", "rewritten", "converted", "gone")
_STOPWORDS = frozenset(
    "the and for are but not you all can has was with that this from use when then than into over its "
    "they will have should must does any also each only more most some such just".split()
)

NO_REPO_BUCKET = "test-value (no repo)"

MAX_STDIN_BYTES = 256 * 1024
MAX_TEXT_CHARS = 300
LORE_TIMEOUT_SECONDS = 60

_FORMAT_CHARS = "".join(chr(c) for c in range(sys.maxunicode + 1) if unicodedata.category(chr(c)) == "Cf")
_CONTROL_RE = re.compile(
    "[\x00-\x1f\x7f-\x9f\N{LINE SEPARATOR}\N{PARAGRAPH SEPARATOR}\N{COMBINING GRAPHEME JOINER}"
    + re.escape(_FORMAT_CHARS)
    + "]"
)
_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})\s*([^\s`]*)\s*$")
_REPO_RE = re.compile(r"\A[A-Za-z0-9._-]{1,100}/[A-Za-z0-9._-]{1,100}\Z")


# --- input hygiene ------------------------------------------------------------------------------------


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


def checked_repo(value: str) -> str:
    """A repo label's "<owner>/<name>" of letters, digits, ".", "_" and "-", else unsafe-repo."""
    owner, _, name = value.partition("/")
    if not _REPO_RE.match(value) or ".." in value or "." in (owner, name):
        raise _Refusal("unsafe-repo", "the value does not name a safe <owner>/<name>")
    return value


# The credential scrub: the pattern list _shared/security.md states, as code.
#
# The qualifier stretch between a keyword and its separator is bounded at 64
# characters (the arrow pattern's bound too): an unbounded stretch ran
# quadratic on repeated keywords ("token" x 10,000 took about 19 s). A
# compound key name carrying more than 64 characters after the keyword is the
# documented edge this pattern no longer matches; every realistic name
# (AWS_SECRET_ACCESS_KEY, API_KEY_ID, SECRET_KEY) is far inside it.
# `/` is in the base64 alphabet, so the high-entropy pattern also matches a long
# file path such as tools/craft/plugins/craft/scripts/ (the match stops at the
# first `.`, `-` or `_`). A match with at least two `/` whose parts are each
# lowercase letters alone, except that the last part may be letters of either
# case (a file name such as SKILL.md or DashboardViewer.tsx), is a path and is
# left as it is. Every secret format this list covers has digits, or capitals
# spread through it; a random 32-byte base64 token puts its first two slashes
# after runs of lowercase letters alone, and has no digit, `+` or `/` after
# them, far too rarely to matter.
_HIGH_ENTROPY_BASE64 = re.compile(r"\b[A-Za-z0-9+/]{32,}={0,2}\b")
_LOWERCASE_PATH_RE = re.compile(r"/?[a-z]+(?:/[a-z]+)+/[A-Za-z]+/?")

_CREDENTIAL_PATTERNS = [
    re.compile(
        r"(?i)(secret|token|passwd|password|api[_-]?key)[A-Za-z0-9_-]{0,64}['\"]?"
        r"(?:\s*=>\s*(?:\"[^\"]*\"|'[^']*'|\S+)"
        r"|\s{0,8}->\s{0,8}(?:\"[^\"]*\"|'[^']*'|(?=\S{6})(?=[^\s\d]{0,63}\d)\S+))"
    ),
    re.compile(
        r"(?i)(secret|token|passwd|password|api[_-]?key)[A-Za-z0-9_-]{0,64}['\"]?\s*[=:]\s*"
        r"(?:\"[^\"]*\"|'[^']*'|\S+)"
    ),
    re.compile(
        r"(?i)\b(xoxe(?:\.xox[a-z])?-[A-Za-z0-9-]{20,}|(?:sk|rk)_test_[A-Za-z0-9]{16,}|"
        r"whsec_[A-Za-z0-9]{24,}|(?-i:ASIA[0-9A-Z]{16}))(?:\b|(?<=\.))"
    ),
    re.compile(
        r"(?i)\b(AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{36}|gho_[A-Za-z0-9]{36}|"
        r"glpat-[A-Za-z0-9_-]{20}|xox[baprs]-[A-Za-z0-9-]+|(?:sk|rk)_live_[A-Za-z0-9]+|"
        r"AIza[0-9A-Za-z_-]{35}|sk-[A-Za-z0-9_-]{32,}|github_pat_[A-Za-z0-9]{22}_[A-Za-z0-9]{59}|gh[sur]_[A-Za-z0-9]{36}|np[m]_[A-Za-z0-9]{36}|xapp-[0-9]-[A-Za-z0-9-]+|eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*)(?:\b|(?<=\.))"
    ),
    re.compile(r"[a-z][a-z0-9+.-]*://[^/\s:@]+:[^/\s@]+@"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-+/=~]+"),
    re.compile(r"(?i)api[_-]?key['\"]?\s*[:=]\s*['\"]?[A-Za-z0-9._\-]{16,}"),
    re.compile(r"(?i)authorization['\"]?\s*[:=]\s*basic\s+\S+"),
    re.compile(
        r"(?i)(?<!-)--(?=[A-Za-z0-9_-]{0,255}?(?:secret|token|passwd|password|api[_-]?key))[A-Za-z0-9_-]{0,1024}+\s+\S+"
    ),
    re.compile(r"(?i)\b(password|passwd|passphrase)\s+(is|was)\s+\S+"),
    _HIGH_ENTROPY_BASE64,
    re.compile(r"\b[A-Fa-f0-9]{40,}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
]

# A control byte, or the visible escaped form of one (`\xHH`, `\uHHHH`, `\UHHHHHHHH`), can split a
# fixed-format secret's match and hide it from the patterns above. The scrub decides on a view with
# both removed; each escape alternative is fixed-width, so a hex digit right after a genuine escape
# is never swallowed into it.
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_ESCAPED_CONTROL_CHAR_RE = re.compile(
    r"\\x[0-9a-fA-F]{2}|\\u[0-9a-fA-F]{4}|\\U[0-9a-fA-F]{8}"
)


def _apply_credential_patterns(text: str) -> str:
    for pattern in _CREDENTIAL_PATTERNS:
        text = pattern.sub(_redacted_unless_a_path if pattern is _HIGH_ENTROPY_BASE64 else "[redacted]", text)
    return text


def _redacted_unless_a_path(match: re.Match) -> str:
    return match.group(0) if _LOWERCASE_PATH_RE.fullmatch(match.group(0)) else "[redacted]"


def scrub_credential_shaped(text: str) -> str:
    """Redact every credential-shaped span in `text`. The match *decision* is
    made against a collapsed view with every raw control byte and every
    already-escaped `\\xNN` sequence removed — never against `text` itself —
    so a control byte (raw or pre-neutralized) cannot split a fixed-format
    secret's match and dodge the scrub by hiding the split from it. Only when
    that collapsed view actually contains a credential-shaped match does this
    return the collapsed, scrubbed result in place of `text`; otherwise `text`
    is scrubbed and returned unchanged in shape."""
    collapsed = _ESCAPED_CONTROL_CHAR_RE.sub("", _CONTROL_CHAR_RE.sub("", text))
    if collapsed != text:
        scrubbed_collapsed = _apply_credential_patterns(collapsed)
        if scrubbed_collapsed != collapsed:
            return scrubbed_collapsed
    return _apply_credential_patterns(text)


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
        if len(cells) >= 3 and _VAULT_RE.match(cells[0]):
            names[cells[2]] = cells[0]
    return names


def _refuse(code: str, message: str) -> _Refusal:
    return _Refusal(code, message)


def _emit_refusal(refusal: _Refusal) -> None:
    print(f"curation: {refusal}", file=sys.stderr)
    print(f"reason-code: {refusal.code}", file=sys.stderr)


# --- lore access --------------------------------------------------------------------------------------


def _lore_run(lore, argv: list[str], stdin: str | None = None) -> subprocess.CompletedProcess:
    try:
        done = lore(argv, stdin)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise _refuse("lore-failed", "lore did not answer") from e
    return done


def _lore_write(lore, argv: list[str], stdin: str | None = None) -> str:
    done = _lore_run(lore, argv, stdin)
    if done.returncode != 0:
        raise _refuse("lore-failed", f"lore refused: {argv[0]} {argv[1]}")
    return done.stdout


def _created_id(out: str, kind: str) -> str:
    first = out.splitlines()[0] if out.strip() else ""
    kind_, _, name = first.partition("/")
    if kind_ != kind or not _NAME_RE.match(name):
        raise _refuse("lore-failed", "lore did not name the record it created")
    return name


class Vault(NamedTuple):
    name: str
    path: str


def _vault(lore, name: str) -> Vault:
    if not _VAULT_RE.match(name):
        raise _refuse("usage", "the vault name has an unsafe shape")
    for path, vname in _vault_names_by_path(lore).items():
        if vname == name:
            return Vault(name, path)
    raise _refuse("unknown-vault", "no configured vault has that name")


class Hit(NamedTuple):
    kind: str
    name: str
    status: str
    title: str

    @property
    def id(self) -> str:
        return f"{self.kind}/{self.name}"


def _walk(lore, vault: Vault, query: str, extra: tuple[str, ...] = ()) -> list[tuple[Hit, dict]]:
    """Every hit of `query` in `vault` with its raw hit object, paged SEARCH_PAGE at a time, so reading a
    whole corpus costs total/SEARCH_PAGE lore calls however many records it holds."""
    hits: list[tuple[Hit, dict]] = []
    offset = 0
    while True:
        argv = ["search", "--json", *extra, "--limit", str(SEARCH_PAGE), "--offset", str(offset), query]
        data = _lore_json(lore, argv)
        page = data.get("hits")
        total = data.get("total")
        if not isinstance(page, list) or not isinstance(total, int):
            raise _refuse("lore-failed", "lore returned an unreadable search page")
        for hit in page:
            if not isinstance(hit, dict) or hit.get("vault") != vault.path:
                continue
            ident = hit.get("id")
            m = _HIT_RE.search(ident) if isinstance(ident, str) else None
            if m is None or m.group(1) != hit.get("kind"):
                continue
            hits.append((Hit(m.group(1), m.group(2), str(hit.get("status") or ""), str(hit.get("title") or "")), hit))
        offset += len(page)
        if not page or offset >= total:
            return hits


def _search(lore, vault: Vault, query: str) -> list[Hit]:
    return [hit for hit, _ in _walk(lore, vault, query)]


def _corpus_hits(lore, vault: Vault) -> list[Hit]:
    found = [h for kind in KINDS for h in _search(lore, vault, f"kind:{kind}") if h.kind == kind]
    return sorted((h for h in found if h.status in ("active", "conditional")), key=lambda h: (h.kind, h.name))


class Rec(NamedTuple):
    kind: str
    name: str
    status: str
    title: str
    labels: dict
    annotations: dict
    related: dict
    related_files: list
    body: str

    @property
    def id(self) -> str:
        return f"{self.kind}/{self.name}"

    @property
    def decision_point(self) -> str:
        value = self.annotations.get(DECISION_POINT)
        return value.strip() if isinstance(value, str) else ""

    @property
    def area(self) -> str:
        areas = self.related.get("area")
        first = areas[0] if isinstance(areas, list) and areas else None
        return first if isinstance(first, str) and _NAME_RE.match(first) else "none"


def _str_map(value) -> dict:
    return {str(k): v for k, v in value.items()} if isinstance(value, dict) else {}


def _show(lore, vault: Vault, kind: str, name: str) -> Rec:
    data = _lore_json(lore, ["record", "show", "--json", "--vault", vault.name, f"{kind}/{name}"])
    return _rec(kind, name, data)


def _rec(kind: str, name: str, data: dict) -> Rec:
    side = data.get("sidecar")
    if not isinstance(side, dict):
        raise _refuse("lore-failed", "lore returned an unreadable record")
    files = side.get("related-files-or-folders")
    body = data.get("body")
    return Rec(
        kind, name, str(side.get("status") or ""), str(side.get("title") or ""),
        _str_map(side.get("labels")), _str_map(side.get("annotations")), _str_map(side.get("related")),
        [f for f in files if isinstance(f, str)] if isinstance(files, list) else [],
        body if isinstance(body, str) else "",
    )


def _records(lore, vault: Vault, query: str, with_body: bool = False) -> list[Rec]:
    extra = ("--with-sidecar", "--with-body") if with_body else ("--with-sidecar",)
    return [_rec(h.kind, h.name, raw) for h, raw in _walk(lore, vault, query, extra)]


def _corpus(lore, vault: Vault, with_body: bool = False) -> list[Rec]:
    found = [r for kind in KINDS for r in _records(lore, vault, f"kind:{kind}", with_body) if r.kind == kind]
    live = (r for r in found if r.status in ("active", "conditional"))
    return sorted(live, key=lambda r: (r.kind, r.name))


def _unread(corpus: list[Rec]) -> list[Rec]:
    return [r for r in corpus if not r.decision_point]


def _areas(lore, vault: Vault) -> list[Hit]:
    return sorted(_search(lore, vault, "kind:area"), key=lambda h: h.name)


# --- text ---------------------------------------------------------------------------------------------

_TOKEN_SPLIT_RE = re.compile(r"[^a-z0-9]+")


def _stem(token: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if token.endswith(suffix) and len(token) - len(suffix) >= 3:
            return token[: -len(suffix)]
    return token


def tokens(text: str) -> frozenset[str]:
    words = (w for w in _TOKEN_SPLIT_RE.split(text.lower()) if len(w) >= 3 and w not in _STOPWORDS)
    return frozenset(_stem(w) for w in words)


def jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    union = len(a | b)
    return len(a & b) / union if union else 0.0


# --- unread -------------------------------------------------------------------------------------------


def _positive_int(value: str) -> int:
    try:
        n = int(value)
    except ValueError:
        raise _refuse("usage", "expected an integer") from None
    if n < 1 or n > 100000:
        raise _refuse("usage", "expected an integer from 1 to 100000")
    return n


def cmd_unread(args, stdin) -> int:
    vault = _vault(args.lore, args.vault)
    unread = _unread(_corpus(args.lore, vault))
    for rec in unread[: args.limit]:
        print(f"record: {rec.id}")
    print(f"remaining: {len(unread)}")
    return 0


# --- digest -------------------------------------------------------------------------------------------


def _safe_id(value) -> tuple[str, str] | None:
    if not isinstance(value, str):
        return None
    kind, _, name = value.partition("/")
    return (kind, name) if kind in KINDS and _NAME_RE.match(name) else None


def cmd_digest(args, stdin) -> int:
    vault = _vault(args.lore, args.vault)
    obj = _reply_object(_read_stdin(stdin, "empty-review"), "digests")
    entries = obj.get("digests") if isinstance(obj, dict) else None
    if not isinstance(entries, list):
        raise _refuse("invalid-digests", 'the block is not {"digests": [...]}')
    corpus = {r.id: r for r in _corpus(args.lore, vault)}
    areas = {h.name for h in _areas(args.lore, vault)}
    digested = unknown_area = 0
    rejected: list[str] = []
    seen: set[str] = set()
    for position, entry in enumerate(entries, 1):
        ident = entry.get("id") if isinstance(entry, dict) else None
        key = ident if _safe_id(ident) else str(position)

        def reject(reason: str) -> None:
            rejected.append(f"rejected: {key} {reason}")

        if not isinstance(entry, dict):
            reject("not-an-object")
        elif _safe_id(ident) is None:
            reject("invalid-id")
        elif ident in seen:
            reject("duplicate-id")
        elif ident not in corpus:
            reject("not-in-corpus")
        else:
            text = _clean_text(entry.get("decision_point") if isinstance(entry.get("decision_point"), str) else "")
            area = entry.get("area")
            if not text:
                reject("empty-decision-point")
                continue
            seen.add(ident)
            argv = ["record", "update", ident, "--vault", vault.name, "--annotation", f"{DECISION_POINT}={text}"]
            if isinstance(area, str) and area:
                if area in areas:
                    if area not in (corpus[ident].related.get("area") or []):
                        argv += ["--related", f"area={area}"]
                else:
                    unknown_area += 1
            digested += 1
            _lore_write(args.lore, argv)
    print(f"digested: {digested}")
    print(f"unknown-area: {unknown_area}")
    print(f"rejected: {len(rejected)}")
    for line in rejected:
        print(line)
    return 0


# --- plan ---------------------------------------------------------------------------------------------


def _cluster(records: list[Rec]) -> list[list[Rec]]:
    toks = [tokens(r.decision_point) for r in records]
    parent = list(range(len(records)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(records)):
        for j in range(i + 1, len(records)):
            if jaccard(toks[i], toks[j]) >= CLUSTER_THRESHOLD:
                parent[find(j)] = find(i)
    groups: dict[int, list[Rec]] = {}
    for i, rec in enumerate(records):
        groups.setdefault(find(i), []).append(rec)
    return list(groups.values())


def _split(cluster: list[Rec], size: int) -> list[list[Rec]]:
    if len(cluster) <= size:
        return [cluster]
    ordered = sorted(cluster, key=lambda r: (r.area == "none", r.area, r.name))
    return [ordered[i : i + size] for i in range(0, len(ordered), size)]


def _dominant_area(cluster: list[Rec]) -> str:
    counts = Counter(r.area for r in cluster)
    return min(counts, key=lambda a: (-counts[a], a == "none", a))


def _pack(clusters: list[list[Rec]], size: int) -> list[list[list[Rec]]]:
    ordered = sorted(
        clusters,
        key=lambda c: (_dominant_area(c) == "none", _dominant_area(c), -len(c), c[0].name),
    )
    groups: list[list[list[Rec]]] = []
    used = 0
    for cluster in ordered:
        if not groups or used + len(cluster) > size:
            groups.append([])
            used = 0
        groups[-1].append(cluster)
        used += len(cluster)
    return groups


def _buckets(corpus: list[Rec]) -> list[tuple[str, list[Rec]]]:
    labelled: dict[str, list[Rec]] = {}
    other_lessons: list[Rec] = []
    decisions: list[Rec] = []
    for rec in corpus:
        if rec.kind == "decision":
            decisions.append(rec)
            continue
        label = rec.labels.get("craft/dispatch-lesson")
        if not isinstance(label, str) or not _LABEL_VALUE_RE.match(label):
            other_lessons.append(rec)
        elif label == "test-value":
            repo = rec.labels.get("craft/repo")
            try:
                key = f"test-value {checked_repo(repo)}" if isinstance(repo, str) else NO_REPO_BUCKET
            except _Refusal:
                key = NO_REPO_BUCKET
            labelled.setdefault(key, []).append(rec)
        else:
            labelled.setdefault(label, []).append(rec)
    result = [(key, labelled[key]) for key in sorted(labelled)]
    if other_lessons:
        result.append(("other lessons", other_lessons))
    if decisions:
        result.append(("decisions", decisions))
    return result


def _plural(n: int, noun: str) -> str:
    return f"{n} {noun}" + ("" if n == 1 else "s")


def _top_areas(group: list[list[Rec]]) -> str:
    counts = Counter(r.area for cluster in group for r in cluster)
    ranked = sorted(counts, key=lambda a: (-counts[a], a == "none", a))
    return ", ".join(ranked[:3])


def _live_backlog(lore, vault: Vault) -> bool:
    parents = _search(lore, vault, "kind:task label.craft.curation:backlog")
    return any(h.status not in LIVE_TASK_EXCLUDED for h in parents)


def cmd_plan(args, stdin) -> int:
    lore = args.lore
    vault = _vault(lore, args.vault)
    corpus = _corpus(lore, vault)
    if _unread(corpus):
        raise _refuse("unread-remaining", "some corpus records have no decision point yet")
    if _live_backlog(lore, vault):
        raise _refuse("backlog-exists", "the vault already holds an open curation backlog")
    if not corpus:
        raise _refuse("empty-corpus", "the vault holds no active lessons or decisions")
    planned: list[tuple[str, list[list[Rec]]]] = []
    bucket_counts: list[tuple[str, int, int]] = []
    for label, records in _buckets(corpus):
        clusters = [piece for c in _cluster(records) for piece in _split(c, args.group_size)]
        groups = _pack(clusters, args.group_size)
        planned += [(label, g) for g in groups]
        bucket_counts.append((label, len(records), len(groups)))
    width = max(3, len(str(len(planned))))
    parent_body = "## Counts\n\n" + "".join(
        f"- {label}: {_plural(n, 'record')} in {_plural(g, 'group')}\n" for label, n, g in bucket_counts
    )
    parent = _created_id(
        _lore_write(lore, ["record", "create", "--kind", "task", "--title", f"Curation backlog: {vault.name}",
                           "--vault", vault.name, "--label", "craft/curation=backlog"], parent_body),
        "task",
    )
    listing: list[str] = []
    try:
        for order, (label, group) in enumerate(planned, 1):
            nnn = f"{order:0{width}d}"
            title = f"Curation group {nnn} of {vault.name}: {label} — {_top_areas(group)}"
            lines = ["## Members", ""]
            for k, cluster in enumerate(group, 1):
                lines += [f"### Cluster {k}"] + [f"- {r.id} — {record_text(r.decision_point)}" for r in cluster] + [""]
            body = "\n".join(lines) + "\n## Outcomes\n"
            name = _created_id(
                _lore_write(lore, ["record", "create", "--kind", "task", "--title", title, "--vault", vault.name,
                                   "--parent", parent, "--label", "craft/curation=group",
                                   "--annotation", f"craft/curation-order={nnn}"], body),
                "task",
            )
            listing.append(f"- task/{name} — {title}\n")
        _lore_write(lore, ["record", "update", f"task/{parent}", "--vault", vault.name],
                    parent_body + "\n## Groups\n\n" + "".join(listing))
    except _Refusal:
        try:
            lore(["record", "update", f"task/{parent}", "--vault", vault.name, "--status", "dropped"], None)
        except (OSError, subprocess.TimeoutExpired):
            pass
        raise
    print(f"groups: {len(planned)}")
    print(f"records: {len(corpus)}")
    print(f"parent: task/{parent}")
    return 0


# --- groups -------------------------------------------------------------------------------------------


class Group(NamedTuple):
    name: str
    status: str
    order: int
    body: str
    clusters: list[tuple[int, list[str]]]
    outcomes: dict[str, str]

    @property
    def member_ids(self) -> list[str]:
        return [m for _, ms in self.clusters for m in ms]


def _task_name(value: str) -> str:
    name = value[len("task/"):] if value.startswith("task/") else value
    if not _NAME_RE.match(name):
        raise _refuse("usage", "the task name has an unsafe shape")
    return name


def _sections(body: str) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    current = None
    for line in body.splitlines():
        if line.startswith("## "):
            current = line[3:].strip()
            sections.setdefault(current, [])
        elif current is not None:
            sections[current].append(line)
    return sections


def _parse_group(rec: Rec) -> Group:
    sections = _sections(rec.body)
    clusters: list[tuple[int, list[str]]] = []
    for line in sections.get("Members", []):
        m = _CLUSTER_RE.match(line)
        if m:
            clusters.append((int(m.group(1)), []))
            continue
        m = _MEMBER_LINE_RE.match(line)
        if m and clusters:
            clusters[-1][1].append(m.group(1))
    outcomes: dict[str, str] = {}
    for line in sections.get("Outcomes", []):
        m = _OUTCOME_LINE_RE.match(line)
        if m and m.group(1) not in outcomes:
            outcomes[m.group(1)] = m.group(2)
    order = rec.annotations.get("craft/curation-order")
    return Group(rec.name, rec.status, int(order) if isinstance(order, str) and order.isdigit() else 0,
                 rec.body, clusters, outcomes)


def _group(lore, vault: Vault, name: str) -> Group:
    rec = _show(lore, vault, "task", name)
    if rec.labels.get("craft/curation") != "group":
        raise _refuse("not-a-group", "the task is not a curation group")
    return _parse_group(rec)


def _all_groups(lore, vault: Vault) -> list[Group]:
    tasks = _records(lore, vault, "kind:task label.craft.curation:group", with_body=True)
    groups = [_parse_group(r) for r in tasks if r.labels.get("craft/curation") == "group"]
    return sorted(groups, key=lambda g: (g.order, g.name))


def _print_group(group: Group, present: set[str]) -> None:
    print(f"group: task/{group.name}")
    for k, ids in group.clusters:
        print(f"cluster: {k}")
        for ident in ids:
            if ident in group.outcomes:
                print(f"skip: {ident} done")
            elif ident not in present:
                print(f"skip: {ident} gone")
            else:
                print(f"member: {ident}")


def _after_last(groups: list[Group], vault: Vault) -> None:
    pending = [g for g in groups if g.status == "in-progress"] or [g for g in groups if g.status in OPEN_STATUSES]
    if pending:
        print(f"next: task/{pending[0].name}")
    else:
        print("backlog: complete")
        print(f"next: rewrite area profiles for {vault.name}")


def cmd_next(args, stdin) -> int:
    lore = args.lore
    vault = _vault(lore, args.vault)
    groups = _all_groups(lore, vault)
    if not groups:
        raise _refuse("no-backlog", "the vault holds no curation groups")
    present = {h.id for h in _corpus_hits(lore, vault)}
    chosen = next((g for g in groups if g.status == "in-progress"), None)
    if chosen is None:
        chosen = next((g for g in groups if g.status in OPEN_STATUSES), None)
        if chosen is None:
            print("backlog: complete")
            print(f"next: rewrite area profiles for {vault.name}")
            return 0
        _lore_write(lore, ["record", "update", f"task/{chosen.name}", "--vault", vault.name, "--status", "in-progress"])
    _print_group(chosen, present)
    return 0


# --- outcome ------------------------------------------------------------------------------------------


def _checked_member(value: str) -> str:
    if _safe_id(value) is None:
        raise _refuse("invalid-member", "the member is not <lesson|decision>/<name>")
    return value


def _checked_outcome(value: str) -> str:
    if value in _SIMPLE_OUTCOMES:
        return value
    head, _, target = value.partition(":")
    kind, _, name = target.partition("/")
    if head in ("merged", "converted") and kind in OUTCOME_TARGET_KINDS and _NAME_RE.match(name):
        return value
    raise _refuse(
        "invalid-outcome",
        "the outcome is not keep, retired, rewritten, merged:<kind>/<name> or converted:<kind>/<name>",
    )


def _diff(old: str, new: str) -> str:
    return "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), "a", "b", n=3))


def _append_to_section(body: str, heading: str, lines: list[str]) -> str:
    """The body with `lines` added after the last non-blank line of the `## heading` section (or after the
    heading when the section is empty), the section created at the end when absent."""
    rows = body.splitlines(True)
    if rows and not rows[-1].endswith("\n"):
        rows[-1] += "\n"
    start = next((i for i, r in enumerate(rows) if r.rstrip() == f"## {heading}"), None)
    added = [line + "\n" for line in lines]
    if start is None:
        return "".join(rows) + ("\n" if rows and rows[-1].strip() else "") + f"## {heading}\n" + "".join(added)
    end = start + 1
    for i in range(start + 1, len(rows)):
        if rows[i].startswith("## "):
            break
        if rows[i].strip():
            end = i + 1
    return "".join(rows[:end] + added + rows[end:])


def _apply_body(lore, vault: Vault, task: str, old: str, new: str, *flags: str) -> None:
    _lore_write(lore, ["record", "update", f"task/{task}", "--vault", vault.name, "--diff", *flags], _diff(old, new))


def cmd_outcome(args, stdin) -> int:
    lore = args.lore
    vault = _vault(lore, args.vault)
    task = _task_name(args.task)
    member = _checked_member(args.member)
    outcome = _checked_outcome(args.outcome)
    group = _group(lore, vault, task)
    if member not in group.member_ids:
        raise _refuse("member-not-in-group", "the member is not in the group's Members")
    if member in group.outcomes:
        raise _refuse("outcome-exists", "the member already has an outcome")
    _apply_body(lore, vault, task, group.body, _append_to_section(group.body, "Outcomes", [f"- {member}: {outcome}"]))
    return 0


# --- close --------------------------------------------------------------------------------------------


def _tally(group: Group, present: set[str]) -> tuple[Counter, list[str]]:
    counts: Counter = Counter()
    missing: list[str] = []
    for ident in dict.fromkeys(group.member_ids):
        outcome = group.outcomes.get(ident)
        if outcome is not None:
            counts[{"keep": "kept"}.get(outcome, outcome.partition(":")[0])] += 1
        elif ident in present:
            missing.append(ident)
        else:
            counts["gone"] += 1
    return counts, missing


def cmd_close(args, stdin) -> int:
    lore = args.lore
    vault = _vault(lore, args.vault)
    task = _task_name(args.task)
    group = _group(lore, vault, task)
    if "Counts" in _sections(group.body):
        raise _refuse("already-closed", "the group already has its counts")
    present = {h.id for h in _corpus_hits(lore, vault)}
    counts, missing = _tally(group, present)
    if missing:
        for ident in missing:
            print(f"missing: {ident}", file=sys.stderr)
        raise _refuse("outcomes-missing", f"{len(missing)} member(s) have no outcome")
    lines = [f"- {key}: {counts[key]}" for key in _COUNT_KEYS]
    _apply_body(lore, vault, task, group.body, _append_to_section(group.body, "Counts", lines), "--status", "done")
    for line in lines:
        print(line[2:])
    rest = [Group(g.name, "done" if g.name == task else g.status, g.order, g.body, g.clusters, g.outcomes)
            for g in _all_groups(lore, vault)]
    _after_last(rest, vault)
    return 0


# --- export -------------------------------------------------------------------------------------------


def _record_json(rec: Rec) -> dict:
    return {"id": rec.id, "title": rec.title, "status": rec.status, "labels": rec.labels,
            "annotations": rec.annotations, "related": rec.related, "related_files": rec.related_files,
            "body": rec.body}


def _prepare_out(path: str) -> Path:
    out = Path(path)
    if out.is_symlink() or (out.exists() and (not out.is_dir() or any(out.iterdir()))):
        raise _refuse("out-not-empty", "--out must not exist or be an empty directory")
    try:
        if not out.exists():
            out.mkdir(mode=0o700)
        os.chmod(out, 0o700)
    except OSError as e:
        raise _refuse("out-unwritable", f"cannot create --out: {e.strerror}") from e
    return out


def _write_json(path: Path, data) -> None:
    try:
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    except OSError as e:
        raise _refuse("out-unwritable", f"cannot write {path.name}: {e.strerror}") from e


def _write_record(directory: Path, rec: Rec) -> None:
    _write_json(directory / f"{rec.kind}__{rec.name}.json", _record_json(rec))


def cmd_export(args, stdin) -> int:
    lore = args.lore
    vault = _vault(lore, args.vault)
    if args.unread == (args.task is not None) or (args.unread and args.limit is None):
        raise _refuse("usage", "export takes --unread with --limit, or --task, not both")
    task = _task_name(args.task) if args.task is not None else None
    corpus = _corpus(lore, vault, with_body=True)
    by_id = {r.id: r for r in corpus}
    group = _group(lore, vault, task) if task else None
    if group is None:
        chosen = _unread(corpus)[: args.limit]
    else:
        chosen = [by_id[i] for i in dict.fromkeys(group.member_ids) if i in by_id and i not in group.outcomes]
    out = _prepare_out(args.out)
    for rec in chosen:
        _write_record(out, rec)
    index: dict = {"vault": vault.name, "records": [r.id for r in chosen],
                   "areas": [{"name": h.name, "title": h.title} for h in _areas(lore, vault)]}
    neighbour_count = 0
    if group is not None:
        member_set = set(group.member_ids)
        outside = [r for r in corpus if r.id not in member_set and r.decision_point]
        outside_tokens = {r.id: tokens(r.decision_point) for r in outside}
        found: dict[str, list[tuple[float, str]]] = {}
        for rec in chosen:
            mine = tokens(rec.decision_point)
            scored = sorted(
                ((jaccard(mine, outside_tokens[o.id]), o.id) for o in outside),
                key=lambda s: (-s[0], s[1]),
            )
            found[rec.id] = [(s, i) for s, i in scored if s >= NEIGHBOUR_THRESHOLD][:NEIGHBOUR_LIMIT]
        wanted = list(dict.fromkeys(i for rows in found.values() for _, i in rows))
        if wanted:
            (out / "neighbours").mkdir(mode=0o700)
            for ident in wanted:
                _write_record(out / "neighbours", by_id[ident])
        neighbour_count = len(wanted)
        index["clusters"] = []
        for k, ids in group.clusters:
            near = sorted({(-s, i) for m in ids for s, i in found.get(m, [])})
            index["clusters"].append(
                {"cluster": k, "members": ids, "neighbours": list(dict.fromkeys(i for _, i in near))}
            )
    _write_json(out / "index.json", index)
    print(f"exported: {len(chosen)}")
    print(f"dir: {out}")
    if group is not None:
        print(f"neighbours: {neighbour_count}")
    return 0


# --- cli ----------------------------------------------------------------------------------------------


def _build_parser() -> _Parser:
    parser = _Parser(prog="curation.py")
    sub = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)

    def add(name, fn, *, task=False):
        p = sub.add_parser(name)
        p.add_argument("--vault", required=True)
        if task:
            p.add_argument("--task", required=True)
        p.set_defaults(fn=fn)
        return p

    add("unread", cmd_unread).add_argument("--limit", type=_positive_int, required=True)
    add("digest", cmd_digest)
    add("plan", cmd_plan).add_argument("--group-size", type=_group_size, default=DEFAULT_GROUP_SIZE)
    add("next", cmd_next)
    p = add("outcome", cmd_outcome, task=True)
    p.add_argument("--member", required=True)
    p.add_argument("--outcome", required=True)
    add("close", cmd_close, task=True)
    p = add("export", cmd_export)
    p.add_argument("--out", required=True)
    p.add_argument("--unread", action="store_true")
    p.add_argument("--limit", type=_positive_int)
    p.add_argument("--task")
    return parser


def _group_size(value: str) -> int:
    n = _positive_int(value)
    if n > MAX_GROUP_SIZE:
        raise _refuse("usage", f"--group-size is at most {MAX_GROUP_SIZE}")
    return n


def main(argv: list[str], stdin: str | None = None, lore=lore_runner) -> int:
    try:
        args = _build_parser().parse_args(argv)
        args.lore = lore
        return args.fn(args, stdin)
    except _Refusal as refusal:
        _emit_refusal(refusal)
        return 2
    except SystemExit as e:
        return int(e.code or 0)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
