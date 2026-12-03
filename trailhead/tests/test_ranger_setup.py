"""Tests for `ranger setup` — the hub config + home writer. Every test fences HOME,
XDG roots and every per-app *_DIR override into tmp_path, so nothing reaches the
live install.
"""

import json
import os
import stat
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from trailhead.harness.claude_code import ClaudeCodeHarness
from trailhead.install import run_install
from trailhead.launch_profile import hub_config_path, hub_home
from trailhead.pathint import create_shims
from trailhead.ranger.cli import main
from trailhead.ranger.config import (
    HubConfig,
    HubConfigError,
    list_hub_accounts,
    read_hub_config,
)


def _env(tmp_path: Path) -> dict[str, str]:
    root = tmp_path / "fence"
    return {
        "HOME": str(root / "home"),
        "XDG_CONFIG_HOME": str(root / "config"),
        "XDG_STATE_HOME": str(root / "state"),
        "XDG_CACHE_HOME": str(root / "cache"),
        "RANGER_CONFIG_DIR": str(root / "ranger-config"),
        "RANGER_STATE_DIR": str(root / "ranger-state"),
        "RANGER_CACHE_DIR": str(root / "ranger-cache"),
        "CAMP_CONFIG_DIR": str(root / "camp-config"),
        "CAMP_STATE_DIR": str(root / "camp-state"),
        "CAMP_CACHE_DIR": str(root / "camp-cache"),
        "PATH": os.environ.get("PATH", ""),
    }


def _setup(env, account="a", launch="default", name="Hub A", capsys=None):
    rc = main(
        ["setup", "--account", account, "--launch-account", launch, "--name", name],
        env=env,
    )
    return rc


def _write_camp_group(env, group, account):
    groups = Path(env["CAMP_CONFIG_DIR"]) / "groups"
    groups.mkdir(parents=True, exist_ok=True)
    (groups / f"{group}.toml").write_text(f'[launch]\naccount = "{account}"\n')


def test_setup_writes_config_with_given_values_and_creates_home_0700(tmp_path):
    env = _env(tmp_path)
    assert _setup(env, "a", "default", "Hub A") == 0
    path = hub_config_path("a", env=env)
    assert json.loads(path.read_text()) == {
        "name": "Hub A",
        "account": "a",
        "launch_account": "default",
    }
    home = hub_home("a", env=env)
    assert home.is_dir()
    assert stat.S_IMODE(home.stat().st_mode) == 0o700
    assert str(path).startswith(str(tmp_path / "fence"))


def test_setup_for_two_accounts_keeps_each_independent(tmp_path):
    env = _env(tmp_path)
    assert _setup(env, "a", "default", "Hub A") == 0
    assert _setup(env, "b", "/srv/claude-b", "Hub B") == 0
    assert json.loads(hub_config_path("a", env=env).read_text())["name"] == "Hub A"
    assert json.loads(hub_config_path("b", env=env).read_text())["launch_account"] == "/srv/claude-b"
    assert hub_home("a", env=env).is_dir() and hub_home("b", env=env).is_dir()
    assert list_hub_accounts(env=env) == ["a", "b"]


def test_identical_rerun_succeeds_and_leaves_the_file_untouched(tmp_path, capsys):
    env = _env(tmp_path)
    assert _setup(env) == 0
    path = hub_config_path("a", env=env)
    before = path.read_bytes()
    mtime = path.stat().st_mtime_ns
    assert _setup(env) == 0
    assert path.read_bytes() == before
    assert path.stat().st_mtime_ns == mtime


def test_different_values_refuse_naming_the_file_and_leave_it_unchanged(tmp_path, capsys):
    env = _env(tmp_path)
    assert _setup(env, "a", "default") == 0
    path = hub_config_path("a", env=env)
    before = path.read_bytes()
    capsys.readouterr()
    assert _setup(env, "a", "/srv/other") != 0
    err = capsys.readouterr().err
    assert err.startswith("ranger: ")
    assert str(path) in err
    assert path.read_bytes() == before


