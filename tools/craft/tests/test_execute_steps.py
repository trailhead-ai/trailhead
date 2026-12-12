"""execute_steps.py entry: the first step of the attended execute ritual, run over a vault seeded through the
in-process LoreRunner and a run opened by run_dir.py.

The adapter prints `key: value` lines and ends its stdout with the `{"outcome": O}` JSON line the engine reads.
A refusal is an outcome (exit 0) with a `reason-code` field and writes nothing to the records; only a script that
could not run exits 2.
"""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest
from _lore_runner import LoreRunner
from test_plan_steps import workspace
from test_run_dir import env_for, git, make_repo
from test_spec_parts import seed_spec, spec_body
from test_run_engine import AGENTS, Stub, World as EngineWorld, hermetic  # noqa: F401  (fixture)
from trailhead.tests._git_support import hermetic_git_env  # noqa: F401  (fixture)

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import execute_steps  # noqa: E402
import followup_gather as gather  # noqa: E402
import run_dir  # noqa: E402

PLAN = "build-the-thing"
BODY = "**Value claim:** you can build the thing.\n"


@pytest.fixture
def lore(tmp_path):
    return LoreRunner(tmp_path / "lore")


class Counting:
    """A lore runner that counts the calls it forwards."""

    def __init__(self, inner):
        self.inner, self.calls = inner, []

    def __call__(self, argv, stdin=None):
        self.calls.append(list(argv))
        return self.inner(argv, stdin)


class World:
    def __init__(self, tmp_path, capsys, lore):
        self.capsys, self.lore = capsys, lore
        self.vault = tmp_path / "vault"
        self.vault.mkdir()
        self.repo = make_repo(tmp_path / "repo")
        self.env = env_for(tmp_path)
        self.run = ""

    def open(self, spec=PLAN):
        code = run_dir.main(["open", "--repo", str(self.repo), "--vault", str(self.vault), "--spec", spec,
                             "--ritual", "execute"], env=self.env)
        out = self.capsys.readouterr().out
        assert code == 0
        self.run = next(ln.split(": ", 1)[1] for ln in out.splitlines() if ln.startswith("run: "))

    def entry(self, spec=PLAN, runner=None):
        code = execute_steps.main(["--repo", str(self.repo), "--run", self.run, "--step", "entry", "--spec", spec,
                                   "--vault", str(self.vault)], runner=runner or self.lore, env=self.env)
        out = self.capsys.readouterr()
        return code, Entry(out.out), out.err

    def preflight(self, spec=PLAN, camp=None, extra=()):
        code = execute_steps.main(["--repo", str(self.repo), "--run", self.run, "--step", "preflight", "--spec", spec,
                                   "--vault", str(self.vault), *extra], runner=self.lore, env=self.env, camp=camp)
        out = self.capsys.readouterr()
        return code, Entry(out.out), out.err

    def claim(self, spec=PLAN, camp=None, runner=None, extra=()):
        code = execute_steps.main(["--repo", str(self.repo), "--run", self.run, "--step", "claim", "--spec", spec,
                                   "--vault", str(self.vault), *extra], runner=runner or self.lore, env=self.env,
                                  camp=camp)
        out = self.capsys.readouterr()
        return code, Entry(out.out), out.err

    def result(self, step="entry"):
        found = list(self.vault.parent.rglob(f"{step}-result.json"))
        assert len(found) == 1, found
        return json.loads(found[0].read_text())


class Entry:
    def __init__(self, out):
        self.lines = out.splitlines()
        self.fields: dict[str, list[str]] = {}
        for line in self.lines:
            key, sep, value = line.partition(": ")
            if sep and not line.startswith("{"):
                self.fields.setdefault(key, []).append(value)
        self.last = json.loads(self.lines[-1]) if self.lines else None


@pytest.fixture
def world(tmp_path, capsys, lore, hermetic):  # noqa: F811
    return World(tmp_path, capsys, lore)


def make(lore, name, status="open", labels=(), parent=None, depends_on=(), body="**Delivers:** x\n", spec=None):
    argv = ["record", "create", "--kind", "task", "--title", name, "--status", status]
    if spec:
        argv += ["--related", f"spec={spec}"]
    for label in labels:
        argv += ["--label", label]
    if parent:
        argv += ["--parent", parent]
    for dep in depends_on:
        argv += ["--depends-on", dep]
    done = lore(argv, body)
    assert done.returncode == 0, done.stderr


def plan(lore, status="ready", labels=("craft/slice-parent=",), kids=("open", "open"), body=BODY, name=PLAN, spec=None):
    make(lore, name, status, labels, body=body, spec=spec)
    for i, kid in enumerate(kids):
        make(lore, f"{name}-kid-{i + 1}", kid, parent=name)


def state(lore):
    out = {}
    for rid in ("task/" + PLAN, *(f"task/{PLAN}-kid-{i}" for i in (1, 2, 3))):
        done = lore(["record", "show", "--json", rid])
        if done.returncode == 0:
            out[rid] = json.loads(done.stdout)
    return out


def seed_awaiting(lore):
    plan(lore, labels=("craft/slice-parent=", "craft/plan-awaiting-approval="))


def seed_pending(lore):
    plan(lore, labels=("craft/slice-parent=", "craft/plan-council-pending="))


def seed_push_failed(lore):
    plan(lore, status="in-progress", labels=("craft/slice-parent=", f"craft/branch={PLAN}", "craft/push=failed"))


def seed_blocked(lore):
    plan(lore, status="blocked")


def seed_done(lore):
    plan(lore, status="done", kids=("done", "done"))


def seed_dropped(lore):
    plan(lore, status="dropped")


def seed_superseded(lore):
    plan(lore)
    make(lore, "the-successor", "open")
    done = lore(["record", "supersede", f"task/{PLAN}", "--by", "task/the-successor"])
    assert done.returncode == 0, done.stderr


