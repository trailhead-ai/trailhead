"""The craft worker guard: a run worker reads no record and writes only into its own attempt folder.

Each case runs the pre-tool-use entry (trailhead/harness/claude_code_pre_tool_use.py) as a process, with the
rules module worker_guard.py, on a payload shaped like the one recorded from claude 2.1.337
(trailhead/tests/fixtures/pre_tool_use/subagent.json) and real files under tmp_path. The vault roots, the
runs root, the plugin root and the lore the guard asks for the vault list are all handed in by environment,
never taken from the live install: `lore` is a stand-in script on PATH that answers only `vault ls --json`
with the temporary vaults.
"""

from __future__ import annotations

import contextlib
import copy
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_run_dir import make_repo

from trailhead.capabilities import load_manifest
from trailhead.compose import apply_plan, compose_plan

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import events  # noqa: E402
import run_dir  # noqa: E402
import run_engine  # noqa: E402
import steps  # noqa: E402
import worker_guard  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]
PLUGIN = SCRIPTS.parent
ENTRY = REPO_ROOT / "trailhead" / "harness" / "claude_code_pre_tool_use.py"
SUBAGENT = REPO_ROOT / "trailhead" / "tests" / "fixtures" / "pre_tool_use" / "subagent.json"
OPERATOR = REPO_ROOT / "trailhead" / "tests" / "fixtures" / "pre_tool_use" / "operator_session.json"
RECORD = "spec/a-spec.md"
LENSES = ["builder", "breaker", "attacker", "advocate"]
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
DENIAL_LINE = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ role=(\S+) tool=(\S+) rule=(\S+?)(?: log-only)?$")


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

    def start_oneoff(self, role: str | None = None) -> Path:
        """Start a one-off in the open run through the engine's own oneoff command; the brief's path."""
        brief = self.tmp / "oneoff-words.md"
        brief.write_text("look into this\n")
        seams = run_engine.Seams(
            dispatch=lambda role, kind, model: {"kind": kind, "role": role, "model": model, "tool": "Agent"}
        )
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = run_engine.main(
                [
                    "oneoff", "--repo", str(self.repo), "--vault", str(self.vault), "--run", self.run,
                    "--file", str(brief), *(["--role", role] if role else []),
                ],
                seams=seams,
                harness_reader=lambda: [],
                env=self.env,
            )
        assert code == 0, err.getvalue()
        return Path(json.loads(out.getvalue())["inputs"]["brief"])

    def finish_oneoff(self) -> None:
        """Record the started one-off's usage through the engine's own returned command."""
        seams = run_engine.Seams(running=lambda worker_id: False, usage=lambda worker_id=None: {"unreadable": True})
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = run_engine.main(
                ["returned", "--repo", str(self.repo), "--vault", str(self.vault), "--run", self.run,
                 "--branch", "oneoff", "--worker-id", "w1", "--steps", str(PLUGIN / "skills" / "slice" / "steps.json")],
                seams=seams,
                harness_reader=lambda: [],
                env=self.env,
            )
        assert code == 0, err.getvalue()

    def begin_review(self) -> dict:
        """Begin the plan run's review step (four lens branches); {branch: attempt folder}."""
        out = self.run_dir(
            "begin", "--run", self.run, "--step", "review", "--branches", ",".join(LENSES),
            "--outcomes", "reviewed", "--success", "reviewed",
        )
        return {ln.split()[1]: Path(ln.split("dir: ")[1]) for ln in out.splitlines() if ln.startswith("branch: ")}

    def record_started(self, branch: str, role: str, step: str = "review") -> None:
        """Record a `worker-started` event for `role` on the open run's branch, as the engine does on a start."""
        ctx = run_dir.Ctx(
            SimpleNamespace(vault=str(self.vault)), run_dir._git, self.env, lambda: datetime.now(timezone.utc),
            events.lore_runner, None, lambda: "000000",
        )
        _, _, state, _ = run_dir.read_run(ctx, str(self.repo), self.run)
        ctx.emit(
            "worker-started", {"role": role, "model": "sonnet", "wkind": "ordinary"}, state.opened,
            step=step, seq=state.seq, branch=branch, attempt=1,
        )

    def begin_propose(self) -> Path:
        out = self.run_dir("begin", "--run", self.run, *PROPOSE_STEP_ARGS)
        return Path(out.split("dir: ")[1].split("\n")[0])

    def retry(self, attempt: int = 1) -> Path:
        self.run_dir(
            "check", "--run", self.run, "--branch", "worker", "--attempt", str(attempt), "--context", "returned"
        )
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


