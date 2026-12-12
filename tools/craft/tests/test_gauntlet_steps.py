"""gauntlet_steps.py and the shipped gauntlet step file: the spec review run, walked through the real engine.

The shared step-file test below holds unedited at every task that adds a step to the file: it reads the adapter's
OUTCOMES from the module and the step file through the real loader. `walk` is the helper later tasks extend with
the stub reports of the steps they add; a step the file gains that is a worker is played from `reports`.
"""

from __future__ import annotations

import contextlib
import copy
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest
from _lore_runner import LoreRunner
from test_gauntlet_prepare import NO_DECISIONS
from test_run_dir import env_for, make_repo
from test_run_engine import AGENTS, Stub, World, hermetic  # noqa: F401
from test_spec_parts import seed_spec, spec_body

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import gauntlet_prepare  # noqa: E402
import gauntlet_steps  # noqa: E402
import run_dir  # noqa: E402
import steps  # noqa: E402

STEP_FILE = SCRIPTS.parent / "skills" / "gauntlet" / "steps.json"
SPEC = "the-spec"


@pytest.fixture
def lore(tmp_path):
    return LoreRunner(tmp_path / "lore")


class GauntletScripts(Stub):
    """The engine's script seam running the real gauntlet adapter in-process."""

    def __init__(self, lore, env):
        super().__init__()
        self.lore, self.env = lore, env

    def script(self, path, args):
        name = Path(path).name
        out, err = io.StringIO(), io.StringIO()
        main = {"gauntlet_steps.py": gauntlet_steps.main}[name]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(args), runner=self.lore, env=self.env)
        return subprocess.CompletedProcess([name], code, out.getvalue(), err.getvalue())


@pytest.fixture
def inputs_written(monkeypatch):
    """The inputs file's text as it stood when each prepare step finished (a closed run's directory is removed)."""
    seen: list[str | None] = []
    real = gauntlet_prepare.prepare

    def prepare(runner, args, out_dir):
        done = real(runner, args, out_dir)
        path = out_dir / gauntlet_prepare.INPUTS_FILE
        seen.append(path.read_text(encoding="utf-8") if path.exists() else None)
        return done

    monkeypatch.setattr(gauntlet_prepare, "prepare", prepare)
    return seen


@pytest.fixture
def gauntlet_world(tmp_path, capsys, lore):
    vault = tmp_path / "vault"
    vault.mkdir()
    env = env_for(tmp_path)
    world = World(tmp_path, capsys, vault, make_repo(tmp_path / "repo"), env, GauntletScripts(lore, env), lore)
    world.use(json.loads(STEP_FILE.read_text()))
    return world


def open_run(world, spec=SPEC) -> str:
    code = run_dir.main(
        ["open", "--repo", str(world.repo), "--vault", str(world.vault), "--spec", spec, "--ritual", "gauntlet"],
        env=world.env,
    )
    out = world.capsys.readouterr().out
    assert code == 0
    world.run = next(ln.split(": ", 1)[1] for ln in out.splitlines() if ln.startswith("run: "))
    world.last_run_dir = world.run_root()
    return world.run


def walk(world, spec=SPEC, reports=None, limit=30) -> tuple[dict, list[str]]:
    """Open a gauntlet run for `spec` and drive it to its end: (the end action, the steps the log shows entered, in order).
    A worker step is answered from `reports`, step name -> (outcome, files); a step with no report fails the walk."""
    reports = reports or {}
    open_run(world, spec)
    seen: list[str] = []
    for _ in range(limit):
        action = world.next().json
        if action["action"] == "end":
            return action, [e["step"] for e in world.log("step-entered")]
        seen.append(action["step"])
        assert action["action"] == "worker" and action["step"] in reports, f"the walk stopped at {action}"
        outcome, files = reports[action["step"]]
        for name, doc in files.items():
            (Path(action["inputs"]["attempt_dir"]) / name).write_text(json.dumps(doc))
        world.put_report(action, outcome=outcome, files=list(files))
        assert world.returned().json["verdict"] == "valid"
    raise AssertionError("the walk did not reach an end")


