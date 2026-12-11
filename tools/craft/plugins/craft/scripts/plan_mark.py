#!/usr/bin/env python3
"""Plan mark: the first thing a revision does. It checks the operator's reply can be used, marks the plan
council-pending, and stores what the reviser reads.

    plan_mark.py --parent P --dir DIR --reply FILE --kind reply

`P` is the slice parent's task name, bare or `task/<name>`. `DIR` is the run directory. `FILE` is the operator's
stored reply, in the grammar of plan_reply.py, and the kind is the answer kind it came with (`reply`, the only one).
plan_apply.parse_reply reads it: the `Q<n>:` lines are answers, the `D<n>:` lines overrides, and the Critical lines
were settled by plan_dispose.py before this step and are not looked at again.

The outcome is the first stdout line, `outcome: <name>`, and the exit code is 0 for every outcome. Exit 2 (stderr
`plan_mark.py: reason-code: ...`) is a script that could not run.

    marked    the parent carries `craft/plan-council-pending` (set here, or already set), and the run directory
              holds `revision-base.json` (`{parent, revision}`: the parent's revision after the mark, which
              plan_apply.py takes as the revision its writes start from) and `revision-inputs.json` (`{kind, words,
              plan, criticals}`: the kind (`reply`), the reply, the plan as the records hold it now in the shape of
              plan.json, and each
              council Critical as `{id, title, disposition}`), and its `plan-inputs.json` has `folded_entries`
              read again from the spec: the entries folded into the parent now. A plan's write gives its give-backs
              back to the spec, so a revision places only the entries still folded, and the shape check and the
              reviser read that same list. No task and no line of the parent changes.
    refused   `reason-code:` and `remedy:`, nothing written: no-plan (the parent holds no plan section),
              not-revisable (the parent carries neither `craft/plan-awaiting-approval` nor the council-pending
              mark, so no plan is waiting), inputs-missing or inputs-mismatch (the run holds no usable
              `plan-inputs.json` for this parent), the code found_work.py gives when the folded entries cannot be
              read,
              bad-reply (the reply has a problem plan_reply.parse reports, or asks for no
              revision), unknown-id (a `Q<n>:`
              line names a question, or a `D<n>:` line a call, the plan does not hold), task-unreadable (a child
              task's body is not in the form the plan wrote).

The checks run in that order and all of them before the mark is set, so a reply that cannot be used leaves the
parent as it was. The mark is the first write of a revision: a reviser that never reports, or a run that ends
anywhere after this script, leaves the plan council-pending, which refuses approval until the council has reviewed
the plan again or a revision has applied.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import followup_gather as gather  # noqa: E402
import found_work  # noqa: E402
import plan_apply  # noqa: E402
import plan_council  # noqa: E402
import plan_prepare  # noqa: E402
import plan_reply  # noqa: E402
import plan_write  # noqa: E402
import spec_parts as sp  # noqa: E402
import spec_write as sw  # noqa: E402
from gate_plumbing import Refusal, emit_refusal  # noqa: E402

PROG = "plan_mark.py"
PENDING_LABEL = plan_prepare.PENDING_LABEL
AWAITING_LABEL = plan_prepare.AWAITING_LABEL
_REMEDIES = {
    "no-plan": "the parent holds no plan; plan it first",
    "not-revisable": "no plan is waiting for approval here; continue with execute or run plan again",
    "task-unreadable": plan_apply._REMEDIES["task-unreadable"],
    "unknown-id": "name only a question (Q<n>) or a call (D<n>) the plan shows",
}


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refusal(message, "invalid-arguments", 2)


def _check(runner, parent: str, said: plan_reply.Reply | None):
    read = plan_write._read_parent(runner, parent)
    if not sp._section_text(read.body, plan_write.PLAN_HEADING):
        raise Refusal("the parent holds no plan section", "no-plan", 1)
    held = gather._labels(read.sidecar)
    if PENDING_LABEL not in held and AWAITING_LABEL not in held:
        raise Refusal("the parent is not waiting for approval", "not-revisable", 1)
    if said is None:
        raise Refusal("the words are not in the form of this kind of reply", "bad-reply", 1)
    current = plan_apply.read_current(runner, parent)
    if (not set(said.answers) <= {q["id"] for q in current.plan["questions"]}
            or not set(said.overrides) <= {d["id"] for d in current.plan["decisions"]}):
        raise Refusal("the reply names an id the plan does not hold", "unknown-id", 1)
    return read, current


def _folded_now(runner, spec: str, parent: str, vault: str) -> str:
    """The entries folded into the parent now, in the form plan_prepare.py writes `folded_entries`."""
    try:
        text = found_work.list_entries(f"spec/{spec}", runner, folded_into=f"task/{parent}", vault=vault)
    except found_work.Refusal as r:
        raise Refusal("the entries folded into the parent could not be read", r.reason_code, 1) from None
    return text if text.startswith("entries:") else ""


def _mark(runner, read: plan_write.ParentRead, parent: str) -> str:
    if PENDING_LABEL not in gather._labels(read.sidecar):
        argv = ["record", "update", f"task/{parent}", "--vault", read.vault, "--label", f"{PENDING_LABEL}="]
        try:
            done = runner(argv, stdin=None)
        except OSError:
            done = None
        if done is None or done.returncode != 0:
            raise Refusal(f"lore could not set the {PENDING_LABEL} label of task/{parent}", "parent-write-failed", 2)
    return plan_write._read_in(runner, read.vault, parent).revision


def _run(args, runner) -> list[str]:
    parent = args.parent.removeprefix("task/")
    sw.check_names(parent)
    run_dir = Path(args.dir)
    if not run_dir.is_dir():
        raise Refusal("--dir must be an existing directory", "invalid-arguments", 2)
    try:
        text = plan_apply._read_words(Path(args.reply))
        said = plan_apply.parse_reply(text)
    except Refusal:
        text, said = "", None
    read, current = _check(runner, parent, said)
    inputs = plan_write._inputs(run_dir, parent)
    inputs["folded_entries"] = _folded_now(runner, inputs["spec"], parent, read.vault)
    revision = _mark(runner, read, parent)
    criticals = [{"id": c["id"], "title": c["title"], "disposition": c["disposition"]}
                 for c in plan_council.read_criticals(read.body)]
    sp.write_json_atomically(str(run_dir / plan_prepare.INPUTS_FILE), inputs)
    sp.write_json_atomically(str(run_dir / plan_apply.BASE_FILE), {"parent": parent, "revision": revision})
    sp.write_json_atomically(str(run_dir / plan_apply.INPUTS_FILE),
                             {"kind": args.kind, "words": text, "plan": current.plan, "criticals": criticals})
    return []


def _parse(argv: list[str]):
    ap = _Parser(prog=PROG, description=(__doc__ or "").splitlines()[0])
    for flag in ("--parent", "--dir", "--reply"):
        ap.add_argument(flag, required=True)
    ap.add_argument("--kind", required=True, choices=plan_apply.KINDS)
    return ap.parse_args(argv)


def main(argv: list[str], runner=None) -> int:
    runner = runner or gather.lore_runner
    try:
        args = _parse(argv)
        try:
            lines = _run(args, runner)
            outcome = "marked"
        except Refusal as r:
            if r.exit_code == 2:
                raise
            lines = [f"reason-code: {r.reason_code}", "remedy: " + (
                f"reply in this form: {plan_apply.FORMS[args.kind]}" if r.reason_code == "bad-reply"
                else _REMEDIES.get(r.reason_code, plan_write._DEFAULT_REMEDY))]
            outcome = "refused"
    except Refusal as r:
        emit_refusal(PROG, r)
        return 2
    except Exception:
        print(f"{PROG}: reason-code: internal-error", file=sys.stderr)
        return 2
    print(f"outcome: {outcome}")
    for line in lines:
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
