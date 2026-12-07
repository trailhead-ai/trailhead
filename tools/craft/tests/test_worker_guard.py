"""The craft worker guard: a run worker reads no record and writes only into its own attempt folder.

Each case runs the pre-tool-use entry (trailhead/harness/claude_code_pre_tool_use.py) as a process, with the
rules module worker_guard.py, on a payload shaped like the one recorded from claude 2.1.337
(trailhead/tests/fixtures/pre_tool_use/subagent.json) and real files under tmp_path. The vault roots, the
runs root, the plugin root and the lore the guard asks for the vault list are all handed in by environment,
never taken from the live install: `lore` is a stand-in script on PATH that answers only `vault ls --json`
with the temporary vaults.
"""

from __future__ import annotations

import copy
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from test_run_dir import make_repo

from trailhead.capabilities import load_manifest
from trailhead.compose import apply_plan, compose_plan

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import run_dir  # noqa: E402
import worker_guard  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]
PLUGIN = SCRIPTS.parent
ENTRY = REPO_ROOT / "trailhead" / "harness" / "claude_code_pre_tool_use.py"
SUBAGENT = REPO_ROOT / "trailhead" / "tests" / "fixtures" / "pre_tool_use" / "subagent.json"
OPERATOR = REPO_ROOT / "trailhead" / "tests" / "fixtures" / "pre_tool_use" / "operator_session.json"
RECORD = "spec/a-spec.md"
PROPOSE_STEP_ARGS = [
    "--step",
    "propose",
    "--branches",
    "worker",
    "--outcomes",
    "proposed,no-proposal,needs-decision",
    "--success",
    "proposed",
]
DENIAL_LINE = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ role=(\S+) tool=(\S+) rule=(\S+)$")


@pytest.fixture(autouse=True)
def hermetic(monkeypatch, tmp_path):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "no-global-config"))
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", "/dev/null")
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "T")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "t@example.com")


class World:
    """A repo (the worker's working tree), two vaults and a core vault, a stand-in lore, and an optional run."""

    def __init__(self, tmp_path: Path):
        self.tmp = tmp_path
        self.home = tmp_path / "home"
        self.vault = self.home / "vaults" / "default"
        self.other_vault = self.home / "vaults" / "other"
        self.core = tmp_path / "core-vault"
        for v in (self.vault, self.other_vault, self.core):
            (v / "spec").mkdir(parents=True)
            (v / RECORD).write_text("a spec record\n")
        self.repo = make_repo(tmp_path / "repo")
        cfg = tmp_path / "camp-config"
        cfg.mkdir()
        (cfg / "hosts.toml").write_text('self_name = "hosta"\n')
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        listing = [
            {"name": "default", "scope": "default", "shared": False, "path": str(self.vault), "records": []},
            {"name": "other", "scope": "team", "shared": False, "path": str(self.other_vault), "records": []},
            {"name": "core", "scope": "read-only", "shared": False, "path": str(self.core), "records": []},
        ]
        lore = bin_dir / "lore"
        lore.write_text(
            '#!/bin/sh\n[ "$1 $2 $3" = "vault ls --json" ] || exit 1\ncat <<\'EOF\'\n' + json.dumps(listing) + "\nEOF\n"
        )
        lore.chmod(0o755)
        self.env = {
            "HOME": str(self.home),
            "XDG_CACHE_HOME": str(tmp_path / "cache"),
            "TRAILHEAD_STATE_DIR": str(tmp_path / "state"),
            "CAMP_CONFIG_DIR": str(cfg),
            "LORE_VAULT_GUARD_ROOT": str(self.home / "vaults"),
            "TRAILHEAD_GUARD_RULES": str(SCRIPTS / "worker_guard.py"),
            "GIT_CONFIG_GLOBAL": str(tmp_path / "no-global-config"),
            "GIT_CONFIG_SYSTEM": "/dev/null",
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        }
        self.run = None
        self.root = None

    def run_dir(self, *argv) -> str:
        import io

        out, err = io.StringIO(), io.StringIO()
        import contextlib

        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = run_dir.main(
                [argv[0], "--repo", str(self.repo), "--vault", str(self.vault), *argv[1:]],
                env=self.env,
                stdin=io.BytesIO(b""),
            )
        assert code == 0, err.getvalue()
        return out.getvalue()

    def open_run(self) -> "World":
        out = self.run_dir("open", "--spec", "a-spec")
        fields = dict(ln.split(": ", 1) for ln in out.splitlines() if ": " in ln)
        self.run, self.root = fields["run"], Path(fields["run-dir"])
        return self

    def begin_propose(self) -> Path:
        out = self.run_dir("begin", "--run", self.run, *PROPOSE_STEP_ARGS)
        return Path(out.split("dir: ")[1].split("\n")[0])

    def retry(self) -> Path:
        self.run_dir("check", "--run", self.run, "--branch", "worker", "--context", "returned")
        out = self.run_dir("retry", "--run", self.run, "--branch", "worker")
        return Path(out.split("dir: ")[1].split("\n")[0])

    def payload(self, tool, tool_input, agent="craft:slice-proposer", cwd=None) -> dict:
        p = copy.deepcopy(json.loads(SUBAGENT.read_text()))
        p.update(agent_type=agent, tool_name=tool, tool_input=tool_input, cwd=str(cwd or self.repo))
        return p

    def call(self, payload, env=None):
        return subprocess.run(
            [sys.executable, str(ENTRY)],
            input=payload if isinstance(payload, str) else json.dumps(payload),
            capture_output=True,
            text=True,
            env={**self.env, **(env or {})},
            cwd=self.tmp,
            timeout=60,
        )

    def denials(self) -> list[str]:
        path = self.root / worker_guard.DENIALS_FILE
        return path.read_text().splitlines() if path.exists() else []


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


