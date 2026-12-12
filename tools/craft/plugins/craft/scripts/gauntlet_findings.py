#!/usr/bin/env python3
"""Gauntlet findings: the file check each reviewer's report must pass, and the collect step's judge inputs.

The gauntlet step file runs eight reviewers, one single worker step each (REVIEWERS, in the order the file chains
them). Each leaves one file, `findings.json`; the step file's `file_checks` names this module, whose `check_file(path)`
returns None when the file holds or (reason-code, reason) when it does not, which makes the run engine retry the worker.

    findings.json   {"reviewer": R, "findings": [FINDING, ...], "confidence": str}
                    R is one of REVIEWERS. A FINDING is {id `F<n>`, source, severity (Critical | Important |
                    Minor), text} and may add `security` (a boolean). `source` names the reviewer that found it and
                    must be R; `id` is unique in the file. A finding marked `security: true` must come from the
                    attacker lens, the one lens that owns security findings. Every text is one line of at most
                    MAX_TEXT characters with no control character and no credential-like text. A reviewer that found
                    nothing writes an empty list. Codes: file-not-readable, bad-keys, bad-reviewer, no-source,
                    source-mismatch, no-text, bad-id, bad-severity, bad-type, unsafe-text, security-not-attacker.

`collect(run_dir, accepted)` is the collect step's work. `accepted` maps a reviewer to the folder of its latest
accepted attempt (the adapter finds them through the run's log); a reviewer with no entry, or whose file no longer
holds, is failed. It reads the run directory's `gauntlet-inputs.json` and writes `judge-inputs.json` (JUDGE_KEYS):

    spec, title, body    the spec's name, title and body, as the prepare step wrote them
    notes                the prepare step's notes
    gate_lines           the ready gate's lines, then the decisions check's lines
    maturity             {level, basis, block}
    reports              one {reviewer, confidence, findings} per reviewer that reported, in REVIEWERS order
    failed               the reviewers that did not, in REVIEWERS order
    held                 the design changes held from earlier rounds (`design-changes.json`), each {number, heading,
                         kind, does, edits}, in number order; none in a first round. The judge names one as `same_as`
                         when a change it finds is the same as a held one, so a change keeps its number.

It reads only the inputs file and the reviewers' files, so no operator text can reach it. It returns (outcome,
fields): `collected` (fields `reported`, `failed`, `inputs`), or `refused` (`reason-code`, `remedy`) when no reviewer
reported or the inputs file is missing; nothing is written on a refusal.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import gauntlet_prepare  # noqa: E402
import spec_parts as sp  # noqa: E402
from gate_plumbing import safe_keeping_paths  # noqa: E402

REVIEWERS = ("facts", "premise", "builder", "breaker", "attacker", "advocate", "consistency", "divergence")
SECURITY_LENS = "attacker"
FINDINGS_FILE = "findings.json"
JUDGE_INPUTS_FILE = "judge-inputs.json"
JUDGE_KEYS = ("spec", "title", "body", "notes", "gate_lines", "maturity", "reports", "failed", "held")
SEVERITIES = ("Critical", "Important", "Minor")
MAX_TEXT = 1000
MAX_FILE_BYTES = 256 * 1024
_FINDING_ID = re.compile(r"F[1-9][0-9]*")
_TOP_KEYS = {"reviewer", "findings", "confidence"}
_FINDING_KEYS = {"id", "source", "severity", "text", "security"}
_REQUIRED = {"id", "severity"}
REMEDIES = {
    "file-not-readable": "write findings.json as one JSON object in the attempt folder",
    "bad-keys": "use exactly the keys reviewer, findings and confidence, and in a finding id, source, severity, text "
                "and optionally security",
    "bad-reviewer": "name your own reviewer step in `reviewer`",
    "no-source": "give every finding a `source` naming your reviewer",
    "source-mismatch": "a finding's `source` is the file's `reviewer`",
    "no-text": "give every finding its text, one plain line",
    "bad-id": "number findings F1, F2, ... with no repeat",
    "bad-severity": "a severity is Critical, Important or Minor",
    "bad-type": "correct the value the reason names",
    "unsafe-text": "write each text as one plain line with no credential-like text",
    "security-not-attacker": "only the attacker lens marks a finding as a security finding; report others as "
                             "ordinary findings",
    "no-reviewer-reported": "every reviewer failed; run the review again",
    "inputs-missing": "the run holds no readable gauntlet-inputs.json; run the review again",
}


class _Bad(Exception):
    def __init__(self, code: str, reason: str):
        super().__init__(reason)
        self.code = code


def _text(value, where: str, limit: int = MAX_TEXT, code: str = "bad-type") -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Bad(code, f"{where} must be a non-empty string")
    if len(value) > limit:
        raise _Bad("bad-type", f"{where} is over {limit} characters")
    if any(ord(c) < 32 or ord(c) == 127 for c in value) or safe_keeping_paths(value) != value:
        raise _Bad("unsafe-text", f"{where} must be one line with no control character or credential-like text")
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


def _judge(doc: dict) -> None:
    if set(doc) != _TOP_KEYS:
        raise _Bad("bad-keys", "findings.json must have exactly the keys reviewer, findings and confidence")
    reviewer = doc["reviewer"]
    if reviewer not in REVIEWERS:
        raise _Bad("bad-reviewer", f"reviewer must be one of {', '.join(REVIEWERS)}")
    _text(doc["confidence"], "confidence")
    if not isinstance(doc["findings"], list):
        raise _Bad("bad-type", "findings must be a list")
    seen: set[str] = set()
    for raw in doc["findings"]:
        if not isinstance(raw, dict) or not set(raw) <= _FINDING_KEYS or not _REQUIRED <= set(raw):
            raise _Bad("bad-keys", "a finding has the keys id, source, severity, text and optionally security")
        if "source" not in raw or not isinstance(raw["source"], str) or not raw["source"].strip():
            raise _Bad("no-source", "a finding names the reviewer that found it in `source`")
        if raw["source"] != reviewer:
            raise _Bad("source-mismatch", "a finding's source must be the file's reviewer")
        if "text" not in raw or not isinstance(raw["text"], str) or not raw["text"].strip():
            raise _Bad("no-text", "a finding needs its text")
        ident = raw["id"]
        if not (isinstance(ident, str) and _FINDING_ID.fullmatch(ident)) or ident in seen:
            raise _Bad("bad-id", "finding ids must be distinct F<n> values")
        seen.add(ident)
        if raw["severity"] not in SEVERITIES:
            raise _Bad("bad-severity", f"a finding's severity is one of {', '.join(SEVERITIES)}")
        _text(raw["text"], "text")
        if "security" in raw:
            if not isinstance(raw["security"], bool):
                raise _Bad("bad-type", "security must be true or false")
            if raw["security"] and raw["source"] != SECURITY_LENS:
                raise _Bad("security-not-attacker", "a security finding must come from the attacker lens")


def check_file(path: Path) -> tuple[str, str] | None:
    """None when the findings.json at `path` holds, or (reason-code, reason)."""
    try:
        _judge(_load(Path(path)))
    except _Bad as bad:
        return bad.code, str(bad)
    return None


def _report(folder: Path) -> dict | None:
    try:
        doc = _load(folder / FINDINGS_FILE)
        _judge(doc)
    except _Bad:
        return None
    return {"reviewer": doc["reviewer"], "confidence": doc["confidence"], "findings": doc["findings"]}


def _refused(code: str) -> tuple[str, dict]:
    return "refused", {"reason-code": [code], "remedy": [REMEDIES[code]]}


def _held(run_dir: Path) -> list[dict]:
    try:
        doc = json.loads((run_dir / "design-changes.json").read_text(encoding="utf-8"))
        return [{"number": int(c["number"]), "heading": c["heading"], "kind": c["kind"], "does": c["does"],
                 "edits": c["edits"]} for c in sorted(doc["design_changes"], key=lambda c: int(c["number"]))]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def collect(run_dir: Path, accepted: dict[str, Path]) -> tuple[str, dict[str, list[str]]]:
    run_dir = Path(run_dir)
    try:
        inputs = json.loads((run_dir / gauntlet_prepare.INPUTS_FILE).read_text(encoding="utf-8"))
        doc_keys = {k: inputs[k] for k in ("spec", "title", "body", "notes", "maturity")}
        gate_lines = [*inputs["ready_lines"], *inputs["decision_lines"]]
    except (OSError, ValueError, KeyError, TypeError):
        return _refused("inputs-missing")
    reports: list[dict] = []
    failed: list[str] = []
    for name in REVIEWERS:
        report = _report(accepted[name]) if name in accepted else None
        if report is None or report["reviewer"] != name:
            failed.append(name)
        else:
            reports.append(report)
    if not reports:
        return _refused("no-reviewer-reported")
    path = run_dir / JUDGE_INPUTS_FILE
    sp.write_json_atomically(str(path), {**doc_keys, "gate_lines": gate_lines, "reports": reports, "failed": failed,
                                         "held": _held(run_dir)})
    return "collected", {"reported": [r["reviewer"] for r in reports], "failed": failed, "inputs": [str(path)]}
