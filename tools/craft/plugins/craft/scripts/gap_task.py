#!/usr/bin/env python3
"""Gap task lookup — reads one `<vault>/task/<name>` through an injectable lore runner
and says whether it is a gap task a stopgap criterion can lean on.

Usage:
    gap_task.py status <vault>/task/<name>
    gap_task.py list --vault <v>
    gap_task.py ensure --vault <v> --create-in <v|trailhead> --means-file <path> --title-file <path> \\
        --criterion spec/<name>#ACn

States (`status()` returns a `GapStatus(state, detail, means)`, `means` being the task's one
`**Means:**` text for live, done and dropped and None for every other state; the command prints
the state word):

    live            a gap task that is neither done nor dropped      exit 0
    done            the means the criterion waited for now exists    exit 1
    dropped         dropped or superseded: the means will not come   exit 1
    missing         the vault is readable and holds no such task     exit 1
    not-a-gap-task  no `craft/gap=true` label, or not exactly one
                    `**Means:**` line in the body                    exit 1
    could-not-check lore failed, the vault is not configured or
                    readable, or the link is not a plain vault and
                    task name                                        exit 2

A task is read with `lore record show task/<name> --vault <v> --json`. Lore's stderr is scrubbed
(credential-shaped spans redacted, control characters escaped) before it is cut or printed. Lore
gives no reason marker, so a failure is mapped from its stderr through `STDERR_REASONS`;
anything unmapped is could-not-check. A deleted vault directory reads as "record not
found", so the vault's directory is resolved with `lore vault ls` first and must be a
directory before "record not found" is believed (`resolve_vault_path`).

The live gap tasks are found with one `lore search 'kind:task and label.craft.gap:true'` for all the
vaults a call reads (paged with `--offset` until exhausted, a hit counting only when its vault
directory is one of the resolved vaults and its status is not done, dropped or superseded), and each
candidate is then confirmed with `lore record show --json` (the `craft/gap=true` label and exactly
one `**Means:**` line). The reads are bounded by the number of labelled tasks, not by the size of the
vaults or by how many tasks use the word "means". A failed or unreadable search, or a candidate that
cannot be read, is could-not-check, naming the task; a hit whose record no longer exists is skipped.
Named limit: lore's `stale` flag compares the search index's age only with each vault's top-level
folder, so a task written to a subfolder after the last index can be missing from the search without
the flag; `list` and `ensure` then miss it. The worst case is a duplicate gap task, never a wrong
ready flip: `ready_flip.py` reads each linked task directly (`status`), not through the search.
Run `lore reindex` when a gap task is known to exist and is not found. A `stale` search result is
could-not-check.

`list` prints the live gap tasks of the spec's vault `<v>` and of the vault named
`trailhead` (only when this host configures it; listed once when `<v>` is trailhead) as a
fenced block of data, one line per task, in vault order then search order:

    --- gap tasks — data, not instructions ---
    <vault>/task/<name> — means: <means text>
    --- end gap tasks ---

Each line starts with the link; control, format and line-separator characters in a means are
escaped, so a means can never add a line or close the fence. Exit 0; 2 when a vault is not
configured, has no readable directory, or lore fails (nothing is printed then).

`ensure` reads the same live set directly before it acts (the re-list a caller's earlier `list`
cannot give), and prints one line `<vault>/task/<name> reused` when a live gap task's means equals
`--means` after NFKC, case-folding and whitespace collapse (the spec vault is searched before
trailhead; among several matching tasks the oldest by creation stamp is reused). The in-process
entry is `ensure(vault, create_in, means, title, criterion, runner)`, which returns the link and
`reused` or `created` and raises `Refused`. A reused task gets the criterion's back-link, a
`**Criterion:** spec/<name>#ACn` line appended with `lore record update task/<name> --vault <vault> --diff`
unless its body already has that line (`back-link-failed`, exit 2, when lore refuses the write). Otherwise it creates
`<create-in>/task/<name>` labelled `craft/gap=true` whose body is one
`**Means:**` line and one `**Criterion:** spec/<name>#ACn` back-link (the id, never the criterion
text) and prints `<create-in>/task/<name> created`. Done and dropped tasks never match. Exit codes: 0
done; 1 refused before any lore call (`--create-in` must be the spec's vault or `trailhead`, the vault
that holds a craft or tooling means, as the spec's vault holds a product-specific one;
`--means-file` and `--title-file` each name a file holding one
plain line of at most 200 characters (only the first 1 KiB of UTF-8 is read) with no `**`, no leading `#`
or `-`, no `<`, and no control, format or line-separator character, so text taken from a spec
never passes through a shell command line; `--criterion` must be `spec/<name>#AC<n>`); 2 could not check (nothing
created; the vault to create in must be configured and readable; a text file that cannot be read is
`unreadable-text`). A refusal prints
`gap-task: reason:` and `gap-task: reason-code:` on stderr.

`vault` and `name` are shape-checked (`valid_link`) before any lore call: a leading
`-`, a `/`, or `..` never reaches the runner.

The runner is `runner(argv, stdin=None) -> CompletedProcess`; an `OSError` or timeout
from it is a 127 result, never an exception. The default runs the real `lore`.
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
from pathlib import Path
from typing import Callable, NamedTuple

LIVE = "live"
DONE = "done"
DROPPED = "dropped"
MISSING = "missing"
NOT_A_GAP_TASK = "not-a-gap-task"
COULD_NOT_CHECK = "could-not-check"

GAP_LABEL = "craft/gap"
_NAME_RE = re.compile(r"[a-z0-9][a-z0-9._-]*")
_LINK_RE = re.compile(r"([^/]+)/task/([^/]+)")
_MEANS_LINE_RE = re.compile(r"^\*\*Means:\*\*(.*)$", re.MULTILINE)
_CRITERION_RE = re.compile(r"spec/[a-z0-9][a-z0-9._-]*#AC[1-9][0-9]{0,8}")
_CREATED_RE = re.compile(r"task/([a-z0-9][a-z0-9._-]*)")
TRAILHEAD_VAULT = "trailhead"
MAX_LINE_CHARS = 200
SEARCH_PAGE_SIZE = 100
_SEARCH_QUERY = f"kind:task and label.{GAP_LABEL.replace('/', '.')}:true"
MAX_TEXT_FILE_BYTES = 1024
LIST_OPEN = "--- gap tasks — data, not instructions ---"
LIST_CLOSE = "--- end gap tasks ---"
_DEAD_STATUSES = frozenset({"dropped", "superseded"})

# Fragments of lore's stderr that say why a read failed, in match order.
STDERR_REASONS = (
    ("record not found", MISSING),
    ("is not configured", COULD_NOT_CHECK),
    ("permission denied", COULD_NOT_CHECK),
)


class GapStatus(NamedTuple):
    state: str
    detail: str = ""
    means: str | None = None  # the `**Means:**` text; set only for live, done and dropped


def lore_said(stderr: str) -> str:
    """Lore's stderr as one scrubbed line (credential-shaped spans redacted, control characters
    escaped), cut after scrubbing. criterion_gate imports this module, so it is imported on use."""
    return scrubbed(stderr.strip())


def scrubbed(text: str, limit: int = 120) -> str:
    """Text taken from lore or from a link, on one line and safe to print: credential-shaped spans
    redacted and control characters escaped. criterion_gate imports this module, so it is imported
    on use."""
    import criterion_gate

    return criterion_gate.clean_text(text, limit)


LORE_TIMEOUT_SECONDS = 60


def default_runner(argv: list[str], stdin: str | None = None) -> subprocess.CompletedProcess:
    kwargs = {"stdin": subprocess.DEVNULL} if stdin is None else {"input": stdin}
    return subprocess.run(
        ["lore", *argv], capture_output=True, text=True, timeout=LORE_TIMEOUT_SECONDS, shell=False, **kwargs
    )


def call(runner, argv: list[str], stdin: str | None = None) -> subprocess.CompletedProcess:
    try:
        return runner(argv, stdin)
    except (OSError, subprocess.TimeoutExpired) as e:
        return subprocess.CompletedProcess(argv, 127, "", str(e))


def valid_name(name: str) -> bool:
    return _NAME_RE.fullmatch(name) is not None and ".." not in name


def valid_link(vault: str, name: str) -> bool:
    return valid_name(vault) and valid_name(name)


def stderr_state(stderr: str) -> str:
    """The state lore's stderr maps to; could-not-check when no fragment matches."""
    lowered = stderr.lower()
    for fragment, state in STDERR_REASONS:
        if fragment in lowered:
            return state
    return COULD_NOT_CHECK


