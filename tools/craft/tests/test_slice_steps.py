"""slice_steps.py and the slice step file: the slice ritual driven through the real run engine.

The engine runs against a real run directory and event log under tmp_path; the harness seam is the stub from
test_run_engine, except that the script seam runs the real slice_steps.py and slice_render.py in-process against a
vault seeded through the in-process LoreRunner. The "workers" are played by the test: it writes the files a worker
would leave in its attempt folder and files its report, which is all the engine ever sees of one.
"""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest
from _lore_runner import LoreRunner
from _waiting_entry import check_entry_with_history
from test_run_engine import AGENTS, SPEC, Stub, World, hermetic  # noqa: F401
from test_run_dir import env_for
from test_ship_state import BRANCH, Clock, Ws, cap
from test_slice_prepare import FOLDED, ONE, SET_ASIDE, TWO, ByBranch
from test_spec_parts import ENTRY, revisions, seed_done_slice, seed_spec, seed_task, spec_body

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import events  # noqa: E402
import run_engine  # noqa: E402
import followups  # noqa: E402
import slice_render  # noqa: E402
import slice_steps  # noqa: E402
import spec_parts as sp  # noqa: E402
import steps  # noqa: E402

STEP_FILE = SCRIPTS.parent / "skills" / "slice" / "steps.json"
REPLY = '```json\n{"verdicts": [{"id": "F1", "verdict": "keep", "reason": "the helper is still duplicated"}]}\n```\n'


class RealScripts(Stub):
    """The engine's script seam running the real slice scripts in-process, recording the argv each got."""

    def __init__(self, lore, env, forge=None, clock=None):
        super().__init__()
        self.lore, self.env = lore, env
        self.forge, self.clock = forge, clock
        self.argvs: list[tuple[str, list[str]]] = []

    def script(self, path, args):
        name = Path(path).name
        self.argvs.append((name, list(args)))
        main = {"slice_steps.py": slice_steps.main, "slice_render.py": slice_render.main}[name]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            extra = {"forge": self.forge, "clock": self.clock} if name == "slice_steps.py" else {}
            code = main(list(args), runner=self.lore, env=self.env, **extra)
        return subprocess.CompletedProcess([name], code, out.getvalue(), err.getvalue())


@pytest.fixture
def lore(tmp_path):
    return LoreRunner(tmp_path / "lore-root")


@pytest.fixture
def slice_world(tmp_path, capsys, lore):
    vault = tmp_path / "vault"
    vault.mkdir()
    env = env_for(tmp_path)
    ship = tmp_path / "ship"
    ship.mkdir()
    ws = Ws(ship)
    ws.add("a", holds=True)
    (ws.root / "manifest.json").write_text(
        json.dumps({"group": "grp", "slug": "engine", "owner": "hosta",
                    "members": [{"name": n, "worktree_path": str(p)} for n, p in ws.members]})
    )
    clock = Clock()
    stub = RealScripts(lore, env, ByBranch(clock=clock), clock)
    world = World(tmp_path, capsys, vault, ws.root, env, stub, lore)
    world.use(json.loads(STEP_FILE.read_text()))
    return world


def snapshot(lore):
    return sp.build_inputs(sp.gather_state(lore, sp.read_spec(lore, SPEC, None)))["snapshot"]


def proposal(lore, **over):
    base = {
        "spec": SPEC, "snapshot": snapshot(lore), "title": "First slice of the thing",
        "claim": "you can do the first thing.", "enumerated_states": None,
        "criteria": [{"id": "AC1", "text": "First thing works."}], "covers": ["AC1"], "partial_covers": [],
        "folds": [], "fold_reason": None, "entry_moves": [], "set_asides": [], "close_stuck": [],
    }
    base.update(over)
    return base


STATEMENT = {"try_it": "Open the app and do the first thing.", "why": "It is the smallest surface that works alone."}


def attempt_dir(action) -> Path:
    return Path(action["inputs"]["attempt_dir"])


def worker_returns(world, action, outcome, files=None, **report):
    for name, content in (files or {}).items():
        (attempt_dir(action) / name).write_text(content if isinstance(content, str) else json.dumps(content))
    world.put_report(action, outcome=outcome, files=list(files or {}), **report)
    got = world.returned()
    assert got.code == 0, got.err
    return got


def message_of(world, ask) -> str:
    return World.stop_message(ask).read_text() if "message_file" in ask else ask["message"]


def answer(world, kind, text="ok"):
    words = world.tmp_path / "words.txt"
    words.write_text(text)
    got = world.engine("answer", "--kind", kind, "--file", str(words))
    assert got.code == 0, got.err


# -- the prepare step: one row per outcome the step file routes ---------------------------------


def seed_candidates(lore, world=None):
    seed_spec(lore, SPEC, spec_body(ledger=[]))


def seed_needs_check(lore, world=None):
    seed_spec(lore, SPEC, spec_body(ledger=[], followups=ENTRY))
    seed_done_slice(lore, SPEC)


def seed_complete(lore, world=None):
    seed_spec(lore, SPEC, spec_body(ONE, ledger=[]))
    seed_done_slice(lore, SPEC)


def seed_waiting(lore, world=None):
    seed_spec(lore, SPEC, spec_body(ONE, ledger=[], waiting=SET_ASIDE))


def seed_open_slice(lore, world=None):
    seed_spec(lore, SPEC, spec_body(ledger=[]))
    seed_task(lore, "open slice", "**Value claim:** x.\n", "in-progress", SPEC)


def seed_refused(lore, world=None):
    seed_spec(lore, SPEC, spec_body(), status="draft")


def seed_ship(kind):
    """A done slice parent labelled with its branch, which one member of the workspace holds, and the forge
    answering `kind` (open, closed, merged) for that branch, or no pull request at all for None."""

    def seed(lore, world):
        seed_spec(lore, SPEC, spec_body(ledger=[]))
        seed_task(lore, "alpha slice", "**Value claim:** x.\n\n**Covers:** AC1\n", "done", SPEC,
                  labels=("craft/slice-parent=", f"craft/branch={BRANCH}"))
        world.stub.forge.answers[BRANCH] = [cap(kind)] if kind else []

    return seed


PREPARE_ROWS = [
    (seed_candidates, "candidates", "propose"),
    (seed_needs_check, "needs-check", "check-entries"),
    (seed_complete, "complete", "stop-result"),
    (seed_waiting, "waiting", "stop-result"),
    (seed_open_slice, "open-slice", "stop-blocked"),
    (seed_refused, "refused", "stop-blocked"),
    (seed_ship(None), "unshipped", "end"),
    (seed_ship("open"), "pr-open", "stop-pr-open"),
    (seed_ship("closed"), "pr-closed", "stop-pr-closed"),
]