@pytest.fixture
def attempt(world):
    """A run with the propose step's worker attempt open; the attempt folder."""
    world.open_run()
    return world.begin_propose()


def read(world, path):
    return world.payload("Read", {"file_path": str(path)})


def denied(done, tool, rule, role="slice-proposer"):
    assert done.returncode == 2, f"expected a deny, got exit {done.returncode}: {done.stderr}"
    lines = done.stderr.splitlines()
    assert len(lines) == 1, lines
    assert f"role={role} tool={tool} rule={rule}" in lines[0], lines[0]
    assert worker_guard.LOG_ONLY_ENV in lines[0]


def allowed(done):
    assert done.returncode == 0, done.stderr
    assert done.stderr == ""


# -- reads of a vault -------------------------------------------------------


class TestVaultReads:
    def _vault_reads(self, w):
        v = w.vault / RECORD
        link = w.tmp / "link"
        link.symlink_to(w.vault)
        return {
            "plain": str(v),
            "second vault": str(w.other_vault / RECORD),
            "core vault": str(w.core / RECORD),
            "symlink outside the vault pointing in": str(link / RECORD),
            "case variant": str(v).replace("vaults/default", "VAULTS/Default"),
            "relative to the working tree": os.path.relpath(v, w.repo),
            "home-relative": "~/vaults/default/" + RECORD,
        }

    @pytest.mark.parametrize(
        "form",
        [
            "plain",
            "second vault",
            "core vault",
            "symlink outside the vault pointing in",
            "case variant",
            "relative to the working tree",
            "home-relative",
        ],
    )
    def test_a_proposer_read_of_a_record_file_is_denied_in_every_spelling_of_its_path(self, world, attempt, form):
        done = world.call(read(world, self._vault_reads(world)[form]))

        denied(done, "Read", "vault-read")

    def test_a_proposer_read_of_a_file_in_its_working_tree_is_allowed(self, world, attempt):
        allowed(world.call(read(world, world.repo / "f.txt")))

    def test_a_proposer_read_of_the_run_directorys_inputs_is_allowed(self, world, attempt):
        (world.root / "slice-inputs.json").write_text("{}")

        allowed(world.call(read(world, world.root / "slice-inputs.json")))

    @pytest.mark.parametrize(
        "tool,tool_input",
        [
            ("Grep", lambda w: {"pattern": "x", "path": str(w.vault)}),
            ("Grep", lambda w: {"pattern": "x", "path": str(w.home)}),
            ("Grep", lambda w: {"pattern": "x", "path": str(w.vault / RECORD)}),
            ("Grep", lambda w: {"pattern": "x", "glob": str(w.vault) + "/**/*.md"}),
            ("Glob", lambda w: {"pattern": "**/*.md", "path": str(w.vault)}),
            ("Glob", lambda w: {"pattern": "**/*.md", "path": str(w.home)}),
            ("Glob", lambda w: {"pattern": str(w.vault) + "/**/*.md"}),
            ("Glob", lambda w: {"pattern": str(w.core) + "/spec/*"}),
            ("Glob", lambda w: {"pattern": "../home/vaults/**/*.md"}),
            ("Glob", lambda w: {"pattern": "~/vaults/**/*.md"}),
        ],
        ids=[
            "grep at a vault",
            "grep at the home directory above a vault",
            "grep at a record file",
            "grep with an absolute glob into a vault",
            "glob rooted at a vault",
            "glob rooted at the home directory above a vault",
            "glob with an absolute pattern into a vault",
            "glob with an absolute pattern into the core vault",
            "glob with a relative pattern that climbs into a vault",
            "glob with a home-relative pattern",
        ],
    )
    def test_a_proposer_search_that_reaches_a_vault_is_denied(self, world, attempt, tool, tool_input):
        done = world.call(world.payload(tool, tool_input(world)))

        denied(done, tool, "vault-read")

    def test_a_proposer_search_with_no_path_from_a_working_tree_outside_every_vault_is_allowed(self, world, attempt):
        allowed(world.call(world.payload("Grep", {"pattern": "x"})))
        allowed(world.call(world.payload("Glob", {"pattern": "**/*.txt"})))

    def test_a_proposer_search_with_no_path_from_inside_a_vault_is_denied(self, world, attempt):
        done = world.call(world.payload("Grep", {"pattern": "x"}, cwd=world.vault))

        denied(done, "Grep", "vault-read")


