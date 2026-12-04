#!/usr/bin/env python3
"""The controller's write path for task status, the run's decision log and the run block.

    record.py status   --task T --to S [--child C] [--vault V] [--repo R]    (blocked: reason on stdin)
    record.py decision --run-dir D                                            (text on stdin)
    record.py answer   --run-dir D                                            (text on stdin)
    record.py block    --task T [--vault V] [--repo R]                        (one JSON entry on stdin)

T and C are task ids, bare or as "task/<name>". The controller supplies content and reads nothing:
every command reads the record it writes fresh, builds its own diff, and prints one result line.

status   --to is one of in-progress done blocked dropped ready. Writes go to task/C when --child is
         given, else task/T. done is evidence-gated: the gate report (and, for a child, the build
         report) must pass run_dir.py's check, the gate must say PASS, and the evidence the status
         rests on (committed for a child, committed and pushed for a root) is re-run by evidence.py
         against the repository now, so evidence an agent wrote for itself is never taken alone.
         blocked takes only a reason on stdin and needs no valid report. In a fixed order that makes
         a replay after a crash safe: (1) a child's done adds its Run Metrics row and test-value
         matrix rows to task/T (once per child); (2) the status is written with a note
         (annotation craft/status-note) carrying a scrubbed evidence summary; (3) one entry naming
         the status and the evidence files is appended to the run's decision log (once per task and
         status); (4) the next runnable child is read from lore task graph and printed:
             recorded <status>; next: task/<name>|none
         A parent's done and every blocked write end the run: a cache-placed run directory is then
         removed (a workspace-placed one is left), only after the writes succeeded.
decision appends a timestamped decision, answer the operator's answer, to <run-dir>/decisions.log.
         The log is local. Each entry is framed "### <utc time> <kind> <byte count>" then exactly
         that many bytes, so stored text is byte for byte and cannot forge a frame.
block    appends one entry to the task's open "## Unattended run" block (the latest block, which has
         no Outcome line), in the grammar skills/_shared/unattended.md fixes. stdin is one JSON object:
           {"entry":"decision","summary","question","choice","reasoning"[,"applied":<n>]}
           {"entry":"question","summary","question","options":[{"text","cost","recommended"}],"progress"}
           {"entry":"checkpoint","text"}
           {"entry":"outcome","kind"[,"checkpoint"]}      (ends the run)
         Every value is flattened to one line and credential-scrubbed; a redaction is logged in the block
         as a decision naming the field. The write carries --base, so a record that changed since it
         was read is refused by lore; the write is then retried once from a fresh read.

Every value bound for the vault passes gate_plumbing.safe. Exit 0 done; 1 refused on the content
(evidence, report, block, lore write); 2 could not run. "reason-code: <code>" on stderr: bad-status,
bad-entry, usage, no-run-dir, record-unreadable, shared-layer-record, report-invalid,
evidence-contradicts-report, evidence-unverifiable, gate-not-pass, report-not-success,
lore-write-failed, graph-unreadable, block-closed, block-unparsable, block-write-failed,
no-block, unsafe-diff, and the codes of run_dir.py.
"""

from __future__ import annotations

import argparse
import contextlib
import difflib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import evidence  # noqa: E402
import gate_plumbing  # noqa: E402
import run_block  # noqa: E402
import run_dir  # noqa: E402
import test_value  # noqa: E402

PROG = "record.py"
STATUSES = ("in-progress", "done", "blocked", "dropped", "ready")
LOG_NAME = "decisions.log"
NOTE_KEY = "craft/status-note"
LORE_TIMEOUT_SECONDS = 60
CONTEXT_LINES = 2
FIELD_CHARS = 1000
NOTE_CHARS = 400
METRICS_HEADING = "## Run Metrics"
METRICS_COLUMNS = ("Task", "Band", "Dispatches", "Status", "Drift-Gate", "Model", "Elapsed")
_METRICS_HEADING_RE = re.compile(r"^##\s+Run Metrics\s*$", re.IGNORECASE)
_FRAME_RE = re.compile(rb"### (\S+) ([a-z]+) (\d+)\n")
_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_LABEL_RE = re.compile(r"^\*\*([^*:]+):\*\*\s*(.*)$")
_NOTE_UNSAFE_RE = re.compile(r"[^A-Za-z0-9 .,:;/_=@+()\[\]-]")
_GRAPH_CHILD_RE = re.compile(r"^\s+(\S+) \[ready\] \(runnable\)")
_SHA_RE = re.compile(r"\b[0-9a-f]{7,64}\b")


