#!/usr/bin/env python3
"""The craft event format and its reader.

Each event is one CloudEvents 1.0 JSON object on one line of an
`events/<host>/<file>.jsonl` file under a lore vault root. The format version
is the `.v1` suffix of the type, so an incompatible change changes the type; a
reader skips and reports a type whose version or kind it does not know.

Closed fields: `data` holds only the fields listed for its kind in
`DATA_FIELDS`, each an enum, a name-shaped string, an integer, a relative
run-directory path or a 16-hex hash. There is no free-text field, so neither
operator nor worker text reaches an event.

Scrub safety: `criterion_gate.scrub_credential_shaped` redacts any run of 40
or more hex characters and any run of 32 or more of letters, digits, `+` and
`/`, and rewrites `<key>: <value>` for a key containing `secret`, `token`,
`passwd`, `password` or `apikey`. So an event carries no git SHA, absolute path
or undashed long token, no key containing one of those words, and links
artifacts by a path relative to the run directory plus `reportsha`, the first
`HASH_LEN` hex characters of the artifact's SHA-256. Token usage is reserved
as `"usage": {"in": n, "out": n}`.

Reader contract: `read_events(vault_root, run=None)` returns `(events, skips)`.
`skips` is a list of (file relative to the vault root, 1-based line,
reason-code) so a caller can fail closed. Reason codes: `unknown-version`,
`unknown-kind`, `torn-line` (an unparseable last line with no newline),
`malformed-line` (an unparseable line elsewhere), `invalid-event` (parses but
breaks the format). Events are ordered by seq, then attempt, then time.

CLI: `events.py read --vault ROOT [--run R] [--json]`. Events go to stdout;
each skip goes to stderr as `skipped: <file>:<line> <reason-code>`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

HASH_LEN = 16
TYPE_PREFIX = "dev.trailhead.craft.run."
VERSION = 1

_NAME = r"[A-Za-z0-9][A-Za-z0-9._-]{0,199}"
NAME_RE = re.compile(rf"^{_NAME}$")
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


def _int(v):
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def _path(v):
    return (
        isinstance(v, str)
        and PATH_RE.fullmatch(v) is not None
        and ".." not in v.split("/")
    )


def _enum(*values):
    return lambda v: isinstance(v, str) and v in values


# kind -> {field: (checker, required)}
DATA_FIELDS = {
    "run-opened": {"repokey": (_name, True)},
    "step-entered": {},
    "attempt-started": {},
    "attempt-verdict": {
        "verdict": (_enum("valid", "failed", "interrupted"), True),
        "reason": (_name, True),
        "reportpath": (_path, False),
        "reportsha": (lambda v: isinstance(v, str) and HASH_RE.fullmatch(v) is not None, False),
    },
    "run-closed": {"outcome": (_enum("completed", "failed", "abandoned"), True)},
}

ENVELOPE_CHECKS = {
    "specversion": lambda v: v == "1.0",
    "id": lambda v: _is_uuid4(v),
    "source": lambda v: isinstance(v, str) and SOURCE_RE.fullmatch(v) is not None,
    "time": lambda v: isinstance(v, str) and TIME_RE.fullmatch(v) is not None,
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
        "time": time
        if time is not None
        else datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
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


def _time_key(value: str) -> datetime:
    return datetime.fromisoformat(value[:-1] + "+00:00")


def read_events(vault_root, run: str | None = None):
    """Every valid event under `<vault_root>/events/<host>/*.jsonl`, plus the skips."""
    root = Path(vault_root)
    found = []
    skips = []
    for path in sorted((root / "events").glob("*/*.jsonl")):
        rel = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        lines = text.split("\n")
        torn_tail = lines[-1] != ""
        if not torn_tail:
            lines.pop()
        for number, line in enumerate(lines, start=1):
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except ValueError:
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
    found.sort(key=lambda e: (e["seq"], e["attempt"], _time_key(e["time"])))
    return found, skips


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="events.py")
    sub = parser.add_subparsers(dest="command", required=True)
    read = sub.add_parser("read")
    read.add_argument("--vault", required=True, help="vault root holding events/")
    read.add_argument("--run")
    read.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    found, skips = read_events(args.vault, run=args.run)
    for rel, number, code in skips:
        print(f"skipped: {rel}:{number} {code}", file=sys.stderr)
    if args.json:
        print(json.dumps(found))
    else:
        for event in found:
            print(serialize(event))
    return 0


if __name__ == "__main__":
    sys.exit(main())
