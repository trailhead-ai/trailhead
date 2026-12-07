"""plan_prepare.py and plan_steps.py: the plan step file's preparation, run over a vault seeded through the
in-process LoreRunner, and the shipped step file's routing of every outcome the adapter can print.

The outcome is the `outcome:` line on stdout (exit 0); only a script that could not run exits 2. A run is keyed on
the slice parent's task name, which the engine hands every script step as `--spec`.
"""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from _lore_runner import LoreRunner
from test_run_dir import env_for, make_repo
from test_run_engine import AGENTS, Stub, World, hermetic  # noqa: F401
from test_plan_shape import GOOD
from test_spec_parts import ENTRY, revisions, seed_spec, seed_task, spec_body

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import plan_prepare  # noqa: E402
import plan_steps  # noqa: E402
import run_dir  # noqa: E402
import steps  # noqa: E402

STEP_FILE = SCRIPTS.parent / "skills" / "plan" / "steps.json"
SPEC = "the-spec"
PARENT = "plan-the-first-thing"
TITLE = "Plan the first thing"
CLAIM = "you can do the first thing."
BODY = f"**Value claim:** {CLAIM}\n\n**Covers:** AC1\n\n**Partially covers:** AC3\n"
OWN_FOLD = ENTRY.replace("status: open", f"status: folded into task/{PARENT}")
PLAN_SECTIONS = "\n## Plan\n\n**Goal:** the plan.\n\n## Council Review\n\n*Reviewed at:* 2026-12-07T20:10:29Z\n"


@pytest.fixture
def lore(tmp_path):
    return LoreRunner(tmp_path / "lore")


def seed_parent(lore, body=BODY, status="open", labels=("craft/slice-parent=",), spec=SPEC):
    return seed_task(lore, TITLE, body, status, spec, labels=labels)


def seed_child(lore, title):
    done = lore(["record", "create", "--kind", "task", "--title", title, "--status", "open", "--parent", PARENT],
                "**Delivers:** x\n")
    assert done.returncode == 0, done.stderr
    return done.stdout.splitlines()[0]


def prepare(lore, capsys, tmp_path, *, parent=PARENT, repo=None, gather=False):
    out_dir = tmp_path / "out"
    out_dir.mkdir(exist_ok=True)
    argv = [f"--parent={parent}", "--dir", str(out_dir)]
    if gather:
        argv.append("--gather")
    if repo:
        argv += ["--repo", str(repo)]
    rc = plan_prepare.main(argv, runner=lore)
    captured = capsys.readouterr()
    fields: dict[str, list[str]] = {}
    for line in captured.out.splitlines():
        key, _, value = line.partition(": ")
        fields.setdefault(key, []).append(value)
    return rc, fields, captured.err, out_dir


def gathered(lore, capsys, tmp_path):
    """What the run does on the design route: prepare, then (after the scout) gather. Returns gather's result."""
    prepare(lore, capsys, tmp_path)
    return prepare(lore, capsys, tmp_path, gather=True)


def inputs_of(out_dir) -> dict:
    return json.loads((out_dir / "plan-inputs.json").read_text())


def spec_followups(lore) -> str:
    return json.loads(lore(["record", "show", "--json", f"spec/{SPEC}"]).stdout)["body"]


# -- refusals: each its own reason-code, and nothing written ----------------------------------------------------


def seed_without_the_label(lore):
    seed_spec(lore, SPEC, spec_body())
    return [seed_parent(lore, labels=())]


def seed_done_parent(lore):
    seed_spec(lore, SPEC, spec_body())
    return [seed_parent(lore, status="done")]


def seed_draft_spec(lore):
    seed_spec(lore, SPEC, spec_body(), status="draft")
    return [seed_parent(lore)]


def seed_unsafe_spec_link(lore):
    return [seed_parent(lore, spec="-flag")]


def seed_no_spec_link(lore):
    seed_spec(lore, SPEC, spec_body())
    done = lore(["record", "create", "--kind", "task", "--title", TITLE, "--status", "open", "--label",
                 "craft/slice-parent="], BODY)
    assert done.returncode == 0, done.stderr
    return [done.stdout.splitlines()[0]]


