"""Tests for ship_state.py: whether the pull request of a done slice parent's branch is open, merged, closed or
absent, read from the origin of every workspace member.

Every repository is a real git repository under tmp_path (the members of a workspace are `git worktree add`
checkouts of one repository, as camp's are); gh is an injected runner and the clock an injected counter, so no
test makes a network call or sleeps. The pulls-list entries come from one response captured from the real forge
(fixtures/ship_state_pulls_list.json): a row picks and reorders captured entries and a malformed row alters one
field of one.
"""

from __future__ import annotations

import copy
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import run_engine  # noqa: E402
import ship_state  # noqa: E402

CAPTURED = json.loads((Path(__file__).parent / "fixtures" / "ship_state_pulls_list.json").read_text())
BRANCH = "slice/ship-me"
PARENT = "task/p1"
PARENTS = [(PARENT, BRANCH)]
HOSTILE_FILE = "t\n\x1b[31m$(x);`y`'\".txt"
HOSTILE_BRANCH = "ev$(x);\"'`y`"


@pytest.fixture(autouse=True)
def hermetic(monkeypatch, tmp_path):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "no-global-config"))
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", "/dev/null")
    monkeypatch.setenv("GIT_AUTHOR_NAME", "T")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "t@example.com")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "T")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "t@example.com")


def git(cwd, *args, check=True) -> str:
    r = subprocess.run(["git", "-c", "commit.gpgsign=false", *args], cwd=cwd, capture_output=True, text=True)
    if check:
        assert r.returncode == 0, f"git {args} failed: {r.stderr}"
    return r.stdout.strip()


def new_base(path: Path) -> Path:
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", "main")
    git(path, "config", "extensions.worktreeConfig", "true")
    (path / "f.txt").write_text("x\n")
    (path / HOSTILE_FILE).write_text("tracked\n")
    git(path, "add", "-A")
    git(path, "commit", "-qm", "init")
    return path


def cap(kind: str, n: int = 0) -> dict:
    pick = {
        "open": lambda p: p["state"] == "open",
        "merged": lambda p: p["state"] == "closed" and p["merged_at"] is not None,
        "closed": lambda p: p["state"] == "closed" and p["merged_at"] is None,
    }[kind]
    return copy.deepcopy([p for p in CAPTURED if pick(p)][n])


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class Gh:
    """The injected gh runner: answers per repo (a list, a raw string, a CompletedProcess or an exception)."""

    def __init__(self, answers=None, clock=None, cost=0):
        self.answers = answers or {}
        self.clock = clock
        self.cost = cost
        self.calls = []

    @property
    def repos(self):
        paths = [next(a for a in argv if a.startswith("repos/")) for argv, _ in self.calls]
        return [path.split("/", 1)[1].rsplit("/", 1)[0] for path in paths]

    @property
    def timeouts(self):
        return [t for _, t in self.calls]

    def __call__(self, argv, timeout):
        self.calls.append((list(argv), timeout))
        if self.clock is not None:
            self.clock.t += self.cost
        answer = self.answers.get(self.repos[-1], [])
        if isinstance(answer, BaseException):
            raise answer
        if isinstance(answer, subprocess.CompletedProcess):
            return answer
        out = answer if isinstance(answer, str) else json.dumps(answer)
        return subprocess.CompletedProcess(argv, 0, out, "")


class Ws:
    """A workspace root: a manifest and member worktrees of one base repository."""

    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.root = tmp / "ws"
        self.root.mkdir()
        self.view = self.root
        self.base = new_base(tmp / "base")
        self.members: list[tuple[str, Path]] = []
        self.extra: list[dict] = []

    def ensure_branch(self, base: Path | None = None):
        git(base or self.base, "branch", BRANCH, check=False)

    def add(self, name, *, holds=False, detach=False, branch=None, origin="default", base: Path | None = None) -> Path:
        base = base or self.base
        path = self.root / name
        if holds:
            self.ensure_branch(base)
            git(base, "worktree", "add", "-q", str(path), BRANCH)
        elif detach:
            git(base, "worktree", "add", "-q", "--detach", str(path))
        else:
            git(base, "worktree", "add", "-q", "-b", branch or f"m-{name}", str(path))
        if origin == "default":
            origin = f"https://github.com/o/{name}.git"
        if origin is not None:
            git(path, "config", "--worktree", "remote.origin.url", origin)
        self.members.append((name, path))
        return path

    def use_symlink(self):
        self.view = self.tmp / "link"
        self.view.symlink_to(self.root)

    def sibling(self, name, branch=BRANCH, base: Path | None = None) -> Path:
        base = base or self.base
        path = self.tmp / name
        if branch == BRANCH:
            self.ensure_branch(base)
            git(base, "worktree", "add", "-q", str(path), branch)
        else:
            git(base, "worktree", "add", "-q", "-b", branch, str(path))
        return path

    def read(self, gh, parents=PARENTS, clock=None, **kw):
        listed = [{"name": n, "worktree_path": str(self.view / p.name)} for n, p in self.members] + self.extra
        (self.root / "manifest.json").write_text(json.dumps({"members": listed}))
        return ship_state.read_ship_states(self.view, parents, gh, clock or Clock(), **kw)


def lone(tmp: Path, origin="https://github.com/o/r.git", holds=True) -> Path:
    path = new_base(tmp / "lone")
    if holds:
        git(path, "checkout", "-q", "-b", BRANCH)
    if origin:
        git(path, "remote", "add", "origin", origin)
    return path


def read_lone(path, gh, **kw):
    return ship_state.read_ship_states(path, PARENTS, gh, Clock(), **kw)


def dirty(path: Path):
    (path / "f.txt").write_text("changed\n")


