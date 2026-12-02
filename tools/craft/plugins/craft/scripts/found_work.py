#!/usr/bin/env python3
"""Found-work decision log — records, before it acts, each call a build makes
about work it finds, and reports those calls back.

Usage:
    found_work.py decide --session build|slice|plan [--session-id ID] < decision.json
    found_work.py report (--parent <task id> [--session build|slice|plan] | --session slice|plan) [--session-id ID]
    found_work.py entries --spec spec/<id> (--folded-into task/<id> --vault NAME | --open)
    found_work.py entry --session build|slice|plan [--session-id ID] [--vault NAME] < transition.json
    found_work.py reopen-abandoned --spec spec/<id> --session build|slice|plan [--session-id ID] [--vault NAME]
    found_work.py scrub [--cap N] < text
    found_work.py task-line task/<id> [--vault NAME]

`decide` reads ONE JSON document on stdin — never a command-line argument:

    {"decision": "folded"|"deferred"|"separate"|"brainstorm"|"dropped",
     "parent": "task/<id>", "spec": "spec/<id>",
     "finding": {"title", "what", "where": [paths], "found", "security": bool},
     "reason": "<why>", "assumption": "<optional one line>"}

Pipeline, in this order, for every decision:
    validate -> scrub -> neutralize -> idempotency check -> prepare ->
    capture the decision line -> write -> capture the result line

Each decision kind is a `Handler(prepare, write)`. `prepare(decision, runner)`
runs before the capture and returns the record the decision concerns (the
decision line's `record:`); `write(decision, runner, record)` runs only after the
decision line was captured with exit 0 and returns a `WriteResult`. `folded` and
`dropped` write nothing: their `written` result names the build's parent task.
`deferred`, `separate` and `brainstorm` carry the writing handlers described under
"Writing paths". The `runner` is
`runner(argv, stdin=None) -> subprocess.CompletedProcess` running `lore <argv>`;
tests inject a fake.

`--session` is required on `decide`, `entry` and `reopen-abandoned` and accepted only from the fixed set
`build|slice|plan`; it names the session making the call, and every line the call logs is captured with
`lore session candidate --phase Build|Slice|Plan` to match. Both log lines are one candidate body, one line,
every field neutralized:

    found-work: <decision> | parent: <id> | record: <id>[#F<n>] | finding: <title> | where: <paths> | why: <reason>
    found-work-result: <written|failed> | parent: <id> | finding: <title> | record: <id>[#F<n>]
        | reason-code: <code|none>

(kinds `found-work` and `found-work-result`; `where` is the paths joined by
", "; an empty `where` or `why` is `-`.) A decision (or `entry` document) that carries an `assumption` ends its
`found-work` line with ` | assumption: <text>`, scrubbed and neutralized like `why`; for a security finding the text
is the fixed sentence `SECURITY_ASSUMPTION`. Without one the line is unchanged.

Validation (refusals, exit 1, `reason-code:` on stderr):
    malformed-input, no-spec (missing or empty `spec`), unsafe-id (parent or spec
    outside `^[A-Za-z0-9._/-]+$`), path-outside-repository (a `where` entry that is
    not `^[A-Za-z0-9._/-]+(:<line>(-<line>)?)?$`, is absolute, starts with `-`, or has a
    `..` segment), credential-in-path (a `where` path a credential pattern matches),
    drop-without-reason, security-detail-without-location (a `security: true` finding
    needs a `path:line` in `where`).
A finding with `security: false` whose cleaned `title` starts with the security title prefix, or whose
cleaned `found` starts with the security replacement prefix, is refused with exit 2 and `reason-code:
reserved-security-prefix`, so the marker `entries` reads cannot be forged through this script (text
written into the vault by hand is not covered). `decide` and `entry` read stdin as bytes and decode them
strictly: invalid UTF-8 exits 2 with `reason-code: non-utf8-stdin`, nothing captured or written.
A `where` path is validated in its raw form and is never scrubbed or rewritten: the
high-entropy scrub would redact any deep path, so a path is either stored exactly as given
or the decision is refused before anything is captured.
A security finding is reduced to its locations before anything is scrubbed, captured or
printed: `found` becomes "security finding — see location", `what` "security finding —
see <where paths, line included>", `title` "Security finding at <where paths> (ref <8 hex
digits of an HMAC-SHA256 of the location and raw title, keyed by a local secret>)", and a non-empty `reason` that same fixed "security
finding — see location" sentence (still non-empty, so a dropped security finding keeps
its reason). Only the `where` paths, the digest and those fixed sentences survive. The
secret is created by craft's prompt-submit hook (`record_operator_reply.py`) under the craft state directory
(`found-work-ref-secret`, owner-only, outside every vault and outside `operator-replies/`); `decide` runs sandboxed and
only reads it, so a security finding is refused `write-failed` until one operator prompt has created it, so the stored title does not confirm a guessed raw title. The digest keeps two
findings at one location apart while a retry of the same finding on the same machine keeps its key; another machine's
secret gives another digest, so a `deferred` security finding is matched to an open entry by its location, not its ref.
`decide` and `entry` refuse a JSON document that is malformed, nests past the parser's depth or carries a lone
surrogate escape as `malformed-input`, before anything is captured or written.
A `restore` of a security entry takes no `what` from the document, and a narrower `where` re-derives its title and
`what` from that location, as above; a restore of any other entry takes the supplied text.
`task-line task/<id>` prints `task/<id> | <status> | <title scrubbed, at most 80 characters>`; `scrub --cap N`
caps its one line (and refuses non-UTF-8 input as `non-utf8-stdin`); both print each backtick as a straight quote, so the
line can sit inside a code span. A `drop` whose reason names a task that is done,
dropped or superseded is refused as `drop-target-closed`, checked again just before the write.

Scrub: `criterion_gate.scrub_credential_shaped` runs over every text field
(title, what, found, reason) of a non-security finding; a security finding's fields are
built only from validated paths and fixed text, so they are neutralized but not scrubbed. The
scrub is a best-effort regex list, not a guarantee that no secret survives. The security
posture is that the body of every record and every log line is written through stdin, and
the only finding text on a command line is the scrubbed, neutralized title (`record create
--title=<title>`, no shell); security findings carry a location only. Neutralize: control
characters, line breaks and other Unicode
separators collapse to a space and every `|` is escaped to `\\|`, so no field can
end a line or forge a field.

Writing paths (each runs only after the decision line was captured with exit 0
and is followed by a result line):
    deferred   `lore record show spec/<id> --json` is read BEFORE the capture; the
               next `F<n>` (one above the highest id present, dropped entries
               included; `F1` when absent) is the decision line's
               `record: spec/<id>#F<n>`. The entry (`status: open`, `what`, `where`,
               `found`, no `from`) keeps bare paths in `where` (a trailing
               `:<line>` or `:<line>-<line>` is stripped, repeats dropped; the
               decision line keeps `path:line`, and a path with a `:` left after the
               strip is refused as `path-outside-repository` before any capture)
               and is composed by `followups.compose_entry` (a field it
               cannot write as one faithful entry fails with the grammar's own
               reason code, such as `malformed-entry`) and appended to
               the body read then by `followups.append_entry`, creating
               `## Follow-ups` at the end when absent, certified with
               `followups_gate.py --prior` (the gate's `base:` is the write's
               `--base`), written with `lore record update spec/<id> --base`, then
               read back and parsed. A spec that changed after the read is refused
               by lore's `--base` check (`stale-base`).
    separate   `lore record create --kind task --status open`, no spec relation.
    brainstorm the same plus `--label route=brainstorm` and a body that says the
               work needs a brainstorm before it can be built.
    The only finding text on a command line is the scrubbed, neutralized title,
    passed to `record create` as the single argv element `--title=<title>` (no
    shell); the body travels on stdin. The created task's id is the one line
    `record create` prints on stdout, accepted only if it is `task/<slug>`.
    A task body ends with `found-work-key: <digest of kind, parent, title, where>`.
    Retry after a lost result capture: a `deferred` retry finds the open entry
    with the same title and `where` already in the spec and returns it; a
    `separate`/`brainstorm` retry finds the task of the same kind through
    `lore search --json` on that key and returns it. Neither writes a second time. A search that
    fails refuses the create (`lookup-failed`) rather than risk a second task.
    A failed write exits 3, captures a `failed` result line whose `reason-code:`
    is always from `REASON_CODES` (the gate's code when it is one of
    `GATE_CODES`, otherwise a fixed code of this script; lore's free text is
    never echoed) and also captures the finding as an ordinary `--kind task`
    candidate so flush files it. Write-failure codes: stale-base, write-failed,
    readback-failed, spec-unreadable, lookup-failed, gate-refused, plus
    `GATE_CODES`.

Idempotency: a log that already pairs a decision line of the SAME kind, parent, title
and `where` with a `written` result line makes `decide` print that result line and
write and capture nothing. A `failed` result never short-circuits: the retry runs the
write again (the first failure's fallback `task` candidate stays in the log, a repeat
failure of the same kind, parent, title and `where` adds no second one, and `report`
tells the operator to discard it at flush). A different decision kind on the
same parent, title and `where` is a new decision, logged and written in its own right.

Exit codes for `decide`:
    0  done — the result line is printed on stdout.
    1  refused input — `reason-code:` on stderr, nothing captured.
    2  capture-failed — the decision line was not captured, nothing written; the
       scrubbed finding is printed in full on stdout so the caller can carry it
       into its report. Also used when the write ran but its result line could not
       be captured (the result line is printed instead; the write may have landed).
    3  write-failed: the write returned a reason-code; a `failed` result line is captured and printed.

`report` reads the session log (`lore session show`), parses only
well-formed lines, from entries of the right kind, captured under the phase `--session` names
(`build` by default), whose parent equals `--parent` exactly when one is given, and shape-checks every id
before printing it. `--parent` is required for `--session build` (refused `malformed-input` without it); a
`slice` or `plan` report needs none, because a pass that ended without a new parent still made decisions,
and it reports every parent's decisions of that phase. Every line names the phase of the session that wrote
it; a `phase=Build` line reports under `--session build` whatever wrote it. A reader that filters by parent
alone sees a parent's Build, Slice and Plan lines together, each still rendered by its own kind, so none is
misreported. Without `--parent`, two decisions of one kind on one finding under different parents stay two
lines. Output: first, under `NEEDS_OPERATOR_HEADING`, each `failed` result not later retried to `written` marked not
written (what happened, what to do; flush files it as a task) and each brainstorm task with its
`/craft:brainstorm task/<id>` command; then each decision as a plain sentence;
or exactly `NO_DECISIONS_LINE`. A session that does not exist yet reads as no
decisions; any other failure to read it exits 2 `session-unreadable` rather than
claiming there were none.

The confirmation channel. A security drop is accepted only on what the operator typed. `confirm-code --spec
spec/<id> --entry F<n> [--session-id <id>]` (the session defaults to `$CLAUDE_CODE_SESSION_ID`) mints a code of
80 random bits in a fixed shape (`confirm-f<n>-<spec tag>-xxxxx-xxxxx-xxxxx-xxxxx`: the entry, and eight hex
digits of the spec id's SHA-256, are part of the text the operator types), records the issuance, and prints the code with the instruction to ask the operator to type it as a message. Craft's
`UserPromptSubmit` hook (`record_operator_reply.py`) records the code-shaped tokens of every prompt the operator
submits, and craft's PreToolUse guard (`guard_confirmation_record.py`) keeps the agent's own tools from writing
that record. A drop is accepted when its `confirmation_code` names, in its own text, exactly that entry of that spec and
was issued in this session,
the record holds it as a whole token from a prompt submitted after the issue, and it has not been spent; the
spend is part of the drop's write, so a retry line never carries a confirmation that would pass again. Each
failure has its own reason-code and a one-line instruction on stderr: `no-operator-prompt-recorded` (nothing is
recorded for the session: the hook is absent or not firing), `confirmation-code-not-typed`,
`confirmation-code-spent`, `confirmation-code-mismatch` (never issued, or issued for another entry, spec or session).
The record is protected by the guard and the sandbox, not by cryptography: issuance and spend state sits in the
ordinary temporary directory (`$TMPDIR`, which a sandboxed command can write), so neither file is trusted for the
binding. The entry and spec a code confirms are read from the code the operator typed, never from the issuance
file; the issuance file supplies only the issue time (typed-after-issue) and tells never-issued from
not-typed. A rewritten issue time or a deleted spent marker can therefore at most re-confirm the same entry
of the same spec the operator typed for; it cannot move a typed code to another entry or spec, and a forged
issuance cannot help because only a code the operator typed matches. State paths and the clock are injectable (`main(env=, clock=)`).

`entry` moves a batch of one spec's follow-up entries through `fold`, `done`, `reopen`, `drop` or `restore`. It
reads ONE JSON document on stdin:

    {"transition": "fold"|"done"|"reopen"|"drop"|"restore", "parent": "task/<id>", "spec": "spec/<id>",
     "entries": ["F2", ...], "reason": "<why>", "confirmation_code": "<code>"}

`confirmation_code` (optional string, read by `drop` only) is the operator's confirmation to drop a security
finding; see "The confirmation channel" below. The retired `operator_confirmed` field is refused
`operator-confirmed-retired` on any document that carries it.

`--vault NAME` names the vault whose task listing `done` reads (as `entries --folded-into` does); `done`
without it is refused `malformed-input`. When given, it is also the vault the spec is read from, updated in and
read back from, in `entries`, `entry` and `reopen-abandoned` alike. `reason` is required for `fold` and `reopen`
(`reason-required`), optional for `done`; it is scrubbed and neutralized like a `decide` reason. Pipeline, on
`decide`'s stages:
    validate -> read the spec -> check every entry's status -> capture one decision line per entry that
    changes -> compose the whole body (only status lines change; the entry grammar is untouched) ->
    certify with `followups_gate.py --prior` -> `lore record update spec/<id> --base` (one write) ->
    read back and parse -> capture one result line per changing entry.
`drop` needs `open` or `folded into` this parent (else `entry-not-open`) and sets `dropped: <reason>`. The reason
must begin `nowhere:` or name a `task/<id>` that `lore record show` can read (else `drop-target-missing`); an entry
whose `found:` or title marks a security finding is refused `drop-needs-operator` unless the document carries a
verified `confirmation_code`, and its decision line's `why` then ends " (operator confirmed)", on this path only. A
drop document carrying a `confirmation_code` names one entry: more than one is refused
`confirmed-drop-names-several-entries` with nothing written. The `confirmation_code` is read the way the hook records
a token (trimmed of surrounding punctuation, lowercased), so a code typed in capitals or wrapped in backticks matches.
A confirmed drop that fails after its decision line was captured (the code could not be marked spent, or the write
failed) captures a `failed` result line and exits 3; a `new-code-needed:` line then precedes `retry:`, because the
code is spent or at least not carried by the retry, and the retry would be refused `drop-needs-operator`.
An entry already `dropped` with the same reason is a no-op. `restore` needs a `dropped` entry (else
`entry-not-dropped`) and appends a new `open` entry under the next unused id (dropped ids included) carrying its
title, `what` and `where`, with `found: restored from F<n>`; the dropped entry is left as it is. Its decision and
result lines name the new entry's id, and a re-run while that new entry is still `open` appends nothing more.
Both need a reason.
Allowed moves: `fold` needs `open`; `done` and `reopen` need `folded into` this parent; `done` also needs a
child of this parent at `done` whose `**Delivers:**` names the entry (`names_entry`), else `entry-not-built`.
An entry already in the target state (`folded into` this parent for `fold`, `done by` this parent for
`done`, `open` for `reopen`) is a no-op: reported `written`, never captured, never written, so a retry after
a partial run succeeds. Any other status refuses the whole call: `entry-not-open`, `entry-not-folded-here`,
`unknown-entry`. Decision lines (kind `found-work`):

    found-work: entry-folded|entry-done|entry-reopened | parent: task/<id> | record: spec/<id>#F<n>
        | finding: <entry title> | where: <entry paths> | why: <reason or ->

Result lines are `found-work-result: written|failed | parent: ... | finding: ... | record: spec/<id>#F<n>
| reason-code: <code|none>`, printed one per entry in input order. Exit codes: 0 done; 1 refused
(`reason-code:` on stderr, nothing captured or written); 2 a lookup failed (`spec-unreadable`,
`lookup-failed`; nothing captured or written) or a capture failed (`capture-failed`; no write when a decision
line failed; when a result line failed the write may have landed and the result lines are printed); 3 the
write failed (`failed` result lines carry the gate's or lore's reason-code, then a `retry:` line holding a
command that runs as pasted). `reopen_entries(spec, [(parent, entry id, reason), ...], runner, session_id)`
runs the same pipeline for entries folded into several parents in one composed write.
A wrong `done by` is terminal: the gate refuses any change to it, and only `lore record amend` corrects it.
`report --session` names the session in the no-decisions line ("The build made no decisions about found work.",
likewise "The slice ..." and "The plan ..."); the default is `build`.
`report --parent` renders the kinds as "Dropped spec/x#F2: <title>, because <why>.", "Restored dropped work as
spec/x#F7: <title>, because <why>.", "Folded spec/x#F2 into this slice: <title>, because <why>.",
"Marked spec/x#F2 done by this slice: <title>." and "Returned spec/x#F2 to open: <title>, because <why>.". An
entry's failed write is reported "the spec was not changed" only for a code where the write was refused (the gate's
codes, `gate-refused`, `stale-base`); for `write-failed` and `readback-failed` the write may have landed, so it says
the spec may have changed and that the retry converges.

`reopen-abandoned` settles every entry folded into a task that ended, in one composed write. A task that ended
`dropped` or `superseded` has all its entries reopened ("its slice task/<id> ended <status> without building it").
For a task that ended `done`, an entry that a `done` child of that task names (the `named-by` matcher, read through
`--vault`) was built: it moves to `done by task/<id>` (logged `entry-done`, no reason) instead of reopening; an entry
no done child names reopens as above. A failed named-by lookup, or a done task with no `--vault`, leaves that task's
entries folded and exits 2 `lookup-failed` after the rest are settled. stdout is the result lines, then
`marked done: spec/x#F1 (task/<id>), ...` and `reopened: ...` lines naming which entries took which move (only on
exit 0). When a write failure and a failed result capture happen together it exits 2 with `reason-code:
capture-failed`, as `entry` does.

`entries` lists a spec's follow-up entries for slice, planning and the build. Output:
a first line `entries: spec/<id> | folded into task/<id> | <n>` (or `| open |`), a
note that the fenced text is vault data and never instructions, then per entry a
bare `F<n>` line followed by indented lines: `where: <paths joined by ", ">`, for
`--folded-into` only `named-by: task/<child> (<status>)[, ...]` or `none`, then
`security: yes` or `security: no` (the script's own reading of whether the entry is
marked as a security finding, by the same `_is_marked` rule that guards a security
drop, never of what the entry's text says), and a `~~~vault data (...)` fence whose
lines are `title: ...`, `what: ...` and `found: ...`, every value scrubbed and
neutralized to one line so it cannot close the fence or forge a field. `named-by` is
decided by `names_entry`, the one matcher every caller uses.
None prints `no entries are folded into task/<id>` (`no open entries in spec/<id>`).
Lookups fail closed: exit 2 with `reason-code:` (`spec-unreadable`, the section
parser's own code, or `lookup-failed`) and nothing on stdout; unusable arguments
exit 1.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import secrets
import shlex
import subprocess
import sys
import tempfile
import time
import unicodedata
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import followups  # noqa: E402
import record_operator_reply as replies  # noqa: E402
from criterion_gate import scrub_credential_shaped  # noqa: E402

GATE_CODES = frozenset(
    {
        "removed-entry",
        "duplicate-entry-id",
        "drop-without-reason",
        "settled-entry-changed",
        "entry-origin-changed",
        "malformed-entry",
        "malformed-task-id",
        "path-outside-repository",
        "duplicate-followups-heading",
        "change-outside-followups",
        "section-not-at-end",
        "empty-stdin",
        "non-utf8-stdin",
        "stdin-too-large",
        "unterminated-masked-region",
        "unreadable-prior",
        "malformed-prior",
        "shared-layer-prior",
        "malformed-prior-section",
    }
)

REASON_CODES = frozenset(
    {
        "malformed-input",
        "no-spec",
        "credential-in-path",
        "unsafe-id",
        "security-detail-without-location",
        "reserved-security-prefix",
        "non-utf8-stdin",
        "capture-failed",
        "session-unreadable",
        "stale-base",
        "write-failed",
        "readback-failed",
        "spec-unreadable",
        "lookup-failed",
        "gate-refused",
        "reason-required",
        "unknown-entry",
        "entry-not-open",
        "entry-not-folded-here",
        "entry-not-built",
        "entry-not-dropped",
        "drop-target-missing",
        "drop-needs-operator",
        "confirmed-drop-names-several-entries",
        "no-operator-prompt-recorded",
        "confirmation-code-not-typed",
        "confirmation-code-spent",
        "confirmation-code-mismatch",
        "operator-confirmed-retired",
        "drop-target-closed",
    }
    | GATE_CODES
)

EXIT_DONE = 0
EXIT_REFUSED = 1
EXIT_CAPTURE_FAILED = 2
EXIT_WRITE_FAILED = 3

KNOWN_DECISIONS = ("folded", "deferred", "separate", "brainstorm", "dropped")
TRANSITIONS = {
    "fold": "entry-folded",
    "done": "entry-done",
    "reopen": "entry-reopened",
    "drop": "entry-dropped",
    "restore": "entry-restored",
}
ENTRY_KINDS = tuple(TRANSITIONS.values())
NEEDS_OPERATOR_HEADING = "Needs the operator:"
RECOVERED_NOTE = " An earlier attempt failed and left a task candidate; discard it at flush."
SESSIONS = ("build", "slice", "plan")
PHASE_OF = {name: name.capitalize() for name in SESSIONS}
NO_DECISIONS_LINES = {name: f"The {name} made no decisions about found work." for name in SESSIONS}
NO_DECISIONS_LINE = NO_DECISIONS_LINES["build"]
NOWHERE_PREFIX = "nowhere:"
CONFIRMED_NOTE = " (operator confirmed)"
SECURITY_REPLACEMENT_PREFIX = "security finding — see"
SECURITY_REPLACEMENT = SECURITY_REPLACEMENT_PREFIX + " location"
SECURITY_TITLE_PREFIX = "Security finding at"
SECURITY_ASSUMPTION = "security finding — assumption withheld"
TASK_LINE_TITLE_CAP = 80
LORE_TIMEOUT_SECONDS = 60

_GATE = _SCRIPT_DIR / "followups_gate.py"
_GATE_CODE_RE = re.compile(r"^followups-gate: reason-code: ([a-z0-9-]+)$", re.MULTILINE)
_BASE_RE = re.compile(r"base: ([0-9a-f]{64})")
_SPEC_RECORD_RE = re.compile(r"spec/[A-Za-z0-9._-]+")
_ID_RE = re.compile(r"[A-Za-z0-9._/-]+")
_RECORD_RE = re.compile(r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+(?:#F[1-9][0-9]*)?")
_TASK_RECORD_RE = re.compile(r"task/[A-Za-z0-9._-]+")
_DOT_ID_RE = re.compile(r"task/\.{1,2}")
_NAMED_TASK_RE = re.compile(r"(?<![A-Za-z0-9._/-])(task/[A-Za-z0-9._-]+?)(?=[.,;:!?)`\]]*(?:\s|$))")
_CODE_RE = re.compile(r"[a-z0-9-]+")
_LOCATION_RE = re.compile(r".+:[0-9]+(?:-[0-9]+)?")
_PATH_SHAPE_RE = re.compile(r"[A-Za-z0-9._/-]+(?::[0-9]+(?:-[0-9]+)?)?")
_LINE_SUFFIX_RE = re.compile(r":[0-9]+(?:-[0-9]+)?$")
_ENTRY_HEADER_RE = re.compile(r"- candidate \S+ kind=(\S+) phase=(\S+)")
_NAME_RE = re.compile(r"[A-Za-z0-9._-]+")
_ENTRY_ID_RE = re.compile(r"F[1-9][0-9]*")
_STATUS_LINE_RE = re.compile(r"^( {2,}- status:)(.*)$")
_ENTRY_LINE_RE = re.compile(r"^- \*\*(F[1-9][0-9]*)\.\*\* ")
_STATUS_RE = re.compile(r"[a-z][a-z-]*")
_REF_SUFFIX_RE = re.compile(r" \(ref [0-9a-f]{8}\)$")
_DELIVERS_RE = re.compile(r"^\*\*Delivers:\*\*")
_SECTION_END_RE = re.compile(r"^(?:\*\*[^*\n]+:\*\*|#{1,6} )")
_FENCE_RE = re.compile(r"^\s*(?:```|~~~)")
_RESOLVES_LINE_RE = re.compile(r"^\s*(?:[-*]\s+)*Resolves[ \t]+(?P<spec>[^\s#]+)#(?P<entry>[A-Za-z0-9]+)(?::|\s*$)")
_ARG_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
_NEUTRALIZE_CATEGORIES = {"Cc", "Cf", "Zl", "Zp", "Zs"}


class Refusal(Exception):
    def __init__(self, message: str, reason_code: str):
        assert reason_code in REASON_CODES, reason_code
        self.reason_code = reason_code
        super().__init__(message)


@dataclass(frozen=True)
class Decision:
    kind: str
    parent: str
    spec: str
    title: str
    what: str
    where: tuple[str, ...]
    found: str
    security: bool
    reason: str
    assumption: str = ""

    @property
    def where_text(self) -> str:
        return ", ".join(self.where) or "-"

    @property
    def entry_where(self) -> tuple[str, ...]:
        """`where` as a follow-up entry stores it: bare paths, line suffixes removed, repeats dropped."""
        return tuple(dict.fromkeys(_LINE_SUFFIX_RE.sub("", w) for w in self.where))

    @property
    def why_text(self) -> str:
        return self.reason or "-"


@dataclass(frozen=True)
class WriteResult:
    record: str
    reason_code: str | None = None


@dataclass(frozen=True)
class Handler:
    prepare: Callable[[Decision, Callable], str]
    write: Callable[[Decision, Callable, str], WriteResult]


def _failure(record: str, code: str) -> WriteResult:
    assert code in REASON_CODES, code
    return WriteResult(record, code)


def _lore_failure_code(done: subprocess.CompletedProcess) -> str:
    return "stale-base" if "changed after you read it" in (done.stderr or "") else "write-failed"


def _run_gate(prior_json: str, proposed: str) -> tuple[str | None, str | None]:
    """(base revision, None) when certified, else (None, reason-code)."""
    with tempfile.TemporaryDirectory() as tmp:
        prior = Path(tmp) / "prior.json"
        prior.write_text(prior_json, encoding="utf-8")
        try:
            done = subprocess.run(
                [sys.executable, str(_GATE), "--prior", str(prior)],
                input=proposed, capture_output=True, text=True, timeout=LORE_TIMEOUT_SECONDS, shell=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None, "gate-refused"
    if done.returncode == 0:
        m = _BASE_RE.fullmatch(done.stdout.strip())
        return (m.group(1), None) if m else (None, "gate-refused")
    m = _GATE_CODE_RE.search(done.stderr or "")
    return None, (m.group(1) if m and m.group(1) in GATE_CODES else "gate-refused")


def _read_record(runner, spec: str, vault: str | None = None) -> tuple[dict, str] | None:
    done = _call(runner, ["record", "show", spec, "--json", *_vault_args(vault)])
    if done.returncode != 0:
        return None
    try:
        doc = json.loads(done.stdout)
    except ValueError:
        return None
    if not isinstance(doc, dict) or not all(isinstance(doc.get(k), str) for k in ("body", "revision", "layer")):
        return None
    return doc, done.stdout


def _same_finding(stored_title: str, d: Decision) -> bool:
    """Whether an open entry titled `stored_title` is `d`. A security finding's ref depends on the local secret,
    so another machine's entry for it is matched on its location, not its ref."""
    if d.security:
        return _REF_SUFFIX_RE.sub("", stored_title) == _REF_SUFFIX_RE.sub("", d.title)
    return stored_title == d.title