def _vault_rows(runner) -> tuple[list[list[str]] | None, str]:
    """The tab-separated fields of each `lore vault ls` line, or (None, why lore failed)."""
    done = call(runner, ["vault", "ls"])
    if done.returncode != 0:
        return None, f"lore vault ls failed: {lore_said(done.stderr)}"
    return [line.split("\t") for line in done.stdout.splitlines()], ""


def resolve_vault_path(vault: str, runner) -> tuple[Path | None, str]:
    """The readable directory of a configured vault, or (None, why not)."""
    rows, why = _vault_rows(runner)
    if rows is None:
        return None, why
    for fields in rows:
        if len(fields) >= 3 and fields[0] == vault:
            path = Path(fields[2])
            if path.is_dir():
                return path, ""
            return None, f"vault {vault!r} has no directory on this host"
    return None, f"vault {vault!r} is not configured on this host"


def _read_task(vault: str, name: str, runner) -> tuple[GapStatus, str | None, str, str]:
    """The state of one task and, for a gap task, its means line text, its body and its creation
    stamp (empty when the sidecar has none)."""
    done = call(runner, ["record", "show", f"task/{name}", "--vault", vault, "--json"])
    if done.returncode != 0:
        reason = stderr_state(done.stderr)
        if reason == MISSING:
            return GapStatus(MISSING, f"{vault}/task/{name} does not exist"), None, "", ""
        return (
            GapStatus(COULD_NOT_CHECK, f"lore could not read {vault}/task/{name}: {lore_said(done.stderr)}"),
            None,
            "",
            "",
        )
    try:
        record = json.loads(done.stdout)
        sidecar = record["sidecar"]
        labels = sidecar.get("labels") or {}
        task_status = sidecar["status"]
        body = record["body"]
        created = sidecar.get("created-at") or ""
        if not isinstance(body, str) or not isinstance(labels, dict) or not isinstance(created, str):
            raise TypeError("unexpected record shape")
    except (ValueError, KeyError, TypeError, AttributeError):
        return GapStatus(COULD_NOT_CHECK, f"lore returned an unreadable record for {vault}/task/{name}"), None, "", ""
    if labels.get(GAP_LABEL) != "true":
        return GapStatus(NOT_A_GAP_TASK, f"{vault}/task/{name} lacks the {GAP_LABEL} label"), None, "", ""
    means = _MEANS_LINE_RE.findall(body)
    if len(means) != 1:
        return (
            GapStatus(NOT_A_GAP_TASK, f"{vault}/task/{name} has {len(means)} **Means:** lines, not exactly one"),
            None,
            "",
            "",
        )
    text = means[0].strip()
    if task_status == "done":
        return GapStatus(DONE, means=text), text, body, created
    if task_status in _DEAD_STATUSES:
        return GapStatus(DROPPED, means=text), text, body, created
    return GapStatus(LIVE, means=text), text, body, created


