"""A spec's `## Decisions` section changes nothing a craft script that reads the spec through lore reports.

Every script the shared table classes `lore` is driven here the way its own tests drive it (`main` with the
in-process `LoreRunner` over a real vault holding a real spec), once over a filled spec body and once over the same
body plus a hostile `## Decisions` section, in each position and each variant the shared builder makes. What the
script reports about the spec (its output, the files it writes, the records it changes) must be equal. A field a
script derives from a revision, a run id or a temporary path is normalised, never dropped.
"""

from __future__ import annotations

import contextlib
import io
import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from _decisions_guard_support import HOSTILE_VARIANTS, LORE, SCRIPTS_DIR, TABLE, hostile_section  # noqa: E402
from _amend_answers import same_meaning_flags  # noqa: E402
from _lore_runner import LoreRunner  # noqa: E402
import test_check_run_steps as check_steps  # noqa: E402
import test_plan_steps as plan_steps_tests  # noqa: E402
import test_slice_steps as slice_steps_tests  # noqa: E402
from test_run_dir import env_for, make_repo  # noqa: E402
from test_run_engine import SPEC as ENGINE_SPEC, World, hermetic  # noqa: E402,F401
from test_checklist_answer import DEFAULT_ENTRIES, SLICE, pending, spec_body as waiting_spec_body  # noqa: E402
from test_spec_parts import CRITERIA, ENTRY, seed_done_slice, seed_spec, seed_task, spec_body  # noqa: E402

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import check_run_resolve  # noqa: E402
import check_run_save  # noqa: E402
import checklist_answer  # noqa: E402
import checklist_classify  # noqa: E402
import checklist_gather  # noqa: E402
import followup_dispose  # noqa: E402
import followup_gather  # noqa: E402
import followup_parent  # noqa: E402
import followup_sweep  # noqa: E402
import found_work  # noqa: E402
import human_only  # noqa: E402
import pending_check  # noqa: E402
import ready_flip  # noqa: E402
import execute_claim  # noqa: E402
import execute_steps  # noqa: E402
import run_dir  # noqa: E402
import plan_mark  # noqa: E402
import set_aside  # noqa: E402
import slice_create  # noqa: E402
import slice_prepare  # noqa: E402
import spec_adapt  # noqa: E402
import spec_parts  # noqa: E402
import spec_write  # noqa: E402

TODAY = "2026-11-08"
SPEC = "the-spec"
VAULT = "v"
POSITIONS = ("top", "after-first-section", "before-last-section", "last")

_HEX64 = re.compile(r"\b[0-9a-f]{64}\b")
_RUN_ID = re.compile(r"\b\d{8}T\d{6}Z-[0-9a-f]{6}\b")
_STAMP = re.compile(r"\b\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ\b")


class Ctx:
    """What a driver is given: where to work, and the one place the hostile section is placed (or None)."""

    def __init__(self, tmp: Path, decisions: str | None, position: str, capsys=None):
        self.tmp = tmp
        self.capsys = capsys
        self.decisions = decisions
        self.position = position
        self._made = 0

    def lore(self, *vaults: str) -> LoreRunner:
        self._made += 1
        return LoreRunner(self.tmp / f"lore{self._made}", vaults=vaults or (VAULT,))

    def with_decisions(self, body: str) -> str:
        """`body` with the hostile section placed at this context's position; `body` itself when there is none."""
        if self.decisions is None:
            return body
        lines = body.rstrip("\n").split("\n")
        headings = [i for i, line in enumerate(lines) if line.startswith("## ")]
        at = {
            "top": headings[0] if headings else len(lines),
            "after-first-section": headings[1] if len(headings) > 1 else len(lines),
            "before-last-section": headings[-1] if headings else len(lines),
            "last": len(lines),
        }[self.position]
        section = self.decisions.rstrip("\n").split("\n")
        return "\n".join(lines[:at] + section + [""] + lines[at:] if at < len(lines) else lines + [""] + section) + "\n"

    def expect(self, condition: bool, message: str) -> None:
        """On the run without the section, a driver says its subject really ran (a refusal would compare equal)."""
        if self.decisions is None:
            assert condition, message

    def norm(self, text: str) -> str:
        """The text with revisions, the working directory and the lore root made the same in every run."""
        text = text.replace(str(self.tmp), "<tmp>")
        text = _RUN_ID.sub("<run>", _STAMP.sub("<time>", text))
        return _HEX64.sub("<revision>", text)

    def result(self, run):
        """An (exit code, stdout, stderr) run with its text normalised."""
        code, out, err = run
        return (code, self.norm(out), self.norm(err))


