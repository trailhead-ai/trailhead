"""`trailhead install --harness linear`, run as a setup script runs it.

Every install here is the real command in a fenced home with no Claude Code on PATH. The vault's
GitHub side is a stand-in `ssh` that serves a local repository to real git, after checking that the
key file it was handed is the whole key.
"""

import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from trailhead.install import run_install
from trailhead.team_vault import rebuild_key
from trailhead.tests._git_support import make_hermetic_git_env

REPO_ROOT = Path(__file__).resolve().parents[2]
SECRET = "TEAM_VAULT_KEY"
MISE_SHIMS = ".local/share/mise/shims"
VAULT_OPTIONS = ("--vault-repo", "acme/acme-vault", "--vault-key-secret", SECRET)

FAKE_SSH = """#!/bin/bash
# Stands in for GitHub: logs the key it was given, then serves the vault or fails.
for last; do :; done
/usr/bin/ssh -G "$@" > "$FAKE_SSH_LOG.config"
env > "$FAKE_SSH_LOG.env"
while [ $# -gt 0 ]; do [ "$1" = -i ] && key="$2"; shift; done
ssh-keygen -y -P '' -f "$key" > "$FAKE_SSH_LOG.pub" || exit 1
echo "$key" > "$FAKE_SSH_LOG"
case "$FAKE_SSH_MODE" in
  refuse) echo "git@ssh.github.com: Permission denied (publickey)." >&2; exit 255 ;;
  hang) exec sleep 60 ;;
esac
exec git-upload-pack "$FAKE_SSH_REPO"
"""


def _generate_key(folder: Path) -> tuple[str, str]:
    """A new private key and its public half, with neither left on disk."""
    folder.mkdir(parents=True)
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "", "-f", str(folder / "k")], check=True)
    pair = (folder / "k").read_text(), (folder / "k.pub").read_text().strip()
    shutil.rmtree(folder)
    return pair


class Sandbox:
    """A fenced stand-in for a cloud sandbox: its home, its tools, and the team's vault to clone."""

    def __init__(self, root: Path):
        self.root = root
        self.home = root / "home"
        self.tmp = root / "tmp"
        self.tools = root / "tools"
        for folder in (self.home, self.tmp, self.tools):
            folder.mkdir(parents=True)
        self.key, self.public_key = _generate_key(root / "keygen")
        (self.tools / "ssh").write_text(FAKE_SSH)
        (self.tools / "ssh").chmod(0o755)
        (self.tools / "python3").symlink_to(Path(sys.executable).resolve())
        self.ssh_log = root / "ssh-log"
        #: What a shell in the sandbox starts from: no trailhead, no git identity, no Claude Code.
        self.env = {
            "HOME": str(self.home),
            "PATH": f"{self.tools}:/usr/bin:/bin",
            "TMPDIR": str(self.tmp),
            "GIT_CONFIG_NOSYSTEM": "1",
        }
        assert shutil.which("claude", path=self.env["PATH"]) is None

    def serve_vault(self) -> None:
        work = self.root / "vault-work"
        env = make_hermetic_git_env(os.environ, self.root / "git-env")
        (work / "lesson").mkdir(parents=True)
        (work / "sites" / "big").mkdir(parents=True)
        (work / "sites" / "big" / "index.html").write_text("a site")
        subprocess.run(["git", "init", "-q", str(work)], env=env, check=True)
        seed = {**self.env, "LORE_EMAIL": "t@e.st", "HOME": str(self.root / "seed-home")}
        lore = str(REPO_ROOT / "tools/lore/plugins/lore/bin/lore")
        subprocess.run([lore, "vault", "add", "acme", "--scope", "default", "--path", str(work)], env=seed, check=True)
        subprocess.run(
            [lore, "record", "create", "--kind", "lesson", "--title", "Widgets need a zanzibar"],
            env=seed, input="Always fit the zanzibar first.", text=True, check=True,
        )
        for args in (["add", "-A"], ["commit", "-q", "-m", "seed"], ["config", "uploadpack.allowFilter", "true"]):
            subprocess.run(["git", "-C", str(work), *args], env=env, check=True)
        self.env |= {"FAKE_SSH_REPO": str(work), "FAKE_SSH_LOG": str(self.ssh_log)}

    def install(self, *options: str, **env: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [str(REPO_ROOT / "bin" / "trailhead"), "install", "--harness", "linear", *options],
            env={**self.env, **env}, cwd=self.home, capture_output=True, text=True,
        )

    def shell(self, command: str, *flags: str) -> subprocess.CompletedProcess:
        """Run *command* the way a session started after setup would: none of setup's environment."""
        env = {"HOME": str(self.home), "PATH": self.env["PATH"], "GIT_CONFIG_NOSYSTEM": "1"}
        return subprocess.run(["bash", *flags, "-c", command], env=env, cwd=self.home, capture_output=True, text=True)

    def files_holding_the_key(self) -> list[Path]:
        piece = self.key.splitlines()[2][:40].encode()
        return [p for p in self.root.rglob("*") if p.is_file() and not p.is_symlink() and piece in p.read_bytes()]