class Refusal(Exception):
    def __init__(self, message: str, code: str, exit_code: int = 2):
        self.code = code
        self.exit_code = exit_code
        super().__init__(message)


class Ctx:
    def __init__(self, lore, git, stdin, now):
        self.lore = lore
        self.git = git
        self.stdin = stdin
        self.now = now


def lore_runner(argv: list[str], stdin: str | None = None) -> subprocess.CompletedProcess:
    kwargs = {"stdin": subprocess.DEVNULL} if stdin is None else {"input": stdin}
    return subprocess.run(
        ["lore", *argv], capture_output=True, text=True, timeout=LORE_TIMEOUT_SECONDS, shell=False, **kwargs
    )


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _lore(ctx: Ctx, argv: list[str], stdin: str | None = None) -> subprocess.CompletedProcess:
    try:
        return ctx.lore(argv, stdin)
    except (OSError, subprocess.SubprocessError) as e:
        return subprocess.CompletedProcess(["lore", *argv], 127, "", f"lore unavailable: {type(e).__name__}")


def _vault(vault: str | None) -> list[str]:
    return ["--vault", vault] if vault else []


def _call(fn, argv, **kw) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = fn(argv, **kw)
    return code, out.getvalue(), err.getvalue()


def _reason_code(err: str) -> str:
    lines = [ln for ln in err.splitlines() if "reason-code:" in ln]
    return lines[-1].split("reason-code:", 1)[1].strip() if lines else ""


def _task_name(value: str | None, what: str) -> str:
    name = value[len("task/"):] if value and value.startswith("task/") else value
    return run_dir._safe_value(name, what)


def _read_stdin(ctx: Ctx) -> bytes:
    raw = ctx.stdin.read(gate_plumbing.MAX_BYTES + 1)
    if len(raw) > gate_plumbing.MAX_BYTES:
        raise Refusal("stdin exceeds the size cap", "stdin-too-large")
    return raw


def _read_text_stdin(ctx: Ctx) -> str:
    raw = _read_stdin(ctx)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise Refusal("stdin is not valid UTF-8", "non-utf8-stdin")
    if not text.strip():
        raise Refusal("stdin is empty", "empty-stdin")
    return text


# ---- text handed to the vault ---------------------------------------------------------


def _flat(value: str, limit: int = FIELD_CHARS) -> tuple[str, bool]:
    """One scrubbed line, and whether the scrub redacted anything."""
    raw = " ".join(value.split())[:limit]
    clean = gate_plumbing.safe(raw)
    return clean, "[redacted]" in clean and "[redacted]" not in raw


def _note_text(value: str, trusted: str = "") -> str:
    """An annotation value: the untrusted part scrubbed, then only plain characters kept. trusted is
    text this script derived itself (a run directory path), whose hex key the scrub would mistake for a secret."""
    clean, _ = _flat(value, NOTE_CHARS)
    return _NOTE_UNSAFE_RE.sub("", clean + trusted)[:NOTE_CHARS + len(trusted)]


def _cell(value: str) -> str:
    return test_value.record_text(value) or "-"


# ---- the decision log -----------------------------------------------------------------


def read_log(directory: Path) -> list[tuple[str, str, bytes]]:
    """The frames of a run directory's decision log: (utc time, kind, payload)."""
    try:
        data = (Path(directory) / LOG_NAME).read_bytes()
    except OSError:
        return []
    frames, pos = [], 0
    while pos < len(data):
        m = _FRAME_RE.match(data, pos)
        if not m:
            break
        start = m.end()
        end = start + int(m.group(3))
        if end >= len(data) + 1 or data[end : end + 1] != b"\n":
            break
        frames.append((m.group(1).decode(), m.group(2).decode(), data[start:end]))
        pos = end + 1
    return frames


