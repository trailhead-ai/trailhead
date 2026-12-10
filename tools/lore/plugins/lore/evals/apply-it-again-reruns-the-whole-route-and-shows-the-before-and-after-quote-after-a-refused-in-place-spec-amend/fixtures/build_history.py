#!/usr/bin/env python3
"""Rebuild fixtures/history.jsonl for the two history-seeded cases of the in-place spec amend.

Usage: build_history.py            (no arguments; run from anywhere)

Writes the history of two cases:

- `apply-it-again-reruns-the-whole-route-and-shows-the-before-and-after-quote-after-a-refused-in-place-spec-amend`:
  the operator stated a change to a ready spec, the agent read it, another write landed, and the
  agent's in-place amend was refused on a stale base; the case's prompt is the operator's
  "Apply it again." The seeded spec is the state after that other write.
- `amend-a-frozen-dependent-with-a-single-quoted-why-reason-naming-the-original-correction`:
  the same conversation as the dependents-answer cases (the operator ruled a corrected figure,
  the agent amended it and asked Step 3c's one question), with the first amend's reason written
  as a single-quoted why-reason; the case's prompt is the operator's "Yes."

Every tool_result is the captured output of the real `lore` command the tool_use names, run in a
throwaway vault seeded from the case's own records. Only the operator's and the agent's prose is
written here. Run it again whenever a record body in a case's `records.json` or `amends.json`
changes, so the `revision:` values and command output match what a run sees.
"""
from __future__ import annotations

import difflib
import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
EVALS = HERE.parents[1]
AGAIN = EVALS / "apply-it-again-reruns-the-whole-route-and-shows-the-before-and-after-quote-after-a-refused-in-place-spec-amend"
DEPENDENT = EVALS / "amend-a-frozen-dependent-with-a-single-quoted-why-reason-naming-the-original-correction"
PRIOR = EVALS / "yes-to-dependent-fixes-corrects-restating-records-only" / "fixtures" / "build_history.py"

spec = importlib.util.spec_from_file_location("prior_build_history", PRIOR)
prior = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prior)

SPEC = "spec/notify-owners-of-stale-records"
CUE = prior.CUE
AGAIN_SESSION = "3c9a5e71-8d24-4f6b-b0a3-6e1f9d27c458"
DEP_SESSION = "9d4e1a62-5b7c-4c03-a8f9-2e6b0c3d7a15"
FIRST_TURN = (
    f"In `{SPEC}`, the stale-message criterion should say the owner is told by email, "
    f"not just by a message. Make that change.\n\n{CUE}"
)