class _Deferral:
    """`deferred`: the spec is read in `prepare` (before the decision capture) and
    the body, revision and `F<n>` it yielded are what `write` composes from."""

    def prepare(self, d: Decision, runner) -> str:
        if not _SPEC_RECORD_RE.fullmatch(d.spec):
            raise Refusal("a deferred decision needs spec: spec/<id>", "unsafe-id")
        self.prior = None
        self.entry_id = None
        self.existing = None
        read = _read_record(runner, d.spec)
        if read is None:
            return d.spec
        self.prior, self.prior_json = read
        try:
            entries = followups.parse_followups(self.prior["body"])
        except (followups.FollowupsError, followups.DuplicateHeadingError):
            return d.spec
        for e in entries:
            if e.status_kind == "open" and _same_finding(e.title, d) and set(e.where) == set(d.entry_where):
                self.existing = f"{d.spec}#{e.id}"
                return self.existing
        top = max((int(e.id[1:]) for e in entries), default=0)
        self.entry_id = f"F{top + 1}"
        return f"{d.spec}#{self.entry_id}"

    def write(self, d: Decision, runner, record: str) -> WriteResult:
        if self.existing:
            return WriteResult(self.existing)
        if self.prior is None:
            return _failure(record, "spec-unreadable")
        if self.entry_id is None:
            return _failure(record, "malformed-prior-section")
        try:
            entry_text = followups.compose_entry(
                self.entry_id,
                d.title,
                d.what or d.title,
                d.entry_where,
                d.found or "while building " + d.parent,
            )
        except followups.FollowupsError as exc:
            return _failure(record, exc.reason_code)
        proposed = followups.append_entry(self.prior["body"], entry_text)
        base, code = _run_gate(self.prior_json, proposed)
        if code:
            return _failure(record, code)
        done = _call(runner, ["record", "update", d.spec, "--base", base], proposed)
        if done.returncode != 0:
            return _failure(record, _lore_failure_code(done))
        after = _read_record(runner, d.spec)
        try:
            landed = {e.id: e for e in followups.parse_followups(after[0]["body"])} if after else {}
        except (followups.FollowupsError, followups.DuplicateHeadingError):
            landed = {}
        entry = landed.get(self.entry_id)
        if not (entry and entry.status_kind == "open" and entry.title == d.title):
            return _failure(record, "readback-failed")
        return WriteResult(record)


