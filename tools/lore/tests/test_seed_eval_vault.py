"""Behavioural tests for ``tools/lore/scripts/seed-eval-vault``.

The seeder builds a throwaway lore vault in a runner eval case's working
directory. Every test runs it as a real subprocess with a hand-built
environment — HOME (with cwd inside it) and every lore/XDG directory inside ``tmp_path`` — so
nothing here can reach the operator's own lore config, state or ``~/.gitconfig``.
``LORE_PUBLISH_DISABLE`` keeps lore's detached publish worker from being spawned.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.seam_real

REPO_ROOT = Path(__file__).resolve().parents[3]
SEEDER = REPO_ROOT / "tools" / "lore" / "scripts" / "seed-eval-vault"
PYTHON = os.path.realpath(sys.executable)

SPEC_BODY = (
    "# A spec\n\n## Acceptance Criteria\n\n"
    "- **AC1.** The first thing holds. *Verified by: manual check.*\n"
    "- **AC2.** The second thing holds. *Verified by: manual check.*\n"
)

ADR = {"kind": "adr", "title": "Use the fixture queue", "status": "active", "body": "We use the queue.\n"}
SPEC = {"kind": "spec", "title": "Queue spec", "status": "ready", "body": SPEC_BODY}
DECISION = {"kind": "decision", "title": "Pick a transport", "status": "active", "body": "Transport picked.\n"}
TASK = {"kind": "task", "title": "Wire the queue", "status": "done", "body": "Wired.\n"}


@pytest.fixture
def sandbox(tmp_path):
    home = tmp_path / "home"
    cwd = home / "cwd"
    cwd.mkdir(parents=True)
    return tmp_path


def clean_env(sandbox: Path, **extra: str) -> dict[str, str]:
    env = {
        "HOME": str(sandbox / "home"),
        "PATH": "/usr/bin:/bin",
        "LORE_PUBLISH_DISABLE": "1",
    }
    env.update(extra)
    return env


def write_records(sandbox: Path, records) -> Path:
    path = sandbox / "records.json"
    path.write_text(records if isinstance(records, str) else json.dumps(records), encoding="utf-8")
    return path


def seed(sandbox: Path, records, *, env=None, python: str = PYTHON, cwd: Path | None = None):
    path = write_records(sandbox, records)
    return subprocess.run(
        [python, str(SEEDER), str(path)],
        cwd=cwd if cwd is not None else sandbox / "home" / "cwd",
        env=env if env is not None else clean_env(sandbox),
        capture_output=True,
        text=True,
    )


def seeded_lore(sandbox: Path, *args: str, stdin: str | None = None, env=None):
    return subprocess.run(
        ["./lore", *args],
        cwd=sandbox / "home" / "cwd",
        env=env if env is not None else clean_env(sandbox),
        input=stdin,
        capture_output=True,
        text=True,
    )


def show(sandbox: Path, record_id: str) -> dict:
    result = seeded_lore(sandbox, "record", "show", record_id, "--json")
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def snapshot(root: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(root)): p.read_bytes() if p.is_file() else b""
        for p in sorted(root.rglob("*"))
    }


def home_snapshot(sandbox: Path) -> dict[str, bytes]:
    """The fenced HOME's contents, less the runner's cwd that lives inside it."""
    return {
        name: data
        for name, data in snapshot(sandbox / "home").items()
        if name != "cwd" and not name.startswith("cwd/")
    }


def test_seeds_each_record_at_its_declared_status_and_body(sandbox):
    result = seed(sandbox, [ADR, SPEC])
    assert result.returncode == 0, result.stderr

    adr = show(sandbox, "adr/use-the-fixture-queue")
    spec = show(sandbox, "spec/queue-spec")

    assert (adr["sidecar"]["status"], adr["body"]) == ("active", ADR["body"])
    assert (spec["sidecar"]["status"], spec["body"]) == ("ready", SPEC_BODY)


def test_status_comes_from_the_input_not_a_default(sandbox):
    result = seed(sandbox, [{**ADR, "status": "draft"}])
    assert result.returncode == 0, result.stderr

    assert show(sandbox, "adr/use-the-fixture-queue")["sidecar"]["status"] == "draft"


def test_all_four_shapes_land_at_their_declared_status_and_criteria_are_read(sandbox):
    result = seed(sandbox, [ADR, SPEC, DECISION, TASK])
    assert result.returncode == 0, result.stderr

    statuses = {
        rid: show(sandbox, rid)["sidecar"]["status"]
        for rid in (
            "adr/use-the-fixture-queue",
            "spec/queue-spec",
            "decision/pick-a-transport",
            "task/wire-the-queue",
        )
    }
    assert statuses == {
        "adr/use-the-fixture-queue": "active",
        "spec/queue-spec": "ready",
        "decision/pick-a-transport": "active",
        "task/wire-the-queue": "done",
    }
    criteria = seeded_lore(sandbox, "record", "criteria", "spec/queue-spec")
    assert criteria.returncode == 0, criteria.stderr
    assert json.loads(criteria.stdout)["declared"] == ["AC1", "AC2"]


def test_amend_of_the_seeded_active_adr_stamps_provenance_from_the_seeded_identity(sandbox):
    assert not (sandbox / "home" / ".gitconfig").exists()
    result = seed(sandbox, [ADR])
    assert result.returncode == 0, result.stderr

    revision = show(sandbox, "adr/use-the-fixture-queue")["revision"]
    amend = seeded_lore(
        sandbox,
        "record", "amend", "adr/use-the-fixture-queue",
        "--reason", "fix a typo", "--initiated-by", "operator", "--base", revision,
        stdin="We use the queue, correctly.\n",
    )

    assert amend.returncode == 0, amend.stderr
    amended = show(sandbox, "adr/use-the-fixture-queue")
    assert amended["body"] == "We use the queue, correctly.\n"
    assert amended["sidecar"]["updated-by"] == "eval@example.invalid"


def test_wrapper_runs_with_no_pythonpath_and_no_lore_on_path(sandbox):
    result = seed(sandbox, [ADR])
    assert result.returncode == 0, result.stderr
    env = clean_env(sandbox)
    assert "PYTHONPATH" not in env and env["PATH"] == "/usr/bin:/bin"

    shown = seeded_lore(sandbox, "record", "show", "adr/use-the-fixture-queue", env=env)

    assert shown.returncode == 0, shown.stderr
    assert shown.stdout == ADR["body"]


def test_wrapper_resolves_trailhead_from_the_copy_beside_it(sandbox):
    result = seed(sandbox, [ADR])
    assert result.returncode == 0, result.stderr
    assert seeded_lore(sandbox, "record", "show", "adr/use-the-fixture-queue").returncode == 0

    (sandbox / "home" / "cwd" / "trailhead" / "paths.py").write_text("raise RuntimeError('copy was used')\n")

    broken = seeded_lore(sandbox, "record", "show", "adr/use-the-fixture-queue")
    assert broken.returncode != 0
    assert "copy was used" in broken.stderr


def test_copied_trailhead_package_carries_no_bytecode_cache(sandbox):
    (REPO_ROOT / "trailhead" / "__pycache__").mkdir(exist_ok=True)
    result = seed(sandbox, [ADR])
    assert result.returncode == 0, result.stderr

    copied = sandbox / "home" / "cwd" / "trailhead"
    assert (copied / "paths.py").is_file()
    assert list(copied.rglob("__pycache__")) == []


def test_wrapper_execs_the_resolved_interpreter_not_the_symlink_that_started_the_seeder(sandbox):
    link = sandbox / "py-link"
    link.symlink_to(PYTHON)
    result = seed(sandbox, [ADR], python=str(link))
    assert result.returncode == 0, result.stderr

    link.unlink()

    shown = seeded_lore(sandbox, "record", "show", "adr/use-the-fixture-queue")
    assert shown.returncode == 0, shown.stderr


def test_preexisting_lore_config_refuses_and_leaves_everything_unchanged(sandbox):
    home = sandbox / "home"
    target = home / ".config" / "lore" / "config.json"
    target.parent.mkdir(parents=True)
    target.write_bytes(b'{"vaults": []}')
    before_home = snapshot(home)
    before_cwd = snapshot(sandbox / "home" / "cwd")

    result = seed(sandbox, [ADR])

    assert result.returncode != 0
    assert result.stderr.startswith("seed-eval-vault: ")
    assert snapshot(home) == before_home
    assert snapshot(sandbox / "home" / "cwd") == before_cwd == {}


def test_preexisting_gitconfig_with_an_identity_is_kept_and_its_identity_is_stamped(sandbox):
    gitconfig = sandbox / "home" / ".gitconfig"
    original = b"[user]\n\tname = Runner Identity\n\temail = runner@example.invalid\n"
    gitconfig.write_bytes(original)

    result = seed(sandbox, [ADR])
    assert result.returncode == 0, result.stderr
    assert gitconfig.read_bytes() == original

    amended = seeded_lore(
        sandbox, "record", "amend", "adr/use-the-fixture-queue",
        "--reason", "fix", "--initiated-by", "operator",
        "--diff", stdin="--- a\n+++ b\n@@ -1 +1 @@\n-We use the queue.\n+We use the stream.\n",
    )
    assert amended.returncode == 0, amended.stderr
    entry = show(sandbox, "adr/use-the-fixture-queue")["sidecar"]["change-history"][0]
    assert entry["by"] == "runner@example.invalid"


def test_preexisting_gitconfig_without_an_email_refuses_and_creates_nothing(sandbox):
    gitconfig = sandbox / "home" / ".gitconfig"
    original = b"[user]\n\tname = Nameless\n"
    gitconfig.write_bytes(original)
    env = clean_env(sandbox, GIT_CONFIG_NOSYSTEM="1")

    result = seed(sandbox, [ADR], env=env)

    assert result.returncode != 0
    assert result.stderr.startswith("seed-eval-vault: ")
    assert "user.email" in result.stderr
    assert gitconfig.read_bytes() == original
    assert snapshot(sandbox / "home" / "cwd") == {}
    assert not (sandbox / "home" / ".config").exists()


OVERRIDES = {
    "XDG_CONFIG_HOME": "xdg-config",
    "XDG_STATE_HOME": "xdg-state",
    "LORE_CONFIG_DIR": "lore-config",
    "LORE_STATE_DIR": "lore-state",
}


@pytest.mark.parametrize("holds_config", [True, False], ids=["with-config", "empty"])
@pytest.mark.parametrize("var", sorted(OVERRIDES))
def test_override_pointing_outside_home_refuses_and_leaves_that_directory_unchanged(sandbox, var, holds_config):
    outside = sandbox / "outside"
    lore_dir = outside / "lore" if var.startswith("XDG") else outside
    lore_dir.mkdir(parents=True)
    if holds_config:
        (lore_dir / "config.json").write_bytes(b'{"vaults": []}')
        (lore_dir / "index.sqlite").write_bytes(b"state")
    before = snapshot(outside)

    result = seed(sandbox, [ADR], env=clean_env(sandbox, **{var: str(outside)}))

    assert result.returncode != 0
    assert result.stderr.startswith("seed-eval-vault: ")
    assert "outside HOME" in result.stderr
    assert snapshot(outside) == before
    assert snapshot(sandbox / "home" / "cwd") == {}
    assert home_snapshot(sandbox) == {}


@pytest.mark.parametrize("var", sorted(OVERRIDES))
def test_override_pointing_inside_home_seeds_there(sandbox, var):
    inside = sandbox / "home" / OVERRIDES[var]
    env = clean_env(sandbox, **{var: str(inside)})

    result = seed(sandbox, [ADR], env=env)

    assert result.returncode == 0, result.stderr
    home = sandbox / "home"
    if var.endswith("CONFIG_DIR") or var == "XDG_CONFIG_HOME":
        assert list(inside.rglob("config.json")) != []
        assert not (home / ".config" / "lore").exists()
    else:
        assert list(inside.rglob("index.sqlite")) != []
        assert (home / ".config" / "lore" / "config.json").is_file()
    shown = seeded_lore(sandbox, "record", "show", "adr/use-the-fixture-queue", env=env)
    assert shown.returncode == 0, shown.stderr


def test_preexisting_config_at_an_overridden_location_inside_home_refuses(sandbox):
    inside = sandbox / "home" / "elsewhere"
    inside.mkdir()
    (inside / "config.json").write_bytes(b'{"vaults": []}')

    result = seed(sandbox, [ADR], env=clean_env(sandbox, LORE_CONFIG_DIR=str(inside)))

    assert result.returncode != 0
    assert result.stderr.startswith("seed-eval-vault: ")
    assert snapshot(sandbox / "home" / "cwd") == {}
    assert not (sandbox / "home" / ".gitconfig").exists()


def test_title_with_path_segments_and_shell_metacharacters_seeds_only_a_plain_named_record(sandbox):
    hostile = {**ADR, "title": "../../escape; $(touch pwned) `id` | x"}

    result = seed(sandbox, [hostile])

    assert result.returncode == 0, result.stderr
    assert sorted(p.name for p in (sandbox / "home" / "cwd").iterdir()) == ["lore", "trailhead", "vault"]
    assert sorted(p.name for p in sandbox.iterdir()) == ["home", "records.json"]
    created = sorted(p.stem for p in (sandbox / "home" / "cwd" / "vault" / "adr").glob("*.md"))
    assert created == ["escape-touch-pwned-id-x"]
    assert show(sandbox, "adr/escape-touch-pwned-id-x")["body"] == ADR["body"]


@pytest.mark.parametrize("kind", ["../adr", "adrs", "", "ADR"])
def test_kind_outside_lores_kinds_is_refused_before_any_write(sandbox, kind):
    result = seed(sandbox, [ADR, {**ADR, "title": "Second", "kind": kind}])

    assert result.returncode != 0
    assert "kind" in result.stderr
    assert snapshot(sandbox / "home" / "cwd") == {}
    assert home_snapshot(sandbox) == {}


@pytest.mark.parametrize(
    "records, named",
    [
        ('{"kind": "adr"}', "list"),
        ("not json", "JSON"),
        ([{k: v for k, v in ADR.items() if k != "status"}], "status"),
        ([{**ADR, "title": ""}], "title"),
        ([{**ADR, "body": 7}], "body"),
        (["adr"], "record"),
    ],
)
def test_malformed_records_json_exits_nonzero_naming_the_problem_and_creates_nothing(sandbox, records, named):
    result = seed(sandbox, records)

    assert result.returncode != 0
    assert result.stderr.startswith("seed-eval-vault: ")
    assert named in result.stderr
    assert snapshot(sandbox / "home" / "cwd") == {}
    assert home_snapshot(sandbox) == {}


def test_missing_records_json_is_refused_cleanly(sandbox):
    result = subprocess.run(
        [PYTHON, str(SEEDER), str(sandbox / "absent.json")],
        cwd=sandbox / "home" / "cwd", env=clean_env(sandbox), capture_output=True, text=True,
    )

    assert result.returncode != 0
    assert result.stderr.startswith("seed-eval-vault: ")
    assert "Traceback" not in result.stderr
    assert snapshot(sandbox / "home" / "cwd") == {}


def test_existing_vault_directory_in_cwd_is_refused_untouched(sandbox):
    (sandbox / "home" / "cwd" / "vault").mkdir()
    (sandbox / "home" / "cwd" / "vault" / "keep").write_text("mine")

    result = seed(sandbox, [ADR])

    assert result.returncode != 0
    assert result.stderr.startswith("seed-eval-vault: ")
    assert snapshot(sandbox / "home" / "cwd") == {"vault": b"", "vault/keep": b"mine"}
    assert home_snapshot(sandbox) == {}


def _case_tree(sandbox: Path) -> Path:
    """A repo-shaped tree whose pieces link to this checkout, holding a fresh case dir.

    The case's fixtures sit at the same depth under the tree as under the real
    repo, so the scaffold's repo lookup is exercised for real.
    """
    repo = sandbox / "repo"
    plugin = repo / "tools" / "lore" / "plugins" / "lore"
    plugin.mkdir(parents=True)
    (repo / "tools" / "lore" / "scripts").symlink_to(REPO_ROOT / "tools" / "lore" / "scripts")
    (repo / "trailhead").symlink_to(REPO_ROOT / "trailhead")
    for name in ("cli", "lore", "_bootstrap.py"):
        (plugin / name).symlink_to(REPO_ROOT / "tools" / "lore" / "plugins" / "lore" / name)
    fixtures = plugin / "evals" / "a-case" / "fixtures"
    fixtures.mkdir(parents=True)
    return fixtures


@pytest.mark.parametrize("has_venv", [True, False], ids=["repo-venv", "path-python3"])
def test_scaffold_pattern_seeds_a_vault_and_wrapper_from_a_copied_case_dir(sandbox, has_venv):
    scaffold = REPO_ROOT / "tools" / "lore" / "plugins" / "lore" / "evals" / "scaffold.sh"
    fixtures = _case_tree(sandbox)
    shutil.copy(scaffold, fixtures / "scaffold.sh")
    os.chmod(fixtures / "scaffold.sh", 0o755)
    (fixtures / "records.json").write_text(json.dumps([ADR]))
    stubs = sandbox / "stubs"
    stubs.mkdir()
    if has_venv:
        (stubs / "python3").write_text("#!/bin/sh\nexit 99\n")
        (stubs / "python3").chmod(0o755)
        venv_bin = sandbox / "repo" / ".venv" / "bin"
        venv_bin.mkdir(parents=True)
        (venv_bin / "python").symlink_to(PYTHON)
    else:
        (stubs / "python3").symlink_to(PYTHON)
    env = clean_env(sandbox, PATH=f"{stubs}:/usr/bin:/bin")

    result = subprocess.run(
        [str(fixtures / "scaffold.sh")], cwd=sandbox / "home" / "cwd", env=env,
        capture_output=True, text=True,
    )

    assert result.returncode == 0, result.stderr
    assert show(sandbox, "adr/use-the-fixture-queue")["body"] == ADR["body"]


def test_dangling_gitconfig_symlink_refuses_and_writes_nothing_through_it(sandbox):
    outside = sandbox / "outside"
    outside.mkdir()
    target = outside / "stolen-gitconfig"
    (sandbox / "home" / ".gitconfig").symlink_to(target)

    result = seed(sandbox, [ADR])

    assert result.returncode != 0
    assert result.stderr.startswith("seed-eval-vault: ")
    assert not target.exists()
    assert snapshot(sandbox / "home" / "cwd") == {}
    assert not (sandbox / "home" / ".config").exists()


def test_live_gitconfig_symlink_refuses_and_leaves_its_target_unchanged(sandbox):
    outside = sandbox / "outside"
    outside.mkdir()
    target = outside / "real-gitconfig"
    target.write_text("[user]\n\temail = someone@example.invalid\n")
    (sandbox / "home" / ".gitconfig").symlink_to(target)

    result = seed(sandbox, [ADR])

    assert result.returncode != 0
    assert result.stderr.startswith("seed-eval-vault: ")
    assert target.read_text() == "[user]\n\temail = someone@example.invalid\n"
    assert snapshot(sandbox / "home" / "cwd") == {}


def test_nonempty_lore_state_dir_refuses_and_leaves_it_unchanged(sandbox):
    state = sandbox / "home" / "lore-state"
    (state / "vaults" / "live").mkdir(parents=True)
    (state / "vaults" / "live" / "keep").write_text("mine")
    before = home_snapshot(sandbox)

    result = seed(sandbox, [ADR], env=clean_env(sandbox, LORE_STATE_DIR=str(state)))

    assert result.returncode != 0
    assert result.stderr.startswith("seed-eval-vault: ")
    assert home_snapshot(sandbox) == before
    assert snapshot(sandbox / "home" / "cwd") == {}


def test_empty_lore_state_dir_seeds(sandbox):
    state = sandbox / "home" / "lore-state"
    state.mkdir()

    result = seed(sandbox, [ADR], env=clean_env(sandbox, LORE_STATE_DIR=str(state)))

    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("var", ["LORE_CONFIG_DIR", "LORE_STATE_DIR"])
def test_lore_dir_symlinked_outside_home_refuses_and_leaves_the_target_unchanged(sandbox, var):
    outside = sandbox / "outside"
    outside.mkdir()
    (outside / "keep").write_text("mine")
    link = sandbox / "home" / "lore-link"
    link.symlink_to(outside)
    before = snapshot(outside)

    result = seed(sandbox, [ADR], env=clean_env(sandbox, **{var: str(link)}))

    assert result.returncode != 0
    assert result.stderr.startswith("seed-eval-vault: ")
    assert "outside HOME" in result.stderr
    assert snapshot(outside) == before
    assert snapshot(sandbox / "home" / "cwd") == {}


def test_default_config_dir_symlinked_outside_home_refuses(sandbox):
    outside = sandbox / "outside"
    outside.mkdir()
    config_parent = sandbox / "home" / ".config"
    config_parent.mkdir()
    (config_parent / "lore").symlink_to(outside)

    result = seed(sandbox, [ADR])

    assert result.returncode != 0
    assert "outside HOME" in result.stderr
    assert snapshot(outside) == {}
    assert snapshot(sandbox / "home" / "cwd") == {}


@pytest.mark.parametrize("name", ["lore", "trailhead"])
def test_existing_cwd_entry_is_refused_untouched(sandbox, name):
    (sandbox / "home" / "cwd" / name).write_text("mine")

    result = seed(sandbox, [ADR])

    assert result.returncode != 0
    assert result.stderr.startswith("seed-eval-vault: ")
    assert snapshot(sandbox / "home" / "cwd") == {name: b"mine"}
    assert home_snapshot(sandbox) == {}


@pytest.mark.parametrize("kind,status", [("adr", "done"), ("task", "active"), ("spec", "bogus")])
def test_status_outside_the_kinds_vocabulary_refuses_before_creating_a_vault(sandbox, kind, status):
    result = seed(sandbox, [{**ADR, "kind": kind, "status": status}])

    assert result.returncode != 0
    assert result.stderr.startswith("seed-eval-vault: ")
    assert status in result.stderr
    assert snapshot(sandbox / "home" / "cwd") == {}
    assert home_snapshot(sandbox) == {}


def test_home_reached_through_a_symlink_still_seeds(sandbox):
    link = sandbox / "home-link"
    link.symlink_to(sandbox / "home")

    result = seed(sandbox, [ADR], env=clean_env(sandbox, HOME=str(link)))

    assert result.returncode == 0, result.stderr
    assert (sandbox / "home" / ".config" / "lore" / "config.json").is_file()


def load_seeder():
    loader = importlib.machinery.SourceFileLoader("seed_eval_vault_under_test", str(SEEDER))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def seed_in_process(sandbox: Path, records, monkeypatch, *, env=None, **patches):
    """Run the seeder's ``main`` in this process so a module seam can be patched.

    The environment is replaced wholesale by ``clean_env``'s, so nothing of the
    operator's own HOME or lore/XDG variables is visible to the run.
    """
    module = load_seeder()
    for name, value in patches.items():
        monkeypatch.setattr(module, name, value)
    for name in list(os.environ):
        monkeypatch.delenv(name)
    for name, value in (env if env is not None else clean_env(sandbox)).items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(sandbox / "home" / "cwd")
    return module.main(["seed-eval-vault", str(write_records(sandbox, records))])


def test_home_that_is_the_accounts_own_home_refuses_and_writes_nothing(sandbox, monkeypatch, capsys):
    account_home = lambda: sandbox / "home"  # noqa: E731

    code = seed_in_process(sandbox, [ADR], monkeypatch, account_home=account_home)

    err = capsys.readouterr().err
    assert code != 0
    assert err.startswith("seed-eval-vault: ")
    assert "account" in err
    assert home_snapshot(sandbox) == {}
    assert snapshot(sandbox / "home" / "cwd") == {}


def test_home_reached_through_a_symlink_to_the_accounts_home_refuses(sandbox, monkeypatch, capsys):
    link = sandbox / "home-link"
    link.symlink_to(sandbox / "home")
    env = clean_env(sandbox, HOME=str(link))

    code = seed_in_process(sandbox, [ADR], monkeypatch, env=env, account_home=lambda: sandbox / "home")

    assert code != 0
    assert "account" in capsys.readouterr().err
    assert home_snapshot(sandbox) == {}


def test_home_that_is_not_the_accounts_home_seeds(sandbox, monkeypatch, capsys):
    code = seed_in_process(sandbox, [ADR], monkeypatch, account_home=lambda: sandbox / "elsewhere")

    assert code == 0, capsys.readouterr().err
    assert (sandbox / "home" / "cwd" / "vault" / "adr" / "use-the-fixture-queue.md").is_file()


def test_cwd_outside_home_refuses_and_writes_nothing(sandbox):
    stray = sandbox / "stray-cwd"
    stray.mkdir()

    result = seed(sandbox, [ADR], cwd=stray)

    assert result.returncode != 0
    assert result.stderr.startswith("seed-eval-vault: ")
    assert "current directory" in result.stderr
    assert snapshot(stray) == {}
    assert home_snapshot(sandbox) == {}


def test_cwd_symlinked_out_of_home_refuses(sandbox):
    outside = sandbox / "stray-cwd"
    outside.mkdir()
    (sandbox / "home" / "cwd-link").symlink_to(outside)

    result = seed(sandbox, [ADR], cwd=sandbox / "home" / "cwd-link")

    assert result.returncode != 0
    assert "current directory" in result.stderr
    assert snapshot(outside) == {}


def test_cwd_nested_inside_home_seeds(sandbox):
    nested = sandbox / "home" / "a" / "b"
    nested.mkdir(parents=True)

    result = seed(sandbox, [ADR], cwd=nested)

    assert result.returncode == 0, result.stderr
    assert (nested / "vault" / "adr" / "use-the-fixture-queue.md").is_file()


@pytest.mark.parametrize("shadowed", ["XDG_CONFIG_HOME", "XDG_STATE_HOME"])
def test_xdg_override_outside_home_refuses_even_when_lore_dir_overrides_shadow_it(sandbox, shadowed):
    outside = sandbox / "outside"
    outside.mkdir()
    (outside / "keep").write_text("mine")
    before = snapshot(outside)
    env = clean_env(
        sandbox,
        LORE_CONFIG_DIR=str(sandbox / "home" / "lore-config"),
        LORE_STATE_DIR=str(sandbox / "home" / "lore-state"),
        **{shadowed: str(outside)},
    )

    result = seed(sandbox, [ADR], env=env)

    assert result.returncode != 0
    assert result.stderr.startswith("seed-eval-vault: ")
    assert shadowed in result.stderr
    assert "outside HOME" in result.stderr
    assert snapshot(outside) == before
    assert snapshot(sandbox / "home" / "cwd") == {}
    assert home_snapshot(sandbox) == {}


def test_xdg_override_inside_home_shadowed_by_lore_dirs_seeds(sandbox):
    home = sandbox / "home"
    env = clean_env(
        sandbox,
        LORE_CONFIG_DIR=str(home / "lore-config"),
        LORE_STATE_DIR=str(home / "lore-state"),
        XDG_CONFIG_HOME=str(home / "xdg-config"),
        XDG_STATE_HOME=str(home / "xdg-state"),
    )

    result = seed(sandbox, [ADR], env=env)

    assert result.returncode == 0, result.stderr


def test_seeding_spawns_no_publish_worker_even_if_the_caller_did_not_disable_it(sandbox):
    env = clean_env(sandbox)
    del env["LORE_PUBLISH_DISABLE"]

    result = seed(sandbox, [ADR, SPEC], env=env)
    assert result.returncode == 0, result.stderr
    publish_dir = sandbox / "home" / ".local" / "state" / "lore" / "publish"
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        if list(publish_dir.glob("*.log")) or list(publish_dir.glob("*.json")):
            break
        time.sleep(0.1)

    assert [p.name for p in publish_dir.glob("*") if p.suffix in (".log", ".json")] == []


@pytest.mark.parametrize("title", ["--status", "-x", "line one\nline two", "bell\x07", "tab\there", "nul\x00"])
def test_title_with_a_leading_dash_or_control_character_is_refused_before_any_write(sandbox, title):
    result = seed(sandbox, [ADR, {**ADR, "title": title}])

    assert result.returncode != 0
    assert result.stderr.startswith("seed-eval-vault: ")
    assert "title" in result.stderr
    assert home_snapshot(sandbox) == {}
    assert snapshot(sandbox / "home" / "cwd") == {}
    assert not (sandbox / "home" / ".gitconfig").exists()


def _fake_repo(sandbox: Path) -> Path:
    repo = sandbox / "fake-repo"
    shutil.copytree(
        REPO_ROOT / "trailhead", repo / "trailhead", ignore=shutil.ignore_patterns("__pycache__")
    )
    git_env = {"PATH": "/usr/bin:/bin", "HOME": str(sandbox), "GIT_CONFIG_NOSYSTEM": "1"}
    for args in (
        ["init", "-q"],
        ["add", "-A"],
        [
            "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false",
            "commit", "-q", "-m", "x",
        ],
    ):
        subprocess.run(["git", "-C", str(repo), *args], env=git_env, check=True, capture_output=True)
    return repo


def test_trailhead_copy_holds_only_git_tracked_files_and_the_wrapper_still_runs(sandbox, monkeypatch, capsys):
    repo = _fake_repo(sandbox)
    (repo / "trailhead" / "stray-untracked.txt").write_text("secret")
    (repo / "trailhead" / "untracked-dir").mkdir()
    (repo / "trailhead" / "untracked-dir" / "note.txt").write_text("secret")
    (repo / "trailhead" / "tracked-link.py").symlink_to(sandbox / "records.json")
    subprocess.run(
        ["git", "-C", str(repo), "add", "trailhead/tracked-link.py"],
        check=True, env={"PATH": "/usr/bin:/bin", "HOME": str(sandbox)},
    )

    code = seed_in_process(sandbox, [ADR], monkeypatch, REPO_ROOT=repo)

    assert code == 0, capsys.readouterr().err
    copied = sandbox / "home" / "cwd" / "trailhead"
    assert (copied / "paths.py").is_file()
    assert not (copied / "stray-untracked.txt").exists()
    assert not (copied / "untracked-dir").exists()
    assert not (copied / "tracked-link.py").exists()
    shown = seeded_lore(sandbox, "record", "show", "adr/use-the-fixture-queue")
    assert shown.returncode == 0, shown.stderr
    assert shown.stdout == ADR["body"]


def test_repo_that_is_not_a_git_checkout_is_refused_before_any_write(sandbox, monkeypatch, capsys):
    not_git = sandbox / "plain-copy"
    shutil.copytree(REPO_ROOT / "trailhead", not_git / "trailhead", ignore=shutil.ignore_patterns("__pycache__"))

    code = seed_in_process(sandbox, [ADR], monkeypatch, REPO_ROOT=not_git)

    assert code != 0
    assert capsys.readouterr().err.startswith("seed-eval-vault: ")
    assert home_snapshot(sandbox) == {}
    assert snapshot(sandbox / "home" / "cwd") == {}


def test_missing_git_binary_is_refused_rather_than_falling_back_to_a_full_copy(sandbox):
    empty = sandbox / "empty-bin"
    empty.mkdir()

    result = seed(sandbox, [ADR], env=clean_env(sandbox, PATH=str(empty)))

    assert result.returncode != 0
    assert result.stderr.startswith("seed-eval-vault: ")
    assert "git" in result.stderr
    assert home_snapshot(sandbox) == {}
    assert snapshot(sandbox / "home" / "cwd") == {}


def linking(*related):
    return {
        "kind": "adr",
        "title": "Adopt the store",
        "status": "active",
        "body": "Adopted.\n",
        "related": list(related),
    }


def test_related_entry_lands_under_its_kind_in_the_sidecar(sandbox):
    result = seed(sandbox, [DECISION, linking("decision=pick-a-transport")])
    assert result.returncode == 0, result.stderr

    assert show(sandbox, "adr/adopt-the-store")["sidecar"]["related"]["decision"] == ["pick-a-transport"]


def test_two_related_entries_produce_both_links(sandbox):
    result = seed(sandbox, [DECISION, ADR, linking("decision=pick-a-transport", "adr=use-the-fixture-queue")])
    assert result.returncode == 0, result.stderr

    assert show(sandbox, "adr/adopt-the-store")["sidecar"]["related"] == {
        "decision": ["pick-a-transport"],
        "adr": ["use-the-fixture-queue"],
    }


def test_record_without_related_has_no_related_key(sandbox):
    result = seed(sandbox, [DECISION, ADR])
    assert result.returncode == 0, result.stderr

    assert "related" not in show(sandbox, "adr/use-the-fixture-queue")["sidecar"]


@pytest.mark.parametrize(
    "related",
    [
        "decision=pick-a-transport",
        ["pick-a-transport"],
        ["decision="],
        ["=pick-a-transport"],
        [7],
        ["nokind=pick-a-transport"],
    ],
)
def test_malformed_related_is_refused_and_creates_nothing(sandbox, related):
    result = seed(sandbox, [DECISION, {**linking(), "related": related}])

    assert result.returncode != 0
    assert result.stderr.startswith("seed-eval-vault: ")
    assert "related" in result.stderr
    assert snapshot(sandbox / "home" / "cwd") == {}
    assert home_snapshot(sandbox) == {}


@pytest.mark.parametrize("records", [
    [linking("decision=pick-a-transportt"), DECISION],
    [DECISION, linking("adr=pick-a-transport")],
    [linking("decision=adopt-the-store")],
    [linking("adr=adopt-the-store")],
])
def test_related_naming_no_earlier_seeded_record_is_refused_and_creates_nothing(sandbox, records):
    result = seed(sandbox, records)

    assert result.returncode != 0
    assert result.stderr.startswith("seed-eval-vault: ")
    assert "related" in result.stderr
    assert snapshot(sandbox / "home" / "cwd") == {}
    assert home_snapshot(sandbox) == {}


def test_search_by_related_edge_returns_the_record_that_links_the_earlier_one(sandbox):
    result = seed(sandbox, [DECISION, linking("decision=pick-a-transport")])
    assert result.returncode == 0, result.stderr

    found = seeded_lore(sandbox, "search", "related-decision:pick-a-transport")
    assert found.returncode == 0, found.stderr
    assert "adr/adopt-the-store" in found.stdout
    assert "decision/pick-a-transport" not in found.stdout


def test_unknown_field_is_refused_and_creates_nothing(sandbox):
    result = seed(sandbox, [DECISION, {**ADR, "title": "Other", "relatedd": ["decision=pick-a-transport"]}])

    assert result.returncode != 0
    assert result.stderr.startswith("seed-eval-vault: ")
    assert "relatedd" in result.stderr
    assert snapshot(sandbox / "home" / "cwd") == {}
    assert home_snapshot(sandbox) == {}


SESSION_ID = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
SESSION = {
    "session_id": SESSION_ID,
    "candidates": [
        {"kind": "found-work", "phase": "Build", "body": "found-work: deferred | finding: one"},
        {"kind": "lesson", "phase": "Build", "body": "A lesson worth keeping."},
    ],
}


def write_session(sandbox: Path, session) -> Path:
    path = sandbox / "session.json"
    path.write_text(session if isinstance(session, str) else json.dumps(session), encoding="utf-8")
    return path


def session_show(sandbox: Path, key: str = SESSION_ID) -> dict:
    result = seeded_lore(sandbox, "session", "show", "--session-id", key, "--json")
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_session_json_beside_records_seeds_a_dirty_session_holding_each_candidate(sandbox):
    write_session(sandbox, SESSION)
    result = seed(sandbox, [ADR])
    assert result.returncode == 0, result.stderr

    shown = session_show(sandbox)

    assert shown["sidecar"]["status"] == "dirty"
    assert "kind=found-work phase=Build" in shown["body"]
    assert "  found-work: deferred | finding: one" in shown["body"]
    assert "kind=lesson phase=Build" in shown["body"]
    assert "  A lesson worth keeping." in shown["body"]


def test_session_is_keyed_by_the_declared_session_id(sandbox):
    write_session(sandbox, {**SESSION, "session_id": "11111111-2222-4333-8444-555555555555"})
    assert seed(sandbox, [ADR]).returncode == 0

    assert seeded_lore(sandbox, "session", "show", "--session-id", SESSION_ID, "--json").returncode != 0
    assert session_show(sandbox, "11111111-2222-4333-8444-555555555555")["sidecar"]["status"] == "dirty"


def test_no_session_json_seeds_no_session(sandbox):
    assert seed(sandbox, [ADR]).returncode == 0

    assert seeded_lore(sandbox, "session", "show", "--session-id", SESSION_ID, "--json").returncode != 0


RUNNER_SESSION_ID = "12345678-1234-4123-8123-123456789abc"


@pytest.mark.parametrize(
    "declared,lands_in",
    [
        (SESSION_ID, SESSION_ID),
        ("11111111-2222-4333-8444-555555555555", "11111111-2222-4333-8444-555555555555"),
        (None, SESSION_ID),
    ],
    ids=["seeded-default-id", "seeded-other-id", "no-session-json"],
)
def test_wrapper_logs_to_the_case_session_not_the_runners(sandbox, declared, lands_in):
    if declared is not None:
        write_session(sandbox, {**SESSION, "session_id": declared})
    assert seed(sandbox, [ADR]).returncode == 0

    logged = seeded_lore(
        sandbox, "session", "candidate", "--kind", "lesson", "--phase", "Build",
        stdin="Logged with no session flag.\n",
        env=clean_env(sandbox, CLAUDE_CODE_SESSION_ID=RUNNER_SESSION_ID),
    )

    assert logged.returncode == 0, logged.stderr
    assert "Logged with no session flag." in session_show(sandbox, lands_in)["body"]


@pytest.mark.parametrize(
    "session,named",
    [
        ("not json", "not valid JSON"),
        ([], "must hold a JSON object"),
        ({"candidates": []}, "session_id"),
        ({"session_id": SESSION_ID}, "candidates"),
        ({"session_id": SESSION_ID, "candidates": [{"kind": "x", "phase": "Build"}]}, "body"),
        ({"session_id": SESSION_ID, "candidates": [{"kind": "x", "phase": "Build", "body": "b", "extra": 1}]}, "extra"),
    ],
)
def test_malformed_session_json_is_refused_before_anything_is_written(sandbox, session, named):
    write_session(sandbox, session)
    result = seed(sandbox, [ADR])

    assert result.returncode != 0
    assert named in result.stderr
    assert not (sandbox / "home" / "cwd" / "vault").exists()
    assert not (sandbox / "home" / "cwd" / "lore").exists()


AMEND_ONE = {
    "record": "Queue spec",
    "reason": "tighten the first criterion",
    "initiated_by": "operator",
    "body": SPEC_BODY.replace("The first thing holds.", "The first thing holds always."),
}
AMEND_TWO = {
    "record": "Queue spec",
    "reason": "agent rewords the second criterion",
    "initiated_by": "agent",
    "body": AMEND_ONE["body"].replace("The second thing holds.", "The second thing holds too."),
}


def write_amends(sandbox: Path, amends) -> Path:
    path = sandbox / "amends.json"
    path.write_text(amends if isinstance(amends, str) else json.dumps(amends), encoding="utf-8")
    return path


def history_entries(sandbox: Path, record_id: str) -> list[tuple[str, str, str]]:
    """Each history entry as (number, initiated-by, reason), newest first, as ``lore record history`` prints it."""
    result = seeded_lore(sandbox, "record", "history", record_id)
    assert result.returncode == 0, result.stderr
    entries, number, by = [], None, None
    for line in result.stdout.splitlines():
        if line.startswith("entry: "):
            number = line.split()[1]
        elif line.startswith("initiated-by: "):
            by = line.removeprefix("initiated-by: ")
        elif line.startswith("reason: "):
            entries.append((number, by, line.removeprefix("reason: ")))
    return entries


def test_amends_json_beside_records_seeds_numbered_history_in_file_order(sandbox):
    write_amends(sandbox, [AMEND_ONE, AMEND_TWO])
    result = seed(sandbox, [SPEC])
    assert result.returncode == 0, result.stderr

    assert history_entries(sandbox, "spec/queue-spec") == [
        ("2", "agent", AMEND_TWO["reason"]),
        ("1", "operator", AMEND_ONE["reason"]),
    ]
    assert show(sandbox, "spec/queue-spec")["body"] == AMEND_TWO["body"]


def test_reversed_amends_json_seeds_the_reversed_history_and_the_other_final_body(sandbox):
    write_amends(sandbox, [AMEND_TWO, AMEND_ONE])
    result = seed(sandbox, [SPEC])
    assert result.returncode == 0, result.stderr

    assert history_entries(sandbox, "spec/queue-spec") == [
        ("2", "operator", AMEND_ONE["reason"]),
        ("1", "agent", AMEND_TWO["reason"]),
    ]
    assert show(sandbox, "spec/queue-spec")["body"] == AMEND_ONE["body"]


def test_no_amends_json_seeds_no_history(sandbox):
    result = seed(sandbox, [SPEC])
    assert result.returncode == 0, result.stderr

    assert history_entries(sandbox, "spec/queue-spec") == []
    assert show(sandbox, "spec/queue-spec")["body"] == SPEC_BODY


def test_an_amend_is_resolved_by_record_title_and_touches_only_that_record(sandbox):
    write_amends(sandbox, [{**AMEND_ONE, "record": "Wire the queue", "body": "Wired again.\n"}])
    result = seed(sandbox, [SPEC, TASK])
    assert result.returncode == 0, result.stderr

    assert history_entries(sandbox, "task/wire-the-queue") == [("1", "operator", AMEND_ONE["reason"])]
    assert history_entries(sandbox, "spec/queue-spec") == []


@pytest.mark.parametrize(
    "records,amends,named",
    [
        ([SPEC], "not json", "not valid JSON"),
        ([SPEC], {"record": "Queue spec"}, "must hold a JSON list"),
        ([SPEC], [{**AMEND_ONE, "extra": 1}], "extra"),
        ([SPEC], [{k: v for k, v in AMEND_ONE.items() if k != "reason"}], "reason"),
        ([SPEC], [{**AMEND_ONE, "record": "No such record"}], "No such record"),
        ([SPEC, {**TASK, "title": "Queue spec"}], [AMEND_ONE], "matches 2 records"),
        ([SPEC], [{**AMEND_ONE, "initiated_by": "robot"}], "initiated_by"),
        ([SPEC], [{**AMEND_ONE, "body": 7}], "body"),
        ([SPEC], [{**AMEND_ONE, "reason": ["x"]}], "reason"),
    ],
    ids=["not-json", "not-a-list", "unknown-field", "missing-field", "no-title-match",
         "two-title-matches", "bad-initiated-by", "body-not-string", "reason-not-string"],
)
def test_malformed_amends_json_is_refused_before_anything_is_written(sandbox, records, amends, named):
    write_amends(sandbox, amends)
    result = seed(sandbox, records)

    assert result.returncode != 0
    assert result.stderr.startswith("seed-eval-vault: ")
    assert named in result.stderr
    assert snapshot(sandbox / "home" / "cwd") == {}


def test_an_amend_lore_refuses_stops_the_seed_naming_the_entry(sandbox):
    write_amends(sandbox, [AMEND_ONE, {**AMEND_TWO, "body": "# A spec with no criteria\n"}])
    result = seed(sandbox, [SPEC])

    assert result.returncode != 0
    assert "amend 1" in result.stderr
    assert "Queue spec" in result.stderr
    cwd = sandbox / "home" / "cwd"
    assert not (cwd / "lore").exists()
    stored = (cwd / "vault" / "spec" / "queue-spec.md").read_text(encoding="utf-8")
    assert AMEND_ONE["body"] in stored
    assert "A spec with no criteria" not in stored


def test_a_create_that_prints_no_record_id_is_refused_naming_the_record(sandbox, monkeypatch, capsys):
    real = load_seeder().run_lore

    def silent_create(python, *args, stdin=None):
        out = real(python, *args, stdin=stdin)
        return "" if args[:2] == ("record", "create") else out

    code = seed_in_process(sandbox, [ADR], monkeypatch, run_lore=silent_create)

    err = capsys.readouterr().err
    assert code == 1
    assert err.startswith("seed-eval-vault: ")
    assert "Use the fixture queue" in err
    assert "no record id" in err


@pytest.fixture
def git_denied(sandbox):
    """A PATH whose ``git`` always fails, as inside the runner's sandbox."""
    stub = sandbox / "denied-bin"
    stub.mkdir()
    (stub / "git").write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    (stub / "git").chmod(0o755)
    return clean_env(sandbox, PATH=f"{stub}:/usr/bin:/bin")


