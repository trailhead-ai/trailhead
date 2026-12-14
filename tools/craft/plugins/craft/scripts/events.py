#!/usr/bin/env python3
"""The craft event format and its reader.

Each event is one CloudEvents 1.0 JSON object on one line of an
`events/<host>/<file>.jsonl` file under a lore vault root. The format version
is the `.v1` suffix of the type, so an incompatible change changes the type; a
reader skips and reports a type whose version or kind it does not know.

Closed fields: `data` holds only the fields listed for its kind in
`DATA_FIELDS`, each an enum, a name-shaped string, an integer, a relative
run-directory path or a 16-hex hash (`step-entered` carries an optional `stepsha`, the hash of the step's
canonical step.json). The one free-text field is `attempt-verdict`'s `detail`: optional, the file check's own
refusal message, credential-scrubbed, printable only, 1 to 400 characters (`DETAIL_MAX`). Neither operator nor
worker text reaches an event through it, and a host on an older craft rejects an event carrying it as an unknown
field (version skew accepted, as for earlier optional v1 fields). The run engine's kinds: `worker-started` (role, model,
`wkind` ordinary or forked), `worker-finished` (`workerid`, the worker's whole `usage`), `report-outcome` (the
outcome the engine routes on, with the report's path and hash), `decision` (the option index chosen and its
basis), `operator-answer` (`akind`, the outcome it picked, and the path and hash of the stored answer; `akind` still
reads `answer`, `override`, `change` and `disposition`, which no step file routes any more, only so the log of a plan
run parked before they were replaced by `reply` still reads; at a stop with an advisor it adds `answeredby`, `advisor`
when the stop advisor answered the stop itself and `operator` when it wrote the answer from the operator's words, and
then `wordspath` and `wordssha`, the path and hash of those words as the operator gave them; an answer with no
`answeredby` is the operator's), `operator-words` (the path and hash of the operator's own words at a stop with an
advisor, which the advisor turns into the stop's answer),
`preparation-step` (a script step's outcome and, for a loop, its item; a failed render adds an optional
`reason`, a fixed code naming the broken rule, never content) and `ask` (the rendered message's path and hash;
a questions-form ask adds `questionspath` and `questionssha`, the path and hash of the validated
`questions.json` beside it). Every kind may also carry `opsession` (the operator session's id), `optotal`
(its running usage per model) and `opusage` (what it used since the run's previous event); a usage value is
`{model: {"in", "out", "cache_write", "cache_read"}}` or `{"unreadable": <reason-code>}`, never both.

Scrub safety: `criterion_gate.scrub_credential_shaped` redacts any run of 40
or more hex characters and any run of 32 or more of letters, digits, `+` and
`/`, and rewrites `<key>: <value>` for a key containing `secret`, `token`,
`passwd`, `password` or `apikey`. So an event carries no git SHA, absolute path
or undashed long token, no key containing one of those words, and links
artifacts by a path relative to the run directory plus `reportsha`, the first
`HASH_LEN` hex characters of the artifact's SHA-256. Token usage is reserved
as `"usage": {"in": n, "out": n}`.

`line-acknowledged` records that the holder has seen a skipped line: `file` is the
skip's vault-relative path and `line` its 1-based number. The log is never edited; run_dir.py reads
the acknowledgement and stops refusing for that line.

Reader contract: `read_events(vault_root, run=None)` returns `(events, skips)`.
`skips` is a list of (file relative to the vault root, 1-based line,
reason-code) so a caller can fail closed. Reason codes: `unknown-version`,
`unknown-kind`, `torn-line` (an unparseable last line with no newline),
`malformed-line` (an unparseable line elsewhere), `invalid-event` (parses but
breaks the format), `unreadable-file` (line 0: a month file that is not a regular
file in a real directory, or is over `MAX_EVENT_FILE_BYTES`, or the `events` folder itself when it is a symlink;
it is never read). Events are ordered by seq, then attempt, then time.

Writer contract: `append_event` appends one event to
`<vault>/events/<host>/<YYYY-MM>.jsonl`, where the vault is lore's default
(`scope == "default"`) vault resolved through an injectable runner, host is the
camp-declared host name else the reduced short hostname, and the month is the
event's own UTC month. It fills in `id`, `time`, `source` and `sinceprevms`
(milliseconds since the run's latest event on any host, reading only months from
the month before the run's opening month on). Under an exclusive `flock` on the vault's `.lore.lock` (the lock `lore
sync` holds
while it rebases) and then on the file itself it
writes a newline if the last byte is not one, then the event as one `O_APPEND`
write, then fsyncs; a failed write is rolled back by truncating the file to the size it had
under the lock, earlier lines are never rewritten, and no lock or temporary file is created under
`events/`. The serialised line goes through
`criterion_gate.scrub_credential_shaped` first and is refused if that changes
anything. Every refusal raises `EventRefused` carrying a reason code and leaves
no partial line. Codes: `invalid-event`, `credential-shaped`, `bad-host`,
`bad-runid`, `host-identity-malformed`, `lore-unavailable`, `lore-failed`,
`lore-bad-output`, `no-default-vault`, `vault-shared`, `vault-shared-unknown`
(lore did not report `shared` as an explicit false), `vault-missing` (no absolute path to a directory),
`read-failed`, `unwritable`, `write-failed`. The refusal names a field, never
its value.

Host identity: `declared_host_name(env)` is the `self_name` in camp's
`hosts.toml` (`CAMP_CONFIG_DIR` if set, else `$XDG_CONFIG_HOME/camp`, else
`$HOME/.config/camp`), or None when undeclared; `host_name` falls back to the
short hostname. A caller comparing against a manifest owner must use
`declared_host_name`, since camp writes no owner when nothing is declared.

CLI: `events.py read [--vault ROOT] [--run R] [--json]` (vault defaults to the
personal vault) and `events.py append --kind K --runid ... [--vault ROOT]
[--host H]`. Events go to stdout; each skip goes to stderr as
`skipped: <file>:<line> <reason-code>`; a refusal prints `refused: <reason>` to
stderr and exits 2.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import re
import socket
import stat
import subprocess
import sys
import tomllib
import uuid
from datetime import datetime, timezone
from pathlib import Path

import criterion_gate

HASH_LEN = 16
TYPE_PREFIX = "dev.trailhead.craft.run."
VERSION = 1

_NAME = r"[A-Za-z0-9][A-Za-z0-9._-]{0,199}"
NAME_RE = re.compile(rf"^{_NAME}$")
CODE_RE = re.compile(r"^[a-z][a-z0-9-]{0,63}$")
BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,199}$")
WORKSPACE_RE = re.compile(rf"^(none|{_NAME}/{_NAME})$")
SOURCE_RE = re.compile(rf"^craft/{_NAME}$")
HASH_RE = re.compile(rf"^[0-9a-f]{{{HASH_LEN}}}$")
PATH_RE = re.compile(r"^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+){0,9}$")
TIME_RE = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d{1,6})?Z$")
TYPE_RE = re.compile(r"^dev\.trailhead\.craft\.run\.([a-z0-9-]+)\.v(\d+)$")
FORBIDDEN_KEY_RE = re.compile(r"secret|token|passwd|password|apikey", re.IGNORECASE)


def _name(v):
    return isinstance(v, str) and NAME_RE.fullmatch(v) is not None


DETAIL_MAX = 400


def _detail(v):
    return isinstance(v, str) and 0 < len(v) <= DETAIL_MAX and v.isprintable()


def _int(v):
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def _path(v):
    return isinstance(v, str) and PATH_RE.fullmatch(v) is not None and ".." not in v.split("/")


def _hash(v):
    return isinstance(v, str) and HASH_RE.fullmatch(v) is not None


def _code(v):
    return isinstance(v, str) and CODE_RE.fullmatch(v) is not None


def _enum(*values):
    return lambda v: isinstance(v, str) and v in values


USAGE_KEYS = ("in", "out", "cache_write", "cache_read")


def _usage(v):
    """Token counts per model, `{model: {"in": n, "out": n, ...}}`, or `{"unreadable": <reason-code>}`."""
    if not isinstance(v, dict):
        return False
    if "unreadable" in v:
        return set(v) == {"unreadable"} and _name(v["unreadable"])
    return all(
        _name(model)
        and isinstance(counts, dict)
        and counts
        and set(counts) <= set(USAGE_KEYS)
        and all(_int(n) for n in counts.values())
        for model, counts in v.items()
    )


# The operator session a run engine event was written from: its id, its running total, and what it used
# since the run's previous event. Optional on every kind.
SESSION_FIELDS = {
    "opsession": (_name, False),
    "optotal": (_usage, False),
    "opusage": (_usage, False),
}

# kind -> {field: (checker, required)}
_KIND_FIELDS = {
    "run-opened": {"repokey": (_name, True)},
    "step-entered": {"stepsha": (_hash, False)},
    "attempt-started": {},
    "attempt-verdict": {
        "verdict": (_enum("valid", "failed", "interrupted"), True),
        "reason": (_name, True),
        "reportpath": (_path, False),
        "reportsha": (_hash, False),
        "detail": (_detail, False),
    },
    "run-closed": {"outcome": (_enum("completed", "failed", "abandoned"), True)},
    "line-acknowledged": {"file": (_path, True), "line": (_int, True)},
    "worker-started": {
        "role": (_name, True),
        "model": (_enum("sonnet", "opus", "fable"), False),
        "wkind": (_enum("ordinary", "forked"), True),
    },
    "worker-finished": {"workerid": (_name, True), "usage": (_usage, True)},
    "report-outcome": {"outcome": (_name, True), "reportpath": (_path, False), "reportsha": (_hash, False)},
    "decision": {"option": (_int, True), "basis": (_enum("operator", "recommendation", "session"), True)},
    "operator-answer": {
        "akind": (
            _enum(
                "confirm",
                "redirect",
                "stop",
                "choose",
                "free",
                "approve",
                "answer",
                "override",
                "change",
                "disposition",
                "reply",
                "council",
                "answers",
            ),
            True,
        ),
        "outcome": (_name, False),
        "answerpath": (_path, True),
        "answersha": (_hash, True),
        "answeredby": (_enum("operator", "advisor"), False),
        "wordspath": (_path, False),
        "wordssha": (_hash, False),
    },
    "operator-words": {"wordspath": (_path, True), "wordssha": (_hash, True)},
    "preparation-step": {"outcome": (_name, True), "item": (_name, False), "reason": (_code, False)},
    "ask": {
        "messagepath": (_path, True),
        "messagesha": (_hash, True),
        "questionspath": (_path, False),
        "questionssha": (_hash, False),
    },
}
DATA_FIELDS = {kind: {**fields, **SESSION_FIELDS} for kind, fields in _KIND_FIELDS.items()}

ENVELOPE_CHECKS = {
    "specversion": lambda v: v == "1.0",
    "id": lambda v: _is_uuid4(v),
    "source": lambda v: isinstance(v, str) and SOURCE_RE.fullmatch(v) is not None,
    "time": lambda v: _time(v),
    "runid": _name,
    "workspace": lambda v: isinstance(v, str) and WORKSPACE_RE.fullmatch(v) is not None,
    "session": _name,
    "ritual": _name,
    "step": _name,
    "seq": _int,
    "branch": lambda v: isinstance(v, str) and BRANCH_RE.fullmatch(v) is not None,
    "attempt": _int,
    "spec": _name,
    "task": _name,
    "sinceprevms": lambda v: v is None or _int(v),
}
REQUIRED_ENVELOPE = set(ENVELOPE_CHECKS) - {"task"}


class EventError(ValueError):
    def __init__(self, code: str, field: str):
        super().__init__(f"{code}:{field}")
        self.code = code
        self.field = field
        self.reason = f"{code}:{field}"


def _time(v) -> bool:
    if not (isinstance(v, str) and TIME_RE.fullmatch(v)):
        return False
    try:
        parse_time(v)
    except ValueError:
        return False
    return True


def _is_uuid4(v) -> bool:
    try:
        u = uuid.UUID(v)
    except (ValueError, AttributeError, TypeError):
        return False
    return u.version == 4 and str(u) == v


def short_hash(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()[:HASH_LEN]


def _keys(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from _keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _keys(v)


def kind_of(event_type: str):
    """(kind, version) of a craft run type, or None when it is not one."""
    m = TYPE_RE.fullmatch(event_type) if isinstance(event_type, str) else None
    return (m.group(1), int(m.group(2))) if m else None


def validate_event(event) -> None:
    """Raise EventError (reason `<code>:<field>`) unless `event` is a v1 event."""
    if not isinstance(event, dict):
        raise EventError("not-an-object", "event")
    for key in _keys(event):
        if isinstance(key, str) and FORBIDDEN_KEY_RE.search(key):
            raise EventError("forbidden-key", key)
    parsed = kind_of(event.get("type"))
    if parsed is None:
        raise EventError("bad-value", "type")
    kind, version = parsed
    if version != VERSION:
        raise EventError("unknown-version", "type")
    if kind not in DATA_FIELDS:
        raise EventError("unknown-kind", "type")
    for name in sorted(REQUIRED_ENVELOPE - event.keys()):
        raise EventError("missing-field", name)
    for name, value in event.items():
        if name in ("type", "data"):
            continue
        check = ENVELOPE_CHECKS.get(name)
        if check is None:
            raise EventError("unknown-field", name)
        if not check(value):
            raise EventError("bad-value", name)
    data = event.get("data")
    if not isinstance(data, dict):
        raise EventError("bad-value", "data")
    spec = DATA_FIELDS[kind]
    for name in data:
        if name not in spec:
            raise EventError("unknown-field", name)
    for name, (check, required) in spec.items():
        if name not in data:
            if required:
                raise EventError("missing-field", name)
        elif not check(data[name]):
            raise EventError("bad-value", name)


def build_event(
    kind: str,
    data: dict,
    *,
    host: str,
    runid: str,
    workspace: str,
    session: str,
    ritual: str,
    step: str,
    seq: int,
    branch: str,
    attempt: int,
    spec: str,
    sinceprevms,
    task: str | None = None,
    id: str | None = None,
    time: str | None = None,
) -> dict:
    event = {
        "specversion": "1.0",
        "id": id if id is not None else str(uuid.uuid4()),
        "source": f"craft/{host}",
        "type": f"{TYPE_PREFIX}{kind}.v{VERSION}",
        "time": time if time is not None else _utc_ms(datetime.now(timezone.utc)),
        "runid": runid,
        "workspace": workspace,
        "session": session,
        "ritual": ritual,
        "step": step,
        "seq": seq,
        "branch": branch,
        "attempt": attempt,
        "spec": spec,
        "sinceprevms": sinceprevms,
        "data": dict(data),
    }
    if task is not None:
        event["task"] = task
    validate_event(event)
    return event


def serialize(event: dict) -> str:
    return json.dumps(event, separators=(",", ":"), sort_keys=True)


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value[:-1] + "+00:00")


MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def read_floor_month(runid: str) -> str:
    """The first month file a read for `runid` opens: the month before the run's
    opening, so a host whose clock runs slow is not missed."""
    year, month = int(runid[:4]), int(runid[4:6])
    year, month = (year - 1, 12) if month == 1 else (year, month - 1)
    return f"{year:04d}-{month:02d}"


MAX_EVENT_FILE_BYTES = 64 << 20


def _read_month_file(path: Path) -> str | None:
    """The file's text, or None when it is not a regular file in a real directory or is over the cap."""
    if path.parent.is_symlink():
        return None
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        data = b""
        while chunk := os.read(fd, 1 << 20):
            data += chunk
            if len(data) > MAX_EVENT_FILE_BYTES:
                return None
        return data.decode("utf-8", errors="replace")
    finally:
        os.close(fd)


