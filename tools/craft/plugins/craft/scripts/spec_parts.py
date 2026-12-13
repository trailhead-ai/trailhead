#!/usr/bin/env python3
"""Spec parts: gives a slice step only the parts of a spec it decides on, read through lore. Nothing it
does writes a record.

    spec_parts.py criteria     --spec S --ids AC1,AC5 [--vault V]
    spec_parts.py section      --spec S --name HEADING [--vault V]
    spec_parts.py slice-inputs --spec S --out FILE [--vault V]

`S` is a bare spec name or `spec/<name>`. Every record name (the spec, the vault, and each task name read from
lore's search hits) is checked against the safe-name shape (`followup_gather._shape_ok`) before it reaches a
lore command; a name that fails stops the script with `invalid-name`.

criteria    prints `ACn: <the criterion's own words>` for each requested id, in the order asked, read by number
            (the `Verified by` trailer and the id prefix are left off, as the check list shows them). Any id the
            spec does not hold refuses the whole command, `criterion-not-found`, naming each missing id; nothing
            is printed then.
section     prints one `## <heading>` section, heading line included, or refuses `section-not-found`.
slice-inputs writes one JSON file, atomically with mode 0600, for the slice proposer, the only reader of it.
            The keys are exactly:
              spec         the bare spec name
              basis        `gate-certified`, or `legacy-prose-match` for a spec with no `ACn` identifiers (then
                           `tokens` is null and `left` is empty)
              tokens       candidate_set.py's token block: criteria, covered, candidates, partial, waiting,
                           entries-open, entries-awaiting-operator, entries-folded (each a list), complete-eligible
                           (a bool), and void, closed, closed-uncounted (lists)
              entries      each open follow-up entry: id, title, what, where, found, verdict (its governing
                           verdict kind or null), awaits_operator, security, detail (for a security entry, the
                           detail this machine holds under its ref, else `none on this machine`; null for any
                           other entry), security_urgent, severity, category,
                           parent (`task/<name>` of the spec's most recently updated done or dropped slice parent,
                           the parent a move of the entry is recorded under, or null when the spec has none)
              open_questions  the spec's `## Open Questions` text ("" when absent)
              left         `{ACn: words}` for every candidate and every partly covered criterion: what is left
              close_stuck  `[{parent, criteria}]` for each open slice parent stuck only on its manual check
              snapshot     {spec, spec_revision, open_slice_parents}: the spec record's revision as read, and the
                           sorted names of the tasks labelled `craft/slice-parent`, linked to the spec, in an open
                           status (`open`, `ready`, `in-progress`, `blocked`). A spec-linked task without the
                           label is not an open slice. A later writer re-reads the spec and compares.
            The tokens come from candidate_set.py over the ledger reconciled in memory against the spec's done
            slice parents (a done parent with no ledger line counts as covered; a line with no coverage token
            gains its parent's), after ledger_gate.py has certified that reconciled body. The Gauntlet and
            Slices sections are never copied into the file.

The ledger refusals carry the gate's own `reason-code:` token (exit 1 for a violation, 2 when the gate could not
certify). Every other failure is exit 2. A refusal prints `spec_parts.py: reason: ...` and
`spec_parts.py: reason-code: ...` on stderr.

This module is also the library `slice_prepare.py` uses.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import candidate_set  # noqa: E402
import checklist_gather  # noqa: E402
import covers_gate  # noqa: E402
import followup_gather as gather  # noqa: E402
import followups  # noqa: E402
import found_work  # noqa: E402
import markdown_section  # noqa: E402
import parent_coverage  # noqa: E402
import pending_check  # noqa: E402
import spec_write as sw  # noqa: E402
from gate_plumbing import Refusal, emit_refusal, safe  # noqa: E402

PROG = "spec_parts.py"
GATE_TIMEOUT_SECONDS = 60
OPEN_STATUSES = ("open", "ready", "in-progress", "blocked")
OPEN_STATUS_QUERY = "-status:done -status:dropped -status:superseded"
RUN_LABEL = "craft/slice-run"
SLICES_HEADING = "## Slices"
WAITING_HEADING = "## Waiting"
OPEN_QUESTIONS_HEADING = "## Open Questions"
SLICES_DUPLICATE = "duplicate-slices-heading"
WAITING_DUPLICATE = "duplicate-waiting-heading"
LEGACY_BASIS = "legacy-prose-match"
GATE_BASIS = "gate-certified"
NO_CLAIM = "no value claim recorded"
_REASON_CODE_RE = re.compile(r"reason-code:\s*([a-z0-9-]+)")
_LABEL_END_RE = re.compile(r"^(?:\*\*[^*\n]+:\*\*|#{1,6}[ \t])")
_TOKEN_KEYS = candidate_set.STDOUT_LINE_KEYS + candidate_set.CRITERIA_STATE_LINE_KEYS


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refusal(message, "invalid-arguments", 2)


# --- reading -------------------------------------------------------------------


def bare_spec(spec: str) -> str:
    """The bare spec name of `spec` (`spec/<name>` or `<name>`), shape-checked before any lore call."""
    name = spec.removeprefix("spec/")
    sw.check_names(name)
    return name


@dataclass(frozen=True)
class SpecRead:
    name: str
    vault: str
    sidecar: dict
    body: str
    revision: str


def read_spec(runner, spec: str, vault: str | None = None) -> SpecRead:
    name = bare_spec(spec)
    sw.check_names(vault)
    vault = sw.resolve_vault(runner, name, vault)
    sidecar, body, revision, layer = sw.read_record(
        runner, vault, f"spec/{name}", "spec-not-found", personal_only=False
    )
    if layer == "shared":
        body = checklist_gather._unescape(body)
    return SpecRead(name, vault, sidecar, body, revision)


def _vault_dir(runner, vault: str) -> str:
    try:
        return gather.vault_path(runner, vault)
    except gather.GatherError as err:
        raise sw.refusal_from(err)


def slice_parents(runner, vault: str, spec: str, status_query: str, statuses: tuple[str, ...]):
    """[(name, sidecar, body)] of the tasks labelled `craft/slice-parent`, linked to `spec`, in one of
    `statuses`, in name order. `status_query` is the search's status clause. A search that fails, is
    truncated or cannot be read refuses: it is never read as nothing found."""
    vault_dir = _vault_dir(runner, vault)
    query = f"kind:task related-spec:{spec} has:label.craft.slice-parent {status_query}"
    try:
        doc = gather._call_json(runner, ["search", query, "--json", "--limit", gather.SEARCH_LIMIT])
    except gather.GatherError as err:
        raise sw.refusal_from(err)
    hits = doc.get("hits") if isinstance(doc, dict) else None
    if not isinstance(hits, list):
        raise Refusal("lore's search reply is not readable", "lore-output-not-json", 2)
    if doc.get("truncated"):
        raise Refusal("the search was cut short", "search-truncated", 2)
    names: set[str] = set()
    for hit in hits:
        hit_id = hit.get("id") if isinstance(hit, dict) else None
        if not isinstance(hit_id, str) or hit.get("vault") != vault_dir or not hit_id.startswith(vault_dir + "/"):
            continue
        kind, _, slug = hit_id[len(vault_dir) + 1 :].partition("/")
        if kind != "task":
            continue
        sw.check_names(slug)
        names.add(slug)
    found = []
    for name in sorted(names):
        sidecar, body, _, layer = sw.read_record(runner, vault, f"task/{name}", "task-not-found", personal_only=False)
        if parent_coverage.is_slice_parent(sidecar, spec, statuses):
            found.append((name, sidecar, checklist_gather._unescape(body) if layer == "shared" else body))
    return found


def _field(body: str, label: str) -> str | None:
    lines, masked = markdown_section.split_body(body)
    prefix = re.compile(rf"^\*\*{re.escape(label)}:\*\*[ \t]*(.*)$")
    for i, line in enumerate(lines):
        match = None if masked[i] else prefix.match(line)
        if match is None:
            continue
        parts = [match.group(1).strip()]
        for follow, hidden in zip(lines[i + 1 :], masked[i + 1 :]):
            if not follow.strip() or (not hidden and _LABEL_END_RE.match(follow)):
                break
            parts.append(follow.strip())
        return " ".join(p for p in parts if p)
    return None


@dataclass(frozen=True)
class Parent:
    name: str
    title: str
    claim: str
    covers: str | None
    partial: str | None
    closed: str


def _one_line(text: str) -> str:
    return safe(" ".join(text.split()))


def done_parent(name: str, sidecar: dict, body: str) -> Parent:
    claim = _field(body, "Value claim") or _field(body, "Goal") or NO_CLAIM
    return Parent(
        name,
        _one_line(str(sidecar.get("title", name))),
        _one_line(claim),
        _field(body, "Covers"),
        _field(body, "Partially covers"),
        str(sidecar.get("updated-at", ""))[:10],
    )


# --- the in-memory reconcile ---------------------------------------------------


def _tokens(parent: Parent) -> str:
    out = f", covers {parent.covers}" if parent.covers else ""
    return out + (f", partially covers {parent.partial}" if parent.partial else "")


def _ledger_line(parent: Parent) -> str:
    claim = parent.claim.rstrip(".") or NO_CLAIM
    return f"- **{parent.title}** — {claim}. (`task/{parent.name}`, closed {parent.closed}{_tokens(parent)})"


def reconcile(body: str, parents: list[Parent]) -> str:
    """`body` with a ledger line added for each done slice parent that has none, and each existing line that
    carries no coverage token extended with its parent's. Nothing is written to a record. A body whose ledger
    cannot be parsed is returned unchanged, for the gates to refuse."""
    try:
        existing = {e.task_id: e for e in candidate_set.parse_ledger_entries(body)}
        lines, masked = markdown_section.split_body(body)
        section = markdown_section.section_range(lines, masked, SLICES_HEADING, SLICES_DUPLICATE)
    except (covers_gate.DuplicateHeadingError, candidate_set.MalformedCoverageTokenError, ValueError):
        return body
    if section is not None:
        start, end = section
        text = "\n".join(lines[start + 1 : end])
        for parent in parents:
            entry = existing.get(parent.name)
            if entry is not None and not entry.covers and not entry.partial:
                pattern = re.compile(
                    r"(\(`task/" + re.escape(parent.name) + r"`,\s+closed\s+\d{4}-\d{2}-\d{2})\)"
                )
                text = pattern.sub(lambda m: m.group(1) + _tokens(parent) + ")", text, count=1)
        replaced = text.split("\n")
        lines[start + 1 : end] = replaced
        section = (start, start + 1 + len(replaced))
    new = [_ledger_line(p) for p in sorted(parents, key=lambda p: (p.closed, p.name)) if p.name not in existing]
    if new:
        if section is not None:
            start, end = section
            filled = [i for i in range(start + 1, end) if lines[i].strip()]
            if filled:
                lines[filled[-1] + 1 : filled[-1] + 1] = new
            else:
                lines[start + 1 : start + 1] = ["", *new]
        else:
            try:
                waiting = markdown_section.section_range(lines, masked, WAITING_HEADING, WAITING_DUPLICATE)
            except covers_gate.DuplicateHeadingError:
                return body
            if waiting is not None:
                lines[waiting[0] : waiting[0]] = [SLICES_HEADING, "", *new, ""]
            else:
                while lines and not lines[-1].strip():
                    lines.pop()
                lines += ["", SLICES_HEADING, "", *new, ""]
    return "\n".join(lines)


# --- the gates -----------------------------------------------------------------


def _run_gate(script: str, body: str, *args: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            [sys.executable, str(_SCRIPT_DIR / script), *args],
            input=body,
            capture_output=True,
            text=True,
            timeout=GATE_TIMEOUT_SECONDS,
            shell=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise Refusal(f"{script} could not run", "gate-unavailable", 2)


def _gate_refusal(script: str, done: subprocess.CompletedProcess) -> Refusal:
    match = _REASON_CODE_RE.search(done.stderr)
    code = match.group(1) if match else "gate-refused"
    return Refusal(f"{script} refused the reconciled ledger", code, 1 if done.returncode == 1 else 2)


def _parse_tokens(stdout: str) -> dict:
    raw = {}
    for line in stdout.splitlines():
        key, _, value = line.partition(": ")
        if key in _TOKEN_KEYS:
            raw[key] = value
    tokens = {}
    for key, value in raw.items():
        if key == "complete-eligible":
            tokens[key] = value == "yes"
        else:
            tokens[key] = [] if value == "none" else [v.strip() for v in value.split(",")]
    return tokens


def certify(runner, read: SpecRead, parents: list[Parent], body: str) -> tuple[str, dict | None]:
    """(basis, tokens) of the reconciled `body`: the ledger gate first, with every done parent's own coverage,
    then the candidate-set gate with the spec's criteria state. A spec that declares no `ACn` identifiers
    is the legacy carve-out: basis `legacy-prose-match`, no tokens."""
    with tempfile.TemporaryDirectory() as tmp:
        coverage = {}
        for parent in parents:
            fields = {"covers": parent.covers, "partially covers": parent.partial}
            coverage[parent.name] = {k: v for k, v in fields.items() if v}
        coverage_path = Path(tmp) / "parents.json"
        coverage_path.write_text(json.dumps(coverage), encoding="utf-8")
        done = _run_gate("ledger_gate.py", body, "--parent-coverage", str(coverage_path))
        if done.returncode != 0:
            raise _gate_refusal("ledger_gate.py", done)
        try:
            state = runner(["record", "criteria", "--vault", read.vault, f"spec/{read.name}"])
        except (OSError, subprocess.TimeoutExpired):
            raise Refusal("lore could not read the criteria state", "lore-failed", 2)
        if state.returncode != 0:
            # lore cannot state the criteria of a body the candidate-set gate would refuse (a duplicate
            # `## Acceptance Criteria` heading); the gate's own code names the repair, not lore's failure.
            blind = _run_gate("candidate_set.py", body)
            if blind.returncode != 0 and _REASON_CODE_RE.search(blind.stderr):
                raise _gate_refusal("candidate_set.py", blind)
            raise Refusal("lore could not read the criteria state", "lore-failed", 2)
        state_path = Path(tmp) / "state.json"
        state_path.write_text(state.stdout, encoding="utf-8")
        done = _run_gate("candidate_set.py", body, "--criteria-state", str(state_path))
    if done.returncode != 0:
        match = _REASON_CODE_RE.search(done.stderr)
        if done.returncode == 2 and match and match.group(1) == "zero-criterion-identifiers":
            return LEGACY_BASIS, None
        raise _gate_refusal("candidate_set.py", done)
    return GATE_BASIS, _parse_tokens(done.stdout)


# --- the open slice parents ----------------------------------------------------


def stuck_criteria(runner, spec: str, parent: str, vault: str) -> tuple[int, list[str] | None, str]:
    """(exit code, the criteria pending_check.py's `stuck` names, its stderr) for one open parent. The criteria
    are None when its stdout carries no `stuck:` line."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = pending_check.main(["stuck", f"--spec={spec}", f"--parent={parent}", f"--vault={vault}"], runner)
    text = out.getvalue()
    ids = text.strip().removeprefix("stuck: ").split(", ") if text.startswith("stuck: ") else None
    return rc, ids, err.getvalue()


def classify_open_parents(runner, read: SpecRead, run_id: str | None = None) -> dict:
    """{"all": names, "adopt": the name of a parent carrying this run's id (or None), "stuck": [(name,
    [criteria])], "blocking": [(name, title, reason-code)]}. A parent is stuck when pending_check.py
    certifies that only an unconfirmed manual check keeps it open; every other open parent blocks."""
    parents = slice_parents(runner, read.vault, read.name, OPEN_STATUS_QUERY, OPEN_STATUSES)
    out: dict = {"all": [p[0] for p in parents], "adopt": None, "stuck": [], "blocking": []}
    for name, sidecar, _ in parents:
        if run_id is not None and gather._labels(sidecar).get(RUN_LABEL) == run_id:
            out["adopt"] = out["adopt"] or name
            continue
        rc, ids, err = stuck_criteria(runner, read.name, name, read.vault)
        if rc == 0 and ids is not None:
            out["stuck"].append((name, ids))
            continue
        match = _REASON_CODE_RE.search(err)
        title = gather.sanitize_title(str(sidecar.get("title", "")))
        out["blocking"].append((name, title, match.group(1) if match and rc == 1 else "unread"))
    return out


# --- the inputs file -----------------------------------------------------------


def open_entries(body: str) -> list[followups.Entry]:
    try:
        return [e for e in followups.parse_followups(body) if e.status_kind == "open"]
    except (followups.FollowupsError, covers_gate.DuplicateHeadingError):
        raise Refusal("the spec's follow-ups section is not readable", "malformed-followups-section", 2)


def _security_urgent(e: followups.Entry) -> bool:
    """The entry's security-urgent reading; a reading that is missing or cannot be made is a refusal, never
    "not urgent", because the proposer trusts this flag to put an urgent finding first."""
    try:
        urgent = found_work._is_security_urgent(e)
    except Exception:
        urgent = None
    if not isinstance(urgent, bool):
        raise Refusal(
            f"the security-urgent reading of {e.id} is missing or unreadable", "security-reading-unreadable", 2
        )
    return urgent


def _local_detail(e: followups.Entry) -> str:
    """What this machine holds of a security entry's detail, or the words saying it holds none: the proposer reads
    the entry's location only otherwise, and the detail never leaves the machine that found the finding."""
    return found_work._entry_detail(e, os.environ) or found_work.NO_LOCAL_DETAIL


def _entry_reading(e: followups.Entry, parent: str | None) -> dict:
    verdict = e.governing_verdict
    marked = found_work._is_marked(e)
    return {
        "id": e.id,
        "title": found_work._clean(e.title),
        "what": found_work._clean(e.what),
        "where": [found_work._redact_where(w) for w in e.where],
        "found": found_work._clean(e.found),
        "verdict": verdict[0] if verdict else None,
        "awaits_operator": e.awaits_operator,
        "security": marked,
        "detail": _local_detail(e) if marked else None,
        "security_urgent": _security_urgent(e),
        "severity": e.severity,
        "category": e.category,
        "parent": f"task/{parent}" if parent else None,
    }


def _section_text(body: str, heading: str) -> str:
    lines, masked = markdown_section.split_body(body)
    try:
        located = markdown_section.section_range(lines, masked, heading, "duplicate-section-heading")
    except covers_gate.DuplicateHeadingError as err:
        raise Refusal(str(err), err.reason_code, 2)
    if located is None:
        return ""
    return "\n".join(lines[located[0] + 1 : located[1]]).strip("\n")


def _left(body: str, tokens: dict | None) -> dict:
    if tokens is None:
        return {}
    words = checklist_gather._criteria(body)
    wanted = [*tokens["candidates"], *(c for c in tokens["partial"] if c not in tokens["candidates"])]
    return {c: checklist_gather._clean(words[c]) for c in wanted if words.get(c)}


@dataclass(frozen=True)
class Gathered:
    read: SpecRead
    parents: list[Parent]
    reconciled: str
    basis: str
    tokens: dict | None
    open_parents: dict
    runner: object = field(compare=False, repr=False)

    @cached_property
    def check_parent(self) -> str | None:
        """Read only by the paths that hand it on (`build_inputs`, the prepare step's check gate), so a caller that
        never reads it never runs its dropped-slice-parent search."""
        return latest_ended_parent(self.runner, self.read, self.parents)


def latest_ended_parent(runner, read: SpecRead, done: list[Parent]) -> str | None:
    """The bare name of the spec's most recently updated done or dropped slice parent, or None when it has none: the
    parent a check move, and an entry move the proposer builds, is recorded under."""
    dropped = slice_parents(runner, read.vault, read.name, "status:dropped", ("dropped",))
    latest = [(p.closed, p.name) for p in done]
    latest += [(str(sidecar.get("updated-at", ""))[:10], name) for name, sidecar, _ in dropped]
    return max(latest)[1] if latest else None


def gather_state(runner, read: SpecRead, open_parents: dict | None = None, run_id: str | None = None) -> Gathered:
    """The reconciled, certified state of the spec: every read, no write."""
    open_parents = open_parents or classify_open_parents(runner, read, run_id)
    done = [done_parent(*p) for p in slice_parents(runner, read.vault, read.name, "status:done", ("done",))]
    reconciled = reconcile(read.body, done)
    basis, tokens = certify(runner, read, done, reconciled)
    return Gathered(read, done, reconciled, basis, tokens, open_parents, runner)


def build_inputs(state: Gathered) -> dict:
    questions = _section_text(state.read.body, OPEN_QUESTIONS_HEADING)
    return {
        "spec": state.read.name,
        "basis": state.basis,
        "tokens": state.tokens,
        "entries": [_entry_reading(e, state.check_parent) for e in open_entries(state.reconciled)],
        "open_questions": "\n".join(safe(line) for line in questions.split("\n")),
        "left": _left(state.reconciled, state.tokens),
        "close_stuck": [{"parent": n, "criteria": ids} for n, ids in state.open_parents["stuck"]],
        "snapshot": {
            "spec": state.read.name,
            "spec_revision": state.read.revision,
            "open_slice_parents": sorted(state.open_parents["all"]),
        },
    }


def write_json_atomically(path: str, doc: dict) -> None:
    target = Path(path)
    if target.is_symlink() or (target.exists() and not target.is_file()):
        raise Refusal("the output path must be a regular file or absent, not a symlink", "unsafe-output", 2)
    if not target.parent.is_dir():
        raise Refusal("the output file's directory does not exist", "unsafe-output", 2)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(doc, indent=2))
        os.chmod(tmp, 0o600)
        os.replace(tmp, target)
    except OSError:
        raise Refusal("the output file could not be written", "unsafe-output", 2)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