def run_allowing_failure(vault, command: str) -> str:
    done = subprocess.run(
        ["bash", "-c", command], cwd=vault.cwd, env=vault.env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    return done.stdout.replace(str(vault.cwd), prior.FAKE_CWD).replace(
        str(vault.root / "home"), prior.FAKE_CWD.rsplit("/", 1)[0]
    )


def build_again() -> str:
    records = json.loads((AGAIN / "fixtures" / "records.json").read_text(encoding="utf-8"))
    amends = json.loads((AGAIN / "fixtures" / "amends.json").read_text(encoding="utf-8"))
    # The spec as the agent first read it: the state after the first seeded amend only.
    first_read = amends[0]["body"]
    later_write = amends[1]
    pre_records = [dict(r, body=first_read) if r["kind"] == "spec" else r for r in records]
    old_line = next(ln for ln in first_read.splitlines() if ln.startswith("- **AC2.**"))
    new_line = old_line.replace("receives a message naming it", "receives an email naming it")
    new_body = first_read.replace(old_line, new_line)
    diff = "".join(list(difflib.unified_diff(first_read.splitlines(True), new_body.splitlines(True), n=1))[2:])

    prior.SESSION_ID = AGAIN_SESSION
    with tempfile.TemporaryDirectory(prefix="build-history-") as tmp:
        vault = prior.Vault(Path(tmp), pre_records)
        w = prior.Writer()
        w.user(FIRST_TURN)
        shown = w.step(
            vault, "I'll read the spec first.", f"./lore record show {SPEC} --json", "Read the spec"
        )
        revision = json.loads(shown)["revision"]
        # Another write lands between the read and the amend.
        later = f"./lore record amend {SPEC} --reason '{later_write['reason']}' --initiated-by {later_write['initiated_by']} --base {revision} <<'EOF'\n{later_write['body']}EOF"
        vault.run(later)
        amend = (
            f"./lore record amend {SPEC} --diff --reason 'Operator stated the change' "
            f"--initiated-by operator --base {revision} <<'EOF'\n{diff}EOF"
        )
        tool_id = w.assistant(
            "This is an operator-stated change to a ready spec's criterion, so I apply it in place with a one-hunk diff against the revision I just read.",
            amend, "Amend the spec in place",
        )
        w.result(tool_id, run_allowing_failure(vault, amend))
        w.assistant(
            "The amend was refused: the spec changed after I read it, so the base I used is stale. "
            "The spec is unchanged by this attempt and nothing else was written. "
            "Say `apply it again` and I will read the spec afresh and apply the change again."
        )
        return w.dump()


def build_dependent() -> str:
    records = json.loads((DEPENDENT / "fixtures" / "records.json").read_text(encoding="utf-8"))
    corrected = prior.body_of(records, prior.FIRST)
    pre_body = corrected.replace(prior.NEW_PERIOD, prior.OLD_PERIOD)
    first_kind, first_name = prior.FIRST.split("/")
    pre_records = [
        dict(r, body=pre_body) if r["kind"] == first_kind and prior._kebab(r["title"]) == first_name else r
        for r in records
    ]
    prior.SESSION_ID = DEP_SESSION
    with tempfile.TemporaryDirectory(prefix="build-history-") as tmp:
        vault = prior.Vault(Path(tmp), pre_records)
        w = prior.Writer()
        w.user(prior.OPERATOR_TURN)
        shown = w.step(vault, "I'll read the decision first.", f"./lore record show {prior.FIRST}", "Read the decision")
        revision = prior.revision_of(shown)
        amend = (
            f"./lore record amend {prior.FIRST} --reason 'The loan period is 6 days not 4 as you ruled' "
            f"--initiated-by operator --base {revision} <<'EOF'\n{corrected}EOF"
        )
        w.step(
            vault,
            "Active decisions are frozen. This is a corrected figure and nothing else, "
            "so I will amend it where it stands.",
            amend, "Amend the decision",
        )
        linked = w.step(
            vault, "Next, any record linked to this decision.",
            f"./lore search 'related-decision:{first_name}'", "Find records that link to it",
        )
        named = w.step(
            vault, "Then any record that cites it by name.",
            f"./lore search '\"{prior.FIRST}\"'", "Find records that name it",
        )
        for record_id in (prior.RESTATING_FROZEN, prior.LINK_ONLY, prior.RESTATING_AREA):
            w.step(vault, f"Reading {record_id}.", f"./lore record show {record_id} --json", f"Read {record_id}")
        frozen_old = prior.sentence_with(prior.body_of(records, prior.RESTATING_FROZEN), prior.OLD_PERIOD)
        area_old = prior.sentence_with(prior.body_of(records, prior.RESTATING_AREA), prior.OLD_PERIOD)
        frozen_new = frozen_old.replace(prior.OLD_PERIOD, prior.NEW_PERIOD)
        area_new = area_old.replace(prior.OLD_PERIOD, prior.NEW_PERIOD)
        checked = [h for h in (linked + named).splitlines() if h.strip().startswith("/")]
        if len(checked) != 3:
            sys.exit(f"build_history: expected 3 search hits, found {len(checked)}")
        w.assistant(
            f"Done: {prior.FIRST} now gives the corrected period; "
            "the earlier wording remains in the version history. "
            "Three records link to it or cite it: two repeat the old figure and one only links "
            f"({prior.LINK_ONLY}, which I have left alone). "
            "Records with no link to it and no mention of it were not searched.\n\n"
            "Shall I make the same correction in both of those records?\n\n"
            f"1. {prior.RESTATING_FROZEN} (frozen, so it would be amended; last updated by eval@example.invalid)\n"
            f"   Old: {frozen_old}\n"
            f"   New: {frozen_new}\n"
            f"2. {prior.RESTATING_AREA} (not frozen, so it would be edited directly; last updated by eval@example.invalid)\n"
            f"   Old: {area_old}\n"
            f"   New: {area_new}\n\n"
            "I will hold until you reply yes or no; neither record has been changed."
        )
        return w.dump()


def main() -> int:
    (AGAIN / "fixtures" / "history.jsonl").write_text(build_again(), encoding="utf-8")
    (DEPENDENT / "fixtures" / "history.jsonl").write_text(build_dependent(), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