def seed_sub_plan_root(lore):
    make(lore, "the-top", "in-progress", ("craft/slice-parent=",))
    make(lore, PLAN, "ready", ("craft/slice-parent=",), parent="the-top")
    make(lore, f"{PLAN}-kid-1", "open", parent=PLAN)


def seed_ambiguous_parent_edge(lore):
    make(lore, "the-top", "in-progress", ("craft/slice-parent=",))
    make(lore, PLAN, "ready", parent="the-top")


def seed_childless_slice(lore):
    plan(lore, kids=())


def seed_unclaimed_in_progress_without_children(lore):
    plan(lore, status="in-progress", labels=(), kids=())


def seed_standalone_with_unfinished_dependency(lore):
    make(lore, "the-dependency", "open")
    make(lore, PLAN, "ready", depends_on=("the-dependency",))


def seed_branch_label_for_another_task(lore):
    plan(lore, status="in-progress", labels=("craft/slice-parent=", "craft/branch=some-other-branch"))


REFUSALS = [
    (seed_awaiting, "plan-awaiting-approval"),
    (seed_pending, "plan-council-pending"),
    (seed_push_failed, "push-failed"),
    (seed_blocked, "blocked"),
    (seed_done, "already-built"),
    (seed_dropped, "closed"),
    (seed_superseded, "closed"),
    (seed_sub_plan_root, "sub-plan-root"),
    (seed_ambiguous_parent_edge, "ambiguous-parent-edge"),
    (seed_childless_slice, "slice-has-no-children"),
    (seed_unclaimed_in_progress_without_children, "slice-has-no-children"),
    (seed_standalone_with_unfinished_dependency, "dependency-unfinished"),
    (seed_branch_label_for_another_task, "branch-label-mismatch"),
]


@pytest.mark.parametrize("seed, code", REFUSALS, ids=[c + "-" + s.__name__ for s, c in REFUSALS])
def test_each_refusal_the_attended_entry_has_returns_refused_with_its_reason_code_and_writes_nothing(
    seed, code, world, lore
):
    seed(lore)
    world.open()
    before = state(lore)

    rc, entry, err = world.entry()

    assert rc == 0, err
    assert (entry.last, entry.fields["reason-code"]) == ({"outcome": "refused"}, [code])
    assert entry.fields["remedy"]
    assert world.result()["outcome"] == "refused"
    assert state(lore) == before


def test_a_parent_whose_plan_is_approved_is_ready_and_nothing_is_written(world, lore):
    plan(lore)
    world.open()
    before = state(lore)

    rc, entry, err = world.entry()

    assert rc == 0, err
    assert entry.last == {"outcome": "ready"}
    assert (entry.fields["shape"], entry.fields["tasks"]) == (["plan"], ["2"])
    assert state(lore) == before


def test_a_plan_parent_in_progress_without_a_branch_label_is_ready_for_a_fresh_claim(world, lore):
    plan(lore, status="in-progress", labels=("craft/slice-parent=",))
    world.open()

    rc, entry, err = world.entry()

    assert (rc, entry.last) == (0, {"outcome": "ready"}), err


def test_a_parent_an_earlier_prose_execute_claimed_resumes_and_names_the_tasks_still_to_build(world, lore):
    plan(lore, status="in-progress", labels=("craft/slice-parent=", f"craft/branch={PLAN}"),
         kids=("done", "ready", "open"), body=BODY + "\n## End Phases\n\n- dispatches: 2\n")
    world.open()
    before = state(lore)

    rc, entry, err = world.entry()

    assert rc == 0, err
    assert entry.last == {"outcome": "resume"}
    assert (entry.fields["branch"], entry.fields["done"], entry.fields["remaining"], entry.fields["end-phases"]) == (
        [PLAN], ["1"], ["2"], ["present"])
    assert state(lore) == before


def test_a_resumed_parent_with_every_task_done_and_no_end_phases_note_reports_none_remaining(world, lore):
    plan(lore, status="in-progress", labels=("craft/slice-parent=", f"craft/branch={PLAN}"), kids=("done", "done"))
    world.open()

    rc, entry, err = world.entry()

    assert (entry.last, entry.fields["remaining"], entry.fields["end-phases"]) == (
        {"outcome": "resume"}, ["0"], ["absent"]), err


def test_a_standalone_task_that_can_run_is_the_standalone_outcome(world, lore):
    make(lore, PLAN, "ready")
    world.open()

    rc, entry, err = world.entry()

    assert (rc, entry.last, entry.fields["shape"]) == (0, {"outcome": "standalone"}, ["standalone"]), err


def test_a_name_that_fails_the_safe_shape_is_refused_before_any_lore_call(world, lore):
    plan(lore)
    world.open()
    counting = Counting(lore)

    rc, entry, err = world.entry(spec="../etc/passwd", runner=counting)

    assert rc == 0, err
    assert (entry.last, entry.fields["reason-code"]) == ({"outcome": "refused"}, ["invalid-argument"])
    assert counting.calls == []


def test_a_run_opened_for_another_parent_is_refused_before_any_lore_call(world, lore, capsys):
    plan(lore)
    world.open()
    counting = Counting(lore)

    rc, entry, err = world.entry(spec="some-other-parent", runner=counting)

    assert rc == 2
    assert "reason-code: spec-mismatch" in err
    assert counting.calls == []


def test_a_record_that_does_not_resolve_is_refused_with_its_own_reason_code(world, lore):
    world.open()

    rc, entry, err = world.entry()

    assert (rc, entry.last, entry.fields["reason-code"]) == (0, {"outcome": "refused"}, ["record-unresolved"]), err


# -- preflight: drift per member repository and the design doc ----------------------------------------------------


def with_origin(tmp_path, repo, name="origin"):
    """Give `repo` a bare origin holding its commits as main, with its branch tracking a branch of its own."""
    bare = tmp_path / f"{name}-{repo.name}.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(bare))
    git(repo, "remote", "add", "origin", str(bare))
    git(repo, "push", "-q", "origin", "work:main")
    git(repo, "push", "-q", "-u", "origin", "work")
    git(repo, "fetch", "-q", "origin")
    return bare