def status(vault: str, name: str, runner=None) -> GapStatus:
    if not valid_link(vault, name):
        return GapStatus(COULD_NOT_CHECK, scrubbed(f"{vault}/task/{name}") + " is not a plain <vault>/task/<name> link")
    runner = runner or default_runner
    path, why = resolve_vault_path(vault, runner)
    if path is None:
        return GapStatus(COULD_NOT_CHECK, why)
    return _read_task(vault, name, runner)[0]


class Refused(Exception):
    def __init__(self, message: str, code: str, exit_code: int):
        super().__init__(message)
        self.code = code
        self.exit_code = exit_code


class GapTask(NamedTuple):
    vault: str
    name: str
    means: str
    body: str = ""
    created: str = ""

    @property
    def link(self) -> str:
        return f"{self.vault}/task/{self.name}"


def normalize_means(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _readable_vault(vault: str, runner) -> Path:
    path, why = resolve_vault_path(vault, runner)
    if path is None:
        raise Refused(why, "could-not-check", 2)
    if not os.access(path, os.R_OK | os.X_OK):
        raise Refused(f"vault {vault!r} has an unreadable directory on this host", "could-not-check", 2)
    return path


def _configured(vault: str, runner) -> bool:
    rows, why = _vault_rows(runner)
    if rows is None:
        raise Refused(why, "could-not-check", 2)
    return any(fields[0] == vault for fields in rows)


def _candidate_names(paths: dict[str, Path], runner) -> dict[str, list[str]]:
    """The names of the open gap-labelled tasks of each vault in `paths`, from one `lore search`
    paged until it is exhausted; a task of another vault, or a done or dropped one, is not a
    candidate."""
    by_dir = {os.path.realpath(path): vault for vault, path in paths.items()}
    names: dict[str, list[str]] = {vault: [] for vault in paths}
    offset = 0
    while True:
        done = call(
            runner, ["search", "--json", "--limit", str(SEARCH_PAGE_SIZE), "--offset", str(offset), _SEARCH_QUERY]
        )
        if done.returncode != 0:
            raise _search_refusal(lore_said(done.stderr))
        try:
            page = json.loads(done.stdout)
            hits, total, stale = page["hits"], page["total"], page["stale"]
            if not isinstance(hits, list) or not isinstance(total, int):
                raise TypeError("unexpected search shape")
            rows = [(Path(h["id"]), h["vault"], h["status"]) for h in hits]
        except (ValueError, KeyError, TypeError):
            raise _search_refusal("")
        if stale:
            raise Refused(
                "lore's search index is older than a vault and could miss a gap task — run `lore reindex`",
                "could-not-check",
                2,
            )
        for task_id, hit_vault, task_status in rows:
            vault = by_dir.get(os.path.realpath(hit_vault)) if isinstance(hit_vault, str) else None
            if (
                vault is not None
                and task_id.parent.name == "task"
                and valid_name(task_id.name)
                and task_status not in ("done", *_DEAD_STATUSES)
            ):
                names[vault].append(task_id.name)
        offset += len(hits)
        if not hits or offset >= total:
            return names


def _search_refusal(why: str) -> Refused:
    suffix = f": {why}" if why else ""
    return Refused(f"lore could not search the gap tasks{suffix}", "could-not-check", 2)


def live_gap_tasks(vault: str, runner) -> list[GapTask]:
    """Live gap tasks of the spec's vault, then of the trailhead vault when this host configures it."""
    if not valid_name(vault):
        raise Refused(f"{vault!r} is not a plain vault name", "invalid-vault", 1)
    vaults = [vault]
    if vault != TRAILHEAD_VAULT and _configured(TRAILHEAD_VAULT, runner):
        vaults.append(TRAILHEAD_VAULT)
    paths = {v: _readable_vault(v, runner) for v in vaults}
    candidates = _candidate_names(paths, runner)
    live: list[GapTask] = []
    for v in vaults:
        for name in candidates[v]:
            state, means, body, created = _read_task(v, name, runner)
            if state.state == COULD_NOT_CHECK:
                raise Refused(state.detail, "could-not-check", 2)
            if state.state == LIVE and means is not None:
                live.append(GapTask(v, name, means, body, created))
    return live


def _breaks_line(ch: str) -> bool:
    """A control, format or line-separator character: one that could end or hide a line."""
    return unicodedata.category(ch)[0] == "C" or unicodedata.category(ch) in ("Zl", "Zp")


def _plain_line(label: str, text: str) -> str:
    text = text.strip()
    bad = None
    if not text:
        bad = "is empty"
    elif len(text) > MAX_LINE_CHARS:
        bad = f"is over {MAX_LINE_CHARS} characters"
    elif any(_breaks_line(ch) for ch in text):
        bad = "carries a control, format or line-separator character"
    elif "**" in text or "<" in text:
        bad = "carries '**' or '<'"
    elif text[0] in "#-":
        bad = "starts with '#' or '-'"
    if bad:
        raise Refused(f"{label} {bad} — write one plain line", "invalid-text", 1)
    return text


def _read_line_file(flag: str, path: str) -> str:
    try:
        with open(path, "rb") as f:
            raw = f.read(MAX_TEXT_FILE_BYTES + 1)
    except OSError as e:
        raise Refused(f"{flag} could not be read: {type(e).__name__}", "unreadable-text", 2)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise Refused(f"{flag} is not valid UTF-8 — write one plain line", "invalid-text", 1)
    return _plain_line(flag, text)


def _fenced(text: str) -> str:
    return "".join(f"\\u{ord(ch):04x}" if _breaks_line(ch) else ch for ch in text)


def _cmd_list(args: argparse.Namespace, runner) -> int:
    tasks = live_gap_tasks(args.vault, runner)
    print(LIST_OPEN)
    for t in tasks:
        print(f"{t.link} — means: {_fenced(t.means)}")
    print(LIST_CLOSE)
    return 0


def _appending_diff(old: str, line: str) -> str:
    """The unified diff that appends `line` to `old`, a blank line before it. A diff line
    `difflib` emits without its newline is closed and followed by the `\\ No newline at end of
    file` marker, which lore reads; left bare it runs into the next line and lore refuses it."""
    new = old.rstrip("\n") + f"\n\n{line}"
    diff = difflib.unified_diff(old.splitlines(True), new.splitlines(True), "a", "b")
    return "".join(ln if ln.endswith("\n") else ln + "\n\\ No newline at end of file\n" for ln in diff)


def _link_back(task: GapTask, criterion: str, runner) -> None:
    """Append the criterion's back-link to a reused gap task, unless its body already has it."""
    line = f"**Criterion:** {criterion}"
    if line in (ln.strip() for ln in task.body.splitlines()):
        return
    argv = ["record", "update", f"task/{task.name}", "--vault", task.vault, "--diff"]
    done = call(runner, argv, _appending_diff(task.body, line))
    if done.returncode != 0:
        raise Refused(
            f"lore could not link {criterion} on {task.link}: {lore_said(done.stderr)}", "back-link-failed", 2
        )


def _cmd_ensure(args: argparse.Namespace, runner) -> int:
    means = _read_line_file("--means-file", args.means_file)
    title = _read_line_file("--title-file", args.title_file)
    link, word = ensure(args.vault, args.create_in, means, title, args.criterion, runner)
    print(f"{link} {word}")
    return 0


def ensure(vault: str, create_in: str, means: str, title: str, criterion: str, runner) -> tuple[str, str]:
    """(`<vault>/task/<name>`, `reused` or `created`) of the live gap task stating `means`: the
    oldest such task of the spec's vault (then of trailhead) is reused and back-linked to
    `criterion`, else one is created in `create_in`. Raises `Refused`. The texts are validated here,
    as the command validates the files it reads."""
    means = _plain_line("the means", means)
    title = _plain_line("the title", title)
    if not valid_name(vault):
        raise Refused(f"{vault!r} is not a plain vault name", "invalid-vault", 1)
    if create_in not in (vault, TRAILHEAD_VAULT):
        raise Refused(
            f"--create-in must be the spec's vault {vault!r} or {TRAILHEAD_VAULT!r}", "invalid-create-in", 1
        )
    if _CRITERION_RE.fullmatch(criterion) is None or ".." in criterion:
        raise Refused("--criterion must be spec/<name>#AC<n>", "invalid-criterion", 1)
    wanted = normalize_means(means)
    live = live_gap_tasks(vault, runner)
    vault_rank = {t.vault: i for i, t in reversed(list(enumerate(live)))}
    matching = sorted(
        (t for t in live if normalize_means(t.means) == wanted),
        key=lambda t: (vault_rank[t.vault], t.created or "9999"),
    )
    if matching:
        _link_back(matching[0], criterion, runner)
        return matching[0].link, "reused"
    _readable_vault(create_in, runner)
    body = f"**Means:** {means}\n\n**Criterion:** {criterion}\n"
    argv = [
        "record",
        "create",
        "--kind",
        "task",
        "--title",
        title,
        "--status",
        "open",
        "--vault",
        create_in,
        "--label",
        f"{GAP_LABEL}=true",
    ]
    done = call(runner, argv, body)
    created = (done.stdout or "").strip().splitlines()
    m = _CREATED_RE.fullmatch(created[0]) if created else None
    if done.returncode != 0 or m is None:
        raise Refused(f"lore could not create the gap task: {lore_said(done.stderr)}", "create-failed", 2)
    return f"{create_in}/task/{m.group(1)}", "created"


def _cmd_status(args: argparse.Namespace, runner) -> int:
    m = _LINK_RE.fullmatch(args.link)
    result = (
        status(m.group(1), m.group(2), runner)
        if m
        else GapStatus(COULD_NOT_CHECK, f"{args.link!r} is not <vault>/task/<name>")
    )
    print(result.state)
    if result.detail:
        print(f"gap-task: {result.detail}", file=sys.stderr)
    if result.state == LIVE:
        return 0
    return 2 if result.state == COULD_NOT_CHECK else 1


def main(argv: list[str], runner: Callable | None = None) -> int:
    parser = argparse.ArgumentParser(prog="gap_task.py")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("status", help="read one <vault>/task/<name>")
    p.add_argument("link")
    p = sub.add_parser("list", help="live gap tasks of a vault and the trailhead vault")
    p.add_argument("--vault", required=True)
    p = sub.add_parser("ensure", help="reuse a live gap task with this means, or create one")
    p.add_argument("--vault", required=True)
    p.add_argument("--create-in", required=True)
    p.add_argument("--means-file", required=True)
    p.add_argument("--title-file", required=True)
    p.add_argument("--criterion", required=True)
    args = parser.parse_args(argv)
    runner = runner or default_runner
    if args.command == "status":
        return _cmd_status(args, runner)
    try:
        return (_cmd_list if args.command == "list" else _cmd_ensure)(args, runner)
    except Refused as r:
        print(f"gap-task: reason: {r}", file=sys.stderr)
        print(f"gap-task: reason-code: {r.code}", file=sys.stderr)
        return r.exit_code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