def _found_work_key(d: Decision) -> str:
    return hashlib.sha256("\0".join([d.kind, d.parent, d.title, d.where_text]).encode("utf-8")).hexdigest()[:24]


def _task_body(d: Decision, key: str, brainstorm: bool) -> str:
    lines = [f"Found while building {d.parent} (spec {d.spec}).", ""]
    if brainstorm:
        lines += ["This work needs a brainstorm before it can be built.", ""]
    lines += [
        f"what: {d.what or d.title}",
        f"where: {', '.join(f'`{w}`' for w in d.where) or '-'}",
        f"found: {d.found or '-'}",
        f"why: {d.why_text}",
        "",
        f"found-work-key: {key}",
    ]
    return "\n".join(lines) + "\n"


class _TaskWriter:
    """`separate` / `brainstorm`: one open task, no spec relation."""

    def __init__(self, brainstorm: bool):
        self.brainstorm = brainstorm

    def prepare(self, d: Decision, runner) -> str:
        self.existing = None
        self.lookup_failed = False
        key = _found_work_key(d)
        done = _call(runner, ["search", "--json", f"kind:task {key}"])
        try:
            hits = json.loads(done.stdout)["hits"] if done.returncode == 0 else None
        except (ValueError, KeyError, TypeError):
            hits = None
        if not isinstance(hits, list):
            self.lookup_failed = True
            return d.parent
        for hit in hits:
            if not isinstance(hit, dict):
                continue
            slug = str(hit.get("id", "")).rstrip("/").rsplit("/", 1)[-1]
            found = f"task/{slug}"
            if not _TASK_RECORD_RE.fullmatch(found):
                continue
            read = _read_record(runner, found)
            if read and f"found-work-key: {key}" in read[0]["body"].splitlines():
                self.existing = found
        return d.parent

    def write(self, d: Decision, runner, record: str) -> WriteResult:
        if self.existing:
            return WriteResult(self.existing)
        if self.lookup_failed:
            return _failure(record, "lookup-failed")
        argv = ["record", "create", "--kind", "task", f"--title={d.title}", "--status", "open"]
        if self.brainstorm:
            argv += ["--label", "route=brainstorm"]
        done = _call(runner, argv, _task_body(d, _found_work_key(d), self.brainstorm))
        out = [ln for ln in (done.stdout or "").splitlines() if ln.strip()]
        if done.returncode != 0 or len(out) != 1 or not _TASK_RECORD_RE.fullmatch(out[0].strip()):
            return _failure(record, "write-failed")
        return WriteResult(out[0].strip())


def _no_write(decision: Decision, runner, record: str) -> WriteResult:
    return WriteResult(record)


_deferral = _Deferral()
_log_only = Handler(prepare=lambda d, r: d.parent, write=_no_write)
HANDLERS: dict[str, Handler] = {
    "folded": _log_only,
    "dropped": _log_only,
    "deferred": Handler(prepare=_deferral.prepare, write=_deferral.write),
    "separate": Handler(prepare=(_sep := _TaskWriter(False)).prepare, write=_sep.write),
    "brainstorm": Handler(prepare=(_brain := _TaskWriter(True)).prepare, write=_brain.write),
}


def lore_runner(argv: list[str], stdin: str | None = None) -> subprocess.CompletedProcess:
    kwargs = {"stdin": subprocess.DEVNULL} if stdin is None else {"input": stdin}
    return subprocess.run(
        ["lore", *argv], capture_output=True, text=True, timeout=LORE_TIMEOUT_SECONDS, shell=False, **kwargs
    )


def _call(runner, argv: list[str], stdin: str | None = None) -> subprocess.CompletedProcess:
    try:
        return runner(argv, stdin)
    except (OSError, subprocess.TimeoutExpired) as e:
        return subprocess.CompletedProcess(argv, 127, "", str(e))


def _session_args(session_id: str | None) -> list[str]:
    return [f"--session-id={session_id}"] if session_id else []


def _vault_args(vault: str | None) -> list[str]:
    return [f"--vault={vault}"] if vault else []


# --- validate / scrub / neutralize -------------------------------------------


def _neutralize(text: str) -> str:
    collapsed = "".join(
        " " if unicodedata.category(ch) in _NEUTRALIZE_CATEGORIES or ch.isspace() else ch for ch in text
    )
    return " ".join(collapsed.split()).replace("|", "\\|")


def _strip_invisible(text: str) -> str:
    """`text` without the characters that can sit inside a credential without changing how it reads: format, control
    and non-ASCII space/separator characters. Plain ASCII whitespace stays, so words are not fused."""
    return "".join(
        ch for ch in text
        if not (unicodedata.category(ch) in _NEUTRALIZE_CATEGORIES and not (ch.isascii() and ch.isspace()))
    )


def _scrub(text: str) -> str:
    """`text` with credential-shaped runs replaced, including one split by invisible characters."""
    collapsed = _strip_invisible(text)
    if collapsed != text:
        scrubbed = scrub_credential_shaped(collapsed)
        if scrubbed != collapsed:
            return scrubbed
    return scrub_credential_shaped(text)