def advance_origin(tmp_path, bare, commits=1):
    clone = tmp_path / f"clone-{bare.stem}"
    git(tmp_path, "clone", "-q", "-b", "main", str(bare), str(clone))
    for i in range(commits):
        (clone / f"new{i}.txt").write_text("y\n")
        git(clone, "add", ".")
        git(clone, "-c", "commit.gpgsign=false", "commit", "-qm", f"upstream {i}")
    git(clone, "push", "-q", "origin", "main")


def branch_state(repo):
    return git(repo, "rev-parse", "HEAD"), git(repo, "symbolic-ref", "--short", "HEAD")


class FakeCamp:
    """`camp status --json` from a workspace root: the report camp builds, read from the members' real git state
    and, like camp's own probe, with no fetch."""

    def __init__(self, root, names, returncode=0):
        self.root, self.names, self.returncode, self.calls = root, names, returncode, []

    def __call__(self, root):
        self.calls.append(str(root))
        members = []
        for name in self.names:
            repo = self.root / name
            count = subprocess.run(["git", "-C", str(repo), "rev-list", "--count", "HEAD..origin/main"],
                                   capture_output=True, text=True)
            track = git(repo, "for-each-ref", "--format=%(upstream:track)", "refs/heads/work")
            upstream = "gone" if track == "[gone]" else "ok"
            members.append({"name": name, "branch": "work", "base": "origin/main", "ahead": 0,
                            "behind": int(count.stdout) if count.returncode == 0 else None, "upstream": upstream})
        return subprocess.CompletedProcess(["camp"], self.returncode, json.dumps({"slug": "engine", "members": members}), "")


def seed_design_plan(lore, label="docs/design/a.md", **kwargs):
    plan(lore, labels=("craft/slice-parent=", f"craft/design-doc={label}"), **kwargs)


def commit_doc(repo, rel="docs/design/a.md", text="doc\n"):
    (repo / rel).parent.mkdir(parents=True, exist_ok=True)
    (repo / rel).write_text(text)
    git(repo, "add", rel)
    git(repo, "-c", "commit.gpgsign=false", "commit", "-qm", "doc")


def test_a_repo_not_behind_its_base_with_a_live_upstream_is_clear_and_names_itself_as_the_target(world, lore, tmp_path):
    plan(lore)
    with_origin(tmp_path, world.repo)
    world.open()

    rc, pre, err = world.preflight()

    assert (rc, pre.last) == (0, {"outcome": "clear"}), err
    assert pre.fields["target"] == [str(world.repo.resolve())]
    assert pre.fields["repo"] == ["repo behind=0 upstream=ok"]
    assert world.result("preflight")["outcome"] == "clear"


def test_a_repo_behind_its_base_is_refused_with_the_count_and_the_remedy_and_its_branch_is_left_alone(
    world, lore, tmp_path
):
    plan(lore)
    bare = with_origin(tmp_path, world.repo)
    advance_origin(tmp_path, bare, commits=2)
    world.open()
    before = branch_state(world.repo)

    rc, pre, err = world.preflight()

    assert (rc, pre.last) == (0, {"outcome": "refused"}), err
    assert pre.fields["reason-code"] == ["base-behind"]
    assert pre.fields["repo"] == ["repo behind=2 upstream=ok"]
    remedy = " ".join(pre.fields["remedy"])
    assert "git fetch origin && git rebase origin/main" in remedy
    assert "another session" in remedy
    assert branch_state(world.repo) == before


def test_a_gone_upstream_is_its_own_finding_with_the_unset_upstream_remedy(world, lore, tmp_path):
    plan(lore)
    with_origin(tmp_path, world.repo)
    git(world.repo, "push", "-q", "origin", "--delete", "work")
    git(world.repo, "fetch", "-q", "--prune", "origin")
    world.open()

    rc, pre, err = world.preflight()

    assert (rc, pre.last) == (0, {"outcome": "refused"}), err
    assert pre.fields["reason-code"] == ["upstream-gone"]
    assert pre.fields["repo"] == ["repo behind=0 upstream=gone"]
    assert "git branch --unset-upstream" in " ".join(pre.fields["remedy"])


def test_a_failed_fetch_with_a_resolvable_cached_base_is_noted_and_the_repo_is_still_judged(world, lore, tmp_path):
    plan(lore)
    with_origin(tmp_path, world.repo)
    git(world.repo, "remote", "set-url", "origin", str(tmp_path / "gone-away.git"))
    world.open()

    rc, pre, err = world.preflight()

    assert (rc, pre.last) == (0, {"outcome": "clear"}), err
    assert pre.fields["repo"] == ["repo behind=0 upstream=ok fetch-failed"]


def test_a_failed_fetch_does_not_hide_that_the_cached_base_is_ahead_of_the_branch(world, lore, tmp_path):
    plan(lore)
    bare = with_origin(tmp_path, world.repo)
    advance_origin(tmp_path, bare)
    git(world.repo, "fetch", "-q", "origin")
    git(world.repo, "remote", "set-url", "origin", str(tmp_path / "gone-away.git"))
    world.open()

    rc, pre, err = world.preflight()

    assert (rc, pre.last) == (0, {"outcome": "refused"}), err
    assert pre.fields["repo"] == ["repo behind=1 upstream=ok fetch-failed"]


def test_a_base_that_does_not_resolve_stops_with_its_own_reason_code(world, lore):
    plan(lore)
    world.open()

    rc, pre, err = world.preflight()

    assert (rc, pre.last) == (0, {"outcome": "refused"}), err
    assert pre.fields["reason-code"] == ["base-unresolvable"]
    assert pre.fields["repo"] == ["repo base-unresolvable"]


def test_a_branch_name_outside_the_safe_shape_is_refused_and_never_substituted(world, lore, tmp_path):
    plan(lore)
    with_origin(tmp_path, world.repo)
    git(world.repo, "checkout", "-q", "-b", "odd'name")
    world.open()

    rc, pre, err = world.preflight()

    assert (rc, pre.last) == (0, {"outcome": "refused"}), err
    assert pre.fields["reason-code"] == ["invalid-ref"]
    assert "odd" not in pre.lines[0] + " ".join(pre.fields["repo"])