def test_a_different_name_also_refuses(tmp_path, capsys):
    env = _env(tmp_path)
    assert _setup(env, "a", "default", "Hub A") == 0
    path = hub_config_path("a", env=env)
    before = path.read_bytes()
    assert _setup(env, "a", "default", "Renamed") != 0
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "content",
    ["{not json", "[]", '{"name": "x"}', '{"name": 1, "account": "a", "launch_account": "default"}'],
)
def test_malformed_existing_config_refuses_naming_the_file(tmp_path, capsys, content):
    env = _env(tmp_path)
    path = hub_config_path("a", env=env)
    path.parent.mkdir(parents=True)
    path.write_text(content)
    assert _setup(env, "a", "default") != 0
    err = capsys.readouterr().err
    assert err.startswith("ranger: ")
    assert str(path) in err
    assert path.read_text() == content


@pytest.mark.parametrize(
    "account,launch",
    [
        ("Bad_Account", "default"),
        ("-lead", "default"),
        ("a", "relative/path"),
        ("a", "~user/x"),
        ("a", "/srv/ok\x07bell"),
        ("a", "/srv/ok\x00nul"),
        ("a", ""),
    ],
)
def test_invalid_account_or_launch_account_is_refused_and_nothing_is_written(
    tmp_path, capsys, account, launch
):
    env = _env(tmp_path)
    assert _setup(env, account, launch) != 0
    assert capsys.readouterr().err.startswith("ranger: ")
    for key in ("RANGER_CONFIG_DIR", "RANGER_STATE_DIR"):
        assert not Path(env[key]).exists()


@pytest.mark.parametrize("launch", ["default", "/srv/claude-a", "~", "~/accounts/a"])
def test_launch_account_shapes_that_are_accepted(tmp_path, launch):
    env = _env(tmp_path)
    assert _setup(env, "a", launch) == 0
    assert read_hub_config("a", env=env).launch_account == launch


def test_undeclared_launch_account_is_written_with_a_warning(tmp_path, capsys):
    env = _env(tmp_path)
    _write_camp_group(env, "g", "/srv/other")
    assert _setup(env, "a", "/srv/claude-a") == 0
    err = capsys.readouterr().err
    assert "ranger: warning:" in err
    assert "/srv/claude-a" in err
    assert read_hub_config("a", env=env).launch_account == "/srv/claude-a"


def test_launch_account_a_camp_group_declares_gets_no_warning(tmp_path, capsys):
    env = _env(tmp_path)
    _write_camp_group(env, "g", "/srv/claude-a")
    assert _setup(env, "a", "/srv/claude-a") == 0
    assert "warning" not in capsys.readouterr().err


def test_tilde_launch_account_matches_a_group_declaring_its_expansion(tmp_path, capsys):
    env = _env(tmp_path)
    _write_camp_group(env, "g", f"{env['HOME']}/acct")
    assert _setup(env, "a", "~/acct") == 0
    assert "warning" not in capsys.readouterr().err


def test_default_launch_account_never_warns(tmp_path, capsys):
    env = _env(tmp_path)
    assert _setup(env, "a", "default") == 0
    assert "warning" not in capsys.readouterr().err


def test_unparseable_camp_group_does_not_block_setup(tmp_path, capsys):
    env = _env(tmp_path)
    groups = Path(env["CAMP_CONFIG_DIR"]) / "groups"
    groups.mkdir(parents=True)
    (groups / "broken.toml").write_text("[launch\n")
    assert _setup(env, "a", "/srv/claude-a") == 0
    assert "ranger: warning:" in capsys.readouterr().err


def test_default_round_trips_through_the_reader_to_the_unset_binding(tmp_path):
    env = _env(tmp_path)
    assert _setup(env, "a", "default") == 0
    stored = read_hub_config("a", env=env).launch_account
    assert stored == "default"
    harness = ClaudeCodeHarness()
    account = None if stored == "default" else stored
    assert harness.session_launch_env_set(account, env=env) == {}


def test_declared_launch_account_round_trips_to_a_config_dir_binding(tmp_path):
    env = _env(tmp_path)
    assert _setup(env, "a", "/srv/claude-a") == 0
    stored = read_hub_config("a", env=env).launch_account
    account = None if stored == "default" else stored
    assert ClaudeCodeHarness().session_launch_env_set(account, env=env) == {
        "CLAUDE_CONFIG_DIR": "/srv/claude-a"
    }