def refused_words(done):
    """The words a web-query denial names on its one reason line, or None when it names none."""
    found = re.search(r"rule=web-query; query words not accepted: ([^;]+);", done.stderr)
    return found.group(1).split(", ") if found else None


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

    @pytest.mark.parametrize(
        "tool,tool_input",
        [
            ("Grep", lambda p: {"pattern": "x", "path": str(p / "..")}),
            ("Grep", lambda p: {"pattern": "x", "path": str(p.parent.parent)}),
            ("Glob", lambda p: {"pattern": "**/*.md", "path": str(p.parent)}),
            ("Glob", lambda p: {"pattern": str(p.parent) + "/**/*.md"}),
            ("Grep", lambda p: {"pattern": "x", "glob": str(p.parent) + "/**/*.md"}),
        ],
        ids=["dotdot path", "grandparent path", "glob rooted above", "absolute glob above", "absolute grep glob above"],
    )
    def test_a_proposer_search_rooted_above_the_plugin_root_is_denied(self, world, attempt, tool, tool_input):
        denied(world.call(world.payload(tool, tool_input(PLUGIN))), tool, "plugin-read")

    def test_a_proposer_search_in_a_working_tree_that_does_not_hold_the_plugin_is_allowed(self, world, attempt):
        allowed(world.call(world.payload("Grep", {"pattern": "x", "path": str(world.repo)})))
        allowed(world.call(world.payload("Glob", {"pattern": str(world.repo) + "/**/*.txt"})))

    def test_a_proposer_search_from_a_working_tree_that_holds_the_plugin_is_denied(self, world, attempt):
        denied(world.call(world.payload("Grep", {"pattern": "x"}, cwd=PLUGIN.parent)), "Grep", "plugin-read")

    @pytest.fixture
    def source_copy(self, world, tmp_path):
        """A stamped checkout holding a source copy of the craft plugin; its plugin root."""
        checkout = world.home / "checkout"
        source = checkout / "tools" / "craft" / "plugins" / "craft"
        for rel in ("skills/slice/steps/propose.md", "skills/slice/steps/check-entries.md", "agents/slice-proposer.md"):
            (source / rel).parent.mkdir(parents=True, exist_ok=True)
            (source / rel).write_text("text\n")
        state = Path(world.env["TRAILHEAD_STATE_DIR"])
        state.mkdir(exist_ok=True)
        (state / "provenance.json").write_text(json.dumps({"checkout": str(checkout)}))
        return source

    def test_a_proposer_read_of_an_undeclared_file_in_the_stamped_checkouts_source_copy_is_denied(
        self, world, attempt, source_copy
    ):
        for rel in ("skills/slice/steps/check-entries.md", "agents/slice-proposer.md"):
            denied(world.call(read(world, source_copy / rel)), "Read", "plugin-read")

    def test_a_proposer_read_of_its_declared_procedure_in_the_source_copy_is_allowed(self, world, attempt, source_copy):
        allowed(world.call(read(world, source_copy / "skills/slice/steps/propose.md")))

    def test_a_proposer_search_rooted_above_the_source_copy_is_denied(self, world, attempt, source_copy):
        denied(
            world.call(world.payload("Grep", {"pattern": "x", "path": str(source_copy.parents[3])})),
            "Grep",
            "plugin-read",
        )

    def test_the_slice_entry_checker_may_read_the_two_files_its_own_step_declares(self, world, attempt):
        for rel in ("skills/slice/steps/check-entries.md", "agents/followup-checker.md"):
            allowed(
                world.call(world.payload("Read", {"file_path": str(PLUGIN / rel)}, agent="craft:slice-entry-checker"))
            )
        denied(
            world.call(
                world.payload(
                    "Read",
                    {"file_path": str(PLUGIN / "skills/slice/steps/propose.md")},
                    agent="craft:slice-entry-checker",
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
            allowed(
                world.call(world.payload("Read", {"file_path": str(plugin / rel)}, agent="craft:multi-worker"), env)
            )
        denied(
            world.call(world.payload("Read", {"file_path": str(plugin / "c.md")}, agent="craft:multi-worker"), env),
            "Read",
            "plugin-read",
            role="multi-worker",
        )


# -- reads outside the worker's own scope -------------------------------------


class TestReadScope:
    @pytest.fixture
    def key(self, world):
        """A stand-in ssh key under HOME, outside the working tree, the run and every vault."""
        path = world.home / ".ssh" / "id_stand_in"
        path.parent.mkdir(parents=True)
        path.write_text("not a key\n")
        return path

    @pytest.fixture
    def far_home(self, world):
        """A HOME that holds no vault, so a search rooted at it is judged by the read-scope rule alone."""
        home = world.tmp / "far-home"
        (home / ".ssh").mkdir(parents=True)
        (home / ".ssh" / "id_stand_in").write_text("not a key\n")
        return home, {"HOME": str(home)}

    def test_a_proposer_read_of_a_file_in_the_repository_root_above_its_working_directory_is_allowed(
        self, world, attempt
    ):
        sub = world.repo / "sub"
        sub.mkdir()

        allowed(world.call(world.payload("Read", {"file_path": str(world.repo / "f.txt")}, cwd=sub)))

    def test_a_proposer_started_at_a_camp_workspace_root_may_read_a_member_file(self, world):
        root = world.tmp / "ws"
        world.repo = make_repo(root / "member")
        (root / "manifest.json").write_text(
            json.dumps({"group": "grp", "slug": "engine", "members": [{"worktree_path": str(world.repo)}]})
        )
        world.open_run()
        world.begin_propose()

        allowed(world.call(world.payload("Read", {"file_path": str(world.repo / "f.txt")}, cwd=root)))

    @pytest.mark.parametrize("form", ["plain", "symlink", "case variant", "relative climb"])
    def test_a_proposer_read_of_a_file_under_home_outside_its_tree_is_denied_in_every_spelling(
        self, world, attempt, key, form
    ):
        link = world.repo / "link"
        link.symlink_to(key)
        spelled = {
            "plain": str(key),
            "symlink": str(link),
            "case variant": str(key).replace(".ssh", ".SSH"),
            "relative climb": os.path.relpath(key, world.repo),
        }[form]

        done = world.call(read(world, spelled))

        denied(done, "Read", "read-outside-scope")
        assert str(key.parent) not in done.stderr

    def test_a_proposer_read_of_a_case_variant_of_its_working_tree_is_denied(self, world, attempt):
        variant = Path(str(world.repo).replace("/repo", "/REPO"))
        if variant.exists():
            pytest.skip("case-insensitive filesystem: a case variant names the same folder")

        denied(world.call(read(world, variant / "f.txt")), "Read", "read-outside-scope")

    def test_a_proposer_read_of_a_sibling_folder_named_like_its_working_tree_prefix_is_denied(self, world, attempt):
        sibling = world.tmp / "repo-sibling"
        sibling.mkdir()
        (sibling / "f.txt").write_text("x\n")

        denied(world.call(read(world, sibling / "f.txt")), "Read", "read-outside-scope")

    def test_a_proposer_read_of_a_working_tree_symlink_to_a_file_outside_scope_is_denied(self, world, attempt, key):
        (world.repo / "link").symlink_to(key)

        denied(world.call(read(world, world.repo / "link")), "Read", "read-outside-scope")

    @pytest.mark.parametrize(
        "tool,tool_input",
        [
            ("Grep", lambda h: {"pattern": "x", "path": str(h)}),
            ("Grep", lambda h: {"pattern": "x", "path": "~"}),
            ("Glob", lambda h: {"pattern": "**/*", "path": str(h)}),
            ("Glob", lambda h: {"pattern": "~/.ssh/*"}),
            ("Grep", lambda h: {"pattern": "x", "glob": str(h) + "/.ssh/*"}),
            ("Glob", lambda h: {"pattern": "../far-home/.ssh/*"}),
            ("Glob", lambda h: {"pattern": "../../../../../../../../../tmp/../" + str(h).lstrip("/") + "/.ssh/*"}),
        ],
        ids=[
            "grep rooted at home",
            "grep rooted at the home-relative path",
            "glob rooted at home",
            "glob with a home-relative pattern",
            "grep with an absolute glob into home",
            "glob whose base climbs out with dotdot",
            "glob whose base climbs to the root and back",
        ],
    )
    def test_a_proposer_search_reaching_outside_its_scope_is_denied(self, world, attempt, far_home, tool, tool_input):
        home, env = far_home

        done = world.call(world.payload(tool, tool_input(home)), env)

        denied(done, tool, "read-outside-scope")

    def test_a_proposer_search_rooted_at_a_symlink_to_home_is_denied(self, world, attempt, far_home):
        home, env = far_home
        (world.repo / "homelink").symlink_to(home)

        done = world.call(world.payload("Grep", {"pattern": "x", "path": str(world.repo / "homelink")}), env)

        denied(done, "Grep", "read-outside-scope")

    def test_a_search_rooted_at_the_filesystem_root_is_outside_a_workers_scope(self, world, attempt):
        steps = worker_guard.worker_steps(PLUGIN)
        runs = [(world.root, None)]

        assert worker_guard.reads_outside_scope("slice-proposer", ["/"], str(world.repo), world.env, steps, runs)
        assert not worker_guard.reads_outside_scope(
            "slice-proposer", [str(world.repo / "f.txt")], str(world.repo), world.env, steps, runs
        )

    def test_the_scout_may_read_its_declared_input_file_and_its_own_attempt_folder(self, world, scout):
        (scout / "notes.md").write_text("n\n")

        inputs = world.root / "prior-art-inputs.json"
        allowed(world.call(world.payload("Read", {"file_path": str(inputs)}, agent=SCOUT)))
        allowed(world.call(world.payload("Read", {"file_path": str(scout / "notes.md")}, agent=SCOUT)))
        allowed(
            world.call(
                world.payload("Read", {"file_path": str(PLUGIN / "skills/plan/steps/prior-art.md")}, agent=SCOUT)
            )
        )

    @pytest.mark.parametrize("where", ["run directory file", "working tree file"])
    def test_the_scout_cannot_read_another_run_directory_file_or_a_working_tree_file(self, world, scout, where):
        (world.root / "plan-inputs.json").write_text("{}")
        target = {"run directory file": world.root / "plan-inputs.json", "working tree file": world.repo / "f.txt"}[
            where
        ]

        denied(
            world.call(world.payload("Read", {"file_path": str(target)}, agent=SCOUT)),
            "Read",
            "read-outside-scope",
            role="prior-art-scout",
        )

    def test_the_scout_may_read_its_current_steps_own_step_file(self, world, scout):
        step_file = scout.parents[1] / "step.json"

        assert step_file.is_file()
        allowed(world.call(world.payload("Read", {"file_path": str(step_file)}, agent=SCOUT)))

    @pytest.mark.parametrize("other_dir", ["a different step", "the same step at a different seq"])
    def test_the_scout_cannot_read_another_steps_step_file(self, world, scout, other_dir):
        own = scout.parents[1].name
        name = {"a different step": "0000-other", "the same step at a different seq": "0099-" + own.split("-", 1)[1]}[
            other_dir
        ]
        assert name != own
        other = world.root / "steps" / name
        other.mkdir(parents=True)
        (other / "step.json").write_text("{}")

        denied(
            world.call(world.payload("Read", {"file_path": str(other / "step.json")}, agent=SCOUT)),
            "Read",
            "read-outside-scope",
            role="prior-art-scout",
        )

    def test_the_scout_cannot_search_its_run_directory_or_working_tree(self, world, scout):
        for path in (world.root, world.repo):
            denied(
                world.call(world.payload("Grep", {"pattern": "x", "path": str(path)}, agent=SCOUT)),
                "Grep",
                "read-outside-scope",
                role="prior-art-scout",
            )

    def test_a_proposer_read_of_the_run_directory_of_another_open_run_it_is_not_working_for_is_denied(
        self, world, attempt
    ):
        first_root = world.root
        world.open_run()
        (world.root / "slice-inputs.json").write_text("{}")
        (first_root / "slice-inputs.json").write_text("{}")

        allowed(world.call(read(world, first_root / "slice-inputs.json")))
        denied(world.call(read(world, world.root / "slice-inputs.json")), "Read", "read-outside-scope")

    def test_with_two_runs_in_which_the_worker_is_current_it_may_read_either_run_directory(self, world, attempt):
        first_root = world.root
        world.open_run()
        world.begin_propose()
        for root in (first_root, world.root):
            (root / "slice-inputs.json").write_text("{}")

        allowed(world.call(read(world, first_root / "slice-inputs.json")))
        allowed(world.call(read(world, world.root / "slice-inputs.json")))

    def test_a_vault_or_plugin_read_keeps_its_own_rule_name_ahead_of_the_read_scope_rule(self, world, attempt):
        denied(world.call(read(world, world.vault / RECORD)), "Read", "vault-read")
        denied(world.call(read(world, PLUGIN / "agents/slice-proposer.md")), "Read", "plugin-read")

    def test_the_latest_denial_the_engine_reads_back_names_the_read_scope_rule_and_no_path(self, world, attempt, key):
        done = world.call(read(world, key))

        assert worker_guard.latest_denial(world.root, "slice-proposer") == (
            "role=slice-proposer tool=Read rule=read-outside-scope"
        )
        assert str(key) not in done.stderr and str(key) not in "\n".join(world.denials())

    def test_the_off_switch_lets_a_read_outside_scope_through_and_logs_it(self, world, attempt, key):
        done = world.call(read(world, key), {worker_guard.LOG_ONLY_ENV: "1"})

        allowed(done)
        (line,) = world.denials()
        assert line.endswith("rule=read-outside-scope log-only")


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

        denied(
            world.call(world.payload("Write", {"file_path": str(attempt / "proposal.json")})),
            "Write",
            "write-outside-attempt",
        )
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

    def test_a_proposer_write_to_a_case_variant_of_its_attempt_folder_is_denied(self, world, attempt):
        variant = Path(str(attempt).replace("attempt-1", "ATTEMPT-1"))
        if variant.exists():
            pytest.skip("case-insensitive filesystem: a case variant names the same folder")

        denied(
            world.call(world.payload("Write", {"file_path": str(variant / "proposal.json")})),
            "Write",
            "write-outside-attempt",
        )

    def test_a_proposer_started_at_a_camp_workspace_root_may_write_into_its_attempt_folder(self, world):
        # A camp-workspace session is rooted at the workspace, which is not a git checkout; its workers start there.
        root = world.tmp / "ws"
        world.repo = make_repo(root / "member")
        manifest = {"group": "grp", "slug": "engine", "members": [{"worktree_path": str(world.repo)}]}
        (root / "manifest.json").write_text(json.dumps(manifest))
        world.open_run()
        attempt = world.begin_propose()

        allowed(world.call(world.payload("Write", {"file_path": str(attempt / "proposal.json")}, cwd=root)))

    def test_a_proposer_write_with_no_open_run_is_denied(self, world):
        denied(world.call(world.payload("Write", {"file_path": str(world.tmp / "x.json")})), "Write", "no-open-run")

    def test_a_proposer_read_with_no_open_run_is_denied(self, world):
        denied(world.call(read(world, world.repo / "f.txt")), "Read", "no-open-run")

    def test_a_write_by_a_worker_that_is_not_the_current_one_is_denied(self, world, attempt):
        payload = world.payload("Write", {"file_path": str(attempt / "report.json")}, agent="craft:slice-entry-checker")

        denied(world.call(payload), "Write", "no-current-worker", role="slice-entry-checker")


# -- a step with several worker branches ---------------------------------------


class TestGroupStepWrites:
    @pytest.fixture
    def council(self, world, tmp_path):
        """A run on a group step with two branches open, each with its own agent; (plugin env, {branch: attempt})."""
        plugin = tmp_path / "group-plugin"
        (plugin / "skills" / "x").mkdir(parents=True)
        (plugin / "a.md").write_text("text\n")
        branches = [
            {"name": "north", "agent": "reviewer-north", "procedure": ["a.md"]},
            {"name": "south", "agent": "reviewer-south", "procedure": ["a.md"]},
        ]
        doc = {"steps": [{"name": "council", "kind": "worker", "branches": branches}]}
        (plugin / "skills" / "x" / "steps.json").write_text(json.dumps(doc))
        world.open_run()
        out = world.run_dir(
            "begin", "--run", world.run, "--step", "council", "--branches", "north,south",
            "--outcomes", "DONE", "--success", "DONE",
        )
        attempts = {
            ln.split()[1]: Path(ln.split("dir: ")[1]) for ln in out.splitlines() if ln.startswith("branch: ")
        }
        return {"CLAUDE_PLUGIN_ROOT": str(plugin)}, attempts

    def write(self, world, env, role, target):
        return world.call(world.payload("Write", {"file_path": str(target)}, agent=f"craft:{role}"), env)

    def test_a_branch_role_may_write_inside_its_own_open_attempt(self, world, council):
        env, attempts = council

        allowed(self.write(world, env, "reviewer-north", attempts["north"] / "notes.md"))
        allowed(self.write(world, env, "reviewer-south", attempts["south"] / "notes.md"))

    def test_a_branch_role_writing_inside_another_branchs_attempt_is_denied_as_no_current_worker(
        self, world, council
    ):
        env, attempts = council

        denied(
            self.write(world, env, "reviewer-north", attempts["south"] / "notes.md"),
            "Write",
            "no-current-worker",
            role="reviewer-north",
        )

    def test_a_branch_role_writing_outside_every_attempt_is_denied_as_write_outside_attempt(self, world, council):
        env, _ = council

        denied(
            self.write(world, env, "reviewer-north", world.repo / "new.txt"),
            "Write",
            "write-outside-attempt",
            role="reviewer-north",
        )

    def test_a_group_step_whose_branches_share_one_agent_is_refused_by_the_loader(self, world, council, tmp_path):
        env, _ = council
        plugin = Path(env["CLAUDE_PLUGIN_ROOT"])
        (plugin / "agents").mkdir()
        (plugin / "agents" / "shared-reviewer.md").write_text(
            "---\nname: shared-reviewer\ntools: Read, Write\n---\nbody\n"
        )
        doc = {
            "steps": [
                {
                    "name": "council",
                    "kind": "worker",
                    "branches": [
                        {"name": n, "agent": "shared-reviewer", "procedure": ["a.md"]} for n in ("north", "south")
                    ],
                    "outcomes": {"DONE": "finish"},
                    "success": ["DONE"],
                },
                {"name": "finish", "kind": "end"},
            ]
        }
        path = plugin / "skills" / "x" / "steps.json"
        path.write_text(json.dumps(doc))

        with pytest.raises(steps.StepFileError) as refused:
            steps.load_steps(path, agents_dir=plugin / "agents", harness_names=set())

        assert (refused.value.code, refused.value.step, refused.value.field) == (
            "branches-share-agent", "council", "branches.south.agent"
        )
        assert "north" in refused.value.message and "south" in refused.value.message


class TestShippedCouncilLenses:
    @pytest.fixture
    def lenses(self, world):
        """The shipped plan step file's review step with all four lens branches open: {lens: attempt folder}."""
        world.open_run()
        return world.begin_review()

    def write(self, world, lens, target):
        return world.call(world.payload("Write", {"file_path": str(target)}, agent=f"craft:council-{lens}"))

    @pytest.mark.parametrize("lens", LENSES)
    def test_each_lens_may_write_its_own_findings_file(self, world, lenses, lens):
        allowed(self.write(world, lens, lenses[lens] / "findings.json"))

    @pytest.mark.parametrize(
        "lens,sibling", [(a, b) for a in LENSES for b in LENSES if a != b], ids=lambda v: v
    )
    def test_a_lens_writing_into_a_sibling_lenss_attempt_is_denied_as_no_current_worker(
        self, world, lenses, lens, sibling
    ):
        denied(
            self.write(world, lens, lenses[sibling] / "findings.json"),
            "Write",
            "no-current-worker",
            role=f"council-{lens}",
        )


class TestShippedSpecAdapter:
    @pytest.fixture
    def adapter(self, world):
        """The shipped adapt step file's revise-tasks step open for its worker; the attempt folder."""
        world.open_run()
        out = world.run_dir(
            "begin", "--run", world.run, "--step", "revise-tasks", "--branches", "worker",
            "--outcomes", "revised", "--success", "revised",
        )
        return Path(out.split("dir: ")[1].split("\n")[0])

    def call(self, world, tool, tool_input):
        return world.call(world.payload(tool, tool_input, agent="craft:spec-adapter"))

    @pytest.mark.parametrize("tool", ["Read", "Grep", "Glob"])
    def test_a_record_read_is_denied_as_a_vault_read(self, world, adapter, tool):
        target = world.vault / RECORD
        tool_input = {
            "Read": {"file_path": str(target)},
            "Grep": {"pattern": "x", "path": str(target)},
            "Glob": {"pattern": str(world.vault / "spec" / "*.md")},
        }[tool]

        denied(self.call(world, tool, tool_input), tool, "vault-read", role="spec-adapter")

    @pytest.mark.parametrize("where", ["repo", "run-dir", "sibling-attempt"])
    def test_a_write_outside_its_attempt_folder_is_denied(self, world, adapter, where):
        target = {
            "repo": world.repo / "f.txt",
            "run-dir": world.root / "adapt-revision.json",
            "sibling-attempt": adapter.parent / "elsewhere" / "adapt-revision.json",
        }[where]

        done = self.call(world, "Write", {"file_path": str(target)})

        denied(done, "Write", "write-outside-attempt", role="spec-adapter")

    def test_a_write_of_the_revision_into_its_attempt_folder_is_allowed(self, world, adapter):
        allowed(self.call(world, "Write", {"file_path": str(adapter / "adapt-revision.json")}))

    def test_a_read_of_its_declared_procedure_is_allowed_and_of_another_plugin_file_is_denied(self, world, adapter):
        allowed(self.call(world, "Read", {"file_path": str(PLUGIN / "skills" / "adapt" / "steps" / "revise-tasks.md")}))
        denied(
            self.call(world, "Read", {"file_path": str(PLUGIN / "skills" / "plan" / "steps" / "revise.md")}),
            "Read", "plugin-read", role="spec-adapter",
        )


class TestRetiredRole:
    @pytest.fixture
    def pre_upgrade(self, world):
        """An open run whose review branch started `council-reviewer`, an agent no step file names now."""
        world.open_run()
        attempts = world.begin_review()
        world.record_started("builder", "council-reviewer")
        return attempts

    def reviewer(self, world, tool, tool_input):
        return world.call(world.payload(tool, tool_input, agent="craft:council-reviewer"))

    @pytest.mark.parametrize("where", ["vault", "working-tree"])
    def test_a_retired_reviewers_read_is_denied_as_retired_role_wherever_it_reads(self, world, pre_upgrade, where):
        target = world.vault / RECORD if where == "vault" else world.repo / "f.txt"

        done = self.reviewer(world, "Read", {"file_path": str(target)})

        denied(done, "Read", "retired-role", role="council-reviewer")

    @pytest.mark.parametrize(
        "tool, tool_input",
        [("WebFetch", {"url": "https://example.com"}), ("WebSearch", {"query": "anything"})],
    )
    def test_a_retired_reviewers_web_call_is_denied_as_retired_role(self, world, pre_upgrade, tool, tool_input):
        denied(self.reviewer(world, tool, tool_input), tool, "retired-role", role="council-reviewer")

    def test_a_retired_reviewers_write_into_its_old_attempt_is_denied_as_retired_role(self, world, pre_upgrade):
        done = self.reviewer(world, "Write", {"file_path": str(pre_upgrade["builder"] / "findings.json")})

        denied(done, "Write", "retired-role", role="council-reviewer")

    def test_the_retired_role_denial_is_recorded_in_the_run_with_no_path(self, world, pre_upgrade):
        self.reviewer(world, "Read", {"file_path": str(world.repo / "f.txt")})

        assert [ln.split(" ", 1)[1] for ln in world.denials()] == ["role=council-reviewer tool=Read rule=retired-role"]
        assert worker_guard.latest_denial(world.root, "council-reviewer") == (
            "role=council-reviewer tool=Read rule=retired-role"
        )

    def test_a_retired_role_denial_goes_only_into_the_runs_that_started_it(self, world, pre_upgrade):
        first = world.root
        world.open_run()

        self.reviewer(world, "Read", {"file_path": str(world.repo / "f.txt")})

        assert (first / worker_guard.DENIALS_FILE).read_text().count("rule=retired-role") == 1
        assert not (world.root / worker_guard.DENIALS_FILE).exists()

    def test_the_off_switch_lets_a_retired_role_through_and_logs_it(self, world, pre_upgrade):
        done = world.call(
            world.payload("Read", {"file_path": str(world.repo / "f.txt")}, agent="craft:council-reviewer"),
            {worker_guard.LOG_ONLY_ENV: "1"},
        )

        allowed(done)
        assert world.denials()[-1].endswith("role=council-reviewer tool=Read rule=retired-role log-only")

    def test_a_craft_role_no_open_run_started_stays_unjudged(self, world, pre_upgrade):
        allowed(world.call(world.payload("Read", {"file_path": str(world.vault / RECORD)}, agent="craft:executor")))

    @pytest.mark.parametrize(
        ("tool", "tool_input"),
        [
            ("Read", {"file_path": "f.txt"}),
            ("WebSearch", {"query": "existing hook"}),
            ("WebFetch", {"url": "https://example.com"}),
        ],
    )
    def test_a_craft_role_in_a_repository_with_no_run_folder_is_judged_without_any_lore_call(
        self, world, tool, tool_input
    ):
        calls = []
        tool_input = {k: str(world.repo / v) if k == "file_path" else v for k, v in tool_input.items()}

        def runner(argv, stdin=None):
            calls.append(argv)
            raise AssertionError(f"lore was called: {argv}")

        allow, reason = worker_guard.decide(
            "executor",
            tool,
            tool_input,
            world.payload(tool, tool_input, agent="craft:executor"),
            env=world.env,
            runner=runner,
        )

        assert (allow, reason, calls) == (True, "", [])

    def test_a_retired_role_with_no_open_run_stays_unjudged(self, world):
        allowed(self.reviewer(world, "Read", {"file_path": str(world.repo / "f.txt")}))

    def test_a_retired_role_stays_unjudged_when_the_run_state_cannot_be_read(self, world, pre_upgrade, tmp_path):
        broken = tmp_path / "broken-bin"
        broken.mkdir()
        lore = broken / "lore"
        lore.write_text("#!/bin/sh\nexit 1\n")
        lore.chmod(0o755)
        env = {"PATH": f"{broken}{os.pathsep}{os.environ['PATH']}"}

        done = world.call(
            world.payload("Read", {"file_path": str(world.repo / "f.txt")}, agent="craft:council-reviewer"), env
        )

        allowed(done)

    def test_a_retired_role_stays_unjudged_when_the_run_log_holds_a_line_the_run_cannot_account_for(
        self, world, pre_upgrade
    ):
        with (world.vault / "events" / "hosta" / "2026-12.jsonl").open("a") as log:
            log.write("not an event\n")

        done = self.reviewer(world, "Read", {"file_path": str(world.repo / "f.txt")})

        assert done.returncode == 0 and "worker guard" not in done.stderr

    def test_the_oneoff_worker_stays_judged_by_its_own_rules_while_a_retired_role_is_open(self, world, pre_upgrade):
        world.start_oneoff()

        allowed(world.call(world.payload("Read", {"file_path": str(world.repo / "f.txt")}, agent=ONEOFF)))
        denied(
            world.call(world.payload("Read", {"file_path": str(world.vault / RECORD)}, agent="craft:oneoff-worker")),
            "Read",
            "vault-read",
            role="oneoff-worker",
        )

    def test_a_role_only_a_one_off_started_is_not_retired(self, world):
        world.open_run()
        world.record_started("oneoff", "log-sifter", step="oneoff")

        allowed(world.call(world.payload("Read", {"file_path": str(world.repo / "f.txt")}, agent="craft:log-sifter")))


# -- several open runs in one placement --------------------------------------


class TestSeveralOpenRuns:
    @pytest.fixture
    def two(self, world, attempt):
        """The first run holds the open propose attempt; a second run is open beside it with no step begun."""
        first_root, first_attempt = world.root, attempt
        world.open_run()
        return first_root, first_attempt

    def test_the_worker_of_the_one_run_whose_current_step_is_its_own_may_write_its_attempt(self, world, two):
        _, first_attempt = two

        allowed(world.call(world.payload("Write", {"file_path": str(first_attempt / "proposal.json")})))

    def test_the_worker_of_the_one_run_whose_current_step_is_its_own_may_read_its_working_tree(self, world, two):
        allowed(world.call(read(world, world.repo / "f.txt")))

    def test_that_worker_still_cannot_read_a_vault_record(self, world, two):
        denied(world.call(read(world, world.vault / RECORD)), "Read", "vault-read")

    def test_a_write_outside_the_attempt_of_that_run_is_denied(self, world, two):
        denied(
            world.call(world.payload("Write", {"file_path": str(world.repo / "x")})), "Write", "write-outside-attempt"
        )

    def test_a_worker_no_open_runs_current_step_names_is_denied_for_a_write(self, world, two):
        _, first_attempt = two
        payload = world.payload(
            "Write", {"file_path": str(first_attempt / "r.json")}, agent="craft:slice-entry-checker"
        )

        denied(world.call(payload), "Write", "no-current-worker", role="slice-entry-checker")

    @pytest.fixture
    def both(self, world, two):
        """Two open runs, each with the propose step's worker attempt open: (first root, first attempt, second
        root, second attempt)."""
        first_root, first_attempt = two
        second_attempt = world.begin_propose()
        return first_root, first_attempt, world.root, second_attempt

    @pytest.mark.parametrize("which", [1, 3])
    def test_when_two_runs_both_have_this_worker_current_it_may_write_either_runs_open_attempt(
        self, world, both, which
    ):
        allowed(world.call(world.payload("Write", {"file_path": str(both[which] / "proposal.json")})))

    def test_when_two_runs_both_have_this_worker_current_a_write_placed_in_a_run_whose_log_has_a_gap_is_unresolvable(
        self, world, both
    ):
        (log,) = (world.vault / "events").rglob("*.jsonl")
        with log.open("a") as f:
            f.write("not an event\n")

        done = world.call(world.payload("Write", {"file_path": str(both[1] / "p.json")}))

        assert done.returncode == 2
        assert "role=slice-proposer tool=Write rule=unresolvable" in done.stderr.splitlines()[-1]

    def test_when_two_runs_both_have_this_worker_current_it_may_read_its_working_tree(self, world, both):
        allowed(world.call(read(world, world.repo / "f.txt")))

    def test_when_two_runs_both_have_this_worker_current_it_still_cannot_read_a_vault_record(self, world, both):
        denied(world.call(read(world, world.vault / RECORD)), "Read", "vault-read")

    def test_when_two_runs_both_have_this_worker_current_a_write_in_neither_attempt_is_denied_as_ambiguous_in_each_runs_denials_file(  # noqa: E501
        self, world, both
    ):
        first_root, _, second_root, _ = both

        denied(world.call(world.payload("Write", {"file_path": str(world.repo / "p.json")})), "Write", "ambiguous-run")

        for root in (first_root, second_root):
            (line,) = (root / worker_guard.DENIALS_FILE).read_text().splitlines()
            assert DENIAL_LINE.match(line).groups() == ("slice-proposer", "Write", "ambiguous-run")


# -- a one-off worker --------------------------------------------------------

ONEOFF = "craft:oneoff-worker"


def oneoff_denied(done, tool, rule):
    denied(done, tool, rule, role="oneoff-worker")


class TestOneoffWorker:
    @pytest.fixture
    def brief(self, world):
        """A run with a one-off started on it (no step worker open); the brief's path."""
        world.open_run()
        return world.start_oneoff()

    def test_a_oneoff_worker_may_read_its_working_tree(self, world, brief):
        allowed(world.call(world.payload("Read", {"file_path": str(world.repo / "f.txt")}, agent=ONEOFF)))

    def test_a_oneoff_worker_may_read_the_brief_in_its_run_directory(self, world, brief):
        allowed(world.call(world.payload("Read", {"file_path": str(brief)}, agent=ONEOFF)))

    def test_a_oneoff_worker_may_read_its_own_agent_file(self, world, brief):
        own = PLUGIN / "agents" / "oneoff-worker.md"
        allowed(world.call(world.payload("Read", {"file_path": str(own)}, agent=ONEOFF)))

    def test_a_oneoff_worker_with_no_run_open_may_read_its_working_tree_only(self, world):
        allowed(world.call(world.payload("Read", {"file_path": str(world.repo / "f.txt")}, agent=ONEOFF)))
        denied_read = world.call(world.payload("Read", {"file_path": str(world.home / "x")}, agent=ONEOFF))
        oneoff_denied(denied_read, "Read", "read-outside-scope")

    def test_a_oneoff_worker_outside_any_repository_may_read_its_working_directory(self, world):
        plain = world.tmp / "plain"
        plain.mkdir()
        (plain / "notes.txt").write_text("x\n")

        allowed(world.call(world.payload("Read", {"file_path": str(plain / "notes.txt")}, agent=ONEOFF, cwd=plain)))

    def test_a_oneoff_worker_cannot_read_a_vault_record(self, world, brief):
        oneoff_denied(
            world.call(world.payload("Read", {"file_path": str(world.vault / RECORD)}, agent=ONEOFF)),
            "Read",
            "vault-read",
        )

    def test_a_oneoff_worker_cannot_read_an_undeclared_plugin_file(self, world, brief):
        oneoff_denied(
            world.call(world.payload("Read", {"file_path": str(PLUGIN / "agents" / "executor.md")}, agent=ONEOFF)),
            "Read",
            "plugin-read",
        )

    def test_a_oneoff_worker_cannot_read_a_file_outside_its_tree_and_run(self, world, brief):
        key = world.home / ".ssh" / "id_stand_in"
        key.parent.mkdir(parents=True)
        key.write_text("not a key\n")

        done = world.call(world.payload("Read", {"file_path": str(key)}, agent=ONEOFF))

        oneoff_denied(done, "Read", "read-outside-scope")
        assert str(key.parent) not in done.stderr

    @pytest.mark.parametrize(
        "tool,field",
        [("Write", "file_path"), ("Edit", "file_path"), ("MultiEdit", "file_path"), ("NotebookEdit", "notebook_path")],
    )
    def test_a_oneoff_worker_cannot_write_a_file_with_any_file_tool(self, world, brief, tool, field):
        done = world.call(world.payload(tool, {field: str(world.repo / "x")}, agent=ONEOFF))

        oneoff_denied(done, tool, "oneoff-write")
        assert str(world.repo) not in done.stderr
        (line,) = world.denials()
        assert DENIAL_LINE.match(line).groups() == ("oneoff-worker", tool, "oneoff-write")

    def test_a_oneoff_worker_cannot_write_into_its_run_directory(self, world, brief):
        oneoff_denied(
            world.call(world.payload("Write", {"file_path": str(brief.parent / "answer.md")}, agent=ONEOFF)),
            "Write",
            "oneoff-write",
        )

    def test_a_oneoff_worker_is_denied_a_write_when_no_run_is_open(self, world):
        oneoff_denied(
            world.call(world.payload("Write", {"file_path": str(world.repo / "x")}, agent=ONEOFF)),
            "Write",
            "oneoff-write",
        )

    def test_a_oneoff_worker_is_denied_a_web_fetch_and_a_web_search(self, world, brief):
        oneoff_denied(
            world.call(world.payload("WebFetch", {"url": "https://example.com"}, agent=ONEOFF)), "WebFetch", "web-fetch"
        )
        oneoff_denied(
            world.call(world.payload("WebSearch", {"query": "existing library"}, agent=ONEOFF)),
            "WebSearch",
            "web-query",
        )

    def test_a_oneoff_worker_started_in_one_of_two_runs_reads_only_that_runs_directory(self, world, brief):
        world.open_run()

        allowed(world.call(world.payload("Read", {"file_path": str(brief)}, agent=ONEOFF)))
        oneoff_denied(
            world.call(world.payload("Read", {"file_path": str(world.root / "run.json")}, agent=ONEOFF)),
            "Read",
            "read-outside-scope",
        )

    def test_a_oneoff_worker_does_not_read_a_run_directory_whose_oneoff_branch_never_started(self, world, attempt):
        oneoff_denied(
            world.call(world.payload("Read", {"file_path": str(world.root / "run.json")}, agent=ONEOFF)),
            "Read",
            "read-outside-scope",
        )

    def test_a_oneoff_worker_whose_usage_was_recorded_no_longer_reads_its_run_directory(self, world, brief):
        allowed(world.call(world.payload("Read", {"file_path": str(brief)}, agent=ONEOFF)))

        world.finish_oneoff()

        oneoff_denied(
            world.call(world.payload("Read", {"file_path": str(brief)}, agent=ONEOFF)), "Read", "read-outside-scope"
        )

    def test_a_oneoff_worker_whose_run_log_has_a_gap_is_unresolvable(self, world, brief):
        (log,) = (world.vault / "events").rglob("*.jsonl")
        with log.open("a") as f:
            f.write("not an event\n")

        done = world.call(world.payload("Read", {"file_path": str(world.repo / "f.txt")}, agent=ONEOFF))

        assert done.returncode == 2
        assert "role=oneoff-worker tool=Read rule=unresolvable" in done.stderr.splitlines()[-1]

    @pytest.mark.parametrize("tool,field", [("Write", "file_path"), ("Read", "file_path")])
    def test_the_executor_reads_and_writes_anywhere_while_a_oneoff_is_open(self, world, brief, tool, field):
        target = world.vault / RECORD if tool == "Read" else world.repo / "built.py"

        allowed(world.call(world.payload(tool, {field: str(target)}, agent="craft:executor")))

    def test_a_oneoff_worker_whose_guard_entry_cannot_run_is_denied(self):
        line = worker_guard.unavailable_line(ONEOFF, PLUGIN)

        assert line == "worker guard denied role=oneoff-worker rule=guard-unavailable"

    def test_the_executor_is_not_denied_when_the_guard_entry_cannot_run(self):
        assert worker_guard.unavailable_line("craft:executor", PLUGIN) is None


# -- whose calls the guard judges ------------------------------------------


class TestWhoseCalls:
    def test_the_operator_sessions_calls_are_allowed_whatever_the_path(self, world):
        payload = json.loads(OPERATOR.read_text())
        payload.update(tool_name="Read", tool_input={"file_path": str(world.vault / RECORD)})

        allowed(world.call(payload))

    def test_another_plugins_agent_is_allowed_whatever_the_path(self, world):
        allowed(
            world.call(
                world.payload("Read", {"file_path": str(world.vault / RECORD)}, agent="otherplugin:slice-proposer")
            )
        )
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
        allowed(world.call(world.payload("Bash", {"command": "true"})))


# -- web search and fetch ---------------------------------------------------

SCOUT = "craft:prior-art-scout"
SCOUT_STEP_ARGS = ["--step", "prior-art", "--branches", "worker", "--outcomes", "surveyed", "--success", "surveyed"]
SCOUT_INPUTS = {"title": "Guard the Pre Tool hook", "value_claim": "Scouts search safely for hooks"}
COUNT_FILE = "web-search-attempts.log"


@pytest.fixture
def scout(world):
    """A run whose prior-art step has the scout's attempt open and its web-safe input file in the run directory."""
    world.open_run()
    out = world.run_dir("begin", "--run", world.run, *SCOUT_STEP_ARGS)
    (world.root / "prior-art-inputs.json").write_text(json.dumps(SCOUT_INPUTS))
    return Path(out.split("dir: ")[1].split("\n")[0])


def search(world, query, agent=SCOUT, **extra):
    return world.payload("WebSearch", {"query": query, **extra}, agent=agent)


class TestWebRules:
    @pytest.mark.parametrize(
        "query",
        [
            "existing library hook",
            "product service Pre Tool",
            "EXISTING Library GUARD",
            "existing hooks guards scout",
            "existing Pre-Tool library",
            "\uff45\uff58\uff49\uff53\uff54\uff49\uff4e\uff47 hook",
            "existing pre tool OR hook",
            '"pre tool" library',
            "existing library",
        ],
        ids=[
            "template and title words",
            "template and title words again",
            "case differs from the input",
            "plural s on either side",
            "hyphen split of a title phrase",
            "full-width letters that normalise to a template word",
            "OR between words",
            "double quotes around a phrase",
            "template words alone",
        ],
    )
    def test_the_scout_search_built_from_template_and_input_words_is_allowed(self, world, scout, query):
        allowed(world.call(search(world, query)))

    def test_the_scout_search_with_a_mode_key_is_allowed(self, world, scout):
        allowed(world.call(search(world, "existing hook", mode="standard")))

    @pytest.mark.parametrize("key", ["allowed_domains", "blocked_domains"])
    @pytest.mark.parametrize("value", [["example.com"], 0, False, "", {}, None], ids=repr)
    def test_a_scout_search_carrying_a_domain_filter_is_denied(self, world, scout, key, value):
        denied(
            world.call(search(world, "existing hook", **{key: value})),
            "WebSearch",
            "web-query",
            role="prior-art-scout",
        )

    @pytest.mark.parametrize("key", ["allowed_domains", "blocked_domains"])
    def test_a_scout_search_with_an_empty_domain_filter_is_allowed(self, world, scout, key):
        allowed(world.call(search(world, "existing hook", **{key: []})))

    def test_a_scout_search_takes_value_claim_words_too(self, world, scout):
        allowed(world.call(search(world, "scouts safely")))

    def test_a_scout_search_matches_input_words_written_in_full_width_letters(self, world, scout):
        title = "\uff27\uff55\uff41\uff52\uff44"
        (world.root / "prior-art-inputs.json").write_text(json.dumps({"title": title, "value_claim": ""}))

        allowed(world.call(search(world, "guard")))

    def test_the_scouts_second_search_is_allowed(self, world, scout):
        allowed(world.call(search(world, "existing library")))
        allowed(world.call(search(world, "product service")))

    @pytest.mark.parametrize(
        "query",
        ["existing /etc/passwd", "existing spec/a-spec", "existing library kubernetes"],
        ids=["a path", "a record name", "a word in neither input field"],
    )
    def test_a_scout_search_with_a_word_outside_the_template_and_the_inputs_is_denied(self, world, scout, query):
        denied(world.call(search(world, query)), "WebSearch", "web-query", role="prior-art-scout")

    @pytest.mark.parametrize(
        ("query", "named"),
        [
            ("existing library kubernetes", ["kubernetes"]),
            ("existing resumable hook interrupted resumable hook log", ["resumable", "interrupted", "log"]),
            ("Kubernetes existing KUBERNETES", ["Kubernetes"]),
            ("existing /etc/passwd", ["etc", "passwd"]),
        ],
        ids=["one word", "several words, one repeated, in query order", "a repeat that differs by case", "a path"],
    )
    def test_a_scout_search_denied_for_its_words_names_each_rejected_word_once_in_query_order(
        self, world, scout, query, named
    ):
        done = world.call(search(world, query))

        denied(done, "WebSearch", "web-query", role="prior-art-scout")
        assert refused_words(done) == named

    @pytest.mark.parametrize(
        ("query", "named"),
        [
            ("Hooks resumable GUARD", ["resumable"]),
            ("existing Pre-Tool log", ["log"]),
            ("scouts hook pre tool resumable", ["resumable"]),
        ],
        ids=["case and plural", "hyphen split", "title words either side"],
    )
    def test_a_scout_search_denial_names_no_accepted_word(self, world, scout, query, named):
        assert refused_words(world.call(search(world, query))) == named

    def test_a_search_refused_for_its_words_does_not_use_up_either_of_the_two_allowed_searches(
        self, world, scout
    ):
        denied(world.call(search(world, "existing resumable hook")), "WebSearch", "web-query", role="prior-art-scout")

        allowed(world.call(search(world, "existing hook")))
        allowed(world.call(search(world, "product guard")))
        denied(world.call(search(world, "existing guard")), "WebSearch", "web-query", role="prior-art-scout")

    @pytest.mark.parametrize(
        "query",
        ["site:example.com hook", "existing hook -resumable", "existing +resumable"],
        ids=["operator and words", "minus on a rejected word", "plus on a rejected word"],
    )
    def test_a_scout_search_denied_for_an_operator_names_no_words(self, world, scout, query):
        done = world.call(search(world, query))

        denied(done, "WebSearch", "web-query", role="prior-art-scout")
        assert refused_words(done) is None

    def test_a_scouts_third_search_denial_names_no_words(self, world, scout):
        allowed(world.call(search(world, "existing library")))
        allowed(world.call(search(world, "existing hook")))

        done = world.call(search(world, "existing guard"))

        denied(done, "WebSearch", "web-query", role="prior-art-scout")
        assert refused_words(done) is None

    def test_a_word_denial_is_logged_in_the_denials_line_shape_without_the_query_words(self, world, scout):
        denied(world.call(search(world, "existing resumable hook")), "WebSearch", "web-query", role="prior-art-scout")

        (line,) = (world.root / worker_guard.DENIALS_FILE).read_text().splitlines()
        assert DENIAL_LINE.match(line).groups() == ("prior-art-scout", "WebSearch", "web-query")
        assert worker_guard.DENIAL_RE.match(line)
        assert "resumable" not in line

    @pytest.mark.parametrize(
        "query",
        [
            "site:example.com hook",
            "-hook existing",
            "existing +hook",
            "existing hook -library",
            "existing:hook",
            "hook: library",
            "existing\uff1ahook",
        ],
        ids=[
            "site operator",
            "leading minus",
            "plus on a word",
            "minus on a later word",
            "colon between allowed words",
            "colon after an allowed word",
            "full-width colon that normalises to a colon",
        ],
    )
    def test_a_scout_search_carrying_an_operator_is_denied(self, world, scout, query):
        denied(world.call(search(world, query)), "WebSearch", "web-query", role="prior-art-scout")

    def test_a_scout_search_that_is_empty_or_has_no_query_is_denied(self, world, scout):
        denied(world.call(search(world, "  ")), "WebSearch", "web-query", role="prior-art-scout")
        payload = world.payload("WebSearch", {}, agent=SCOUT)
        denied(world.call(payload), "WebSearch", "web-query", role="prior-art-scout")

    def test_a_scout_search_with_no_words_in_it_is_denied(self, world, scout):
        denied(world.call(search(world, '"" ...')), "WebSearch", "web-query", role="prior-art-scout")

    def test_a_scouts_third_search_in_one_attempt_is_denied(self, world, scout):
        allowed(world.call(search(world, "existing library")))
        allowed(world.call(search(world, "existing hook")))

        denied(world.call(search(world, "existing guard")), "WebSearch", "web-query", role="prior-art-scout")

    def test_a_retry_attempt_starts_its_own_count_of_two(self, world, scout):
        allowed(world.call(search(world, "existing library")))
        allowed(world.call(search(world, "existing hook")))
        world.retry()

        allowed(world.call(search(world, "existing guard")))

    def test_concurrent_searches_after_one_allowed_leave_exactly_one_more_allowed(self, world, scout):
        from concurrent.futures import ThreadPoolExecutor

        allowed(world.call(search(world, "existing library")))
        with ThreadPoolExecutor(max_workers=6) as pool:
            done = list(pool.map(lambda _: world.call(search(world, "existing hook")), range(6)))

        assert [d.returncode for d in done].count(0) == 1, [d.stderr for d in done]
        assert [d.returncode for d in done].count(2) == 5

    def test_the_count_file_lives_in_the_run_directory_outside_every_attempt_folder(self, world, scout):
        allowed(world.call(search(world, "existing library")))

        assert (world.root / COUNT_FILE).read_text().count("\n") == 1
        assert not list(scout.rglob(COUNT_FILE))

    def test_the_search_count_helper_returns_the_searches_allowed_for_one_attempt_key_and_zero_for_another(
        self, world, scout
    ):
        key = scout.relative_to(world.root).as_posix()
        allowed(world.call(search(world, "existing library")))
        allowed(world.call(search(world, "existing hook")))

        assert worker_guard.search_count(world.root, key) == 2
        assert worker_guard.search_count(world.root, key.replace("attempt-1", "attempt-2")) == 0

    def test_the_search_count_helper_returns_zero_when_no_count_file_exists(self, world, scout):
        assert not (world.root / COUNT_FILE).exists()

        assert worker_guard.search_count(world.root, "steps/0001-prior-art/worker/attempt-1") == 0

    def test_the_search_count_helper_does_not_follow_a_symlinked_count_file(self, world, scout, tmp_path):
        key = "steps/0001-prior-art/worker/attempt-1"
        real = tmp_path / "elsewhere.log"
        real.write_text(f"{key} aa\n{key} bb\n")
        (world.root / COUNT_FILE).symlink_to(real)

        assert worker_guard.search_count(world.root, key) == 0

    def test_the_search_count_helper_returns_zero_for_a_fifo_at_the_count_file_path_without_blocking(
        self, world, scout
    ):
        os.mkfifo(world.root / COUNT_FILE)
        found = []
        reader = threading.Thread(
            target=lambda: found.append(worker_guard.search_count(world.root, "steps/0001-prior-art/worker/attempt-1")),
            daemon=True)
        reader.start()
        reader.join(5)
        if reader.is_alive():
            with open(world.root / COUNT_FILE, "wb"):
                pass
            reader.join(5)
            pytest.fail("search_count blocked on a FIFO at the count-file path")

        assert found == [0]

    def test_a_search_with_no_run_open_is_denied(self, world):
        denied(world.call(search(world, "existing library")), "WebSearch", "no-open-run", role="prior-art-scout")

    def test_many_callers_racing_for_the_count_file_leave_exactly_two_allowed(self, world, scout, monkeypatch):
        import threading
        import time
        from concurrent.futures import ThreadPoolExecutor

        class SlowRead:
            """The counter file, whose read takes long enough for every racer to be past its own read."""

            def __init__(self, f):
                self._f = f

            def read(self, *args):
                got = self._f.read(*args)
                time.sleep(0.3)
                return got

            def __getattr__(self, name):
                return getattr(self._f, name)

            def __enter__(self):
                self._f.__enter__()
                return self

            def __exit__(self, *exc):
                return self._f.__exit__(*exc)

        real = os.fdopen
        monkeypatch.setattr(worker_guard.os, "fdopen", lambda *a, **k: SlowRead(real(*a, **k)))
        key = "0001-prior-art/worker/attempt-1"
        gate = threading.Barrier(8)

        def race(_):
            gate.wait()
            return worker_guard._count_search(world.root, key)

        with ThreadPoolExecutor(max_workers=8) as pool:
            got = list(pool.map(race, range(8)))

        assert got.count(True) == worker_guard.WEB_SEARCHES_PER_ATTEMPT == 2

    def test_a_search_denied_for_its_words_is_not_counted(self, world, scout):
        denied(world.call(search(world, "site:x.com")), "WebSearch", "web-query", role="prior-art-scout")

        assert not (world.root / COUNT_FILE).exists()

    @pytest.mark.parametrize("agent", [SCOUT, "craft:slice-proposer"])
    def test_a_webfetch_by_a_run_worker_is_denied(self, world, scout, agent):
        done = world.call(world.payload("WebFetch", {"url": "https://example.com", "prompt": "x"}, agent=agent))

        denied(done, "WebFetch", "web-fetch", role=agent.split(":")[1])

    def test_a_websearch_by_a_run_worker_whose_step_does_not_declare_it_is_denied(self, world, attempt):
        done = world.call(search(world, "existing library", agent="craft:slice-proposer"))

        denied(done, "WebSearch", "web-query")

    def test_a_websearch_by_the_scout_outside_its_own_step_is_denied(self, world, attempt):
        done = world.call(search(world, "existing library"))

        denied(done, "WebSearch", "no-current-worker", role="prior-art-scout")

    def test_the_operators_own_session_and_a_non_craft_agent_may_web_search_and_fetch(self, world, scout):
        operator = json.loads(OPERATOR.read_text())
        operator.update(tool_name="WebFetch", tool_input={"url": "https://example.com", "prompt": "x"})
        allowed(world.call(operator))
        operator.update(tool_name="WebSearch", tool_input={"query": "anything: at all"})
        allowed(world.call(operator))
        for tool, tool_input in (("WebFetch", {"url": "https://example.com"}), ("WebSearch", {"query": "-a b:c"})):
            allowed(world.call(world.payload(tool, tool_input, agent="otherplugin:researcher")))
        allowed(world.call(world.payload("WebFetch", {"url": "https://example.com"}, agent="craft:executor")))

    @pytest.mark.parametrize(
        "payload,rule",
        [
            (lambda w: w.payload("WebFetch", {"url": "https://example.com"}, agent=SCOUT), "web-fetch"),
            (lambda w: search(w, "existing kubernetes"), "web-query"),
        ],
        ids=["web-fetch", "web-query"],
    )
    def test_with_the_off_switch_set_a_web_denial_is_allowed_and_its_line_is_still_written(
        self, world, scout, payload, rule
    ):
        done = world.call(payload(world), {worker_guard.LOG_ONLY_ENV: "1"})

        assert done.returncode == 0, done.stderr
        (line,) = world.denials()
        assert DENIAL_LINE.match(line).group(3) == rule
        assert line.endswith(" log-only")

    def test_a_web_denial_reaches_the_engine_as_the_latest_denial_with_no_path(self, world, scout):
        world.call(search(world, "existing kubernetes"))
        world.call(world.payload("WebFetch", {"url": "https://example.com/a/b"}, agent=SCOUT))

        got = worker_guard.latest_denial(world.root, "prior-art-scout")

        assert got == "role=prior-art-scout tool=WebFetch rule=web-fetch"
        assert "/" not in got

    def test_the_hook_matcher_names_every_tool_the_guard_judges_and_not_bash(  # inert-gate: allow seam smoke
        self,
    ):
        hooks = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())["hooks"]["PreToolUse"]
        matchers = [h["matcher"] for h in hooks]
        judged = [*worker_guard.READ_TOOLS, *worker_guard.WRITE_TOOLS, worker_guard.WEB_FETCH, worker_guard.WEB_SEARCH]

        for tool in judged:
            assert any(re.fullmatch(m, tool) for m in matchers), tool
        assert not any(re.fullmatch(m, "Bash") for m in matchers)

    def test_a_search_is_judged_well_inside_the_hooks_time_limit_against_a_large_input_file(self, world, scout):
        import time

        big = {"title": " ".join(f"w{i}" for i in range(20000)), "value_claim": "hook " * 20000}
        (world.root / "prior-art-inputs.json").write_text(json.dumps(big))
        started = time.monotonic()
        done = world.call(search(world, "existing w19999 hook"))
        elapsed = time.monotonic() - started

        allowed(done)
        assert elapsed < 10, elapsed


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

        assert worker_guard.latest_denial(world.root, "slice-proposer") == (
            "role=slice-proposer tool=Write rule=write-outside-attempt"
        )

    def test_a_run_with_no_denials_has_no_latest_denial(self, world, attempt):
        assert worker_guard.latest_denial(world.root, "slice-proposer") is None

    def test_a_log_only_denial_is_written_marked_and_is_not_a_latest_denial(self, world, attempt):
        world.call(read(world, world.vault / RECORD), {worker_guard.LOG_ONLY_ENV: "1"})

        (line,) = world.denials()
        assert line.endswith("rule=vault-read log-only")
        assert worker_guard.latest_denial(world.root, "slice-proposer") is None

    def test_a_blocking_denial_is_written_unmarked(self, world, attempt):
        world.call(read(world, world.vault / RECORD))

        (line,) = world.denials()
        assert line.endswith("rule=vault-read")

    def test_the_latest_denial_of_a_role_skips_the_later_lines_of_other_roles_and_log_only_lines(self, world, attempt):
        world.call(read(world, world.vault / RECORD))
        world.call(world.payload("Write", {"file_path": str(attempt / "r.json")}, agent="craft:slice-entry-checker"))
        world.call(world.payload("Write", {"file_path": str(world.repo / "x")}), {worker_guard.LOG_ONLY_ENV: "1"})

        denial = worker_guard.latest_denial(world.root, "slice-proposer")
        assert denial == "role=slice-proposer tool=Read rule=vault-read"
        assert worker_guard.latest_denial(world.root, "slice-entry-checker") == (
            "role=slice-entry-checker tool=Write rule=no-current-worker"
        )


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


def test_the_composed_craft_plugin_runs_the_worker_guard_through_its_hook(  # inert-gate: allow seam smoke
    world, tmp_path
):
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
        done = hook(world.payload("Read", {"file_path": str(world.repo / "f.txt")}, agent="craft:executor"))
        assert done.returncode == 0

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

    def test_with_the_rules_file_missing_the_oneoff_worker_is_denied(self, world, hook, tmp_path):
        (tmp_path / "composed" / "craft" / "scripts" / "worker_guard.py").unlink()

        done = hook(world.payload("Write", {"file_path": str(world.repo / "f.txt")}, agent=ONEOFF))

        assert done.returncode == 2
        assert "rule=guard-unavailable" in done.stderr

    @pytest.mark.parametrize("rules_present", [True, False])
    def test_a_group_step_file_makes_each_branch_agent_a_denied_run_worker_and_no_other_agent(
        self, world, hook, tmp_path, rules_present
    ):
        plugin = tmp_path / "composed" / "craft"
        (plugin / "skills" / "council").mkdir()
        branches = [
            {"name": n, "agent": f"reviewer-{n}", "procedure": ["agents/executor.md"]} for n in ("north", "south")
        ]
        group = {"steps": [{"name": "council", "kind": "worker", "branches": branches}]}
        (plugin / "skills" / "council" / "steps.json").write_text(json.dumps(group))
        if not rules_present:
            (plugin / "scripts" / "worker_guard.py").unlink()
        where = {"file_path": str(world.repo / "f.txt")}

        north = hook(world.payload("Read", where, agent="craft:reviewer-north"))
        south = hook(world.payload("Read", where, agent="craft:reviewer-south"))
        executor = hook(world.payload("Read", where, agent="craft:executor"))

        assert north.returncode == 2 and "rule=guard-unavailable" in north.stderr
        assert south.returncode == 2 and "rule=guard-unavailable" in south.stderr
        assert executor.returncode == 0, executor.stderr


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
            "if os.environ.get('ENTRY_BAD_BYTES'):\n"
            "    sys.stderr.buffer.write(b'\\xff\\xfe')\n"
            "sys.exit(int(os.environ['ENTRY_EXIT']))\n"
        )
        state = tmp_path / "state"
        state.mkdir()
        (state / "provenance.json").write_text(json.dumps({"checkout": str(world.home / "checkout")}))
        env = {k: v for k, v in world.env.items() if k != "TRAILHEAD_GUARD_RULES"}
        command = _hook_command(plugin)

        def run(code, agent="craft:slice-proposer", extra=None):
            payload = world.payload("Read", {"file_path": "x"}, agent=agent)
            return _run_hook(command, payload, {**env, "ENTRY_EXIT": str(code), **(extra or {})}, plugin)

        return plugin, run

    def test_the_entry_is_handed_the_composed_plugins_own_rules(self, stand_in):
        plugin, run = stand_in

        done = run(0)

        assert done.returncode == 0
        assert f"rules={plugin / 'scripts' / 'worker_guard.py'}" in done.stderr

    def test_the_entry_is_handed_the_composed_plugins_rules_whatever_a_stale_variable_names(self, stand_in, tmp_path):
        plugin, run = stand_in

        done = run(0, extra={"TRAILHEAD_GUARD_RULES": str(tmp_path / "gone" / "worker_guard.py")})

        assert f"rules={plugin / 'scripts' / 'worker_guard.py'}" in done.stderr

    @pytest.mark.parametrize("code,blocks", [(0, False), (2, True), (1, True), (137, True)])
    def test_only_an_entry_that_allows_lets_the_call_through(self, stand_in, code, blocks):
        _, run = stand_in

        assert (run(code).returncode == 2) is blocks

    @pytest.mark.parametrize("agent", ["otherplugin:helper", "probe:prober"])
    @pytest.mark.parametrize("code", [1, 2, 137])
    def test_another_plugins_agent_is_allowed_whatever_the_entry_does(self, stand_in, agent, code):
        _, run = stand_in

        assert run(code, agent=agent).returncode == 0

    def test_an_entry_whose_stderr_cannot_be_decoded_is_a_block_naming_the_rule(self, stand_in):
        _, run = stand_in

        done = run(0, extra={"ENTRY_BAD_BYTES": "1"})

        assert done.returncode == 2
        assert "rule=guard-unavailable" in done.stderr
        assert "Traceback" not in done.stderr

    def test_a_crashed_entry_is_a_block_whose_line_names_the_off_switch(self, stand_in):
        _, run = stand_in

        done = run(137)

        assert done.returncode == 2
        assert "rule=guard-unavailable" in done.stderr
        assert worker_guard.LOG_ONLY_ENV in done.stderr

    def test_with_the_off_switch_set_a_crashed_entry_is_allowed_and_its_line_is_still_printed(self, stand_in):
        _, run = stand_in

        done = run(137, extra={worker_guard.LOG_ONLY_ENV: "1"})

        assert done.returncode == 0
        assert "rule=guard-unavailable" in done.stderr

    def test_with_the_off_switch_set_an_entry_whose_stderr_cannot_be_decoded_is_allowed(self, stand_in):
        _, run = stand_in

        done = run(0, extra={"ENTRY_BAD_BYTES": "1", worker_guard.LOG_ONLY_ENV: "1"})

        assert done.returncode == 0
        assert "rule=guard-unavailable" in done.stderr

    def test_an_entrys_own_deny_is_not_turned_into_an_allow_by_the_off_switch(self, stand_in):
        _, run = stand_in

        assert run(2, extra={worker_guard.LOG_ONLY_ENV: "1"}).returncode == 2


class TestHookWithBrokenGuard:
    @pytest.fixture
    def hook(self, world, tmp_path):
        plugin = tmp_path / "composed" / "craft"
        _compose_craft(plugin)
        env = {k: v for k, v in world.env.items() if k != "TRAILHEAD_GUARD_RULES"}
        env["TRAILHEAD_STATE_DIR"] = str(tmp_path / "no-state")
        command = _hook_command(plugin)
        return plugin, lambda payload, extra=None: _run_hook(command, payload, {**env, **(extra or {})}, plugin)

    @pytest.mark.parametrize("broken", ["worker_guard.py", "events.py"])
    def test_a_run_workers_call_is_blocked_when_the_rules_module_cannot_be_imported(self, world, hook, broken):
        plugin, run = hook
        (plugin / "scripts" / broken).write_text("raise RuntimeError('broken')\n")

        done = run(world.payload("Read", {"file_path": str(world.repo / "f.txt")}))

        assert done.returncode == 2
        assert "rule=guard-unavailable" in done.stderr
        assert "Traceback" not in done.stderr

    def test_another_plugins_agent_is_allowed_when_the_rules_module_cannot_be_imported(self, world, hook):
        plugin, run = hook
        (plugin / "scripts" / "events.py").write_text("raise RuntimeError('broken')\n")

        done = run(world.payload("Read", {"file_path": "x"}, agent="otherplugin:helper"))

        assert done.returncode == 0

    def test_the_block_names_the_off_switch_and_the_switch_allows_the_call_with_the_line_still_printed(
        self, world, hook
    ):
        _, run = hook
        payload = world.payload("Read", {"file_path": str(world.repo / "f.txt")})

        blocked = run(payload)
        switched = run(payload, {worker_guard.LOG_ONLY_ENV: "1"})

        assert blocked.returncode == 2 and worker_guard.LOG_ONLY_ENV in blocked.stderr
        assert switched.returncode == 0 and "rule=guard-unavailable" in switched.stderr

    @pytest.mark.parametrize("rules_present", [True, False])
    def test_every_craft_agent_is_blocked_when_a_step_file_cannot_be_read(self, world, hook, rules_present):
        plugin, run = hook
        (plugin / "skills" / "slice" / "steps.json").write_text("not json")
        if not rules_present:
            (plugin / "scripts" / "worker_guard.py").unlink()
        where = {"file_path": str(world.repo / "f.txt")}

        executor = run(world.payload("Read", where, agent="craft:executor"))
        other = run(world.payload("Read", where, agent="otherplugin:helper"))

        assert executor.returncode == 2 and "rule=guard-unavailable" in executor.stderr
        assert other.returncode == 0


class TestHookStampOutsideHome:
    def test_a_run_workers_call_is_blocked_and_the_entry_is_not_run(self, world, tmp_path):
        plugin = tmp_path / "composed" / "craft"
        _compose_craft(plugin)
        checkout = tmp_path / "outside" / "checkout"
        entry = checkout / "trailhead" / "harness" / "claude_code_pre_tool_use.py"
        entry.parent.mkdir(parents=True)
        entry.write_text("import sys\nsys.stdin.read()\nsys.exit(0)\n")
        state = tmp_path / "state"
        state.mkdir()
        (state / "provenance.json").write_text(json.dumps({"checkout": str(checkout)}))
        env = {k: v for k, v in world.env.items() if k != "TRAILHEAD_GUARD_RULES"}

        done = _run_hook(_hook_command(plugin), world.payload("Read", {"file_path": "x"}), env, plugin)

        assert done.returncode == 2
        assert "rule=guard-unavailable" in done.stderr


def _load_hook():
    spec = importlib.util.spec_from_file_location("craft_pre_tool_use_hook", PLUGIN / "hooks" / "pre_tool_use.py")
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    return hook


class TestHookEntryFailures:
    @pytest.fixture
    def stamped(self, world, tmp_path, monkeypatch):
        """In-process hook over a stamped checkout whose entry is `entry_source`.

        Returns main()'s exit code and stderr."""
        plugin = tmp_path / "composed" / "craft"
        _compose_craft(plugin)
        entry = world.home / "checkout" / "trailhead" / "harness" / "claude_code_pre_tool_use.py"
        entry.parent.mkdir(parents=True)
        state = tmp_path / "state"
        state.mkdir()
        (state / "provenance.json").write_text(json.dumps({"checkout": str(world.home / "checkout")}))
        for key, value in {**world.env, "CLAUDE_PLUGIN_ROOT": str(plugin)}.items():
            monkeypatch.setenv(key, value)
        monkeypatch.delenv("TRAILHEAD_GUARD_RULES")
        hook = _load_hook()
        monkeypatch.setattr(hook, "ENTRY_TIMEOUT_SECONDS", 1)

        def run(entry_source, capsys):
            entry.write_text(entry_source)
            monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(world.payload("Read", {"file_path": "x"}))))
            code = hook.main()
            return code, capsys.readouterr().err

        return run

    def test_an_entry_that_runs_past_the_timeout_is_a_block_naming_the_rule_and_the_off_switch(self, stamped, capsys):
        code, err = stamped("import time\ntime.sleep(60)\n", capsys)

        assert code == 2
        assert "TimeoutExpired" in err and "rule=guard-unavailable" in err and worker_guard.LOG_ONLY_ENV in err

    def test_with_the_off_switch_set_an_entry_that_runs_past_the_timeout_is_allowed_and_the_line_printed(
        self, stamped, capsys, monkeypatch
    ):
        monkeypatch.setenv(worker_guard.LOG_ONLY_ENV, "1")

        code, err = stamped("import time\ntime.sleep(60)\n", capsys)

        assert code == 0
        assert "rule=guard-unavailable" in err

    def test_an_entry_that_cannot_be_started_is_a_block(self, stamped, capsys, monkeypatch):
        # Linux refuses one string over 128 KiB, macOS an environment over 1 MiB in all; 2 MB breaks both.
        monkeypatch.setenv("TOO_BIG_FOR_THE_ENVIRONMENT", "x" * 2_000_000)

        code, err = stamped("import sys\nsys.exit(0)\n", capsys)

        assert code == 2
        assert "OSError" in err and "rule=guard-unavailable" in err


