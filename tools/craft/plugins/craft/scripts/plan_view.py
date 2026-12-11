#!/usr/bin/env python3
"""Plan view: the plan state the stop render and the recommender brief both read, and its fingerprint.

    read_plan(runner, spec)   the parent, its title, each planned task (title, delivers, test contract, files and
                              depends-on), the calls the worker made alone, the parked questions with their answers,
                              the council's Criticals with their dispositions, the Criticals the latest pass lowered,
                              the narrowing line, the follow-up entries the plan gave back to the spec ({entry,
                              reason}) and the council-pending mark. A parent with no plan section raises
                              slice_render.RenderError.
    fingerprint(view)         sha256 hex over the view as canonical JSON, so a recommendation can be tied to the exact
                              plan state it weighed. It covers what `read_plan` returns and nothing a renderer adds;
                              `given_back` counts only when it lists an entry, so a view with none
                              fingerprints as one without the key.

It reads records and writes nothing. It imports neither plan_render nor plan_steps: they import it.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import followup_gather as gather  # noqa: E402
import found_work  # noqa: E402
import markdown_section  # noqa: E402
import plan_approve  # noqa: E402
import plan_council  # noqa: E402
import plan_write  # noqa: E402
import spec_parts as sp  # noqa: E402
from slice_render import RenderError  # noqa: E402


def _block(body: str, label: str) -> str:
    """The text of the `**<label>:**` block up to the next label or heading, blank lines inside it kept."""
    lines, masked = markdown_section.split_body(body)
    start = next((i for i, line in enumerate(lines) if not masked[i] and line.startswith(f"**{label}:**")), None)
    if start is None:
        return ""
    first = lines[start][len(f"**{label}:**"):].strip()
    kept = [first] if first else []
    for line, hidden in zip(lines[start + 1:], masked[start + 1:]):
        if not hidden and sp._LABEL_END_RE.match(line):
            break
        kept.append(line.rstrip())
    return "\n".join(kept).strip()


def _tasks(runner, vault: str, parent: str) -> list[dict]:
    """The planned tasks: each child task that is not dropped."""
    tasks = []
    for child, status in sorted(found_work._children_of(runner, vault, parent)):
        if status == "dropped":
            continue
        record = plan_write._read_in(runner, vault, child)
        tasks.append({"name": child, "title": str(record.sidecar.get("title", child)),
                      "delivers": sp._field(record.body, "Delivers") or "(no delivers line)",
                      "test_contract": _block(record.body, "Test contract"),
                      "files": sp._field(record.body, "Files") or "",
                      "depends_on": sorted(str(d) for d in record.sidecar.get("depends-on", []))})
    return tasks


def read_plan(runner, spec: str) -> dict:
    read = plan_write._read_parent(runner, spec)
    if not sp._section_text(read.body, plan_write.PLAN_HEADING):
        raise RenderError("the parent holds no plan section")
    calls, questions = plan_write.read_plan_calls(read.body)
    answers = plan_approve.read_answers(read.body)
    passes = plan_council.read_passes(read.body)
    return dict(
        parent=spec, title=str(read.sidecar.get("title", spec)),
        tasks=_tasks(runner, read.vault, spec), calls=calls,
        questions=[{**q, "answer": answers.get(q["id"])} for q in questions],
        criticals=plan_council.read_criticals(read.body),
        downgrades=[d for kind in ("important", "minor") for d in passes[-1][kind] if d["downgrade_reason"]]
        if passes else [],
        narrowing=sp._field(read.body, "Narrowed"), given_back=plan_write.read_given_back(read.body),
        pending=plan_approve.PENDING_LABEL in gather._labels(read.sidecar))


def fingerprint(view: dict) -> str:
    covered = {key: view[key] for key in ("parent", "title", "tasks", "calls", "questions", "criticals",
                                          "downgrades", "narrowing", "pending")}
    if view.get("given_back"):
        covered["given_back"] = view["given_back"]
    return hashlib.sha256(json.dumps(covered, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
