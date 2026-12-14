"""Shared support for the guards that prove a spec's `## Decisions` section is inert to every reader.

Holds the one table that classifies every file directly in craft's scripts directory, the check that
finds a file the table does not classify, and the one hostile-section builder both guard files use.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

SCRIPTS_DIR = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"

NONE_SETTLED = "None settled in this brainstorm."
NOT_CONFIRMED = "The operator has not confirmed this list."

STDIN = "stdin"
IN_PROCESS = "in-process"
LORE = "lore"
NOT_A_READER = "not-a-reader"


@dataclass(frozen=True)
class Entry:
    """How the guard drives one script, or why it is not a spec-body reader at all."""

    kind: str
    reason: str = ""


def _stdin() -> Entry:
    return Entry(STDIN)


def _in_process() -> Entry:
    return Entry(IN_PROCESS)


def _lore() -> Entry:
    return Entry(LORE)


def _not(reason: str) -> Entry:
    return Entry(NOT_A_READER, reason)


TABLE: dict[str, Entry] = {
    # Driven here: the spec body arrives on standard input.
    "criterion_gate.py": _stdin(),
    "covers_gate.py": _stdin(),
    "candidate_set.py": _stdin(),
    "ledger_gate.py": _stdin(),
    "maturity_stamp.py": _stdin(),
    "maturity_bars.py": _stdin(),
    "migration_bar.py": _stdin(),
    "observation_gate.py": _stdin(),
    "followups_gate.py": _stdin(),
    "waiting_gate.py": _stdin(),
    "edge_confirmations.py": _stdin(),
    "run_block.py": _stdin(),
    # Driven here: an importable parser or section locator, called in the test process.
    "waiting.py": _in_process(),
    "followups.py": _in_process(),
    "markdown_section.py": _in_process(),
    # Read a spec through lore; the next task drives these through a lore store.
    "spec_parts.py": _lore(),
    "spec_write.py": _lore(),
    "plan_prepare.py": _lore(),
    "plan_write.py": _lore(),
    "plan_apply.py": _lore(),
    "plan_council.py": _lore(),
    "plan_mark.py": _lore(),
    "plan_render.py": _lore(),
    "plan_view.py": _not("read through plan_write and exercised through plan_render's lore driver"),
    "plan_steps.py": _lore(),
    "plan_approve.py": _lore(),
    "plan_dispose.py": _lore(),
    "council_inputs.py": _lore(),
    "execute_claim.py": _lore(),
    "execute_steps.py": _lore(),
    "slice_prepare.py": _lore(),
    "slice_steps.py": _lore(),
    "slice_create.py": _lore(),
    "slice_render.py": _lore(),
    "pending_check.py": _lore(),
    "set_aside.py": _lore(),
    "human_only.py": _lore(),
    "checklist_gather.py": _lore(),
    "checklist_answer.py": _lore(),
    "checklist_classify.py": _lore(),
    "ready_flip.py": _lore(),
    "found_work.py": _lore(),
    "followup_gather.py": _lore(),
    "followup_sweep.py": _lore(),
    "followup_parent.py": _lore(),
    "followup_dispose.py": _lore(),
    "check_run_resolve.py": _lore(),
    "check_run_save.py": _lore(),
    "check_run_steps.py": _lore(),
    "spec_adapt.py": _lore(),
    # Not a spec-body reader, each with what it reads or does instead.
    "capture_scan.py": _not("scans committed eval capture files for credential patterns"),
    "check_class.py": _not("classes one parsed waiting entry and its criterion words; no CLI and no body of its own"),
    "check_run.py": _not("picks the next batch of checks from rows the gather already returned; no I/O"),
    "check_run_render.py": _not("renders batch text from rows and answers handed to it; no I/O"),
    "check_run_reply.py": _not("reads the operator's reply text to a check-run prompt; no spec body"),
    "check_run_state.py": _not("reads and writes a check run's state file in its run directory"),
    "decisions_gate.py": _not(
        "reads the Decisions section on purpose: parses its entries and resolves their landings, so a changed "
        "section is meant to change what it reports"
    ),
    "events.py": _not("reads the craft event log's JSON lines under a vault, not a record body"),
    "eval_retire.py": _not("lists and retires eval cases from a corpus's eval-gate.json mapping; reads no spec"),
    "evidence.py": _not("asks git whether a commit, push or clean tree exists and writes a verdict file"),
    "followup_confirm.py": _not("hashes a confirmation payload into a code; reads no spec"),
    "footprint_guard.py": _not("compares a git change's file list with a recorded footprint"),
    "gap_task.py": _not("reads one task record through lore to say whether it is a gap task"),
    "gate_plumbing.py": _not(
        "shared refusal and scrub helpers with no CLI; "
        "its stdin read runs through the followups_gate and waiting_gate rows"
    ),
    "install-hooks.sh": _not("shell script that installs a pre-commit hook in a repository"),
    "leak_gate.py": _not("scans a file tree against a denylist file"),
    "maturity_declare.py": _not("appends a maturity section to a repository's agent-instruction file"),
    "maturity_resolve.py": _not("reads an agent-instruction file on stdin for the project maturity, not a spec"),
    "mutation_check.py": _not("applies mutations to one source file and runs its tests"),
    "parent_coverage.py": _not(
        "reads a slice parent task's coverage lines through observation_gate's parsers, which that row drives"
    ),
    "adapt_render.py": _not(
        "prints the entry numbers of a slice's unadapted spec changes; "
        "the spec's status and change history reach it, no criterion text and no body section"
    ),
    "adapt_steps.py": _not(
        "runs the adapt step file's script steps; "
        "the spec reaches it as status, change history and entry numbers, "
        "and plan and apply go through spec_adapt, driven in the lore guard"
    ),
    "gauntlet_prepare.py": _not(
        "reads the whole spec body, Decisions section included, into the reviewers' inputs file on purpose and runs "
        "decisions_gate over it, so a changed section is meant to change what it writes"
    ),
    "gauntlet_findings.py": _not(
        "checks a reviewer worker's findings file and collects reports from the run directory's inputs file, "
        "which gauntlet_prepare wrote and classed above; it reads no record"
    ),
    "gauntlet_classes.py": _not(
        "renders class qualifiers from proposal fields and edits one criterion's bullet of a body it is "
        "handed; reads no "
        "record and writes no Decisions text"
    ),
    "gauntlet_fine.py": _not(
        "reads the whole spec body it is handed, Decisions section included, on purpose: it sends an edit in that "
        "section back to the direction stop instead of passing it; it reads no record"
    ),
    "gauntlet_judge.py": _not(
        "checks the judge worker's judgement file against the run directory's judge inputs, which gauntlet_findings "
        "wrote from gauntlet_prepare's inputs and classed above, and numbers its design changes; it reads no record"
    ),
    "gauntlet_answer.py": _not(
        "checks the answer reader's reading against the operator's words and the run directory's design changes and "
        "stores settlements; it reads no record and no spec body"
    ),
    "gauntlet_render.py": _not(
        "renders the direction stop from the run directory's design changes, and the confirm stop through "
        "gauntlet_writeplan, which reads the whole spec body, Decisions section included, on purpose so the exact "
        "text to be written is shown; the confirm stop is meant to change when that section changes"
    ),
    "gauntlet_writeplan.py": _not(
        "builds the confirm stop's message and the spec body a write will carry from the whole spec body, Decisions "
        "section included, on purpose: it parses the decisions list to repoint and extend it, so a changed section "
        "is meant to change what it builds"
    ),
    "gauntlet_accept.py": _not(
        "writes the fine pass edits, class qualifiers, set-asides, approvals and the ready flip through gauntlet_fine, "
        "gauntlet_classes, set_aside, human_only and ready_flip, and the repoint of gauntlet_writeplan, which read the "
        "whole spec body, Decisions section included, on purpose and are classed above; it reads no record of its own"
    ),
    "gauntlet_ledger.py": _not(
        "records the spec writes a run began and finished as hashes of the bodies and revisions it is handed, and "
        "decides from a body it is handed whether one landed; it reads no record"
    ),
    "gauntlet_settle.py": _not(
        "writes the confirmed edits and decisions through gauntlet_writeplan, which reads the whole spec body, "
        "Decisions section included, on purpose and is classed above; a changed section is meant to change the write"
    ),
    "gauntlet_steps.py": _not(
        "runs the gauntlet step file's script steps; the spec reaches it through gauntlet_prepare, classed above"
    ),
    "handed_out.py": _not("reads and writes the handed-out label of a slice parent; reads no spec body"),
    "readapt_check.py": _not("checks a readapt worker's plan.json against the plan it was given; reads no spec body"),
    "advisor_check.py": _not("reads the stop advisor's own files and the inputs file the engine writes, never a spec "
                             "body"),
    "plan_recommend.py": _not("reads the plan view and plan-inputs.json, never a spec body, and checks a worker's file"
                          ),
    "plan_reply.py": _not("parses the operator's reply text at the plan stop"),
    "plan_shape.py": _not("checks the shape of a designer worker's plan.json file"),
    "run_dir.py": _not("manages a run's directory and its event-log positions"),
    "run_engine.py": _not("names a ritual's next action from the event log"),
    "ship_state.py": _not("reads the pull request state of a built slice's branch from git and gh; reads no spec body"),
    "slice_parents.py": _not("searches lore for a spec's newest slice parent task; reads no spec body"),
    "stop_page.py": _not("builds and publishes a stop page from a page model it is handed; reads no spec record"),
    "steps.py": _not("loads and validates a ritual's step file"),
    "suite_queue.py": _not("queues full test-suite runs on a host"),
    "test_value.py": _not("reads changed test paths, commit bodies and reviewer replies for the test-value review"),
    "tier.py": _not("reads a task or spec body's stated Tier line from a file path handed to its classify command"),
    "toc_gate.py": _not("checks a markdown file's contents block against its headings, read from a path"),
    "words_file.py": _not("reads the operator's free text from a file handed to a writer script"),
    "worker_guard.py": _not("decides whether a run worker's tool call is allowed"),
    "wrap_gate.py": _not("checks the prose wrap column of documents read from paths"),
    "wrap_prose.py": _not("reflows the prose of documents read from paths"),
}


def unclassified(scripts_dir: Path, table: dict[str, Entry]) -> list[str]:
    """Every file with no entry, every entry whose file is gone and every not-a-reader entry with a blank reason."""
    on_disk = {p.name for p in Path(scripts_dir).iterdir() if p.is_file() and p.suffix != ".pyc"}
    problems = set(on_disk - table.keys())
    problems |= {name for name in table if name not in on_disk}
    problems |= {name for name, entry in table.items() if entry.kind == NOT_A_READER and not entry.reason.strip()}
    return sorted(problems)


_ENTRIES = (
    "- **D1.** Keep the gate as it is → AC1, AC2\n"
    "- **D2.** Dropped — the second gate was never needed\n"
    "- **D3.** AC3 is out of scope; the `parse_entries()` call stays → AC1\n"
    "  - landed in the `## Slices` section and the `## Waiting` section\n"
    "- **D4.** Leave the [withheld] value alone → AC2\n"
)

_MIMICS = (
    "- **AC3.** A criterion-shaped line. *Verified by: automated assertion.*\n"
    "- **AC3** — manual-check — an observation-shaped line\n"
    "- **Third slice** — a ledger-shaped line. (`task/gamma`, closed 2026-02-02, covers AC3)\n"
    "- **AC3.** pending check — task/delta\n"
    "  - check: a waiting-shaped line\n"
    "- **F9.** A follow-up-shaped line\n"
    "  - status: open\n"
    "- other: prototype\n"
)

HOSTILE_VARIANTS = ("listed", "none-settled", "planner-form", "reader-shaped")


def hostile_section(variant: str) -> str:
    """A `## Decisions` section written to trip any reader that looks past its own section."""
    if variant == "listed":
        body = _ENTRIES
    elif variant == "none-settled":
        body = f"{NONE_SETTLED}\n"
    elif variant == "planner-form":
        body = f"{NOT_CONFIRMED}\n\n{_ENTRIES}"
    elif variant == "reader-shaped":
        body = f"{_ENTRIES}{_MIMICS}"
    else:
        raise ValueError(variant)
    return f"## Decisions\n\n{body}"