def read_events(vault_root, run: str | None = None, since_month: str | None = None):
    """Every valid event under `<vault_root>/events/<host>/*.jsonl`, plus the skips.

    `since_month` (`YYYY-MM`) restricts the read to month files from that month
    on; earlier files are never opened.
    """
    root = Path(vault_root)
    found = []
    skips = []
    if (root / "events").is_symlink():
        return found, [("events", 0, "unreadable-file")]
    for path in sorted((root / "events").glob("*/*.jsonl")):
        if since_month is not None and not (MONTH_RE.fullmatch(path.stem) and path.stem >= since_month):
            continue
        rel = path.relative_to(root).as_posix()
        text = _read_month_file(path)
        if text is None:
            skips.append((rel, 0, "unreadable-file"))
            continue
        lines = text.split("\n")
        torn_tail = lines[-1] != ""
        if not torn_tail:
            lines.pop()
        for number, line in enumerate(lines, start=1):
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except (ValueError, RecursionError):
                last = number == len(lines) and torn_tail
                skips.append((rel, number, "torn-line" if last else "malformed-line"))
                continue
            try:
                validate_event(event)
            except EventError as err:
                if err.code in ("unknown-version", "unknown-kind"):
                    skips.append((rel, number, err.code))
                else:
                    skips.append((rel, number, "invalid-event"))
                continue
            found.append(event)
    if run is not None:
        found = [e for e in found if e["runid"] == run]
    found.sort(key=lambda e: (e["seq"], e["attempt"], parse_time(e["time"])))
    return found, skips