# -- reads under the plugin root --------------------------------------------


class TestPluginReads:
    @pytest.mark.parametrize("rel", ["skills/slice/steps/propose.md", "skills/_shared/slice.md"])
    def test_a_proposer_read_of_its_own_declared_procedure_is_allowed(self, world, attempt, rel):
        allowed(world.call(read(world, PLUGIN / rel)))

    @pytest.mark.parametrize(
        "rel",
        [
            "skills/slice/steps/check-entries.md",
            "agents/slice-proposer.md",
            "agents/followup-checker.md",
            "skills/slice/SKILL.md",
        ],
    )
    def test_a_proposer_read_of_another_steps_procedure_an_agent_definition_or_a_skill_is_denied(
        self, world, attempt, rel
    ):
        denied(world.call(read(world, PLUGIN / rel)), "Read", "plugin-read")

    def test_a_proposer_search_inside_the_plugin_root_is_denied(self, world, attempt):
        denied(world.call(world.payload("Grep", {"pattern": "x", "path": str(PLUGIN)})), "Grep", "plugin-read")
        denied(world.call(world.payload("Glob", {"pattern": str(PLUGIN) + "/agents/*.md"})), "Glob", "plugin-read")

    def test_the_slice_entry_checker_may_read_the_two_files_its_own_step_declares(self, world, attempt):
        for rel in ("skills/slice/steps/check-entries.md", "agents/followup-checker.md"):
            allowed(world.call(world.payload("Read", {"file_path": str(PLUGIN / rel)}, agent="craft:slice-entry-checker")))
        denied(
            world.call(
                world.payload(
                    "Read", {"file_path": str(PLUGIN / "skills/slice/steps/propose.md")}, agent="craft:slice-entry-checker"
                )
            ),
            "Read",
            "plugin-read",
            role="slice-entry-checker",
        )

    def test_a_role_serving_several_steps_may_read_the_union_of_their_procedures(self, world, attempt, tmp_path):
        plugin = tmp_path / "other-plugin"
        (plugin / "skills" / "x").mkdir(parents=True)
        for name in ("a.md", "b.md", "c.md"):
            (plugin / name).write_text("text\n")
        steps = {
            "ritual": "x",
            "steps": [
                {"name": "one", "kind": "worker", "agent": "multi-worker", "procedure": ["a.md"]},
                {"name": "two", "kind": "worker", "agent": "multi-worker", "procedure": ["b.md"]},
            ],
        }
        (plugin / "skills" / "x" / "steps.json").write_text(json.dumps(steps))
        env = {"CLAUDE_PLUGIN_ROOT": str(plugin)}

        for rel in ("a.md", "b.md"):
            allowed(world.call(world.payload("Read", {"file_path": str(plugin / rel)}, agent="craft:multi-worker"), env))
        denied(
            world.call(world.payload("Read", {"file_path": str(plugin / "c.md")}, agent="craft:multi-worker"), env),
            "Read",
            "plugin-read",
            role="multi-worker",
        )


