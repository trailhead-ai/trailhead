"""check_run_resolve.py: chooses the spec a check run takes and prints the command that opens the run.

Every case drives the script's `main` in-process with a real lore (`LoreRunner`) over real specs and a
real tmp workspace (or plain checkout) whose open runs are read through run_dir's own listing; the
runs it closes are closed through run_dir's own `close`. Two cases run the printed command itself.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from _lore_runner import LoreRunner
from test_checklist_answer import SECRET, pending, set_aside, spec_body
from test_run_dir import Out, env_for, make_repo, set_owner

_SCRIPTS = Path(__file__).resolve().parents[1] / "plugins" / "craft" / "scripts"
sys.path.insert(0, str(_SCRIPTS))

import check_run_resolve as crr  # noqa: E402
import check_run_state  # noqa: E402
import events  # noqa: E402
import run_dir  # noqa: E402

TWO = (pending("AC1"), pending("AC2", slice_="other-slice"))
ONLY_SET_ASIDE = (set_aside("AC1"),)


@pytest.fixture(autouse=True)
def hermetic(monkeypatch, tmp_path):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "no-global-config"))
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", "/dev/null")
    monkeypatch.setenv("GIT_AUTHOR_NAME", "T")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "t@example.com")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "T")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "t@example.com")


class Lore:
    """A lore holding specs and tasks; `spec(title, entries)` returns the bare spec name."""

    def __init__(self, tmp_path):
        self.runner = LoreRunner(tmp_path / "lore")

    def spec(self, title, entries=TWO, status="ready"):
        r = self.runner(["record", "create", "--kind", "spec", "--title", title, "--status", status,
                         "--vault", "default"], spec_body(*entries))
        assert r.returncode == 0, r.stderr
        self.runner.calls.clear()
        return r.stdout.splitlines()[0].removeprefix("spec/")

    def task(self, title, spec):
        r = self.runner(["record", "create", "--kind", "task", "--title", title, "--status", "in-progress",
                         "--label", "craft/slice-parent=", "--related", f"spec={spec}", "--vault", "default"],
                        "# Parent\n")
        assert r.returncode == 0, r.stderr
        self.runner.calls.clear()
        return r.stdout.splitlines()[0].removeprefix("task/")

    def searches(self):
        return [a for a, _ in self.runner.calls if a[:1] == ["search"]]


@pytest.fixture
def lore(tmp_path):
    return Lore(tmp_path)


@pytest.fixture
def vault(tmp_path) -> Path:
    v = tmp_path / "vault"
    v.mkdir()
    return v


@pytest.fixture
def env(tmp_path):
    return env_for(tmp_path)


def make_ws(base: Path, owner="hosta") -> tuple[Path, Path]:
    base.mkdir(parents=True)
    member = make_repo(base / "m")
    manifest = {"group": "grp", "slug": "engine", "owner": owner, "members": [{"worktree_path": str(member)}]}
    (base / "manifest.json").write_text(json.dumps(manifest))
    return base, member


@pytest.fixture
def ws(tmp_path):
    return make_ws(tmp_path / "ws")


class Rig:
    """The resolver and run_dir pointed at one checkout, one vault and one host environment."""

    def __init__(self, repo, vault, env, lore, capsys):
        self.repo, self.vault, self.env, self.lore, self.capsys = repo, vault, env, lore, capsys

    def base(self):
        return ["--repo", str(self.repo), "--vault", str(self.vault)]

    def resolve(self, *args, env=None, runner=None):
        code = crr.main([*self.base(), *args], runner=runner or self.lore.runner, env=env or self.env)
        c = self.capsys.readouterr()
        return Out(code, c.out, c.err)

    def rd(self, cmd, *args, env=None, repo=None):
        argv = [cmd, "--repo", str(repo or self.repo), "--vault", str(self.vault), *args]
        code = run_dir.main(argv, stdin=__import__("io").BytesIO(b""), env=env or self.env)
        c = self.capsys.readouterr()
        return Out(code, c.out, c.err)

    def open(self, spec, ritual, **kw) -> str:
        r = self.rd("open", "--spec", spec, "--ritual", ritual, **kw)
        assert r.code == 0, r.err
        return r.fields()["run"]

    def open_runs(self, **kw) -> list[dict]:
        r = self.rd("status", "--json", **kw)
        assert r.code == 0, r.err
        return json.loads(r.out)["open_runs"]

    def open_ids(self, ritual=None) -> list[str]:
        return [o["run"] for o in self.open_runs() if ritual in (None, o["ritual"])]

    def open_check_run(self, spec, **kw) -> str:
        return self.open(spec, crr.RITUAL, **kw)


@pytest.fixture
def rig(ws, vault, env, lore, capsys):
    return Rig(ws[1], vault, env, lore, capsys)


def command_line(out: Out, prefix=crr.SESSION_RUNS) -> str:
    lines = [ln for ln in out.out.splitlines() if ln.startswith(prefix)]
    assert len(lines) == 1, out.out
    return lines[0][len(prefix):].strip()


def run_printed(rig, out: Out) -> str:
    """The printed open command, split into arguments and handed to run_dir's own main in the same workspace."""
    argv = shlex.split(command_line(out))
    code = run_dir.main(argv[2:], stdin=__import__("io").BytesIO(b""), env=rig.env)
    c = rig.capsys.readouterr()
    assert code == 0, c.err
    return Out(code, c.out, c.err).fields()["run"]