def test_a_stale_guard_rules_variable_does_not_let_a_run_worker_read_a_vault_record(world, tmp_path):
    plugin = tmp_path / "composed" / "craft"
    _compose_craft(plugin)
    state = tmp_path / "state"
    state.mkdir()
    (state / "provenance.json").write_text(json.dumps({"checkout": str(REPO_ROOT)}))
    env = {
        **world.env,
        "HOME": str(REPO_ROOT.parent),
        "TRAILHEAD_GUARD_RULES": str(tmp_path / "gone" / "worker_guard.py"),
    }
    worker = world.payload("Read", {"file_path": str(world.vault / RECORD)})

    done = _run_hook(_hook_command(plugin), worker, env, plugin)

    assert done.returncode == 2, done.stderr
    assert "role=slice-proposer tool=Read rule=vault-read" in done.stderr


class TestStoredFailureDenial:
    LINE = b"role=planner tool=Read rule=vault-read"

    def folder(self, tmp_path):
        folder = tmp_path / worker_guard.FAILURE_DENIALS_FOLDER
        folder.mkdir()
        return folder

    def test_a_stored_denial_reads_back_as_its_role_tool_and_rule(self, tmp_path):
        (self.folder(tmp_path) / "0003-denial-1.txt").write_bytes(self.LINE)

        assert worker_guard.stored_failure_denial(tmp_path, 3) == ("planner", "Read", "vault-read")

    def test_a_denial_folder_that_is_a_symlink_reads_as_no_denial(self, tmp_path):
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "0003-denial-1.txt").write_bytes(self.LINE)
        run = tmp_path / "run"
        run.mkdir()
        (run / worker_guard.FAILURE_DENIALS_FOLDER).symlink_to(elsewhere)

        assert worker_guard.stored_failure_denial(run, 3) is None

    def test_a_denial_file_over_the_size_cap_reads_as_no_denial(self, tmp_path):
        (self.folder(tmp_path) / "0003-denial-1.txt").write_bytes(self.LINE + b" " * (1 << 20))

        assert worker_guard.stored_failure_denial(tmp_path, 3) is None