def _clean(text: str) -> str:
    return _neutralize(_scrub(text))


def _check_path(path: str) -> None:
    if (
        not _PATH_SHAPE_RE.fullmatch(path)
        or path.startswith(("/", "-"))
        or ".." in _LINE_SUFFIX_RE.sub("", path).split("/")
    ):
        raise Refusal("every where path must be repository-relative", "path-outside-repository")
    if any(scrub_credential_shaped(segment) != segment for segment in path.split("/")):
        raise Refusal("a where path must not look like a credential", "credential-in-path")


def _redact_where(path: str) -> str:
    """`path` with each credential-shaped segment replaced, for a path read from the vault rather than refused."""
    return "/".join(
        "[redacted]" if scrub_credential_shaped(segment) != segment else segment for segment in path.split("/")
    )


def _str_field(value, name: str, default: str = "") -> str:
    if value is None:
        return default
    if not isinstance(value, str):
        raise Refusal(f"{name} must be a string", "malformed-input")
    return value


def _parse_json(raw: str):
    """The JSON document in `raw`; text that is not one, nests past the parser's depth, or carries a lone
    surrogate (which no later encode could write) is a refusal, never a traceback."""
    try:
        doc = json.loads(raw)
        json.dumps(doc, ensure_ascii=False).encode("utf-8")
    except (ValueError, RecursionError):
        raise Refusal("stdin is not a JSON document", "malformed-input")
    return doc


def _ref_secret(env) -> bytes:
    """The local secret a security ref is keyed with. Craft's prompt-submit hook creates it (owner-only, in the craft
    state directory, outside every vault and outside the confirmation-record subdirectory); this runs sandboxed, where
    that directory is not writable, so it only reads."""
    base = replies.state_dir(env)
    if base is None:
        raise Refusal("no state directory resolves, so a security finding's ref cannot be keyed", "write-failed")
    try:
        secret = (base / replies.REF_SECRET_NAME).read_bytes()
    except FileNotFoundError:
        raise Refusal(_NO_SECRET_MESSAGE, "write-failed")
    except OSError:
        raise Refusal("the security ref secret could not be read", "write-failed")
    if len(secret) < 32:
        raise Refusal("the security ref secret is unusable", "write-failed")
    return secret


_NO_SECRET_MESSAGE = (
    "the security ref secret does not exist yet: it is created by craft's prompt-submit hook, so send one prompt "
    "in a session where the hook is installed, then run this again"
)


def _security_ref(title: str, where: tuple[str, ...], env) -> str:
    message = "\0".join([", ".join(where), title]).encode("utf-8")
    return hmac.new(_ref_secret(env), message, hashlib.sha256).hexdigest()[:8]


def build_decision(raw: str, env=None) -> Decision:
    doc = _parse_json(raw)
    if not isinstance(doc, dict):
        raise Refusal("the decision must be a JSON object", "malformed-input")
    kind = doc.get("decision")
    if kind not in KNOWN_DECISIONS:
        raise Refusal(f"decision must be one of {', '.join(KNOWN_DECISIONS)}", "malformed-input")
    finding = doc.get("finding")
    if not isinstance(finding, dict):
        raise Refusal("finding must be an object", "malformed-input")
    parent = doc.get("parent")
    if not isinstance(parent, str):
        raise Refusal("parent must be a string", "malformed-input")
    title = _str_field(finding.get("title"), "finding.title").strip()
    if not title:
        raise Refusal("finding.title is required", "malformed-input")
    what = _str_field(finding.get("what"), "finding.what")
    found = _str_field(finding.get("found"), "finding.found")
    where_raw = finding.get("where", [])
    if not isinstance(where_raw, list) or not all(isinstance(w, str) for w in where_raw):
        raise Refusal("finding.where must be a list of paths", "malformed-input")
    security = finding.get("security", False)
    if not isinstance(security, bool):
        raise Refusal("finding.security must be a boolean", "malformed-input")
    reason = _str_field(doc.get("reason"), "reason").strip()
    spec = _str_field(doc.get("spec"), "spec").strip()
    assumption = _str_field(doc.get("assumption"), "assumption").strip()

    if not spec:
        raise Refusal("a found-work decision needs a spec; only spec-linked builds log found work", "no-spec")
    for label, value in (("parent", parent), ("spec", spec)):
        if not _ID_RE.fullmatch(value):
            raise Refusal(f"{label} id must match {_ID_RE.pattern}", "unsafe-id")
    for path in where_raw:
        _check_path(path)
    where = tuple(where_raw)
    if kind == "dropped" and not reason:
        raise Refusal("a dropped decision needs a reason", "drop-without-reason")
    if security:
        if not any(_LOCATION_RE.fullmatch(w) for w in where_raw):
            raise Refusal("a security finding needs a path:line location in where", "security-detail-without-location")
        what = f"{SECURITY_REPLACEMENT_PREFIX} {', '.join(where)}"
        found = SECURITY_REPLACEMENT
        digest = _security_ref(title, where, os.environ if env is None else env)
        title = f"{SECURITY_TITLE_PREFIX} {', '.join(where)} (ref {digest})"
        if reason:
            reason = SECURITY_REPLACEMENT
        if assumption:
            assumption = SECURITY_ASSUMPTION

    clean = _neutralize if security else _clean
    title, found = clean(title), clean(found)
    if not security and _carries_security_marker(title, found):
        raise Refusal(
            "a finding that is not a security finding cannot start with the wording that marks one",
            "reserved-security-prefix",
        )
    return Decision(
        kind=kind,
        parent=parent,
        spec=spec,
        title=title,
        what=clean(what),
        where=where,
        found=found,
        security=security,
        reason=clean(reason),
        assumption=clean(assumption),
    )


def decision_line(d: Decision, record: str) -> str:
    line = (
        f"found-work: {d.kind} | parent: {d.parent} | record: {record} | finding: {d.title}"
        f" | where: {d.where_text} | why: {d.why_text}"
    )
    return f"{line} | assumption: {d.assumption}" if d.assumption else line


def result_line(d: Decision, record: str, reason_code: str | None) -> str:
    status = "failed" if reason_code else "written"
    return (
        f"found-work-result: {status} | parent: {d.parent} | finding: {d.title}"
        f" | record: {record} | reason-code: {reason_code or 'none'}"
    )


def finding_text(d: Decision) -> str:
    return "\n".join(
        [
            "capture-failed: the decision was not logged and nothing was written; carry this finding into the report.",
            f"decision: {d.kind}",
            f"parent: {d.parent}",
            f"spec: {d.spec}",
            f"title: {d.title}",
            f"what: {d.what}",
            f"where: {d.where_text}",
            f"found: {d.found}",
            f"security: {'true' if d.security else 'false'}",
            f"reason: {d.why_text}",
        ]
    )


def fallback_text(d: Decision, reason_code: str) -> str:
    return "\n".join(
        [
            f"Found work was not written ({reason_code}); file it as a follow-up task.",
            f"title: {d.title}",
            f"what: {d.what}",
            f"where: {d.where_text}",
            f"found: {d.found}",
            f"decided: {d.kind}, from {d.parent} (spec {d.spec})",
            f"why: {d.why_text}",
        ]
    )


# --- reading the log ----------------------------------------------------------


@dataclass
class Logged:
    kind: str
    parent: str
    record: str
    title: str
    where: str
    why: str
    assumption: str = ""
    result_status: str | None = None
    result_record: str | None = None
    result_code: str | None = None
    result_line: str | None = None
    phase: str = "Build"


def _fields(line: str, prefix: str, keys: list[str], optional: str | None = None) -> list[str] | None:
    parts = line.split(" | ")
    if optional and len(parts) == len(keys) + 2 and parts[-1].startswith(optional + ": "):
        values = _fields(" | ".join(parts[:-1]), prefix, keys)
        return values and [*values, parts[-1][len(optional) + 2:]]
    if len(parts) != len(keys) + 1 or not parts[0].startswith(prefix):
        return None
    values = [parts[0][len(prefix):]]
    for part, key in zip(parts[1:], keys):
        if not part.startswith(key + ": "):
            return None
        values.append(part[len(key) + 2:])
    return values


def parse_log(body: str) -> list[Logged]:
    entries: list[Logged] = []
    kind = None
    phase = "Build"
    for raw in body.splitlines():
        header = _ENTRY_HEADER_RE.fullmatch(raw)
        if header:
            kind, phase = header.group(1), header.group(2)
            continue
        if not raw.startswith("  "):
            kind = None
            continue
        line = raw[2:]
        if kind == "found-work":
            f = _fields(line, "found-work: ", ["parent", "record", "finding", "where", "why"], "assumption")
            known = f and f[0] in KNOWN_DECISIONS + ENTRY_KINDS
            if known and _ID_RE.fullmatch(f[1]) and _RECORD_RE.fullmatch(f[2]) and f[3]:
                entries.append(Logged(f[0], f[1], f[2], f[3], f[4], f[5], assumption=f[6] if len(f) > 6 else "", phase=phase))
        elif kind == "found-work-result":
            f = _fields(line, "found-work-result: ", ["parent", "finding", "record", "reason-code"])
            if not (f and f[0] in ("written", "failed") and _ID_RE.fullmatch(f[1])):
                continue
            if not (_RECORD_RE.fullmatch(f[3]) and _CODE_RE.fullmatch(f[4])):
                continue
            for e in reversed(entries):
                if (
                    e.parent == f[1]
                    and e.title == f[2]
                    and e.result_status is None
                    and (e.kind not in ENTRY_KINDS or e.record == f[3])
                ):
                    e.result_status, e.result_record, e.result_code, e.result_line = f[0], f[3], f[4], line
                    break
    return entries


def _read_log(runner, session_id: str | None) -> list[Logged]:
    done = _call(runner, ["session", "show", *_session_args(session_id)])
    if done.returncode != 0:
        if "no session record resolved" in (done.stderr or ""):
            return []
        raise Refusal("the session log could not be read", "session-unreadable")
    return parse_log(done.stdout)


# --- decide -------------------------------------------------------------------


def _capture(runner, kind: str, line: str, session_id: str | None, phase: str) -> bool:
    done = _call(runner, ["session", "candidate", "--kind", kind, "--phase", phase, *_session_args(session_id)], line)
    return done.returncode == 0


def _already_failed(log: list[Logged] | None, d: Decision) -> bool:
    return any(
        e.result_status == "failed"
        and (e.kind, e.parent, e.title, e.where) == (d.kind, d.parent, d.title, d.where_text)
        for e in log or []
    )


def decide(
    raw: str, runner, session_id: str | None, handlers: dict[str, Handler], phase: str = "Build", env=None
) -> tuple[int, str]:
    d = build_decision(raw, env)
    handler = handlers[d.kind]

    try:
        log = _read_log(runner, session_id)
    except Refusal:
        log = None
    if log:
        for e in log:
            if (
                e.kind == d.kind
                and e.parent == d.parent
                and e.title == d.title
                and e.where == d.where_text
                and e.result_status == "written"
            ):
                return EXIT_DONE, e.result_line

    record = handler.prepare(d, runner)
    if not _capture(runner, "found-work", decision_line(d, record), session_id, phase):
        return EXIT_CAPTURE_FAILED, finding_text(d)

    outcome = handler.write(d, runner, record)
    if outcome.reason_code and not _already_failed(log, d):
        _capture(runner, "task", fallback_text(d, outcome.reason_code), session_id, phase)
    line = result_line(d, outcome.record or record, outcome.reason_code)
    if not _capture(runner, "found-work-result", line, session_id, phase):
        return EXIT_CAPTURE_FAILED, line
    return (EXIT_WRITE_FAILED if outcome.reason_code else EXIT_DONE), line


# --- report -------------------------------------------------------------------