# --- choosing the spec -----------------------------------------------------------------------------


def test_a_named_spec_starts_a_run_over_that_spec_alone(rig, lore):
    first, other = lore.spec("first spec"), lore.spec("second spec")

    r = rig.resolve("--spec", first)

    assert r.code == 0, r.err
    argv = shlex.split(command_line(r))
    assert argv[argv.index("--spec") + 1] == first
    assert other not in r.out
    assert lore.searches() == []
    assert f"spec: default/{first}" in r.out


def test_a_name_that_fails_the_safe_name_shape_reaches_no_lore_call(rig, lore):
    r = rig.resolve("--spec", "../escape; rm -rf")

    assert (r.code, r.reason) == (2, "unsafe-name")
    assert lore.runner.calls == []
    assert crr.SESSION_RUNS not in r.out


def test_a_named_spec_no_vault_holds_is_refused_and_starts_nothing(rig, lore):
    r = rig.resolve("--spec", "no-such-spec")

    assert (r.code, r.reason) == (2, "spec-not-found")
    assert crr.SESSION_RUNS not in r.out


def test_a_workspace_whose_open_slice_run_is_on_one_spec_takes_that_spec(rig, lore):
    first, other = lore.spec("first spec"), lore.spec("second spec")
    slice_run = rig.open(first, "slice")

    r = rig.resolve()

    assert r.code == 0, r.err
    argv = shlex.split(command_line(r))
    assert argv[argv.index("--spec") + 1] == first
    spec_line = next(ln for ln in r.out.splitlines() if ln.startswith("spec: "))
    assert first in spec_line and slice_run in spec_line


def test_a_workspace_whose_open_plan_run_is_on_a_parent_of_one_spec_takes_that_spec(rig, lore):
    first, other = lore.spec("first spec"), lore.spec("second spec")
    parent = lore.task("the parent", first)
    rig.open(parent, "plan")

    r = rig.resolve()

    assert r.code == 0, r.err
    argv = shlex.split(command_line(r))
    assert argv[argv.index("--spec") + 1] == first


def test_open_runs_on_two_different_specs_give_no_association_and_the_pending_choice_applies(rig, lore):
    first, second = lore.spec("first spec"), lore.spec("second spec")
    rig.open(first, "slice")
    rig.open(second, "slice")

    r = rig.resolve()

    assert r.code == crr.EXIT_NOT_STARTED
    assert crr.SESSION_RUNS not in r.out
    assert f"{first}: 2 pending checks" in r.out and f"{second}: 2 pending checks" in r.out


def test_a_plan_parent_naming_an_unsafe_spec_gives_no_association(rig, lore):
    first = lore.spec("first spec")
    lore.spec("second spec")
    parent = lore.task("the parent", "bad name; x")
    rig.open(parent, "plan")

    r = rig.resolve()

    assert r.code == crr.EXIT_NOT_STARTED
    assert crr.SESSION_RUNS not in r.out