# -- the execute build roles and the shared roles ----------------------------

BUILD_ROLES = [
    ("execute-assumption-prover", "prove"),
    ("execute-executor", "build"),
    ("execute-simplifier", "simplify"),
]
SHARED_ROLES = [
    "executor",
    "assumption-prover",
    "test-runner",
    "simplifier",
    "test-value-reviewer",
    "code-reviewer",
    "security-auditor",
]


def plugin_with_execute_roles(tmp_path: Path) -> Path:
    """The shipped plugin's step files plus one that names the two execute build roles as worker steps."""
    plugin = tmp_path / "execute-plugin"
    for path in PLUGIN.glob("skills/*/steps.json"):
        (plugin / path.relative_to(PLUGIN)).parent.mkdir(parents=True, exist_ok=True)
        (plugin / path.relative_to(PLUGIN)).write_text(path.read_text())
    (plugin / "skills" / "execute-test").mkdir(parents=True)
    (plugin / "p.md").write_text("text\n")
    doc = {
        "steps": [
            {"name": step, "kind": "worker", "agent": role, "procedure": ["p.md"]} for role, step in BUILD_ROLES
        ]
    }
    (plugin / "skills" / "execute-test" / "steps.json").write_text(json.dumps(doc))
    return plugin


class TestExecuteBuildRoleWrites:
    @pytest.fixture
    def build(self, world, tmp_path):
        """A run whose run directory sits inside the working tree, and a started attempt per build role."""
        world.env["XDG_CACHE_HOME"] = str(world.repo / ".cache")
        world.open_run()
        env = {"CLAUDE_PLUGIN_ROOT": str(plugin_with_execute_roles(tmp_path))}
        return world, env

    def begin(self, world, step):
        out = world.run_dir(
            "begin", "--run", world.run, "--step", step, "--branches", "worker", "--outcomes", "DONE", "--success",
            "DONE",
        )
        return Path(out.split("dir: ")[1].split("\n")[0])

    def write(self, world, env, role, target, tool="Write", key="file_path"):
        return world.call(world.payload(tool, {key: str(target)}, agent=f"craft:{role}"), env)

    @pytest.mark.parametrize("spelling", ["absolute", "relative to the working tree"])
    @pytest.mark.parametrize("tool,key", WRITE_TOOLS)
    @pytest.mark.parametrize("role,step", BUILD_ROLES)
    def test_a_build_role_write_of_a_working_tree_file_is_allowed(self, build, role, step, tool, key, spelling):
        world, env = build
        self.begin(world, step)
        target = world.repo / "src" / "new.py"
        path = target if spelling == "absolute" else os.path.relpath(target, world.repo)

        allowed(self.write(world, env, role, path, tool, key))

    @pytest.mark.parametrize(
        "where",
        [
            "vault record",
            "own run directory",
            "another run's folder",
            "outside the working tree",
            "git hooks",
            "through a working tree symlink to a vault",
            "a vault inside the working tree",
        ],
    )
    @pytest.mark.parametrize("role,step", BUILD_ROLES)
    def test_a_build_role_write_outside_the_working_tree_or_into_a_run_or_vault_or_git_is_denied(
        self, build, role, step, where
    ):
        world, env = build
        self.begin(world, step)
        other_run = world.root.parent / "20260101T000000Z-aaaaaa" / "steps" / "0001-build" / "worker" / "attempt-1"
        other_run.mkdir(parents=True)
        (world.repo / "vault-link").symlink_to(world.vault)
        in_tree_vault = world.repo / "in-tree-vault"
        in_tree_vault.mkdir()
        world.env["LORE_VAULT_GUARD_ROOT"] += "\n" + str(in_tree_vault)
        target = {
            "vault record": world.vault / "spec" / "new.md",
            "own run directory": world.root / "report.json",
            "another run's folder": other_run / "report.json",
            "outside the working tree": world.tmp / "elsewhere.txt",
            "git hooks": world.repo / ".git" / "hooks" / "pre-commit",
            "through a working tree symlink to a vault": world.repo / "vault-link" / "spec" / "new.md",
            "a vault inside the working tree": in_tree_vault / "spec" / "new.md",
        }[where]

        denied(self.write(world, env, role, target), "Write", "write-outside-attempt", role=role)

    @pytest.mark.parametrize("manifest", ['{"name": "app"}', '{"group": "g", "members": []}', "not json"])
    def test_a_build_role_in_an_ordinary_repository_that_holds_an_unrelated_manifest_may_still_write_its_tree(
        self, build, manifest
    ):
        world, env = build
        self.begin(world, "build")
        (world.repo / "manifest.json").write_text(manifest)

        allowed(self.write(world, env, "execute-executor", world.repo / "src" / "new.py"))

    @pytest.fixture
    def workspace(self, world, tmp_path):
        """A run opened from a camp workspace root (not a git checkout) of two members, `member` claimed."""
        root = world.tmp / "ws"
        member, second = make_repo(root / "member"), make_repo(root / "second")
        manifest = {"group": "grp", "slug": "engine",
                    "members": [{"worktree_path": str(member)}, {"worktree_path": str(second)}]}
        (root / "manifest.json").write_text(json.dumps(manifest))
        world.repo = member
        world.open_run()
        world.repo = root
        claim = {"step": "claim", "outcome": "claimed", "fields": {"target": [str(member)]}}
        (world.root / "claim-result.json").write_text(json.dumps(claim))
        env = {"CLAUDE_PLUGIN_ROOT": str(plugin_with_execute_roles(tmp_path))}
        return world, env, root, member, second

    def call_at(self, world, env, role, target, cwd):
        payload = world.payload("Write", {"file_path": str(target)}, agent=f"craft:{role}", cwd=cwd)
        return world.call(payload, env)

    @pytest.mark.parametrize("role,step", BUILD_ROLES)
    def test_a_build_role_started_at_a_workspace_root_may_write_into_the_claimed_member(
        self, workspace, role, step
    ):
        world, env, root, member, _ = workspace
        self.begin(world, step)

        allowed(self.call_at(world, env, role, member / "src" / "new.py", root))

    @pytest.mark.parametrize("where", ["a second member", "the workspace root itself", "the claimed member's .git"])
    @pytest.mark.parametrize("role,step", BUILD_ROLES)
    def test_a_build_role_started_at_a_workspace_root_may_not_write_beyond_the_claimed_member(
        self, workspace, role, step, where
    ):
        world, env, root, member, second = workspace
        self.begin(world, step)
        target = {
            "a second member": second / "src" / "new.py",
            "the workspace root itself": root / "stray.txt",
            "the claimed member's .git": member / ".git" / "hooks" / "pre-commit",
        }[where]

        denied(self.call_at(world, env, role, target, root), "Write", "write-outside-attempt", role=role)

    @pytest.mark.parametrize("claimed", ["a repository under the root the manifest does not list",
                                         "a listed repository that is not directly inside the root"])
    def test_a_build_role_at_a_workspace_root_may_not_write_into_a_claim_that_is_not_a_listed_member(
        self, workspace, claimed
    ):
        world, env, root, _, _ = workspace
        self.begin(world, "build")
        stray = make_repo(root / "unlisted" if claimed.startswith("a repository under") else world.tmp / "elsewhere")
        if not claimed.startswith("a repository under"):
            manifest = json.loads((root / "manifest.json").read_text())
            manifest["members"].append({"worktree_path": str(stray)})
            (root / "manifest.json").write_text(json.dumps(manifest))
        claim = {"step": "claim", "outcome": "claimed", "fields": {"target": [str(stray)]}}
        (world.root / "claim-result.json").write_text(json.dumps(claim))

        denied(
            self.call_at(world, env, "execute-executor", stray / "src" / "new.py", root),
            "Write",
            "write-outside-attempt",
            role="execute-executor",
        )

    def test_a_build_role_at_a_workspace_root_with_no_claim_written_is_denied_every_member(self, workspace):
        world, env, root, member, _ = workspace
        self.begin(world, "build")
        (world.root / "claim-result.json").unlink()

        denied(
            self.call_at(world, env, "execute-executor", member / "src" / "new.py", root),
            "Write",
            "write-outside-attempt",
            role="execute-executor",
        )

    @pytest.mark.parametrize("claim", ["none written", "names an unlisted repository"])
    @pytest.mark.parametrize("where", ["the workspace root", "a member", "a nested path"])
    def test_a_build_role_at_a_workspace_root_with_no_valid_claim_is_denied_even_under_an_ancestor_repository(
        self, workspace, claim, where
    ):
        world, env, root, member, _ = workspace
        self.begin(world, "build")
        (world.tmp / ".git").mkdir()
        if claim == "none written":
            (world.root / "claim-result.json").unlink()
        else:
            stray = make_repo(world.tmp / "elsewhere")
            (world.root / "claim-result.json").write_text(
                json.dumps({"step": "claim", "outcome": "claimed", "fields": {"target": [str(stray)]}})
            )
        target = {
            "the workspace root": root / "stray.txt",
            "a member": member / "src" / "new.py",
            "a nested path": root / "deep" / "er" / "new.py",
        }[where]

        denied(self.call_at(world, env, "execute-executor", target, root), "Write", "write-outside-attempt",
               role="execute-executor")

    @pytest.mark.parametrize("role,step", BUILD_ROLES)
    def test_a_build_role_write_into_its_own_attempt_folder_stays_allowed(self, build, role, step):
        world, env = build
        attempt = self.begin(world, step)

        allowed(self.write(world, env, role, attempt / "report.json"))

    def test_a_build_role_write_while_another_roles_step_is_current_is_denied_as_no_current_worker(self, build):
        world, env = build
        self.begin(world, "prove")

        denied(
            self.write(world, env, "execute-executor", world.repo / "src" / "new.py"),
            "Write",
            "no-current-worker",
            role="execute-executor",
        )