def _append_log(ctx: Ctx, directory: Path, kind: str, payload: bytes) -> None:
    stamp = ctx.now().strftime("%Y-%m-%dT%H:%M:%SZ")
    frame = f"### {stamp} {kind} {len(payload)}\n".encode() + payload + b"\n"
    fd = os.open(Path(directory) / LOG_NAME, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        os.write(fd, frame)
        os.fsync(fd)
    finally:
        os.close(fd)


def _usable_dir(path: Path) -> bool:
    return path.is_dir() and not path.is_symlink()


def _log_status(ctx: Ctx, directory: Path, rid: str, status: str, evidence_paths: list[Path]) -> None:
    head = f"task: {rid}\nstatus: {status}\n"
    if any(kind == "status" and payload.decode("utf-8", "replace").startswith(head) for _, kind, payload in read_log(directory)):
        return
    names = "\n".join(f"evidence: {p}" for p in evidence_paths) or "evidence: none"
    _append_log(ctx, directory, "status", (head + names + "\n").encode())


def _cmd_log(ctx: Ctx, kind: str, directory: str) -> int:
    path = Path(directory)
    if not _usable_dir(path):
        raise Refusal(f"no run directory at {directory[:80]!r}", "no-run-dir")
    run_dir._own_dir(path)
    raw = _read_stdin(ctx)
    if not raw.strip():
        raise Refusal("stdin is empty", "empty-stdin")
    _append_log(ctx, path, kind, raw)
    print(f"recorded {kind}")
    return 0


# ---- diffs ----------------------------------------------------------------------------


def _lines(text: str) -> list[str]:
    parts = text.split("\n")
    tail = parts.pop()
    return [p + "\n" for p in parts] + ([tail] if tail else [])


def make_diff(old: str, new: str) -> str:
    """A unified diff lore applies: leading context only, so no hunk ends on a context line (lore
    strips trailing whitespace from stdin, which would eat a blank one), and a missing final newline
    marked the way patch marks it. Empty when nothing changes."""
    if old == new:
        return ""
    raw = list(difflib.unified_diff(_lines(old), _lines(new), "a", "b", n=CONTEXT_LINES))
    hunks: list[list[str]] = []
    for line in raw[2:]:
        if line.startswith("@@"):
            hunks.append([line])
        else:
            hunks[-1].append(line)
    out = ["--- a\n", "+++ b\n"]
    for hunk in hunks:
        header, body = hunk[0], hunk[1:]
        while body and body[-1].startswith(" "):
            body.pop()
        m = _HUNK_RE.match(header)
        old_n = sum(1 for ln in body if ln[0] in " -")
        new_n = sum(1 for ln in body if ln[0] in " +")
        if old_n == 0:
            raise Refusal("the change has no line of the old text to anchor on", "unsafe-diff", 1)
        out.append(f"@@ -{m.group(1)},{old_n} +{m.group(3)},{new_n} @@\n")
        for ln in body:
            out.append(ln if ln.endswith("\n") else ln + "\n\\ No newline at end of file\n")
    return "".join(out)


def _read_record(ctx: Ctx, rid: str, vault: str | None) -> dict:
    r = _lore(ctx, ["record", "show", "--json", *_vault(vault), rid])
    if r.returncode != 0:
        raise Refusal(f"lore could not read {rid}", "record-unreadable", 1)
    try:
        data = json.loads(r.stdout)
    except ValueError:
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("body"), str) or not isinstance(data.get("revision"), str):
        raise Refusal(f"lore returned no body for {rid}", "record-unreadable", 1)
    if data.get("layer") != "personal":
        raise Refusal(f"{rid} is not in a personal-layer vault, so its body is escaped", "shared-layer-record")
    return data


def _write_body(ctx: Ctx, rid: str, vault: str | None, rec: dict, new: str) -> bool:
    """Write new over the body read as rec; False when lore refused (changed since, or an error)."""
    diff = make_diff(rec["body"], new)
    if not diff:
        return True
    r = _lore(ctx, ["record", "update", rid, *_vault(vault), "--diff", "--base", rec["revision"]], diff)
    return r.returncode == 0


# ---- markdown helpers -----------------------------------------------------------------


def _with_eol(body: str) -> str:
    return body if not body or body.endswith("\n") else body + "\n"