def seed_a_covered_criterion_the_spec_lacks(lore):
    seed_spec(lore, SPEC, spec_body())
    return [seed_parent(lore, body=BODY.replace("AC1", "AC9"))]


REFUSALS = [
    (seed_without_the_label, "not-a-slice-parent"),
    (seed_done_parent, "status-not-open"),
    (seed_draft_spec, "spec-not-ready"),
    (seed_unsafe_spec_link, "invalid-name"),
    (seed_no_spec_link, "spec-link-missing"),
    (seed_a_covered_criterion_the_spec_lacks, "criterion-not-found"),
]


@pytest.mark.parametrize("seed, code", REFUSALS, ids=[r[1] for r in REFUSALS])
def test_a_parent_that_cannot_be_planned_is_refused_with_its_own_code_and_no_inputs_file(
    seed, code, lore, capsys, tmp_path
):
    ids = seed(lore)
    before = revisions(lore, ids)

    rc, fields, err, out_dir = prepare(lore, capsys, tmp_path)

    assert (rc, fields["outcome"], fields["reason-code"]) == (0, ["refused"], [code]), err
    assert fields["remedy"]
    assert list(out_dir.iterdir()) == []
    assert revisions(lore, ids) == before


@pytest.mark.parametrize("parent", ["-flag", "a/../b", "has space"])
def test_a_parent_name_failing_the_safe_shape_is_refused_before_any_lore_call(parent, lore, capsys, tmp_path):
    rc, fields, _, _ = prepare(lore, capsys, tmp_path, parent=f"{parent}")

    assert (rc, fields["outcome"], fields["reason-code"]) == (0, ["refused"], ["invalid-name"])
    assert lore.calls == []


def test_a_spec_link_failing_the_safe_shape_is_refused_as_the_links_fault_and_its_name_reaches_no_lore_command(
    lore, capsys, tmp_path
):
    seed_parent(lore, spec="-flag")
    before = len(lore.calls)

    rc, fields, _, _ = prepare(lore, capsys, tmp_path)

    assert (rc, fields["reason-code"]) == (0, ["invalid-name"])
    assert "spec link" in fields["remedy"][0]
    assert [a for a, _ in lore.calls[before:] if any("-flag" in part for part in a)] == []


def test_a_parent_that_does_not_exist_is_refused(lore, capsys, tmp_path):
    rc, fields, _, _ = prepare(lore, capsys, tmp_path, parent="no-such-parent")

    assert (rc, fields["outcome"], fields["reason-code"]) == (0, ["refused"], ["parent-not-found"])


# -- the inputs file --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "covers, expected",
    [("AC1", {"AC1": "First thing works."}),
     ("AC2, AC3", {"AC2": "Second thing works.", "AC3": "Third thing works."})],
    ids=["one", "two"],
)
def test_the_inputs_file_holds_the_covered_criteria_in_their_own_words_for_exactly_the_covers_line(
    covers, expected, lore, capsys, tmp_path
):
    seed_spec(lore, SPEC, spec_body())
    seed_parent(lore, body=f"**Value claim:** {CLAIM}\n\n**Covers:** {covers}\n")

    rc, fields, err, out_dir = gathered(lore, capsys, tmp_path)

    doc = inputs_of(out_dir)
    assert (rc, fields["outcome"], fields["inputs"]) == (0, ["gathered"], [str(out_dir / "plan-inputs.json")]), err
    assert doc["criteria"] == expected
    assert doc["covers"] == list(expected)


def test_the_inputs_file_carries_the_parents_claim_coverage_states_and_the_specs_open_questions(
    lore, capsys, tmp_path
):
    seed_spec(lore, SPEC, spec_body(questions="- Which store holds it?"))
    seed_parent(lore, body=BODY + "\n## Enumerated states\n\n- empty\n- full\n")

    _, _, err, out_dir = gathered(lore, capsys, tmp_path)

    doc = inputs_of(out_dir)
    assert (doc["parent"], doc["title"], doc["spec"], doc["value_claim"]) == (PARENT, TITLE, SPEC, CLAIM), err
    assert (doc["covers"], doc["partial_covers"]) == (["AC1"], ["AC3"])
    assert doc["enumerated_states"] == "- empty\n- full"
    assert doc["open_questions"] == "- Which store holds it?"