# -- writes -----------------------------------------------------------------

WRITE_TOOLS = [
    ("Write", "file_path"),
    ("Edit", "file_path"),
    ("MultiEdit", "file_path"),
    ("NotebookEdit", "notebook_path"),
]


class TestWrites:
    @pytest.mark.parametrize("tool,key", WRITE_TOOLS)
    def test_a_proposer_write_of_a_new_file_in_its_current_attempt_folder_is_allowed(self, world, attempt, tool, key):
        allowed(world.call(world.payload(tool, {key: str(attempt / "proposal.json")})))

    def test_a_proposer_write_by_a_relative_path_into_its_attempt_folder_is_allowed(self, world, attempt):
        relative = os.path.relpath(attempt / "proposal.json", world.repo)

        allowed(world.call(world.payload("Write", {"file_path": relative})))

    @pytest.mark.parametrize("tool,key", WRITE_TOOLS)
    @pytest.mark.parametrize(
        "where",
        ["working tree", "run directory", "vault record", "another run's folder"],
    )
    def test_a_proposer_write_outside_its_attempt_folder_is_denied(self, world, attempt, tool, key, where):
        other_run = world.root.parent / "20260101T000000Z-aaaaaa" / "steps" / "0001-propose" / "worker" / "attempt-1"
        other_run.mkdir(parents=True)
        target = {
            "working tree": world.repo / "new.txt",
            "run directory": world.root / "report.json",
            "vault record": world.vault / "spec" / "new.md",
            "another run's folder": other_run / "proposal.json",
        }[where]

        denied(world.call(world.payload(tool, {key: str(target)})), tool, "write-outside-attempt")

    def test_a_proposer_write_into_an_earlier_attempts_folder_is_denied(self, world, attempt):
        second = world.retry()
        assert second.name == "attempt-2"

        denied(world.call(world.payload("Write", {"file_path": str(attempt / "proposal.json")})), "Write", "write-outside-attempt")
        allowed(world.call(world.payload("Write", {"file_path": str(second / "proposal.json")})))

    def test_a_proposer_write_through_a_symlink_in_its_attempt_folder_to_outside_is_denied(self, world, attempt):
        (attempt / "escape").symlink_to(world.repo)

        denied(
            world.call(world.payload("Write", {"file_path": str(attempt / "escape" / "new.txt")})),
            "Write",
            "write-outside-attempt",
        )

    def test_a_proposer_write_through_a_symlinked_attempt_folder_is_denied(self, world, attempt):
        elsewhere = world.tmp / "elsewhere"
        elsewhere.mkdir()
        attempt.rmdir()
        attempt.symlink_to(elsewhere)

        denied(
            world.call(world.payload("Write", {"file_path": str(attempt / "proposal.json")})),
            "Write",
            "write-outside-attempt",
        )

    def test_a_proposer_write_with_no_open_run_is_denied(self, world):
        denied(world.call(world.payload("Write", {"file_path": str(world.tmp / "x.json")})), "Write", "no-open-run")

    def test_a_proposer_read_with_no_open_run_is_denied(self, world):
        denied(world.call(read(world, world.repo / "f.txt")), "Read", "no-open-run")

    def test_a_write_by_a_worker_that_is_not_the_current_one_is_denied(self, world, attempt):
        payload = world.payload("Write", {"file_path": str(attempt / "report.json")}, agent="craft:slice-entry-checker")

        denied(world.call(payload), "Write", "no-current-worker", role="slice-entry-checker")