def printable(value, limit: int = 100) -> str:
    """`value` as one line of printable characters, at most `limit` long, for a path the vault chose."""
    text = "".join(c if c.isprintable() else "?" for c in str(value))
    return text if len(text) <= limit else text[: limit - 3] + "..."


class EventRefused(Exception):
    """A write or read was refused; `code` is the reason code, `field` the
    offending field when one is to blame (never its value)."""

    def __init__(self, code: str, field: str | None = None):
        self.code = code
        self.field = field
        self.reason = f"{code}:{field}" if field else code
        super().__init__(self.reason)


_HOST_RE = re.compile(r"[a-z0-9][a-z0-9-]*")
RUNID_RE = re.compile(r"^(\d{4})(\d{2})\d{2}T\d{6}Z-[0-9a-f]{6}$")
LORE_TIMEOUT_SECONDS = 60


def lore_runner(argv, stdin=None):
    return subprocess.run(
        ["lore", *argv],
        capture_output=True,
        text=True,
        timeout=LORE_TIMEOUT_SECONDS,
        shell=False,
        stdin=subprocess.DEVNULL if stdin is None else None,
        input=stdin,
    )


def resolve_vault(runner=None) -> Path:
    """The personal vault's root: lore's `scope == "default"` vault, unless shared."""
    runner = runner or lore_runner
    try:
        done = runner(["vault", "ls", "--json"])
    except (OSError, subprocess.TimeoutExpired):
        raise EventRefused("lore-unavailable") from None
    except UnicodeDecodeError:
        raise EventRefused("lore-bad-output") from None
    if done.returncode != 0:
        raise EventRefused("lore-failed")
    try:
        entries = json.loads(done.stdout)
        default = next((v for v in entries if v.get("scope") == "default"), None)
    except (ValueError, RecursionError, AttributeError, TypeError):
        raise EventRefused("lore-bad-output") from None
    if default is None:
        raise EventRefused("no-default-vault")
    shared = default.get("shared")
    if shared is True:
        raise EventRefused("vault-shared")
    if shared is not False:
        raise EventRefused("vault-shared-unknown")
    path = default.get("path")
    if not isinstance(path, str) or not os.path.isabs(path) or not Path(path).is_dir():
        raise EventRefused("vault-missing")
    return Path(path)