def test_the_inputs_file_is_private_and_holds_only_the_documented_keys(lore, capsys, tmp_path):
    seed_spec(lore, SPEC, spec_body())
    seed_parent(lore)

    _, _, _, out_dir = gathered(lore, capsys, tmp_path)

    path = out_dir / "plan-inputs.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert sorted(inputs_of(out_dir)) == sorted(plan_prepare.INPUT_KEYS)


def test_the_spec_body_itself_is_never_copied_into_the_inputs_file(lore, capsys, tmp_path):
    seed_spec(lore, SPEC, spec_body() + "\n## Non-Goals\n\nUNIQUE-NON-GOAL-WORDS\n")
    seed_parent(lore)

    _, _, _, out_dir = gathered(lore, capsys, tmp_path)

    assert "UNIQUE-NON-GOAL-WORDS" not in (out_dir / "plan-inputs.json").read_text()


def test_the_design_route_writes_only_the_scouts_inputs_holding_the_title_and_value_claim(lore, capsys, tmp_path):
    seed_spec(lore, SPEC, spec_body(questions="- Which store holds it?"))
    seed_parent(lore, body=BODY + "\n## Enumerated states\n\n- empty\n")

    rc, fields, err, out_dir = prepare(lore, capsys, tmp_path)

    path = out_dir / "prior-art-inputs.json"
    assert (rc, fields["outcome"], fields["inputs"]) == (0, ["design"], [str(path)]), err
    assert sorted(p.name for p in out_dir.iterdir()) == ["prior-art-inputs.json"]
    assert json.loads(path.read_text()) == {"title": TITLE, "value_claim": CLAIM}
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


@pytest.mark.parametrize("mark", ["craft/plan-awaiting-approval=", "craft/plan-council-pending="])
def test_a_resumed_route_runs_no_scout_so_it_writes_the_inputs_file_and_no_scout_file(mark, lore, capsys, tmp_path):
    seed_spec(lore, SPEC, spec_body())
    seed_parent(lore, body=BODY + PLAN_SECTIONS, labels=("craft/slice-parent=", mark))

    _, _, _, out_dir = prepare(lore, capsys, tmp_path)

    assert sorted(p.name for p in out_dir.iterdir()) == ["plan-inputs.json"]


def test_gather_refuses_a_parent_that_cannot_be_planned_and_writes_nothing(lore, capsys, tmp_path):
    seed_spec(lore, SPEC, spec_body(), status="draft")
    seed_parent(lore)

    rc, fields, _, out_dir = prepare(lore, capsys, tmp_path, gather=True)

    assert (rc, fields["outcome"], fields["reason-code"]) == (0, ["refused"], ["spec-not-ready"])
    assert list(out_dir.iterdir()) == []


# -- the migration bar and the maturity calibration -------------------------------------------------------------


@pytest.mark.parametrize(
    "stamp, level, suppressed",
    [("", "production", False), ("\n## Maturity\n\n- trailhead: early\n", "early", False),
     ("\n## Maturity\n\n- trailhead: prototype\n", "prototype", True)],
    ids=["no-stamp-production", "early", "prototype"],
)
def test_the_migration_bar_is_carried_as_suppressed_only_when_its_whole_token_says_so(
    stamp, level, suppressed, lore, capsys, tmp_path
):
    seed_spec(lore, SPEC, spec_body() + stamp)
    seed_parent(lore)

    _, _, err, out_dir = gathered(lore, capsys, tmp_path)

    bar = inputs_of(out_dir)["migration_bar"]
    assert (bar["level"], bar["suppressed"]) == (level, suppressed), err
    assert f"— {'' if suppressed else 'not-'}suppressed: migration and backfill" in bar["block"]


def test_the_maturity_calibration_block_is_the_one_maturity_bars_renders_for_the_specs_stamp(lore, capsys, tmp_path):
    seed_spec(lore, SPEC, spec_body() + "\n## Maturity\n\n- trailhead: prototype\n")
    seed_parent(lore)

    _, _, err, out_dir = gathered(lore, capsys, tmp_path)

    block = inputs_of(out_dir)["maturity"]
    assert (block["level"], block["basis"]) == ("prototype", "stamp"), err
    assert block["block"].startswith("maturity: prototype (basis: stamp)")


