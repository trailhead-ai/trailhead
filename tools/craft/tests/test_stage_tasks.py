"""stage_tasks.py: a worker claims a stage task with a label naming its workspace, and every other state of a stage
task is worked out from that label, the task's dependencies, its pull requests and the workspaces camp can see.

Driven through `main` with the in-process lore runner over real task records (so labels, revisions, `--base` and
search are real lore's), and with camp and gh injected, since their answers are what each test varies.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

CRAFT = Path(__file__).resolve().parents[1] / "plugins" / "craft"
_SCRIPTS = CRAFT / "scripts"
sys.path.insert(0, str(_SCRIPTS))

_spec = importlib.util.spec_from_file_location("stage_tasks", _SCRIPTS / "stage_tasks.py")
st = importlib.util.module_from_spec(_spec)
sys.modules["stage_tasks"] = st
_spec.loader.exec_module(st)

from _lore_runner import LoreRunner  # noqa: E402

VAULT = "v"
SPEC = "the-feature"
SELF = "andromeda"
NOW = 1_800_000_000.0
SPEC_BODY = """## Problem

Something.

## Stage

- Current: Prove — first version
- Since: 2026-12-01
"""


def _iso(ts):
    return st.datetime.fromtimestamp(ts, tz=st.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Camp:
    """camp's answers: this host's declared name, and the rows `camp list --all-hosts --all-groups --json` prints."""

    def __init__(self):
        self.self_name = SELF
        self.rows = []

    def workspace(self, slug, group="trailhead", host=SELF, state="running", touched=NOW):
        self.rows.append({"ok": True, "slug": slug, "group": group, "host": host, "state": state,
                          "last_touched": _iso(touched)})

    def unreachable(self, host):
        self.rows.append({"ok": False, "host": host, "reason": "could not connect"})

    def __call__(self, argv):
        if argv[:2] == ["doctor", "--json"]:
            name = self.self_name or "not declared"
            checks = [{"check": "host_name", "pass": True, "informational": True, "details": name}]
            return subprocess.CompletedProcess(argv, 1, json.dumps({"pass": False, "checks": checks}), "")
        assert argv == ["list", "--all-hosts", "--all-groups", "--json"], argv
        return subprocess.CompletedProcess(argv, 0, json.dumps(self.rows), "")


class Gh:
    """gh's answer for `gh pr view`: the state of each pull request by number, or a failure."""

    def __init__(self):
        self.states = {}

    def __call__(self, argv):
        number = int(argv[2])
        if number not in self.states:
            return subprocess.CompletedProcess(argv, 1, "", "could not resolve")
        return subprocess.CompletedProcess(argv, 0, json.dumps({"state": self.states[number]}), "")


class World:
    def __init__(self, root):
        self.runner = LoreRunner(root, vaults=(VAULT,))
        self.camp = Camp()
        self.gh = Gh()
        r = self.runner(["record", "create", "--kind", "spec", "--title", "The feature", "--vault", VAULT], SPEC_BODY)
        assert r.returncode == 0, r.stderr

    def task(self, name, status="ready", depends_on=(), stage="prove"):
        argv = ["record", "create", "--kind", "task", "--title", name.replace("-", " ").capitalize(), "--status",
                status, "--vault", VAULT, "--related", f"spec={SPEC}", "--label", f"craft/stage={stage}"]
        for dep in depends_on:
            argv += ["--depends-on", dep]
        r = self.runner(argv, f"Body of {name}.\n")
        assert r.returncode == 0, r.stderr

    def update(self, name, *flags):
        r = self.runner(["record", "update", f"task/{name}", "--vault", VAULT, *flags])
        assert r.returncode == 0, r.stderr

    def pull(self, name, number, state):
        self.update(name, "--related-url", f"https://github.com/trailhead-ai/trailhead/pull/{number}")
        self.gh.states[number] = state

    def claim_label(self, name):
        r = self.runner(["record", "show", "--json", "--vault", VAULT, f"task/{name}"])
        return json.loads(r.stdout)["sidecar"].get("labels", {}).get("craft/claim")

    def run(self, *argv):
        return st.main(list(argv), self.runner, camp=self.camp, gh=self.gh, now=lambda: NOW)

    def claim(self, task, workspace, capsys):
        code = self.run("claim", "--task", task, "--workspace", workspace)
        return code, capsys.readouterr().out.splitlines()

    def states(self, capsys, *extra):
        assert self.run("list", "--spec", SPEC, *extra) == 0
        doc = json.loads(capsys.readouterr().out)
        return {t["task"]: t["state"] for t in doc["tasks"]}


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def test_a_claim_names_the_workspace_and_a_second_claim_of_the_task_is_refused(world, capsys):
    world.task("build-it")
    world.camp.workspace("first")
    world.camp.workspace("second")

    code, out = world.claim("build-it", "trailhead/first", capsys)
    assert (code, out[0]) == (0, "outcome: claimed")
    assert world.claim_label("build-it") == f"{SELF}/trailhead/first"
    assert world.states(capsys) == {"build-it": "running"}

    code, out = world.claim("build-it", "trailhead/second", capsys)
    assert code == 1
    assert out[:2] == ["outcome: refused", "reason-code: already-claimed"]
    assert world.claim_label("build-it") == f"{SELF}/trailhead/first"