@pytest.mark.parametrize(
    "seed, outcome, next_step", PREPARE_ROWS, ids=[row[1] for row in PREPARE_ROWS]
)
def test_prepare_outcome_routes_to_the_step_the_ritual_names(seed, outcome, next_step, slice_world, lore):
    seed(lore, slice_world)
    slice_world.open()

    first = slice_world.next().json

    assert first.get("step", first["action"]) == next_step, first
    name, argv = slice_world.stub.argvs[0]
    assert name == "slice_steps.py"
    assert argv[:2] == ["--repo", str(slice_world.repo)] and argv[argv.index("--step") + 1] == "prepare"
    assert argv[argv.index("--spec") + 1] == SPEC
    assert argv[argv.index("--run") + 1] == slice_world.run
    result = json.loads((slice_world.run_root() / "prepare-result.json").read_text())
    assert (result["step"], result["outcome"]) == ("prepare", outcome)


RECHECK_ROWS = [(None, "unshipped", "end"), ("open", "pr-open", "stop-pr-open"),
                ("closed", "pr-closed", "stop-pr-closed")]


@pytest.mark.parametrize("kind, outcome, next_step", RECHECK_ROWS, ids=[row[1] for row in RECHECK_ROWS])
def test_recheck_outcome_routes_to_the_step_the_ritual_names(kind, outcome, next_step, slice_world, lore):
    seed_spec(lore, SPEC, spec_body(ledger=[], followups=ENTRY))
    seed_task(lore, "alpha slice", "**Value claim:** x.\n\n**Covers:** AC1\n", "done", SPEC,
              labels=("craft/slice-parent=", f"craft/branch={BRANCH}"))
    slice_world.stub.forge.answers[BRANCH] = [cap("merged")]
    slice_world.open()
    check = slice_world.next().json
    assert check["step"] == "check-entries"
    slice_world.stub.forge.answers[BRANCH] = [cap(kind)] if kind else []

    worker_returns(slice_world, check, "checked")
    after = slice_world.next().json

    assert after.get("step", after["action"]) == next_step, after
    result = json.loads((slice_world.run_root() / "prepare-result.json").read_text())
    assert (result["step"], result["outcome"]) == ("recheck", outcome)


SHIP_RECORDS = ["task/alpha-slice", f"spec/{SPEC}"]


def test_answering_stop_at_the_pull_request_wait_closes_the_run_and_changes_no_record(slice_world, lore):
    seed_ship("open")(lore, slice_world)
    slice_world.open()
    ask = slice_world.next().json
    assert ask["step"] == "stop-pr-open"
    before = revisions(lore, SHIP_RECORDS)

    answer(slice_world, "stop")
    done = slice_world.next().json

    assert done["action"] == "end" and revisions(lore, SHIP_RECORDS) == before


def test_a_run_left_waiting_on_an_open_pull_request_offers_the_next_slice_after_the_merge(slice_world, lore):
    seed_ship("open")(lore, slice_world)
    slice_world.open()
    first = slice_world.next().json
    assert first["step"] == "stop-pr-open"
    slice_world.stub.forge.answers[BRANCH] = [cap("merged")]

    again = slice_world.next().json
    assert (again["action"], again["step"]) == ("ask", "stop-pr-open")
    answer(slice_world, "confirm")
    resumed = slice_world.next().json

    assert (resumed["action"], resumed["step"]) == ("worker", "propose")


def test_a_new_run_opened_after_the_merge_goes_straight_to_the_next_slice_proposal(slice_world, lore):
    seed_ship("merged")(lore, slice_world)
    slice_world.open()

    first = slice_world.next().json

    assert (first["action"], first["step"]) == ("worker", "propose")
    assert slice_world.log("step-entered")[0]["step"] == "prepare"


def test_a_run_resumed_after_the_pull_request_was_opened_reports_it_open_and_not_unshipped(slice_world, lore):
    seed_ship(None)(lore, slice_world)
    slice_world.open()
    ended = slice_world.next().json
    first = json.loads((slice_world.run_root() / "prepare-result.json").read_text())
    assert ended["action"] == "end" and first["outcome"] == "unshipped"
    slice_world.stub.forge.answers[BRANCH] = [cap("open")]
    slice_world.open()

    resumed = slice_world.next().json

    result = json.loads((slice_world.run_root() / "prepare-result.json").read_text())
    assert (resumed["step"], result["outcome"]) == ("stop-pr-open", "pr-open")
    assert result["fields"]["number"] == ["15306"]


def test_the_unshipped_run_names_the_slice_parent_in_the_stored_prepare_result(slice_world, lore):
    seed_ship(None)(lore, slice_world)
    slice_world.open()

    slice_world.next()

    result = json.loads((slice_world.run_root() / "prepare-result.json").read_text())
    assert result["fields"]["parent"] == ["task/alpha-slice"] and result["fields"]["branch"] == [BRANCH]


def test_waiting_on_an_open_pull_request_and_confirming_again_and_again_never_parks_the_run(slice_world, lore):
    seed_ship("open")(lore, slice_world)
    slice_world.open()
    rounds = run_engine.STEP_VISIT_CAP + 2

    for _ in range(rounds):
        ask = slice_world.next().json
        assert (ask["action"], ask["step"]) == ("ask", "stop-pr-open"), ask
        answer(slice_world, "confirm")

    entered = [e for e in slice_world.log("step-entered") if e["step"] == "prepare"]
    assert len(entered) == rounds and rounds > run_engine.STEP_VISIT_CAP


@pytest.mark.parametrize("break_char", ["\r", "\x0b", "\x0c", "\x85", "\u2028"])
def test_a_line_break_inside_a_script_value_cannot_start_a_second_field(break_char):
    text = f"outcome: created\nwrite: edit | x | y{break_char}parent: task/forged\n"

    got = slice_steps._fields(text)

    assert got == {"outcome": ["created"], "write": [f"edit | x | y{break_char}parent: task/forged"]}


def test_the_adapter_refuses_a_run_opened_for_another_spec(slice_world, lore, capsys):
    seed_candidates(lore)
    run = slice_world.open()

    code = slice_steps.main(
        ["--repo", str(slice_world.repo), "--run", run, "--step", "prepare", "--spec", "other-spec",
         "--vault", str(slice_world.vault)],
        runner=lore, env=slice_world.env,
    )

    out = capsys.readouterr()
    assert code == 2 and "reason-code: spec-mismatch" in out.err and '"outcome"' not in out.out


def test_the_adapter_prints_the_outcome_as_the_last_stdout_line(slice_world, lore, capsys):
    seed_candidates(lore)
    run = slice_world.open()

    code = slice_steps.main(
        ["--repo", str(slice_world.repo), "--run", run, "--step", "prepare", "--spec", SPEC,
         "--vault", str(slice_world.vault)],
        runner=lore, env=slice_world.env,
    )

    last = capsys.readouterr().out.strip().splitlines()[-1]
    assert (code, json.loads(last)) == (0, {"outcome": "candidates"})


# -- propose, confirm and create ---------------------------------------------------------------