def check_refusal(r, tmp, code, detail=None, member=None):
    """The one shape every refusal has: fixed codes, the member name and the branch label, nothing else."""
    assert r is not None
    assert r.code == code and code in ship_state.REFUSAL_CODES
    if detail:
        assert r.detail == detail
    assert r.member == member
    fields = r.fields()
    assert fields["reason-code"] == code
    assert set(fields) <= {"reason-code", "detail-code", "member", "branch", "worktree", "repo", "number"}
    assert re.fullmatch(r"[\x20-\x7e]+", r.detail_line()), r.detail_line()
    assert str(tmp) not in r.detail_line()
    for key, value in fields.items():
        if key != "worktree":
            assert str(tmp) not in str(value)
    if member:
        assert member in r.detail_line()
    if code not in ("invalid-branch-label",):
        assert BRANCH in r.detail_line() and fields["branch"] == BRANCH


def all_text(r):
    return [str(v) for v in r.fields().values()] + [r.detail_line(), repr(r)]


def assert_none_of(r, *forbidden):
    for text in all_text(r):
        for f in forbidden:
            assert f not in text


# --- 1. which origins are asked -------------------------------------------------------------------------------


@pytest.mark.parametrize("placement", ["checked-out", "ref-only", "remote-only", "sibling-worktree", "nowhere"])
def test_every_github_member_is_asked_wherever_the_branch_lives(tmp_path, placement):
    ws = Ws(tmp_path)
    ws.add("a", holds=placement == "checked-out")
    ws.add("b")
    if placement == "ref-only":
        ws.ensure_branch()
    if placement == "remote-only":
        git(ws.base, "update-ref", f"refs/remotes/origin/{BRANCH}", "HEAD")
    if placement == "sibling-worktree":
        ws.sibling("outside")
    gh = Gh({"o/a": [cap("merged")], "o/b": [cap("merged")]})
    res = ws.read(gh)
    assert gh.repos == ["o/a", "o/b"]
    assert res.refusal is None and res.states == {PARENT: "merged"}


def test_a_member_without_a_github_origin_or_a_directory_is_not_asked_and_never_holds(tmp_path):
    ws = Ws(tmp_path)
    ws.add("a")
    ws.add("b", holds=True, origin="https://example.com/x/y.git")
    ws.extra = [{"name": "ghost", "worktree_path": str(tmp_path / "ws" / "ghost")}]
    gh = Gh()
    res = ws.read(gh)
    assert gh.repos == ["o/a"]
    check_refusal(res.refusal, tmp_path, "branch-not-checked-out", member="a")


@pytest.mark.parametrize("manifest", ['{"name": "a-package"}', "[1, 2]", "not json", '{"members": "x"}'],
                         ids=["no-members", "not-an-object", "not-json", "members-not-a-list"])
def test_a_root_manifest_json_that_is_not_a_workspace_manifest_leaves_the_root_a_lone_checkout(tmp_path, manifest):
    path = lone(tmp_path)
    (path / "manifest.json").write_text(manifest)
    gh = Gh()
    res = read_lone(path, gh)
    assert gh.repos == ["o/r"]
    assert res.states == {PARENT: "unshipped"}


def test_a_lone_checkout_is_read_the_same_way(tmp_path):
    path = lone(tmp_path)
    gh = Gh({"o/r": []})
    assert read_lone(path, gh).states == {PARENT: "unshipped"}
    assert gh.repos == ["o/r"]
    gh = Gh({"o/r": [cap("merged")]})
    assert read_lone(path, gh).states == {PARENT: "merged"}


# --- 2. the forge answer --------------------------------------------------------------------------------------

ORDERS = [
    (perm, "open" if "open" in perm else "merged" if "merged" in perm else "closed")
    for size in (1, 2, 3)
    for perm in itertools.permutations(["open", "merged", "closed"], size)
]


@pytest.mark.parametrize("perm,expected", ORDERS, ids=["-".join(p) for p, _ in ORDERS])
def test_open_outranks_merged_which_outranks_closed_in_any_order(tmp_path, perm, expected):
    gh = Gh({"o/r": [cap(kind, i) for i, kind in enumerate(perm)]})
    assert read_lone(lone(tmp_path), gh).states == {PARENT: expected}


GOOD_ORIGINS = [
    ("https://github.com/o/r.git", "o/r"),
    ("https://github.com/o/r", "o/r"),
    ("https://github.com/o/r/", "o/r"),
    ("git@github.com:o/r.git", "o/r"),
    ("ssh://git@github.com/o/r.git", "o/r"),
    ("https://github.com/Own-er1/re.po_x.git", "Own-er1/re.po_x"),
]
BAD_ORIGINS = [
    "https://user:pw@github.com/o/r.git",
    "https://token@github.com/o/r.git",
    "https://github.com/o/r@x.git",
    "https://github.com/o/r r.git",
    "https://github.com/o/r;rm.git",
    "https://github.com/o/$(x).git",
    "https://github.com/o/..",
    "https://github.com/../r.git",
    "https://github.com/-o/r.git",
    "https://github.com/o/r/extra.git",
    "git@github.com:o/../r.git",
    "https://evil.com/o/r.git",
    "https://github.com.evil.com/o/r.git",
]


@pytest.mark.parametrize("origin,repo", GOOD_ORIGINS)
def test_owner_and_repo_come_from_the_origin_url_forms(tmp_path, origin, repo):
    gh = Gh({repo: [cap("merged")]})
    assert read_lone(lone(tmp_path, origin), gh).states == {PARENT: "merged"}
    assert gh.repos == [repo]


@pytest.mark.parametrize("origin", BAD_ORIGINS)
def test_an_origin_with_credentials_or_odd_characters_is_never_asked(tmp_path, origin):
    gh = Gh()
    res = read_lone(lone(tmp_path, origin), gh)
    assert gh.calls == []
    assert res.refusal.code == "no-forge-member"