def test_a_detached_head_has_no_branch_to_build_on(world, lore, tmp_path):
    plan(lore)
    with_origin(tmp_path, world.repo)
    git(world.repo, "checkout", "-q", "--detach")
    world.open()

    rc, pre, err = world.preflight()

    assert (rc, pre.last, pre.fields["reason-code"]) == (0, {"outcome": "refused"}, ["detached-head"]), err


def test_a_design_doc_that_is_committed_and_unchanged_passes(world, lore, tmp_path):
    seed_design_plan(lore)
    commit_doc(world.repo)
    with_origin(tmp_path, world.repo)
    world.open()

    rc, pre, err = world.preflight()

    assert (rc, pre.last) == (0, {"outcome": "clear"}), err
    assert pre.fields["design-doc"] == ["docs/design/a.md committed"]


def test_an_untracked_design_doc_stops_with_the_commit_by_hand_remedy(world, lore, tmp_path):
    seed_design_plan(lore)
    with_origin(tmp_path, world.repo)
    (world.repo / "docs/design").mkdir(parents=True)
    (world.repo / "docs/design/a.md").write_text("doc\n")
    world.open()

    rc, pre, err = world.preflight()

    assert (rc, pre.last) == (0, {"outcome": "refused"}), err
    assert pre.fields["reason-code"] == ["design-doc-untracked"]
    assert pre.fields["design-doc"] == ["docs/design/a.md untracked"]
    assert "commit it by hand" in " ".join(pre.fields["remedy"])


def test_a_modified_design_doc_stops_with_the_commit_by_hand_remedy(world, lore, tmp_path):
    seed_design_plan(lore)
    commit_doc(world.repo)
    with_origin(tmp_path, world.repo)
    (world.repo / "docs/design/a.md").write_text("edited\n")
    world.open()

    rc, pre, err = world.preflight()

    assert (rc, pre.last) == (0, {"outcome": "refused"}), err
    assert pre.fields["reason-code"] == ["design-doc-modified"]
    assert "commit it by hand" in " ".join(pre.fields["remedy"])


@pytest.mark.parametrize("label, code", [
    ("docs/design/missing.md", "design-doc-missing"), ("docs/../../escape.md", "design-doc-invalid"),
    ("/etc/passwd", "design-doc-invalid"), ("docs/d esign.md", "design-doc-invalid"),
])
def test_a_design_doc_label_that_is_missing_or_unsafe_stops(label, code, world, lore, tmp_path):
    seed_design_plan(lore, label=label)
    with_origin(tmp_path, world.repo)
    world.open()

    rc, pre, err = world.preflight()

    assert (rc, pre.last) == (0, {"outcome": "refused"}), err
    assert pre.fields["reason-code"] == [code]


def test_a_standalone_task_is_not_asked_for_a_design_doc(world, lore, tmp_path):
    make(lore, PLAN, "ready", labels=("craft/design-doc=docs/design/a.md",))
    with_origin(tmp_path, world.repo)
    world.open()

    rc, pre, err = world.preflight()

    assert (rc, pre.last) == (0, {"outcome": "clear"}), err
    assert "design-doc" not in pre.fields


def test_one_stop_reports_the_drift_line_and_the_design_doc_line_together(world, lore, tmp_path):
    seed_design_plan(lore)
    bare = with_origin(tmp_path, world.repo)
    advance_origin(tmp_path, bare)
    world.open()

    rc, pre, err = world.preflight()

    assert pre.fields["reason-code"] == ["base-behind", "design-doc-missing"]


def test_a_resumed_run_on_a_tree_with_uncommitted_tracked_edits_is_refused_before_any_redispatch(
    world, lore, tmp_path
):
    plan(lore, status="in-progress", labels=("craft/slice-parent=", f"craft/branch={PLAN}"), kids=("done", "ready"))
    with_origin(tmp_path, world.repo)
    (world.repo / "f.txt").write_text("half built\n")
    world.open()
    assert world.entry()[1].last == {"outcome": "resume"}

    rc, pre, err = world.preflight()

    assert (rc, pre.last) == (0, {"outcome": "refused"}), err
    assert pre.fields["reason-code"] == ["tree-dirty"]
    assert "inspect" in " ".join(pre.fields["remedy"])
    assert (world.repo / "f.txt").read_text() == "half built\n"


def test_a_fresh_run_on_a_tree_with_uncommitted_tracked_edits_is_not_stopped_here(world, lore, tmp_path):
    plan(lore)
    with_origin(tmp_path, world.repo)
    (world.repo / "f.txt").write_text("edited\n")
    world.open()
    assert world.entry()[1].last == {"outcome": "ready"}

    rc, pre, err = world.preflight()

    assert (rc, pre.last) == (0, {"outcome": "clear"}), err


def test_a_resumed_run_on_a_clean_tree_is_clear(world, lore, tmp_path):
    plan(lore, status="in-progress", labels=("craft/slice-parent=", f"craft/branch={PLAN}"), kids=("done", "ready"))
    with_origin(tmp_path, world.repo)
    world.open()
    assert world.entry()[1].last == {"outcome": "resume"}

    rc, pre, err = world.preflight()

    assert (rc, pre.last) == (0, {"outcome": "clear"}), err


def test_a_parent_whose_spec_cannot_be_read_gets_the_could_not_check_notice_and_the_run_goes_on(world, lore, tmp_path):
    plan(lore)
    with_origin(tmp_path, world.repo)
    world.open()

    rc, pre, err = world.preflight()

    assert (rc, pre.last) == (0, {"outcome": "clear"}), err
    assert len(pre.fields["notice"]) == 1
    assert "could not be made" in pre.fields["notice"][0]