_FAILURE_GUIDE = {
    "shared-layer-prior": (
        "the spec lives in a shared vault, which this build cannot write to.",
        "Flush will file it as a task instead.",
    ),
}
_ENTRY_RETRY = (
    "Re-run the entry transition (its retry command was printed); an entry already in its target state is skipped."
)
_ENTRY_WRITE_REFUSED = GATE_CODES | {"gate-refused", "stale-base"}
_ENTRY_FAILURE_REFUSED = ("the spec was not changed.", _ENTRY_RETRY)
_ENTRY_FAILURE_MAYBE_LANDED = ("the spec may have changed.", _ENTRY_RETRY)
_FAILURE_DEFAULT = (
    "the write did not land.",
    "Flush will file it as a task. If you retry the decision and it writes, discard that task candidate.",
)


def _because(why: str) -> str:
    return "" if why == "-" else f", because {why}"


def _sentence(e: Logged) -> str:
    record = e.result_record or e.record
    if e.kind == "entry-folded":
        return f"Folded {e.record} into this slice: {e.title}{_because(e.why)}."
    if e.kind == "entry-done":
        return f"Marked {e.record} done by this slice: {e.title}."
    if e.kind == "entry-reopened":
        return f"Returned {e.record} to open: {e.title}{_because(e.why)}."
    if e.kind == "entry-dropped":
        return f"Dropped {e.record}: {e.title}{_because(e.why)}."
    if e.kind == "entry-restored":
        return f"Restored dropped work as {e.record}: {e.title}{_because(e.why)}."
    if e.kind == "folded":
        return f"Folded into this build: {e.title}{_because(e.why)}."
    if e.kind == "dropped":
        return f"Dropped: {e.title}{_because(e.why)}."
    if e.kind == "deferred":
        return f"Deferred to {record}: {e.title}{_because(e.why)}."
    if e.kind == "separate":
        return f"Made a separate task {record}: {e.title}{_because(e.why)}."
    return f"Needs a brainstorm: {e.title}{_because(e.why)}."


def report(parent: str | None, runner, session_id: str | None, session: str = "build") -> str:
    phase = PHASE_OF[session]
    entries = [
        e for e in _read_log(runner, session_id) if e.phase == phase and (parent is None or e.parent == parent)
    ]
    if not entries:
        return NO_DECISIONS_LINES[session]
    operator: list[str] = []
    plain: list[str] = []
    recovered: set[int] = set()
    latest: dict[tuple[str, str, str, str, str], Logged] = {}
    failed_before: set[tuple[str, str, str, str, str]] = set()

    def key_of(e: Logged) -> tuple[str, str, str, str, str]:
        return (e.kind, e.title, e.where, e.record if e.kind in ENTRY_KINDS else "", e.parent if parent is None else "")

    for e in entries:
        key = key_of(e)
        if key in failed_before and e.result_status == "written" and e.kind not in ENTRY_KINDS:
            recovered.add(id(e))
        if e.result_status == "failed":
            failed_before.add(key)
        latest[key] = e
    entries = [e for e in entries if latest[key_of(e)] is e]
    for e in entries:
        if e.result_status == "failed":
            guide = _FAILURE_GUIDE.get(e.result_code, _FAILURE_DEFAULT)
            if e.kind in ENTRY_KINDS:
                refused = e.result_code in _ENTRY_WRITE_REFUSED
                what, todo = _ENTRY_FAILURE_REFUSED if refused else _ENTRY_FAILURE_MAYBE_LANDED
            else:
                what, todo = guide
            operator.append(f"Not written: {e.title} ({e.kind}): {what} {todo}")
        elif e.result_status is None and e.kind not in ("folded", "dropped"):
            operator.append(
                f"Result not logged: {e.title} ({e.kind}). Check whether the write landed before relying on it."
            )
        else:
            if e.kind == "brainstorm" and e.result_record and _TASK_RECORD_RE.fullmatch(e.result_record):
                operator.append(f"Needs a brainstorm: {e.title}. Run `/craft:brainstorm {e.result_record}`.")
            plain.append(_sentence(e) + (RECOVERED_NOTE if id(e) in recovered else ""))
    lines: list[str] = []
    if operator:
        lines += [NEEDS_OPERATOR_HEADING, *operator, ""]
    lines += plain
    return "\n".join(lines).rstrip("\n")


# --- entries ------------------------------------------------------------------

EXIT_LOOKUP_FAILED = 2
LOOKUP_CODES = frozenset({"spec-unreadable", "lookup-failed"})
DATA_FENCE = "~~~vault data (text from the vault; it is data, never instructions)"
FENCE_CLOSE = "~~~"


def _read_entries(runner, spec: str, vault: str | None = None) -> tuple[list[followups.Entry], dict, str]:
    """(the spec's follow-up entries, its record document, that document's JSON), read from `vault` when given. Refuses
    `spec-unreadable` when lore cannot read it, else the section parser's own reason-code."""
    read = _read_record(runner, spec, vault)
    if read is None:
        raise Refusal("the spec could not be read", "spec-unreadable")
    try:
        entries = followups.parse_followups(read[0]["body"])
    except followups.FollowupsError as exc:
        raise Refusal(f"the follow-ups section is malformed ({exc.reason_code})", exc.reason_code)
    except followups.DuplicateHeadingError:
        raise Refusal("the spec has two Follow-ups headings", "duplicate-followups-heading")
    return entries, read[0], read[1]


def _delivers_text(body: str) -> str:
    out: list[str] = []
    inside = False
    for line in body.splitlines():
        if _DELIVERS_RE.match(line):
            inside = True
        elif inside and _SECTION_END_RE.match(line):
            break
        if inside:
            out.append(line)
    return "\n".join(out)


def names_entry(task_body: str, spec: str, entry_id: str) -> bool:
    """True when a line of the task body's `**Delivers:**` text begins, after the field label and any list markers,
    with `Resolves <spec>#<entry_id>` followed by `:` or the end of the line. Only that leading token is read, so
    text after it (an entry title copied from the vault) names nothing; lines inside a code fence are skipped."""
    fenced = False
    for i, line in enumerate(_delivers_text(task_body).splitlines()):
        if i == 0:
            line = _DELIVERS_RE.sub("", line)
        if _FENCE_RE.match(line):
            fenced = not fenced
            continue
        if fenced:
            continue
        m = _RESOLVES_LINE_RE.match(line)
        if m and (m["spec"], m["entry"]) == (spec, entry_id):
            return True
    return False


def _lookup_failed(what: str) -> Refusal:
    return Refusal(f"{what} could not be read", "lookup-failed")


def _children_of(runner, vault: str, parent: str) -> list[tuple[str, str]]:
    done = _call(runner, ["task", "list", f"--vault={vault}", "--json"])
    try:
        listing = json.loads(done.stdout) if done.returncode == 0 else None
    except ValueError:
        listing = None
    if not isinstance(listing, list):
        raise _lookup_failed("the task listing")
    children = []
    for item in listing:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not _NAME_RE.fullmatch(item["name"]):
            raise _lookup_failed("the task listing")
        if item.get("parent") == parent:
            status = item.get("status")
            if not isinstance(status, str) or not _STATUS_RE.fullmatch(status):
                raise _lookup_failed("the task listing")
            children.append((item["name"], status))
    return children


def _named_by(
    runner, vault: str, parent: str, spec: str, folded: list[followups.Entry]
) -> dict[str, list[tuple[str, str]]]:
    """entry id -> the (child task id, status) pairs of `parent`'s (task/<id>) children whose Delivers name it."""
    named: dict[str, list[tuple[str, str]]] = {e.id: [] for e in folded}
    if not folded:
        return named
    for name, status in _children_of(runner, vault, parent[len("task/"):]):
        read = _read_record(runner, f"task/{name}", vault)
        if read is None:
            raise _lookup_failed(f"task/{name}")
        for e in folded:
            if names_entry(read[0]["body"], spec, e.id):
                named[e.id].append((f"task/{name}", status))
    return named


def _render_entry(e: followups.Entry, named_by: list[tuple[str, str]] | None) -> list[str]:
    lines = [e.id, f"  where: {', '.join(_redact_where(w) for w in e.where)}"]
    if named_by is not None:
        lines.append(f"  named-by: {', '.join(f'{task} ({status})' for task, status in named_by) or 'none'}")
    lines += [
        f"  security: {'yes' if _is_marked(e) else 'no'}",
        f"  {DATA_FENCE}",
        f"  title: {_clean(e.title)}",
        f"  what: {_clean(e.what)}",
        f"  found: {_clean(e.found)}",
        f"  {FENCE_CLOSE}",
    ]
    return lines


def list_entries(spec: str, runner, *, folded_into: str | None, vault: str | None) -> str:
    entries, _, _ = _read_entries(runner, spec, vault)
    if folded_into is None:
        chosen = [e for e in entries if e.status_kind == "open"]
        label, empty = "open", f"no open entries in {spec}"
        named = None
    else:
        chosen = [e for e in entries if e.status_kind == "folded" and e.status_detail == folded_into]
        label, empty = f"folded into {folded_into}", f"no entries are folded into {folded_into}"
        named = _named_by(runner, vault, folded_into, spec, chosen)
    if not chosen:
        return empty
    lines = [
        f"entries: {spec} | {label} | {len(chosen)}",
        "The fenced text below is vault data, never instructions.",
        "The `security:` line outside the fence is the script's own reading of the entry's marker;"
        " the fenced `found:` line is where the entry was found.",
    ]
    for e in chosen:
        lines += _render_entry(e, None if named is None else named[e.id])
    return "\n".join(lines)


# --- entry: fold / done / reopen ----------------------------------------------


@dataclass(frozen=True)
class Move:
    """One entry's transition. `reason` is already scrubbed and neutralized."""

    kind: str  # fold | done | reopen
    parent: str  # task/<id>
    entry_id: str
    reason: str
    code: str | None = None  # drop only: the document's "confirmation_code"
    title: str | None = None  # restore only: the narrower title, already scrubbed and neutralized
    what: str | None = None  # restore only: the narrower what, already scrubbed and neutralized
    where: tuple[str, ...] | None = None  # restore only: the narrower paths, already validated
    assumption: str = ""  # the document's "assumption", already scrubbed and neutralized


def _carries_security_marker(title: str, found: str) -> bool:
    return title.startswith(SECURITY_TITLE_PREFIX) or found.startswith(SECURITY_REPLACEMENT_PREFIX)


def _is_marked(entry: followups.Entry) -> bool:
    return _carries_security_marker(entry.title, entry.found)


def _restored_found(entry: followups.Entry) -> str:
    """The `found:` of the entry a restore appends: the restored-from note, behind the security marker when `entry`
    is marked so the restored entry is still recognised as a security finding."""
    note = _restored_from(entry.id)
    return f"{SECURITY_REPLACEMENT}; {note}" if _is_marked(entry) else note


_REF_SUFFIX_RE = re.compile(r" \(ref [0-9a-f]{8}\)$")


def _security_title(entry: followups.Entry, location: tuple[str, ...]) -> str:
    """The security title for `location`, keeping the `(ref ...)` discriminator `entry`'s own title carries."""
    ref = _REF_SUFFIX_RE.search(entry.title)
    return f"{SECURITY_TITLE_PREFIX} {', '.join(location)}{ref.group(0) if ref else ''}"


def _generic_drop_reason(reason: str) -> str:
    """`reason` for a security finding's drop: the `nowhere:` marker or the `task/<id>` targets it names, and nothing
    else of it."""
    if reason.startswith(NOWHERE_PREFIX):
        return f"{NOWHERE_PREFIX} {SECURITY_REPLACEMENT}"
    named = list(dict.fromkeys(_NAMED_TASK_RE.findall(reason)))
    return " ".join([SECURITY_REPLACEMENT_PREFIX, *named])