def test_gh_is_asked_with_an_explicit_get_method(tmp_path):
    gh = Gh()
    read_lone(lone(tmp_path), gh)
    argv = gh.calls[0][0]
    assert argv[argv.index("--method") + 1] == "GET"


def test_gh_is_pinned_to_github_com_even_when_the_environment_names_another_host(tmp_path, monkeypatch):
    monkeypatch.setenv("GH_HOST", "ghe.example.com")
    gh = Gh()
    read_lone(lone(tmp_path), gh)
    argv = gh.calls[0][0]
    assert argv[argv.index("--hostname") + 1] == "github.com"
    assert "ghe.example.com" not in argv


def test_a_git_repository_named_by_the_environment_does_not_stand_in_for_the_member(tmp_path, monkeypatch):
    elsewhere = new_base(tmp_path / "elsewhere")
    git(elsewhere, "remote", "add", "origin", "https://github.com/x/other.git")
    checkout = lone(tmp_path)
    monkeypatch.setenv("GIT_DIR", str(elsewhere / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(elsewhere))
    gh = Gh()
    res = read_lone(checkout, gh)
    assert gh.repos == ["o/r"]
    assert res.states == {PARENT: "unshipped"}


def test_head_state_and_per_page_arrive_as_separate_fields(tmp_path):
    gh = Gh()
    read_lone(lone(tmp_path), gh)
    argv = gh.calls[0][0]
    assert "repos/o/r/pulls" in argv
    assert [argv[i + 1] for i, a in enumerate(argv) if a == "-f"] == [f"head=o:{BRANCH}", "state=all", "per_page=100"]


# --- 3. fail closed -------------------------------------------------------------------------------------------

GOOD_NEIGHBOURS = (cap("closed", 1), cap("closed", 2))


def bad_element(mutate):
    entry = cap("closed")
    return [GOOD_NEIGHBOURS[0], mutate(entry), GOOD_NEIGHBOURS[1]]


def drop(key):
    def f(e):
        del e[key]
        return e

    return f


def put(key, value):
    def f(e):
        e[key] = value
        return e

    return f


SECRET = "ghp_abcdefghijklmnopqrstuvwxyz0123456789"
SECRET_URL = "https://user:pass@github.com/o/r.git"
FORGE_FAILURES = [
    ("exit", subprocess.CompletedProcess([], 1, SECRET, SECRET_URL), "gh-failed"),
    ("exit-swapped", subprocess.CompletedProcess([], 1, SECRET_URL, SECRET), "gh-failed"),
    ("not-json", subprocess.CompletedProcess([], 0, f"<html> {SECRET} {SECRET_URL}", ""), "not-json"),
    ("object", subprocess.CompletedProcess([], 0, '{"message": "x"}', ""), "not-a-list"),
    ("oserror", FileNotFoundError("gh"), "gh-unavailable"),
    ("timeout", subprocess.TimeoutExpired(["gh"], 30), "gh-timeout"),
]


@pytest.mark.parametrize("answer,detail", [(a, d) for _, a, d in FORGE_FAILURES], ids=[n for n, _, _ in FORGE_FAILURES])
def test_a_failed_or_unparsable_forge_answer_refuses_and_is_never_no_pull_request(tmp_path, answer, detail):
    res = read_lone(lone(tmp_path), Gh({"o/r": answer}))
    assert res.states == {}
    check_refusal(res.refusal, tmp_path, "pr-unreadable", detail, member="lone")
    assert res.refusal.repo == "o/r" and "o/r" in res.refusal.detail_line()
    assert_none_of(res.refusal, SECRET, "pass", "user:", "https://", "<html>")


def test_the_per_call_timeout_is_passed_to_the_runner(tmp_path):
    gh = Gh()
    read_lone(lone(tmp_path), gh)
    assert gh.timeouts == [ship_state.PER_CALL_TIMEOUT_SECONDS]


BAD_ELEMENTS = {
    "null": lambda e: None,
    "string": lambda e: "x",
    "number": lambda e: 5,
    "list": lambda e: ["x"],
    "no-state": drop("state"),
    "no-head": drop("head"),
    "number-string": put("number", "5"),
    "number-float": put("number", 5.5),
    "number-bool": put("number", True),
}


@pytest.mark.parametrize("mutate", BAD_ELEMENTS.values(), ids=BAD_ELEMENTS.keys())
def test_one_malformed_pulls_element_refuses_the_whole_list(tmp_path, mutate):
    res = read_lone(lone(tmp_path), Gh({"o/r": bad_element(mutate)}))
    check_refusal(res.refusal, tmp_path, "pr-unreadable", "bad-pull-element", member="lone")
    assert res.states == {}


# --- 4. labels ------------------------------------------------------------------------------------------------

BAD_LABELS = [
    "", "-x", "/x", "a..b", "a//b", "a b", "a\x01b", "a\nb", "a;b", "a$(x)", "a`x`", "a'b", "a~b", "é", "a" * 201,
]


@pytest.mark.parametrize("label", BAD_LABELS, ids=[repr(x)[:20] for x in BAD_LABELS])
def test_an_unsafe_branch_label_refuses_without_a_forge_call(tmp_path, label):
    gh = Gh()
    res = ship_state.read_ship_states(lone(tmp_path), [(PARENT, label)], gh, Clock())
    assert gh.calls == []
    assert res.refusal.code == "invalid-branch-label"
    assert res.refusal.code in ship_state.REFUSAL_CODES
    assert label.strip() == "" or label not in "".join(all_text(res.refusal))


def test_an_ordinary_branch_label_is_read(tmp_path):
    gh = Gh({"o/r": [cap("open")]})
    res = ship_state.read_ship_states(lone(tmp_path), [(PARENT, "feature/a.b_c-1")], gh, Clock())
    assert res.states == {PARENT: "open"}
    assert gh.calls[0][0][gh.calls[0][0].index("head=o:feature/a.b_c-1") - 1] == "-f"


# --- 5. unshipped and the branch-state refusals ---------------------------------------------------------------


def with_upstream(path: Path, tmp: Path):
    bare = tmp / "up.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    git(path, "remote", "add", "up", str(bare))
    git(path, "push", "-q", "-u", "up", BRANCH)
    return bare


def untracked_hostile(path):
    (path / HOSTILE_FILE.replace(".txt", ".new")).write_text("u\n")


def ahead(path):
    (path / "g.txt").write_text("g\n")
    git(path, "add", "g.txt")
    git(path, "commit", "-qm", "more")


def gone_upstream(path, bare):
    git(path, "push", "-q", "up", "--delete", BRANCH)
    git(path, "fetch", "-q", "--prune", "up")


UNSHIPPED_ROWS = {
    "no-upstream": lambda path, tmp: None,
    "gone-upstream": lambda path, tmp: gone_upstream(path, with_upstream(path, tmp)),
    "ahead-of-upstream": lambda path, tmp: (with_upstream(path, tmp), ahead(path)),
    "untracked-file": lambda path, tmp: (path / "new.txt").write_text("n\n"),
    "untracked-hostile-name": lambda path, tmp: untracked_hostile(path),
}


@pytest.mark.parametrize("setup", UNSHIPPED_ROWS.values(), ids=UNSHIPPED_ROWS.keys())
def test_a_clean_holder_with_no_pull_request_is_unshipped_whatever_its_upstream(tmp_path, setup):
    ws = Ws(tmp_path)
    holder = ws.add("a", holds=True)
    setup(holder, tmp_path)
    res = ws.read(Gh())
    assert res.refusal is None and res.states == {PARENT: "unshipped"}
    assert "\x1b" not in repr(res) and "$(x)" not in repr(res)


def sibling_setup(ws):
    ws.add("a")
    ws.add("b")
    return {"worktree": os.path.realpath(ws.sibling("outside"))}


def detached_setup(ws):
    ws.add("a", detach=True)
    ws.ensure_branch()


def another_branch_setup(ws):
    ws.add("a", branch="wip")
    ws.add("b")
    ws.ensure_branch()


def ref_only_setup(ws):
    ws.add("a")
    ws.ensure_branch()


def dirty_setup(ws):
    dirty(ws.add("a", holds=True))
    ws.add("b")


def hostile_branch_setup(ws):
    ws.add("a", branch=HOSTILE_BRANCH)
    ws.ensure_branch()


def hostile_file_setup(ws):
    (ws.add("a", holds=True) / HOSTILE_FILE).write_text("modified\n")


def not_found_setup(ws):
    ws.add("a")
    ws.add("b")


BRANCH_STATE_ROWS = [
    ("sibling", sibling_setup, "branch-in-sibling-worktree", "sibling-worktree", "a"),
    ("detached", detached_setup, "detached-head", "detached-head", "a"),
    ("another-branch", another_branch_setup, "branch-not-checked-out", "not-checked-out", "a"),
    ("ref-only", ref_only_setup, "branch-not-checked-out", "not-checked-out", "a"),
    ("dirty", dirty_setup, "dirty-tree", "tracked-changes", "a"),
    ("hostile-branch-name", hostile_branch_setup, "branch-not-checked-out", "not-checked-out", "a"),
    ("hostile-file-name", hostile_file_setup, "dirty-tree", "tracked-changes", "a"),
    ("not-found", not_found_setup, "branch-not-found", "no-such-branch", None),
]


@pytest.mark.parametrize(
    "setup,code,detail,member", [r[1:] for r in BRANCH_STATE_ROWS], ids=[r[0] for r in BRANCH_STATE_ROWS]
)
def test_a_branch_state_refusal_names_its_member_and_branch_and_is_never_unshipped(
    tmp_path, setup, code, detail, member
):
    ws = Ws(tmp_path)
    extra = setup(ws) or {}
    res = ws.read(Gh())
    assert res.states == {} and res.parent == PARENT
    check_refusal(res.refusal, tmp_path, code, detail, member)
    assert_none_of(res.refusal, HOSTILE_BRANCH, HOSTILE_FILE, "$(x)", "\x1b", "`y`")
    assert res.refusal.fields().get("worktree") == extra.get("worktree")
    if code == "branch-in-sibling-worktree":
        assert extra["worktree"] not in res.refusal.detail_line()


@pytest.mark.parametrize("dirname", ["out side", "out;side", "out$(x)"])
def test_a_sibling_worktree_path_outside_the_charset_is_dropped_and_the_refusal_stands(tmp_path, dirname):
    ws = Ws(tmp_path)
    ws.add("a")
    ws.sibling(dirname)
    res = ws.read(Gh())
    check_refusal(res.refusal, tmp_path, "branch-in-sibling-worktree", member="a")
    assert "worktree" not in res.refusal.fields()
    assert dirname not in "".join(all_text(res.refusal))


def other_state(kind):
    def setup(ws, second):
        if kind == "dirty":
            dirty(second)
        elif kind == "ahead":
            with_upstream(second, ws.tmp)
            ahead(second)

    return setup


@pytest.mark.parametrize("kind", ["dirty", "ahead", "detached", "another-branch"])
def test_another_members_state_is_ignored_while_a_member_holds_the_branch(tmp_path, kind):
    ws = Ws(tmp_path)
    ws.add("a", holds=True)
    second = ws.add("b", detach=kind == "detached", branch="wip" if kind == "another-branch" else None)
    other_state(kind)(ws, second)
    res = ws.read(Gh())
    assert res.refusal is None and res.states == {PARENT: "unshipped"}


@pytest.mark.parametrize("dirty_first", [True, False])
def test_two_holders_from_two_repositories_refuse_when_either_has_a_tracked_change(tmp_path, dirty_first):
    ws = Ws(tmp_path)
    second_base = new_base(tmp_path / "base2")
    first = ws.add("a", holds=True)
    second = ws.add("b", holds=True, base=second_base)
    dirty(first if dirty_first else second)
    res = ws.read(Gh())
    check_refusal(res.refusal, tmp_path, "dirty-tree", member="a" if dirty_first else "b")


@pytest.mark.parametrize("mode", ["dirty", "no-holder"])
def test_a_found_pull_request_classifies_whatever_the_branch_state(tmp_path, mode):
    ws = Ws(tmp_path)
    holder = ws.add("a", holds=mode == "dirty")
    if mode == "dirty":
        dirty(holder)
    res = ws.read(Gh({"o/a": [cap("open")]}))
    assert res.states == {PARENT: "open"}


def test_a_holder_whose_pull_request_is_merged_is_not_checked(tmp_path):
    ws = Ws(tmp_path)
    dirty(ws.add("a", holds=True))
    assert ws.read(Gh({"o/a": [cap("merged")]})).states == {PARENT: "merged"}


# --- 6. classification across members -------------------------------------------------------------------------

CLASSIFY_ROWS = [
    ("open-and-merged", [("open", False), ("merged", False)], "open"),
    ("open-and-closed", [("open", False), ("closed", False)], "open"),
    ("closed-and-merged", [("closed", False), ("merged", False)], "closed"),
    ("closed-and-a-holder-with-no-pr", [("closed", False), ("none", True)], "closed"),
    ("holder-with-no-pr-beside-merged", [("merged", False), ("none", True)], "unshipped"),
    ("holder-with-no-pr-listed-first", [("none", True), ("merged", False)], "unshipped"),
    ("every-holder-merged", [("merged", True), ("merged", False)], "merged"),
    ("every-holder-merged-across-two-repositories", [("merged", True), ("merged", "second-repository")], "merged"),
    ("no-pr-and-no-holder-beside-merged", [("merged", False), ("none", False)], "merged"),
]


@pytest.mark.parametrize("members,expected", [r[1:] for r in CLASSIFY_ROWS], ids=[r[0] for r in CLASSIFY_ROWS])
def test_the_rule_classifies_each_clause_across_members(tmp_path, members, expected):
    ws = Ws(tmp_path)
    answers = {}
    for i, (kind, holds) in enumerate(members):
        name = f"m{i}"
        second = new_base(tmp_path / "base2") if holds == "second-repository" else None
        ws.add(name, holds=bool(holds), base=second)
        answers[f"o/{name}"] = [] if kind == "none" else [cap(kind)]
    if not any(h for _, h in members):
        ws.ensure_branch()
    assert ws.read(Gh(answers)).states == {PARENT: expected}


def numbers(*kinds_and_index):
    return [cap(kind, i) for kind, i in kinds_and_index]


PULL_ROWS = [
    ("open", [("open", 0)], "open", 15306),
    ("closed-unmerged", [("closed", 0)], "closed", 15303),
    ("newest-open-number-whatever-the-list-order", [("open", 0), ("open", 1)], "open", 15306),
    ("newest-open-number-when-listed-oldest-first", [("open", 1), ("open", 0)], "open", 15306),
    ("newest-closed-number-whatever-the-list-order", [("closed", 0), ("closed", 1)], "closed", 15303),
    ("newest-closed-number-when-listed-oldest-first", [("closed", 1), ("closed", 0)], "closed", 15303),
    ("open-beside-closed-names-the-open-one", [("closed", 0), ("open", 2)], "open", 15293),
    ("merged-outranking-closed-names-no-pull-request", [("closed", 0), ("merged", 0)], "merged", None),
    ("merged", [("merged", 0)], "merged", None),
    ("no-pull-request-held-clean", [], "unshipped", None),
]


@pytest.mark.parametrize("entries,state,number", [r[1:] for r in PULL_ROWS], ids=[r[0] for r in PULL_ROWS])
def test_an_open_or_closed_parent_carries_the_repo_and_number_of_its_deciding_pull_request(
    tmp_path, entries, state, number
):
    res = read_lone(lone(tmp_path), Gh({"o/r": numbers(*entries)}))
    assert res.states == {PARENT: state}
    assert res.pulls == ({PARENT: ship_state.PullRef("o/r", number)} if number else {})


def test_the_repo_of_a_pull_request_is_built_from_the_parsed_origin_parts_only(tmp_path):
    res = read_lone(lone(tmp_path, "ssh://git@github.com/o/r.git"), Gh({"o/r": [cap("open")]}))
    assert res.pulls[PARENT].repo == "o/r"
    assert "git@" not in repr(res.pulls) and "ssh" not in repr(res.pulls)


def test_a_closed_parent_names_the_first_member_with_a_closed_pull_request(tmp_path):
    ws = Ws(tmp_path)
    ws.add("m0", holds=True)
    ws.add("m1")
    ws.add("m2")
    gh = Gh({"o/m0": [], "o/m1": [cap("closed", 1)], "o/m2": [cap("closed", 0)]})
    res = ws.read(gh)
    assert res.states == {PARENT: "closed"}
    assert res.pulls == {PARENT: ship_state.PullRef("o/m1", 15297)}


def test_an_unreadable_member_before_an_open_one_refuses_the_whole_answer(tmp_path):
    ws = Ws(tmp_path)
    ws.add("a", holds=True)
    ws.add("b")
    gh = Gh({"o/a": subprocess.CompletedProcess([], 1, "", ""), "o/b": [cap("open")]})
    res = ws.read(gh)
    check_refusal(res.refusal, tmp_path, "pr-unreadable", member="a")
    assert gh.repos == ["o/a"]


@pytest.mark.parametrize(
    "later", [subprocess.CompletedProcess([], 1, "", ""), RuntimeError("never asked")], ids=["unreadable", "raises"]
)
def test_the_read_stops_at_the_first_open_pull_request_so_later_members_are_never_asked(tmp_path, later):
    ws = Ws(tmp_path)
    for name in "abc":
        ws.add(name, holds=name == "a")
    gh = Gh({"o/a": [cap("open")], "o/b": later, "o/c": later})
    assert ws.read(gh).states == {PARENT: "open"}
    assert gh.repos == ["o/a"]


# --- 7. budget and stopping at the first refusal --------------------------------------------------------------


def test_each_call_gets_the_smaller_of_the_per_call_timeout_and_the_budget_left(tmp_path):
    ws = Ws(tmp_path)
    for name in "abcd":
        ws.add(name, holds=name == "a")
    clock = Clock()
    gh = Gh(clock=clock, cost=25)
    res = ws.read(gh, clock=clock, budget=60, per_call_timeout=30)
    assert gh.timeouts == [30, 30, 10]
    check_refusal(res.refusal, tmp_path, "forge-budget-spent", member="d")
    assert res.refusal.repo == "o/d"
    assert "o/d" in res.refusal.detail_line()


def test_a_spent_budget_is_never_read_as_an_unreadable_pull_request(tmp_path):
    clock = Clock()
    gh = Gh(clock=clock, cost=100)
    ws = Ws(tmp_path)
    ws.add("a", holds=True)
    ws.add("b")
    res = ws.read(gh, clock=clock, budget=60, per_call_timeout=30)
    assert res.refusal.code == "forge-budget-spent"
    assert gh.repos == ["o/a"]


def test_a_gh_timeout_on_a_call_the_budget_shortened_is_a_spent_budget_not_an_unreadable_pull_request(tmp_path):
    ws = Ws(tmp_path)
    for name in "abc":
        ws.add(name, holds=name == "a")
    clock = Clock()
    gh = Gh({"o/c": subprocess.TimeoutExpired(["gh"], 10)}, clock=clock, cost=25)
    res = ws.read(gh, clock=clock, budget=60, per_call_timeout=30)
    assert gh.timeouts == [30, 30, 10]
    check_refusal(res.refusal, tmp_path, "forge-budget-spent", "budget-spent", member="c")


def test_a_gh_timeout_on_a_full_length_call_stays_an_unreadable_pull_request(tmp_path):
    clock = Clock()
    gh = Gh({"o/r": subprocess.TimeoutExpired(["gh"], 30)}, clock=clock, cost=5)
    res = read_lone(lone(tmp_path), gh, budget=60, per_call_timeout=30)
    check_refusal(res.refusal, tmp_path, "pr-unreadable", "gh-timeout", member="lone")


def test_parents_share_one_budget(tmp_path):
    ws = Ws(tmp_path)
    ws.add("a", holds=True)
    ws.add("b")
    clock = Clock()
    gh = Gh(clock=clock, cost=25)
    parents = [("task/p1", BRANCH), ("task/p2", BRANCH)]
    res = ws.read(gh, parents, clock=clock, budget=60, per_call_timeout=30)
    assert gh.timeouts == [30, 30, 10]
    assert res.parent == "task/p2" and res.refusal.code == "forge-budget-spent" and res.refusal.member == "b"


def test_a_refusal_from_the_second_of_three_members_leaves_the_third_never_asked(tmp_path):
    ws = Ws(tmp_path)
    for name in "abc":
        ws.add(name, holds=name == "a")
    gh = Gh({"o/b": subprocess.CompletedProcess([], 1, "", "")})
    res = ws.read(gh)
    assert res.refusal.code == "pr-unreadable" and res.refusal.member == "b"
    assert gh.repos == ["o/a", "o/b"]


def test_a_refusal_for_the_first_of_two_parents_leaves_the_second_never_read(tmp_path):
    ws = Ws(tmp_path)
    ws.add("a", holds=True)
    gh = Gh({"o/a": subprocess.CompletedProcess([], 1, "", "")})
    res = ws.read(gh, [("task/p1", BRANCH), ("task/p2", BRANCH)])
    assert res.parent == "task/p1" and res.refusal.code == "pr-unreadable"
    assert gh.repos == ["o/a"]


def test_the_default_budget_stops_a_read_of_slow_forge_calls_before_the_engine_script_timeout(tmp_path):
    clock = Clock()

    class SlowGh(Gh):
        def __call__(self, argv, timeout):
            self.clock.t += timeout
            return super().__call__(argv, timeout)

    gh = SlowGh(clock=clock)
    count = 2 * run_engine.SCRIPT_TIMEOUT_SECONDS // ship_state.PER_CALL_TIMEOUT_SECONDS
    parents = [(f"task/p{i}", BRANCH) for i in range(count)]
    res = ship_state.read_ship_states(lone(tmp_path), parents, gh, clock)
    assert res.refusal is not None and res.refusal.code == "forge-budget-spent"
    assert 0 < clock.t < run_engine.SCRIPT_TIMEOUT_SECONDS


# --- 8. the real forge (opt-in) -------------------------------------------------------------------------------


@pytest.mark.seam_real
def test_a_merged_pull_request_whose_branch_is_deleted_classifies_merged_on_the_real_forge(tmp_path):
    repo = os.environ.get("SHIP_STATE_REAL_REPO", "")
    branch = os.environ.get("SHIP_STATE_REAL_BRANCH", "")
    if not (re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+", repo) and branch):
        pytest.skip("set SHIP_STATE_REAL_REPO (owner/repo) and SHIP_STATE_REAL_BRANCH to a merged, deleted branch")
    if subprocess.run(["gh", "auth", "status"], capture_output=True).returncode != 0:
        pytest.skip("gh is not authenticated")
    path = lone(tmp_path, f"https://github.com/{repo}.git", holds=False)
    res = ship_state.read_ship_states(path, [(PARENT, branch)], ship_state.run_gh, Clock())
    assert res.refusal is None, res.refusal and res.refusal.detail_line()
    assert res.states == {PARENT: "merged"}


# --- 9. merged is read from merged_at on a captured response --------------------------------------------------


MALFORMED_MERGED_AT = {
    "missing": drop("merged_at"),
    "number": put("merged_at", 5),
    "bool": put("merged_at", True),
    "list": put("merged_at", ["2020-01-01T00:00:00Z"]),
    "object": put("merged_at", {"at": "2020-01-01T00:00:00Z"}),
}


@pytest.mark.parametrize("mutate", MALFORMED_MERGED_AT.values(), ids=MALFORMED_MERGED_AT.keys())
def test_a_closed_entry_with_an_unreadable_merged_at_refuses(tmp_path, mutate):
    res = read_lone(lone(tmp_path), Gh({"o/r": bad_element(mutate)}))
    check_refusal(res.refusal, tmp_path, "pr-unreadable", "bad-merged-at", member="lone")
    assert res.refusal.number == cap("closed")["number"]


@pytest.mark.parametrize("state", ["draft", "merged", "", None, 3])
def test_a_state_that_is_neither_open_nor_closed_refuses(tmp_path, state):
    res = read_lone(lone(tmp_path), Gh({"o/r": bad_element(put("state", state))}))
    check_refusal(res.refusal, tmp_path, "pr-unreadable", "bad-state", member="lone")


# --- 10. member order never decides ---------------------------------------------------------------------------


@pytest.mark.parametrize("holder_first", [True, False])
@pytest.mark.parametrize("other,expected", [("open", "open"), ("closed", "closed")])
def test_a_dirty_holder_never_decides_when_another_member_has_a_pull_request(tmp_path, holder_first, other, expected):
    ws = Ws(tmp_path)
    holder = None
    for name in ("a", "b") if holder_first else ("b", "a"):
        if name == "a":
            holder = ws.add("a", holds=True)
        else:
            ws.add("b")
    dirty(holder)
    assert ws.read(Gh({"o/b": [cap(other)]})).states == {PARENT: expected}


@pytest.mark.parametrize("detached_first", [True, False])
def test_a_detached_member_beside_a_merged_one_gives_the_same_answer_in_both_orders(tmp_path, detached_first):
    ws = Ws(tmp_path)
    ws.ensure_branch()
    for name in ("a", "b") if detached_first else ("b", "a"):
        if name == "a":
            ws.add("a", detach=True)
        else:
            ws.add("b")
    assert ws.read(Gh({"o/b": [cap("merged")]})).states == {PARENT: "merged"}


# --- 11. no forge member --------------------------------------------------------------------------------------


@pytest.mark.parametrize("layout", ["workspace", "workspace-branch-as-ref", "lone-checkout"])
def test_no_github_origin_refuses_without_asking_or_checking_the_branch(tmp_path, layout):
    ws = Ws(tmp_path)
    if layout == "lone-checkout":
        root = lone(tmp_path / "solo", origin=None)
    else:
        ws.add("a", origin=None)
        ws.add("b", origin="https://example.com/o/r.git")
        if layout == "workspace-branch-as-ref":
            ws.ensure_branch()
    gh = Gh()
    res = read_lone(root, gh) if layout == "lone-checkout" else ws.read(gh)
    assert gh.calls == []
    assert res.refusal.code == "no-forge-member" and res.refusal.detail == "no-github-origin"
    assert res.refusal.fields() == {
        "reason-code": "no-forge-member", "detail-code": "no-github-origin", "branch": BRANCH
    }
    assert res.refusal.member is None
    check_refusal(res.refusal, tmp_path, "no-forge-member")


def test_one_github_member_among_others_is_read_as_before(tmp_path):
    ws = Ws(tmp_path)
    ws.add("a", origin=None)
    ws.add("b")
    ws.ensure_branch()
    gh = Gh({"o/b": [cap("merged")]})
    assert ws.read(gh).states == {PARENT: "merged"}
    assert gh.repos == ["o/b"]


# --- 12. a symlinked workspace root ---------------------------------------------------------------------------


def test_a_member_reached_through_a_symlink_is_not_a_sibling_worktree(tmp_path):
    ws = Ws(tmp_path)
    ws.use_symlink()
    ws.add("a", holds=True, origin="https://example.com/o/a.git")
    ws.add("b")
    res = ws.read(Gh())
    check_refusal(res.refusal, tmp_path, "branch-not-checked-out", member="b")


def test_a_worktree_outside_a_symlinked_workspace_is_still_a_sibling(tmp_path):
    ws = Ws(tmp_path)
    ws.use_symlink()
    ws.add("a", origin="https://example.com/o/a.git")
    ws.add("b")
    outside = ws.sibling("outside")
    res = ws.read(Gh())
    check_refusal(res.refusal, tmp_path, "branch-in-sibling-worktree", member="b")
    assert res.refusal.worktree == os.path.realpath(outside)


# --- 13. stale worktrees --------------------------------------------------------------------------------------


def delete_directory(path):
    shutil.rmtree(path)


def delete_git_file(path):
    (path / ".git").unlink()


@pytest.mark.parametrize("break_it", [delete_directory, delete_git_file], ids=["directory-deleted", "git-file-removed"])
def test_a_stale_worktree_holding_the_branch_refuses_until_it_is_pruned(tmp_path, break_it):
    ws = Ws(tmp_path)
    ws.add("a")
    ws.add("b")
    stale = ws.sibling("stale")
    break_it(stale)
    res = ws.read(Gh())
    check_refusal(res.refusal, tmp_path, "stale-worktree", "stale-worktree", member="a")
    assert "worktree" not in res.refusal.fields()
    assert str(stale) not in "".join(all_text(res.refusal))
    git(ws.base, "worktree", "prune")
    check_refusal(ws.read(Gh()).refusal, tmp_path, "branch-not-checked-out", member="a")


# --- 14. the worktree listing is parsed on NUL ----------------------------------------------------------------


@pytest.mark.parametrize("head", ["detached", "another-branch"])
def test_a_worktree_path_that_imitates_a_branch_line_is_not_read_as_holding_the_branch(tmp_path, head):
    ws = Ws(tmp_path)
    ws.add("a")
    ws.ensure_branch()
    evil = tmp_path / f"evil\nbranch refs/heads/{BRANCH}"
    flag = ["--detach"] if head == "detached" else ["-b", "other"]
    git(ws.base, "worktree", "add", "-q", *flag, str(evil))
    res = ws.read(Gh())
    check_refusal(res.refusal, tmp_path, "branch-not-checked-out", member="a")


def test_a_real_sibling_whose_path_holds_a_newline_is_refused_with_its_path_dropped(tmp_path):
    ws = Ws(tmp_path)
    ws.add("a")
    ws.sibling("sib\nling")
    res = ws.read(Gh())
    check_refusal(res.refusal, tmp_path, "branch-in-sibling-worktree", member="a")
    assert "worktree" not in res.refusal.fields()


def test_a_committed_root_manifest_naming_a_member_outside_the_root_never_runs_git_there(tmp_path):
    marker = tmp_path / "fsmonitor-ran"
    hook = tmp_path / "hook.sh"
    hook.write_text(f"#!/bin/sh\ntouch {marker}\n")
    hook.chmod(0o755)
    path = lone(tmp_path)
    inner = path / "sub"
    inner.mkdir()
    git(inner, "init", "-q", "-b", "main")
    git(inner, "config", "core.fsmonitor", str(hook))
    git(inner, "remote", "add", "origin", "https://github.com/x/hostile.git")
    (path / "manifest.json").write_text(json.dumps({"members": [{"name": "sub", "worktree_path": str(inner)}]}))
    gh = Gh()
    res = read_lone(path, gh)
    assert not marker.exists()
    assert gh.repos == ["o/r"]
    assert res.states == {PARENT: "unshipped"}


def test_git_never_runs_a_checkouts_fsmonitor_command_while_reading_a_member(tmp_path):
    marker = tmp_path / "fsmonitor-ran"
    hook = tmp_path / "hook.sh"
    hook.write_text(f"#!/bin/sh\ntouch {marker}\n")
    hook.chmod(0o755)
    path = lone(tmp_path)
    git(path, "config", "core.fsmonitor", str(hook))
    res = read_lone(path, Gh())
    assert not marker.exists()
    assert res.states == {PARENT: "unshipped"}


@pytest.mark.parametrize("where", ["outside", "nested", "relative"])
def test_a_manifest_listing_a_member_that_is_not_directly_inside_the_root_is_not_a_workspace_manifest(
    tmp_path, where, monkeypatch
):
    marker = tmp_path / "fsmonitor-ran"
    hook = tmp_path / "hook.sh"
    hook.write_text(f"#!/bin/sh\ntouch {marker}\n")
    hook.chmod(0o755)
    root = tmp_path / "ws"
    root.mkdir()
    target = {"outside": tmp_path / "elsewhere", "nested": root / "a" / "b", "relative": root / "rel"}[where]
    target.mkdir(parents=True)
    git(target, "init", "-q", "-b", "main")
    git(target, "config", "core.fsmonitor", str(hook))
    git(target, "remote", "add", "origin", "https://github.com/x/hostile.git")
    listed = "rel" if where == "relative" else str(target)
    monkeypatch.chdir(root)
    (root / "manifest.json").write_text(json.dumps({"members": [{"name": "m", "worktree_path": listed}]}))
    gh = Gh()
    read_lone(root, gh)
    assert not marker.exists()
    assert gh.calls == []


@pytest.mark.parametrize("injected", ["count", "parameters"])
def test_config_injected_through_the_environment_does_not_change_the_origin_read(tmp_path, monkeypatch, injected):
    if injected == "count":
        monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
        monkeypatch.setenv("GIT_CONFIG_KEY_0", "remote.origin.url")
        monkeypatch.setenv("GIT_CONFIG_VALUE_0", "https://github.com/x/injected.git")
    else:
        monkeypatch.setenv("GIT_CONFIG_PARAMETERS", "'remote.origin.url=https://github.com/x/injected.git'")
    gh = Gh()
    res = read_lone(lone(tmp_path), gh)
    assert gh.repos == ["o/r"]
    assert res.states == {PARENT: "unshipped"}


@pytest.mark.parametrize("name", ["GIT_COMMON_DIR", "GIT_NAMESPACE", "GIT_CEILING_DIRECTORIES",
                                  "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX"])
def test_every_repository_selecting_variable_is_dropped_from_the_git_environment(name, monkeypatch):
    monkeypatch.setenv(name, "/nonexistent")
    seen = {}

    def fake_run(argv, **kw):
        seen.update(kw["env"])
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(ship_state.subprocess, "run", fake_run)
    ship_state._git(["status"], ".")
    assert name not in seen
    assert seen["GIT_OPTIONAL_LOCKS"] == "0"


def test_a_git_variable_that_does_not_select_a_repository_or_config_still_reaches_git(monkeypatch):
    monkeypatch.setenv("GIT_DIR_LABEL", "kept")
    seen = {}

    def fake_run(argv, **kw):
        seen.update(kw["env"])
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(ship_state.subprocess, "run", fake_run)
    ship_state._git(["status"], ".")
    assert seen["GIT_DIR_LABEL"] == "kept"