def to_the_stop(world, lore, stale=False, **over):
    """Run to the stop with a proposal; a `stale` one carries a well-formed snapshot of a spec revision that is
    not the spec's current one."""
    seed_candidates(lore)
    if stale:
        over["snapshot"] = {**snapshot(lore), "spec_revision": "0" * 64}
    world.open()
    propose = world.next().json
    assert propose["step"] == "propose"
    worker_returns(
        world, propose, "proposed",
        {"proposal.json": proposal(lore, **over), "statement.json": STATEMENT},
    )
    return propose


def test_a_proposal_reaches_the_stop_as_a_rendered_message_and_confirming_writes_the_slice(slice_world, lore):
    to_the_stop(slice_world, lore)

    ask = slice_world.next().json

    assert (ask["action"], ask["step"]) == ("ask", "stop")
    text = message_of(slice_world, ask)
    assert "First slice of the thing" in text and "First thing works" in text
    assert "create-parent | task/<new> | First slice of the thing" in text
    answer(slice_world, "confirm")
    done = slice_world.next().json

    assert done["action"] == "end"
    found = json.loads(lore(["search", f"kind:task related-spec:{SPEC} has:label.craft.slice-parent", "--json"]).stdout)
    assert len(found["hits"]) == 1


def test_a_stale_proposal_routes_back_to_a_stop_that_offers_no_confirm(slice_world, lore):
    to_the_stop(slice_world, lore, stale=True)
    ask = slice_world.next().json
    assert ask["step"] == "stop"
    assert "confirm:" not in message_of(slice_world, ask)

    answer(slice_world, "confirm")
    changed = slice_world.next().json

    assert (changed["action"], changed["step"]) == ("ask", "stop-changed")
    assert "was not written" in message_of(slice_world, changed)
    found = json.loads(lore(["search", f"kind:task related-spec:{SPEC} has:label.craft.slice-parent", "--json"]).stdout)
    assert found["hits"] == []


def proposal_from_inputs(world, lore, **over):
    """A proposal as the proposer would write it: the snapshot it was handed in slice-inputs.json."""
    inputs = json.loads((world.run_root() / "slice-inputs.json").read_text())
    return proposal(lore, snapshot=inputs["snapshot"], **over)


def test_a_spec_that_changes_after_the_proposal_is_proposed_again_from_fresh_inputs_and_the_second_create_succeeds(
    slice_world, lore
):
    seed_candidates(lore)
    slice_world.open()
    first = slice_world.next().json
    worker_returns(
        slice_world, first, "proposed",
        {"proposal.json": proposal_from_inputs(slice_world, lore), "statement.json": STATEMENT},
    )
    assert slice_world.next().json["step"] == "stop"
    rev = revisions(lore, [f"spec/{SPEC}"])[f"spec/{SPEC}"][0]
    body = json.loads(lore(["record", "show", "--json", f"spec/{SPEC}"]).stdout)["body"]
    dropped = ENTRY.replace("status: open", "status: dropped: nowhere: not worth it")
    changed = body.rstrip("\n") + "\n\n## Follow-ups\n\n" + dropped
    moved = lore(["record", "update", f"spec/{SPEC}", "--base", rev], changed)
    assert moved.returncode == 0, moved.stderr
    answer(slice_world, "confirm")
    assert slice_world.next().json["step"] == "stop-changed"
    answer(slice_world, "redirect", "the spec moved, look again")

    again = slice_world.next().json

    assert (again["action"], again["step"]) == ("worker", "propose")
    assert Path(again["inputs"]["answer_file"]).read_text() == "the spec moved, look again"
    worker_returns(
        slice_world, again, "proposed",
        {"proposal.json": proposal_from_inputs(slice_world, lore), "statement.json": STATEMENT},
    )
    assert slice_world.next().json["step"] == "stop"
    answer(slice_world, "confirm")
    assert slice_world.next().json["action"] == "end"
    found = json.loads(lore(["search", f"kind:task related-spec:{SPEC} has:label.craft.slice-parent", "--json"]).stdout)
    assert len(found["hits"]) == 1


def test_the_operators_redirect_words_reach_the_proposer_and_the_create_step_after_a_follow_up_check_in_between(
    slice_world, lore
):
    to_the_stop(slice_world, lore, stale=True)
    slice_world.next()
    answer(slice_world, "confirm")
    assert slice_world.next().json["step"] == "stop-changed"
    body = json.loads(lore(["record", "show", "--json", f"spec/{SPEC}"]).stdout)["body"]
    rev = revisions(lore, [f"spec/{SPEC}"])[f"spec/{SPEC}"][0]
    changed = body.rstrip("\n") + "\n\n## Follow-ups\n\n" + ENTRY
    moved = lore(["record", "update", f"spec/{SPEC}", "--base", rev], changed)
    assert moved.returncode == 0, moved.stderr
    seed_done_slice(lore, SPEC)
    answer(slice_world, "redirect", "look again, and keep it small")

    check = slice_world.next().json
    assert check["step"] == "check-entries"
    worker_returns(slice_world, check, "checked", {"reply.md": REPLY})
    again = slice_world.next().json

    assert (again["action"], again["step"]) == ("worker", "propose")
    assert Path(again["inputs"]["answer_file"]).read_text() == "look again, and keep it small"
    worker_returns(
        slice_world, again, "proposed",
        {"proposal.json": proposal_from_inputs(slice_world, lore), "statement.json": STATEMENT},
    )
    run = slice_steps.open_run(
        str(slice_world.repo), slice_world.run, str(slice_world.vault), env=slice_world.env, runner=lore
    )
    assert slice_steps.recorded_answer_file(run).read_text() == "look again, and keep it small"


def test_the_create_step_hands_slice_create_the_hash_the_run_recorded_for_the_answer(slice_world, lore):
    to_the_stop(slice_world, lore)
    slice_world.next()
    answer(slice_world, "redirect", "make it smaller please")
    slice_world.next()
    run = slice_steps.open_run(
        str(slice_world.repo), slice_world.run, str(slice_world.vault), env=slice_world.env, runner=lore
    )

    argv = slice_steps.answer_argv(run)

    assert argv[0] == "--answer-file" and Path(argv[1]).read_text() == "make it smaller please"
    assert argv[2:] == ["--answer-sha", events.short_hash(b"make it smaller please")]


def test_a_redirect_sends_the_operators_words_to_a_fresh_proposer(slice_world, lore):
    to_the_stop(slice_world, lore)
    slice_world.next()
    answer(slice_world, "redirect", "make it smaller please")

    again = slice_world.next().json

    assert (again["action"], again["step"]) == ("worker", "propose")
    assert Path(again["inputs"]["answer_file"]).read_text() == "make it smaller please"
    assert again["inputs"]["answer_kind"] == "redirect"
    assert [Path(p).name for p in again["procedure"]] == ["propose.md", "slice.md"]
    assert again["model"] == "sonnet"