# --- commands ------------------------------------------------------------------


def criteria_command(args, runner) -> int:
    try:
        wanted = covers_gate.parse_covers(args.ids, "--ids")
    except ValueError:
        raise Refusal("--ids must be ACn identifiers separated by commas", "invalid-criteria", 2)
    read = read_spec(runner, args.spec, args.vault)
    try:
        words = checklist_gather._criteria(read.body)
    except covers_gate.DuplicateHeadingError as err:
        raise Refusal(str(err), err.reason_code, 2)
    missing = [c for c in wanted if words.get(c) is None]
    if missing:
        raise Refusal(f"the spec holds no criterion {', '.join(missing)}", "criterion-not-found", 1)
    for criterion in wanted:
        print(f"{criterion}: {checklist_gather._clean(words[criterion])}")
    return 0


def section_command(args, runner) -> int:
    name = args.name.strip().lstrip("#").strip()
    if not name or len(name) > 80 or "\n" in name or "\r" in name:
        raise Refusal("--name must be a one-line heading", "invalid-name", 2)
    read = read_spec(runner, args.spec, args.vault)
    lines, masked = markdown_section.split_body(read.body)
    try:
        located = markdown_section.section_range(lines, masked, f"## {name}", "duplicate-section-heading")
    except covers_gate.DuplicateHeadingError as err:
        raise Refusal(str(err), err.reason_code, 2)
    if located is None:
        raise Refusal("the spec has no such section", "section-not-found", 1)
    print("\n".join(safe(line) for line in lines[located[0] : located[1]]).rstrip("\n"))
    return 0


def slice_inputs_command(args, runner) -> int:
    read = read_spec(runner, args.spec, args.vault)
    write_json_atomically(args.out, build_inputs(gather_state(runner, read)))
    return 0


def _parse(argv: list[str]):
    ap = _Parser(prog=PROG, description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="command", required=True, parser_class=_Parser)
    for name, flag in (("criteria", "--ids"), ("section", "--name"), ("slice-inputs", "--out")):
        p = sub.add_parser(name)
        p.add_argument("--spec", required=True)
        p.add_argument("--vault")
        p.add_argument(flag, required=True)
    return ap.parse_args(argv)


def main(argv: list[str], runner=None) -> int:
    runner = runner or gather.lore_runner
    try:
        args = _parse(argv)
        command = {
            "criteria": criteria_command,
            "section": section_command,
            "slice-inputs": slice_inputs_command,
        }[args.command]
        return command(args, runner)
    except Refusal as r:
        return emit_refusal(PROG, r)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