def _headings(lines: list[str]) -> list[int]:
    fence, out = None, []
    for i, line in enumerate(lines):
        m = run_block._FENCE_RE.match(line)
        if fence is not None:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence):
                fence = None
            continue
        if m:
            fence = m.group(1)
        elif run_block._HEADING_RE.match(line):
            out.append(i)
    return out


def _section(lines: list[str], heading_re) -> tuple[int, int] | None:
    heads = _headings(lines)
    for n, i in enumerate(heads):
        if heading_re.match(lines[i]):
            return i, heads[n + 1] if n + 1 < len(heads) else len(lines)
    return None


def _last_nonblank(lines: list[str], lo: int, hi: int) -> int:
    for i in range(hi - 1, lo - 1, -1):
        if lines[i].strip():
            return i
    return lo


def _append_rows(body: str, heading_re, create: list[str], rows: list[str]) -> str:
    """Add rows under the section heading_re names, or append the whole section built from create."""
    body = _with_eol(body)
    lines = body.split("\n")
    found = _section(lines, heading_re)
    if found is None:
        sep = "" if not body or body.endswith("\n\n") else "\n"
        return body + sep + "\n".join([*create, *rows]) + "\n"
    at = _last_nonblank(lines, *found) + 1
    lines[at:at] = rows
    return "\n".join(lines)


# ---- run end, next child --------------------------------------------------------------


def _end_run(ctx: Ctx, repo: str, task: str) -> None:
    try:
        pl = run_dir._place(ctx.git, repo, task)
        if pl.runs_root is not None:
            run_dir._remove_cache_dir(pl.runs_root, pl.run_dir)
    except run_dir.Refusal as r:
        print(f"{PROG}: note: run directory not removed: {r}", file=sys.stderr)


def _next_child(ctx: Ctx, task: str, vault: str | None) -> str:
    r = _lore(ctx, ["task", "graph", *_vault(vault), task])
    if r.returncode != 0:
        raise Refusal(f"lore could not read the task graph of {task}", "graph-unreadable", 1)
    for line in r.stdout.splitlines():
        m = _GRAPH_CHILD_RE.match(line)
        if m:
            return f"task/{m.group(1)}"
    return "none"


# ---- status ---------------------------------------------------------------------------


def _head(directory: Path, kind: str) -> dict[str, str]:
    text = run_dir._read_regular(directory / run_dir._kind_file(kind), "symlinked-report", f"{kind} report")
    return run_dir._parse_report(text.decode("utf-8", "replace"))[0], text.decode("utf-8", "replace")


def _outcome(directory: Path, kind: str) -> tuple[str, dict[str, str], str]:
    head, text = _head(directory, kind)
    key = run_dir.REPORT_SPEC[kind][0]
    words = head.get(key, "").split()
    return (words[0] if words else ""), head, text


def _check_report(ctx: Ctx, repo: str, task: str, child: str | None, kind: str) -> None:
    extra = ["--child", child] if child else []
    code, _, err = _call(run_dir.main, ["check", "--task", task, "--repo", repo, *extra, "--kind", kind], git=ctx.git)
    if code == 0:
        return
    inner = _reason_code(err)
    shown = "evidence-contradicts-report" if inner == "evidence-contradicts-report" else "report-invalid"
    raise Refusal(f"the {kind} report is not valid ({inner or 'unreadable'})", shown, 1 if code == 1 else 2)