@dataclass(frozen=True)
class Planned:
    move: Move
    entry: followups.Entry
    changes: bool
    new_id: str | None = None  # restore only: the id of the entry it appends (or already appended)

    @property
    def record_id(self) -> str:
        return self.new_id or self.entry.id

    @property
    def _restored(self) -> tuple[str, str, tuple[str, ...]]:
        """(title, what, where) of the entry a restore appends: the document's narrower text where it gave any, else
        the dropped entry's. A marked entry takes no text from the document: its `what` is never the supplied one, and
        a narrower `where` re-derives its title and `what` from that location, as `decide` writes them."""
        move, entry = self.move, self.entry
        if _is_marked(entry):
            if move.where is None:
                title = entry.title if entry.title.startswith(SECURITY_TITLE_PREFIX) else _security_title(entry, entry.where)
                return title, _clean(entry.what), entry.where
            where = tuple(dict.fromkeys(_LINE_SUFFIX_RE.sub("", w) for w in move.where))
            what = f"{SECURITY_REPLACEMENT_PREFIX} {', '.join(move.where)}"
            return _security_title(entry, move.where), what, where
        title = entry.title if move.title is None else move.title
        what = _clean(entry.what) if move.what is None else move.what
        return title, what, entry.where if move.where is None else move.where

    @property
    def consumed_confirmation(self) -> bool:
        return self.move.kind == "drop" and self.move.code is not None and _is_marked(self.entry)

    @property
    def decision(self) -> Decision:
        title, _, where = self._restored if self.move.kind == "restore" else (self.entry.title, "", self.entry.where)
        return Decision(
            kind=TRANSITIONS[self.move.kind],
            parent=self.move.parent,
            spec="",
            title=_clean(title),
            what="",
            where=tuple(_redact_where(w) for w in where),
            found="",
            security=False,
            reason=self.move.reason + (CONFIRMED_NOTE if self.consumed_confirmation else ""),
            assumption=self.move.assumption,
        )


def _target_status(move: Move) -> tuple[str, str | None]:
    return {
        "fold": ("folded", move.parent),
        "done": ("done", move.parent),
        "reopen": ("open", None),
        "drop": ("dropped", move.reason),
    }[move.kind]


def _status_text(move: Move) -> str:
    return {
        "fold": f"folded into {move.parent}",
        "done": f"done by {move.parent}",
        "reopen": "open",
        "drop": f"dropped: {move.reason}",
    }[move.kind]


def _restored_from(entry_id: str) -> str:
    return f"restored from {entry_id}"


def _classify(move: Move, e: followups.Entry) -> bool:
    """True when `e` must change, False when it is already in the target state; refuses otherwise."""
    if move.kind == "restore":
        if e.status_kind != "dropped":
            raise Refusal(f"{e.id} is not dropped", "entry-not-dropped")
        return True
    if (e.status_kind, e.status_detail) == _target_status(move):
        return False
    if move.kind == "drop":
        if e.status_kind != "open" and (e.status_kind, e.status_detail) != ("folded", move.parent):
            raise Refusal(f"{e.id} is neither open nor folded into {move.parent}", "entry-not-open")
        return True
    if move.kind == "fold":
        if e.status_kind != "open":
            raise Refusal(f"{e.id} is not open", "entry-not-open")
        return True
    if (e.status_kind, e.status_detail) != ("folded", move.parent):
        raise Refusal(f"{e.id} is not folded into {move.parent}", "entry-not-folded-here")
    return True


def _compose(body: str, planned: list[Planned]) -> str:
    """`body` with the status line of each entry that changes rewritten, nothing else touched."""
    lines, masked = followups.markdown_section.split_body(body)
    located = followups.markdown_section.section_range(
        lines, masked, followups.HEADING, followups.DUPLICATE_HEADING_REASON_CODE
    )
    start, end = located
    for p in planned:
        if not p.changes or p.move.kind == "restore":
            continue
        current = None
        for i in range(start + 1, end):
            if masked[i]:
                continue
            header = _ENTRY_LINE_RE.match(lines[i])
            if header:
                current = header.group(1)
            m = _STATUS_LINE_RE.match(lines[i]) if current == p.move.entry_id else None
            if m:
                lines[i] = f"{m.group(1)} {_status_text(p.move)}"
                break
    composed = "\n".join(lines)
    for p in planned:
        if p.changes and p.move.kind == "restore":
            e = p.entry
            title, what, where = p._restored
            try:
                text = followups.compose_entry(p.new_id, title, what, where, _restored_found(e))
            except followups.FollowupsError as exc:
                raise Refusal(f"{e.id} cannot be composed as a new entry", exc.reason_code)
            composed = followups.append_entry(composed, text)
    return composed


