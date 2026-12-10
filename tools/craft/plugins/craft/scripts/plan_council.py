#!/usr/bin/env python3
"""Plan council: the plan step file's `collect` and `record` script steps, and the shape checks for the two files
the council's workers write.

    plan_council.py collect --dir DIR --findings BRANCH=FILE [--findings ...]
    plan_council.py record  --parent P --dir DIR --council FILE --findings BRANCH=FILE [...] --run RUNID --seq N

BRANCH is one of MEMBERS (builder, breaker, attacker, advocate): the four reviewer branches of one review step. Each
FILE is that branch's `findings.json`, found by the run's step adapter through the run's own log and never a path a
worker names. `DIR` is the run directory. The outcome is the first stdout line, `outcome: <name>`, and the exit code
is 0 for every outcome. Exit 2 (stderr `plan_council.py: reason-code: ...`) is a script that could not run or a
write that failed; a re-run of `record` resumes.

The two worker files. `check_file(path)` judges either by its name (the step file's `file_checks` names this module
for both) and returns None when it holds, or (reason-code, reason).

    findings.json   {"findings": [{id `F<n>`, severity (Critical | Important | Minor), issue, what_fails,
                    suggested}], "confidence": str}. `id` is unique in the file; `what_fails` is required on a
                    Critical; a blank `what_fails` or `suggested` reads as absent; every other string is one
                    line of at most MAX_TEXT characters with no control character or credential-like text. A
                    finding is named `<branch>/<id>` (a ref) wherever it is cited.
    council.json    {"critical": [ITEM], "important": [ITEM], "minor": [ITEM], "corrections": [CORRECTION]}. An ITEM
                    is {title, from: [ref, ...]} and, in `important` and `minor` only, may carry
                    `downgraded_from_critical`: the reason a reviewer's Critical was lowered. A CORRECTION is
                    {record: `kind/name`, wrong, fix}: a different record the review found wrong, listed apart.
    Reason-codes: file-not-readable, bad-keys, bad-type, bad-id, bad-severity, critical-without-failure, bad-ref,
    unsafe-text.

collect   writes `synthesis-inputs.json` into DIR for the synthesizer: every finding of the four files
          (`{ref, lens, severity, issue, what_fails, suggested}`, in branch order), each branch's confidence line, the
          calibration block of DIR's `council-inputs.json`, its `scope` and, in revision scope, its `prior` (the
          earlier council passes' Criticals and Important and Minor titles, for the synthesizer to lower a restated
          prior Critical). An inputs file with no `scope` (a run begun before the scope existed) is read as `full`.
          Outcomes: collected, refused (a missing or malformed findings file, a missing inputs file).

record    appends one pass to the parent's `## Council Review` section and clears the `craft/plan-council-pending`
          label when it is set. Outcomes:
            recorded  `parent: task/<name>`, `pass: <time>`, `critical: C<n>, ...` (the ids first given in this
                      pass), `carried: C<n>, ...` (earlier Criticals carried into it), one
                      `correction: <record> | <wrong> | <fix>` line per correction (corrections are not written into
                      the section), and `resumed: ...` when the pass had already landed and only the label was left.
            stale     the parent changed after it was read; nothing was written.
            refused   `reason-code:` and `remedy:`, nothing written: critical-dropped (with one `finding: <ref>` line
                      per reviewer Critical that neither stands in `critical` nor sits in `important` or `minor`
                      with a `downgraded_from_critical` reason), restatement-unmatched (a `downgraded_from_critical`
                      reason that opens `restates C<n>` where C<n> is not in the revision pass's `prior` Criticals
                      with a disposition other than `fix requested`; in full scope none is), unknown-finding
                      (a ref no reviewer wrote), no-plan,
                      findings-missing, inputs-missing, duplicate-council-review-heading, the shape check's own
                      codes, not-a-slice-parent, parent-not-found.

The section. `## Council Review` is one section; each pass is a block that opens with its `*Reviewed at:*` line:

    *Reviewed at:* <UTC time>
    *Members dispatched:* builder, breaker, attacker, advocate
    *Maturity:* <level> (basis: <basis>)[; stand-down: ...][; waiver-not-recognised: ...]
    *Run:* <run id> step <seq>
    *Carried forward:* C<n>, ...                    (only when an earlier Critical had no disposition)

    *Critical:*                                     (`*Critical:* none` when there is none)
    - C<n>. <title> (raised by: <lens>[, <lens>]) [— *Disposition:* `<disposition>`]
    *Important:*
    - <title> (raised by: <lens>[, <lens>]) [(downgraded from Critical: <reason>)]
    *Minor:*
    - <title> (raised by: <lens>[, <lens>]) [(downgraded from Critical: <reason>)]

A lens is Builder, Reliability, Security or Advocate, derived here from the ref's branch and never taken from the
synthesizer. The section goes straight after `## Plan`, or at the end of the body when there is none, and is
appended to, never rewritten. A Critical line has no disposition suffix until the operator's reply writes one: the
suffix is ` — *Disposition:* ` and the disposition in backticks (`resolved`, `bounced-back-to-spec`,
`accepted-as-risk: <reason>` or `disputed: <reason>`).

Critical ids. A Critical takes `C<n>` when it first appears and keeps it for the plan's life: a pass carries every
earlier Critical whose latest line has no disposition into its own Critical list under the same id, ahead of the new
ones, and a new Critical takes the next number above every id the section holds. A carried line is a copy; the
earlier pass's line stays as it was. A Critical's current state is its latest line.

Readers (the stop and the disposition writer read the section through these, never by re-parsing it):

    read_passes(body)     [{reviewed_at, critical: [{id, title, raised_by: [lens], disposition | None}],
                          important: [{title, raised_by, downgrade_reason | None}], minor: [...]}], oldest first.
    read_criticals(body)  one {id, title, raised_by, disposition | None, pass: index} per Critical id, from its latest
                          line, in id order.

A title is cut to one line of at most MAX_TITLE characters with backticks turned into apostrophes and asterisks
dropped, so no title can read as a disposition. Everything written is credential-scrubbed.

Replay. The `*Run:*` line names the run and the synthesis step that produced the pass. A `record` that finds that line
already in the section writes no second pass and only clears the label.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import covers_gate  # noqa: E402
import followup_gather as gather  # noqa: E402
import markdown_section  # noqa: E402
import plan_prepare  # noqa: E402
import plan_write  # noqa: E402
import spec_parts as sp  # noqa: E402
import spec_write as sw  # noqa: E402
from gate_plumbing import Refusal, emit_refusal, safe_keeping_paths  # noqa: E402

PROG = "plan_council.py"
SECTION = "## Council Review"
PLAN_HEADING = "## Plan"
INPUTS_FILE = "council-inputs.json"
SYNTHESIS_INPUTS_FILE = "synthesis-inputs.json"
PENDING_LABEL = plan_prepare.PENDING_LABEL
MEMBERS = ("builder", "breaker", "attacker", "advocate")
LENSES = {"builder": "Builder", "breaker": "Reliability", "attacker": "Security", "advocate": "Advocate"}
SEVERITIES = ("Critical", "Important", "Minor")
MAX_TEXT = 1000
MAX_TITLE = 200
MAX_REASON = 300
MAX_FILE_BYTES = 256 * 1024
_FINDING_ID = re.compile(r"F[1-9][0-9]*")
_REF = re.compile(r"(builder|breaker|attacker|advocate)/(F[1-9][0-9]*)")
_RECORD = re.compile(r"[a-z]+/[A-Za-z0-9][A-Za-z0-9._/-]*")
_REVIEWED = re.compile(r"^\*Reviewed at:\*[ \t]*(.*?)[ \t]*$")
_BLOCK = re.compile(r"^\*(Critical|Important|Minor):\*(?:[ \t]+none)?[ \t]*$")
_CRITICAL = re.compile(r"^- (C[1-9][0-9]*)\. (.+) \(raised by: ([^()]*)\)(?: — \*Disposition:\* `(.*)`)?[ \t]*$")
_OTHER = re.compile(r"^- (.+) \(raised by: ([^()]*)\)(?: \(downgraded from Critical: (.*)\))?[ \t]*$")
_CRITICAL_ID = re.compile(r"C([1-9][0-9]*)")
_RESTATES = re.compile(r"restates (C[1-9][0-9]*)")
FIX_REQUESTED = "fix requested"
_FINDING_KEYS = {"id", "severity", "issue", "what_fails", "suggested"}
_REMEDIES = {
    "critical-dropped": "a reviewer's Critical must stand in `critical` or be lowered with a reason; synthesize again",
    "unknown-finding": "cite only findings the four reviewers wrote; synthesize again",
    "restatement-unmatched": "lower a Critical as a restatement only of an earlier Critical the operator accepted or "
                             "disputed, in a revision pass; synthesize again",
    "no-plan": "the parent holds no plan section to review",
    "findings-missing": "the review step left no findings file for one of the four reviewers; run the review again",
    "inputs-missing": "the run holds no council-inputs.json; run the council step again",
}
_DEFAULT_REMEDY = "correct what the code names, then run the step again"


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refusal(message, "invalid-arguments", 2)


class _Bad(Exception):
    def __init__(self, code: str, reason: str):
        super().__init__(reason)
        self.code = code


class _Stale(Exception):
    pass


# --- the shape of the two worker files ----------------------------------------------------------------------------


def _text(value, where: str, limit: int = MAX_TEXT) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Bad("bad-type", f"{where} must be a non-empty string")
    if len(value) > limit:
        raise _Bad("bad-type", f"{where} is over {limit} characters")
    if any(ord(c) < 32 or ord(c) == 127 for c in value) or safe_keeping_paths(value) != value:
        raise _Bad("unsafe-text", f"{where} must be one line with no control character or credential-like text")
    return value


def _list(value, where: str) -> list:
    if not isinstance(value, list):
        raise _Bad("bad-type", f"{where} must be a list")
    return value


def _load(path: Path) -> dict:
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
            raise ValueError
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise _Bad("file-not-readable", f"{path.name} is missing, too large or not JSON") from None
    if not isinstance(doc, dict):
        raise _Bad("file-not-readable", f"{path.name} is not one JSON object")
    return doc


def _judge_findings(doc: dict) -> list[dict]:
    if set(doc) != {"findings", "confidence"}:
        raise _Bad("bad-keys", "findings.json must have exactly the keys findings and confidence")
    _text(doc["confidence"], "confidence")
    seen: set[str] = set()
    out = []
    for raw in _list(doc["findings"], "findings"):
        if not isinstance(raw, dict) or not {"id", "severity", "issue"} <= set(raw) <= _FINDING_KEYS:
            raise _Bad("bad-keys", "a finding needs id, severity and issue, and may add what_fails and suggested")
        ident = raw["id"]
        if not (isinstance(ident, str) and _FINDING_ID.fullmatch(ident)) or ident in seen:
            raise _Bad("bad-id", "finding ids must be distinct F<n> values")
        seen.add(ident)
        if raw["severity"] not in SEVERITIES:
            raise _Bad("bad-severity", f"a finding's severity is one of {', '.join(SEVERITIES)}")
        if raw["severity"] == "Critical" and not str(raw.get("what_fails", "")).strip():
            raise _Bad("critical-without-failure", "a Critical names what concretely fails")
        _text(raw["issue"], "issue")
        optional = {}
        for key in ("what_fails", "suggested"):
            value = raw.get(key, "")
            # A blank optional field says the same as leaving it out; a value of another type is still refused.
            if isinstance(value, str) and not value.strip():
                value = ""
            else:
                _text(value, key)
            optional[key] = value
        out.append({"id": ident, "severity": raw["severity"], "issue": raw["issue"], **optional})
    return out


def _judge_items(items, where: str, may_downgrade: bool) -> list[dict]:
    keys = {"title", "from"} | ({"downgraded_from_critical"} if may_downgrade else set())
    out = []
    for raw in _list(items, where):
        if not isinstance(raw, dict) or not {"title", "from"} <= set(raw) <= keys:
            raise _Bad("bad-keys", f"a {where} item has the keys {', '.join(sorted(keys))}")
        _text(raw["title"], "title", MAX_TITLE)
        refs = _list(raw["from"], "from")
        if not refs:
            raise _Bad("bad-type", "from must name at least one finding")
        for ref in refs:
            if not (isinstance(ref, str) and _REF.fullmatch(ref)):
                raise _Bad("bad-ref", "a finding is cited as <branch>/F<n> with a branch of the four reviewers")
        if "downgraded_from_critical" in raw:
            _text(raw["downgraded_from_critical"], "downgraded_from_critical", MAX_REASON)
        out.append(raw)
    return out


def _judge_council(doc: dict) -> dict:
    if set(doc) != {"critical", "important", "minor", "corrections"}:
        raise _Bad("bad-keys", "council.json must have exactly the keys critical, important, minor and corrections")
    out = {"critical": _judge_items(doc["critical"], "critical", False),
           "important": _judge_items(doc["important"], "important", True),
           "minor": _judge_items(doc["minor"], "minor", True), "corrections": []}
    for raw in _list(doc["corrections"], "corrections"):
        if not isinstance(raw, dict) or set(raw) != {"record", "wrong", "fix"}:
            raise _Bad("bad-keys", "a correction has exactly the keys record, wrong and fix")
        if not (isinstance(raw["record"], str) and _RECORD.fullmatch(raw["record"])):
            raise _Bad("bad-type", "a correction's record is named kind/name")
        _text(raw["wrong"], "wrong")
        _text(raw["fix"], "fix")
        out["corrections"].append(raw)
    return out


def check_file(path: Path) -> tuple[str, str] | None:
    """None when the findings.json or council.json at `path` holds, or (reason-code, reason)."""
    path = Path(path)
    try:
        doc = _load(path)
        if path.name == "findings.json":
            _judge_findings(doc)
        elif path.name == "council.json":
            _judge_council(doc)
        else:
            raise _Bad("file-not-readable", f"{path.name[:40]!r} is not a file this check judges")
    except _Bad as bad:
        return bad.code, str(bad)
    return None


# --- reading the section ----------------------------------------------------------------------------------------


def read_passes(body: str) -> list[dict]:
    passes: list[dict] = []
    current, block = None, None
    for line in sp._section_text(body, SECTION).split("\n"):
        reviewed = _REVIEWED.match(line)
        if reviewed:
            current = {"reviewed_at": reviewed.group(1), "critical": [], "important": [], "minor": []}
            passes.append(current)
            block = None
            continue
        if current is None:
            continue
        heading = _BLOCK.match(line)
        if heading:
            block = heading.group(1).lower()
            continue
        if block == "critical" and (m := _CRITICAL.match(line)):
            current["critical"].append({"id": m.group(1), "title": m.group(2), "raised_by": _labels(m.group(3)),
                                        "disposition": m.group(4)})
        elif block in ("important", "minor") and (m := _OTHER.match(line)):
            current[block].append(
                {"title": m.group(1), "raised_by": _labels(m.group(2)), "downgrade_reason": m.group(3)}
            )
    return passes


def _labels(text: str) -> list[str]:
    return [part.strip() for part in text.split(",") if part.strip()]


def read_criticals(body: str) -> list[dict]:
    latest: dict[str, dict] = {}
    for index, one in enumerate(read_passes(body)):
        for critical in one["critical"]:
            latest[critical["id"]] = {**critical, "pass": index}
    return sorted(latest.values(), key=lambda c: int(c["id"][1:]))


# --- the pass ---------------------------------------------------------------------------------------------------


def _one_line(text: str, limit: int) -> str:
    return safe_keeping_paths(" ".join(text.split()).replace("`", "'").replace("*", ""))[:limit].rstrip()


def _raised_by(refs: list[str]) -> str:
    branches = {_REF.fullmatch(ref).group(1) for ref in refs}
    return ", ".join(LENSES[b] for b in MEMBERS if b in branches)


def _maturity_line(inputs: dict) -> str:
    maturity = inputs["maturity"]
    notes = [ln.strip() for ln in str(maturity["block"]).splitlines()
             if ln.startswith(("stand-down:", "waiver-not-recognised:"))]
    return "; ".join([f"{maturity['level']} (basis: {maturity['basis']})", *(_one_line(n, 400) for n in notes)])


def _pass_lines(ctx: dict) -> list[str]:
    lines = [f"*Reviewed at:* {ctx['time']}", f"*Members dispatched:* {', '.join(MEMBERS)}",
             f"*Maturity:* {ctx['maturity']}", f"*Run:* {ctx['run']} step {ctx['seq']}"]
    if ctx["carried"]:
        lines.append(f"*Carried forward:* {', '.join(c['id'] for c in ctx['carried'])}")
    criticals = [*ctx["carried"], *ctx["new"]]
    for name, rows in (("Critical", criticals), ("Important", ctx["important"]), ("Minor", ctx["minor"])):
        lines.append("")
        if not rows:
            lines.append(f"*{name}:* none")
            continue
        lines.append(f"*{name}:*")
        lines += [row["line"] for row in rows]
    return lines


def _row(item: dict, ident: str | None = None) -> dict:
    title = _one_line(item["title"], MAX_TITLE)
    raised = _raised_by(item["from"])
    if ident:
        return {"id": ident, "line": f"- {ident}. {title} (raised by: {raised})"}
    line = f"- {title} (raised by: {raised})"
    if item.get("downgraded_from_critical"):
        line += f" (downgraded from Critical: {_one_line(item['downgraded_from_critical'], MAX_REASON)})"
    return {"line": line}


def _insert(body: str, pass_lines: list[str]) -> str:
    lines, masked = markdown_section.split_body(body)
    try:
        located = markdown_section.section_range(lines, masked, SECTION, "duplicate-council-review-heading")
        plan = markdown_section.section_range(lines, masked, PLAN_HEADING, "duplicate-plan-heading")
    except covers_gate.DuplicateHeadingError as err:
        raise Refusal(str(err), err.reason_code, 1)
    if located is not None:
        start, end = located
        last = max(i for i in range(start, end) if lines[i].strip())
        lines[last + 1:last + 1] = ["", *pass_lines]
        return "\n".join(lines)
    at = plan[1] if plan is not None else len(lines)
    while at > 0 and not lines[at - 1].strip():
        at -= 1
    lines[at:at] = ["", SECTION, "", *pass_lines, ""] if at < len(lines) else ["", SECTION, "", *pass_lines]
    return "\n".join(lines)


def _read_findings(files: dict[str, Path]) -> tuple[dict[str, list[dict]], dict[str, str]]:
    if set(files) != set(MEMBERS):
        raise Refusal("the four reviewers' findings files are all needed", "findings-missing", 1)
    found: dict[str, list[dict]] = {}
    confidence: dict[str, str] = {}
    for branch in MEMBERS:
        try:
            doc = _load(files[branch])
            found[branch] = _judge_findings(doc)
            confidence[branch] = doc["confidence"]
        except _Bad as bad:
            raise Refusal(str(bad), bad.code, 1) from None
    return found, confidence


def _read_inputs(run_dir: Path) -> dict:
    try:
        doc = json.loads((run_dir / INPUTS_FILE).read_text(encoding="utf-8"))
        doc["maturity"]["level"], doc["maturity"]["basis"], doc["maturity"]["block"]
        doc.setdefault("scope", "full")
    except (OSError, ValueError, KeyError, TypeError):
        raise Refusal("the run directory holds no readable council-inputs.json", "inputs-missing", 1) from None
    return doc


def _collect(args, files: dict[str, Path]) -> list[str]:
    run_dir = Path(args.dir)
    found, confidence = _read_findings(files)
    inputs = _read_inputs(run_dir)
    rows = [{"ref": f"{branch}/{f['id']}", "lens": LENSES[branch], "severity": f["severity"], "issue": f["issue"],
             "what_fails": f["what_fails"], "suggested": f["suggested"]}
            for branch in MEMBERS for f in found[branch]]
    path = run_dir / SYNTHESIS_INPUTS_FILE
    doc = {"findings": rows, "confidence": confidence, "maturity": inputs["maturity"], "scope": inputs["scope"]}
    if inputs["scope"] == "revision":
        doc["prior"] = inputs["prior"]
    sp.write_json_atomically(str(path), doc)
    return [f"inputs: {path}"]


def _check_accounting(council: dict, found: dict[str, list[dict]]) -> None:
    refs = [f"{branch}/{f['id']}" for branch in MEMBERS for f in found[branch]]
    cited = [ref for key in ("critical", "important", "minor") for it in council[key] for ref in it["from"]]
    unknown = [ref for ref in cited if ref not in refs]
    if unknown:
        raise _Dropped("unknown-finding", unknown[:1])
    kept = {ref for it in council["critical"] for ref in it["from"]}
    kept |= {ref for key in ("important", "minor") for it in council[key] if it.get("downgraded_from_critical")
             for ref in it["from"]}
    dropped = [f"{branch}/{f['id']}" for branch in MEMBERS for f in found[branch]
               if f["severity"] == "Critical" and f"{branch}/{f['id']}" not in kept]
    if dropped:
        raise _Dropped("critical-dropped", dropped)


def _check_restatements(council: dict, inputs: dict) -> None:
    """A reason that opens `restates C<n>` claims the lowered Critical repeats earlier Critical C<n>, which only a
    revision pass can hold: C<n> must be in the inputs' `prior` (only a revision pass carries one) with a disposition
    that is not `fix requested`."""
    held = {c["id"]: c["disposition"] for c in inputs.get("prior", {}).get("critical", [])}
    for key in ("important", "minor"):
        for it in council[key]:
            claim = _RESTATES.match(it.get("downgraded_from_critical", "").lstrip())
            if claim is None:
                continue
            disposition = held.get(claim.group(1))
            if disposition is None or disposition.startswith(FIX_REQUESTED):
                raise Refusal(f"{claim.group(1)} is not an earlier Critical the operator accepted or disputed",
                              "restatement-unmatched", 1)


class _Dropped(Exception):
    def __init__(self, code: str, refs: list[str]):
        super().__init__(code)
        self.code, self.refs = code, refs


def _record(args, files: dict[str, Path], runner, now) -> tuple[str, list[str]]:
    name = args.parent.removeprefix("task/")
    sw.check_names(name)
    try:
        council = _judge_council(_load(Path(args.council)))
    except _Bad as bad:
        raise Refusal(str(bad), bad.code, 1) from None
    found, _ = _read_findings(files)
    _check_accounting(council, found)
    inputs = _read_inputs(Path(args.dir))
    _check_restatements(council, inputs)
    read = plan_write._read_parent(runner, name)
    if plan_prepare.PARENT_LABEL not in gather._labels(read.sidecar):
        raise Refusal("the task is not a slice parent", "not-a-slice-parent", 1)
    if not sp._section_text(read.body, PLAN_HEADING):
        raise Refusal("the parent holds no plan section", "no-plan", 1)
    parent_id = f"task/{name}"
    key = f"*Run:* {args.run} step {args.seq}"
    lines = ["parent: " + parent_id]
    if key in sp._section_text(read.body, SECTION).split("\n"):
        lines.append("resumed: this pass had already landed; only the pending mark was left")
    else:
        lines += _write_pass(args, runner, now, read, council, inputs)
    if PENDING_LABEL in gather._labels(plan_write._read_in(runner, read.vault, name).sidecar):
        plan_write.write_label(runner, read.vault, parent_id, PENDING_LABEL, None)
    lines += [f"correction: {c['record']} | {_pipe(c['wrong'])} | {_pipe(c['fix'])}" for c in council["corrections"]]
    return "recorded", lines


def _pipe(text: str) -> str:
    return " ".join(text.split()).replace("|", "/")


def _write_pass(args, runner, now, read, council: dict, inputs: dict) -> list[str]:
    earlier = read_criticals(read.body)
    carried = [{"id": c["id"], "line": f"- {c['id']}. {c['title']} (raised by: {', '.join(c['raised_by'])})"}
               for c in earlier if c["disposition"] is None]
    top = max((int(_CRITICAL_ID.fullmatch(c["id"]).group(1)) for p in read_passes(read.body) for c in p["critical"]),
              default=0)
    new = [_row(it, f"C{top + i}") for i, it in enumerate(council["critical"], start=1)]
    time = (now() if now else datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    ctx = {"time": time, "maturity": _maturity_line(inputs), "run": args.run, "seq": args.seq, "carried": carried,
           "new": new, "important": [_row(it) for it in council["important"]],
           "minor": [_row(it) for it in council["minor"]]}
    new_body = _insert(read.body, _pass_lines(ctx))
    parent_id = f"task/{read.sidecar.get('name', args.parent.removeprefix('task/'))}"
    argv = sw.update_argv(parent_id, read.vault, read.revision)
    done = sw.write_record(runner, argv, new_body)
    if done is None or done.returncode != 0:
        sw.refuse_if_base_rejected(done)
        key = f"*Run:* {args.run} step {args.seq}"
        landed = plan_write._read_in(runner, read.vault, parent_id.removeprefix("task/")).body
        if key in sp._section_text(landed, SECTION).split("\n"):
            pass
        elif sw.revision_changed(runner, read.vault, parent_id, read.revision, "parent-not-found"):
            raise _Stale
        else:
            raise Refusal(f"lore could not write {parent_id}", "parent-write-failed", 2)
    out = [f"pass: {time}"]
    if new:
        out.append("critical: " + ", ".join(r["id"] for r in new))
    if carried:
        out.append("carried: " + ", ".join(c["id"] for c in carried))
    return out


# --- the command line ---------------------------------------------------------------------------------------------


def _findings_arg(value: str) -> tuple[str, Path]:
    branch, _, path = value.partition("=")
    if branch not in MEMBERS or not path:
        raise Refusal("--findings is BRANCH=FILE with a branch of the four reviewers", "invalid-arguments", 2)
    return branch, Path(path)


def _parse(argv: list[str]):
    ap = _Parser(prog=PROG, description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="command", required=True, parser_class=_Parser)
    for name in ("collect", "record"):
        one = sub.add_parser(name)
        one.add_argument("--dir", required=True)
        one.add_argument("--findings", action="append", default=[])
        if name == "record":
            one.add_argument("--parent", required=True)
            one.add_argument("--council", required=True)
            one.add_argument("--run", required=True)
            one.add_argument("--seq", required=True, type=int)
    return ap.parse_args(argv)


def _refused(r: Refusal, extra: list[str] = ()) -> tuple[str, list[str]]:
    return "refused", [
        f"reason-code: {r.reason_code}",
        *extra,
        f"remedy: {_REMEDIES.get(r.reason_code, _DEFAULT_REMEDY)}",
    ]


def main(argv: list[str], runner=None, now=None) -> int:
    runner = runner or gather.lore_runner
    try:
        args = _parse(argv)
        if not Path(args.dir).is_dir():
            raise Refusal("--dir must be an existing directory", "invalid-arguments", 2)
        files = dict(_findings_arg(v) for v in args.findings)
        try:
            if args.command == "collect":
                outcome, lines = "collected", _collect(args, files)
            else:
                outcome, lines = _record(args, files, runner, now)
        except _Dropped as dropped:
            outcome, lines = _refused(Refusal("", dropped.code, 1), [f"finding: {r}" for r in dropped.refs])
        except _Stale:
            outcome, lines = "stale", ["changed: the parent changed after it was read", "remedy: run this step again"]
        except Refusal as r:
            if r.exit_code == 2:
                raise
            outcome, lines = _refused(r)
    except Refusal as r:
        return emit_refusal(PROG, r)
    except plan_prepare._Outcome as done:
        outcome, lines = done.name, list(done.lines)
    except Exception:
        print(f"{PROG}: reason-code: internal-error", file=sys.stderr)
        return 2
    print(f"outcome: {outcome}")
    for line in lines:
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