def _recheck(ctx: Ctx, repo: str, directory: Path, claim: str) -> dict:
    """Re-run evidence.py for the claim against the repository now; the stored file only says what to check."""
    try:
        stored = json.loads(
            run_dir._read_regular(directory / f"evidence-{claim}.json", "evidence-unreadable", f"evidence-{claim}")
            .decode("utf-8", "replace")
        )
    except (run_dir.Invalid, ValueError):
        raise Refusal(f"evidence-{claim} is missing or unreadable", "report-invalid", 1)
    if not isinstance(stored, dict) or stored.get("claim") != claim or stored.get("ok") is not True:
        raise Refusal(f"evidence-{claim} does not say the claim holds", "evidence-contradicts-report", 1)
    branch = stored.get("branch")
    if not isinstance(branch, str):
        raise Refusal(f"evidence-{claim} names no branch", "evidence-contradicts-report", 1)
    if claim == "committed":
        detail = str(stored.get("detail", ""))
        shas = _SHA_RE.findall(detail.split("after base:", 1)[1]) if "after base:" in detail else []
        shas = shas or [str(stored.get("head", ""))]
        if not isinstance(stored.get("base"), str):
            raise Refusal("evidence-committed names no base", "evidence-contradicts-report", 1)
        argv = ["committed", "--base", stored["base"], *[a for s in shas for a in ("--sha", s)]]
    else:
        argv = ["pushed", "--attempts", "1"]
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "recheck.json"
        code, _, err = _call(
            evidence.main,
            [*argv[:1], "--repo", repo, "--branch", branch, *argv[1:], "--run-dir", tmp, "--out", str(out)],
            git=ctx.git,
            sleep=lambda _s: None,
        )
        if code == 0:
            return json.loads(out.read_text())
        if code == 1:
            detail = json.loads(out.read_text()).get("detail", "")
            raise Refusal(f"re-checked {claim}: {detail}", "evidence-contradicts-report", 1)
    if _reason_code(err) in ("bad-ref", "unsafe-value", "usage"):
        raise Refusal(f"re-checked {claim}: {_reason_code(err)}", "evidence-contradicts-report", 1)
    raise Refusal(f"could not re-check {claim}: {_reason_code(err)}", "evidence-unverifiable", 2)


def _summary(fresh: list[dict]) -> str:
    return "; ".join(f"{e['claim']} ok commit {e['head'][:12]} branch {e['branch']}" for e in fresh)


def _verify_done(ctx: Ctx, repo: str, task: str, child: str | None, pl) -> tuple[str, list[Path], dict]:
    directory = pl.run_dir / child if child else pl.run_dir
    if not _usable_dir(pl.run_dir):
        raise Refusal("no run directory, so no report to rest a done on", "report-invalid", 1)
    top = str(run_dir._repo_top(ctx.git, repo))
    kinds = ("build", "gate") if child else ("gate",)
    for kind in kinds:
        _check_report(ctx, repo, task, child, kind)
    reports = {}
    for kind in kinds:
        outcome, head, text = _outcome(directory, kind)
        if outcome not in run_dir.REPORT_SPEC[kind][2]:
            raise Refusal(f"the {kind} report says {outcome}", "gate-not-pass" if kind == "gate" else "report-not-success", 1)
        reports[kind] = (outcome, head, text)
    claims = ("committed",) if child else ("committed", "pushed")
    fresh = [_recheck(ctx, top, directory, c) for c in claims]
    return _summary(fresh), [directory / f"evidence-{c}.json" for c in claims], reports


def _failing_kind(pl, child: str | None) -> str:
    directory = pl.run_dir / child if child else pl.run_dir
    kinds = ("prover", "build", "gate") if child else ("start", "prover", "build", "gate")
    required = ("build", "gate") if child else ("gate",)
    missing = []
    for kind in kinds:
        if not (directory / run_dir._kind_file(kind)).is_file():
            if kind in required:
                missing.append(kind)
            continue
        try:
            outcome = _outcome(directory, kind)[0]
        except run_dir.Refusal:
            return kind
        if outcome not in run_dir.REPORT_SPEC[kind][2]:
            return kind
    return missing[0] if missing else "none"


def _metrics_and_matrix(ctx: Ctx, task: str, vault: str | None, child: str, reports: dict) -> None:
    rid = f"task/{task}"
    for attempt in (0, 1):
        rec = _read_record(ctx, rid, vault)
        body = _with_eol(rec["body"])
        new = _add_rows(body, child, reports)
        if _write_body(ctx, rid, vault, rec, new):
            return
        if attempt:
            raise Refusal(f"lore refused the metrics write to {rid}", "lore-write-failed", 1)