def test_a_stamp_that_cannot_be_read_refuses_with_the_renderers_code(lore, capsys, tmp_path):
    seed_spec(lore, SPEC, spec_body() + "\n## Maturity\n\n- trailhead prototype\n")
    seed_parent(lore)

    rc, fields, _, out_dir = prepare(lore, capsys, tmp_path)

    assert (rc, fields["outcome"]) == (0, ["refused"])
    assert fields["reason-code"] and list(out_dir.iterdir()) == []


# -- the lore hits ----------------------------------------------------------------------------------------------


def test_lesson_decision_and_dropped_task_hits_for_the_titles_terms_are_listed_and_nothing_else(
    lore, capsys, tmp_path
):
    seed_spec(lore, SPEC, spec_body())
    seed_parent(lore)
    for kind, title, status in (("lesson", "Plan carefully", "active"), ("decision", "First thing decided", "active"),
                                ("task", "Plan an earlier try", "dropped"), ("task", "Plan a live one", "open"),
                                ("lesson", "Unrelated words", "active")):
        done = lore(["record", "create", "--kind", kind, "--title", title, "--status", status], "body\n")
        assert done.returncode == 0, done.stderr

    _, _, err, out_dir = gathered(lore, capsys, tmp_path)

    hits = inputs_of(out_dir)["hits"]
    assert {k: sorted(h["id"] for h in v) for k, v in hits.items()} == {
        "lessons": ["lesson/plan-carefully"],
        "decisions": ["decision/first-thing-decided"],
        "dropped_tasks": ["task/plan-an-earlier-try"],
    }, err
    assert hits["lessons"][0]["title"] == "Plan carefully"


def test_a_failed_hit_search_is_a_refusal_not_an_absence_of_hits(lore, capsys, tmp_path):
    seed_spec(lore, SPEC, spec_body())
    seed_parent(lore)
    lore.inject(["search"], returncode=1, stderr="boom")

    rc, fields, _, out_dir = prepare(lore, capsys, tmp_path)

    assert (rc, fields["outcome"], fields["reason-code"]) == (0, ["refused"], ["search-failed"])
    assert list(out_dir.iterdir()) == []


# -- the folds --------------------------------------------------------------------------------------------------


def test_an_open_entry_the_parent_names_on_its_folds_line_is_folded_into_the_parent(lore, capsys, tmp_path):
    seed_spec(lore, SPEC, spec_body(followups=ENTRY))
    seed_parent(lore, body=BODY + f"\n**Folds:** spec/{SPEC}#F1\n")

    rc, fields, err, out_dir = prepare(lore, capsys, tmp_path)

    assert (rc, fields["outcome"], fields["folded"]) == (0, ["design"], ["F1"]), err
    assert f"status: folded into task/{PARENT}" in spec_followups(lore)
    prepare(lore, capsys, tmp_path, gather=True)
    assert "A deferred cleanup" in inputs_of(out_dir)["folded_entries"]


def test_an_entry_already_folded_into_the_parent_is_left_alone(lore, capsys, tmp_path):
    seed_spec(lore, SPEC, spec_body(followups=OWN_FOLD))
    seed_parent(lore, body=BODY + f"\n**Folds:** spec/{SPEC}#F1\n")
    before = revisions(lore, [f"spec/{SPEC}"])

    rc, fields, err, out_dir = prepare(lore, capsys, tmp_path)

    assert (rc, fields["outcome"], "folded" in fields, "fold-failed" in fields) == (0, ["design"], False, False), err
    assert revisions(lore, [f"spec/{SPEC}"]) == before
    assert [a for a, _ in lore.calls if a[:2] == ["record", "update"]] == []
    prepare(lore, capsys, tmp_path, gather=True)
    assert "A deferred cleanup" in inputs_of(out_dir)["folded_entries"]