def _camp_config_dir(env) -> Path:
    for var in ("CAMP_CONFIG_DIR", "XDG_CONFIG_HOME"):
        value = env.get(var, "")
        if not value:
            continue
        if not Path(value).is_absolute():
            raise EventRefused("host-identity-malformed", var)
        return Path(value) if var == "CAMP_CONFIG_DIR" else Path(value) / "camp"
    home = env.get("HOME")
    if not home:
        raise EventRefused("host-identity-malformed", "HOME")
    return Path(home) / ".config" / "camp"


def declared_host_name(env=None) -> str | None:
    """This machine's camp host identity (`self_name`), or None when undeclared.

    Raises EventRefused `host-identity-malformed` when camp's config cannot be
    read or the name is not a valid host name.
    """
    env = os.environ if env is None else env
    path = _camp_config_dir(env) / "hosts.toml"
    try:
        if not path.is_file():
            return None
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError, RecursionError):
        raise EventRefused("host-identity-malformed", "hosts.toml") from None
    if "self_name" not in raw:
        return None
    name = raw["self_name"]
    if not isinstance(name, str) or not _HOST_RE.fullmatch(name):
        raise EventRefused("host-identity-malformed", "self_name")
    return name


def host_name(env=None, hostname=None) -> str:
    """The declared camp host, else the short hostname lowercased and reduced to `[a-z0-9-]`."""
    declared = declared_host_name(env)
    if declared is not None:
        return declared
    raw = (hostname or socket.gethostname)()
    reduced = re.sub(r"[^a-z0-9-]", "", raw.lower().split(".")[0]).lstrip("-")
    if not reduced:
        raise EventRefused("bad-host")
    return reduced