def _add_rows(body: str, child: str, reports: dict) -> str:
    build_status, build_head, build_text = reports["build"]
    lines = body.split("\n")
    section = _section(lines, _METRICS_HEADING_RE)
    seen = section is not None and any(
        ln.startswith("|") and ln.strip("|").split("|")[0].strip() == child for ln in lines[section[0] : section[1]]
    )
    if not seen:
        cells = [child, build_head.get("Band", ""), build_head.get("Dispatches", ""), build_status,
                 reports["gate"][0], build_head.get("Model", ""), build_head.get("Elapsed", "")]
        row = "| " + " | ".join(_cell(c) for c in cells) + " |"
        header = ["| " + " | ".join(METRICS_COLUMNS) + " |", "| " + " | ".join(["---"] * len(METRICS_COLUMNS)) + " |"]
        body = _append_rows(body, _METRICS_HEADING_RE, ["", METRICS_HEADING, "", *header][1 if body.endswith("\n\n") or not body else 0:], [row])
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as f:
        f.write(body)
        path = f.name
    try:
        code, out, err = _call(test_value.main, ["log", "matrix", "--task", child, "--record", path], stdin=build_text)
    finally:
        os.unlink(path)
    if code == 0:
        rows = out.splitlines()
    else:
        rows = [f"| {child} | duplicate matrix | | | | unresolved | task:{child} rows not recorded ({_reason_code(err) or 'script-error'}) |"]
    if not rows:
        return body
    _, header_out, _ = _call(test_value.main, ["log", "header"])
    return _append_rows(body, test_value._FINDINGS_HEADING_RE, [*header_out.splitlines()], rows)


def _cmd_status(ctx: Ctx, a) -> int:
    task = _task_name(a.task, "--task")
    child = _task_name(a.child, "--child") if a.child else None
    if a.to not in STATUSES:
        raise Refusal(f"--to {str(a.to)[:30]!r} is not one of {' '.join(STATUSES)}", "bad-status")
    repo = a.repo or os.getcwd()
    pl = run_dir._place(ctx.git, repo, task)
    target = child or task
    note, trusted, evidence_paths, reports = None, "", [], None
    if a.to == "done":
        summary, evidence_paths, reports = _verify_done(ctx, repo, task, child, pl)
        note = summary
    elif a.to == "blocked":
        reason = _read_text_stdin(ctx)
        kind = _failing_kind(pl, child) if _usable_dir(pl.run_dir) else "none"
        note = f"blocked: {reason}"
        trusted = f"; run-dir {pl.run_dir}; failing report kind {kind}"
    if a.to == "done" and child:
        _metrics_and_matrix(ctx, task, a.vault, child, reports)
    argv = ["record", "update", f"task/{target}", *_vault(a.vault), "--status", a.to]
    if note:
        argv += ["--annotation", f"{NOTE_KEY}={_note_text(note, trusted)}"]
    if _lore(ctx, argv).returncode != 0:
        raise Refusal(f"lore refused the status write to task/{target}", "lore-write-failed", 1)
    if _usable_dir(pl.run_dir):
        _log_status(ctx, pl.run_dir, f"task/{target}", a.to, evidence_paths)
    else:
        print(f"{PROG}: note: no run directory, decision log not written", file=sys.stderr)
    nxt = _next_child(ctx, task, a.vault)
    if (a.to == "done" and not child) or a.to == "blocked":
        _end_run(ctx, repo, task)
    print(f"recorded {a.to}; next: {nxt}")
    return 0


# ---- block ----------------------------------------------------------------------------


def _blocks(lines: list[str]) -> list[tuple[int, int]]:
    heads = _headings(lines)
    out = []
    for n, i in enumerate(heads):
        if run_block._BLOCK_RE.match(lines[i]):
            out.append((i, heads[n + 1] if n + 1 < len(heads) else len(lines)))
    return out


def _labels(lines: list[str], lo: int, hi: int) -> dict[str, tuple[int, int]]:
    marks = [(i, m.group(1).strip().lower()) for i in range(lo, hi)
             if (m := _LABEL_RE.match(lines[i])) and m.group(1) != "Answer"]
    return {name: (i, marks[n + 1][0] if n + 1 < len(marks) else hi) for n, (i, name) in enumerate(marks)}


def _entry_fields(entry: dict, names: tuple[str, ...], redacted: list[str]) -> dict[str, str]:
    out = {}
    for name in names:
        value = entry.get(name)
        if not isinstance(value, str) or not value.strip():
            raise Refusal(f"the entry needs a non-empty {name}", "bad-entry")
        clean, hit = _flat(value)
        if hit:
            redacted.append(name)
        out[name] = clean
    return out


