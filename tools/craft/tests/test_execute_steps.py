"""execute_steps.py entry: the first step of the attended execute ritual, run over a vault seeded through the
in-process LoreRunner and a run opened by run_dir.py.

The adapter prints `key: value` lines and ends its stdout with the `{"outcome": O}` JSON line the engine reads.
A refusal is an outcome (exit 0) with a `reason-code` field and writes nothing to the records; only a script that
could not run exits 2.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from _lore_runner import LoreRunner
from test_run_dir import env_for, make_repo
from test_run_engine import hermetic  # noqa: F401  (fixture)
from trailhead.tests._git_support import hermetic_git_env  # noqa: F401  (fixture)

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import execute_steps  # noqa: E402
import run_dir  # noqa: E402

PLAN = "build-the-thing"
BODY = "**Value claim:** you can build the thing.\n"


@pytest.fixture
def lore(tmp_path):
    return LoreRunner(tmp_path / "lore")


class Counting:
    """A lore runner that counts the calls it forwards."""

    def __init__(self, inner):
        self.inner, self.calls = inner, []

    def __call__(self, argv, stdin=None):
        self.calls.append(list(argv))
        return self.inner(argv, stdin)


class World:
    def __init__(self, tmp_path, capsys, lore):
        self.capsys, self.lore = capsys, lore
        self.vault = tmp_path / "vault"
        self.vault.mkdir()
        self.repo = make_repo(tmp_path / "repo")
        self.env = env_for(tmp_path)
        self.run = ""

    def open(self, spec=PLAN):
        code = run_dir.main(["open", "--repo", str(self.repo), "--vault", str(self.vault), "--spec", spec,
                             "--ritual", "execute"], env=self.env)
        out = self.capsys.readouterr().out
        assert code == 0
        self.run = next(ln.split(": ", 1)[1] for ln in out.splitlines() if ln.startswith("run: "))

    def entry(self, spec=PLAN, runner=None):
        code = execute_steps.main(["--repo", str(self.repo), "--run", self.run, "--step", "entry", "--spec", spec,
                                   "--vault", str(self.vault)], runner=runner or self.lore, env=self.env)
        out = self.capsys.readouterr()
        return code, Entry(out.out), out.err

    def result(self, step="entry"):
        found = list(self.vault.parent.rglob(f"{step}-result.json"))
        assert len(found) == 1, found
        return json.loads(found[0].read_text())


class Entry:
    def __init__(self, out):
        self.lines = out.splitlines()
        self.fields: dict[str, list[str]] = {}
        for line in self.lines:
            key, sep, value = line.partition(": ")
            if sep and not line.startswith("{"):
                self.fields.setdefault(key, []).append(value)
        self.last = json.loads(self.lines[-1]) if self.lines else None


@pytest.fixture
def world(tmp_path, capsys, lore, hermetic):  # noqa: F811
    return World(tmp_path, capsys, lore)


def make(lore, name, status="open", labels=(), parent=None, depends_on=(), body="**Delivers:** x\n"):
    argv = ["record", "create", "--kind", "task", "--title", name, "--status", status]
    for label in labels:
        argv += ["--label", label]
    if parent:
        argv += ["--parent", parent]
    for dep in depends_on:
        argv += ["--depends-on", dep]
    done = lore(argv, body)
    assert done.returncode == 0, done.stderr


def plan(lore, status="ready", labels=("craft/slice-parent=",), kids=("open", "open"), body=BODY, name=PLAN):
    make(lore, name, status, labels, body=body)
    for i, kid in enumerate(kids):
        make(lore, f"{name}-kid-{i + 1}", kid, parent=name)


def state(lore):
    out = {}
    for rid in ("task/" + PLAN, *(f"task/{PLAN}-kid-{i}" for i in (1, 2, 3))):
        done = lore(["record", "show", "--json", rid])
        if done.returncode == 0:
            out[rid] = json.loads(done.stdout)
    return out


def seed_awaiting(lore):
    plan(lore, labels=("craft/slice-parent=", "craft/plan-awaiting-approval="))


def seed_pending(lore):
    plan(lore, labels=("craft/slice-parent=", "craft/plan-council-pending="))


def seed_push_failed(lore):
    plan(lore, status="in-progress", labels=("craft/slice-parent=", f"craft/branch={PLAN}", "craft/push=failed"))


def seed_blocked(lore):
    plan(lore, status="blocked")


def seed_done(lore):
    plan(lore, status="done", kids=("done", "done"))


def seed_dropped(lore):
    plan(lore, status="dropped")


def seed_superseded(lore):
    plan(lore)
    make(lore, "the-successor", "open")
    done = lore(["record", "supersede", f"task/{PLAN}", "--by", "task/the-successor"])
    assert done.returncode == 0, done.stderr


def seed_sub_plan_root(lore):
    make(lore, "the-top", "in-progress", ("craft/slice-parent=",))
    make(lore, PLAN, "ready", ("craft/slice-parent=",), parent="the-top")
    make(lore, f"{PLAN}-kid-1", "open", parent=PLAN)


def seed_ambiguous_parent_edge(lore):
    make(lore, "the-top", "in-progress", ("craft/slice-parent=",))
    make(lore, PLAN, "ready", parent="the-top")


def seed_childless_slice(lore):
    plan(lore, kids=())


def seed_unclaimed_in_progress_without_children(lore):
    plan(lore, status="in-progress", labels=(), kids=())


def seed_standalone_with_unfinished_dependency(lore):
    make(lore, "the-dependency", "open")
    make(lore, PLAN, "ready", depends_on=("the-dependency",))


def seed_branch_label_for_another_task(lore):
    plan(lore, status="in-progress", labels=("craft/slice-parent=", "craft/branch=some-other-branch"))


REFUSALS = [
    (seed_awaiting, "plan-awaiting-approval"),
    (seed_pending, "plan-council-pending"),
    (seed_push_failed, "push-failed"),
    (seed_blocked, "blocked"),
    (seed_done, "already-built"),
    (seed_dropped, "closed"),
    (seed_superseded, "closed"),
    (seed_sub_plan_root, "sub-plan-root"),
    (seed_ambiguous_parent_edge, "ambiguous-parent-edge"),
    (seed_childless_slice, "slice-has-no-children"),
    (seed_unclaimed_in_progress_without_children, "slice-has-no-children"),
    (seed_standalone_with_unfinished_dependency, "dependency-unfinished"),
    (seed_branch_label_for_another_task, "branch-label-mismatch"),
]


@pytest.mark.parametrize("seed, code", REFUSALS, ids=[c + "-" + s.__name__ for s, c in REFUSALS])
def test_each_refusal_the_attended_entry_has_returns_refused_with_its_reason_code_and_writes_nothing(
    seed, code, world, lore
):
    seed(lore)
    world.open()
    before = state(lore)

    rc, entry, err = world.entry()

    assert rc == 0, err
    assert (entry.last, entry.fields["reason-code"]) == ({"outcome": "refused"}, [code])
    assert entry.fields["remedy"]
    assert world.result()["outcome"] == "refused"
    assert state(lore) == before


def test_a_parent_whose_plan_is_approved_is_ready_and_nothing_is_written(world, lore):
    plan(lore)
    world.open()
    before = state(lore)

    rc, entry, err = world.entry()

    assert rc == 0, err
    assert entry.last == {"outcome": "ready"}
    assert (entry.fields["shape"], entry.fields["tasks"]) == (["plan"], ["2"])
    assert state(lore) == before


def test_a_plan_parent_in_progress_without_a_branch_label_is_ready_for_a_fresh_claim(world, lore):
    plan(lore, status="in-progress", labels=("craft/slice-parent=",))
    world.open()

    rc, entry, err = world.entry()

    assert (rc, entry.last) == (0, {"outcome": "ready"}), err


def test_a_parent_an_earlier_prose_execute_claimed_resumes_and_names_the_tasks_still_to_build(world, lore):
    plan(lore, status="in-progress", labels=("craft/slice-parent=", f"craft/branch={PLAN}"),
         kids=("done", "ready", "open"), body=BODY + "\n## End Phases\n\n- dispatches: 2\n")
    world.open()
    before = state(lore)

    rc, entry, err = world.entry()

    assert rc == 0, err
    assert entry.last == {"outcome": "resume"}
    assert (entry.fields["branch"], entry.fields["done"], entry.fields["remaining"], entry.fields["end-phases"]) == (
        [PLAN], ["1"], ["2"], ["present"])
    assert state(lore) == before


def test_a_resumed_parent_with_every_task_done_and_no_end_phases_note_reports_none_remaining(world, lore):
    plan(lore, status="in-progress", labels=("craft/slice-parent=", f"craft/branch={PLAN}"), kids=("done", "done"))
    world.open()

    rc, entry, err = world.entry()

    assert (entry.last, entry.fields["remaining"], entry.fields["end-phases"]) == (
        {"outcome": "resume"}, ["0"], ["absent"]), err


def test_a_standalone_task_that_can_run_is_the_standalone_outcome(world, lore):
    make(lore, PLAN, "ready")
    world.open()

    rc, entry, err = world.entry()

    assert (rc, entry.last, entry.fields["shape"]) == (0, {"outcome": "standalone"}, ["standalone"]), err


def test_a_name_that_fails_the_safe_shape_is_refused_before_any_lore_call(world, lore):
    plan(lore)
    world.open()
    counting = Counting(lore)

    rc, entry, err = world.entry(spec="../etc/passwd", runner=counting)

    assert rc == 0, err
    assert (entry.last, entry.fields["reason-code"]) == ({"outcome": "refused"}, ["invalid-argument"])
    assert counting.calls == []


def test_a_run_opened_for_another_parent_is_refused_before_any_lore_call(world, lore, capsys):
    plan(lore)
    world.open()
    counting = Counting(lore)

    rc, entry, err = world.entry(spec="some-other-parent", runner=counting)

    assert rc == 2
    assert "reason-code: spec-mismatch" in err
    assert counting.calls == []


def test_a_record_that_does_not_resolve_is_refused_with_its_own_reason_code(world, lore):
    world.open()

    rc, entry, err = world.entry()

    assert (rc, entry.last, entry.fields["reason-code"]) == (0, {"outcome": "refused"}, ["record-unresolved"]), err