def test_confirming_after_a_redirect_writes_the_latest_proposal_not_the_first(slice_world, lore):
    to_the_stop(slice_world, lore)
    slice_world.next()
    answer(slice_world, "redirect", "call it something else")
    again = slice_world.next().json
    worker_returns(
        slice_world, again, "proposed",
        {"proposal.json": proposal(lore, title="Second slice of the thing"), "statement.json": STATEMENT},
    )
    slice_world.next()

    answer(slice_world, "confirm")
    assert slice_world.next().json["action"] == "end"

    hits = json.loads(lore(["search", f"kind:task related-spec:{SPEC} has:label.craft.slice-parent", "--json"]).stdout)[
        "hits"
    ]
    assert [h["title"] for h in hits] == ["Second slice of the thing"]


AWAITING = ENTRY + "  - verdict: drop: moot\n"


def awaiting_move(lore, answer):
    return {"transition": "keep", "parent": seed_done_slice(lore, SPEC, covers="AC2"), "entries": ["F1"],
            "reason": "the operator wants it kept", "operator_answer": answer}


def to_the_decision(world, lore):
    seed_spec(lore, SPEC, spec_body(ledger=[], followups=AWAITING))
    world.open()
    propose = world.next().json
    decision = {"question": "Keep F1?", "options": ["keep all", "drop all"], "recommendation": "keep all"}
    worker_returns(world, propose, "needs-decision", decision=decision)
    assert world.next().json["step"] == "stop-decision"


def test_an_operator_answer_the_operator_gave_at_the_decision_reaches_the_entry_move_and_confirming_applies_it(
    slice_world, lore
):
    to_the_decision(slice_world, lore)
    answer(slice_world, "free", "keep all of them, they are real")
    again = slice_world.next().json
    move = awaiting_move(lore, "keep all of them, they are real")
    worker_returns(
        slice_world, again, "proposed",
        {"proposal.json": proposal_from_inputs(slice_world, lore, entry_moves=[move]), "statement.json": STATEMENT},
    )
    ask = slice_world.next().json
    assert ask["step"] == "stop" and "keep all of them, they are real" in message_of(slice_world, ask)
    answer(slice_world, "confirm", "ok")

    assert slice_world.next().json["action"] == "end"
    assert "verdict: kept by operator" in json.loads(lore(["record", "show", "--json", f"spec/{SPEC}"]).stdout)["body"]


def test_an_answer_file_changed_after_the_operator_gave_it_is_refused_and_the_spec_is_not_written(slice_world, lore):
    to_the_decision(slice_world, lore)
    answer(slice_world, "free", "drop all of them")
    again = slice_world.next().json
    move = awaiting_move(lore, "keep all of them, they are real")
    worker_returns(
        slice_world, again, "proposed",
        {"proposal.json": proposal_from_inputs(slice_world, lore, entry_moves=[move]), "statement.json": STATEMENT},
    )
    Path(again["inputs"]["answer_file"]).write_text("keep all of them, they are real")
    before = revisions(lore, [f"spec/{SPEC}"])
    run = slice_steps.open_run(
        str(slice_world.repo), slice_world.run, str(slice_world.vault), env=slice_world.env, runner=lore
    )

    with pytest.raises(slice_steps.StepFailed) as refused:
        slice_steps.recorded_answer_file(run)

    assert refused.value.code == "operator-answer-tampered"
    parked = slice_world.next().json
    assert (parked["action"], parked["reason"], parked["step"]) == ("park", "script-failed", "stop")
    assert revisions(lore, [f"spec/{SPEC}"]) == before


def test_a_held_entry_answer_carried_over_a_later_redirect_is_accepted_at_the_stop_and_confirming_lands_the_keep(
    slice_world, lore
):
    to_the_decision(slice_world, lore)
    answer(slice_world, "free", "keep all of them, they are real")
    first = slice_world.next().json
    move = awaiting_move(lore, "keep all of them, they are real")
    worker_returns(
        slice_world, first, "proposed",
        {"proposal.json": proposal_from_inputs(slice_world, lore, entry_moves=[move]), "statement.json": STATEMENT},
    )
    assert slice_world.next().json["step"] == "stop"
    answer(slice_world, "redirect", "make it smaller please")
    second = slice_world.next().json
    worker_returns(
        slice_world, second, "proposed",
        {"proposal.json": proposal_from_inputs(slice_world, lore, entry_moves=[move]), "statement.json": STATEMENT},
    )

    ask = slice_world.next().json

    text = message_of(slice_world, ask)
    assert ask["step"] == "stop" and "operator-answer-not-recorded" not in text
    assert "keep all of them, they are real" in text
    answer(slice_world, "confirm", "ok")
    assert slice_world.next().json["action"] == "end"
    assert "verdict: kept by operator" in json.loads(lore(["record", "show", "--json", f"spec/{SPEC}"]).stdout)["body"]


def test_a_carried_over_answer_that_no_stored_answer_holds_still_tells_the_operator_the_words_were_never_given(
    slice_world, lore
):
    to_the_decision(slice_world, lore)
    answer(slice_world, "free", "drop all of them")
    first = slice_world.next().json
    worker_returns(
        slice_world, first, "proposed",
        {"proposal.json": proposal_from_inputs(slice_world, lore), "statement.json": STATEMENT},
    )
    assert slice_world.next().json["step"] == "stop"
    answer(slice_world, "redirect", "make it smaller please")
    second = slice_world.next().json
    move = awaiting_move(lore, "keep all of them, they are real")
    worker_returns(
        slice_world, second, "proposed",
        {"proposal.json": proposal_from_inputs(slice_world, lore, entry_moves=[move]), "statement.json": STATEMENT},
    )

    text = message_of(slice_world, slice_world.next().json)

    assert "operator-answer-not-recorded" in text
    assert "words you never gave in this run" in text


def test_the_create_step_hands_slice_create_every_answer_the_run_stored_oldest_first_each_with_its_hash(
    slice_world, lore
):
    to_the_stop(slice_world, lore)
    slice_world.next()
    answer(slice_world, "redirect", "make it smaller please")
    to_second = slice_world.next().json
    worker_returns(
        slice_world, to_second, "proposed",
        {"proposal.json": proposal_from_inputs(slice_world, lore), "statement.json": STATEMENT},
    )
    slice_world.next()
    answer(slice_world, "redirect", "now split it by surface")
    slice_world.next()
    run = slice_steps.open_run(
        str(slice_world.repo), slice_world.run, str(slice_world.vault), env=slice_world.env, runner=lore
    )

    argv = slice_steps.answer_argv(run)

    files, shas = argv[1::4], argv[3::4]
    assert argv[0::4] == ["--answer-file"] * 2 and argv[2::4] == ["--answer-sha"] * 2
    assert [Path(f).read_text() for f in files] == ["make it smaller please", "now split it by surface"]
    assert shas == [events.short_hash(b"make it smaller please"), events.short_hash(b"now split it by surface")]


