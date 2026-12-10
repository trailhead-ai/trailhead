"""handed_out.py: the craft/handed-out label on a slice parent, naming every task a build handed to an executor.

Driven through `main` and `read_handed_out` with the in-process lore runner over real task records, so
revisions, `--base` and labels are real lore's.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

CRAFT = Path(__file__).resolve().parents[1] / "plugins" / "craft"
_SCRIPTS = CRAFT / "scripts"
sys.path.insert(0, str(_SCRIPTS))

_spec = importlib.util.spec_from_file_location("handed_out", _SCRIPTS / "handed_out.py")
ho = importlib.util.module_from_spec(_spec)
sys.modules["handed_out"] = ho
_spec.loader.exec_module(ho)

from _lore_runner import LoreRunner  # noqa: E402
from gate_plumbing import Refusal  # noqa: E402

VAULT = "v"
LABEL = "craft/handed-out"
PARENT = "the-slice"
CHILDREN = ("first", "second", "third", "fourth")


class World:
    """A slice parent with four children, a task with no parent and a child of another parent."""

    def __init__(self, root):
        self.runner = LoreRunner(root, vaults=(VAULT,))
        self.make("The slice", PARENT, status="in-progress")
        self.make("Other slice", "other-slice", status="in-progress")
        for name in CHILDREN:
            self.make(name.capitalize(), name, parent=PARENT)
        self.make("Loose", "loose")
        self.make("Foreign", "foreign", parent="other-slice")
        self.runner.calls.clear()

    def make(self, title, name, status="ready", parent=None):
        argv = ["record", "create", "--kind", "task", "--title", title, "--status", status, "--vault", VAULT]
        if parent:
            argv += ["--parent", parent]
        r = self.runner(argv, f"Body of {name}.\n")
        assert r.returncode == 0, r.stderr
        assert r.stdout.split()[0] == f"task/{name}", r.stdout

    def show(self, name=PARENT):
        r = self.runner(["record", "show", "--json", "--vault", VAULT, f"task/{name}"])
        self.runner.calls.pop()
        assert r.returncode == 0, r.stderr
        return json.loads(r.stdout)

    def label(self):
        return self.show()["sidecar"].get("labels", {}).get(LABEL)

    def set_label(self, value):
        r = self.runner(["record", "update", f"task/{PARENT}", "--vault", VAULT, "--label", f"{LABEL}={value}"])
        assert r.returncode == 0, r.stderr
        self.runner.calls.clear()

    def updates(self):
        return [a for a, _ in self.runner.calls if a[:2] == ["record", "update"]]

    def run(self, *argv, runner=None):
        return ho.main(list(argv), runner or self.runner)

    def mark(self, task, runner=None):
        return self.run("mark", "--parent", PARENT, f"--task={task}", runner=runner)


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def test_mark_writes_the_first_name_and_appends_later_ones_in_dispatch_order(world, capsys):
    assert world.mark("second") == 0
    assert capsys.readouterr().out.splitlines()[0] == "outcome: marked"
    assert world.label() == "second"
    assert world.mark("first") == 0
    assert world.label() == "second,first"
    assert ho.read_handed_out(world.runner, PARENT) == ["second", "first"]


def test_marking_a_name_twice_leaves_one_entry_and_writes_nothing_the_second_time(world, capsys):
    assert world.mark("first") == 0
    world.runner.calls.clear()
    capsys.readouterr()
    assert world.mark("first") == 0
    assert capsys.readouterr().out.splitlines()[0] == "outcome: already-marked"
    assert world.updates() == []
    assert world.label() == "first"


def test_read_returns_an_empty_list_for_a_parent_with_no_label(world, capsys):
    assert ho.read_handed_out(world.runner, PARENT) == []
    assert world.run("read", "--parent", PARENT) == 0
    assert capsys.readouterr().out.splitlines() == ["outcome: read", "names:"]


def test_read_returns_every_name_of_a_long_list_in_dispatch_order(world, capsys):
    for name in ("fourth", "second", "first", "third"):
        assert world.mark(name) == 0
    capsys.readouterr()
    assert world.run("read", "--parent", PARENT) == 0
    assert capsys.readouterr().out.splitlines() == ["outcome: read", "names: fourth,second,first,third"]
    assert ho.read_handed_out(world.runner, PARENT) == ["fourth", "second", "first", "third"]


@pytest.mark.parametrize("task", ["loose", "foreign", "other-slice", PARENT, "no-such-task"])
def test_a_task_that_is_not_a_child_of_the_parent_is_refused_and_nothing_is_written(world, capsys, task):
    assert world.mark(task) == 1
    out = capsys.readouterr().out.splitlines()
    assert out[:2] == ["outcome: refused", "reason-code: not-a-child"]
    assert world.updates() == []
    assert world.label() is None


def test_a_parent_whose_body_changed_between_the_read_and_the_write_is_refused_stale_and_nothing_is_written(
        world, capsys):
    def edits_the_parent_before_the_label_write(argv, stdin=None):
        if argv[:3] == ["record", "update", f"task/{PARENT}"]:
            r = world.runner(["record", "update", f"task/{PARENT}", "--vault", VAULT], "Edited by the operator.\n")
            assert r.returncode == 0, r.stderr
        return world.runner(argv, stdin)

    assert world.mark("first", runner=edits_the_parent_before_the_label_write) == 1
    assert capsys.readouterr().out.splitlines()[:2] == ["outcome: refused", "reason-code: stale"]
    assert world.label() is None


@pytest.mark.parametrize("value", ["first, second", "first,,second", "first,", ",first", "Bad Name", "first;second",
                                   "first,../x", ""])
def test_a_label_that_is_not_a_comma_list_of_safe_names_makes_read_refuse_unreadable_mark(world, capsys, value):
    world.set_label(value)
    with pytest.raises(Refusal) as err:
        ho.read_handed_out(world.runner, PARENT)
    assert (err.value.reason_code, err.value.exit_code) == ("unreadable-mark", 1)
    assert world.run("read", "--parent", PARENT) == 1
    assert capsys.readouterr().out.splitlines()[:2] == ["outcome: refused", "reason-code: unreadable-mark"]


def test_mark_refuses_an_unreadable_label_and_leaves_it_as_it_was(world, capsys):
    world.set_label("first, second")
    assert world.mark("third") == 1
    assert capsys.readouterr().out.splitlines()[:2] == ["outcome: refused", "reason-code: unreadable-mark"]
    assert world.updates() == []
    assert world.label() == "first, second"


def _shows(record_id):
    return lambda argv, stdin: argv[:2] == ["record", "show"] and argv[-1] == record_id


@pytest.mark.parametrize("failing", [["record", "update"], ["record", "show"], _shows("task/first")],
                         ids=["the-label-write", "every-read", "the-read-of-the-task"])
def test_a_lore_failure_refuses_with_a_reason_code_and_writes_nothing(world, capsys, failing):
    world.runner.inject(failing, returncode=1, stderr="lore: boom")
    assert world.mark("first") == 2
    assert "reason-code: lore-failed" in capsys.readouterr().err
    world.runner._injections.clear()
    assert world.label() is None


@pytest.mark.parametrize("task", ["../first", "-first", "first second", "first,second", "first/second"])
def test_a_task_name_failing_the_safe_shape_is_refused_before_lore_is_called(world, capsys, task):
    assert world.mark(task) == 2
    assert "reason-code: invalid-name" in capsys.readouterr().err
    assert world.runner.calls == []


@pytest.mark.parametrize("command", [["read"], ["mark", "--task=first"]])
def test_a_parent_name_failing_the_safe_shape_is_refused_before_lore_is_called(world, capsys, command):
    assert world.run(*command, "--parent", "../x") == 2
    assert "reason-code: invalid-name" in capsys.readouterr().err
    assert world.runner.calls == []