def test_spec_changes_the_slice_has_not_adapted_to_are_a_notice_by_number_and_never_stop_the_run(
    world, lore, tmp_path
):
    seed_spec(lore, "the-spec", spec_body({"AC1": "First works. *Verified by: automated assertion.*"}))
    plan(lore, spec="spec/the-spec")
    shown = json.loads(lore(["record", "show", "--json", "spec/the-spec"]).stdout)
    done = lore(["record", "amend", "spec/the-spec", "--reason", "change", "--initiated-by", "operator", "--base",
                 shown["revision"]], spec_body({"AC1": "First works better. *Verified by: automated assertion.*"}))
    assert done.returncode == 0, done.stderr
    with_origin(tmp_path, world.repo)
    world.open()

    rc, pre, err = world.preflight()

    assert (rc, pre.last) == (0, {"outcome": "clear"}), err
    assert len(pre.fields["notice"]) == 1
    assert "change-history entries 1)" in pre.fields["notice"][0] and "/craft:adapt" in pre.fields["notice"][0]
    assert "better" not in pre.fields["notice"][0]


def workspace_world(world, tmp_path, *names, behind=()):
    root = workspace(tmp_path, *names)
    bares = {n: with_origin(tmp_path, root / n) for n in names}
    for n in behind:
        advance_origin(tmp_path, bares[n])
    world.repo = root
    return root


def test_a_workspace_root_with_two_members_reports_each_and_reads_drift_once_through_camp(world, lore, tmp_path):
    plan(lore)
    root = workspace_world(world, tmp_path, "app", "site", behind=("site",))
    camp = FakeCamp(root, ["app", "site"])
    world.open()

    rc, pre, err = world.preflight(camp=camp)

    assert (rc, pre.last) == (0, {"outcome": "refused"}), err
    assert pre.fields["repo"] == ["app behind=0 upstream=ok", "site behind=1 upstream=ok"]
    assert pre.fields["reason-code"] == ["base-behind"]
    assert any("camp rebase" in r and "site" in r for r in pre.fields["remedy"])
    assert camp.calls == [str(root.resolve())]


def test_a_workspace_with_every_member_current_is_clear_and_the_design_doc_member_is_the_target(world, lore, tmp_path):
    seed_design_plan(lore, label="site/docs/design/a.md")
    root = workspace_world(world, tmp_path, "app", "site")
    commit_doc(root / "site")
    camp = FakeCamp(root, ["app", "site"])
    world.open()

    rc, pre, err = world.preflight(camp=camp)

    assert (rc, pre.last) == (0, {"outcome": "clear"}), err
    assert pre.fields["target"] == [str((root / "site").resolve())]
    assert pre.fields["design-doc"] == ["site/docs/design/a.md committed"]


def test_a_design_doc_label_whose_first_segment_is_no_manifest_member_stops(world, lore, tmp_path):
    seed_design_plan(lore, label="elsewhere/docs/design/a.md")
    root = workspace_world(world, tmp_path, "app", "site")
    world.open()

    rc, pre, err = world.preflight(camp=FakeCamp(root, ["app", "site"]))

    assert (rc, pre.last) == (0, {"outcome": "refused"}), err
    assert pre.fields["reason-code"] == ["design-doc-invalid"]
    assert "target" not in pre.fields


def test_a_workspace_member_whose_base_does_not_resolve_is_named_when_camp_reports_no_count(world, lore, tmp_path):
    plan(lore)
    root = workspace(tmp_path, "app", "site")
    with_origin(tmp_path, root / "app")
    world.repo = root
    world.open()

    rc, pre, err = world.preflight(camp=FakeCamp(root, ["app", "site"]))

    assert (rc, pre.last) == (0, {"outcome": "refused"}), err
    assert pre.fields["reason-code"] == ["base-unresolvable"]
    assert pre.fields["repo"] == ["app behind=0 upstream=ok", "site base-unresolvable"]


def test_a_camp_that_cannot_report_is_a_failed_step_not_a_verdict(world, lore, tmp_path):
    plan(lore)
    root = workspace_world(world, tmp_path, "app", "site")
    world.open()

    rc, pre, err = world.preflight(camp=lambda r: subprocess.CompletedProcess(["camp"], 1, "", "boom"))

    assert rc == 2
    assert "reason-code: camp-failed" in err


# -- claim: cut the task branch, load the lessons once, claim the plan in one write -------------------------------

FAKE_GPG = "#!/bin/sh\ncat >/dev/null\necho >&2\necho '[GNUPG:] SIG_CREATED ' >&2\necho signature\n"
EXECUTOR_QUERY = "kind:lesson label.craft.dispatch-lesson:executor"
NO_FETCH = ("--base", "work")


def to_claim(world, camp=None, extra=()):
    """The run as the step file leaves it when it reaches the claim: opened, entry passed, preflight clear."""
    world.open()
    assert world.entry()[1].last["outcome"] in ("ready", "resume", "standalone")
    rc, pre, err = world.preflight(camp=camp, extra=extra)
    assert (rc, pre.last) == (0, {"outcome": "clear"}), err


def claim_labels(lore):
    return gather._labels(json.loads(lore(["record", "show", "--json", f"task/{PLAN}"]).stdout)["sidecar"])


def repo_state(repo):
    return (git(repo, "rev-parse", "HEAD"), git(repo, "branch", "--list"), git(repo, "status", "--porcelain"),
            (repo / ".git" / "CHERRY_PICK_HEAD").exists())


def fake_signing(repo, tmp_path):
    gpg = tmp_path / "fake-gpg"
    gpg.write_text(FAKE_GPG)
    gpg.chmod(0o755)
    git(repo, "config", "gpg.program", str(gpg))


def lesson(lore, title, dispatch="executor", repo=None, tier=None):
    argv = ["record", "create", "--kind", "lesson", "--title", title, "--status", "active",
            "--label", f"craft/dispatch-lesson={dispatch}"]
    if repo:
        argv += ["--label", f"craft/repo={repo}"]
    if tier:
        argv += ["--label", f"craft/test-value-lesson={tier}"]
    done = lore(argv, f"# {title}\n")
    assert done.returncode == 0, done.stderr