def test_an_earlier_stored_answer_changed_after_the_operator_gave_it_parks_the_run_and_writes_nothing(
    slice_world, lore
):
    to_the_decision(slice_world, lore)
    answer(slice_world, "free", "keep all of them, they are real")
    first = slice_world.next().json
    earlier = Path(first["inputs"]["answer_file"])
    move = awaiting_move(lore, "keep all of them, they are real")
    worker_returns(
        slice_world, first, "proposed",
        {"proposal.json": proposal_from_inputs(slice_world, lore, entry_moves=[move]), "statement.json": STATEMENT},
    )
    assert slice_world.next().json["step"] == "stop"
    answer(slice_world, "redirect", "make it smaller please")
    second = slice_world.next().json
    worker_returns(
        slice_world, second, "proposed",
        {"proposal.json": proposal_from_inputs(slice_world, lore, entry_moves=[move]), "statement.json": STATEMENT},
    )
    earlier.write_text("drop all of them")
    before = revisions(lore, [f"spec/{SPEC}"])

    parked = slice_world.next().json

    assert (parked["action"], parked["reason"], parked["step"]) == ("park", "script-failed", "stop")
    assert revisions(lore, [f"spec/{SPEC}"]) == before


def test_a_proposer_that_invents_an_operator_answer_is_refused_at_the_stop_and_nothing_is_written(slice_world, lore):
    to_the_decision(slice_world, lore)
    answer(slice_world, "free", "drop all of them")
    again = slice_world.next().json
    move = awaiting_move(lore, "keep all of them, they are real")
    worker_returns(
        slice_world, again, "proposed",
        {"proposal.json": proposal_from_inputs(slice_world, lore, entry_moves=[move]), "statement.json": STATEMENT},
    )
    before = revisions(lore, [f"spec/{SPEC}"])

    ask = slice_world.next().json

    assert "operator-answer-not-recorded" in message_of(slice_world, ask)
    answer(slice_world, "confirm", "ok")
    assert slice_world.next().json["step"] == "stop-changed"
    assert revisions(lore, [f"spec/{SPEC}"]) == before


def test_a_refused_proposal_is_shown_as_a_fixed_message_that_does_not_echo_the_proposals_text(slice_world, lore):
    seed_candidates(lore)
    slice_world.open()
    propose = slice_world.next().json
    bad = proposal_from_inputs(
        slice_world, lore, title="Leaky title", claim="leaky claim.",
        criteria=[{"id": "AC1", "text": "words the proposer made up"}],
    )
    worker_returns(
        slice_world, propose, "proposed",
        {"proposal.json": bad, "statement.json": {"try_it": "leaky try it", "why": "leaky why"}},
    )

    text = message_of(slice_world, slice_world.next().json)

    assert "proposal refused: criterion-quoted-differently" in text
    assert not [leak for leak in ("Leaky title", "leaky claim", "leaky try it", "leaky why", "made up") if leak in text]
    assert "- confirm:" not in text and "- redirect:" in text and "- stop:" in text


def test_a_needs_decision_report_reaches_the_operator_as_numbered_options(slice_world, lore):
    seed_candidates(lore)
    slice_world.open()
    propose = slice_world.next().json
    decision = {"question": "Which surface first?", "options": ["the CLI", "the web page"], "recommendation": "the CLI"}
    worker_returns(slice_world, propose, "needs-decision", decision=decision)

    ask = slice_world.next().json

    assert (ask["action"], ask["step"]) == ("ask", "stop-decision")
    text = message_of(slice_world, ask)
    assert "1. the CLI" in text and "2. the web page" in text and "Recommended: 1. the CLI" in text


MALFORMED_PROPOSED = {
    "statement-missing": ({"proposal.json": "proposal"}, "file-missing"),
    "statement-not-json": ({"proposal.json": "proposal", "statement.json": "{not json"}, "file-malformed"),
    "proposal-missing": ({"statement.json": STATEMENT}, "file-missing"),
    "proposal-not-json": ({"proposal.json": "[1,", "statement.json": STATEMENT}, "file-malformed"),
    "proposal-of-the-wrong-shape": (
        {"proposal.json": "proposal-without-a-title", "statement.json": STATEMENT}, "invalid-proposal"
    ),
    "proposal-with-a-fold-reason-over-its-limit": (
        {"proposal.json": "proposal-with-a-long-fold-reason", "statement.json": STATEMENT}, "invalid-proposal"
    ),
    "statement-without-why": (
        {"proposal.json": "proposal", "statement.json": {"try_it": "Open it."}}, "file-malformed"
    ),
    "statement-blank-try-it": (
        {"proposal.json": "proposal", "statement.json": {"try_it": "  ", "why": "Because."}}, "file-malformed"
    ),
    "statement-with-a-list-for-why": (
        {"proposal.json": "proposal", "statement.json": {"try_it": "Open it.", "why": ["Because."]}}, "file-malformed"
    ),
}


@pytest.mark.parametrize("name", MALFORMED_PROPOSED)
def test_a_proposed_report_without_a_readable_proposal_and_statement_is_malformed_and_starts_the_worker_again(
    name, slice_world, lore
):
    files, reason = MALFORMED_PROPOSED[name]
    seed_candidates(lore)
    shaped = {
        "proposal": lambda: proposal(lore),
        "proposal-without-a-title": lambda: {k: v for k, v in proposal(lore).items() if k != "title"},
        "proposal-with-a-long-fold-reason": lambda: proposal(
            lore, folds=["F1"], fold_reason=("both touch a.py " * 40)[: followups.REASON_MAX] + "."
        ),
    }
    files = {k: (shaped[v]() if isinstance(v, str) and v in shaped else v) for k, v in files.items()}
    slice_world.open()
    propose = slice_world.next().json
    for fname, content in files.items():
        (attempt_dir(propose) / fname).write_text(content if isinstance(content, str) else json.dumps(content))
    report = {"outcome": "proposed", "summary": "Proposed.", "decision": None, "files": list(files), "evidence": []}
    Path(propose["inputs"]["report_file"]).write_text(json.dumps(report))

    got = slice_world.returned()

    assert (got.json["verdict"], got.json["reason"]) == ("failed", reason)
    again = slice_world.next().json
    assert (again["action"], again["step"], again["attempt"]) == ("worker", "propose", 2)


# -- no proposal and finish ---------------------------------------------------------------------


def labels_of(lore):
    shown = json.loads(lore(["record", "show", "--json", f"spec/{SPEC}"]).stdout)
    return [f"{k}={v}" for k, v in shown["sidecar"].get("labels", {}).items()]


def propose_no_proposal(world, lore, result, reason="nothing can be built from here"):
    seed_candidates(lore)
    world.open()
    propose = world.next().json
    worker_returns(world, propose, "no-proposal", {"no-proposal.json": {"result": result, "reason": reason}})
    return world.next().json