def test_a_machine_with_no_declared_host_name_claims_as_group_and_slug(world, capsys):
    world.task("build-it")
    world.camp.self_name = None
    world.camp.workspace("first", host=None)
    assert world.claim("build-it", "trailhead/first", capsys)[0] == 0
    assert world.claim_label("build-it") == "trailhead/first"
    assert world.states(capsys) == {"build-it": "running"}


def test_a_claim_of_a_workspace_camp_does_not_hold_is_refused(world, capsys):
    world.task("build-it")
    code, out = world.claim("build-it", "trailhead/nowhere", capsys)
    assert out[:2] == ["outcome: refused", "reason-code: workspace-not-found"]
    assert world.claim_label("build-it") is None


def test_a_claimed_task_whose_workspace_was_removed_without_a_merge_is_released_and_free_to_claim(world, capsys):
    world.task("build-it")
    world.camp.workspace("first")
    assert world.claim("build-it", "trailhead/first", capsys)[0] == 0

    world.camp.rows.clear()
    world.camp.workspace("second")
    assert world.states(capsys) == {"build-it": "released"}

    code, out = world.claim("build-it", "trailhead/second", capsys)
    assert (code, out[0]) == (0, "outcome: claimed")
    assert world.claim_label("build-it") == f"{SELF}/trailhead/second"


def test_a_claim_on_a_host_that_did_not_answer_is_unknown_never_released(world, capsys):
    world.task("build-it")
    world.update("build-it", "--label", "craft/claim=far-host/trailhead/first")
    world.camp.unreachable("far-host")
    world.camp.workspace("second")

    assert world.states(capsys) == {"build-it": "unknown"}
    code, out = world.claim("build-it", "trailhead/second", capsys)
    assert out[:2] == ["outcome: refused", "reason-code: not-free"]


@pytest.mark.parametrize(
    "session, idle_minutes, expected",
    [
        ("running", 600, "running"),
        ("none", 30, "running"),
        ("none", 150, "parked"),
        ("unknown", 150, "parked"),
    ],
)
def test_a_workspace_with_no_session_for_a_while_is_parked(world, capsys, session, idle_minutes, expected):
    world.task("build-it")
    world.camp.workspace("first", state=session, touched=NOW - idle_minutes * 60)
    assert world.claim("build-it", "trailhead/first", capsys)[0] == 0
    assert world.states(capsys, "--parked-after-minutes", "120") == {"build-it": expected}


@pytest.mark.parametrize("finish", ["status", "merged-pull"])
def test_a_task_waits_on_an_unfinished_dependency_and_is_free_once_it_is_done(world, capsys, finish):
    world.task("first-part")
    world.task("second-part", depends_on=["first-part"])
    world.camp.workspace("first")

    assert world.states(capsys)["second-part"] == "waiting"
    code, out = world.claim("second-part", "trailhead/first", capsys)
    assert out[:2] == ["outcome: refused", "reason-code: not-free"]

    if finish == "status":
        world.update("first-part", "--status", "done")
    else:
        world.pull("first-part", 7, "MERGED")
    assert world.states(capsys) == {"first-part": "done", "second-part": "free"}


@pytest.mark.parametrize("pull_state, expected", [("OPEN", "in-review"), ("MERGED", "done"), ("CLOSED", "released")])
def test_a_claimed_task_s_pull_request_decides_in_review_and_done(world, capsys, pull_state, expected):
    world.task("build-it")
    world.camp.workspace("first")
    assert world.claim("build-it", "trailhead/first", capsys)[0] == 0
    world.camp.rows.clear()
    world.pull("build-it", 9, pull_state)
    assert world.states(capsys) == {"build-it": expected}


def test_an_unreadable_pull_request_makes_the_task_unknown(world, capsys):
    world.task("build-it")
    world.update("build-it", "--related-url", "https://github.com/trailhead-ai/trailhead/pull/11")
    assert world.states(capsys) == {"build-it": "unknown"}


def test_list_takes_the_spec_s_current_stage_and_leaves_other_stages_out(world, capsys):
    world.task("now")
    world.task("later", stage="use")
    assert world.states(capsys) == {"now": "free"}
    assert world.states(capsys, "--stage", "use") == {"later": "free"}