def _utc_ms(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _credential_field(event: dict) -> str:
    for name, value in event.items():
        if name == "data":
            for sub, subvalue in value.items():
                probe = json.dumps({sub: subvalue})
                if criterion_gate.scrub_credential_shaped(probe) != probe:
                    return sub
            continue
        probe = json.dumps({name: value})
        if criterion_gate.scrub_credential_shaped(probe) != probe:
            return name
    return "event"


VAULT_LOCK_NAME = ".lore.lock"


@contextlib.contextmanager
def _vault_lock(root: Path):
    """Hold lore's vault write lock (the exclusive flock on `<vault>/.lore.lock` that
    `lore sync` holds across a rebase), so an append never lands mid-rebase."""
    try:
        fd = os.open(root / VAULT_LOCK_NAME, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o644)
    except OSError:
        raise EventRefused("unwritable") from None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _write_locked(path: Path, line: bytes) -> None:
    if path.parent.is_symlink() or path.parent.parent.is_symlink():
        raise EventRefused("unwritable")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o644)
    except OSError:
        raise EventRefused("unwritable") from None
    size = None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        size = os.fstat(fd).st_size
        if size and os.pread(fd, 1, size - 1) != b"\n":
            os.write(fd, b"\n")
        view = memoryview(line)
        while view:
            view = view[os.write(fd, view) :]
        os.fsync(fd)
    except OSError:
        if size is not None:
            try:
                os.ftruncate(fd, size)
            except OSError:
                pass
        raise EventRefused("write-failed") from None
    finally:
        os.close(fd)