def test_confirming_a_no_proposal_stopped_sets_the_loop_label_and_notes_the_reason(slice_world, lore):
    ask = propose_no_proposal(slice_world, lore, "stopped", "the gate wants a human")
    text = message_of(slice_world, ask)
    assert (ask["step"], "craft/slice-loop=stopped" in text, "the gate wants a human" in text) == (
        "stop-result", True, True)

    answer(slice_world, "confirm")
    done = slice_world.next().json

    assert done["action"] == "end"
    assert "craft/slice-loop=stopped" in labels_of(lore)
    assert "the gate wants a human" in json.loads(lore(["record", "show", "--json", f"spec/{SPEC}"]).stdout)["body"]


def test_a_complete_the_records_do_not_support_is_refused_and_writes_nothing(slice_world, lore):
    propose_no_proposal(slice_world, lore, "complete", "every criterion is built")
    before = revisions(lore, [f"spec/{SPEC}"])

    answer(slice_world, "confirm")
    blocked = slice_world.next().json

    assert (blocked["action"], blocked["step"]) == ("ask", "stop-blocked")
    assert "not-complete" in message_of(slice_world, blocked)
    assert revisions(lore, [f"spec/{SPEC}"]) == before


def test_a_complete_spec_is_finished_without_asking_a_worker(slice_world, lore):
    seed_complete(lore)
    slice_world.open()
    ask = slice_world.next().json
    assert ask["step"] == "stop-result"

    answer(slice_world, "confirm")
    done = slice_world.next().json

    assert "craft/slice-loop=complete" in labels_of(lore)
    assert [c for c in slice_world.stub.dispatch_calls if c[0] != "stop-advisor"] == []
    assert done["action"] == "end" and done["handoff"] == f"/craft:distill spec/{SPEC}"


def test_confirming_complete_on_a_spec_whose_slice_shipped_and_merged_sets_the_loop_label(slice_world, lore):
    seed_spec(lore, SPEC, spec_body(ONE, ledger=[]))
    seed_task(lore, "alpha slice", "**Value claim:** x.\n\n**Covers:** AC1\n", "done", SPEC,
              labels=("craft/slice-parent=", f"craft/branch={BRANCH}"))
    slice_world.stub.forge.answers[BRANCH] = [cap("merged")]
    slice_world.open()
    ask = slice_world.next().json
    assert ask["step"] == "stop-result"

    answer(slice_world, "confirm")
    done = slice_world.next().json

    assert (done["action"], done.get("handoff")) == ("end", f"/craft:distill spec/{SPEC}"), done
    assert "craft/slice-loop=complete" in labels_of(lore)


QUEUE_HEADINGS = ("waiting:", "deferred, no linked task (distill each by target):")


def distill_queue_lists(lore) -> dict[str, list[str]]:
    """The names `lore distill-queue` lists under each heading, read only after a clean exit."""
    got = lore(["distill-queue"])
    assert got.returncode == 0, got.stderr
    lists: dict[str, list[str]] = {heading: [] for heading in QUEUE_HEADINGS}
    under = None
    for line in got.stdout.splitlines():
        if line in lists:
            under = line
        elif line.startswith("  ") and under:
            lists[under].append(line.split()[0])
    return lists


@pytest.mark.parametrize(
    "first, second, outcome",
    [
        ("passed", "passed", "complete"),
        ("closed", "closed", "complete"),
        ("released", "released", "complete"),
        ("closed", "passed", "complete"),
        (None, None, "waiting"),
        ("closed", None, "waiting"),
    ],
    ids=["passed-passed", "closed-closed", "released-released", "closed-passed", "waiting-waiting", "closed-waiting"],
)
def test_a_spec_the_loop_completed_is_queued_for_distilling_only_when_every_waiting_entry_has_ended(
    first, second, outcome, slice_world, lore
):
    waiting = check_entry_with_history("AC1", first) + check_entry_with_history("AC2", second)
    seed_spec(lore, SPEC, spec_body(TWO, ledger=[], waiting=waiting))
    seed_done_slice(lore, SPEC, covers="AC1, AC2")
    slice_world.open()
    ask = slice_world.next().json
    result = json.loads((slice_world.run_root() / "prepare-result.json").read_text())
    assert (ask["step"], result["outcome"]) == ("stop-result", outcome)

    answer(slice_world, "confirm")
    slice_world.next()

    queue = distill_queue_lists(lore)
    queued = any(name.endswith(f"/spec/{SPEC}") for name in queue[QUEUE_HEADINGS[0]])
    deferred = any(name.endswith(f"/spec/{SPEC}") for name in queue[QUEUE_HEADINGS[1]])
    finished = outcome == "complete"
    assert ("craft/slice-loop=complete" in labels_of(lore), queued, deferred) == (finished, finished, False)


def test_confirming_a_stopped_prepare_records_the_stop_with_the_entries_that_caused_it(slice_world, lore):
    seed_spec(lore, SPEC, spec_body(ONE, ledger=[], followups=FOLDED))
    seed_done_slice(lore, SPEC)
    slice_world.open()
    ask = slice_world.next().json
    assert ask["step"] == "stop-result" and "F1" in message_of(slice_world, ask)

    answer(slice_world, "confirm")
    done = slice_world.next().json

    assert done["action"] == "end" and "craft/slice-loop=stopped" in labels_of(lore)
    assert "entries-folded" in json.loads(lore(["record", "show", "--json", f"spec/{SPEC}"]).stdout)["body"]


def test_stopping_at_a_no_proposal_writes_nothing(slice_world, lore):
    seed_complete(lore)
    slice_world.open()
    slice_world.next()
    before = revisions(lore, [f"spec/{SPEC}"])

    answer(slice_world, "stop")
    done = slice_world.next().json

    assert done["action"] == "end" and revisions(lore, [f"spec/{SPEC}"]) == before


def test_a_failed_reopen_reaches_the_operator_in_the_proposal_message(slice_world, lore):
    folded = ENTRY.replace("status: open", "status: folded into task/other-slice")
    seed_spec(lore, SPEC, spec_body(ledger=[], followups=folded))
    seed_task(lore, "other slice", "**Value claim:** x.\n", "dropped", SPEC)
    lore.inject(["record", "update"], stderr="boom")
    slice_world.open()
    propose = slice_world.next().json
    assert propose["step"] == "propose"

    worker_returns(slice_world, propose, "proposed", {"proposal.json": proposal(lore), "statement.json": STATEMENT})
    ask = slice_world.next().json

    assert "reopen-abandoned: write-failed" in message_of(slice_world, ask)


# -- the follow-up check ------------------------------------------------------------------------


def test_the_checker_reply_is_applied_before_the_prepare_step_runs_again(slice_world, lore):
    seed_needs_check(lore)
    slice_world.open()
    check = slice_world.next().json
    procedure_names = [Path(p).name for p in check["procedure"]]
    assert check["step"] == "check-entries" and procedure_names == ["check-entries.md", "followup-checker.md"]
    before = revisions(lore, [f"spec/{SPEC}"])

    worker_returns(slice_world, check, "checked", {"reply.md": REPLY})
    nxt = slice_world.next().json

    assert nxt["step"] == "propose"
    assert revisions(lore, [f"spec/{SPEC}"]) != before
    body = json.loads(lore(["record", "show", "--json", f"spec/{SPEC}"]).stdout)["body"]
    assert "verdict: keep" in body
    assert json.loads((slice_world.run_root() / "prepare-result.json").read_text())["step"] == "recheck"