# -- whose calls the guard judges ------------------------------------------


class TestWhoseCalls:
    def test_the_operator_sessions_calls_are_allowed_whatever_the_path(self, world):
        payload = json.loads(OPERATOR.read_text())
        payload.update(tool_name="Read", tool_input={"file_path": str(world.vault / RECORD)})

        allowed(world.call(payload))

    def test_another_plugins_agent_is_allowed_whatever_the_path(self, world):
        allowed(world.call(world.payload("Read", {"file_path": str(world.vault / RECORD)}, agent="otherplugin:slice-proposer")))
        allowed(world.call(world.payload("Write", {"file_path": str(world.repo / "x")}, agent="probe:prober")))

    def test_a_craft_agent_no_step_file_names_is_allowed_whatever_the_path(self, world):
        allowed(world.call(world.payload("Read", {"file_path": str(world.vault / RECORD)}, agent="craft:executor")))


# -- unresolvable calls, the off switch and the denials file ----------------


class TestUnresolvable:
    @pytest.mark.parametrize(
        "tool_input",
        [{}, {"file_path": 5}, {"file_path": ""}, {"file_path": "a\x00b"}, {"file_path": None}, "not a dict"],
        ids=["no path", "number", "empty", "NUL byte", "null", "not an object"],
    )
    def test_a_read_whose_path_cannot_be_resolved_is_denied(self, world, attempt, tool_input):
        denied(world.call(world.payload("Read", tool_input)), "Read", "unresolvable")

    def test_a_write_whose_path_cannot_be_resolved_is_denied(self, world, attempt):
        denied(world.call(world.payload("Write", {"file_path": "a\x00b"})), "Write", "unresolvable")

    def test_a_call_with_no_working_directory_is_denied(self, world, attempt):
        payload = read(world, world.repo / "f.txt")
        del payload["cwd"]

        denied(world.call(payload), "Read", "unresolvable")

    def test_a_tool_the_guard_does_not_judge_is_allowed(self, world, attempt):
        allowed(world.call(world.payload("WebFetch", {"url": "https://example.com"})))