def test_with_no_association_the_only_spec_with_pending_checks_is_taken_and_a_set_aside_one_is_not_counted(rig, lore):
    waiting_spec = lore.spec("waiting spec")
    lore.spec("set aside spec", ONLY_SET_ASIDE)

    r = rig.resolve()

    assert r.code == 0, r.err
    argv = shlex.split(command_line(r))
    assert argv[argv.index("--spec") + 1] == waiting_spec
    spec_line = next(ln for ln in r.out.splitlines() if ln.startswith("spec: "))
    assert "it is the only spec with pending checks" in spec_line and "2 pending checks" in spec_line


def test_with_several_specs_waiting_each_is_named_with_its_count_and_no_run_starts(rig, lore):
    first = lore.spec("first spec")
    second = lore.spec("second spec", (pending("AC1"),))
    check_run = rig.open_check_run(first)

    r = rig.resolve()

    assert r.code == crr.EXIT_NOT_STARTED
    assert f"{first}: 2 pending checks" in r.out and f"{second}: 1 pending check" in r.out
    assert crr.SESSION_RUNS not in r.out
    assert rig.open_ids() == [check_run]
    assert "closed:" not in r.out


def test_with_nothing_waiting_one_line_says_so_and_no_run_starts(rig, lore):
    lore.spec("set aside spec", ONLY_SET_ASIDE)

    r = rig.resolve()

    assert r.code == crr.EXIT_NOT_STARTED
    assert r.out.splitlines() == [crr.NOTHING_WAITING]
    assert rig.open_ids() == []


# --- closing what is open ----------------------------------------------------------------------------


def test_a_taken_spec_with_no_check_run_open_prints_the_open_command_and_no_closing_line(rig, lore):
    spec = lore.spec("first spec")

    r = rig.resolve("--spec", spec)

    assert r.code == 0, r.err
    assert "closed:" not in r.out
    assert command_line(r)


def test_a_check_run_held_here_is_closed_as_abandoned_before_the_open_command_is_printed(rig, lore, vault):
    spec = lore.spec("first spec")
    old = rig.open_check_run(spec)

    r = rig.resolve("--spec", spec)

    assert r.code == 0, r.err
    assert rig.open_ids() == []
    closing = [ln for ln in r.out.splitlines() if ln.startswith("closed: ")]
    assert len(closing) == 1 and old in closing[0] and "skipped checks are asked again" in closing[0]
    assert "saved answers stay saved" in closing[0]
    assert r.out.index(closing[0]) < r.out.index(crr.SESSION_RUNS)
    closed = [e for e in events.read_events(vault)[0] if e["type"].endswith(".run-closed.v1")]
    assert [e["data"]["outcome"] for e in closed] == ["abandoned"]


def test_every_check_run_open_on_the_spec_is_closed_not_only_the_latest(rig, lore):
    spec = lore.spec("first spec")
    runs = {rig.open_check_run(spec), rig.open_check_run(spec)}

    r = rig.resolve("--spec", spec)

    assert r.code == 0, r.err
    assert rig.open_ids() == []
    assert {ln.split()[3].rstrip(";:") for ln in r.out.splitlines() if ln.startswith("closed: ")} == runs


def test_a_check_run_on_another_spec_and_a_plan_or_slice_run_on_this_one_are_left_open_and_unnamed(rig, lore):
    spec, other = lore.spec("first spec"), lore.spec("second spec")
    elsewhere = rig.open_check_run(other)
    plan = rig.open(spec, "plan")
    slice_run = rig.open(spec, "slice")

    r = rig.resolve("--spec", spec)

    assert r.code == 0, r.err
    assert sorted(rig.open_ids()) == sorted([elsewhere, plan, slice_run])
    for run in (elsewhere, plan, slice_run):
        assert run not in r.out


@pytest.mark.parametrize("state", ["none", "readable", "garbled", "step-begun"])
def test_a_check_run_is_closed_whatever_state_it_was_left_in(rig, lore, state):
    spec = lore.spec("first spec")
    old = rig.open_check_run(spec)
    root = Path(rig.rd("path", "--run", old).fields()["run-dir"])
    if state == "readable":
        check_run_state.write_state(root, check_run_state.EMPTY_STATE)
    elif state == "garbled":
        (root / check_run_state.STATE_FILE).write_text("{not json")
    elif state == "step-begun":
        b = rig.rd("begin", "--run", old, "--step", "ask", "--branches", "a", "--outcomes", "DONE", "--success",
                   "DONE")
        assert b.code == 0, b.err

    r = rig.resolve("--spec", spec)

    assert r.code == 0, r.err
    assert rig.open_ids() == []
    assert any(ln.startswith("closed: ") and old in ln for ln in r.out.splitlines())