@pytest.fixture
def sandbox(tmp_path):
    return Sandbox(tmp_path)


@pytest.fixture(scope="module")
def with_vault(tmp_path_factory):
    """One install with the team's vault, its key saved without line breaks. Tests only add to it."""
    box = Sandbox(tmp_path_factory.mktemp("with-vault"))
    (box.home / MISE_SHIMS).mkdir(parents=True)
    box.serve_vault()
    box.result = box.install(*VAULT_OPTIONS, **{SECRET: box.key.replace("\n", "")})
    assert box.result.returncode == 0, box.result.stderr
    return box


@pytest.mark.seam_real
class TestInstalledSandbox:
    def test_every_plugin_path_an_installed_skill_gives_exists(self, with_vault):
        composed = with_vault.home / ".local/state/trailhead/composed/linear/plugins"
        for skills in (with_vault.home / ".agents/skills", with_vault.home / ".claude/skills"):
            named = set()
            for doc in skills.rglob("*.md"):
                text = doc.read_text()
                assert "CLAUDE_PLUGIN_ROOT" not in text, doc
                assert "../" not in text, doc
                named |= set(re.findall(re.escape(str(composed)) + r"[\w./-]*\w", text))
            assert [p for p in named if not Path(p).exists()] == []
            tools = {Path(p).relative_to(composed).parts[0] for p in named}
            assert {"craft", "portage"} <= tools
            assert "_shared" in " ".join(named)

    def test_a_script_a_craft_skill_points_to_runs(self, with_vault):
        skill = (with_vault.home / ".agents/skills/build/SKILL.md").read_text()
        script = re.search(r"/\S+/build_start\.py", skill).group(0)
        done = with_vault.shell(f"{script} --help")
        assert done.returncode == 0, done.stderr

    @pytest.mark.parametrize("flags", [("-l",), ("-i",)], ids=["login", "interactive"])
    def test_the_commands_resolve_in_a_shell_started_after_setup(self, with_vault, flags):
        for command in ("lore --help", "portage --help", "trailhead --version"):
            done = with_vault.shell(command, *flags)
            assert done.returncode == 0, (command, done.stderr)

    def test_the_commands_resolve_in_a_shell_that_reads_no_startup_file(self, with_vault):
        """Linear's agent runs ``bash -c``: of the folders the install writes, only mise's is on its PATH."""
        shims = with_vault.home / MISE_SHIMS
        for name in ("lore", "portage", "trailhead"):
            done = with_vault.shell(f'PATH="{shims}:$PATH"; command -v {name} && {name} --help')
            assert done.returncode == 0, (name, done.stderr)
            assert done.stdout.splitlines()[0] == str(shims / name)
            # mise deletes regular files it did not put there, and keeps links.
            assert (shims / name).is_symlink()

    def test_an_agent_finds_a_team_record_and_saves_one_beside_it(self, with_vault):
        found = with_vault.shell("lore search zanzibar", "-l")
        assert "widgets-need-a-zanzibar" in found.stdout, found.stderr
        made = with_vault.shell("echo Body. | lore record create --kind task --title 'Fit it' --status open", "-l")
        assert made.returncode == 0, made.stderr
        assert (with_vault.home / ".local/state/lore/vaults/acme/task/fit-it.md").is_file()

    def test_the_clone_leaves_out_the_vaults_sites_and_reads_as_unchanged(self, with_vault):
        vault = with_vault.home / ".local/state/lore/vaults/acme"
        assert (vault / "lesson").is_dir() and not (vault / "sites").exists()
        assert "sites" not in with_vault.shell(f"git -C {vault} status --porcelain").stdout

    def test_the_key_was_used_and_then_left_nowhere(self, with_vault):
        assert with_vault.ssh_log.with_suffix(".pub").read_text().split()[:2] == with_vault.public_key.split()[:2]
        assert not Path(with_vault.ssh_log.read_text().strip()).exists()
        assert with_vault.files_holding_the_key() == []
        assert list(with_vault.tmp.iterdir()) == []
        assert SECRET not in with_vault.shell("env", "-l").stdout

    def test_git_is_not_handed_the_secret_and_trusts_only_the_pinned_host_key(self, with_vault):
        assert SECRET not in with_vault.ssh_log.with_suffix(".env").read_text()
        config = dict(
            line.split(" ", 1)
            for line in with_vault.ssh_log.with_suffix(".config").read_text().splitlines()
            if " " in line
        )
        assert (config["hostname"], config["port"]) == ("ssh.github.com", "443")
        assert config["stricthostkeychecking"] == "true"
        assert Path(config["userknownhostsfile"]).parent == Path(with_vault.ssh_log.read_text().strip()).parent
        assert config["globalknownhostsfile"] == "/dev/null"