def test_a_folds_line_naming_another_spec_or_a_malformed_id_folds_nothing(lore, capsys, tmp_path):
    seed_spec(lore, SPEC, spec_body(followups=ENTRY))
    seed_parent(lore, body=BODY + f"\n**Folds:** spec/other-spec#F1, spec/{SPEC}#F1x\n")
    before = revisions(lore, [f"spec/{SPEC}"])

    rc, fields, err, _ = prepare(lore, capsys, tmp_path)

    assert (rc, fields["outcome"]) == (0, ["design"]), err
    assert revisions(lore, [f"spec/{SPEC}"]) == before


def test_a_failed_fold_is_reported_and_preparation_still_finishes(lore, capsys, tmp_path):
    seed_spec(lore, SPEC, spec_body(followups=ENTRY))
    seed_parent(lore, body=BODY + f"\n**Folds:** spec/{SPEC}#F1\n")
    lore.inject(["record", "update"], stderr="boom")

    rc, fields, err, out_dir = prepare(lore, capsys, tmp_path)

    assert (rc, fields["outcome"], "folded" in fields) == (0, ["design"], False), err
    assert fields["fold-failed"] == ["write-failed"]
    assert fields["fold-entries"] == ["F1"]
    assert (out_dir / "prior-art-inputs.json").is_file()


# -- the marks, and a parent that is already planned ------------------------------------------------------------


MARKS = [
    ((), "design"),
    (("craft/plan-awaiting-approval=",), "stop"),
    (("craft/plan-council-pending=",), "pending"),
    (("craft/plan-awaiting-approval=", "craft/plan-council-pending="), "pending"),
]


@pytest.mark.parametrize("marks, outcome", MARKS, ids=[m[1] + str(len(m[0])) for m in MARKS])
def test_the_parents_marks_decide_where_a_resumed_run_goes(marks, outcome, lore, capsys, tmp_path):
    seed_spec(lore, SPEC, spec_body())
    seed_parent(lore, labels=("craft/slice-parent=", *marks))

    rc, fields, err, _ = prepare(lore, capsys, tmp_path)

    assert (rc, fields["outcome"]) == (0, [outcome]), err


@pytest.mark.parametrize("mark, outcome", [("craft/plan-awaiting-approval=", "stop"),
                                           ("craft/plan-council-pending=", "pending")])
def test_a_resumed_run_gets_the_inputs_file_so_a_reviser_can_read_it(mark, outcome, lore, capsys, tmp_path):
    seed_spec(lore, SPEC, spec_body())
    seed_parent(lore, body=BODY + PLAN_SECTIONS, labels=("craft/slice-parent=", mark))

    _, fields, _, out_dir = prepare(lore, capsys, tmp_path)

    assert fields["outcome"] == [outcome]
    assert inputs_of(out_dir)["criteria"] == {"AC1": "First thing works."}


ALREADY_PLANNED = [(True, 0), (False, 2), (True, 2)]


@pytest.mark.parametrize("sections, children", ALREADY_PLANNED, ids=["sections", "children", "both"])
def test_a_parent_with_plan_sections_or_children_and_no_mark_is_refused_naming_execute_and_writes_nothing(
    sections, children, lore, capsys, tmp_path
):
    seed_spec(lore, SPEC, spec_body(followups=ENTRY))
    ids = [seed_parent(lore, body=BODY + f"\n**Folds:** spec/{SPEC}#F1\n" + (PLAN_SECTIONS if sections else ""))]
    ids += [seed_child(lore, f"child {n}") for n in range(children)]
    before = revisions(lore, [f"spec/{SPEC}", *ids])

    rc, fields, err, out_dir = prepare(lore, capsys, tmp_path)

    assert (rc, fields["outcome"], fields["reason-code"]) == (0, ["refused"], ["already-planned"]), err
    assert f"/craft:execute task/{PARENT}" in fields["remedy"][0]
    assert list(out_dir.iterdir()) == []
    assert revisions(lore, [f"spec/{SPEC}", *ids]) == before


def test_the_same_planned_parent_with_the_awaiting_approval_mark_routes_to_the_stop(lore, capsys, tmp_path):
    seed_spec(lore, SPEC, spec_body())
    seed_parent(lore, body=BODY + PLAN_SECTIONS, labels=("craft/slice-parent=", "craft/plan-awaiting-approval="))
    seed_child(lore, "child one")
    seed_child(lore, "child two")

    rc, fields, err, _ = prepare(lore, capsys, tmp_path)

    assert (rc, fields["outcome"]) == (0, ["stop"]), err