class TestExecuteTestValueReviewerWrites:
    ROLE = "execute-test-value-reviewer"

    @pytest.fixture
    def review(self, world, tmp_path):
        """A run whose test-value-review step has its worker attempt open; the world, the plugin env, the folder."""
        world.env["XDG_CACHE_HOME"] = str(world.repo / ".cache")
        world.open_run()
        env = {"CLAUDE_PLUGIN_ROOT": str(plugin_with_execute_roles(tmp_path))}
        out = world.run_dir(
            "begin", "--run", world.run, "--step", "test-value-review", "--branches", "worker", "--outcomes",
            "REVIEWED", "--success", "REVIEWED",
        )
        return world, env, Path(out.split("dir: ")[1].split("\n")[0])

    def write(self, world, env, target):
        return world.call(world.payload("Write", {"file_path": str(target)}, agent=f"craft:{self.ROLE}"), env)

    @pytest.mark.parametrize("name", ["report.json", "full.md"])
    def test_the_reviewers_write_of_a_report_file_into_its_attempt_folder_is_allowed(self, review, name):
        world, env, attempt = review

        allowed(self.write(world, env, attempt / name))

    def test_the_reviewers_write_into_an_earlier_attempts_folder_is_denied_once_a_retry_has_begun(self, review):
        world, env, first = review
        second = world.retry()

        denied(self.write(world, env, first / "report.json"), "Write", "write-outside-attempt", role=self.ROLE)
        allowed(self.write(world, env, second / "report.json"))

    @pytest.mark.parametrize("where", ["working tree", "run directory", "vault record", "another run's folder"])
    def test_the_reviewers_write_outside_its_attempt_folder_is_denied(self, review, where):
        world, env, attempt = review
        other_run = world.root.parent / "20260101T000000Z-aaaaaa" / "steps" / "0001-test-value-review" / "worker"
        other_run.mkdir(parents=True)
        target = {
            "working tree": world.repo / "tests" / "test_x.py",
            "run directory": world.root / "report.json",
            "vault record": world.vault / "spec" / "new.md",
            "another run's folder": other_run / "report.json",
        }[where]

        denied(self.write(world, env, target), "Write", "write-outside-attempt", role=self.ROLE)