class TestOffSwitchAndDenialsFile:
    def test_with_the_off_switch_set_a_denied_call_is_allowed_and_its_line_is_still_written(self, world, attempt):
        done = world.call(read(world, world.vault / RECORD), {worker_guard.LOG_ONLY_ENV: "1"})

        assert done.returncode == 0, done.stderr
        (line,) = world.denials()
        assert DENIAL_LINE.match(line).groups() == ("slice-proposer", "Read", "vault-read")

    def test_with_the_off_switch_set_an_unresolvable_call_is_allowed_and_recorded(self, world, attempt):
        done = world.call(world.payload("Read", {"file_path": "a\x00b"}), {worker_guard.LOG_ONLY_ENV: "1"})

        assert done.returncode == 0, done.stderr
        (line,) = world.denials()
        assert DENIAL_LINE.match(line).groups() == ("slice-proposer", "Read", "unresolvable")

    def test_with_the_off_switch_set_an_allowed_call_writes_no_line(self, world, attempt):
        world.call(read(world, world.repo / "f.txt"), {worker_guard.LOG_ONLY_ENV: "1"})

        assert world.denials() == []

    def test_each_deny_appends_a_line_naming_its_role_tool_and_rule(self, world, attempt):
        world.call(read(world, world.vault / RECORD))
        world.call(world.payload("Write", {"file_path": str(world.repo / "x")}))
        world.call(read(world, PLUGIN / "agents" / "slice-proposer.md"))

        got = [DENIAL_LINE.match(line).groups() for line in world.denials()]
        assert got == [
            ("slice-proposer", "Read", "vault-read"),
            ("slice-proposer", "Write", "write-outside-attempt"),
            ("slice-proposer", "Read", "plugin-read"),
        ]

    def test_the_denial_line_and_the_message_carry_no_path_or_content(self, world, attempt):
        done = world.call(read(world, world.vault / RECORD))

        assert str(world.vault) not in done.stderr
        assert all(str(world.vault) not in line for line in world.denials())

    def test_the_latest_denial_is_the_last_line_of_the_denials_file(self, world, attempt):
        world.call(read(world, world.vault / RECORD))
        world.call(world.payload("Write", {"file_path": str(world.repo / "x")}))

        assert worker_guard.latest_denial(world.root) == "role=slice-proposer tool=Write rule=write-outside-attempt"

    def test_a_run_with_no_denials_has_no_latest_denial(self, world, attempt):
        assert worker_guard.latest_denial(world.root) is None


# -- the composed craft plugin ----------------------------------------------


def _compose_craft(dest: Path) -> None:
    manifest = load_manifest(REPO_ROOT / "tools" / "craft" / "capabilities.toml")
    apply_plan(compose_plan(manifest, {}, {"slice": None}, dest))


def _hook_command(plugin: Path) -> str:
    hooks = json.loads((plugin / "hooks" / "hooks.json").read_text())
    (entry,) = hooks["hooks"]["PreToolUse"]
    (hook,) = entry["hooks"]
    assert hook["type"] == "command"
    return hook["command"]


def _run_hook(command, payload, env, plugin):
    return subprocess.run(
        command,
        shell=True,
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        env={**env, "CLAUDE_PLUGIN_ROOT": str(plugin)},
        timeout=60,
    )


def test_the_composed_craft_plugin_runs_the_worker_guard_through_its_hook(world, tmp_path):  # inert-gate: allow seam smoke
    plugin = tmp_path / "composed" / "craft"
    _compose_craft(plugin)
    stamp_home = REPO_ROOT.parent
    state = tmp_path / "state"
    state.mkdir()
    (state / "provenance.json").write_text(json.dumps({"checkout": str(REPO_ROOT)}))
    env = {k: v for k, v in world.env.items() if k != "TRAILHEAD_GUARD_RULES"}
    env["HOME"] = str(stamp_home)
    env["LORE_VAULT_GUARD_ROOT"] = str(world.home / "vaults")
    command = _hook_command(plugin)

    operator = json.loads(OPERATOR.read_text())
    operator.update(tool_name="Read", tool_input={"file_path": str(world.vault / RECORD)})
    worker = world.payload("Read", {"file_path": str(world.vault / RECORD)})

    assert _run_hook(command, operator, env, plugin).returncode == 0
    done = _run_hook(command, worker, env, plugin)
    assert done.returncode == 2, done.stderr
    assert "role=slice-proposer tool=Read rule=vault-read" in done.stderr
    assert os.access(plugin / "scripts" / "worker_guard.py", os.R_OK)


