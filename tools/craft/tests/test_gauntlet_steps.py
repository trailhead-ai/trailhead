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
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from _lore_runner import LoreRunner
from test_gauntlet_prepare import NO_DECISIONS
from test_run_dir import env_for, make_repo
from test_run_engine import AGENTS, Stub, World, hermetic  # noqa: F401
from test_spec_parts import seed_spec, spec_body

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import gauntlet_findings  # noqa: E402
import gauntlet_prepare  # noqa: E402
import gauntlet_render  # noqa: E402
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
        self.publish: dict = {}

    def script(self, path, args):
        name = Path(path).name
        out, err = io.StringIO(), io.StringIO()
        main = {"gauntlet_steps.py": gauntlet_steps.main, "gauntlet_render.py": gauntlet_render.main}[name]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(args), runner=self.lore, env=self.env,
                        **(self.publish if name == "gauntlet_render.py" else {}))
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


REVIEWERS = list(gauntlet_findings.REVIEWERS)


def reviewed(reviewer, findings=None, expect="valid"):
    """A stub reviewer report: the outcome, the files it leaves, and the verdict the engine should give it."""
    found = [{"id": "F1", "source": reviewer, "severity": "Important", "text": f"{reviewer} found a gap"}]
    doc = {"reviewer": reviewer, "findings": found if findings is None else findings, "confidence": "high: read it"}
    return ("reviewed", {"findings.json": doc}, expect)


def judged(failed=()):
    """A stub judge report over the reviewers that reported: the attacker's finding its own design change, every other
    finding in the fine list."""
    change = {
        "heading": "Decide how the leaked value is handled", "kind": "decides",
        "does": "Settles what the tool does with a value it should not print.", "why": "Today the value reaches a log.",
        "options": [{"text": "Redact the value", "cost": "One extra pass", "recommended": True},
                    {"text": "Drop the field", "cost": "Readers lose the field"}],
        "recommendation": "Redact the value.", "reason": "It keeps the field and closes the leak.", "edits": [],
        "findings": [{"id": "attacker:F1", "touches": "decisions"}],
        "reasoning": "A secret reaches a log, and anyone with log access can read it; redacting closes it.",
    }
    doc = {"design_changes": [] if "attacker" in failed else [change],
           "fine": [{"id": f"{name}:F1", "touches": "wording"} for name in REVIEWERS
                    if name != "attacker" and name not in failed]}
    return ("judged", {"judgement.json": doc})


def read_as_recommended(failed=()):
    """A stub answer-reader report: the judge's one design change followed as recommended (none to read when the
    attacker, whose finding makes it, did not report)."""
    settled = [] if "attacker" in failed else [{"change": 1, "settlement": "recommend"}]
    return ("read", {"reading.json": {"question": False, "readings": settled}})


def drafted(edits=(), classes=(), gist="Rewords nothing the review needs."):
    """A stub fine-drafter report: the drafted edits and class proposals, or nothing to change."""
    return ("drafted", {"fine-draft.json": {"gist": gist, "edits": list(edits), "classes": list(classes)}})


DEFAULT_ASIDE = {"criterion": "AC2", "class": "set-aside", "waits_on": "the outside check of the second thing"}
JUDGED_DOC = judged()[1]["judgement.json"]
STUB_REPORTS = {**{name: reviewed(name) for name in REVIEWERS}, "judge": judged(), "read": read_as_recommended(),
                "fine": drafted(classes=[DEFAULT_ASIDE])}
FAILS = ("reviewed", {}, "failed")  # a report that names no findings file: the engine refuses it every time


def failing(*names):
    return {**STUB_REPORTS, **{name: FAILS for name in names}, "judge": judged(names),
            "read": read_as_recommended(names)}


DEFAULT_ANSWER = ("reply", "settle every change as recommended")
CONFIRM_ANSWER = ("approve", "write what is shown")
FINE_ANSWER = ("approve", "accept the fine pass")


def answer_ask(world, action, kind, words):
    """Answer the ask `action` holds with `words` as answer kind `kind`, then let the engine record it."""
    path = world.tmp_path / f"answer-{action['seq']}.txt"
    path.write_text(words, encoding="utf-8")
    done = world.engine("answer", "--kind", kind, "--file", str(path))
    assert done.code == 0, done.err