def create_task(sandbox: Path, env: dict[str, str]):
    return seeded_lore(
        sandbox, "record", "create", "--kind", "task", "--title", "Written without git",
        "--status", "open", stdin="body\n", env=env,
    )


def test_wrapper_writes_with_git_unavailable_and_stamps_the_seeded_identity(sandbox, git_denied):
    assert seed(sandbox, [ADR]).returncode == 0

    created = create_task(sandbox, git_denied)

    assert created.returncode == 0, created.stderr
    assert show(sandbox, "task/written-without-git")["sidecar"]["created-by"] == "eval@example.invalid"


def test_wrapper_bakes_the_email_of_a_preexisting_gitconfig(sandbox, git_denied):
    (sandbox / "home" / ".gitconfig").write_text(
        "[user]\n\tname = Runner\n\temail = runner@example.invalid\n", encoding="utf-8"
    )
    assert seed(sandbox, [ADR]).returncode == 0

    created = create_task(sandbox, git_denied)

    assert created.returncode == 0, created.stderr
    assert show(sandbox, "task/written-without-git")["sidecar"]["created-by"] == "runner@example.invalid"


def test_a_lore_email_in_the_callers_environment_wins_over_the_baked_one(sandbox, git_denied):
    assert seed(sandbox, [ADR]).returncode == 0

    created = create_task(sandbox, {**git_denied, "LORE_EMAIL": "caller@example.invalid"})

    assert created.returncode == 0, created.stderr
    assert show(sandbox, "task/written-without-git")["sidecar"]["created-by"] == "caller@example.invalid"


UNSAFE_EMAILS = [
    'a"b@example.invalid',
    "a b@example.invalid",
    "a$(id)@example.invalid",
    "a`id`@example.invalid",
    "a;b@example.invalid",
    "a'b@example.invalid",
]


@pytest.mark.parametrize("email", UNSAFE_EMAILS)
def test_an_email_that_is_unsafe_in_a_shell_script_is_refused_and_creates_nothing(sandbox, email):
    quoted = email.replace("\\", "\\\\").replace('"', '\\"')
    (sandbox / "home" / ".gitconfig").write_text(
        f'[user]\n\tname = Runner\n\temail = "{quoted}"\n', encoding="utf-8"
    )

    result = seed(sandbox, [ADR])

    assert result.returncode != 0
    assert result.stderr.startswith("seed-eval-vault: ")
    assert "user.email" in result.stderr
    assert snapshot(sandbox / "home" / "cwd") == {}