# -- the adapter and the shipped step file ----------------------------------------------------------------------


class RealScripts(Stub):
    """The engine's script seam running the real plan adapter in-process, recording the argv each got."""

    def __init__(self, lore, env, root):
        super().__init__()
        self.lore, self.env, self.root = lore, env, root
        self.argvs: list[tuple[str, list[str]]] = []
        self.results: list[dict] = []

    def script(self, path, args):
        name = Path(path).name
        self.argvs.append((name, list(args)))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = {"plan_steps.py": plan_steps.main}[name](list(args), runner=self.lore, env=self.env)
        self.results += [json.loads(p.read_text()) for p in self.root.rglob("prepare-result.json")]
        return subprocess.CompletedProcess([name], code, out.getvalue(), err.getvalue())


@pytest.fixture
def plan_world(tmp_path, capsys, lore):
    vault = tmp_path / "vault"
    vault.mkdir()
    env = env_for(tmp_path)
    world = World(tmp_path, capsys, vault, make_repo(tmp_path / "repo"), env, RealScripts(lore, env, tmp_path), lore)
    world.use(json.loads(STEP_FILE.read_text()))
    return world


def open_plan_run(world, parent=PARENT) -> str:
    code = run_dir.main(
        ["open", "--repo", str(world.repo), "--vault", str(world.vault), "--spec", parent, "--ritual", "plan"],
        env=world.env,
    )
    out = world.capsys.readouterr().out
    assert code == 0
    world.run = next(ln.split(": ", 1)[1] for ln in out.splitlines() if ln.startswith("run: "))
    return world.run


def seed_design(lore):
    seed_spec(lore, SPEC, spec_body())
    seed_parent(lore)


def seed_stop(lore):
    seed_spec(lore, SPEC, spec_body())
    seed_parent(lore, labels=("craft/slice-parent=", "craft/plan-awaiting-approval="))


def seed_pending(lore):
    seed_spec(lore, SPEC, spec_body())
    seed_parent(lore, labels=("craft/slice-parent=", "craft/plan-council-pending="))


def seed_refused(lore):
    seed_spec(lore, SPEC, spec_body(), status="draft")
    seed_parent(lore)


@pytest.mark.parametrize("seed, outcome", [(seed_design, "design"), (seed_stop, "stop"), (seed_pending, "pending"),
                                           (seed_refused, "refused")])
def test_each_prepare_outcome_is_routed_by_the_shipped_step_file_and_stored_for_the_stop(
    seed, outcome, plan_world, lore
):
    seed(lore)
    open_plan_run(plan_world)

    first = plan_world.next().json

    name, argv = plan_world.stub.argvs[0]
    assert name == "plan_steps.py"
    assert argv[:2] == ["--repo", str(plan_world.repo)] and argv[argv.index("--step") + 1] == "prepare"
    assert argv[argv.index("--spec") + 1] == PARENT
    result = plan_world.stub.results[0]
    assert (result["step"], result["outcome"]) == ("prepare", outcome)
    assert first["step"] == steps.load_steps(
        STEP_FILE, agents_dir=AGENTS, harness_names=set())["steps"]["prepare"]["outcomes"][outcome]


def test_a_failed_fold_is_reported_in_the_stored_result_and_the_run_goes_on(plan_world, lore):
    seed_spec(lore, SPEC, spec_body(followups=ENTRY))
    seed_parent(lore, body=BODY + f"\n**Folds:** spec/{SPEC}#F1\n")
    lore.inject(["record", "update"], stderr="boom")
    open_plan_run(plan_world)

    plan_world.next()

    result = plan_world.stub.results[0]
    assert (result["outcome"], result["fields"]["fold-failed"]) == ("design", ["write-failed"])
    assert result["fields"]["fold-entries"] == ["F1"]