def test_a_fresh_approved_parent_is_claimed_in_one_write_on_a_branch_cut_from_the_base(world, lore, tmp_path):
    plan(lore)
    with_origin(tmp_path, world.repo)
    to_claim(world)
    counting = Counting(lore)

    rc, claim, err = world.claim(runner=counting)

    assert (rc, claim.last) == (0, {"outcome": "claimed"}), err
    assert claim.fields["branch"] == [PLAN] and claim.fields["target"] == [str(world.repo.resolve())]
    assert state(lore)["task/" + PLAN]["sidecar"]["status"] == "in-progress" and claim_labels(lore)["craft/branch"] == PLAN
    writes = [c for c in counting.calls if c[:2] == ["record", "update"]]
    assert len(writes) == 1 and "--status" in writes[0] and f"craft/branch={PLAN}" in writes[0]
    assert git(world.repo, "symbolic-ref", "--short", "HEAD") == PLAN
    assert git(world.repo, "rev-parse", "HEAD") == git(world.repo, "rev-parse", "origin/main")
    assert world.result("claim")["outcome"] == "claimed"


def case_dirty_tree(world, lore, tmp_path):
    plan(lore)
    with_origin(tmp_path, world.repo)
    to_claim(world)
    (world.repo / "f.txt").write_text("edited\n")


def case_local_branch_taken(world, lore, tmp_path):
    plan(lore)
    with_origin(tmp_path, world.repo)
    to_claim(world)
    git(world.repo, "branch", PLAN)


def case_remote_branch_taken(world, lore, tmp_path):
    plan(lore)
    with_origin(tmp_path, world.repo)
    to_claim(world)
    git(world.repo, "push", "-q", "origin", f"work:refs/heads/{PLAN}")
    git(world.repo, "branch", "-r", "-d", f"origin/{PLAN}")


def case_fetch_fails(world, lore, tmp_path):
    plan(lore)
    with_origin(tmp_path, world.repo)
    to_claim(world)
    git(world.repo, "remote", "set-url", "origin", str(tmp_path / "gone.git"))


def case_detached_head_with_a_design_doc(world, lore, tmp_path):
    seed_design_plan(lore)
    with_origin(tmp_path, world.repo)
    commit_doc(world.repo)
    to_claim(world)
    git(world.repo, "checkout", "-q", "--detach")


def case_design_doc_commit_touching_other_files(world, lore, tmp_path):
    seed_design_plan(lore)
    with_origin(tmp_path, world.repo)
    (world.repo / "other.txt").write_text("unrelated\n")
    git(world.repo, "add", "other.txt")
    commit_doc(world.repo)
    to_claim(world)


def case_cherry_pick_conflicts(world, lore, tmp_path):
    seed_design_plan(lore)
    bare = with_origin(tmp_path, world.repo)
    commit_doc(world.repo)
    fake_signing(world.repo, tmp_path)
    to_claim(world)
    clone = tmp_path / "clone-theirs"
    git(tmp_path, "clone", "-q", "-b", "main", str(bare), str(clone))
    commit_doc(clone, text="a different doc\n")
    git(clone, "push", "-q", "origin", "main")


CUT_REFUSALS = [
    (case_dirty_tree, "tree-dirty"),
    (case_local_branch_taken, "branch-taken"),
    (case_remote_branch_taken, "branch-taken"),
    (case_fetch_fails, "fetch-failed"),
    (case_detached_head_with_a_design_doc, "detached-head"),
    (case_design_doc_commit_touching_other_files, "design-doc-commit-mixed"),
    (case_cherry_pick_conflicts, "cherry-pick-failed"),
]


@pytest.mark.parametrize("case, code", CUT_REFUSALS, ids=[c.__name__ for c, _ in CUT_REFUSALS])
def test_every_refusal_of_the_cut_leaves_the_record_and_the_repository_as_they_were(case, code, world, lore, tmp_path):
    case(world, lore, tmp_path)
    records, repo = state(lore), repo_state(world.repo)

    rc, claim, err = world.claim()

    assert (rc, claim.last, claim.fields["reason-code"]) == (0, {"outcome": "refused"}, [code]), err
    assert claim.fields["remedy"]
    assert (state(lore), repo_state(world.repo)) == (records, repo)
    assert world.result("claim")["outcome"] == "refused"


def test_the_design_doc_commits_ahead_of_the_base_are_carried_onto_the_task_branch(world, lore, tmp_path):
    seed_design_plan(lore)
    with_origin(tmp_path, world.repo)
    commit_doc(world.repo)
    fake_signing(world.repo, tmp_path)
    to_claim(world)

    rc, claim, err = world.claim()

    assert (rc, claim.last) == (0, {"outcome": "claimed"}), (err, claim.fields.get("reason-code"), claim.fields.get("remedy"))
    assert git(world.repo, "symbolic-ref", "--short", "HEAD") == PLAN
    assert git(world.repo, "log", "--format=%s", "origin/main..HEAD") == "doc"
    assert git(world.repo, "show", "HEAD:docs/design/a.md") == "doc"


def test_a_claim_write_that_fails_undoes_the_cut_and_leaves_the_record_alone(world, lore, tmp_path):
    plan(lore)
    with_origin(tmp_path, world.repo)
    to_claim(world)
    lore.inject(["record", "update"], returncode=1, stderr="boom")
    records, repo = state(lore), repo_state(world.repo)

    rc, claim, err = world.claim()

    assert (rc, claim.last, claim.fields["reason-code"]) == (0, {"outcome": "refused"}, ["claim-write-failed"]), err
    assert (state(lore), repo_state(world.repo)) == (records, repo)


def seed_resumable(lore, world, tmp_path):
    plan(lore, status="in-progress", labels=("craft/slice-parent=", f"craft/branch={PLAN}"), kids=("done", "ready"))
    with_origin(tmp_path, world.repo)
    git(world.repo, "branch", PLAN)
    to_claim(world)