class TestHookWithoutCheckout:
    @pytest.fixture
    def hook(self, world, tmp_path):
        plugin = tmp_path / "composed" / "craft"
        _compose_craft(plugin)
        env = {k: v for k, v in world.env.items() if k != "TRAILHEAD_GUARD_RULES"}
        env["TRAILHEAD_STATE_DIR"] = str(tmp_path / "no-state")
        command = _hook_command(plugin)
        return lambda payload: _run_hook(command, payload, env, plugin)

    def test_a_run_worker_call_is_denied(self, world, hook):
        done = hook(world.payload("Read", {"file_path": str(world.repo / "f.txt")}))

        assert done.returncode == 2
        assert "role=slice-proposer tool=Read rule=guard-unavailable" in done.stderr

    def test_a_craft_agent_no_step_file_names_is_allowed(self, world, hook):
        assert hook(world.payload("Read", {"file_path": str(world.repo / "f.txt")}, agent="craft:executor")).returncode == 0

    def test_the_operators_call_is_allowed(self, world, hook):
        operator = json.loads(OPERATOR.read_text())

        assert hook(operator).returncode == 0

    def test_with_the_rules_file_missing_only_run_workers_are_denied(self, world, hook, tmp_path):
        (tmp_path / "composed" / "craft" / "scripts" / "worker_guard.py").unlink()
        where = {"file_path": str(world.repo / "f.txt")}

        worker = hook(world.payload("Read", where))
        executor = hook(world.payload("Read", where, agent="craft:executor"))
        operator = hook(json.loads(OPERATOR.read_text()))

        assert worker.returncode == 2
        assert "rule=guard-unavailable" in worker.stderr
        assert executor.returncode == 0, executor.stderr
        assert operator.returncode == 0, operator.stderr

    def test_the_hook_script_is_executable_in_the_composed_plugin(self, world, tmp_path):
        plugin = tmp_path / "composed" / "craft"
        _compose_craft(plugin)
        script = plugin / "hooks" / "pre_tool_use.py"

        assert script.stat().st_mode & stat.S_IXUSR


class TestHookStampedEntry:
    @pytest.fixture
    def stand_in(self, world, tmp_path):
        """A checkout whose entry prints the rules module it was handed and exits with the code in $ENTRY_EXIT."""
        plugin = tmp_path / "composed" / "craft"
        _compose_craft(plugin)
        entry = world.home / "checkout" / "trailhead" / "harness" / "claude_code_pre_tool_use.py"
        entry.parent.mkdir(parents=True)
        entry.write_text(
            "import os, sys\n"
            "sys.stdin.read()\n"
            "print('rules=' + os.environ.get('TRAILHEAD_GUARD_RULES', ''), file=sys.stderr)\n"
            "sys.exit(int(os.environ['ENTRY_EXIT']))\n"
        )
        state = tmp_path / "state"
        state.mkdir()
        (state / "provenance.json").write_text(json.dumps({"checkout": str(world.home / "checkout")}))
        env = {k: v for k, v in world.env.items() if k != "TRAILHEAD_GUARD_RULES"}
        command = _hook_command(plugin)
        return plugin, lambda code: _run_hook(
            command, world.payload("Read", {"file_path": "x"}), {**env, "ENTRY_EXIT": str(code)}, plugin
        )

    def test_the_entry_is_handed_the_composed_plugins_own_rules(self, stand_in):
        plugin, run = stand_in

        done = run(0)

        assert done.returncode == 0
        assert f"rules={plugin / 'scripts' / 'worker_guard.py'}" in done.stderr

    @pytest.mark.parametrize("code,blocks", [(0, False), (2, True), (1, True), (137, True)])
    def test_only_an_entry_that_allows_lets_the_call_through(self, stand_in, code, blocks):
        _, run = stand_in

        assert (run(code).returncode == 2) is blocks