class TestSharedRolesStayUnjudged:
    CALLS = {
        "a working tree write": lambda w: ("Write", {"file_path": str(w.repo / "src" / "new.py")}),
        "a read outside the run": lambda w: ("Read", {"file_path": str(w.home / "notes.txt")}),
    }

    @pytest.mark.parametrize("call", list(CALLS))
    @pytest.mark.parametrize("role", SHARED_ROLES)
    def test_a_shared_role_is_allowed_the_call_while_a_run_is_open(self, world, attempt, role, call):
        tool, tool_input = self.CALLS[call](world)

        allowed(world.call(world.payload(tool, tool_input, agent=f"craft:{role}")))

    @pytest.mark.parametrize("role,step", BUILD_ROLES)
    def test_an_execute_role_is_judged_on_a_read_outside_the_run(self, world, tmp_path, role, step):
        world.open_run()
        env = {"CLAUDE_PLUGIN_ROOT": str(plugin_with_execute_roles(tmp_path))}
        world.run_dir(
            "begin", "--run", world.run, "--step", step, "--branches", "worker", "--outcomes", "DONE", "--success",
            "DONE",
        )
        tool, tool_input = self.CALLS["a read outside the run"](world)

        done = world.call(world.payload(tool, tool_input, agent=f"craft:{role}"), env)

        denied(done, "Read", "read-outside-scope", role=role)

    @pytest.mark.parametrize("role", SHARED_ROLES)
    def test_a_shared_role_named_in_a_step_file_is_judged(self, world, tmp_path, role):
        plugin = plugin_with_execute_roles(tmp_path)
        doc = {"steps": [{"name": "shared", "kind": "worker", "agent": role, "procedure": ["p.md"]}]}
        (plugin / "skills" / "execute-test" / "steps.json").write_text(json.dumps(doc))
        world.open_run()
        world.run_dir(
            "begin", "--run", world.run, "--step", "shared", "--branches", "worker", "--outcomes", "DONE",
            "--success", "DONE",
        )
        tool, tool_input = self.CALLS["a read outside the run"](world)

        done = world.call(world.payload(tool, tool_input, agent=f"craft:{role}"), {"CLAUDE_PLUGIN_ROOT": str(plugin)})

        denied(done, "Read", "read-outside-scope", role=role)