def walk(world, spec=SPEC, reports=None, limit=80, actions=None, parks=False, answers=None, at_ask=None,
         at_visit=1) -> tuple[dict, list[str]]:
    """Open a gauntlet run for `spec` and drive it to its end: (the end action, the steps the log shows entered, in order).
    A worker step is answered from `reports` (default: every reviewer reports and the judge judges), step name ->
    (outcome, files[, the verdict the engine should give, default valid]); a step with no report fails the walk.
    Every worker action handed out is appended to `actions` when given; with `parks`, a run that parks ends the walk
    there, returning the park action. An ask step is answered from `answers`, step name -> (answer kind, words) or a
    list of them taken in turn (default: DEFAULT_ANSWER); with `at_ask` naming a step, the walk ends at the first ask of
    that step (its `at_visit`th ask when given), returning its ask action with the run still open."""
    reports = STUB_REPORTS if reports is None else reports
    answers = dict(answers or {})
    visits: dict[str, int] = {}
    open_run(world, spec)
    for _ in range(limit):
        action = world.next().json
        if action["action"] == "end" or (parks and action["action"] == "park"):
            return action, [e["step"] for e in world.log("step-entered")]
        if action["action"] == "ask":
            visits[action["step"]] = visits.get(action["step"], 0) + 1
            if action["step"] == at_ask and visits[at_ask] == at_visit:
                return action, [e["step"] for e in world.log("step-entered")]
            fixed = {"confirm": CONFIRM_ANSWER, "fine-stop": FINE_ANSWER}
            given = answers.get(action["step"], fixed.get(action["step"], DEFAULT_ANSWER))
            kind, words = given.pop(0) if isinstance(given, list) else given
            answer_ask(world, action, kind, words)
            continue
        assert action["action"] == "worker" and action["step"] in reports, f"the walk stopped at {action}"
        if actions is not None:
            actions.append(action)
        outcome, files, *expect = reports[action["step"]]
        for name, doc in files.items():
            (Path(action["inputs"]["attempt_dir"]) / name).write_text(json.dumps(doc))
        if expect == ["failed"]:
            body = {"outcome": outcome, "summary": "Did it.", "decision": None, "files": list(files), "evidence": []}
            Path(action["inputs"]["report_file"]).write_text(json.dumps(body), encoding="utf-8")
        else:
            world.put_report(action, outcome=outcome, files=list(files))
        assert world.returned().json["verdict"] == (expect or ["valid"])[0]
    raise AssertionError("the walk did not reach an end")


@pytest.fixture
def collected(monkeypatch):
    """What each collect step returned and the judge inputs file's text as it stood then (a closed run's directory is
    removed)."""
    seen: list[SimpleNamespace] = []
    real = gauntlet_findings.collect

    def collect(run_dir, accepted):
        outcome, fields = real(run_dir, accepted)
        path = run_dir / gauntlet_findings.JUDGE_INPUTS_FILE
        seen.append(SimpleNamespace(outcome=outcome, fields=fields,
                                    judge=json.loads(path.read_text(encoding="utf-8")) if path.exists() else None))
        return outcome, fields

    monkeypatch.setattr(gauntlet_findings, "collect", collect)
    return seen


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
    collect = next(s for s in doc["steps"] if s["name"] == "collect")
    others = [s for s in doc["steps"] if s["name"] in ("number", "fine-inputs", "sift")]
    del prepare["outcomes"]["refused"], collect["outcomes"]["refused"]
    for other in others:
        del other["outcomes"]["refused"]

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
    assert seen == ["prepare", *REVIEWERS, "collect", "judge", "number", "direction", "read", "settle", "confirm",
                    "write", "fine-inputs", "fine", "sift", "fine-stop", "accept", "end"]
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


# -- the reviewer steps ------------------------------------------------------------------------------------------


def reviewer_steps():
    loaded = load()
    return [loaded[name] for name in REVIEWERS]


def test_each_reviewer_is_its_own_single_worker_step_holding_neither_a_shell_nor_the_agent_tool():
    loaded = load()

    for step in reviewer_steps():
        assert step["kind"] == "worker" and step["branches"] is None, step["name"]
        assert step["tools"] and not {"Bash", "Agent"} & set(step["tools"]), step["name"]
    assert not any(s["branches"] for s in loaded.values())


def test_every_agent_a_gauntlet_step_names_is_an_agent_file_holding_neither_a_shell_nor_the_agent_tool():
    named = {s["agent"] for s in json.loads(STEP_FILE.read_text(encoding="utf-8"))["steps"] if s.get("agent")}

    assert {"spec-reviewer", "spec-judge", "spec-answer-reader", "spec-fine-drafter"} <= named
    for agent in sorted(named):
        text = (AGENTS / f"{agent}.md").read_text(encoding="utf-8")
        held = {t.strip() for t in re.search(r"^tools: (.*)$", text, re.MULTILINE).group(1).split(",")}
        assert held and not {"Bash", "Agent"} & held, f"{agent} holds {sorted(held)}"