def test_the_adapter_refuses_a_run_opened_for_another_parent(plan_world, lore, capsys):
    seed_design(lore)
    run = open_plan_run(plan_world)

    code = plan_steps.main(
        ["--repo", str(plan_world.repo), "--run", run, "--step", "prepare", "--spec", "other-parent",
         "--vault", str(plan_world.vault)],
        runner=lore, env=plan_world.env,
    )

    out = capsys.readouterr()
    assert code == 2 and "reason-code: spec-mismatch" in out.err and '"outcome"' not in out.out


def test_the_adapter_prints_the_outcome_as_the_last_stdout_line(plan_world, lore, capsys):
    seed_stop(lore)
    run = open_plan_run(plan_world)

    code = plan_steps.main(
        ["--repo", str(plan_world.repo), "--run", run, "--step", "prepare", "--spec", f"task/{PARENT}",
         "--vault", str(plan_world.vault)],
        runner=lore, env=plan_world.env,
    )

    out = capsys.readouterr().out
    assert (code, out.splitlines()[-1]) == (0, json.dumps({"outcome": "stop"}))


def test_the_shipped_step_file_loads_and_routes_every_outcome_the_adapter_can_print():
    loaded = steps.load_steps(STEP_FILE, agents_dir=AGENTS, harness_names=set())["steps"]

    adapter_steps = {n: s for n, s in loaded.items() if s["kind"] == "script" and s["script"] == "plan_steps.py"}
    assert set(adapter_steps) <= set(plan_steps.OUTCOMES), "a step the adapter does not know"
    for name, step in adapter_steps.items():
        assert set(plan_steps.OUTCOMES[name]) <= set(step["outcomes"]), f"{name} prints an outcome it does not route"
    assert {"prepare", "gather"} <= set(adapter_steps)
    for step in loaded.values():
        assert set(step["outcomes"].values()) <= set(loaded), f"{step['name']} routes to a step the file lacks"


# -- the design route on the engine: scout, gather, designer ----------------------------------------------------

PLUGIN = AGENTS.parent


def attempt_dir(action) -> Path:
    return Path(action["inputs"]["attempt_dir"])


def worker_returns(world, action, outcome, files):
    for name, content in files.items():
        (attempt_dir(action) / name).write_text(content if isinstance(content, str) else json.dumps(content))
    world.put_report(action, outcome=outcome, files=list(files))
    got = world.returned()
    assert got.code == 0, got.err
    return got


SCOUT_FILE = {"candidates": [{"name": "Kestra", "what": "pause tasks", "fit": "confirms the shape"}]}


def test_the_scout_runs_before_the_inputs_file_exists_and_the_designer_runs_after_it(plan_world, lore):
    seed_design(lore)
    open_plan_run(plan_world)

    scout = plan_world.next().json
    root = Path(scout["inputs"]["run_dir"])
    assert scout["step"] == "prior-art" and scout["agent"] == "prior-art-scout"
    assert {p.name for p in root.iterdir() if p.is_file()} >= {"prior-art-inputs.json"}
    assert not (root / "plan-inputs.json").exists()

    worker_returns(plan_world, scout, "surveyed", {"prior-art.json": SCOUT_FILE})
    designer = plan_world.next().json

    assert designer["step"] == "design" and designer["agent"] == "plan-designer"
    assert set(json.loads((root / "plan-inputs.json").read_text())) == set(plan_prepare.INPUT_KEYS)
    assert [Path(p).name for p in designer["procedure"]] == ["design.md", "slice.md"]


def test_a_designer_that_writes_a_valid_plan_ends_the_design_step(plan_world, lore):
    seed_design(lore)
    open_plan_run(plan_world)
    worker_returns(plan_world, plan_world.next().json, "surveyed", {"prior-art.json": SCOUT_FILE})
    designer = plan_world.next().json
    plan = {**GOOD, "give_backs": [], "tasks": [{**t, "resolves": []} for t in GOOD["tasks"]]}

    worker_returns(plan_world, designer, "designed", {"plan.json": plan})

    assert plan_world.next().json["action"] == "end"


