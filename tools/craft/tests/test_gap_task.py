"""gap_task — reads one <vault>/task/<name> through the lore runner and says whether it
is a live gap task, a done or dropped one, missing, not a gap task at all, or could not be
checked. Every failure here is caused for real through LoreRunner (a deleted or chmod-ed
vault directory, an unconfigured vault) wherever lore can be made to fail that way."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from _lore_runner import LoreRunner, seam_env

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
GAP_TASK = SCRIPTS / "gap_task.py"

sys.path.insert(0, str(SCRIPTS))
import gap_task  # noqa: E402

MEANS = "**Means:** an instrument that reads the banner colour\n"


def _create(runner, title, status="open", labels=("craft/gap=true",), body=MEANS, vault="beta"):
    argv = ["record", "create", "--kind", "task", "--title", title, "--status", status, "--vault", vault]
    for label in labels:
        argv += ["--label", label]
    done = runner(argv, body)
    assert done.returncode == 0, done.stderr


@pytest.fixture
def world(tmp_path):
    runner = LoreRunner(tmp_path, vaults=("alpha", "beta"))
    _create(runner, "Gap live")
    _create(runner, "Gap done", status="done")
    _create(runner, "Gap dropped", status="dropped")
    _create(runner, "Plain", labels=(), body="no means here\n")
    _create(runner, "Two means", body=MEANS + "\n**Means:** another instrument\n")
    _create(runner, "No means", body="a body without the line\n")
    _create(runner, "Gap off", labels=("craft/gap=false",))
    return runner


@pytest.mark.parametrize("status", ["open", "ready", "in-progress", "blocked"])
def test_a_labelled_task_with_one_means_line_is_live_in_every_open_status(tmp_path, status):
    runner = LoreRunner(tmp_path, vaults=("alpha", "beta"))
    _create(runner, "Gap task", status=status)
    assert gap_task.status("beta", "gap-task", runner).state == gap_task.LIVE


@pytest.mark.parametrize(
    "name,state",
    [
        ("gap-done", gap_task.DONE),
        ("gap-dropped", gap_task.DROPPED),
        ("no-such-task", gap_task.MISSING),
    ],
)
def test_each_task_outcome_reads_as_its_own_state(world, name, state):
    assert gap_task.status("beta", name, world).state == state


def test_a_superseded_gap_task_reads_as_dropped(world):
    shown = world(["record", "show", "task/gap-live", "--vault", "beta", "--json"]).stdout
    world.inject(
        ["record", "show", "task/gap-live"],
        returncode=0,
        stdout=shown.replace('"status": "open"', '"status": "superseded"'),
    )
    assert '"superseded"' in world(["record", "show", "task/gap-live"]).stdout
    assert gap_task.status("beta", "gap-live", world).state == gap_task.DROPPED


@pytest.mark.parametrize(
    "name",
    ["plain", "two-means", "no-means", "gap-off"],
    ids=["no-label", "two-means-lines", "no-means-line", "label-not-true"],
)
def test_a_task_without_the_label_or_with_other_than_one_means_line_is_not_a_gap_task(world, name):
    assert gap_task.status("beta", name, world).state == gap_task.NOT_A_GAP_TASK


def test_a_deleted_vault_directory_is_could_not_check_never_missing(world):
    shutil.rmtree(world.vault_path("beta"))
    assert gap_task.status("beta", "gap-live", world).state == gap_task.COULD_NOT_CHECK


def test_an_unreadable_vault_directory_is_could_not_check(world):
    path = world.vault_path("beta")
    os.chmod(path, 0)
    try:
        assert gap_task.status("beta", "gap-live", world).state == gap_task.COULD_NOT_CHECK
    finally:
        os.chmod(path, 0o755)


def test_a_vault_not_configured_on_this_host_is_could_not_check_without_reading_a_record(world):
    result = gap_task.status("zzz", "gap-live", world)
    assert result.state == gap_task.COULD_NOT_CHECK
    assert [argv for argv, _ in world.calls if argv[0] == "record" and argv[1] == "show"] == []


@pytest.mark.parametrize(
    "fault",
    [
        dict(returncode=1, stderr="error: record show failed: [Errno 13] Permission denied: /x\n"),
        dict(returncode=1, stderr="lore: something nobody mapped\n"),
        dict(returncode=0, stdout="not json"),
        dict(returncode=0, stdout="[]"),
        dict(returncode=0, stdout='{"sidecar": null, "body": null}'),
        dict(returncode=127, stderr="No such file"),
        dict(raises=FileNotFoundError("lore")),
        dict(raises=subprocess.TimeoutExpired(["lore"], 1)),
    ],
    ids=[
        "permission-denied",
        "unmapped-stderr",
        "non-json",
        "json-array",
        "null-fields",
        "exit-127",
        "no-binary",
        "timeout",
    ],
)
def test_a_lore_failure_reading_the_task_is_could_not_check(world, fault):
    world.inject(["record", "show"], **fault)
    assert gap_task.status("beta", "gap-live", world).state == gap_task.COULD_NOT_CHECK


@pytest.mark.parametrize(
    "vault,name",
    [
        ("beta", "../gap-live"),
        ("beta", "a..b"),
        ("beta", "/etc/passwd"),
        ("beta", "-gap-live"),
        ("beta", "gap live"),
        ("beta", ""),
        ("..", "gap-live"),
        ("-beta", "gap-live"),
        ("/beta", "gap-live"),
        ("be/ta", "gap-live"),
        ("", "gap-live"),
    ],
)
def test_a_link_that_is_not_a_plain_vault_and_task_name_never_reaches_the_runner(world, vault, name):
    before = len(world.calls)
    assert gap_task.status(vault, name, world).state == gap_task.COULD_NOT_CHECK
    assert len(world.calls) == before


def test_a_runner_that_raises_is_could_not_check_even_for_the_vault_listing(world):
    world.inject(["vault", "ls"], raises=FileNotFoundError("lore"))
    assert gap_task.status("beta", "gap-live", world).state == gap_task.COULD_NOT_CHECK


@pytest.mark.parametrize(
    "name,expected_code,expected_out",
    [("gap-live", 0, "live"), ("gap-done", 1, "done"), ("no-such-task", 1, "missing")],
)
def test_the_status_command_prints_the_state_and_exits_by_it(world, tmp_path, name, expected_code, expected_out):
    done = subprocess.run(
        [sys.executable, str(GAP_TASK), "status", "beta/task/" + name],
        capture_output=True,
        text=True,
        env=seam_env(world, tmp_path),
    )
    assert (done.returncode, done.stdout.strip()) == (expected_code, expected_out), done.stderr


def test_the_status_command_exits_2_when_it_could_not_check(world, tmp_path):
    shutil.rmtree(world.vault_path("beta"))
    done = subprocess.run(
        [sys.executable, str(GAP_TASK), "status", "beta/task/gap-live"],
        capture_output=True,
        text=True,
        env=seam_env(world, tmp_path),
    )
    assert (done.returncode, done.stdout.strip()) == (2, "could-not-check"), done.stderr