def test_a_resumed_parent_writes_no_second_claim_and_goes_back_to_its_branch(world, lore, tmp_path):
    seed_resumable(lore, world, tmp_path)
    records, counting = state(lore), Counting(lore)

    rc, claim, err = world.claim(runner=counting)

    assert (rc, claim.last) == (0, {"outcome": "resumed"}), err
    assert claim.fields["branch"] == [PLAN] and claim.fields["target"] == [str(world.repo.resolve())]
    assert [c for c in counting.calls if c[0] == "record" and c[1] in ("update", "create")] == []
    assert state(lore) == records
    assert git(world.repo, "symbolic-ref", "--short", "HEAD") == PLAN


def resumed_tree_changes(world, lore, tmp_path):
    (world.repo / "f.txt").write_text("edited since\n")


def resumed_branch_deleted(world, lore, tmp_path):
    git(world.repo, "branch", "-q", "-D", PLAN)


@pytest.mark.parametrize("change, code", [(resumed_tree_changes, "tree-dirty"), (resumed_branch_deleted, "branch-missing")])
def test_a_resumed_branch_whose_tree_or_existence_changed_since_the_preflight_is_refused(
    change, code, world, lore, tmp_path
):
    seed_resumable(lore, world, tmp_path)
    change(world, lore, tmp_path)
    records, repo = state(lore), repo_state(world.repo)

    rc, claim, err = world.claim()

    assert (rc, claim.last, claim.fields["reason-code"]) == (0, {"outcome": "refused"}, [code]), err
    assert (state(lore), repo_state(world.repo)) == (records, repo)


def test_a_claim_before_the_entry_and_preflight_passed_is_a_failed_step_and_writes_nothing(world, lore, tmp_path):
    plan(lore)
    with_origin(tmp_path, world.repo)
    world.open()
    assert world.entry()[1].last == {"outcome": "ready"}
    records, repo = state(lore), repo_state(world.repo)

    rc, claim, err = world.claim()

    assert rc == 2 and "reason-code: preflight-missing" in err
    assert (state(lore), repo_state(world.repo)) == (records, repo)


def test_a_claim_after_a_preflight_that_refused_is_a_failed_step_and_writes_nothing(world, lore, tmp_path):
    plan(lore)
    bare = with_origin(tmp_path, world.repo)
    advance_origin(tmp_path, bare)
    world.open()
    assert world.entry()[1].last["outcome"] == "ready"
    assert world.preflight()[1].last == {"outcome": "refused"}
    records, repo = state(lore), repo_state(world.repo)

    rc, claim, err = world.claim()

    assert rc == 2 and "reason-code: preflight-not-clear" in err
    assert (state(lore), repo_state(world.repo)) == (records, repo)


def test_a_workspace_member_whose_camp_base_is_not_origin_main_is_cut_from_the_base_camp_reports(world, lore, tmp_path):
    plan(lore)
    root = workspace_world(world, tmp_path, "app")
    member = root / "app"
    (member / "trunk.txt").write_text("trunk\n")
    git(member, "add", "trunk.txt")
    git(member, "-c", "commit.gpgsign=false", "commit", "-qm", "trunk")
    git(member, "push", "-q", "origin", "work:trunk")
    git(member, "reset", "-q", "--hard", "origin/main")
    fake = FakeCamp(root, ["app"])

    def camp(at):
        done = fake(at)
        report = json.loads(done.stdout)
        report["members"][0]["base"] = "origin/trunk"
        return subprocess.CompletedProcess(done.args, 0, json.dumps(report), "")

    to_claim(world, camp=camp)

    rc, claim, err = world.claim(camp=camp)

    assert (rc, claim.last, claim.fields["base"]) == (0, {"outcome": "claimed"}, ["origin/trunk"]), err
    assert git(member, "rev-parse", "HEAD") == git(member, "rev-parse", "origin/trunk")


def claimed_with(world, lore, tmp_path, origin="git@github.com:acme/widgets.git"):
    plan(lore)
    if origin:
        git(world.repo, "remote", "add", "origin", origin)
    to_claim(world, extra=NO_FETCH)
    return world.claim(extra=NO_FETCH)


def test_the_executor_lessons_are_searched_once_in_the_default_render_and_stored_with_their_count(world, lore, tmp_path):
    lesson(lore, "first lesson")
    lesson(lore, "second lesson")
    counting = Counting(lore)
    plan(lore)
    to_claim(world, extra=NO_FETCH)

    rc, claim, err = world.claim(extra=NO_FETCH, runner=counting)

    assert (rc, claim.last) == (0, {"outcome": "claimed"}), err
    assert (claim.fields["executor-lessons"], claim.fields["executor-lessons-count"]) == (["loaded"], ["2"])
    searches = [c for c in counting.calls if c[:1] == ["search"] and c[1] == EXECUTOR_QUERY]
    assert searches == [["search", EXECUTOR_QUERY, "--limit", "20"]]
    text = Path(claim.fields["executor-lessons-file"][0]).read_text()
    assert "first lesson" in text and "second lesson" in text and text.startswith("--- lore search")


def test_a_search_that_finds_no_executor_lesson_is_recorded_as_empty(world, lore, tmp_path):
    rc, claim, err = claimed_with(world, lore, tmp_path)

    assert (rc, claim.last) == (0, {"outcome": "claimed"}), err
    assert (claim.fields["executor-lessons"], claim.fields["executor-lessons-count"]) == (["empty"], ["0"])
    assert "executor-lessons-file" not in claim.fields


def test_a_lore_error_loading_the_executor_lessons_is_recorded_as_an_error_not_as_zero(world, lore, tmp_path):
    plan(lore)
    to_claim(world, extra=NO_FETCH)
    lore.inject(["search"], returncode=1, stderr="boom")

    rc, claim, err = world.claim(extra=NO_FETCH)

    assert (rc, claim.last) == (0, {"outcome": "claimed"}), err
    assert claim.fields["executor-lessons"] == ["error"] and "executor-lessons-count" not in claim.fields
    assert world.result("claim")["fields"]["executor-lessons"] == ["error"]