def test_reader_returns_the_record_and_refuses_absent_and_malformed(tmp_path):
    env = _env(tmp_path)
    with pytest.raises(HubConfigError, match="a.json"):
        read_hub_config("a", env=env)
    assert _setup(env, "a", "default", "Hub A") == 0
    assert read_hub_config("a", env=env) == HubConfig(
        name="Hub A", account="a", launch_account="default"
    )
    hub_config_path("a", env=env).write_text("{")
    with pytest.raises(HubConfigError, match="a.json"):
        read_hub_config("a", env=env)


def test_lister_is_empty_without_hubs_and_ignores_non_account_files(tmp_path):
    env = _env(tmp_path)
    assert list_hub_accounts(env=env) == []
    assert _setup(env, "b") == 0
    assert _setup(env, "a") == 0
    hub_config_path("a", env=env).with_name("Notes.txt").write_text("x")
    hub_config_path("a", env=env).with_name(".a.json.tmp").write_text("x")
    assert list_hub_accounts(env=env) == ["a", "b"]


def test_a_failed_write_leaves_no_partial_config(tmp_path, monkeypatch, capsys):
    env = _env(tmp_path)

    def boom(*a, **k):
        raise OSError("disk full")

    # Patched by path: the failure under test is the rename after the temp file
    # was written. `write_hub_config` re-asserts 0700 on the config dir first, so
    # a read-only directory cannot reach the write, and a non-empty directory at
    # the target is refused earlier as "already configured".
    monkeypatch.setattr(os, "replace", boom)
    assert _setup(env, "a") != 0
    assert capsys.readouterr().err.startswith("ranger: ")
    assert not hub_config_path("a", env=env).exists()
    assert list(hub_config_path("a", env=env).parent.iterdir()) == []


def test_missing_arguments_print_a_ranger_prefixed_error(tmp_path, capsys):
    rc = main(["setup", "--account", "a"], env=_env(tmp_path))
    assert rc != 0
    assert capsys.readouterr().err.startswith("ranger: ")