def append_event(
    kind: str,
    data: dict,
    *,
    runid: str,
    workspace: str,
    session: str,
    ritual: str,
    step: str,
    seq: int,
    branch: str,
    attempt: int,
    spec: str,
    task: str | None = None,
    runner=None,
    host: str | None = None,
    now=None,
    vault_root=None,
    env=None,
) -> dict:
    """Append one scrubbed event to this machine's month file; return the event.

    `runner`, `host`, `now` (a callable returning an aware datetime) and
    `vault_root` are injectable. Raises EventRefused on any refusal; nothing
    partial is left behind.
    """
    match = RUNID_RE.fullmatch(runid) if isinstance(runid, str) else None
    if match is None:
        raise EventRefused("bad-runid")
    opened_month = read_floor_month(runid)
    if host is None:
        host = host_name(env)
    elif not isinstance(host, str) or not _HOST_RE.fullmatch(host):
        raise EventRefused("bad-host")
    root = Path(vault_root) if vault_root is not None else resolve_vault(runner)
    if not root.is_dir():
        raise EventRefused("vault-missing")
    moment = (now or (lambda: datetime.now(timezone.utc)))()
    stamp = _utc_ms(moment)
    try:
        prior, skips = read_events(root, run=runid, since_month=opened_month)
    except OSError:
        raise EventRefused("read-failed") from None
    if any(code == "unreadable-file" for _, _, code in skips):
        raise EventRefused("read-failed")
    sinceprevms = None
    if prior:
        latest = max(parse_time(e["time"]) for e in prior)
        delta = parse_time(stamp) - latest
        sinceprevms = max(0, int(delta.total_seconds() * 1000 + 0.5))
    try:
        event = build_event(
            kind,
            data,
            host=host,
            runid=runid,
            workspace=workspace,
            session=session,
            ritual=ritual,
            step=step,
            seq=seq,
            branch=branch,
            attempt=attempt,
            spec=spec,
            task=task,
            sinceprevms=sinceprevms,
            time=stamp,
        )
    except EventError as err:
        raise EventRefused("invalid-event", err.reason) from None
    line = serialize(event)
    if criterion_gate.scrub_credential_shaped(line) != line:
        raise EventRefused("credential-shaped", _credential_field(event))
    with _vault_lock(root):
        _write_locked(root / "events" / host / f"{stamp[:7]}.jsonl", (line + "\n").encode("utf-8"))
    return event