def load(doc=None, tmp_path=None):
    if doc is None:
        return steps.load_steps(STEP_FILE, agents_dir=AGENTS, harness_names=set())["steps"]
    path = tmp_path / "steps.json"
    path.write_text(json.dumps(doc))
    return steps.load_steps(path, agents_dir=AGENTS, harness_names=set())["steps"]


# -- the shipped step file -------------------------------------------------------------------------------------


def test_the_shipped_gauntlet_step_file_loads_and_routes_every_outcome_the_adapter_can_print():
    loaded = load()

    adapter_steps = {n: s for n, s in loaded.items() if s["kind"] == "script" and s["script"] == "gauntlet_steps.py"}
    assert set(adapter_steps) == set(gauntlet_steps.OUTCOMES), "a step the adapter does not know, or one it lacks"
    for name, step in adapter_steps.items():
        assert set(gauntlet_steps.OUTCOMES[name]) <= set(step["outcomes"]), f"{name} prints an outcome it does not route"
    for step in loaded.values():
        assert set(step["outcomes"].values()) <= set(loaded), f"{step['name']} routes to a step the file lacks"


def test_a_step_file_missing_an_outcome_the_adapter_prints_is_refused_by_the_loader(tmp_path):
    doc = json.loads(STEP_FILE.read_text())
    prepare = next(s for s in doc["steps"] if s["name"] == "prepare")
    del prepare["outcomes"]["refused"]

    with pytest.raises(steps.StepFileError) as refused:
        load(doc, tmp_path)

    assert refused.value.code == "unreachable-step"


def test_a_step_added_that_nothing_reaches_is_refused_by_the_loader(tmp_path):
    doc = copy.deepcopy(json.loads(STEP_FILE.read_text()))
    doc["steps"].append({"name": "orphan", "kind": "end"})

    with pytest.raises(steps.StepFileError) as refused:
        load(doc, tmp_path)

    assert (refused.value.code, refused.value.step) == ("unreachable-step", "orphan")


# -- the walk --------------------------------------------------------------------------------------------------


def test_a_prepared_spec_reaches_an_end_step_after_the_run_opens_at_prepare(gauntlet_world, lore, inputs_written):
    seed_spec(lore, SPEC, spec_body() + NO_DECISIONS, status="draft")

    end, seen = walk(gauntlet_world)

    assert end["closed"] is True
    assert seen == ["prepare", "unbuilt"]
    assert json.loads(inputs_written[0])["spec"] == SPEC
    assert "reason-code" not in end["message"]


def test_the_maturity_of_the_runs_own_repository_reaches_the_inputs_file(gauntlet_world, lore, inputs_written):
    (gauntlet_world.repo / "CLAUDE.md").write_text("## Project Maturity\n\nprototype\n", encoding="utf-8")
    seed_spec(lore, SPEC, spec_body() + NO_DECISIONS, status="draft")

    walk(gauntlet_world)

    assert json.loads(inputs_written[0])["maturity"]["level"] == "prototype"


def test_a_refused_spec_reaches_the_refusal_end_saying_why_and_writes_no_inputs(gauntlet_world, lore, inputs_written):
    seed_spec(lore, SPEC, spec_body() + NO_DECISIONS, status="ready")

    end, seen = walk(gauntlet_world)

    assert (seen, end["step"]) == (["prepare", "refused"], "refused")
    assert "reason-code: status-not-draft" in end["message"]
    assert inputs_written == [None]


def test_a_script_step_run_for_another_spec_than_the_runs_is_refused(gauntlet_world, lore, capsys):
    seed_spec(lore, SPEC, spec_body() + NO_DECISIONS, status="draft")
    open_run(gauntlet_world)

    code = gauntlet_steps.main(
        ["--repo", str(gauntlet_world.repo), "--run", gauntlet_world.run, "--step", "prepare", "--spec", "other",
         "--vault", str(gauntlet_world.vault)],
        runner=lore, env=gauntlet_world.env,
    )

    assert code == 2
    assert "reason-code: spec-mismatch" in capsys.readouterr().err