@pytest.mark.seam_real
def test_without_vault_options_the_install_succeeds_and_says_it_skipped_the_vault(sandbox):
    done = sandbox.install()
    assert done.returncode == 0, done.stderr
    assert "no team vault" in done.stdout
    made = sandbox.shell("echo Body. | lore record create --kind task --title 'Fit it' --status open", "-l")
    assert made.returncode == 0, made.stderr


@pytest.mark.seam_real
def test_a_second_install_succeeds_and_keeps_records_saved_since_the_first(sandbox):
    sandbox.serve_vault()
    assert sandbox.install(*VAULT_OPTIONS, **{SECRET: sandbox.key}).returncode == 0
    sandbox.shell("echo Body. | lore record create --kind task --title 'Fit it' --status open", "-l")
    again = sandbox.install(*VAULT_OPTIONS, **{SECRET: sandbox.key})
    assert again.returncode == 0, again.stderr
    assert (sandbox.home / ".local/state/lore/vaults/acme/task/fit-it.md").is_file()
    assert sandbox.files_holding_the_key() == []


@pytest.mark.seam_real
def test_a_refused_clone_fails_the_install_and_leaves_no_key_or_half_a_vault(sandbox):
    sandbox.serve_vault()
    done = sandbox.install(*VAULT_OPTIONS, **{SECRET: sandbox.key, "FAKE_SSH_MODE": "refuse"})
    assert done.returncode != 0
    assert "Permission denied" in done.stderr
    assert sandbox.ssh_log.exists()
    assert sandbox.files_holding_the_key() == []
    assert list(sandbox.tmp.iterdir()) == []
    assert list((sandbox.home / ".local/state/lore/vaults").iterdir()) == []


@pytest.mark.seam_real
def test_the_machines_git_config_cannot_send_the_clone_somewhere_else(sandbox):
    sandbox.serve_vault()
    (sandbox.home / ".gitconfig").write_text(
        f'[url "{sandbox.root}/impostor/"]\n\tinsteadOf = ssh://git@ssh.github.com:443/\n'
    )
    done = sandbox.install(*VAULT_OPTIONS, **{SECRET: sandbox.key})
    assert done.returncode == 0, done.stderr
    assert sandbox.ssh_log.exists()


def test_someones_own_skill_with_the_same_name_is_never_replaced(sandbox):
    own = sandbox.home / ".claude/skills/build/SKILL.md"
    own.parent.mkdir(parents=True)
    own.write_text("mine")
    for _ in range(2):
        done = sandbox.install()
        assert done.returncode != 0
        assert str(own.parent) in done.stderr
        assert own.read_text() == "mine"