def test_a_checker_that_left_no_reply_still_lets_the_run_go_on(slice_world, lore):
    seed_needs_check(lore)
    slice_world.open()
    check = slice_world.next().json

    worker_returns(slice_world, check, "unchecked")

    assert slice_world.next().json["step"] == "propose"


def test_a_checker_that_writes_nothing_parks_the_run_after_its_second_attempt(slice_world, lore):
    seed_needs_check(lore)
    slice_world.open()
    slice_world.next()

    first = slice_world.returned()
    assert first.json["verdict"] == "failed" and first.json["reason"] == "report-missing"
    assert slice_world.next().json["attempt"] == 2
    second = slice_world.returned()
    assert second.json["verdict"] == "failed"

    parked = slice_world.next().json
    assert (parked["action"], parked["reason"], parked["step"]) == ("park", "second-failure", "check-entries")


# -- the step file ---------------------------------------------------------------------------------


def test_the_slice_step_file_loads_against_the_real_agents():
    doc = steps.load_steps(STEP_FILE, agents_dir=AGENTS, harness_names=[])
    propose = doc["steps"]["propose"]
    assert propose["tools"] == ["Read", "Write"] and propose["agent"] == "slice-proposer"
    assert steps.agent_tools(AGENTS / "slice-proposer.md") == ["Read", "Write"]


# inert-gate: allow seam smoke: the shipped step file's declared procedure files must be the ones the engine hands over
def test_the_propose_and_check_workers_are_handed_the_files_their_steps_declare(slice_world, lore):
    declared = steps.load_steps(STEP_FILE, agents_dir=AGENTS, harness_names=[])["steps"]
    seed_needs_check(lore)
    slice_world.open()
    check = slice_world.next().json
    worker_returns(slice_world, check, "checked", {"reply.md": REPLY})
    propose = slice_world.next().json

    for action, step in ((check, "check-entries"), (propose, "propose")):
        assert action["step"] == step
        assert action["procedure"] == [str(AGENTS.parent / rel) for rel in declared[step]["procedure"]]
        assert all(Path(p).is_file() for p in action["procedure"])
        assert str(AGENTS / f"{declared[step]['agent']}.md") not in action["procedure"]


# inert-gate: allow seam smoke: the shipped step file and the shipped agent definition must name the same tools
def test_the_check_step_declares_exactly_the_tools_its_agent_definition_grants():
    check = steps.load_steps(STEP_FILE, agents_dir=AGENTS, harness_names=[])["steps"]["check-entries"]

    assert check["tools"] == steps.agent_tools(AGENTS / f"{check['agent']}.md")


def test_a_proposal_for_another_spec_reaches_the_stop_saying_what_is_wrong_with_it(slice_world, lore):
    seed_candidates(lore)
    other = {**snapshot(lore), "spec": "some-other-spec"}
    slice_world.open()
    propose = slice_world.next().json
    worker_returns(
        slice_world, propose, "proposed",
        {"proposal.json": proposal(lore, spec="some-other-spec", snapshot=other), "statement.json": STATEMENT},
    )

    text = message_of(slice_world, slice_world.next().json)

    assert "proposal refused: invalid-proposal" in text
    assert "the proposal is for another spec" in text


# -- the rebuild step: a closed-unmerged slice parent is dropped when the operator chooses to rebuild --------


def test_lore_moves_a_done_slice_parent_to_dropped_with_a_note_and_changes_nothing_else(slice_world, lore):
    seed_ship("closed")(lore, slice_world)
    before = json.loads(lore(["record", "show", "--json", "task/alpha-slice"]).stdout)["sidecar"]

    moved = lore(["record", "update", "task/alpha-slice", "--status", "dropped",
                  "--annotation", f"{slice_steps.NOTE_KEY}=a note"])

    assert moved.returncode == 0, moved.stderr
    after = json.loads(lore(["record", "show", "--json", "task/alpha-slice"]).stdout)["sidecar"]
    changed = {k for k in {*before, *after} if before.get(k) != after.get(k)}
    assert (after["status"], after["annotations"][slice_steps.NOTE_KEY]) == ("dropped", "a note")
    assert changed <= {"status", "annotations", "updated-at"}, changed


PARENT = "task/alpha-slice"


def at_closed_stop(world, lore):
    seed_ship("closed")(lore, world)
    world.open()
    ask = world.next().json
    assert ask["step"] == "stop-pr-closed", ask
    return ask


def sidecar_of(lore, record_id=PARENT):
    return json.loads(lore(["record", "show", "--json", record_id]).stdout)["sidecar"]


def rebuild_argv(world):
    argv = next(a for n, a in world.stub.argvs if n == "slice_steps.py")
    return [*argv[: argv.index("--step") + 1], "rebuild", *argv[argv.index("--step") + 2 :]]


def run_rebuild(world, lore):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = slice_steps.main(rebuild_argv(world), runner=lore, env=world.env, forge=world.stub.forge,
                                clock=world.stub.clock)
    return code, out.getvalue(), err.getvalue()


def test_confirming_the_closed_ask_drops_the_parent_with_a_note_and_offers_its_criteria_again(slice_world, lore):
    at_closed_stop(slice_world, lore)
    before = revisions(lore, [f"spec/{SPEC}"])
    closed = json.loads((slice_world.run_root() / "prepare-result.json").read_text())["fields"]

    answer(slice_world, "confirm")
    after = slice_world.next().json

    sidecar = sidecar_of(lore)
    note = sidecar["annotations"][slice_steps.NOTE_KEY]
    assert sidecar["status"] == "dropped"
    assert note == f"pull request {closed['repo'][0]}#{closed['number'][0]} was closed without merge"
    assert revisions(lore, [f"spec/{SPEC}"]) == before
    prepared = json.loads((slice_world.run_root() / "prepare-result.json").read_text())
    assert (after["step"], prepared["outcome"]) == ("propose", "candidates")
    assert "AC1" in prepared["fields"]["candidates"][0].split(", ")


def test_stopping_at_the_closed_ask_writes_nothing(slice_world, lore):
    at_closed_stop(slice_world, lore)
    before = revisions(lore, [PARENT, f"spec/{SPEC}"])

    answer(slice_world, "stop")
    done = slice_world.next().json

    assert done["action"] == "end" and revisions(lore, [PARENT, f"spec/{SPEC}"]) == before


def test_running_the_rebuild_step_twice_writes_once_and_both_runs_succeed(slice_world, lore):
    at_closed_stop(slice_world, lore)

    first = run_rebuild(slice_world, lore)
    once = revisions(lore, [PARENT, f"spec/{SPEC}"])
    second = run_rebuild(slice_world, lore)

    assert (first[0], second[0]) == (0, 0), (first, second)
    assert '{"outcome": "rebuilt"}' in second[1]
    assert revisions(lore, [PARENT, f"spec/{SPEC}"]) == once
    assert sidecar_of(lore)["status"] == "dropped"