def test_a_run_whose_close_finds_it_already_closed_counts_as_closed(rig, lore, monkeypatch):
    spec = lore.spec("first spec")
    old = rig.open_check_run(spec)

    def already(ctx, a):
        raise run_dir.Refusal("the run is already closed", "run-closed")

    monkeypatch.setitem(run_dir.COMMANDS, "close", already)

    r = rig.resolve("--spec", spec)

    assert r.code == 0, r.err
    assert any(ln.startswith("closed: ") and old in ln for ln in r.out.splitlines())
    assert crr.SESSION_RUNS in r.out


# --- held elsewhere ------------------------------------------------------------------------------------


def test_a_check_run_held_by_another_host_is_left_open_and_the_message_names_the_host_and_the_close_command(
    rig, lore, ws
):
    spec = lore.spec("first spec")
    old = rig.open_check_run(spec)
    set_owner(ws[0], "hostb")

    r = rig.resolve("--spec", spec)

    assert r.code == crr.EXIT_NOT_STARTED
    assert crr.SESSION_RUNS not in r.out
    assert rig.open_ids() == [old]
    held = next(ln for ln in r.out.splitlines() if ln.startswith("held-elsewhere: "))
    assert "hostb" in held and old in held
    close = shlex.split(command_line(r, crr.OPERATOR_ONLY))
    assert close[2:4] == ["close", "--run"] and close[4] == old and "abandoned" in close


def test_a_check_run_held_elsewhere_stops_the_start_even_when_another_is_held_here(rig, lore, tmp_path, vault):
    spec = lore.spec("first spec")
    repo = make_repo(tmp_path / "plain-checkout")
    other_env = env_for(tmp_path, "hostb")
    there = rig.open_check_run(spec, repo=repo, env=other_env)
    here = rig.open_check_run(spec, repo=repo)
    plain = Rig(repo, vault, rig.env, lore, rig.capsys)

    r = plain.resolve("--spec", spec)

    assert r.code == crr.EXIT_NOT_STARTED
    assert sorted(plain.open_ids()) == sorted([there, here])
    assert crr.SESSION_RUNS not in r.out and "closed:" not in r.out
    assert "hostb" in r.out and there in r.out


def test_a_holder_name_is_printed_without_control_characters_or_credentials(rig, lore, ws):
    spec = lore.spec("first spec")
    rig.open_check_run(spec)
    set_owner(ws[0], f"evil\x1b[2J\nforged: line {SECRET}")

    r = rig.resolve("--spec", spec)

    assert r.code == crr.EXIT_NOT_STARTED
    assert "\x1b" not in r.out and SECRET not in r.out
    assert "forged: line" not in [ln.strip() for ln in r.out.splitlines()]


# --- the run's name and the printed command ---------------------------------------------------------------


def test_a_run_opened_by_the_printed_command_is_found_and_closed_by_the_next_call(rig, lore):
    spec = lore.spec("first spec")
    first = rig.resolve("--spec", spec)

    opened = run_printed(rig, first)
    second = rig.resolve("--spec", spec)

    assert second.code == 0, second.err
    assert rig.open_ids() == []
    assert any(ln.startswith("closed: ") and opened in ln for ln in second.out.splitlines())


def test_the_printed_command_runs_as_a_real_process_from_a_path_with_a_space_and_a_quote(tmp_path, vault, lore, capsys):
    root, member = make_ws(tmp_path / "w s'x")
    env = env_for(tmp_path)
    rig = Rig(member, vault, env, lore, capsys)
    spec = lore.spec("first spec")
    line = command_line(rig.resolve("--spec", spec))
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()

    done = subprocess.run(line, shell=True, env=env, cwd=elsewhere, capture_output=True, text=True)

    assert done.returncode == 0, done.stderr
    printed = [ln.split(": ", 1)[1] for ln in done.stdout.splitlines() if ln.startswith("run: ")]
    assert len(printed) == 1 and printed[0] in rig.open_ids()
    again = rig.resolve("--spec", spec)
    assert again.code == 0, again.err
    assert rig.open_ids() == []
    assert any(ln.startswith("closed: ") and printed[0] in ln for ln in again.out.splitlines())