def test_the_reviewers_are_chained_so_each_routes_to_the_next_on_success_and_on_failure():
    loaded = load()
    order = ["prepare", *REVIEWERS, "collect"]

    for here, after in zip(order[1:-1], order[2:]):
        assert loaded[here]["outcomes"] == {"reviewed": after}, here
        assert loaded[here]["on_failure"] == after, here
    assert loaded["prepare"]["outcomes"]["prepared"] == REVIEWERS[0]
    assert loaded["collect"]["outcomes"] == {"collected": "judge", "refused": "refused"}


@pytest.mark.parametrize("failed", [[], ["attacker"], REVIEWERS[::2]], ids=["none", "attacker", "every-other"])
def test_a_reviewer_that_fails_its_retries_is_named_by_collect_and_the_later_reviewers_still_run(
    gauntlet_world, lore, collected, failed
):
    seed_spec(lore, SPEC, spec_body() + NO_DECISIONS, status="draft")

    end, seen = walk(gauntlet_world, reports=failing(*failed))

    assert seen == ["prepare", *REVIEWERS, "collect", "judge", "number", "direction", "read", "settle", "confirm",
                    "write", "fine-inputs", "fine", "sift", "fine-stop", "accept", "end"]
    assert end["closed"] is True
    assert collected[0].fields["failed"] == failed
    assert collected[0].judge["failed"] == failed
    assert [r["reviewer"] for r in collected[0].judge["reports"]] == [n for n in REVIEWERS if n not in failed]


def test_a_review_where_every_reviewer_failed_refuses_collect_and_writes_no_judge_inputs(gauntlet_world, lore, collected):
    seed_spec(lore, SPEC, spec_body() + NO_DECISIONS, status="draft")

    end, seen = walk(gauntlet_world, reports=failing(*REVIEWERS))

    assert (seen, end["step"]) == (["prepare", *REVIEWERS, "collect", "refused"], "refused")
    assert "reason-code: no-reviewer-reported" in end["message"]
    assert collected[0].judge is None


def test_the_judge_inputs_carry_the_spec_the_gate_lines_and_the_maturity_block_the_prepare_step_wrote(
    gauntlet_world, lore, inputs_written, collected
):
    seed_spec(lore, SPEC, spec_body() + NO_DECISIONS, status="draft")

    walk(gauntlet_world)

    prepared, judge = json.loads(inputs_written[0]), collected[0].judge
    assert set(judge) == set(gauntlet_findings.JUDGE_KEYS)
    assert (judge["spec"], judge["body"], judge["maturity"]) == (prepared["spec"], prepared["body"], prepared["maturity"])
    assert judge["gate_lines"] == prepared["ready_lines"] + prepared["decision_lines"]


BAD_REPORTS = {
    "an-unknown-key": (lambda d: d.update(extra="x"), "bad-keys"),
    "a-finding-with-no-source": (lambda d: d["findings"][0].pop("source"), "no-source"),
    "a-finding-with-no-text": (lambda d: d["findings"][0].pop("text"), "no-text"),
    "a-security-finding-from-the-wrong-lens": (
        lambda d: (d.update(reviewer="builder"), d["findings"][0].update(source="builder", security=True)),
        "security-not-attacker"),
}


@pytest.mark.parametrize("break_it, code", BAD_REPORTS.values(), ids=BAD_REPORTS)
def test_a_findings_file_that_fails_the_check_is_refused_by_the_engine_and_the_worker_is_retried(
    gauntlet_world, lore, collected, break_it, code
):
    seed_spec(lore, SPEC, spec_body() + NO_DECISIONS, status="draft")
    _, files, _ = reviewed("attacker")
    break_it(files["findings.json"])

    walk(gauntlet_world, reports={**STUB_REPORTS, "attacker": ("reviewed", files, "failed"), "judge": judged(["attacker"]),
                           "read": read_as_recommended(["attacker"])})

    verdicts = [e for e in gauntlet_world.log("attempt-verdict") if e["step"] == "attacker"]
    assert {(v["data"]["verdict"], v["data"]["reason"]) for v in verdicts} == {("failed", code)}
    assert {1, 2} <= {v["attempt"] for v in verdicts}
    assert "attacker" in collected[0].fields["failed"]