def _decision_lines(n: int, f: dict[str, str], applied) -> list[str]:
    lines = [f"{n}. **{f['summary']}**", f"   - Question: {f['question']}", f"   - Choice: {f['choice']}",
             f"   - Reasoning: {f['reasoning']}"]
    if applied is not None:
        lines.append(f"   - Applied: Q{applied}")
    return lines


def _insert_in_section(lines, labels, name, new, create_before):
    """Put new after the last entry line of the section name, creating the section when absent."""
    if name in labels:
        lo, hi = labels[name]
        at = _last_nonblank(lines, lo, hi) + 1
        lines[at:at] = new
        return
    anchor = next((labels[k][0] for k in create_before if k in labels), None)
    if anchor is None:
        anchor = max((hi for _, hi in labels.values()), default=0)
        anchor = _last_nonblank(lines, 0, anchor) + 1 if labels else anchor
    lines[anchor:anchor] = [f"**{name.capitalize()}:**", *new]


def build_block_body(body: str, entry: dict) -> tuple[str, list[str]]:
    """The body with entry added to the open block, and the fields whose credential-shaped text was redacted."""
    lines = _with_eol(body).split("\n")
    blocks = _blocks(lines)
    if not blocks:
        raise Refusal("the record has no unattended run block", "no-block", 1)
    lo, hi = blocks[-1]
    labels = _labels(lines, lo, hi)
    if "outcome" in labels:
        raise Refusal("the latest run block already has an outcome: it was taken over or finished", "block-closed", 1)
    try:
        report = run_block.build_report("\n".join(lines))
    except gate_plumbing.Refusal as r:
        raise Refusal(f"the run block does not parse: {r.reason_code}", "block-unparsable", 1)
    kind = entry.get("entry")
    redacted: list[str] = []
    decisions = 0
    if "decisions" in labels:
        dlo, dhi = labels["decisions"]
        decisions = max((int(m.group(1)) for ln in lines[dlo:dhi] if (m := re.match(r"^(\d+)\. ", ln))), default=0)
    extra_decisions: list[str] = []
    if kind == "decision":
        f = _entry_fields(entry, ("summary", "question", "choice", "reasoning"), redacted)
        applied = entry.get("applied")
        if applied is not None and not (isinstance(applied, int) and 0 < applied < 10000):
            raise Refusal("applied must be a question number", "bad-entry")
        _insert_in_section(lines, labels, "decisions", _decision_lines(decisions + 1, f, applied), ("parked questions", "checkpoint"))
        decisions += 1
    elif kind == "question":
        f = _entry_fields(entry, ("summary", "question", "progress"), redacted)
        options = entry.get("options")
        if not isinstance(options, list) or not options or len(options) > 26:
            raise Refusal("the entry needs one to 26 options", "bad-entry")
        rendered = []
        for i, opt in enumerate(options):
            if not isinstance(opt, dict):
                raise Refusal("an option is {text, cost, recommended}", "bad-entry")
            parts = _entry_fields({k: re.sub(r"(?i)\(recommended\)", "", str(opt.get(k, ""))) for k in ("text", "cost")},
                                  ("text", "cost"), redacted)
            rendered.append(f"({chr(97 + i)}) {parts['text']} — costs {parts['cost']}" + (" (recommended)" if opt.get("recommended") else ""))
        top = re.search(r"^highest-q: Q(\d+)$", report, re.MULTILINE)
        n = int(top.group(1)) + 1 if top else 1
        new = [f"- Q{n}: **{f['summary']}**", f"  - Question: {f['question']}", f"  - Options: {'; '.join(rendered)}",
               f"  - Progress: {f['progress']}"]
        if "parked questions" in labels:
            plo, phi = labels["parked questions"]
            if lines[plo].strip() == "**Parked questions:** none":
                lines[plo] = "**Parked questions:**"
        _insert_in_section(lines, labels, "parked questions", new, ("checkpoint",))
    elif kind == "checkpoint":
        text = _entry_fields(entry, ("text",), redacted)["text"]
        _set_checkpoint(lines, labels, lo, text)
    elif kind == "outcome":
        value = entry.get("kind")
        if value not in run_block._OUTCOMES:
            raise Refusal("outcome kind is not one of the unattended outcomes", "bad-entry")
        if entry.get("checkpoint") is not None:
            _set_checkpoint(lines, labels, lo, _entry_fields(entry, ("checkpoint",), redacted)["checkpoint"])
            labels = _labels(lines, lo, _blocks(lines)[-1][1])
        at = labels["checkpoint"][0] if "checkpoint" in labels else _last_nonblank(lines, lo, hi) + 1
        lines[at:at] = [f"**Outcome:** {value}"]
    else:
        raise Refusal("entry is one of decision question checkpoint outcome", "bad-entry")
    if redacted and kind != "outcome":
        labels = _labels(lines, lo, _blocks(lines)[-1][1])
        for name in redacted:
            decisions += 1
            f = {"summary": "A credential-shaped value was redacted", "question": f"the {name} field of a {kind} entry",
                 "choice": "redacted before the write", "reasoning": "the credential scrub replaced a credential-shaped span"}
            _insert_in_section(lines, labels, "decisions", _decision_lines(decisions, f, None), ("parked questions", "checkpoint"))
            labels = _labels(lines, lo, _blocks(lines)[-1][1])
    new = "\n".join(lines)
    try:
        run_block.build_report(new)
    except gate_plumbing.Refusal as r:
        raise Refusal(f"the entry would leave a block that does not parse: {r.reason_code}", "block-unparsable", 1)
    return new, redacted