def test_the_output_says_the_run_id_is_the_one_on_the_run_line_and_shows_the_run_flag_form(rig, lore):
    spec = lore.spec("first spec")

    r = rig.resolve("--spec", spec)

    note = next(ln for ln in r.out.splitlines() if ln.startswith(crr.RUN_ID_NOTE))
    assert "`run:` line" in note and "--run <id>" in note


def test_a_plan_run_beside_the_opened_check_run_is_left_open_and_only_the_check_runs_id_answers_status(rig, lore):
    spec = lore.spec("first spec")
    old = rig.open_check_run(spec)
    plan = rig.open(spec, "plan")

    r = rig.resolve("--spec", spec)
    fresh = run_printed(rig, r)

    assert plan in rig.open_ids() and old not in rig.open_ids()
    assert plan not in r.out
    assert rig.rd("path").reason == "ambiguous-run"
    assert rig.rd("path", "--run", fresh).code == 0


# --- a close run_dir refuses ----------------------------------------------------------------------------------


def torn_line(rig, vault):
    month = next((vault / "events" / "hosta").glob("*.jsonl"))
    with month.open("a") as f:
        f.write('{"torn": ')
    return month.relative_to(vault).as_posix()


def refuse_with_log_gap(rig, lore, vault, tmp_path, spec):
    old = rig.open_check_run(spec)
    torn_line(rig, vault)
    return rig, old


def refuse_with_a_symlinked_run_folder(rig, lore, vault, tmp_path, spec):
    plain = Rig(make_repo(tmp_path / "plain-checkout"), vault, rig.env, lore, rig.capsys)
    old = plain.open_check_run(spec)
    root = Path(plain.rd("path", "--run", old).fields()["run-dir"])
    moved = tmp_path / "moved-run-folder"
    root.rename(moved)
    root.symlink_to(moved)
    return plain, old


REFUSALS = [("log-gap", refuse_with_log_gap), ("outside-runs-root", refuse_with_a_symlinked_run_folder)]


@pytest.mark.parametrize("code,make", REFUSALS, ids=[c for c, _ in REFUSALS])
def test_a_close_run_dir_refuses_opens_nothing_and_passes_on_its_reason_code_and_next_step(
    rig, lore, vault, tmp_path, code, make
):
    spec = lore.spec("first spec")
    rig, old = make(rig, lore, vault, tmp_path, spec)
    own = rig.rd("close", "--run", old, "--outcome", "abandoned")
    assert own.reason == code, own.err
    own_reason = next(ln for ln in own.err.splitlines() if "reason:" in ln and "reason-code" not in ln)

    r = rig.resolve("--spec", spec)

    assert r.code == 2 and r.reason == code
    assert crr.SESSION_RUNS not in r.out + r.err
    assert own_reason.split("reason:", 1)[1].strip()[:60] in r.err
    assert f"next: {run_dir.NEXT_STEP[code]}" in r.err
    assert rig.open_ids() == [old]
    again = rig.resolve("--spec", spec)
    assert (again.code, again.reason) == (2, code)


def test_a_log_gap_refusal_also_prints_the_acknowledge_command_for_the_old_run_marked_operator_only(
    rig, lore, vault, ws
):
    spec = lore.spec("first spec")
    old = rig.open_check_run(spec)
    rel = torn_line(rig, vault)
    plan = rig.open(spec, "plan")

    r = rig.resolve("--spec", spec)

    assert r.code == 2
    assert f"{rel}:2" in r.err
    ack = shlex.split(command_line(Out(r.code, r.err, ""), crr.OPERATOR_ONLY))
    assert ack[2] == "acknowledge"
    assert ack[ack.index("--run") + 1] == old
    assert ack[ack.index("--file") + 1] == rel and ack[ack.index("--line") + 1] == "2"
    assert plan not in " ".join(ack)
    assert crr.SESSION_RUNS not in r.err