@pytest.mark.seam_real
@pytest.mark.parametrize("stop", [signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT, signal.SIGINT], ids=lambda s: s.name)
def test_stopping_the_install_during_the_clone_leaves_no_key(sandbox, stop):
    sandbox.serve_vault()
    running = subprocess.Popen(
        [str(REPO_ROOT / "bin" / "trailhead"), "install", "--harness", "linear", *VAULT_OPTIONS],
        env={**sandbox.env, SECRET: sandbox.key, "FAKE_SSH_MODE": "hang"},
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
    )
    deadline = time.monotonic() + 60
    while not (sandbox.ssh_log.exists() and sandbox.ssh_log.read_text().strip()):
        assert running.poll() is None and time.monotonic() < deadline
        time.sleep(0.05)
    assert sandbox.files_holding_the_key() != []
    os.killpg(running.pid, stop)
    running.wait(timeout=30)
    assert sandbox.files_holding_the_key() == []


def _without_end_line(key: str) -> str:
    return key[: key.index("-----END")]


def _without_start_line(key: str) -> str:
    return key[key.index("\n") :]


def _without_a_middle_line(key: str) -> str:
    lines = key.splitlines()
    return "\n".join(lines[:3] + lines[4:])


@pytest.mark.parametrize("damage", [_without_end_line, _without_start_line, _without_a_middle_line, lambda key: ""])
def test_an_incomplete_key_is_refused_before_anything_is_installed(sandbox, damage):
    done = sandbox.install(*VAULT_OPTIONS, **{SECRET: damage(sandbox.key)})
    assert done.returncode != 0
    assert re.search(f"{SECRET} is not a complete private key|--vault-key-secret is not set", done.stderr)
    output = done.stdout + done.stderr
    assert [line for line in sandbox.key.splitlines()[1:-1] if line in output] == []
    assert sandbox.files_holding_the_key() == []
    assert list(sandbox.home.iterdir()) == []


def test_the_key_leaves_the_installs_own_environment(sandbox, monkeypatch):
    for name, value in {**sandbox.env, SECRET: sandbox.key}.items():
        monkeypatch.setenv(name, value)
    asked = {"vault_repo": "acme/acme-vault", "vault_key_secret": SECRET}
    assert run_install(harnesses=["linear"], no_lore=True, **asked) != 0
    still_there = SECRET in os.environ  # Kept out of the assertion, which would print the environment.
    assert not still_there


def _letters_and_digits(key: str) -> str:
    """A line of the key's body that could also be a variable's name."""
    return "k" + re.sub("[+/]", "", key.splitlines()[2])


@pytest.mark.parametrize(
    "options",
    [
        lambda key: ["--vault-repo", "acme/acme-vault", "--vault-key-secret", key],
        lambda key: ["--vault-repo", "acme/acme-vault", *f"--vault-key-secret={key}".split()],
        lambda key: ["--vault-repo", "acme/acme-vault", "--vault-key-secret", key.splitlines()[2] + "+/"],
        lambda key: ["--vault-repo", "acme/acme-vault", "--vault-key-secret", _letters_and_digits(key)],
        lambda key: ["--vault-repo", key.splitlines()[2], "--vault-key-secret", SECRET],
    ],
    ids=["as-the-name", "as-the-name-unquoted", "body-as-the-name", "plain-body-as-the-name", "body-as-the-repository"],
)
def test_a_key_pasted_into_the_command_is_refused_and_not_printed(sandbox, options):
    done = sandbox.install(*options(sandbox.key))
    assert done.returncode != 0
    assert "--vault-" in done.stderr
    output = done.stdout + done.stderr
    pieces = [*sandbox.key.splitlines()[1:-1], _letters_and_digits(sandbox.key)]
    assert [piece for piece in pieces if piece in output] == []


@pytest.mark.parametrize("options", [VAULT_OPTIONS[:2], VAULT_OPTIONS[2:], (*VAULT_OPTIONS, "--no-lore")])
def test_vault_options_that_cannot_work_are_refused(sandbox, options):
    done = sandbox.install(*options, **{SECRET: sandbox.key})
    assert done.returncode != 0
    assert "--vault-repo" in done.stderr
    assert list(sandbox.home.iterdir()) == []


@pytest.mark.parametrize(
    "newline", ["", " ", "\\n", "\r\n", "\\r\\n"], ids=["none", "space", "escaped", "crlf", "escaped-crlf"]
)
def test_a_key_that_lost_its_line_breaks_is_rebuilt(tmp_path, newline):
    key, _ = _generate_key(tmp_path / "keygen")
    assert rebuild_key(key.replace("\n", newline)) == key