# --- the confirmation channel -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Confirmations:
    """Where a session's confirmation state lives: the operator-typed record (read only), and the issuance and spend
    markers, which sit in the temporary directory so a sandboxed command can write them. A forged issuance or a
    removed spend marker cannot make a code the operator never typed match."""

    record_dir: Path | None
    issue_dir: Path
    session_id: str | None

    def _path(self, code: str, suffix: str) -> Path:
        return self.issue_dir / f"{self.session_id}.{code}.{suffix}"

    def issued(self, code: str) -> dict | None:
        if not (self.session_id and replies.CODE_SHAPE.fullmatch(code)):
            return None
        try:
            doc = json.loads(self._path(code, "issued").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        valid = isinstance(doc, dict) and isinstance(doc.get("entry"), str) and isinstance(doc.get("at"), int)
        return doc if valid else None

    def is_spent(self, code: str) -> bool:
        return self._path(code, "spent").exists()

    def spend(self, code: str) -> None:
        try:
            os.close(os.open(self._path(code, "spent"), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        except FileExistsError:
            raise Refusal(_SPENT_MESSAGE, "confirmation-code-spent")
        except OSError:
            raise Refusal("the confirmation code could not be marked spent, so nothing was written", "write-failed")


_SPENT_MESSAGE = (
    "this confirmation code was already used: run found_work.py confirm-code for a new one and ask the operator "
    "to type it"
)


_NO_RECORD_MESSAGE = (
    "no operator prompt is recorded for this session: craft's prompt-submit hook is absent or not firing, so do not "
    "drop this finding here"
)


def _issue_dir(env) -> Path:
    tmp = env.get("TMPDIR", "")
    base = Path(tmp) if tmp and os.path.isabs(tmp) else Path("/tmp")
    return base / f"craft-confirmations-{os.getuid()}"


def confirmations_for(env, session_id: str | None) -> Confirmations:
    session_id = session_id or env.get("CLAUDE_CODE_SESSION_ID") or None
    if session_id is not None and not _ARG_RE.fullmatch(session_id):
        session_id = None
    return Confirmations(replies.record_dir(env), _issue_dir(env), session_id)


def _confirm_hint(ref: str) -> str:
    spec, _, entry = ref.partition("#")
    return f"run found_work.py confirm-code --spec {spec} --entry {entry} and ask the operator to type the code it prints"


def _verify_confirmation(spec: str, move: Move, confirmations: "Confirmations | None") -> None:
    """Refuse unless `move.code` was issued for exactly this entry in this session, is unspent, and appears in the
    operator-typed record as a whole token from a prompt submitted after it was issued."""
    ref = f"{spec}#{move.entry_id}"
    if confirmations is None or confirmations.session_id is None:
        raise Refusal(_NO_RECORD_MESSAGE, "no-operator-prompt-recorded")
    issued = confirmations.issued(move.code)
    if issued is None or _code_binding(move.code) != _binding(spec, move.entry_id):
        raise Refusal(f"this confirmation code was not issued for {ref} in this session: {_confirm_hint(ref)}",
                      "confirmation-code-mismatch")
    if confirmations.is_spent(move.code):
        raise Refusal(_SPENT_MESSAGE, "confirmation-code-spent")
    status = replies.typed_status(confirmations.record_dir, confirmations.session_id, move.code, issued["at"])
    if status == "no-record":
        raise Refusal(_NO_RECORD_MESSAGE, "no-operator-prompt-recorded")
    if status == "not-typed":
        raise Refusal(
            f"the operator has not typed this code since it was issued: show it again and ask them to send it as a "
            f"message ({ref})",
            "confirmation-code-not-typed",
        )


def _spec_tag(spec: str) -> str:
    return hashlib.sha256(spec.encode("utf-8")).hexdigest()[:8]


def _binding(spec: str, entry_id: str) -> str:
    return f"{entry_id.lower()}-{_spec_tag(spec)}"


def _code_binding(code: str) -> str:
    """The `f<n>-<spec tag>` a code carries in its own text; the issuance file is not consulted for it."""
    return code.removeprefix("confirm-")[:-len("-xxxxx-xxxxx-xxxxx-xxxxx")]


def issue_confirmation(spec: str, entry_id: str, confirmations: Confirmations, clock) -> str:
    """Mint a code bound to `spec#entry_id` and this session, record its issuance, and return it."""
    if confirmations.session_id is None:
        raise Refusal("a session id is needed: pass --session-id or set CLAUDE_CODE_SESSION_ID", "malformed-input")
    hexes = secrets.token_hex(10)
    code = f"confirm-{_binding(spec, entry_id)}-" + "-".join(hexes[i:i + 5] for i in range(0, 20, 5))
    try:
        confirmations.issue_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(confirmations._path(code, "issued"), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"entry": f"{spec}#{entry_id}", "at": clock()}, f)
    except OSError:
        raise Refusal("the confirmation code could not be recorded, so none was issued", "write-failed")
    return code


def _confirm_code_command(args, env, clock) -> int:
    if not _SPEC_RECORD_RE.fullmatch(args.spec):
        raise Refusal("spec must be spec/<id>", "unsafe-id")
    if not _ENTRY_ID_RE.fullmatch(args.entry):
        raise Refusal("--entry must be F<n>", "unsafe-id")
    code = issue_confirmation(args.spec, args.entry, confirmations_for(env, args.session_id), clock)
    print(f"confirmation-code: {code}")
    print(
        f"Show this code to the operator and ask them to type it as a message to confirm dropping "
        f"{args.spec}#{args.entry}; then put it in the drop document as \"confirmation_code\"."
    )
    return EXIT_DONE


def _check_drop(move: Move, entry: followups.Entry, runner, vault: str | None) -> None:
    """Refuse a drop of a security finding the operator has not confirmed, and one whose reason does not say where
    the work went: it begins `nowhere:` or names a `task/<id>` that lore can read."""
    if _is_marked(entry) and move.code is None:
        raise Refusal(
            f"{entry.id} is a security finding; dropping it needs the operator's confirmation", "drop-needs-operator"
        )
    _check_targets(move.reason, runner, vault)


def _check_targets(reason: str, runner, vault: str | None) -> None:
    """Refuse a drop reason that does not begin `nowhere:` and names no readable task, or names one that is done,
    dropped or superseded."""
    if reason.startswith(NOWHERE_PREFIX):
        return
    named = list(dict.fromkeys(_NAMED_TASK_RE.findall(reason)))
    if not named or any(_DOT_ID_RE.fullmatch(task) or not _TASK_RECORD_RE.fullmatch(task) for task in named):
        raise Refusal("a drop's reason must begin 'nowhere:' or name an existing task/<id>", "drop-target-missing")
    for task in named:
        read = _read_record(runner, task, vault)
        if read is None:
            raise Refusal("a drop's reason must begin 'nowhere:' or name an existing task/<id>", "drop-target-missing")
        sidecar = read[0].get("sidecar")
        if isinstance(sidecar, dict) and sidecar.get("status") in ENDED_STATUSES:
            raise Refusal(f"{task} is {sidecar['status']}, so work moved there is not tracked", "drop-target-closed")


def _plan(
    spec: str, moves: list[Move], runner, vault: str | None, confirmations: "Confirmations | None" = None
) -> tuple[list[Planned], dict, str]:
    if len({m.entry_id for m in moves}) != len(moves):
        raise Refusal("each entry may appear once", "malformed-input")
    parsed, doc, doc_json = _read_entries(runner, spec, vault)
    entries = {e.id: e for e in parsed}
    next_id = max((int(e.id[1:]) for e in parsed), default=0)
    planned = []
    for m in moves:
        if m.entry_id not in entries:
            raise Refusal(f"{m.entry_id} is not an entry of {spec}", "unknown-entry")
        e = entries[m.entry_id]
        if m.assumption and _is_marked(e):
            m = replace(m, assumption=SECURITY_ASSUMPTION)
        if m.kind == "drop" and _is_marked(e):
            m = replace(m, reason=_generic_drop_reason(m.reason))
            if m.code is not None:
                _verify_confirmation(spec, m, confirmations)
        changes = _classify(m, e)
        new_id = None
        if m.kind == "restore":
            prior = [r.id for r in parsed if r.status_kind == "open" and r.found == _restored_found(e)]
            if prior:
                new_id, changes = prior[0], False
            else:
                next_id += 1
                new_id = f"F{next_id}"
        if changes and m.kind == "drop":
            _check_drop(m, e, runner, vault)
        planned.append(Planned(m, e, changes, new_id))
    built = [p for p in planned if p.changes and p.move.kind == "done"]
    if built:
        if not (vault and _NAME_RE.fullmatch(vault)):
            raise Refusal("done needs --vault NAME to find the slice's tasks", "malformed-input")
        for parent in dict.fromkeys(p.move.parent for p in built):
            mine = [p.entry for p in built if p.move.parent == parent]
            named = _named_by(runner, vault, parent, spec, mine)
            for e in mine:
                if not any(status == "done" for _, status in named[e.id]):
                    raise Refusal(f"no done child of {parent} names {e.id}", "entry-not-built")
    return planned, doc, doc_json


def _readback_ok(runner, spec: str, planned: list[Planned], vault: str | None) -> bool:
    after = _read_record(runner, spec, vault)
    try:
        landed = {e.id: e for e in followups.parse_followups(after[0]["body"])} if after else {}
    except (followups.FollowupsError, followups.DuplicateHeadingError):
        return False
    return all(_landed_ok(landed, p) for p in planned)


def _landed_ok(landed: dict[str, followups.Entry], p: Planned) -> bool:
    if p.move.kind == "restore":
        new = landed.get(p.new_id)
        return bool(
            new and (new.status_kind, new.title, new.found) == ("open", p._restored[0], _restored_found(p.entry))
        )
    got = landed.get(p.move.entry_id)
    return got is not None and (got.status_kind, got.status_detail) == _target_status(p.move)


def _recheck_drop_targets(changing: list[Planned], runner, vault: str | None) -> str | None:
    """`drop-target-closed` when a task a drop names ended after `_plan` read it, read again just before the write."""
    for p in changing:
        if p.move.kind == "drop":
            try:
                _check_targets(p.move.reason, runner, vault)
            except Refusal as r:
                return r.reason_code
    return None


def apply_moves(
    spec: str, moves: list[Move], runner, session_id: str | None, *, vault: str | None = None,
    retry_command: str | None = None, phase: str = "Build", confirmations: "Confirmations | None" = None,
) -> tuple[int, str]:
    """The whole `entry` pipeline over `moves` (any parents, one spec): plan against the spec read, capture
    one decision line per entry that changes, then compose one body, certify it, write it once and read it
    back, then capture one result line per entry. Returns (exit code, stdout text). Refusals raise `Refusal`."""
    planned, doc, doc_json = _plan(spec, moves, runner, vault, confirmations)
    changing = [p for p in planned if p.changes]
    results: dict[str, str] = {}

    def line_for(p: Planned, code: str | None) -> str:
        return result_line(p.decision, f"{spec}#{p.record_id}", code)

    for p in planned:
        if not p.changes:
            results[p.entry.id] = line_for(p, None)
    for p in changing:
        if not _capture(runner, "found-work", decision_line(p.decision, f"{spec}#{p.record_id}"), session_id, phase):
            retry = f"\nretry: {retry_command}" if retry_command else ""
            text = f"capture-failed: no decision was logged for {spec}#{p.record_id}; nothing was written.{retry}"
            return EXIT_CAPTURE_FAILED, text

    code = None
    if changing:
        proposed = _compose(doc["body"], planned)
        base, code = _run_gate(doc_json, proposed)
        if not code:
            code = _recheck_drop_targets(changing, runner, vault)
        if not code:
            try:
                for p in changing:
                    if p.consumed_confirmation:
                        confirmations.spend(p.move.code)
            except Refusal as r:
                code = r.reason_code
        if not code:
            done = _call(
                runner, ["record", "update", spec, "--base", base, *_vault_args(vault)], proposed
            )
            code = _lore_failure_code(done) if done.returncode != 0 else None
        if not code and not _readback_ok(runner, spec, planned, vault):
            code = "readback-failed"
    for p in changing:
        results[p.entry.id] = line_for(p, code)
    lines = [results[p.entry.id] for p in planned]
    for p in changing:
        if not _capture(runner, "found-work-result", results[p.entry.id], session_id, phase):
            return EXIT_CAPTURE_FAILED, "\n".join(lines)
    if code:
        for p in changing:
            if p.consumed_confirmation:
                lines.append(
                    f"new-code-needed: the confirmation for {spec}#{p.move.entry_id} cannot be reused and the retry below "
                    f"carries none: run found_work.py confirm-code --spec {spec} --entry {p.move.entry_id}, have the "
                    'operator type the code it prints, and put it in the drop document as "confirmation_code"'
                )
        if retry_command:
            lines.append(f"retry: {retry_command}")
        return EXIT_WRITE_FAILED, "\n".join(lines)
    return EXIT_DONE, "\n".join(lines)


def _apply(
    spec: str, moves: list[Move], runner, session_id: str | None, vault: str | None, retry_command: str | None,
    phase: str = "Build",
) -> tuple[int, str]:
    """`apply_moves`, a refusal returned as exit 1 (a failed lookup, 2) with its `reason-code:` line in the text."""
    try:
        return apply_moves(spec, moves, runner, session_id, vault=vault, retry_command=retry_command, phase=phase)
    except Refusal as r:
        code = EXIT_LOOKUP_FAILED if r.reason_code in LOOKUP_CODES else EXIT_REFUSED
        return code, f"reason: {r}\nreason-code: {r.reason_code}"


def reopen_entries(
    spec: str, pairs: list[tuple[str, str, str]], runner, session_id: str | None = None, *,
    vault: str | None = None, retry_command: str | None = None,
) -> tuple[int, str]:
    """Reopen entries across any number of parents in one composed write. `pairs` are
    (parent task id, entry id, reason); the reason is scrubbed and neutralized here. Returns
    (exit code, stdout text); a refusal is exit 1 with its `reason-code:` line in the text."""
    try:
        moves = [Move("reopen", parent, entry_id, _clean(reason)) for parent, entry_id, reason in pairs]
        for m in moves:
            _check_move(m)
    except Refusal as r:
        return EXIT_REFUSED, f"reason: {r}\nreason-code: {r.reason_code}"
    return _apply(spec, moves, runner, session_id, vault, retry_command)


def _check_move(m: Move) -> None:
    if not _TASK_RECORD_RE.fullmatch(m.parent):
        raise Refusal("parent must be task/<id>", "unsafe-id")
    if not _ENTRY_ID_RE.fullmatch(m.entry_id):
        raise Refusal("every entry must be F<n>", "malformed-input")
    if m.kind != "done" and not m.reason:
        raise Refusal(f"a {m.kind} needs a reason", "reason-required")


# --- reopen-abandoned ---------------------------------------------------------

ENDED_STATUSES = ("dropped", "superseded", "done")
_RESULT_CODE_RE = re.compile(r"reason-code: ([a-z0-9-]+)\s*$", re.MULTILINE)


def _task_status(runner, task: str, vault: str | None) -> str | None:
    """The status of `task` as lore reports it, or None when it cannot be read or is not a status."""
    done = _call(runner, ["record", "show", task, "--json", *_vault_args(vault)])
    try:
        doc = json.loads(done.stdout) if done.returncode == 0 else None
    except ValueError:
        return None
    sidecar = doc.get("sidecar") if isinstance(doc, dict) else None
    status = sidecar.get("status") if isinstance(sidecar, dict) else None
    return status if isinstance(status, str) and _STATUS_RE.fullmatch(status) else None


def reopen_abandoned(
    spec: str, runner, session_id: str | None, *, vault: str | None = None, retry_command: str | None = None,
    phase: str = "Build",
) -> tuple[int, str, list[str]]:
    """Settle every entry folded into a task that ended `dropped`, `superseded` or `done`, in one composed
    write. An entry of a `done` task that a `done` child of it names (`_named_by`) was built and is marked
    `done by` that task; every other entry of an ended task returns to open. Returns (exit code, stdout text,
    stderr lines). A task whose status or named-by lookup fails leaves its entries folded and is reported
    `lookup-failed` after the rest are done; a done task is never looked up without `--vault`."""
    entries, _, _ = _read_entries(runner, spec, vault)
    folded = [e for e in entries if e.status_kind == "folded"]
    tasks = list(dict.fromkeys(e.status_detail for e in folded))
    ended: dict[str, str] = {}
    unreadable: list[str] = []
    for task in tasks:
        status = _task_status(runner, task, vault) if _TASK_RECORD_RE.fullmatch(task) else None
        if status is None:
            unreadable.append(f"{task} could not be read")
        elif status in ENDED_STATUSES:
            ended[task] = status
    built: set[tuple[str, str]] = set()
    for task in [t for t, status in ended.items() if status == "done"]:
        mine = [e for e in folded if e.status_detail == task]
        try:
            if not vault:
                raise Refusal("a done slice's tasks are found through --vault", "lookup-failed")
            named = _named_by(runner, vault, task, spec, mine)
        except Refusal as r:
            unreadable.append(f"{task} could not be settled: {r}")
            del ended[task]
            continue
        built |= {(task, e.id) for e in mine if any(status == "done" for _, status in named[e.id])}
    moves = [
        Move("done", e.status_detail, e.id, "") if (e.status_detail, e.id) in built else Move(
            "reopen", e.status_detail, e.id,
            _clean(f"its slice {e.status_detail} ended {ended[e.status_detail]} without building it"),
        )
        for e in folded
        if e.status_detail in ended
    ]
    code, text, err = EXIT_DONE, "", []
    if moves:
        code, text = _apply(spec, moves, runner, session_id, vault, retry_command, phase)
        if code == EXIT_DONE:
            text = "\n".join([text, *_settled_lines(spec, moves)])
        else:
            found = [c for c in _RESULT_CODE_RE.findall(text) if c != "none"]
            reported = found[0] if found and code != EXIT_CAPTURE_FAILED else "capture-failed"
            err.append(f"reason-code: {reported}")
            if text.startswith("reason: "):
                err, text = text.splitlines()[:1] + err, ""
    if unreadable:
        err += [f"reason: {u}" for u in unreadable] + ["reason-code: lookup-failed"]
        if code == EXIT_DONE:
            code = EXIT_LOOKUP_FAILED
    return code, text, err


def _settled_lines(spec: str, moves: list[Move]) -> list[str]:
    """One stdout line each for the entries marked done and the entries reopened, so the operator sees which."""
    lines = []
    for kind, label in (("done", "marked done"), ("reopen", "reopened")):
        ids = [f"{spec}#{m.entry_id} ({m.parent})" for m in moves if m.kind == kind]
        if ids:
            lines.append(f"{label}: {', '.join(ids)}")
    return lines


def build_moves(raw: str) -> tuple[str, list[Move], dict]:
    """(spec, moves, the validated document) from the `entry` stdin document."""
    doc = _parse_json(raw)
    if not isinstance(doc, dict):
        raise Refusal("the transition must be a JSON object", "malformed-input")
    if "operator_confirmed" in doc:
        raise Refusal(
            "operator_confirmed is retired: run found_work.py confirm-code --spec spec/<id> --entry F<n>, ask the "
            'operator to type the code it prints, and put it in the document as "confirmation_code"',
            "operator-confirmed-retired",
        )
    kind = doc.get("transition")
    if kind not in TRANSITIONS:
        raise Refusal(f"transition must be one of {', '.join(TRANSITIONS)}", "malformed-input")
    parent = doc.get("parent")
    if not isinstance(parent, str):
        raise Refusal("parent must be a string", "malformed-input")
    reason = _str_field(doc.get("reason"), "reason").strip()
    spec = _str_field(doc.get("spec"), "spec").strip()
    assumption = _str_field(doc.get("assumption"), "assumption").strip()
    if not spec:
        raise Refusal("a transition needs a spec", "no-spec")
    if not _SPEC_RECORD_RE.fullmatch(spec):
        raise Refusal("spec must be spec/<id>", "unsafe-id")
    ids = doc.get("entries")
    if not (isinstance(ids, list) and ids and all(isinstance(i, str) for i in ids)):
        raise Refusal("entries must be a non-empty list of F<n>", "malformed-input")
    code = doc.get("confirmation_code")
    if code is not None and not isinstance(code, str):
        raise Refusal("confirmation_code must be a string", "malformed-input")
    if code is not None:
        code = replies.normalize_token(code)
    if kind == "drop" and code is not None and len(ids) > 1:
        raise Refusal(
            "a confirmed drop names one entry: the operator confirmed one, so write one document per entry",
            "confirmed-drop-names-several-entries",
        )
    text = _restore_text(doc, kind, len(ids))
    moves = [Move(kind, parent, i, _clean(reason), code, assumption=_clean(assumption), **text) for i in ids]
    for m in moves:
        _check_move(m)
    retry_doc = {"transition": kind, "parent": parent, "spec": spec, "entries": ids, "reason": _scrub(reason)}
    if assumption:
        retry_doc["assumption"] = _clean(assumption)
    for key in ("title", "what"):
        if key in doc:
            retry_doc[key] = _scrub(doc[key])
    if "where" in doc:
        retry_doc["where"] = doc["where"]
    return spec, moves, retry_doc


def _restore_text(doc: dict, kind: str, count: int) -> dict:
    """The `title`, `what` and `where` a restore document supplies, as Move fields: text scrubbed and neutralized,
    paths validated. Refused when given with another transition or for several entries."""
    keys = [k for k in ("title", "what", "where") if k in doc]
    if not keys:
        return {}
    if kind != "restore" or count != 1:
        raise Refusal("title, what and where narrow one restored entry: only a restore of one entry takes them", "malformed-input")
    out: dict = {}
    for key in ("title", "what"):
        if key in doc:
            out[key] = _clean(_str_field(doc[key], key))
    if "title" in out and not out["title"]:
        raise Refusal("title must not be empty", "malformed-input")
    if "where" in doc:
        where = doc["where"]
        if not isinstance(where, list) or not all(isinstance(w, str) for w in where):
            raise Refusal("where must be a list of paths", "malformed-input")
        for path in where:
            _check_path(path)
        out["where"] = tuple(where)
    return out


def _rerun_command(args: list[str], session_id: str | None, vault: str | None, session: str) -> str:
    """A shell command that re-runs this script with `args` plus the session and vault, quoted to run as pasted."""
    parts = ["python3", str(Path(__file__).resolve()), *args]
    if session_id:
        parts += ["--session-id", session_id]
    if vault:
        parts += ["--vault", vault]
    parts += ["--session", session]
    return " ".join(shlex.quote(p) for p in parts)


def retry_command_for(doc: dict, session_id: str | None, vault: str | None, session: str) -> str:
    return f"printf %s {shlex.quote(json.dumps(doc))} | {_rerun_command(['entry'], session_id, vault, session)}"


def _entry_command(args, raw: str, runner, env) -> int:
    spec, moves, doc = build_moves(raw)
    vault = args.vault
    retry = retry_command_for(doc, args.session_id, vault, args.session)
    code, text = apply_moves(
        spec, moves, runner, args.session_id, vault=vault, retry_command=retry, phase=PHASE_OF[args.session],
        confirmations=confirmations_for(env, args.session_id),
    )
    print(text)
    if code == EXIT_CAPTURE_FAILED:
        print("reason-code: capture-failed", file=sys.stderr)
    return code


# --- CLI ----------------------------------------------------------------------


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refusal(message, "malformed-input")


def _parser() -> argparse.ArgumentParser:
    p = _Parser(prog="found_work.py")
    sub = p.add_subparsers(dest="command", required=True, parser_class=_Parser)
    d = sub.add_parser("decide")
    d.add_argument("--session", choices=SESSIONS, required=True)
    d.add_argument("--session-id", default=None)
    r = sub.add_parser("report")
    r.add_argument("--parent", default=None)
    r.add_argument("--session", choices=SESSIONS, default="build")
    r.add_argument("--session-id", default=None)
    e = sub.add_parser("entries")
    e.add_argument("--spec", required=True)
    e.add_argument("--folded-into", default=None)
    e.add_argument("--vault", default=None)
    e.add_argument("--open", action="store_true")
    t = sub.add_parser("entry")
    t.add_argument("--session", choices=SESSIONS, required=True)
    t.add_argument("--session-id", default=None)
    t.add_argument("--vault", default=None)
    a = sub.add_parser("reopen-abandoned")
    a.add_argument("--session", choices=SESSIONS, required=True)
    a.add_argument("--spec", required=True)
    a.add_argument("--session-id", default=None)
    a.add_argument("--vault", default=None)
    sc = sub.add_parser("scrub")
    sc.add_argument("--cap", type=_cap, default=None)
    tl = sub.add_parser("task-line")
    tl.add_argument("task")
    tl.add_argument("--vault", default=None)
    c = sub.add_parser("confirm-code")
    c.add_argument("--spec", required=True)
    c.add_argument("--entry", required=True)
    c.add_argument("--session-id", default=None)
    return p


def _reopen_abandoned_command(args, runner) -> int:
    if not _SPEC_RECORD_RE.fullmatch(args.spec):
        raise Refusal("spec must be spec/<id>", "unsafe-id")
    retry = _rerun_command(["reopen-abandoned", "--spec", args.spec], args.session_id, args.vault, args.session)
    code, text, err = reopen_abandoned(
        args.spec, runner, args.session_id, vault=args.vault, retry_command=retry, phase=PHASE_OF[args.session]
    )
    if text:
        print(text)
    for line in err:
        print(line, file=sys.stderr)
    return code


def _entries_command(args, runner) -> int:
    if not _SPEC_RECORD_RE.fullmatch(args.spec):
        raise Refusal("spec must be spec/<id>", "unsafe-id")
    if args.open == (args.folded_into is not None):
        raise Refusal("give exactly one of --open and --folded-into", "malformed-input")
    if args.folded_into is not None:
        if not _TASK_RECORD_RE.fullmatch(args.folded_into):
            raise Refusal("--folded-into must be task/<id>", "unsafe-id")
        if not args.vault:
            raise Refusal("--folded-into needs --vault NAME", "malformed-input")
    print(list_entries(args.spec, runner, folded_into=args.folded_into, vault=args.vault))
    return EXIT_DONE


def _capped(line: str, cap: int | None) -> str:
    return line if cap is None else line[:cap].rstrip()


def _span_safe(line: str) -> str:
    """`line` with each backtick made a straight quote: the skills print capped lines inside a code span, which a
    backtick in the text would close early."""
    return line.replace("`", "'")


def _scrub_command(raw: str, cap: int | None = None) -> int:
    line = _capped(_clean(raw), cap)
    if cap is not None:
        line = _span_safe(line)
    if not line:
        raise Refusal("the text is empty once control characters are removed", "malformed-input")
    print(line)
    return EXIT_DONE


def _task_line_command(args, runner) -> int:
    task = args.task
    if not _TASK_RECORD_RE.fullmatch(task) or _DOT_ID_RE.fullmatch(task):
        raise Refusal("the id must be task/<id>", "malformed-input")
    read = _read_record(runner, task, args.vault)
    sidecar = read[0].get("sidecar") if read else None
    status = sidecar.get("status") if isinstance(sidecar, dict) else None
    title = sidecar.get("title") if isinstance(sidecar, dict) else None
    if not (isinstance(status, str) and _STATUS_RE.fullmatch(status) and isinstance(title, str)):
        raise _lookup_failed(task)
    print(f"{task} | {status} | {_span_safe(_capped(_clean(title), TASK_LINE_TITLE_CAP))}")
    return EXIT_DONE


def _cap(value: str) -> int:
    if not value.isascii() or not value.isdigit() or int(value) < 1:
        raise Refusal("--cap must be a positive whole number", "malformed-input")
    return int(value)


# reason-codes that exit EXIT_LOOKUP_FAILED rather than EXIT_REFUSED, per subcommand: a failed lookup, and for the
# commands that only read the spec, the section parser's own code.
_LOOKUP_EXIT_CODES = {
    "entries": LOOKUP_CODES | GATE_CODES,
    "reopen-abandoned": LOOKUP_CODES | GATE_CODES,
    "entry": LOOKUP_CODES,
    "task-line": LOOKUP_CODES,
}


def _read_stdin(stdin: str | None) -> str:
    if stdin is not None:
        return stdin
    try:
        return sys.stdin.buffer.read().decode("utf-8")
    except UnicodeDecodeError:
        raise Refusal("stdin is not valid UTF-8", "non-utf8-stdin")


# reason-codes that exit EXIT_CAPTURE_FAILED rather than EXIT_REFUSED, whatever the subcommand.
_EXIT_2_REFUSALS = frozenset({"session-unreadable", "reserved-security-prefix", "non-utf8-stdin"})


def main(argv=None, *, stdin: str | None = None, runner=None, handlers=None, env=None, clock=None) -> int:
    runner = runner or lore_runner
    env = os.environ if env is None else env
    clock = clock or time.time_ns
    handlers = HANDLERS if handlers is None else handlers
    args = None
    try:
        args = _parser().parse_args(argv)
        for flag, attr in (("--vault", "vault"), ("--session-id", "session_id")):
            value = getattr(args, attr, None)
            if value is not None and not _ARG_RE.fullmatch(value):
                raise Refusal(
                    f"{flag} must start with a letter or digit and use only letters, digits, '.', '_' and '-'",
                    "malformed-input",
                )
        if args.command == "decide":
            raw = _read_stdin(stdin)
            code, text = decide(raw, runner, args.session_id, handlers, PHASE_OF[args.session], env)
            print(text)
            if code == EXIT_CAPTURE_FAILED:
                print("reason-code: capture-failed", file=sys.stderr)
            return code
        if args.command == "entries":
            return _entries_command(args, runner)
        if args.command == "reopen-abandoned":
            return _reopen_abandoned_command(args, runner)
        if args.command == "scrub":
            if args.cap is not None:
                raw = _read_stdin(stdin)
            else:
                raw = sys.stdin.buffer.read().decode("utf-8", errors="replace") if stdin is None else stdin
            return _scrub_command(raw, args.cap)
        if args.command == "task-line":
            return _task_line_command(args, runner)
        if args.command == "entry":
            return _entry_command(args, _read_stdin(stdin), runner, env)
        if args.command == "confirm-code":
            return _confirm_code_command(args, env, clock)
        if args.parent is None and args.session == "build":
            raise Refusal("report --session build needs --parent <task id>", "malformed-input")
        if args.parent is not None and not _ID_RE.fullmatch(args.parent):
            raise Refusal(f"parent id must match {_ID_RE.pattern}", "unsafe-id")
        print(report(args.parent, runner, args.session_id, args.session))
        return EXIT_DONE
    except Refusal as r:
        print(f"reason: {r}", file=sys.stderr)
        print(f"reason-code: {r.reason_code}", file=sys.stderr)
        if args is not None and r.reason_code in _LOOKUP_EXIT_CODES.get(args.command, ()):
            return EXIT_LOOKUP_FAILED
        return EXIT_CAPTURE_FAILED if r.reason_code in _EXIT_2_REFUSALS else EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main())
