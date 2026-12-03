"""followup_sweep.py list: which ready specs have unchecked follow-ups, where to check them, and why the
others are skipped. Driven through the in-process lore runner over throwaway vaults. The seam file runs the
script as a subprocess."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

from _lore_runner import LoreRunner

_SCRIPTS = Path(__file__).resolve().parents[1] / "plugins" / "craft" / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

_spec = importlib.util.spec_from_file_location("followup_sweep_under_test", _SCRIPTS / "followup_sweep.py")
sweep = importlib.util.module_from_spec(_spec)
sys.modules["followup_sweep_under_test"] = sweep
_spec.loader.exec_module(sweep)


def entry_md(n, where=("src/a.py",), verdict=None, status="open"):
    text = (
        f"- **F{n}.** Tidy the parser {n}\n"
        f"  - status: {status}\n"
        "  - what: it is slow\n"
        f"  - where: {', '.join(f'`{w}`' for w in where)}\n"
        "  - found: while building\n"
    )
    return text + (f"  - verdict: {verdict}\n" if verdict else "")


def spec_body(*entries):
    return "# Spec\n\nintro\n\n## Follow-ups\n\n" + "\n".join(entries)


def setup(lore, argv, stdin=None):
    """A fixture-building lore call: real, asserted, and kept out of `lore.calls`."""
    n = len(lore.calls)
    done = lore(argv, stdin)
    del lore.calls[n:]
    assert done.returncode == 0, done.stderr
    return done


def add_spec(lore, vault, name, body, status="ready"):
    setup(lore, ["record", "create", "--kind", "spec", "--title", name, "--status", status, "--vault", vault], body)


def add_parent(lore, vault, name, spec, status="done"):
    setup(lore, ["record", "create", "--kind", "task", "--title", name, "--status", status, "--vault", vault,
                 "--label", "craft/slice-parent=", "--related", f"spec={spec}"], "# Parent\n")


def set_updated_at(lore, vault, task, stamp):
    """Make lore report `stamp` as the update time of `task/<task>`, keeping the rest of the real reply."""
    argv = ["record", "show", f"task/{task}", "--vault", vault, "--json"]
    doc = json.loads(setup(lore, argv).stdout)
    doc["sidecar"]["updated-at"] = stamp
    lore.inject(lambda a, stdin: a[:2] == ["record", "show"] and a[2] == f"task/{task}", returncode=0,
                stdout=json.dumps(doc))


def workspace(tmp_path, repos):
    """A workspace root holding one git work tree per `repos` key, each with the listed files."""
    root = tmp_path / "ws"
    for name, files in repos.items():
        repo = root / name
        (repo / ".git").mkdir(parents=True)
        for f in files:
            (repo / f).parent.mkdir(parents=True, exist_ok=True)
            (repo / f).write_text("x\n")
    root.mkdir(exist_ok=True)
    return root


def run_list(lore, root, capsys, *args):
    code = sweep.main(["list", "--root", str(root), *args], runner=lore)
    out = capsys.readouterr()
    return code, [json.loads(line) for line in out.out.splitlines()], out.err


def by_spec(lines):
    return {line["spec"]: line for line in lines}


@pytest.fixture
def lore(tmp_path):
    return LoreRunner(tmp_path / "lore", vaults=("alpha", "beta"))


def test_every_ready_spec_with_an_open_entry_is_listed_to_check_or_skipped_with_its_reason(lore, tmp_path, capsys):
    root = workspace(tmp_path, {"repo": ["src/a.py"]})
    add_spec(lore, "alpha", "in-alpha", spec_body(entry_md(1)))
    add_spec(lore, "beta", "in-beta", spec_body(entry_md(1)))
    add_spec(lore, "alpha", "all-checked", spec_body(entry_md(1, verdict="keep")))
    add_spec(lore, "alpha", "still-a-draft", spec_body(entry_md(1)), status="draft")
    add_spec(lore, "alpha", "no-open-entry", spec_body(entry_md(1, status="dropped: moot")))
    add_parent(lore, "alpha", "first-slice", "in-alpha")
    add_parent(lore, "beta", "second-slice", "in-beta")

    code, lines, _ = run_list(lore, root, capsys)

    assert code == 0
    assert by_spec(lines) == {
        "spec/in-alpha": {"spec": "spec/in-alpha", "vault": "alpha", "parent": "task/first-slice",
                          "repository": str(root / "repo")},
        "spec/in-beta": {"spec": "spec/in-beta", "vault": "beta", "parent": "task/second-slice",
                         "repository": str(root / "repo")},
        "spec/all-checked": {"spec": "spec/all-checked", "vault": "alpha", "skip": "nothing-to-check"},
    }


def test_a_spec_whose_unchecked_path_exists_in_one_repository_is_checked_against_it(lore, tmp_path, capsys):
    root = workspace(tmp_path, {"one": ["src/a.py"], "two": ["other.py"]})
    add_spec(lore, "alpha", "s", spec_body(entry_md(1, where=("src/a.py",))))
    add_parent(lore, "alpha", "p", "s")

    _, lines, _ = run_list(lore, root, capsys)

    assert lines[0]["repository"] == str(root / "one")


def test_a_spec_with_no_unchecked_path_in_any_repository_is_skipped_no_repository(lore, tmp_path, capsys):
    root = workspace(tmp_path, {"one": ["other.py"]})
    add_spec(lore, "alpha", "s", spec_body(entry_md(1, where=("src/a.py",))))
    add_parent(lore, "alpha", "p", "s")

    _, lines, _ = run_list(lore, root, capsys)

    assert lines == [{"spec": "spec/s", "vault": "alpha", "skip": "no-repository"}]


def test_a_path_that_exists_only_for_an_entry_that_already_has_a_verdict_does_not_pick_a_repository(
    lore, tmp_path, capsys
):
    root = workspace(tmp_path, {"one": ["checked.py"], "two": ["unchecked.py"]})
    add_spec(lore, "alpha", "s", spec_body(entry_md(1, where=("checked.py",), verdict="keep"),
                                           entry_md(2, where=("unchecked.py",))))
    add_parent(lore, "alpha", "p", "s")

    _, lines, _ = run_list(lore, root, capsys)

    assert lines[0]["repository"] == str(root / "two")


def test_a_spec_whose_paths_exist_in_two_repositories_is_skipped_naming_both(lore, tmp_path, capsys):
    root = workspace(tmp_path, {"one": ["src/a.py"], "two": ["src/b.py"], "three": ["x.py"]})
    add_spec(lore, "alpha", "s", spec_body(entry_md(1, where=("src/a.py",)), entry_md(2, where=("src/b.py",))))
    add_parent(lore, "alpha", "p", "s")

    _, lines, _ = run_list(lore, root, capsys)

    assert lines == [{"spec": "spec/s", "vault": "alpha", "skip": "several-repositories",
                      "repositories": [str(root / "one"), str(root / "two")]}]


def test_a_root_that_is_itself_a_work_tree_is_the_only_repository(lore, tmp_path, capsys):
    root = workspace(tmp_path, {"nested": ["src/a.py"]})
    (root / ".git").mkdir()
    (root / "src").mkdir()
    (root / "src" / "a.py").write_text("x\n")
    add_spec(lore, "alpha", "s", spec_body(entry_md(1, where=("src/a.py",))))
    add_parent(lore, "alpha", "p", "s")

    _, lines, _ = run_list(lore, root, capsys)

    assert lines[0]["repository"] == str(root)


def test_a_child_of_the_root_that_is_a_symlink_is_not_a_repository(lore, tmp_path, capsys):
    outside = tmp_path / "elsewhere"
    (outside / ".git").mkdir(parents=True)
    (outside / "src").mkdir()
    (outside / "src" / "a.py").write_text("x\n")
    root = workspace(tmp_path, {})
    (root / "linked").symlink_to(outside)
    add_spec(lore, "alpha", "s", spec_body(entry_md(1, where=("src/a.py",))))
    add_parent(lore, "alpha", "p", "s")

    _, lines, _ = run_list(lore, root, capsys)

    assert lines == [{"spec": "spec/s", "vault": "alpha", "skip": "no-repository"}]


def test_a_path_through_a_symlink_that_leaves_the_repository_resolves_nowhere(lore, tmp_path, capsys):
    root = workspace(tmp_path, {"repo": ["keep.py"]})
    secret = tmp_path / "secret"
    secret.mkdir()
    (secret / "a.py").write_text("x\n")
    (root / "repo" / "link").symlink_to(secret)
    add_spec(lore, "alpha", "s", spec_body(entry_md(1, where=("link/a.py",))))
    add_parent(lore, "alpha", "p", "s")

    _, lines, _ = run_list(lore, root, capsys)

    assert lines == [{"spec": "spec/s", "vault": "alpha", "skip": "no-repository"}]


@pytest.mark.parametrize(
    ("paths", "matched"),
    [
        (["src/a.py:12"], ["repo"]),
        (["src/a.py:12-20"], ["repo"]),
        (["../outside.py"], []),
        (["src/../src/a.py"], []),
        (["<repo>/src/a.py"], []),
        (["src/../../outside.py"], []),
        (["/etc/hostname"], []),
        ([""], []),
    ],
)
def test_a_path_matches_a_repository_by_its_file_and_never_by_a_dot_dot_or_absolute_path(tmp_path, paths, matched):
    root = workspace(tmp_path, {"repo": ["src/a.py"]})
    (tmp_path / "ws" / "outside.py").write_text("x\n")

    paths = [p.replace("<repo>", str(root / "repo")) for p in paths]

    found = sweep.matching_repositories(paths, [root / "repo"])

    assert [p.name for p in found] == matched


def test_the_most_recently_updated_slice_parent_is_named_whatever_its_status(lore, tmp_path, capsys):
    root = workspace(tmp_path, {"repo": ["src/a.py"]})
    add_spec(lore, "alpha", "s", spec_body(entry_md(1)))
    add_parent(lore, "alpha", "old-done", "s", status="done")
    add_parent(lore, "alpha", "new-live", "s", status="in-progress")
    add_parent(lore, "alpha", "newer-dropped-but-oldest-touch", "s", status="dropped")
    set_updated_at(lore, "alpha", "old-done", "2026-01-01T00:00:00Z")
    set_updated_at(lore, "alpha", "new-live", "2026-03-01T00:00:00Z")
    set_updated_at(lore, "alpha", "newer-dropped-but-oldest-touch", "2026-02-01T00:00:00Z")

    _, lines, _ = run_list(lore, root, capsys)

    assert lines[0]["parent"] == "task/new-live"


def test_a_slice_parent_of_another_spec_is_not_this_specs_parent(lore, tmp_path, capsys):
    root = workspace(tmp_path, {"repo": ["src/a.py"]})
    add_spec(lore, "alpha", "s", spec_body(entry_md(1)))
    add_spec(lore, "alpha", "other", spec_body(entry_md(1, status="dropped: moot")))
    add_parent(lore, "alpha", "theirs", "other")
    theirs = setup(lore, ["search", "--json", "kind:task related-spec:other has:label.craft.slice-parent"]).stdout
    lore.inject(["search", "--json", "--limit", str(sweep.PAGE_SIZE), "--offset", "0",
                 "kind:task related-spec:s has:label.craft.slice-parent"], returncode=0, stdout=theirs)

    _, lines, _ = run_list(lore, root, capsys)

    assert lines == [{"spec": "spec/s", "vault": "alpha", "skip": "no-slice-parent"}]


def test_every_ready_spec_is_listed_when_the_search_takes_several_pages(lore, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(sweep, "PAGE_SIZE", 2)
    root = workspace(tmp_path, {"repo": ["src/a.py"]})
    for n in range(5):
        add_spec(lore, "alpha" if n % 2 else "beta", f"s{n}", spec_body(entry_md(1)))
        add_parent(lore, "alpha" if n % 2 else "beta", f"p{n}", f"s{n}")

    code, lines, _ = run_list(lore, root, capsys)

    assert code == 0
    assert sorted(line["spec"] for line in lines) == [f"spec/s{n}" for n in range(5)]
    assert not any("skip" in line for line in lines)


def test_the_newest_slice_parent_is_found_when_the_parent_search_takes_several_pages(
    lore, tmp_path, capsys, monkeypatch
):
    monkeypatch.setattr(sweep, "PAGE_SIZE", 1)
    root = workspace(tmp_path, {"repo": ["src/a.py"]})
    add_spec(lore, "alpha", "s", spec_body(entry_md(1)))
    for n, stamp in enumerate(("2026-01-01T00:00:00Z", "2026-02-01T00:00:00Z", "2026-03-01T00:00:00Z")):
        add_parent(lore, "alpha", f"p{n}", "s")
        set_updated_at(lore, "alpha", f"p{n}", stamp)

    _, lines, _ = run_list(lore, root, capsys)

    assert lines[0]["parent"] == "task/p2"


def _search_reply(lore, **changes):
    real = json.loads(setup(lore, ["search", "--json", "kind:spec status:ready"]).stdout)
    return json.dumps({**real, **changes})


@pytest.mark.parametrize(
    "changes",
    [{"total": 9}, {"showing": 5}, {"hits": []}, {"truncated": True}],
    ids=["total-above-what-pages-return", "showing-disagrees-with-hits", "empty-page-before-total", "truncated-last-page"],
)
def test_a_search_page_whose_counts_disagree_exits_with_a_reason_code_and_lists_nothing(
    lore, tmp_path, capsys, changes
):
    root = workspace(tmp_path, {"repo": ["src/a.py"]})
    add_spec(lore, "alpha", "s", spec_body(entry_md(1)))
    lore.inject(lambda a, stdin: a[:1] == ["search"] and "kind:spec status:ready" in a, returncode=0,
                stdout=_search_reply(lore, **changes), times=1)

    code, lines, err = run_list(lore, root, capsys)

    assert (code, lines) == (2, [])
    assert "reason-code: search-unreadable" in err


def test_a_stale_search_index_exits_with_a_reason_code(lore, tmp_path, capsys):
    root = workspace(tmp_path, {"repo": ["src/a.py"]})
    add_spec(lore, "alpha", "s", spec_body(entry_md(1)))
    lore.inject(lambda a, stdin: a[:1] == ["search"], returncode=0, stdout=_search_reply(lore, stale=True))

    code, lines, err = run_list(lore, root, capsys)

    assert (code, lines) == (2, [])
    assert "reason-code: index-stale" in err


def test_a_slice_parent_search_whose_counts_disagree_exits_instead_of_listing_part_of_the_set(
    lore, tmp_path, capsys
):
    root = workspace(tmp_path, {"repo": ["src/a.py"]})
    add_spec(lore, "alpha", "s", spec_body(entry_md(1)))
    add_parent(lore, "alpha", "p", "s")
    lore.inject(lambda a, stdin: a[:1] == ["search"] and any("has:label" in x for x in a), returncode=0,
                stdout=json.dumps({"hits": [], "showing": 0, "offset": 0, "total": 3, "stale": False,
                                   "config_stale": False, "truncated": False}))

    code, lines, err = run_list(lore, root, capsys)

    assert (code, lines) == (2, [])
    assert "reason-code: search-unreadable" in err


@pytest.mark.parametrize(
    ("injected", "code"),
    [
        (dict(returncode=1, stderr="boom"), "lore-failed"),
        (dict(raises=FileNotFoundError("lore")), "lore-missing"),
        (dict(raises=subprocess.TimeoutExpired("lore", 1)), "timeout"),
    ],
)
def test_a_lore_failure_on_the_listing_exits_with_its_reason_code(lore, tmp_path, capsys, injected, code):
    root = workspace(tmp_path, {"repo": ["src/a.py"]})
    lore.inject(["search"], **injected)

    exit_code, lines, err = run_list(lore, root, capsys)

    assert (exit_code, lines) == (2, [])
    assert f"reason-code: {code}" in err


def test_a_search_hit_in_a_vault_lore_does_not_list_exits_with_a_reason_code(lore, tmp_path, capsys):
    root = workspace(tmp_path, {"repo": ["src/a.py"]})
    add_spec(lore, "alpha", "s", spec_body(entry_md(1)))
    reply = json.loads(_search_reply(lore))
    reply["hits"][0]["vault"] = "/nowhere/else"
    lore.inject(["search"], returncode=0, stdout=json.dumps(reply))

    code, lines, err = run_list(lore, root, capsys)

    assert (code, lines) == (2, [])
    assert "reason-code: unknown-vault" in err


def test_one_spec_can_be_listed_alone(lore, tmp_path, capsys):
    root = workspace(tmp_path, {"repo": ["src/a.py"]})
    add_spec(lore, "alpha", "wanted", spec_body(entry_md(1)))
    add_spec(lore, "beta", "other", spec_body(entry_md(1)))
    add_parent(lore, "alpha", "p", "wanted")

    code, lines, _ = run_list(lore, root, capsys, "--spec", "spec/wanted")

    assert (code, [line["spec"] for line in lines]) == (0, ["spec/wanted"])


@pytest.mark.parametrize(
    ("status", "name", "why"),
    [("draft", "spec/drafty", "not-ready"), (None, "spec/absent", "not-found")],
)
def test_a_spec_asked_for_that_is_not_ready_or_not_there_says_why(lore, tmp_path, capsys, status, name, why):
    root = workspace(tmp_path, {"repo": ["src/a.py"]})
    if status:
        add_spec(lore, "alpha", "drafty", spec_body(entry_md(1)), status=status)

    code, lines, _ = run_list(lore, root, capsys, "--spec", name)

    assert (code, lines) == (0, [{"spec": name, "skip": why}])


def test_a_spec_in_a_read_only_vault_is_skipped_and_the_others_are_still_listed(lore, tmp_path, capsys):
    root = workspace(tmp_path, {"repo": ["src/a.py"]})
    add_spec(lore, "alpha", "writable", spec_body(entry_md(1)))
    add_spec(lore, "beta", "locked", spec_body(entry_md(1)))
    add_parent(lore, "alpha", "p", "writable")
    lore.write_config([("alpha", "default", lore.vault_path("alpha")), ("beta", "read-only", lore.vault_path("beta"))])

    code, lines, _ = run_list(lore, root, capsys)

    assert code == 0
    assert by_spec(lines)["spec/locked"] == {"spec": "spec/locked", "vault": "beta", "skip": "read-only-vault"}
    assert by_spec(lines)["spec/writable"]["parent"] == "task/p"


def test_a_vault_whose_scope_is_unrecognised_is_treated_as_read_only(lore, tmp_path, capsys):
    root = workspace(tmp_path, {"repo": ["src/a.py"]})
    add_spec(lore, "alpha", "s", spec_body(entry_md(1)))
    add_parent(lore, "alpha", "p", "s")
    real = json.loads(setup(lore, ["vault", "ls", "--json"]).stdout)
    for row in real:
        row["scope"] = "something-new"
    lore.inject(["vault", "ls"], returncode=0, stdout=json.dumps(real))

    _, lines, _ = run_list(lore, root, capsys)

    assert lines == [{"spec": "spec/s", "vault": "alpha", "skip": "read-only-vault"}]


def test_a_spec_that_cannot_be_read_is_skipped_and_the_others_are_still_listed(lore, tmp_path, capsys):
    root = workspace(tmp_path, {"repo": ["src/a.py"]})
    add_spec(lore, "alpha", "broken", "# Spec\n\n## Follow-ups\n\n- **F1.** no fields here\n")
    add_spec(lore, "alpha", "fine", spec_body(entry_md(1)))
    add_parent(lore, "alpha", "p", "fine")

    code, lines, _ = run_list(lore, root, capsys)

    assert code == 0
    assert by_spec(lines)["spec/broken"] == {"spec": "spec/broken", "vault": "alpha", "skip": "spec-unreadable"}
    assert by_spec(lines)["spec/fine"]["parent"] == "task/p"


def test_a_spec_name_outside_the_safe_shape_is_skipped_and_never_reaches_a_lore_command(lore, tmp_path, capsys):
    root = workspace(tmp_path, {"repo": ["src/a.py"]})
    add_spec(lore, "alpha", "fine", spec_body(entry_md(1)))
    add_parent(lore, "alpha", "p", "fine")
    reply = json.loads(_search_reply(lore))
    bad = dict(reply["hits"][0])
    bad["id"] = bad["id"].replace("/spec/fine", "/spec/--vault=x;rm")
    reply.update(hits=[reply["hits"][0], bad], showing=2, total=2)
    lore.inject(["search"], returncode=0, stdout=json.dumps(reply), times=1)

    code, lines, _ = run_list(lore, root, capsys)

    assert code == 0
    assert by_spec(lines)["spec/fine"]["parent"] == "task/p"
    assert [line["skip"] for line in lines if "skip" in line] == ["unsafe-id"]
    assert not any("rm" in " ".join(argv) for argv, _ in lore.calls)


def test_a_root_that_is_not_a_directory_exits_with_a_reason_code(lore, tmp_path, capsys):
    code, lines, err = run_list(lore, tmp_path / "missing", capsys)

    assert (code, lines) == (2, [])
    assert "reason-code: invalid-root" in err