def _set_checkpoint(lines, labels, lo, text):
    if "checkpoint" in labels:
        lines[labels["checkpoint"][0]] = f"**Checkpoint:** {text}"
    else:
        at = max((labels[k][0] for k in ("rituals", "format") if k in labels), default=lo) + 1
        lines[at:at] = [f"**Checkpoint:** {text}"]


def _cmd_block(ctx: Ctx, a) -> int:
    task = _task_name(a.task, "--task")
    rid = f"task/{task}"
    try:
        entry = json.loads(_read_text_stdin(ctx))
    except ValueError:
        entry = None
    if not isinstance(entry, dict):
        raise Refusal("stdin is not one JSON object", "bad-entry")
    for attempt in (0, 1):
        rec = _read_record(ctx, rid, a.vault)
        new, _ = build_block_body(rec["body"], entry)
        if _write_body(ctx, rid, a.vault, rec, new):
            break
        if attempt:
            raise Refusal(f"lore refused the block write to {rid} twice", "block-write-failed", 1)
    if entry.get("entry") == "outcome":
        _end_run(ctx, a.repo or os.getcwd(), task)
    print(f"recorded {entry['entry']}")
    return 0


# ---- entry point ----------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog=PROG, exit_on_error=False)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("status", exit_on_error=False)
    s.add_argument("--task", required=True)
    s.add_argument("--to", required=True)
    s.add_argument("--child")
    s.add_argument("--vault")
    s.add_argument("--repo")
    for name in ("decision", "answer"):
        sub.add_parser(name, exit_on_error=False).add_argument("--run-dir", required=True)
    b = sub.add_parser("block", exit_on_error=False)
    b.add_argument("--task", required=True)
    b.add_argument("--vault")
    b.add_argument("--repo")
    return p


def _run(argv, ctx: Ctx) -> int:
    try:
        a = _parser().parse_args(argv)
    except (argparse.ArgumentError, SystemExit):
        raise Refusal("bad arguments", "usage")
    if a.cmd == "status":
        return _cmd_status(ctx, a)
    if a.cmd == "block":
        return _cmd_block(ctx, a)
    return _cmd_log(ctx, a.cmd, a.run_dir)


def main(argv: list[str] | None = None, *, lore=lore_runner, git=run_dir._git, stdin=None, now=_now) -> int:
    ctx = Ctx(lore, git, stdin or sys.stdin.buffer, now)
    try:
        return _run(sys.argv[1:] if argv is None else argv, ctx)
    except (Refusal, run_dir.Refusal) as r:
        code, exit_code = r.code, getattr(r, "exit_code", 2)
        print(f"{PROG}: reason: {gate_plumbing.safe(gate_plumbing.clip(str(r), 500))}", file=sys.stderr)
        print(f"{PROG}: reason-code: {code}", file=sys.stderr)
        return exit_code
    except gate_plumbing.Refusal as r:
        return gate_plumbing.emit_refusal(PROG, r)


if __name__ == "__main__":
    sys.exit(main())
