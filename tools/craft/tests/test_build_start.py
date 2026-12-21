"""build_start.py — build's first step: mark the task in progress and name its unfinished
dependencies. Driven through main with the in-process lore runner over real task records, so the
status a test reads back is the one lore stored."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from _lore_runner import LoreRunner

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import build_start  # noqa: E402

VAULT = "beta"
TASK = "the-task"


@pytest.fixture
def runner(tmp_path):
    return LoreRunner(tmp_path, vaults=(VAULT,))


def _make_task(runner, name, status):
    title = name.replace("-", " ").capitalize()
    done = runner(
        ["record", "create", "--kind", "task", "--title", title, "--status", status, "--vault", VAULT],
        "## What's wrong\nSomething.\n",
    )
    assert done.returncode == 0, done.stderr


def _depends_on(runner, name, *deps):
    argv = ["record", "update", f"task/{name}", "--vault", VAULT]
    for dep in deps:
        argv += ["--depends-on", dep]
    done = runner(argv)
    assert done.returncode == 0, done.stderr


def _show(runner, name):
    doc = json.loads(runner(["record", "show", f"task/{name}", "--vault", VAULT, "--json"]).stdout)
    return doc["sidecar"]["status"], doc["revision"]


def _start(runner, capsys, task_ref):
    capsys.readouterr()
    code = build_start.main([task_ref], runner)
    out = capsys.readouterr()
    return code, out.out, out.err


def _dependency_lines(out):
    return [line for line in out.splitlines() if line.startswith("unfinished dependencies:")]


@pytest.mark.parametrize("status", ["open", "ready", "blocked"])
def test_a_task_not_yet_started_is_marked_in_progress_with_no_dependency_line(runner, capsys, status):
    _make_task(runner, TASK, status)
    code, out, err = _start(runner, capsys, f"task/{TASK}")
    assert code == 0, err
    assert _show(runner, TASK)[0] == "in-progress"
    assert _dependency_lines(out) == []


def test_unfinished_dependencies_are_named_in_one_line_and_the_task_is_still_started(runner, capsys):
    _make_task(runner, "first-dep", "open")
    _make_task(runner, "second-dep", "blocked")
    _make_task(runner, "finished-dep", "done")
    _make_task(runner, "dropped-dep", "dropped")
    _make_task(runner, TASK, "ready")
    _depends_on(runner, TASK, "first-dep", "finished-dep", "second-dep", "dropped-dep")
    code, out, err = _start(runner, capsys, f"task/{TASK}")
    assert code == 0, err
    assert _show(runner, TASK)[0] == "in-progress"
    assert _dependency_lines(out) == ["unfinished dependencies: task/first-dep (open), task/second-dep (blocked)"]


@pytest.mark.parametrize("status", ["in-progress", "done"])
def test_a_task_already_in_progress_or_finished_is_left_as_it_is(runner, capsys, status):
    _make_task(runner, "first-dep", "open")
    _make_task(runner, TASK, status)
    _depends_on(runner, TASK, "first-dep")
    before = _show(runner, TASK)
    code, out, err = _start(runner, capsys, f"task/{TASK}")
    assert code == 0, err
    assert _show(runner, TASK) == before
    assert _dependency_lines(out) == ["unfinished dependencies: task/first-dep (open)"]