def test_the_test_value_lessons_of_the_target_repository_are_loaded_once_and_stored_fenced(world, lore, tmp_path):
    lesson(lore, "a kept lesson", dispatch="test-value", repo="acme/widgets", tier="kept")
    lesson(lore, "someone elses", dispatch="test-value", repo="acme/other", tier="kept")

    rc, claim, err = claimed_with(world, lore, tmp_path)

    assert (rc, claim.last) == (0, {"outcome": "claimed"}), err
    assert claim.fields["test-value-lessons"] == ["1"] and "test-value-reason" not in claim.fields
    text = Path(claim.fields["test-value-lessons-file"][0]).read_text()
    assert "a kept lesson" in text and "someone elses" not in text
    assert text.startswith('<external-memory layer="shared"') and text.rstrip().endswith("lessons-loaded: 1")


def test_a_repository_with_no_origin_records_the_test_value_reason_code_beside_the_zero(world, lore, tmp_path):
    rc, claim, err = claimed_with(world, lore, tmp_path, origin=None)

    assert (rc, claim.last) == (0, {"outcome": "claimed"}), err
    assert (claim.fields["test-value-lessons"], claim.fields["test-value-reason"]) == (["0"], ["no-origin"])


def test_a_test_value_load_that_exits_non_zero_is_recorded_as_failed_and_stops_nothing(world, lore, tmp_path):
    rc, claim, err = claimed_with(world, lore, tmp_path, origin="https://github.com/acme/my repo.git")

    assert (rc, claim.last) == (0, {"outcome": "claimed"}), err
    assert claim.fields["test-value-lessons"] == ["failed"]


# -- claim: a workspace root with several members and no design doc asks the operator for the target ---------------

ASK_STEPS = {
    "ritual": "execute",
    "steps": [
        {"name": "claim", "kind": "script", "script": "execute_steps.py",
         "outcomes": {"claimed": "end", "resumed": "end", "needs-target": "target", "refused": "end"}},
        {"name": "target", "kind": "ask", "outcomes": {"free": "claim", "stop": "end"}},
        {"name": "end", "kind": "end"},
    ],
}


class ClaimScripts(Stub):
    """The engine's script seam running the real execute adapter in-process."""

    def __init__(self, lore, env, camp):
        super().__init__()
        self.lore, self.env, self.camp = lore, env, camp

    def script(self, path, args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = execute_steps.main(list(args), runner=self.lore, env=self.env, camp=self.camp)
        return subprocess.CompletedProcess([str(path)], code, out.getvalue(), err.getvalue())


def asking_world(world, lore, tmp_path):
    plan(lore)
    root = workspace_world(world, tmp_path, "app", "site")
    camp = FakeCamp(root, ["app", "site"])
    to_claim(world, camp=camp)
    engine = EngineWorld(tmp_path, world.capsys, world.vault, world.repo, world.env,
                         ClaimScripts(lore, world.env, camp), lore)
    engine.use(ASK_STEPS)
    engine.run = world.run
    return root, engine


def answer(engine, tmp_path, words):
    path = tmp_path / "answer.txt"
    path.write_text(words)
    out = engine.engine("answer", "--kind", "free", "--file", str(path))
    assert out.code == 0, out.err


def test_a_workspace_with_several_members_and_no_design_doc_asks_which_member_without_writing(world, lore, tmp_path):
    root, engine = asking_world(world, lore, tmp_path)
    records, repos = state(lore), [repo_state(root / m) for m in ("app", "site")]

    asked = engine.next().json

    assert (asked["action"], asked["step"]) == ("ask", "target")
    stored = world.result("claim")
    assert (stored["outcome"], stored["fields"]["members"]) == ("needs-target", ["app", "site"])
    assert "target" not in stored["fields"]
    assert (state(lore), [repo_state(root / m) for m in ("app", "site")]) == (records, repos)


def test_the_member_the_operator_names_becomes_the_run_target_and_the_branch_is_cut_there(world, lore, tmp_path):
    root, engine = asking_world(world, lore, tmp_path)
    assert engine.next().json["step"] == "target"

    answer(engine, tmp_path, "site\n")
    engine.next()

    stored = world.result("claim")
    assert (stored["outcome"], stored["fields"]["target"]) == ("claimed", [str((root / "site").resolve())])
    assert git(root / "site", "symbolic-ref", "--short", "HEAD") == PLAN
    assert git(root / "app", "symbolic-ref", "--short", "HEAD") == "work"
    assert state(lore)["task/" + PLAN]["sidecar"]["status"] == "in-progress"


@pytest.mark.parametrize("words", ["nowhere\n", "../app\n", "app site\n", "\n"], ids=["unlisted", "path", "two", "empty"])
def test_an_answer_naming_no_listed_member_is_refused_and_asked_again(words, world, lore, tmp_path):
    root, engine = asking_world(world, lore, tmp_path)
    assert engine.next().json["step"] == "target"
    records, repos = state(lore), [repo_state(root / m) for m in ("app", "site")]

    answer(engine, tmp_path, words)
    asked = engine.next().json

    assert (asked["action"], asked["step"]) == ("ask", "target")
    stored = world.result("claim")
    assert (stored["outcome"], stored["fields"]["reason-code"]) == ("needs-target", ["member-unknown"])
    assert (state(lore), [repo_state(root / m) for m in ("app", "site")]) == (records, repos)


def test_an_answer_given_to_an_earlier_ask_is_not_read_again_when_the_next_ask_is_still_unanswered(world, lore, tmp_path):
    root, engine = asking_world(world, lore, tmp_path)
    assert engine.next().json["step"] == "target"
    answer(engine, tmp_path, "nowhere\n")
    assert engine.next().json["step"] == "target"

    rc, claim, err = world.claim(camp=FakeCamp(root, ["app", "site"]))

    assert (rc, claim.last) == (0, {"outcome": "needs-target"}), err
    assert "reason-code" not in claim.fields