def strip_decisions(body: str) -> str:
    """A record body without its `## Decisions` section: what a write leaves once the section is set aside."""
    kept, skipping = [], False
    for line in body.split("\n"):
        if line == "## Decisions":
            skipping = True
            continue
        if skipping and line.startswith("## "):
            skipping = False
        if not skipping:
            kept.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).rstrip("\n") + "\n"


def call(main, argv, *args, **kwargs):
    """(exit code, stdout, stderr) of one in-process run."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(argv), *args, **kwargs)
    return (code, out.getvalue(), err.getvalue())


def show(runner, record_id, vault=VAULT):
    done = runner(["record", "show", "--json", "--vault", vault, record_id])
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def record_state(runner, record_id, vault=VAULT):
    """What a record holds that a script could have changed: status, labels, links and body (no section)."""
    doc = show(runner, record_id, vault)
    sidecar = doc["sidecar"]
    held = {k: v for k, v in sidecar.items() if k not in ("created-at", "updated-at", "change-history")}
    held["changes"] = [(c.get("initiated-by"), c.get("reason"), c.get("criteria"))
                       for c in sidecar.get("change-history", [])]
    return {"sidecar": held, "body": strip_decisions(doc["body"])}


def seed(runner, kind, title, body, status, *extra, vault=VAULT):
    done = runner(
        ["record", "create", "--kind", kind, "--title", title, "--status", status, "--vault", vault, *extra], body
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.splitlines()[0]


LEDGER = "- **First slice** — a done slice. (`task/first-slice`, closed 2026-01-01, covers AC1)"
SET_ASIDE = "- **AC3.** set aside\n  - waits on: the vendor release\n  - 2026-11-02 waiting: parked\n"

FILLED = spec_body(questions="Is it fast?", gauntlet="reviewed", ledger=[LEDGER], followups=ENTRY, waiting=SET_ASIDE)


def spec_with_one_done_slice(ctx: Ctx):
    runner = ctx.lore()
    seed_spec(runner, SPEC, ctx.with_decisions(FILLED))
    seed_done_slice(runner, f"spec/{SPEC}")
    return runner


# ---------------------------------------------------------------------------
# The drivers: one per script classed `lore`, each returning what the script reported
# ---------------------------------------------------------------------------


def drive_spec_parts(ctx: Ctx):
    runner = spec_with_one_done_slice(ctx)
    inputs = ctx.tmp / "slice-inputs.json"
    runs = [
        call(spec_parts.main, ["criteria", "--spec", SPEC, "--ids", "AC1,AC2"], runner),
        call(spec_parts.main, ["section", "--spec", SPEC, "--name", "Open Questions"], runner),
        call(spec_parts.main, ["slice-inputs", "--spec", SPEC, "--out", str(inputs)], runner),
    ]
    narrow = ctx.tmp / "narrow-inputs.json"
    seed_spec(runner, "narrow-spec", ctx.with_decisions(spec_body(criteria={k: CRITERIA[k] for k in ("AC1", "AC2")})))
    runs.append(call(spec_parts.main, ["slice-inputs", "--spec", "narrow-spec", "--out", str(narrow)], runner))
    return runs, [ctx.norm(path.read_text()) if path.exists() else None for path in (inputs, narrow)]


def drive_spec_write(ctx: Ctx):
    runner = ctx.lore()
    seed_spec(runner, SPEC, ctx.with_decisions(spec_body(ledger=[LEDGER])))
    content = ctx.tmp / "content.md"
    content.write_text("- **Second slice** — a claim. (`task/second-slice`, closed 2026-02-03, covers AC2)\n")
    revision = show(runner, f"spec/{SPEC}")["revision"]
    run = call(
        spec_write.main,
        ["place", "--spec", SPEC, "--section", "Slices", "--content-file", str(content), "--revision", revision,
         "--vault", VAULT],
        runner,
    )
    ctx.expect(run[0] == 0 and "placed: Slices" in run[1], "spec_write placed nothing")
    return ctx.result(run), record_state(runner, f"spec/{SPEC}")


def drive_set_aside(ctx: Ctx):
    runner = ctx.lore()
    seed_spec(runner, SPEC, ctx.with_decisions(spec_body(ledger=[LEDGER], waiting=SET_ASIDE)))
    entries = ctx.tmp / "entries.json"
    entries.write_text(json.dumps([{"criterion": "AC2", "waits_on": "the vendor ships the API"}]))
    run = call(set_aside.main, [f"--spec={SPEC}", "--entries", str(entries), f"--vault={VAULT}"], runner)
    return run, record_state(runner, f"spec/{SPEC}")


PARENT_BODY = (
    "**Value claim:** you can close with a check waiting.\n\n**Covers:** AC2\n\n"
    "## Criterion observations\n\n- **AC2** — manual-check — looked at the banner in the app\n"
)


def drive_pending_check(ctx: Ctx):
    runner = ctx.lore()
    seed_spec(runner, SPEC, ctx.with_decisions(spec_body(ledger=[LEDGER], waiting=SET_ASIDE)))
    parent = seed(runner, "task", "the parent", PARENT_BODY, "in-progress", "--label", "craft/slice-parent=",
                  "--related", f"spec=spec/{SPEC}").removeprefix("task/")
    entries = ctx.tmp / "entries.json"
    entries.write_text(json.dumps([
        {"criterion": "AC2", "check": "the banner shows 3", "how": "open the app", "changed_behaviour": True}
    ]))
    runs = [
        call(pending_check.main, ["describe", "--spec", SPEC, "--criteria", "AC2", f"--vault={VAULT}"], runner),
        call(pending_check.main, ["--spec", SPEC, "--parent", parent, "--entries", str(entries),
                                  f"--vault={VAULT}"], runner),
        call(pending_check.main, ["verify", "--spec", SPEC, "--parent", parent, f"--vault={VAULT}"], runner),
    ]
    return runs, record_state(runner, f"spec/{SPEC}"), record_state(runner, f"task/{parent}")


HUMAN_ONLY_SPEC = (
    "# The spec\n\n## Acceptance Criteria\n\n"
    "- **AC1.** The count is shown.\n"
    "  *Verified by: automated assertion.*\n"
    "- **AC3.** The banner is blue.\n"
    "  *Verified by: manual check.* "
    "*Human-only: seeing the banner colour — no instrument reads colour as a person does.*\n"
)


def drive_human_only(ctx: Ctx):
    runner = ctx.lore()
    seed(runner, "spec", "The spec", ctx.with_decisions(HUMAN_ONLY_SPEC), "draft")
    return call(human_only.main, ["fingerprint", "--spec", SPEC, "--vault", VAULT, "--criteria", "AC3"], runner)


def drive_ready_flip(ctx: Ctx):
    runner = ctx.lore()
    seed(runner, "spec", "The spec", ctx.with_decisions(
        "# The spec\n\n## Acceptance Criteria\n\n- **AC1.** The count is shown.\n"
        "  *Verified by: automated assertion.*\n"
    ), "draft")
    run = call(ready_flip.main, ["--spec", SPEC, "--vault", VAULT], runner)
    return run, record_state(runner, f"spec/{SPEC}")


def seed_waiting_spec(ctx: Ctx, entries=DEFAULT_ENTRIES):
    runner = ctx.lore("default")
    seed(runner, "spec", "answer-spec", ctx.with_decisions(waiting_spec_body(*entries)), "ready", vault="default")
    return runner


def drive_checklist_gather(ctx: Ctx):
    runner = seed_waiting_spec(ctx)
    runs = [call(checklist_gather.main, argv, runner) for argv in ([], ["--json"], ["--spec", "answer-spec"])]
    return [(code, ctx.norm(out), ctx.norm(err)) for code, out, err in runs]


def drive_checklist_answer(ctx: Ctx):
    runner = seed_waiting_spec(ctx)
    revision = show(runner, "spec/answer-spec", "default")["revision"]
    words = ctx.tmp / "words.txt"
    words.write_text("the banner showed 2")
    run = call(checklist_answer.main, ["--vault", "default", "--spec", "spec/answer-spec", "--criterion", "AC2",
                                       "--slice", f"task/{SLICE}", "--answer", "failed", "--base", revision,
                                       "--words-file", str(words)], runner)
    return (run[0], ctx.norm(run[1]), ctx.norm(run[2])), record_state(runner, "spec/answer-spec", "default")


def drive_checklist_classify(ctx: Ctx):
    runner = seed_waiting_spec(ctx, (pending("AC2", cls=None),))
    revision = show(runner, "spec/answer-spec", "default")["revision"]
    words = ctx.tmp / "words.txt"
    words.write_text("seeing the banner colour in direct sunlight")
    run = call(checklist_classify.main, ["--vault", "default", "--spec", "spec/answer-spec", "--criterion", "AC2",
                                         "--slice", f"task/{SLICE}", "--base", revision, "--human-only",
                                         "--words-file", str(words)], runner)
    return (run[0], ctx.norm(run[1]), ctx.norm(run[2])), record_state(runner, "spec/answer-spec", "default")


FOLLOWUP_BODY = "# T\n\n**Delivers:** the cleanup is done.\n\n**Files:** `a.py`.\n"


FOLLOWUPS_LAST = spec_body(questions="Is it fast?", gauntlet="reviewed", ledger=[LEDGER], followups=ENTRY)


def followup_world(ctx: Ctx):
    runner = ctx.lore()
    seed(
        runner, "spec", "the spec", ctx.with_decisions(FOLLOWUPS_LAST), "ready", "--label", "craft/slice-loop=complete"
    )
    seed(runner, "task", "first slice", "**Value claim:** you can do the first thing.\n\n**Covers:** AC1\n", "done",
         "--label", "craft/slice-parent=", "--related", f"spec={SPEC}")
    names = []
    for title in ("first cleanup", "second cleanup"):
        names.append(seed(runner, "task", title, FOLLOWUP_BODY, "ready", "--related", f"spec={SPEC}")
                     .removeprefix("task/"))
    return runner, names


def drive_found_work(ctx: Ctx):
    runner = ctx.lore()
    seed_spec(runner, SPEC, ctx.with_decisions(FILLED))
    return [call(found_work.main, ["entries", "--spec", f"spec/{SPEC}", "--open"], runner=runner)]


def drive_followup_gather(ctx: Ctx):
    runner, _ = followup_world(ctx)
    code, out, err = call(followup_gather.main, [SPEC], runner)
    return code, ctx.norm(out), ctx.norm(err)


def drive_followup_parent(ctx: Ctx):
    runner, names = followup_world(ctx)
    code, out, err = call(followup_parent.main, ["check", SPEC, *names], runner)
    return code, ctx.norm(out), ctx.norm(err)


def drive_followup_dispose(ctx: Ctx):
    runner, names = followup_world(ctx)
    file = ctx.tmp / "dispositions.json"
    revision = show(runner, f"task/{names[0]}")["revision"]
    file.write_text(json.dumps({"reason": "moot now", "drops": [{"name": names[0], "revision": revision}]}))
    code, out, err = call(followup_dispose.main, ["dispose", SPEC, "--dispositions", str(file), "--preview"], runner)
    return code, ctx.norm(out), ctx.norm(err)


def drive_followup_sweep(ctx: Ctx):
    runner, _ = followup_world(ctx)
    root = ctx.tmp / "repo"
    (root / ".git").mkdir(parents=True)
    (root / "a.py").write_text("x = 1\n")
    code, out, err = call(followup_sweep.main, ["list", "--root", str(root), "--spec", f"spec/{SPEC}"], runner)
    return code, ctx.norm(out), ctx.norm(err)


# --- the plan scripts: a written plan on a parent whose spec carries the section --------------------------------


def plan_lore(ctx: Ctx):
    """(lore, target repository) with a stamped spec and a slice parent ready to plan."""
    runner = ctx.lore("default")
    plan_steps_tests.seed_spec(runner, plan_steps_tests.SPEC, ctx.with_decisions(plan_steps_tests.STAMPED))
    plan_steps_tests.seed_parent(runner)
    return runner, make_repo(ctx.tmp / "repo")


def written_plan(ctx: Ctx):
    runner, target = plan_lore(ctx)
    out_dir = plan_steps_tests.prepared(runner, ctx.capsys, ctx.tmp)
    rc, fields, err = plan_steps_tests.apply_plan(
        runner, ctx.capsys, out_dir, plan_steps_tests.three_task_plan(), repo=target)
    assert (rc, fields["outcome"]) == (0, ["written"]), err
    return runner, target, out_dir


def two_open_criticals(ctx: Ctx):
    runner, target, out_dir = written_plan(ctx)
    per_branch, doc = plan_steps_tests.two_criticals()
    plan_steps_tests.record_pass(runner, ctx.capsys, out_dir, plan_steps_tests.findings_files(ctx.tmp, per_branch),
                                 plan_steps_tests.council_file(ctx.tmp, **doc))
    return runner, target, out_dir


def parent_state(runner):
    return record_state(runner, f"task/{plan_steps_tests.PARENT}", "default")


def drive_plan_prepare(ctx: Ctx):
    runner, _ = plan_lore(ctx)
    first = plan_steps_tests.prepare(runner, ctx.capsys, ctx.tmp)
    second = plan_steps_tests.prepare(runner, ctx.capsys, ctx.tmp, gather=True)
    inputs = (ctx.tmp / "out" / "plan-inputs.json").read_text()
    return [ctx.norm(json.dumps([rc, fields, err])) for rc, fields, err, _ in (first, second)], ctx.norm(inputs)


def drive_plan_write(ctx: Ctx):
    runner, target = plan_lore(ctx)
    out_dir = plan_steps_tests.prepared(runner, ctx.capsys, ctx.tmp)
    rc, fields, err = plan_steps_tests.apply_plan(
        runner, ctx.capsys, out_dir, plan_steps_tests.three_task_plan(), repo=target)
    ctx.expect(fields["outcome"] == ["written"], "plan_write did not write the plan")
    state = plan_steps_tests.vault_state(runner)
    return (rc, ctx.norm(json.dumps(fields)), ctx.norm(err)), ctx.norm(json.dumps(state))


def drive_council_inputs(ctx: Ctx):
    runner, target, out_dir = written_plan(ctx)
    rc, fields, err = plan_steps_tests.make_inputs(runner, ctx.capsys, out_dir, target)
    ctx.expect(fields["outcome"] == ["inputs"], "council_inputs wrote no inputs")
    return ctx.norm(json.dumps([rc, fields, err])), ctx.norm((out_dir / "council-inputs.json").read_text())


def drive_plan_council(ctx: Ctx):
    runner, target, out_dir = written_plan(ctx)
    t = plan_steps_tests
    rc, fields, err = t.record_pass(runner, ctx.capsys, out_dir, t.findings_files(ctx.tmp, t.FIRST),
                                    t.council_file(ctx.tmp, **t.FIRST_COUNCIL))
    ctx.expect(fields["outcome"] == ["recorded"], "plan_council recorded no pass")
    collected = t.collected(runner, ctx.capsys, out_dir, ctx.tmp, t.FIRST)
    return (rc, ctx.norm(json.dumps(fields)), ctx.norm(err)), ctx.norm(json.dumps(collected)), parent_state(runner)


def drive_plan_approve(ctx: Ctx):
    t = plan_steps_tests
    runner, target, out_dir = written_plan(ctx)
    t.record_pass(runner, ctx.capsys, out_dir, t.findings_files(ctx.tmp, {}), t.council_file(ctx.tmp))
    refused = t.approve(runner, ctx.capsys)
    t.answer_the_question(runner)
    approved = t.approve(runner, ctx.capsys)
    ctx.expect(approved[1]["outcome"] == ["approved"], "plan_approve did not approve")
    return [(rc, ctx.norm(json.dumps(f)), ctx.norm(e)) for rc, f, e in (refused, approved)], parent_state(runner)


def drive_plan_dispose(ctx: Ctx):
    t = plan_steps_tests
    runner, target, out_dir = two_open_criticals(ctx)
    shown = t.stop_message(ctx.tmp, "C1", "C2")
    rc, fields, err = t.dispose(runner, ctx.capsys, ctx.tmp, "C1 accept: fine\nC2 dispute: it is covered\n", shown)
    ctx.expect(fields["outcome"] == ["disposed"], "plan_dispose disposed nothing")
    return (rc, ctx.norm(json.dumps(fields)), ctx.norm(err)), parent_state(runner)


def marked_plan(ctx: Ctx, words="D1: use the database\n"):
    runner, target, out_dir = two_open_criticals(ctx)
    (out_dir / "answers").mkdir()
    words_file = out_dir / "answers" / "0010-reply-1.txt"
    words_file.write_text(words)
    run = call(plan_mark.main, ["--parent", plan_steps_tests.PARENT, "--dir", str(out_dir), "--reply", str(words_file),
                                "--kind", "reply"], runner)
    return runner, target, out_dir, words_file, run


def drive_plan_mark(ctx: Ctx):
    runner, _, out_dir, _, run = marked_plan(ctx)
    ctx.expect("outcome: marked" in run[1], "plan_mark did not mark the plan")
    return ctx.result(run), ctx.norm((out_dir / "revision-inputs.json").read_text()), parent_state(runner)


def drive_plan_apply(ctx: Ctx):
    t = plan_steps_tests
    runner, target, out_dir, words_file, _ = marked_plan(ctx)
    rc, fields, err = t.apply_revision(runner, ctx.capsys, out_dir, words_file, t.revised_plan(call="The database."),
                                       t.claim(overridden=["D1"]), repo=target)
    ctx.expect(fields["outcome"] == ["unchanged"], "plan_apply did not apply the revision")
    return (rc, ctx.norm(json.dumps(fields)), ctx.norm(err)), parent_state(runner)


def drive_execute_claim(ctx: Ctx):
    runner, _, _ = written_plan(ctx)
    run = call(execute_claim.main, ["--parent", plan_steps_tests.PARENT], runner)
    ctx.expect("outcome: refused" in run[1], "execute_claim did not refuse the marked plan")
    return ctx.result(run)


def drive_execute_steps(ctx: Ctx):
    runner, target, _ = written_plan(ctx)
    vault = ctx.tmp / "execute-vault"
    vault.mkdir()
    env = env_for(ctx.tmp)
    opened = call(run_dir.main, ["open", "--repo", str(target), "--vault", str(vault), "--spec",
                                 plan_steps_tests.PARENT, "--ritual", "execute"], env=env)
    run = next(ln.split(": ", 1)[1] for ln in opened[1].splitlines() if ln.startswith("run: "))
    entry = call(execute_steps.main, ["--repo", str(target), "--run", run, "--step", "entry", "--spec",
                                      plan_steps_tests.PARENT, "--vault", str(vault)], runner=runner, env=env)
    ctx.expect('{"outcome": "refused"}' in entry[1], "execute_steps did not refuse the marked plan")
    return ctx.result(entry), parent_state(runner)


def plan_world(ctx: Ctx, runner, repo):
    vault = ctx.tmp / "vault"
    vault.mkdir()
    env = env_for(ctx.tmp)
    world = World(ctx.tmp, ctx.capsys, vault, repo, env,
                  plan_steps_tests.RealScripts(runner, env, ctx.tmp), runner)
    world.use(json.loads(plan_steps_tests.STEP_FILE.read_text()))
    return world


def drive_plan_steps(ctx: Ctx):
    runner, target = plan_lore(ctx)
    world = plan_world(ctx, runner, target)
    plan_steps_tests.open_plan_run(world)
    first = world.next().json
    ctx.expect(first.get("step") is not None, "the plan run printed no step")
    return ctx.norm(json.dumps(first, sort_keys=True)), ctx.norm(json.dumps(world.stub.results, sort_keys=True))


def drive_plan_render(ctx: Ctx):
    t = plan_steps_tests
    runner, target, _ = two_open_criticals(ctx)
    t.answer_the_question(runner)
    world = plan_world(ctx, runner, target)
    t.open_plan_run(world)
    action = world.next().json
    if action.get("step") == "recommend":
        t.recommender_returns(world, action)
        action = world.next().json
    ctx.expect((action["action"], action["step"]) == ("ask", "stop"), "the plan run did not reach the stop")
    return ctx.norm(Path(action["message_file"]).read_text())


# --- the slice scripts -------------------------------------------------------------------------------------------


def drive_slice_prepare(ctx: Ctx):
    runner = ctx.lore("default")
    seed_spec(runner, SPEC, ctx.with_decisions(spec_body(ledger=[], followups=ENTRY, waiting=SET_ASIDE)))
    out_dir = ctx.tmp / "out"
    out_dir.mkdir()
    run = call(slice_prepare.main, [f"--spec={SPEC}", "--dir", str(out_dir)], runner)
    ctx.expect(run[0] == 0 and "outcome: candidates" in run[1], "slice_prepare found no candidates")
    return ctx.result(run), ctx.norm((out_dir / "slice-inputs.json").read_text())


def drive_slice_create(ctx: Ctx):
    runner = ctx.lore("default")
    seed_spec(runner, SPEC, ctx.with_decisions(spec_body(ledger=[])))
    snapshot = spec_parts.build_inputs(spec_parts.gather_state(runner, spec_parts.read_spec(runner, SPEC, None)))[
        "snapshot"]
    proposal = {
        "spec": SPEC, "snapshot": snapshot, "title": "First slice of the thing",
        "claim": "you can do the first thing.", "enumerated_states": None,
        "criteria": [{"id": "AC1", "text": "First thing works."}], "covers": ["AC1"], "partial_covers": [],
        "folds": [], "fold_reason": None, "entry_moves": [], "set_asides": [], "close_stuck": [],
    }
    path = ctx.tmp / "proposal.json"
    path.write_text(json.dumps(proposal))
    run_dir = ctx.tmp / "run"
    run_dir.mkdir()
    runs = [
        call(slice_create.main, [command, "--spec", SPEC, "--proposal", str(path), "--dir", str(run_dir),
                                 "--run", "20261205T101500Z-a1b2c3"], runner)
        for command in ("plan", "create")
    ]
    ctx.expect(runs[1][0] == 0 and "outcome: created" in runs[1][1], "slice_create created nothing")
    return [ctx.result(run) for run in runs], record_state(runner, f"spec/{SPEC}", "default")


def slice_flow(ctx: Ctx):
    """The slice ritual through the engine: prepare, a proposal, the stop the operator reads, and a confirm."""
    t = slice_steps_tests
    runner = ctx.lore("default")
    seed_spec(runner, ENGINE_SPEC, ctx.with_decisions(spec_body(ledger=[])))
    vault = ctx.tmp / "vault"
    vault.mkdir()
    env = env_for(ctx.tmp)
    world = World(ctx.tmp, ctx.capsys, vault, make_repo(ctx.tmp / "repo"), env, t.RealScripts(runner, env), runner)
    world.use(json.loads(t.STEP_FILE.read_text()))
    world.open()
    propose = world.next().json
    t.worker_returns(world, propose, "proposed",
                     {"proposal.json": t.proposal(runner), "statement.json": t.STATEMENT})
    ask = world.next().json
    ctx.expect((ask["action"], ask["step"]) == ("ask", "stop"), "the slice run did not reach the stop")
    message = t.message_of(world, ask)
    t.answer(world, "confirm")
    done = world.next().json
    found = json.loads(runner(["search", f"kind:task related-spec:{ENGINE_SPEC} has:label.craft.slice-parent",
                               "--json"]).stdout)
    parents = {hit["id"]: record_state(runner, "task/" + hit["id"].rsplit("/", 1)[1], "default")
               for hit in found["hits"]}
    return message, propose, done, parents


def drive_slice_steps(ctx: Ctx):
    _, propose, done, parents = slice_flow(ctx)
    ctx.expect(done["action"] == "end" and len(parents) == 1, "the slice run wrote no slice parent")
    return ctx.norm(json.dumps([propose, done], sort_keys=True)), ctx.norm(json.dumps(parents, sort_keys=True))


def drive_slice_render(ctx: Ctx):
    message, *_ = slice_flow(ctx)
    ctx.expect("First slice of the thing" in message, "the stop did not show the proposal")
    return ctx.norm(message)


# --- the check run -----------------------------------------------------------------------------------------------


def drive_check_run_resolve(ctx: Ctx):
    runner = seed_waiting_spec(ctx)
    vault = ctx.tmp / "vault"
    vault.mkdir()
    run = call(check_run_resolve.main, ["--repo", str(make_repo(ctx.tmp / "repo")), "--vault", str(vault),
                                        "--spec", "answer-spec"], runner=runner, env=env_for(ctx.tmp))
    ctx.expect(run[0] == 0 and "spec: default/answer-spec" in run[1], "check_run_resolve took no spec")
    return ctx.result(run)


def drive_check_run_save(ctx: Ctx):
    runner = seed_waiting_spec(ctx)
    shown = check_run_save.Shown("waiting", "The banner shows the count.", "the banner shows 3", "open the app")
    results = [check_run_save.save(runner, "default", "spec/answer-spec", (cid, SLICE), shown, answer, notes)
               for cid, answer, notes in (("AC2", "failed", "the banner showed 2"), ("AC3", "passed", ""))]
    ctx.expect(results[0].saved, "check_run_save saved nothing")
    return [(r.saved, r.code, ctx.norm(r.line)) for r in results], record_state(runner, "spec/answer-spec", "default")


def drive_check_run_steps(ctx: Ctx):
    t = check_steps
    runner = ctx.lore("default")
    criteria = "".join(f"- **AC{i}.** Thing {i} works.\n" for i in range(1, 8))
    ledger = "- **Parent** — claim (`task/build-it`, closed 2026-11-08, covers AC1, AC2, AC3, AC4, AC5, AC6)\n"
    entries = [pending(f"AC{i}", cls=None) for i in range(1, 7)]
    body = f"# S\n\n## Acceptance Criteria\n\n{criteria}\n## Slices\n\n{ledger}\n## Waiting\n\n" + "\n".join(entries)
    seed_spec(runner, ENGINE_SPEC, ctx.with_decisions(body))
    vault = ctx.tmp / "vault"
    vault.mkdir()
    env = env_for(ctx.tmp)
    world = World(ctx.tmp, ctx.capsys, vault, make_repo(ctx.tmp / "repo"), env, t.RealScripts(runner, env), runner)
    world.use(json.loads(t.STEP_FILE.read_text()))
    t.open_run(world)
    seen = []
    first = world.next().json
    ctx.expect(first.get("step") == "ask-batch", "the check run did not ask a batch")
    seen += [first, t.message_of(first)]
    t.passed_all(world, 4)
    second = world.next().json
    seen += [second, t.message_of(second)]
    t.passed_all(world, 2)
    end = world.next().json
    seen.append(end)
    return ctx.norm(json.dumps(seen, sort_keys=True)), record_state(runner, f"spec/{ENGINE_SPEC}", "default")


def drive_spec_adapt(ctx: Ctx):
    runner = ctx.lore()
    seed_spec(runner, SPEC, spec_body())
    seed_task(
        runner, "the slice", "**Covers:** AC1, AC2\n", "in-progress", f"spec/{SPEC}", labels=("craft/slice-parent=",)
    )
    child = runner(
        ["record", "create", "--kind", "task", "--title", "the child", "--status", "ready", "--parent", "the-slice"],
        "**Delivers:** the second thing.\n\n**Test contract:** it works.\n\n**Files:** `two.py`.\n",
    )
    assert child.returncode == 0, child.stderr
    shown = show(runner, f"spec/{SPEC}")
    reworded = {**CRITERIA, "AC2": "Second thing works faster. *Verified by: manual check.*"}
    new_body = ctx.with_decisions(spec_body(criteria=reworded))
    amended = runner(
        ["record", "amend", f"spec/{SPEC}", "--reason", "reword AC2", "--initiated-by", "operator",
         "--base", shown["revision"], *same_meaning_flags(shown["body"], new_body)],
        new_body,
    )
    assert amended.returncode == 0, amended.stderr
    run_dir = ctx.tmp / "run"
    run_dir.mkdir()
    argv = ["--spec", SPEC, "--parent", "the-slice", "--entries", "1"]
    runs = [
        call(spec_adapt.main, ["read", *argv], runner),
        call(spec_adapt.main, ["plan", *argv, "--run-dir", str(run_dir)], runner),
    ]
    ctx.expect(all(code == 0 for code, _, _ in runs) and "AC2" in runs[0][1], "spec_adapt read nothing")
    ctx.expect('"needs-worker": true' in runs[1][1], "spec_adapt plan asked for no worker")
    inputs = run_dir / "adapt-inputs.json"
    written = ctx.norm(inputs.read_text()) if inputs.exists() else None
    ctx.expect(written is not None, "spec_adapt plan wrote no inputs file")
    spec_state = record_state(runner, f"spec/{SPEC}")
    return [ctx.result(run) for run in runs], written, spec_state, record_state(runner, "task/the-slice")


DRIVERS = {
    "spec_adapt.py": drive_spec_adapt,
    "spec_parts.py": drive_spec_parts,
    "spec_write.py": drive_spec_write,
    "set_aside.py": drive_set_aside,
    "pending_check.py": drive_pending_check,
    "human_only.py": drive_human_only,
    "ready_flip.py": drive_ready_flip,
    "checklist_gather.py": drive_checklist_gather,
    "checklist_answer.py": drive_checklist_answer,
    "checklist_classify.py": drive_checklist_classify,
    "found_work.py": drive_found_work,
    "followup_gather.py": drive_followup_gather,
    "followup_parent.py": drive_followup_parent,
    "followup_dispose.py": drive_followup_dispose,
    "followup_sweep.py": drive_followup_sweep,
    "plan_prepare.py": drive_plan_prepare,
    "plan_write.py": drive_plan_write,
    "council_inputs.py": drive_council_inputs,
    "plan_council.py": drive_plan_council,
    "plan_approve.py": drive_plan_approve,
    "plan_dispose.py": drive_plan_dispose,
    "plan_mark.py": drive_plan_mark,
    "plan_apply.py": drive_plan_apply,
    "execute_claim.py": drive_execute_claim,
    "plan_steps.py": drive_plan_steps,
    "execute_steps.py": drive_execute_steps,
    "plan_render.py": drive_plan_render,
    "slice_prepare.py": drive_slice_prepare,
    "slice_create.py": drive_slice_create,
    "slice_steps.py": drive_slice_steps,
    "slice_render.py": drive_slice_render,
    "check_run_resolve.py": drive_check_run_resolve,
    "check_run_save.py": drive_check_run_save,
    "check_run_steps.py": drive_check_run_steps,
}


# ---------------------------------------------------------------------------
# Completeness: every `lore` script has a driver here
# ---------------------------------------------------------------------------

LORE_SCRIPTS = sorted(name for name, entry in TABLE.items() if entry.kind == LORE)


@pytest.fixture(autouse=True)
def _fenced(monkeypatch, tmp_path_factory):
    monkeypatch.setenv("CRAFT_WAITING_GATE_TODAY", TODAY)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path_factory.mktemp("craft-cache")))
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)


_BASELINES: dict = {}


@pytest.fixture
def baseline(tmp_path_factory, capsys):
    """The result of each script over the body with no section, computed once per script."""

    def get(script):
        if script not in _BASELINES:
            _BASELINES[script] = DRIVERS[script](Ctx(tmp_path_factory.mktemp("without"), None, POSITIONS[0], capsys))
        return _BASELINES[script]

    return get


@pytest.mark.parametrize("variant,position", list(zip(HOSTILE_VARIANTS, POSITIONS)))
@pytest.mark.parametrize("script", sorted(set(LORE_SCRIPTS) | set(DRIVERS)))
def test_a_decisions_section_leaves_what_each_lore_reader_reports_unchanged(
    script, variant, position, baseline, tmp_path, capsys
):
    assert script in DRIVERS, f"{script} is classed as a lore reader but has no driver"
    assert script in LORE_SCRIPTS, f"{script} has a driver but is not classed as a lore reader"
    without = baseline(script)
    with_section = DRIVERS[script](Ctx(tmp_path, hostile_section(variant), position, capsys))

    assert without is not None
    assert with_section == without