def test_ranger_shim_from_the_install_path_runs_setup(tmp_path):  # inert-gate: allow wiring seam smoke
    env = _env(tmp_path)
    run_env = {**env, "TRAILHEAD_STATE_DIR": str(tmp_path / "th-state"),
               "TRAILHEAD_CLAUDE_DIR": str(tmp_path / "claude-dir")}
    (tmp_path / "fence" / "home").mkdir(parents=True)
    with (
        patch("trailhead.install.wire"),
        patch("trailhead.install.detect_harnesses", return_value=[]),
        patch("trailhead.install.run_lore_init", return_value=(0, "")),
        patch("trailhead.install.write_stamp", return_value=None),
        patch("trailhead.install.create_shims", wraps=create_shims),
    ):
        run_install(env=run_env, quiet=True)
    shim = Path(run_env["TRAILHEAD_STATE_DIR"]) / "bin" / "ranger"
    result = subprocess.run(
        [str(shim), "setup", "--account", "a", "--launch-account", "default", "--name", "Hub A"],
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(hub_config_path("a", env=env).read_text())["name"] == "Hub A"


# --- the bot identity store: `ranger forge-identity set` ---------------------------------------

import io  # noqa: E402

from trailhead.launch_profile import HUB_PROFILE, RITUAL_PROFILE, outpost_state, resolve_profile  # noqa: E402
from trailhead.ranger.forge_identity import (  # noqa: E402
    ForgeIdentity,
    ForgeIdentityError,
    identity_dir,
    MergeIdentity,
    identity_path,
    read_forge_identity,
    read_merge_identity,
)

FORGE_CONTRACT = json.loads((Path(__file__).parent / "fixtures" / "ranger-contract.json").read_text())["forge"]
TOKEN = "github_pat_11ABCDEF_secretvalue0123"


def _set_identity(env, token=TOKEN, account="a", login="acme-bot"):
    return main(
        ["forge-identity", "set", "--account", account, f"--login={login}"],
        env=env,
        stdin=io.StringIO(token),
    )


def test_forge_identity_set_stores_login_and_token_0600_and_the_reader_returns_them(tmp_path, capsys):
    env = _env(tmp_path)
    assert _set_identity(env, token=TOKEN + "\n") == 0
    stored = identity_path("a", env=env)
    assert stat.S_IMODE(stored.stat().st_mode) == 0o600
    assert stat.S_IMODE(stored.parent.stat().st_mode) == 0o700
    assert read_forge_identity("a", env=env) == ForgeIdentity(login="acme-bot", token=TOKEN)
    out = capsys.readouterr()
    assert TOKEN not in out.out + out.err
    assert "acme-bot" in out.out


def test_forge_identity_set_twice_replaces_the_first_identity(tmp_path):
    env = _env(tmp_path)
    assert _set_identity(env, token="first_token_1", login="bot-one") == 0
    assert _set_identity(env, token="second_token_2", login="bot-two") == 0
    assert read_forge_identity("a", env=env) == ForgeIdentity(login="bot-two", token="second_token_2")
    assert stat.S_IMODE(identity_path("a", env=env).stat().st_mode) == 0o600


def test_identities_of_two_accounts_are_independent(tmp_path):
    env = _env(tmp_path)
    assert _set_identity(env, token="token_for_a", account="a", login="bot-a") == 0
    assert _set_identity(env, token="token_for_b", account="b", login="bot-b") == 0
    assert read_forge_identity("a", env=env).token == "token_for_a"
    assert read_forge_identity("b", env=env).login == "bot-b"


@pytest.mark.parametrize("stdin_text", ["", "\n", "  \t\n"])
def test_forge_identity_set_with_no_token_on_stdin_refuses_naming_the_fix_and_writes_nothing(
    tmp_path, capsys, stdin_text
):
    env = _env(tmp_path)
    assert _set_identity(env, token=stdin_text) == 1
    err = capsys.readouterr().err
    assert "no token on stdin" in err
    assert "ranger forge-identity set --account a --login acme-bot" in err
    assert not identity_path("a", env=env).exists()


def test_a_refused_second_set_leaves_the_first_identity_in_place(tmp_path):
    env = _env(tmp_path)
    assert _set_identity(env, token="first_token_1", login="bot-one") == 0
    assert _set_identity(env, token="") == 1
    assert read_forge_identity("a", env=env) == ForgeIdentity(login="bot-one", token="first_token_1")


@pytest.mark.parametrize("token", ["has space", 'quo"te', "new\nline", "tok#en"])
def test_forge_identity_set_refuses_a_token_that_would_not_survive_a_config_file(tmp_path, capsys, token):
    env = _env(tmp_path)
    assert _set_identity(env, token=token) == 1
    assert "token" in capsys.readouterr().err
    assert not identity_path("a", env=env).exists()


@pytest.mark.parametrize("login", ["", "-bot", "bo t", "bot;rm", "a/b"])
def test_forge_identity_set_refuses_a_login_that_is_not_a_github_login(tmp_path, capsys, login):
    env = _env(tmp_path)
    assert _set_identity(env, login=login) == 1
    assert "login" in capsys.readouterr().err
    assert not identity_path("a", env=env).exists()


def test_forge_identity_set_accepts_a_bot_app_login(tmp_path):
    env = _env(tmp_path)
    assert _set_identity(env, login="acme-app[bot]") == 0
    assert read_forge_identity("a", env=env).login == "acme-app[bot]"


def test_forge_identity_set_refuses_a_symlinked_identity_directory_and_writes_nothing_through_it(tmp_path, capsys):
    env = _env(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    link = identity_dir("a", env=env)
    link.parent.mkdir(parents=True)
    link.symlink_to(elsewhere)
    assert _set_identity(env) == 1
    assert "symlink" in capsys.readouterr().err
    assert list(elsewhere.iterdir()) == []


def test_reading_an_account_with_no_identity_names_the_command_that_fixes_it(tmp_path):
    with pytest.raises(ForgeIdentityError, match=r"ranger forge-identity set --account a --login"):
        read_forge_identity("a", env=_env(tmp_path))


@pytest.mark.parametrize(
    "stored",
    [
        {"login": "acme-bot", "token": 'abc"\n    git_protocol: ssh'},
        {"login": 'bot"\nevil: 1', "token": "token_ok_1"},
        {"login": "acme-bot", "token": "has space"},
    ],
    ids=["token-injects-a-key", "login-injects-a-key", "token-with-a-space"],
)
def test_reading_a_hand_edited_identity_a_forge_would_not_issue_refuses_naming_the_fix(tmp_path, stored):
    env = _env(tmp_path)
    assert _set_identity(env) == 0
    identity_path("a", env=env).write_text(json.dumps(stored))
    with pytest.raises(ForgeIdentityError, match=r"ranger forge-identity set --account a --login") as exc:
        read_forge_identity("a", env=env)
    assert stored["token"] not in str(exc.value)


def _loosen(path, mode):
    path.chmod(mode)


@pytest.mark.parametrize(
    "tamper",
    [
        lambda env: _loosen(identity_path("a", env=env), 0o644),
        lambda env: _loosen(identity_path("a", env=env), 0o660),
        lambda env: _loosen(identity_dir("a", env=env), 0o755),
        lambda env: _loosen(identity_dir("a", env=env), 0o770),
    ],
    ids=["file-0644", "file-0660", "dir-0755", "dir-0770"],
)
def test_reading_an_identity_stored_with_loose_permissions_refuses_naming_the_remedy(tmp_path, tamper):
    env = _env(tmp_path)
    assert _set_identity(env) == 0
    tamper(env)
    with pytest.raises(ForgeIdentityError, match=r"chmod|ranger forge-identity set --account a --login") as exc:
        read_forge_identity("a", env=env)
    assert TOKEN not in str(exc.value)


def test_reading_an_identity_that_is_a_symlink_refuses_without_following_it(tmp_path):
    env = _env(tmp_path)
    assert _set_identity(env) == 0
    real = tmp_path / "elsewhere.json"
    real.write_text(json.dumps({"login": "acme-bot", "token": TOKEN}))
    real.chmod(0o600)
    stored = identity_path("a", env=env)
    stored.unlink()
    stored.symlink_to(real)
    with pytest.raises(ForgeIdentityError, match=r"ranger forge-identity set --account a --login"):
        read_forge_identity("a", env=env)


def test_reading_an_identity_directory_that_is_a_symlink_refuses(tmp_path):
    env = _env(tmp_path)
    assert _set_identity(env) == 0
    directory = identity_dir("a", env=env)
    moved = tmp_path / "moved"
    directory.rename(moved)
    directory.symlink_to(moved)
    with pytest.raises(ForgeIdentityError, match=r"symlink"):
        read_forge_identity("a", env=env)


def test_reading_an_identity_that_is_not_a_regular_file_refuses_without_opening_it(tmp_path):
    env = _env(tmp_path)
    assert _set_identity(env) == 0
    stored = identity_path("a", env=env)
    stored.unlink()
    os.mkfifo(stored, 0o600)
    with pytest.raises(ForgeIdentityError, match=r"regular file"):
        read_forge_identity("a", env=env)


def test_reading_a_malformed_identity_file_is_a_named_error_that_does_not_echo_its_content(tmp_path):
    env = _env(tmp_path)
    assert _set_identity(env) == 0
    identity_path("a", env=env).write_text("{not json " + TOKEN)
    with pytest.raises(ForgeIdentityError) as exc:
        read_forge_identity("a", env=env)
    assert TOKEN not in str(exc.value)


@pytest.mark.parametrize("profile", [HUB_PROFILE, RITUAL_PROFILE], ids=["hub", "ritual"])
@pytest.mark.parametrize("account", ["a", "acct-two"])
def test_every_launched_session_is_read_denied_the_identity_store(tmp_path, profile, account):
    env = _env(tmp_path)
    assert _setup(env, account) == 0
    resolved = resolve_profile(profile, account, env=env, platform="linux", without_workspace=True)
    store = identity_path(account, env=env)
    assert any(store.is_relative_to(denied) for denied in resolved.read_denied)


@pytest.mark.parametrize("account", ["a", "acct-two"])
def test_the_identity_store_sits_where_the_contract_fixture_says_under_outposts_state(tmp_path, account):
    env = _env(tmp_path)
    relative = identity_path(account, env=env).relative_to(outpost_state(env=env))
    assert str(relative) == FORGE_CONTRACT["identity_store"].replace("<account>", account)
    assert _set_identity(env, account=account) == 0
    stored = identity_path(account, env=env)
    assert oct(stat.S_IMODE(stored.stat().st_mode)) == "0o" + FORGE_CONTRACT["identity_file_mode"].lstrip("0")
    assert oct(stat.S_IMODE(stored.parent.stat().st_mode)) == "0o" + FORGE_CONTRACT["identity_dir_mode"].lstrip("0")


# --- the merge identity slot: `ranger forge-identity set --purpose merge` ----------------------

import subprocess as _sp  # noqa: E402

MERGE_TOKEN = "github_pat_11MERGE_mergesecret456"
NO_STATUS_WRITE = (
    1,
    '{"message":"Resource not accessible"}',
    "gh: Resource not accessible by personal access token (HTTP 403)",
)
STATUS_WRITE_ALLOWED = (1, '{"message":"No commit found"}', "gh: No commit found for SHA (HTTP 422)")
PUSH_ONLY = {"admin": False, "maintain": False, "push": True, "triage": True, "pull": True}


class _Probe:
    """Recorded GitHub answers for the merge-identity probe, keyed by the checkout's owner/repo."""

    def __init__(self, repos=None, default_status=NO_STATUS_WRITE):
        self.repos = repos if repos is not None else {"acme/widgets": {"permissions": PUSH_ONLY}}
        self.default_status = default_status
        self.calls: list[tuple[list[str], dict]] = []
        self.hosts_seen: list[str] = []

    def __call__(self, cmd, **kwargs):
        self.calls.append((cmd, kwargs))
        env = kwargs.get("env") or {}
        if "GH_CONFIG_DIR" in env:
            self.hosts_seen.append((Path(env["GH_CONFIG_DIR"]) / "hosts.yml").read_text())
        if cmd[:4] == ["git", "remote", "get-url", "origin"]:
            name = Path(kwargs["cwd"]).name
            return _sp.CompletedProcess(cmd, 0, f"git@github.com:acme/{name}.git\n", "")
        assert cmd[:2] == ["gh", "api"], cmd
        path = next(a for a in cmd[2:] if a.startswith("repos/"))
        repo = path.split("/")[1] + "/" + path.split("/")[2]
        answer = self.repos.get(repo)
        if "POST" in cmd:
            rc, out, err = (answer or {}).get("status", self.default_status)
            return _sp.CompletedProcess(cmd, rc, out, err)
        if answer is None or "read" in answer:
            rc, out, err = (answer or {}).get("read", (1, "", "gh: Not Found (HTTP 404)"))
            return _sp.CompletedProcess(cmd, rc, out, err)
        return _sp.CompletedProcess(cmd, 0, json.dumps({"permissions": answer["permissions"]}), "")


def _set_merge(
    env, runner, *, token=MERGE_TOKEN, login="acme-merger", operator="tom-duffield", repos=("/src/widgets",), extra=()
):
    argv = ["forge-identity", "set", "--purpose", "merge", "--account", "a", f"--login={login}"]
    if operator is not None:
        argv.append(f"--operator-login={operator}")
    for repo in repos:
        argv += ["--repo", repo]
    return main([*argv, *extra], env=env, stdin=io.StringIO(token), runner=runner)


@pytest.mark.parametrize("login", ['bo"t', "bo\nt", "bo:t"])
def test_an_identity_built_with_a_quote_newline_or_colon_in_its_login_is_refused_at_construction(login):
    with pytest.raises(ForgeIdentityError, match="login"):
        ForgeIdentity(login=login, token=TOKEN)


@pytest.mark.parametrize("token", ['to"ken', "to\nken", "to:ken", ""])
def test_an_identity_built_with_a_quote_newline_or_colon_in_its_token_is_refused_at_construction(token):
    with pytest.raises(ForgeIdentityError, match="token"):
        ForgeIdentity(login="acme-bot", token=token)


def test_a_push_only_identity_that_cannot_write_a_status_is_stored_as_the_merge_identity_beside_the_untouched_bot(
    tmp_path, capsys
):
    env = _env(tmp_path)
    assert _set_identity(env) == 0
    probe = _Probe()
    assert _set_merge(env, probe) == 0
    assert read_merge_identity("a", env=env) == MergeIdentity(
        login="acme-merger", token=MERGE_TOKEN, operator_login="tom-duffield"
    )
    assert read_forge_identity("a", env=env) == ForgeIdentity(login="acme-bot", token=TOKEN)
    stored = identity_path("a", env=env, purpose="merge")
    assert stat.S_IMODE(stored.stat().st_mode) == 0o600 and stored != identity_path("a", env=env)
    assert probe.hosts_seen and all('user: "acme-merger"' in text for text in probe.hosts_seen)
    assert MERGE_TOKEN not in json.dumps([cmd for cmd, _ in probe.calls])
    out = capsys.readouterr()
    assert MERGE_TOKEN not in out.out + out.err


@pytest.mark.parametrize(
    "answers, reason",
    [
        ({"acme/widgets": {"permissions": {**PUSH_ONLY, "admin": True}}}, "admin"),
        ({"acme/widgets": {"permissions": {**PUSH_ONLY, "maintain": True}}}, "maintain"),
        ({"acme/widgets": {"permissions": PUSH_ONLY, "status": STATUS_WRITE_ALLOWED}}, "it can write a commit status"),
        ({"acme/widgets": {"permissions": PUSH_ONLY, "status": (0, "{}", "")}}, "it can write a commit status"),
        (
            {"acme/widgets": {"permissions": PUSH_ONLY, "status": (1, "", "gh: server error (HTTP 500)")}},
            "could not tell",
        ),
        (
            {"acme/widgets": {"permissions": PUSH_ONLY, "status": (1, "", "gh: API rate limit exceeded (HTTP 403)")}},
            "could not tell",
        ),
        (
            {
                "acme/widgets": {
                    "permissions": PUSH_ONLY,
                    "status": (1, "", "gh: Resource protected by organization SAML enforcement (HTTP 403)"),
                }
            },
            "could not tell",
        ),
        ({}, "read"),
    ],
    ids=[
        "admin",
        "maintain",
        "status-422",
        "status-written",
        "status-unknown",
        "rate-limited-403",
        "sso-403",
        "unreadable",
    ],
)
def test_a_merge_identity_that_can_administer_or_write_statuses_or_cannot_be_probed_is_refused_naming_the_repository(
    tmp_path, capsys, answers, reason
):
    env = _env(tmp_path)
    assert _set_identity(env) == 0
    assert _set_merge(env, _Probe(answers)) == 1
    err = capsys.readouterr().err
    assert "acme/widgets" in err and reason in err and MERGE_TOKEN not in err
    assert not identity_path("a", env=env, purpose="merge").exists()
    assert read_forge_identity("a", env=env) == ForgeIdentity(login="acme-bot", token=TOKEN)


def test_one_over_privileged_repository_among_several_refuses_the_identity_and_names_that_repository(tmp_path, capsys):
    env = _env(tmp_path)
    probe = _Probe(
        {
            "acme/widgets": {"permissions": PUSH_ONLY},
            "acme/gadgets": {"permissions": {**PUSH_ONLY, "admin": True}},
        }
    )
    assert _set_merge(env, probe, repos=("/src/widgets", "/src/gadgets")) == 1
    err = capsys.readouterr().err
    assert "acme/gadgets" in err
    assert not identity_path("a", env=env, purpose="merge").exists()


def test_a_merge_identity_without_an_operator_login_is_refused_and_nothing_is_stored(tmp_path, capsys):
    env = _env(tmp_path)
    probe = _Probe()
    assert _set_merge(env, probe, operator=None) == 1
    assert "--operator-login" in capsys.readouterr().err
    assert probe.calls == []
    assert not identity_path("a", env=env, purpose="merge").exists()


def test_a_merge_identity_without_a_repository_to_probe_is_refused_and_nothing_is_stored(tmp_path, capsys):
    env = _env(tmp_path)
    assert _set_merge(env, _Probe(), repos=()) == 1
    assert "--repo" in capsys.readouterr().err
    assert not identity_path("a", env=env, purpose="merge").exists()


def test_reading_a_merge_identity_that_was_never_stored_names_the_command_that_stores_one(tmp_path):
    with pytest.raises(ForgeIdentityError, match=r"ranger forge-identity set --purpose merge --account a"):
        read_merge_identity("a", env=_env(tmp_path))