# -- the stop advisor ---------------------------------------------------------

ADVISOR_AGENT = "craft:stop-advisor"


@pytest.fixture
def advisor(world):
    """A run whose plan stop is entered with the stop advisor's attempt open; its attempt folder."""
    world.open_run()
    outcomes = ",".join(run_engine.ADVISOR_OUTCOMES)
    world.run_dir("begin", "--run", world.run, "--step", "stop", "--branches", "ask,advisor", "--outcomes", outcomes,
                  "--success", outcomes)
    return world.root / run_dir.STEPS_DIR / "0001-stop" / "advisor" / "attempt-1"


@pytest.mark.parametrize("where, rule", [("own attempt folder", None), ("working tree", "write-outside-attempt")])
def test_the_stop_advisor_writes_only_into_its_own_attempt_folder(world, advisor, where, rule):
    target = {"own attempt folder": advisor / "answer.json", "working tree": world.repo / "answer.json"}[where]

    done = world.call(world.payload("Write", {"file_path": str(target), "content": "{}"}, agent=ADVISOR_AGENT))

    if rule is None:
        allowed(done)
    else:
        denied(done, "Write", rule, role="stop-advisor")


def test_the_stop_advisor_may_read_the_procedure_its_stop_declares(world, advisor):
    procedure = PLUGIN / "skills" / "_shared" / "advisor.md"

    allowed(world.call(world.payload("Read", {"file_path": str(procedure)}, agent=ADVISOR_AGENT)))
