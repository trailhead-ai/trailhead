"""Tests for ``trailhead session-start --setup-sandbox-only``, the setup sandbox Outpost's gateway
asks for before it creates a workspace, and the Claude Code harness's ``setup_sandbox`` seam behind it.
Every test fences HOME, the XDG roots and the managed-settings location into tmp_path, so nothing
reaches the live install or the live user settings.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import os
import re
import sys
from pathlib import Path

import pytest

from trailhead import cli
from trailhead.harness import claude_code
from trailhead.harness.base import Harness
from trailhead.harness.claude_code import ClaudeCodeHarness
from trailhead.launch_profile import DEFAULT_ACCOUNT, RITUAL_PROFILE, RITUAL_ROLE, resolve_profile

REPO = Path(__file__).resolve().parents[2]
CONTRACT = json.loads((Path(__file__).parent / "fixtures" / "ranger-contract.json").read_text())

#: The fence a run through the CLI reads managed settings from: it takes the host's platform.
HOST_MANAGED_FENCE = "managed-fence-darwin" if sys.platform == "darwin" else "managed-fence"

#: The credential folders a session could read and send to an allowed domain.
CREDENTIAL_DIRS = (
    ".ssh",
    ".aws",
    ".gnupg",
    ".config/gh",
    ".netrc",
    ".git-credentials",
    ".kube",
    ".config/gcloud",
    ".azure",
    ".docker",
)


def _fence(tmp_path: Path) -> dict[str, str]:
    root = tmp_path.resolve() / "fence"
    env = {
        "HOME": str(root / "home"),
        "XDG_CONFIG_HOME": str(root / "config"),
        "XDG_STATE_HOME": str(root / "state"),
        "XDG_CACHE_HOME": str(root / "cache"),
        "LORE_STATE_DIR": str(root / "lore-state"),
        "OUTPOST_STATE_DIR": str(root / "outpost-state"),
        "CAMP_STATE_DIR": str(root / "camp-state"),
        "CAMP_CONFIG_DIR": str(root / "camp-config"),
        "TRAILHEAD_STATE_DIR": str(root / "trailhead-state"),
        "TRAILHEAD_CONFIG_DIR": str(root / "trailhead-config"),
        "TRAILHEAD_CACHE_DIR": str(root / "trailhead-cache"),
        "PATH": os.environ.get("PATH", ""),
    }
    Path(env["HOME"], ".claude").mkdir(parents=True)
    return env


@pytest.fixture(autouse=True)
def _fenced_managed_settings(tmp_path, monkeypatch):
    """Point the managed-settings location at a fenced, initially absent directory."""
    monkeypatch.setattr(
        claude_code,
        "_MANAGED_SETTINGS_DIRS",
        {"linux": tmp_path / "managed-fence", "darwin": tmp_path / "managed-fence-darwin"},
    )


def _write_managed(tmp_path: Path, data, *, fence: str = "managed-fence") -> Path:
    base = tmp_path / fence
    base.mkdir(parents=True, exist_ok=True)
    path = base / "managed-settings.json"
    path.write_text(json.dumps(data))
    return path


def _write_user_settings(env: dict[str, str], data: dict) -> Path:
    path = Path(env["HOME"]) / ".claude" / "settings.json"
    path.write_text(json.dumps(data))
    return path


def _user(*denials: str, network: dict | None = None, deny_read: list[str] | None = None) -> dict:
    """User settings with the sandbox on, the read denials given as permission rules, and an
    optional network section and sandbox denyRead list."""
    sandbox: dict = {"enabled": True}
    if deny_read is not None:
        sandbox["filesystem"] = {"denyRead": deny_read}
    if network is not None:
        sandbox["network"] = network
    return {"sandbox": sandbox, "permissions": {"deny": list(denials)}}


def _run_cli(monkeypatch, env, argv):
    for key in list(os.environ):
        monkeypatch.delenv(key)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr("sys.argv", ["trailhead", *argv])
    return cli.main()


def _setup_only_cli(
    monkeypatch, env, *, account=DEFAULT_ACCOUNT, role=RITUAL_ROLE, flags=("--setup-sandbox-only", "--json")
):
    return _run_cli(monkeypatch, env, ["session-start", "--role", role, "--account", account, *flags])


def _section(monkeypatch, capsys, env) -> dict:
    rc = _setup_only_cli(monkeypatch, env)
    captured = capsys.readouterr()
    assert rc == 0, captured.err
    out = json.loads(captured.out)
    assert set(out) == {"setup_sandbox"}
    return out["setup_sandbox"]


def _harness_section(env, profile=RITUAL_PROFILE) -> dict:
    resolved = resolve_profile(profile, DEFAULT_ACCOUNT, env=env, platform="linux", without_workspace=True)
    return ClaudeCodeHarness().setup_sandbox(resolved, account=None, env=env, platform="linux")


class _NoSetupSandboxHarness(Harness):
    name = "nosetup"

    @classmethod
    def detect(cls, env):
        return True

    def generate_manifest(self, tools, composed_root):
        raise NotImplementedError

    def is_registered(self, composed_root, *, env=None):
        raise NotImplementedError

    def is_installed(self, tool, composed_root, *, env=None):
        raise NotImplementedError

    def installed_tools(self, composed_root, *, env=None):
        raise NotImplementedError

    def register(self, composed_root, *, runner=None, env=None):
        raise NotImplementedError

    def install_tool(self, tool, composed_root, *, runner=None, env=None):
        raise NotImplementedError

    def rewire_tool(self, tool, composed_root, *, runner=None, env=None):
        raise NotImplementedError

    def unregister_tool(self, tool, composed_root, *, runner=None, env=None):
        raise NotImplementedError

    def unregister_marketplace(self, *, runner=None, env=None):
        raise NotImplementedError


def test_the_section_outpost_reads_has_the_contracts_role_and_keys(
    tmp_path, monkeypatch, capsys
):  # inert-gate: allow cross-repo contract seam
    env = _fence(tmp_path)
    rc = _setup_only_cli(monkeypatch, env, role=CONTRACT["ritual_role"])
    captured = capsys.readouterr()
    assert rc == 0, captured.err
    assert sorted(json.loads(captured.out)["setup_sandbox"]) == sorted(CONTRACT["setup_sandbox_keys"])


def test_camps_task_wrapper_names_match_the_contract_fixture():  # inert-gate: allow cross-package contract seam
    path = REPO / "tools" / "camp" / "plugins" / "camp" / "camp" / "provision" / "wrapper.py"
    spec = importlib.util.spec_from_file_location("camp_task_wrapper_contract", path)
    camp_wrapper = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = camp_wrapper
    spec.loader.exec_module(camp_wrapper)

    assert camp_wrapper.TASK_WRAPPER_ENV == CONTRACT["task_wrapper_env"]
    assert list(camp_wrapper.TASK_WRAPPER_PLACEHOLDERS) == CONTRACT["task_wrapper_placeholders"]


def test_the_default_account_needs_no_account_file(tmp_path, monkeypatch, capsys):
    env = _fence(tmp_path)
    home = Path(env["HOME"]).resolve()
    _write_user_settings(env, {"permissions": {"deny": [f"Read(//{home}/.aws/**)"]}})

    assert str(home / ".aws") in _section(monkeypatch, capsys, env)["denied_reads"]


def test_a_hub_file_left_by_an_older_install_changes_nothing(tmp_path, monkeypatch, capsys):
    from trailhead.paths import config_dir

    env = _fence(tmp_path)
    home = Path(env["HOME"]).resolve()
    _write_user_settings(env, {"permissions": {"deny": [f"Read(//{home}/.aws/**)"]}})
    without = _section(monkeypatch, capsys, env)
    other = home / "acct-b"
    (other / ".claude").mkdir(parents=True)
    other_settings = {"sandbox": {"network": {"allowedDomains": ["b.test"]}}}
    (other / ".claude" / "settings.json").write_text(json.dumps(other_settings))
    hub = config_dir("ranger", env=env) / "hubs" / f"{DEFAULT_ACCOUNT}.json"
    hub.parent.mkdir(parents=True)
    hub.write_text(json.dumps({"launch_account": str(other / ".claude")}))

    assert _section(monkeypatch, capsys, env) == without


def test_an_account_other_than_the_default_is_refused(tmp_path, monkeypatch, capsys):
    env = _fence(tmp_path)

    rc = _setup_only_cli(monkeypatch, env, account="a")
    captured = capsys.readouterr()

    assert rc == 1
    assert captured.out == ""
    assert captured.err.startswith("trailhead: ") and "'a'" in captured.err


@pytest.mark.parametrize(
    "flags, named",
    [(("--json",), "--setup-sandbox-only"), (("--setup-sandbox-only",), "--json")],
)
def test_a_call_without_both_flags_is_refused_naming_the_missing_one(tmp_path, monkeypatch, capsys, flags, named):
    env = _fence(tmp_path)

    rc = _setup_only_cli(monkeypatch, env, flags=flags)
    captured = capsys.readouterr()

    assert rc != 0 and captured.out == ""
    assert captured.err.startswith("trailhead: ") and named in captured.err


def test_a_harness_with_no_setup_sandbox_is_refused(tmp_path, monkeypatch, capsys):
    env = _fence(tmp_path)
    monkeypatch.setattr(cli, "detect_harnesses", lambda e: [_NoSetupSandboxHarness()])

    rc = _setup_only_cli(monkeypatch, env)
    captured = capsys.readouterr()

    assert rc != 0 and captured.out == "" and captured.err.startswith("trailhead: ")


@pytest.mark.parametrize(
    "network, allowed, denied",
    [
        (
            {"allowedDomains": ["a.example", "b.example"], "deniedDomains": ["c.example"]},
            ["a.example", "b.example"],
            ["c.example"],
        ),
        ({"allowedDomains": ["a.example", "b.example"], "deniedDomains": ["b.example"]}, ["a.example"], ["b.example"]),
        ({"deniedDomains": ["c.example"]}, [], ["c.example"]),
    ],
)
def test_the_destinations_are_the_users_own_network_rules_less_what_they_deny(
    tmp_path, monkeypatch, capsys, network, allowed, denied
):
    env = _fence(tmp_path)
    _write_user_settings(env, _user(network=network))

    section = _section(monkeypatch, capsys, env)

    assert section["allowed_domains"] == allowed
    assert section["denied_domains"] == denied


def test_with_no_user_network_list_a_profiles_hosts_are_not_destinations(tmp_path):
    env = _fence(tmp_path)
    _write_user_settings(env, _user())

    section = _harness_section(env, dataclasses.replace(RITUAL_PROFILE, network_allowed_hosts=("github.com",)))

    assert section["allowed_domains"] == [] and section["denied_domains"] == []


def test_every_user_and_managed_read_denial_and_the_profiles_own_are_carried(tmp_path, monkeypatch, capsys):
    env = _fence(tmp_path)
    home = Path(env["HOME"]).resolve()
    _write_user_settings(
        env,
        _user(
            "Read(~/.aws/**)", "Read(~/.ssh/**)", "Read(//etc/secret/**)", "Edit(//ignored/**)", deny_read=["~/.ssh"]
        ),
    )
    _write_managed(tmp_path, {"sandbox": {"filesystem": {"denyRead": ["/managed/creds"]}}}, fence=HOST_MANAGED_FENCE)

    reads = _section(monkeypatch, capsys, env)["denied_reads"]

    for expected in (
        home / ".ssh",
        home / ".aws",
        Path("/etc/secret").resolve(),  # /etc is a link into /private on macOS
        Path("/managed/creds"),
        Path(env["OUTPOST_STATE_DIR"]).resolve(),
    ):
        assert str(expected) in reads
    assert "/ignored" not in reads
    assert len(reads) == len(set(reads))


@pytest.mark.parametrize(
    "rule, rendered",
    [("Read(~/x/**)", "{home}/x"), ("Read(//abs/path)", "/abs/path"), ("Read(//abs/dir/*)", "/abs/dir")],
)
def test_a_read_denial_with_no_mid_path_glob_is_carried(tmp_path, monkeypatch, capsys, rule, rendered):
    env = _fence(tmp_path)
    _write_user_settings(env, _user(rule))

    reads = _section(monkeypatch, capsys, env)["denied_reads"]

    assert reads[0] == rendered.format(home=Path(env["HOME"]).resolve())


@pytest.mark.parametrize("rule", ["Read(.env)", "Read(src/**/secret)"])
def test_a_read_denial_the_setup_step_cannot_enforce_is_refused_naming_the_file(tmp_path, monkeypatch, capsys, rule):
    env = _fence(tmp_path)
    settings = _write_user_settings(env, _user("Read(~/.aws/**)", rule))

    rc = _setup_only_cli(monkeypatch, env)
    captured = capsys.readouterr()

    assert rc != 0 and captured.out == ""
    assert captured.err.startswith("trailhead: ")
    assert rule in captured.err and str(settings) in captured.err
    assert "any depth" in captured.err and "Read(//" in captured.err


def test_a_last_segment_glob_is_refused_and_the_rewrite_its_advice_gives_is_accepted(tmp_path, monkeypatch, capsys):
    env = _fence(tmp_path)
    _write_user_settings(env, _user("Read(~/keys/*.pem)"))
    assert _setup_only_cli(monkeypatch, env) != 0
    advice = capsys.readouterr().err
    assert "no glob except a trailing /* or /**" in advice
    example = re.search(r"such as (Read\(\S+?\))", advice)
    assert example is not None, advice

    _write_user_settings(env, _user(example.group(1)))

    assert _setup_only_cli(monkeypatch, env) == 0


def test_a_managed_read_denial_it_cannot_enforce_is_refused_naming_the_managed_file(tmp_path, monkeypatch, capsys):
    env = _fence(tmp_path)
    _write_user_settings(env, _user())
    managed = _write_managed(tmp_path, {"permissions": {"deny": ["Read(.env)"]}}, fence=HOST_MANAGED_FENCE)

    rc = _setup_only_cli(monkeypatch, env)
    captured = capsys.readouterr()

    assert rc != 0 and captured.out == ""
    assert "Read(.env)" in captured.err and str(managed) in captured.err


def test_the_credential_folders_of_the_accounts_home_are_denied(tmp_path, monkeypatch, capsys):
    env = _fence(tmp_path)
    home = Path(env["HOME"]).resolve()

    reads = _section(monkeypatch, capsys, env)["denied_reads"]

    for rel in CREDENTIAL_DIRS:
        assert str(home / rel) in reads, rel
    assert not any(home / ".npmrc" == Path(d) or Path(d) in (home / ".npmrc").parents for d in reads)


def test_the_credential_denials_follow_the_accounts_home(tmp_path):
    env = _fence(tmp_path)
    other = tmp_path.resolve() / "elsewhere" / "operator"
    env["HOME"] = str(other)
    (other / ".claude").mkdir(parents=True)

    reads = _harness_section(env)["denied_reads"]

    for rel in CREDENTIAL_DIRS:
        assert str(other / rel) in reads, rel