def test_a_plan_with_a_task_lacking_an_extends_line_is_refused_at_the_report_with_the_shape_checks_code(
    plan_world, lore, capsys
):
    seed_design(lore)
    open_plan_run(plan_world)
    worker_returns(plan_world, plan_world.next().json, "surveyed", {"prior-art.json": SCOUT_FILE})
    designer = plan_world.next().json
    tasks = [{**t, "resolves": []} for t in GOOD["tasks"]]
    tasks[0]["test_contract"] = "- checked."
    attempt_dir(designer).joinpath("plan.json").write_text(json.dumps({**GOOD, "give_backs": [], "tasks": tasks}))
    report = {"outcome": "designed", "summary": "Did it.", "decision": None, "files": ["plan.json"], "evidence": []}

    code = run_dir.main(
        ["put", "--repo", str(plan_world.repo), "--vault", str(plan_world.vault), "--run", plan_world.run,
         "--branch", designer["branch"], "--seq", str(designer["seq"]), "--attempt", str(designer["attempt"]),
         "--kind", "report"],
        stdin=io.BytesIO(json.dumps(report).encode()), env=plan_world.env,
    )

    err = capsys.readouterr().err
    assert code != 0 and "reason-code: no-extends-line" in err
    assert not (attempt_dir(designer) / "report.json").exists()


# -- the shipped step file's two new workers ---------------------------------------------------------------------


def shipped_plugin_with(tmp_path, agent, tools):
    """A copy of the plugin's agents and plan procedure files whose `agent` definition holds `tools`."""
    root = tmp_path / "plugin"
    shutil.copytree(PLUGIN / "agents", root / "agents")
    shutil.copytree(PLUGIN / "skills" / "plan" / "steps", root / "skills" / "plan" / "steps")
    (root / "skills" / "_shared").mkdir()
    shutil.copy(PLUGIN / "skills" / "_shared" / "slice.md", root / "skills" / "_shared" / "slice.md")
    path = root / "agents" / f"{agent}.md"
    text = path.read_text()
    path.write_text(text.replace(f"tools: {steps.agent_tools(path) and ', '.join(steps.agent_tools(path))}",
                                 f"tools: {tools}", 1))
    return root


def load_shipped(root):
    return steps.load_steps(STEP_FILE, agents_dir=root / "agents", harness_names=set())


def test_the_design_and_prior_art_steps_load_with_their_agents_and_declared_tools():
    loaded = steps.load_steps(STEP_FILE, agents_dir=AGENTS, harness_names=set())["steps"]

    assert (loaded["design"]["agent"], loaded["design"]["tools"]) == ("plan-designer", ["Read", "Grep", "Glob", "Write"])
    assert (loaded["prior-art"]["agent"], loaded["prior-art"]["tools"]) == (
        "prior-art-scout", ["Read", "WebSearch", "Write"])
    assert steps.agent_tools(AGENTS / "plan-designer.md") == loaded["design"]["tools"]
    assert steps.agent_tools(AGENTS / "prior-art-scout.md") == loaded["prior-art"]["tools"]
    assert loaded["design"]["file_checks"] == {"plan.json": "plan_shape"}
    assert [loaded[n]["outcomes"][o] for n, o in (("prepare", "design"), ("prior-art", "surveyed"),
                                                  ("gather", "gathered"))] == ["prior-art", "gather", "design"]


@pytest.mark.parametrize(
    "agent, added, code",
    [("plan-designer", "Agent", "agent-can-start-agent"), ("plan-designer", "WebSearch", "agent-tool-not-declared"),
     ("plan-designer", "WebFetch", "agent-tool-not-declared"), ("plan-designer", "Bash", "agent-tool-not-declared"),
     ("prior-art-scout", "WebFetch", "agent-tool-not-declared"), ("prior-art-scout", "Grep", "agent-tool-not-declared")],
    ids=["designer-agent", "designer-websearch", "designer-webfetch", "designer-bash", "scout-webfetch", "scout-grep"],
)
def test_an_agent_definition_granted_a_tool_beyond_its_steps_declared_tools_is_refused(agent, added, code, tmp_path):
    current = ", ".join(steps.agent_tools(AGENTS / f"{agent}.md"))
    root = shipped_plugin_with(tmp_path, agent, f"{current}, {added}")

    with pytest.raises(steps.StepFileError) as refused:
        load_shipped(root)

    assert refused.value.code == code and refused.value.field == "agent"