def main(argv=None, runner=None) -> int:
    parser = argparse.ArgumentParser(prog="events.py")
    sub = parser.add_subparsers(dest="command", required=True)
    read = sub.add_parser("read")
    read.add_argument("--vault", help="vault root holding events/ (default: the personal vault)")
    read.add_argument("--run")
    read.add_argument("--json", action="store_true")
    app = sub.add_parser("append")
    app.add_argument("--kind", required=True)
    app.add_argument("--data", default="{}", help="JSON object of the kind's data fields")
    app.add_argument("--vault", help="vault root override (default: the personal vault)")
    app.add_argument("--host", help="host name override")
    for name in ("runid", "workspace", "session", "ritual", "step", "branch", "spec"):
        app.add_argument(f"--{name}", required=True)
    for name in ("seq", "attempt"):
        app.add_argument(f"--{name}", required=True, type=int)
    app.add_argument("--task")
    args = parser.parse_args(argv)
    try:
        if args.command == "append":
            try:
                data = json.loads(args.data)
            except (ValueError, RecursionError):
                raise EventRefused("invalid-event", "data") from None
            event = append_event(
                args.kind,
                data,
                runid=args.runid,
                workspace=args.workspace,
                session=args.session,
                ritual=args.ritual,
                step=args.step,
                seq=args.seq,
                branch=args.branch,
                attempt=args.attempt,
                spec=args.spec,
                task=args.task,
                runner=runner,
                host=args.host,
                vault_root=args.vault,
            )
            print(json.dumps(event))
            return 0
        vault = args.vault if args.vault else resolve_vault(runner)
        try:
            found, skips = read_events(vault, run=args.run)
        except OSError:
            raise EventRefused("read-failed") from None
    except EventRefused as err:
        print(f"refused: {err.reason}", file=sys.stderr)
        return 2
    for rel, number, code in skips:
        print(f"skipped: {printable(rel)}:{number} {code}", file=sys.stderr)
    if args.json:
        print(json.dumps(found))
    else:
        for event in found:
            print(serialize(event))
    return 0


if __name__ == "__main__":
    sys.exit(main())