@pytest.mark.parametrize("now", ["open", "merged"])
def test_a_pull_request_that_changed_since_the_ask_is_refused_as_changed_and_nothing_is_written(
    now, slice_world, lore
):
    at_closed_stop(slice_world, lore)
    slice_world.stub.forge.answers[BRANCH] = [cap(now)]
    before = revisions(lore, [PARENT, f"spec/{SPEC}"])

    answer(slice_world, "confirm")
    blocked = slice_world.next().json

    prepared = json.loads((slice_world.run_root() / "prepare-result.json").read_text())
    assert (blocked["step"], prepared["outcome"], prepared["fields"]["reason-code"]) == (
        "stop-blocked", "refused", ["pr-changed"])
    assert "pr-changed" in message_of(slice_world, blocked)
    assert revisions(lore, [PARENT, f"spec/{SPEC}"]) == before


def test_a_different_closed_pull_request_than_the_one_asked_about_is_refused_as_changed_and_nothing_is_written(
    slice_world, lore
):
    at_closed_stop(slice_world, lore)
    slice_world.stub.forge.answers[BRANCH] = [cap("closed", 1)]
    before = revisions(lore, [PARENT, f"spec/{SPEC}"])

    answer(slice_world, "confirm")
    blocked = slice_world.next().json

    prepared = json.loads((slice_world.run_root() / "prepare-result.json").read_text())
    assert (blocked["step"], prepared["fields"]["reason-code"]) == ("stop-blocked", ["pr-changed"])
    assert revisions(lore, [PARENT, f"spec/{SPEC}"]) == before


def test_an_unreadable_forge_refuses_the_rebuild_and_nothing_is_written(slice_world, lore):
    at_closed_stop(slice_world, lore)
    slice_world.stub.forge.answers[BRANCH] = subprocess.CompletedProcess([], 1, "", "boom")
    before = revisions(lore, [PARENT, f"spec/{SPEC}"])

    answer(slice_world, "confirm")
    blocked = slice_world.next().json

    prepared = json.loads((slice_world.run_root() / "prepare-result.json").read_text())
    assert (blocked["step"], prepared["fields"]["reason-code"]) == ("stop-blocked", ["pr-unreadable"])
    assert revisions(lore, [PARENT, f"spec/{SPEC}"]) == before


def test_a_lore_refusal_of_the_status_move_ends_at_stop_blocked_with_its_reason_code_and_changes_nothing(
    slice_world, lore
):
    at_closed_stop(slice_world, lore)
    lore.inject(lambda argv, stdin: argv[:3] == ["record", "update", PARENT] and "--status" in argv,
                stderr="lore: refused\nreason-code: status-not-allowed\n")
    before = revisions(lore, [PARENT, f"spec/{SPEC}"])

    answer(slice_world, "confirm")
    blocked = slice_world.next().json

    prepared = json.loads((slice_world.run_root() / "prepare-result.json").read_text())
    assert (blocked["step"], prepared["fields"]["reason-code"]) == ("stop-blocked", ["status-not-allowed"])
    assert "status-not-allowed" in message_of(slice_world, blocked)
    assert revisions(lore, [PARENT, f"spec/{SPEC}"]) == before


def test_a_parent_that_is_not_a_slice_parent_of_the_spec_is_refused_and_not_dropped(slice_world, lore):
    at_closed_stop(slice_world, lore)
    path = slice_world.run_root() / "prepare-result.json"
    doc = json.loads(path.read_text())
    stray = seed_task(lore, "stray task", "**Value claim:** x.\n", "done", "some-other-spec", labels=())
    doc["fields"]["parent"] = [stray]
    path.write_text(json.dumps(doc))
    before = revisions(lore, [stray])

    code, out, err = run_rebuild(slice_world, lore)

    assert code == 0 and '"outcome": "refused"' in out
    prepared = json.loads(path.read_text())
    assert prepared["fields"]["reason-code"] == ["not-a-done-slice-parent"]
    assert revisions(lore, [stray]) == before


def test_a_stored_branch_that_is_not_the_parents_branch_label_is_refused_and_nothing_is_written(slice_world, lore):
    at_closed_stop(slice_world, lore)
    path = slice_world.run_root() / "prepare-result.json"
    doc = json.loads(path.read_text())
    doc["fields"]["branch"] = ["slice/another-branch"]
    path.write_text(json.dumps(doc))
    slice_world.stub.forge.answers["slice/another-branch"] = [cap("closed")]
    before = revisions(lore, [PARENT, f"spec/{SPEC}"])

    code, out, _ = run_rebuild(slice_world, lore)

    assert code == 0 and '"outcome": "refused"' in out
    assert json.loads(path.read_text())["fields"]["reason-code"] == ["branch-label-changed"]
    assert revisions(lore, [PARENT, f"spec/{SPEC}"]) == before


def test_a_stored_result_that_is_a_symlink_is_not_followed_by_the_rebuild(slice_world, lore, tmp_path):
    at_closed_stop(slice_world, lore)
    path = slice_world.run_root() / "prepare-result.json"
    elsewhere = tmp_path / "elsewhere-result.json"
    elsewhere.write_text(path.read_text())
    path.unlink()
    path.symlink_to(elsewhere)
    before = revisions(lore, [PARENT, f"spec/{SPEC}"])

    code, out, err = run_rebuild(slice_world, lore)

    assert code == 2 and "reason-code: result-missing" in err
    assert revisions(lore, [PARENT, f"spec/{SPEC}"]) == before


def test_a_parent_whose_revision_moved_after_it_was_read_is_refused_as_changed_and_not_dropped(slice_world, lore):
    at_closed_stop(slice_world, lore)

    def lore_that_reported_an_older_revision(argv, stdin=None):
        done = lore(argv, stdin)
        if argv[:3] == ["record", "show", "--json"] and PARENT in argv:
            doc = json.loads(done.stdout)
            doc["revision"] = "0" * 64
            return subprocess.CompletedProcess(argv, 0, json.dumps(doc), "")
        return done

    code, out, _ = run_rebuild(slice_world, lore_that_reported_an_older_revision)

    assert code == 0 and '"outcome": "refused"' in out
    assert json.loads((slice_world.run_root() / "prepare-result.json").read_text())["fields"]["reason-code"] == [
        "parent-changed"]
    assert sidecar_of(lore)["status"] == "done"


def test_the_drop_note_names_the_repo_and_number_and_is_scrubbed_of_credential_shaped_text():
    clean = slice_steps.rebuild_note("acme/widgets", 15306)
    scrubbed = slice_steps.rebuild_note("owner/AKIAIABCDEFGHIJKLMNO", 7)

    assert clean == "pull request acme/widgets#15306 was closed without merge"
    assert "AKIAIABCDEFGHIJKLMNO" not in scrubbed and "[redacted]" in scrubbed
