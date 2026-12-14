"""followup_sweep.py: `list` says which ready specs have unchecked follow-ups, where to check them and why the
others are skipped; `apply` writes one spec's verdicts once and prints what it did; `summary` closes the
sweep. Driven through the in-process lore runner over throwaway vaults. The seam file runs the script as a
subprocess."""

from __future__ import annotations

import importlib.util
import io
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from _lore_runner import LoreRunner
from test_found_work import fw, restored_followups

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


@pytest.mark.parametrize("args,expected", [((), {"skip": "nothing-to-check"}), (("--recheck",), {"parent": "task/p"})])
def test_a_spec_whose_open_entries_the_checker_kept_is_listed_to_check_only_with_recheck(
    lore, tmp_path, capsys, args, expected
):
    root = workspace(tmp_path, {"one": ["src/a.py"]})
    add_spec(lore, "alpha", "s", spec_body(entry_md(1, verdict="keep")))
    add_parent(lore, "alpha", "p", "s")

    _, lines, _ = run_list(lore, root, capsys, *args)

    assert expected.items() <= lines[0].items()


def test_recheck_never_lists_an_entry_the_operator_kept_or_one_awaiting_the_operator(lore, tmp_path, capsys):
    root = workspace(tmp_path, {"one": ["src/a.py"]})
    add_spec(lore, "alpha", "s", spec_body(entry_md(1, verdict="kept by operator"),
                                           entry_md(2, verdict="drop: checker chk-0a1b2c3d: a duplicate")))
    add_parent(lore, "alpha", "p", "s")

    _, lines, _ = run_list(lore, root, capsys, "--recheck")

    assert lines[0]["skip"] == "nothing-to-check"


def test_a_restored_entry_is_not_something_to_check_so_its_path_does_not_pick_a_repository(
    lore, tmp_path, capsys
):
    followups = restored_followups(tmp_path / "restore", capsys)
    root = workspace(tmp_path, {"one": ["src/b.py", "src/c.py"], "two": ["unchecked.py"]})
    add_spec(lore, "alpha", "s", spec_body(followups, entry_md(9, where=("unchecked.py",))))
    add_parent(lore, "alpha", "p", "s")

    _, lines, _ = run_list(lore, root, capsys)

    assert lines[0]["repository"] == str(root / "two")


def test_a_spec_whose_only_open_entry_is_a_restored_one_has_nothing_to_check(lore, tmp_path, capsys):
    followups = restored_followups(tmp_path / "restore", capsys)
    root = workspace(tmp_path, {"one": ["src/b.py", "src/c.py"]})
    add_spec(lore, "alpha", "s", spec_body(followups))
    add_parent(lore, "alpha", "p", "s")

    _, lines, _ = run_list(lore, root, capsys)

    assert lines == [{"spec": "spec/s", "vault": "alpha", "skip": "nothing-to-check"}]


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
    ids=[
        "total-above-what-pages-return",
        "showing-disagrees-with-hits",
        "empty-page-before-total",
        "truncated-last-page",
    ],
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


def test_a_spec_whose_slice_parent_search_is_unreadable_is_skipped_and_the_others_are_still_listed(
    lore, tmp_path, capsys
):
    root = workspace(tmp_path, {"repo": ["src/a.py"]})
    add_spec(lore, "alpha", "broken", spec_body(entry_md(1)))
    add_spec(lore, "alpha", "fine", spec_body(entry_md(1)))
    add_parent(lore, "alpha", "p", "fine")
    lore.inject(lambda a, stdin: a[:1] == ["search"] and any("related-spec:broken" in x for x in a), returncode=0,
                stdout=json.dumps({"hits": [], "showing": 0, "offset": 0, "total": 3, "stale": False,
                                   "config_stale": False, "truncated": False}))

    code, lines, err = run_list(lore, root, capsys)

    assert code == 0, err
    assert by_spec(lines)["spec/broken"] == {"spec": "spec/broken", "vault": "alpha", "skip": "slice-parent-unreadable"}
    assert by_spec(lines)["spec/fine"]["parent"] == "task/p"


def test_a_spec_whose_slice_parent_hit_is_not_a_task_in_its_vault_is_skipped_and_the_others_are_still_listed(
    lore, tmp_path, capsys
):
    root = workspace(tmp_path, {"repo": ["src/a.py"]})
    add_spec(lore, "alpha", "broken", spec_body(entry_md(1)))
    add_spec(lore, "alpha", "fine", spec_body(entry_md(1)))
    add_parent(lore, "alpha", "bad", "broken")
    add_parent(lore, "alpha", "p", "fine")
    query = "kind:task related-spec:broken has:label.craft.slice-parent"
    reply = json.loads(setup(lore, ["search", "--json", query]).stdout)
    reply["hits"][0]["id"] = reply["hits"][0]["id"].replace("/task/", "/note/")
    lore.inject(lambda a, stdin: a[:1] == ["search"] and any("related-spec:broken" in x for x in a), returncode=0,
                stdout=json.dumps(reply))

    code, lines, err = run_list(lore, root, capsys)

    assert code == 0, err
    assert by_spec(lines)["spec/broken"] == {"spec": "spec/broken", "vault": "alpha", "skip": "slice-parent-unreadable"}
    assert by_spec(lines)["spec/fine"]["parent"] == "task/p"


@pytest.mark.parametrize(
    "failure",
    [dict(raises=subprocess.TimeoutExpired("lore", 1)), dict(raises=FileNotFoundError("lore")),
     dict(returncode=1, stderr="boom")],
    ids=["timeout", "lore-missing", "lore-failed"],
)
def test_a_spec_whose_slice_parent_cannot_be_read_is_skipped_and_the_others_are_still_listed(
    lore, tmp_path, capsys, failure
):
    root = workspace(tmp_path, {"repo": ["src/a.py"]})
    add_spec(lore, "alpha", "broken", spec_body(entry_md(1)))
    add_spec(lore, "alpha", "fine", spec_body(entry_md(1)))
    add_parent(lore, "alpha", "bad-parent", "broken")
    add_parent(lore, "alpha", "p", "fine")
    lore.inject(["record", "show", "task/bad-parent"], **failure)

    code, lines, err = run_list(lore, root, capsys)

    assert code == 0, err
    assert by_spec(lines)["spec/broken"] == {"spec": "spec/broken", "vault": "alpha", "skip": "slice-parent-unreadable"}
    assert by_spec(lines)["spec/fine"]["parent"] == "task/p"


@pytest.mark.parametrize(
    "failure",
    [dict(raises=subprocess.TimeoutExpired("lore", 1)), dict(raises=FileNotFoundError("lore"))],
    ids=["timeout", "lore-missing"],
)
def test_a_spec_asked_for_whose_lookup_fails_is_skipped_unreadable_not_an_internal_error(
    lore, tmp_path, capsys, failure
):
    root = workspace(tmp_path, {"repo": ["src/a.py"]})
    lore.inject(["record", "show", "spec/absent"], **failure)

    code, lines, err = run_list(lore, root, capsys, "--spec", "spec/absent")

    assert (code, lines) == (0, [{"spec": "spec/absent", "skip": "spec-unreadable"}]), err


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


def test_a_spec_asked_for_that_has_no_open_entry_says_so(lore, tmp_path, capsys):
    root = workspace(tmp_path, {"repo": ["src/a.py"]})
    add_spec(lore, "alpha", "done-with", spec_body(entry_md(1, status="dropped: moot")))

    code, lines, _ = run_list(lore, root, capsys, "--spec", "spec/done-with")

    assert (code, lines) == (0, [{"spec": "spec/done-with", "vault": "alpha", "skip": "no-open-entries"}])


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


# --- apply and summary -------------------------------------------------------------------------------

RUN = "chk-0a1b2c3d"
SECURITY_TEXT = "security finding " + chr(0x2014) + " see location"
INVISIBLES = [chr(0x200B), chr(0x202E), chr(0x2066)]


def row(entry, kind="keep", reason=None, merge_into=None, code=None, security=False, held=False, run=RUN):
    return {"id": entry, "kind": kind, "reason": reason, "reason_code": code, "merge_into": merge_into,
            "severity": None, "run_id": run, "security": security, "held": held}


def spec_state(lore):
    n = len(lore.calls)
    done = lore(["record", "show", "spec/s", "--vault", "alpha", "--json"])
    del lore.calls[n:]
    return json.loads(done.stdout)


def entries_of(lore):
    import followups
    return {e.id: e for e in followups.parse_followups(spec_state(lore)["body"])}


def edit_spec(lore, body):
    setup(lore, ["record", "update", "spec/s", "--vault", "alpha", "--base", spec_state(lore)["revision"]], body)


def updates(lore):
    return [argv for argv, _ in lore.calls if argv[:2] == ["record", "update"]]


class Sweep:
    """One spec's apply directory inside a sweep directory, after check-files has read the spec."""

    def __init__(self, lore, tmp_path, body, number=1, check_args=()):
        add_spec(lore, "alpha", "s", body)
        self.lore, self.sweep = lore, tmp_path / "sweep"
        self.dir = self.sweep / str(number)
        self.dir.mkdir(parents=True)
        self.number = number
        import contextlib
        import found_work
        with contextlib.redirect_stdout(io.StringIO()):
            assert found_work.main(["check-files", "--spec", "spec/s", "--vault", "alpha", "--dir", str(self.dir),
                                    *check_args],
                                   runner=lore) == 0

    def rows(self, *rows):
        (self.dir / "rows.json").write_text("".join(json.dumps(r) + "\n" for r in rows))

    def apply(self, capsys, *extra, runner=None):
        argv = ["apply", "--spec", "spec/s", "--vault", "alpha", "--parent", "task/p", "--dir", str(self.dir), *extra]
        code = sweep.main(argv, runner=runner or self.lore)
        out = capsys.readouterr()
        return code, out.out, out.err

    def result(self):
        return json.loads((self.sweep / f"result-{self.number}.json").read_text())


def five(*, held_verdict=None):
    return spec_body(*(entry_md(n) for n in range(1, 5)), entry_md(5, verdict=held_verdict))


def test_a_spec_with_a_keep_a_drop_and_a_merge_is_written_in_one_update_with_all_three_verdicts(lore, tmp_path, capsys):
    s = Sweep(lore, tmp_path, five())
    s.rows(row("F1"), row("F2", "drop", "obsolete"), row("F3", "merge", "same as F4", merge_into="F4"))
    lore.calls.clear()

    code, out, err = s.apply(capsys)

    assert code == 0, err
    assert len(updates(lore)) == 1
    now = entries_of(lore)
    assert now["F1"].verdicts and now["F1"].status_kind == "open"
    assert now["F2"].status_kind == "dropped"
    assert now["F3"].status_kind == "dropped" and now["F3"].verdicts
    assert out.splitlines()[-1] == "status: written"


def test_a_recheck_sweep_drops_an_entry_the_checker_kept_on_an_earlier_pass(lore, tmp_path, capsys):
    s = Sweep(lore, tmp_path, spec_body(entry_md(1, verdict="keep")), check_args=("--recheck",))
    s.rows(row("F1", "drop", reason="nowhere: nobody would act on it in the next few weeks"))

    code, out, err = s.apply(capsys)

    assert code == 0, err
    assert entries_of(lore)["F1"].status_kind == "dropped"


def test_a_spec_changed_after_it_was_read_is_written_on_the_retry_with_only_the_rows_still_valid(
    lore, tmp_path, capsys
):
    s = Sweep(lore, tmp_path, five())
    s.rows(row("F1", "drop", "obsolete"), row("F2", "drop", "stale"))
    body = spec_state(lore)["body"]
    f2 = entry_md(2)
    assert f2 in body
    edit_spec(lore, body.replace(f2, entry_md(2, verdict="keep")) + "\n" + entry_md(6))
    lore.calls.clear()

    code, out, err = s.apply(capsys)

    assert code == 0, (err, out)
    assert len(updates(lore)) == 1
    now = entries_of(lore)
    assert now["F1"].status_kind == "dropped"
    assert now["F2"].status_kind == "open" and len(now["F2"].verdicts) == 1
    assert "F6" in now
    assert out.splitlines()[-1] == "status: written"


def test_a_retry_with_no_row_still_valid_writes_nothing_and_reports_none_of_the_original_drops(
    lore, tmp_path, capsys
):
    s = Sweep(lore, tmp_path, five())
    s.rows(row("F1", "drop", "obsolete"), row("F2", "drop", "stale"))
    body = spec_state(lore)["body"]
    kept = body.replace(entry_md(1), entry_md(1, verdict="keep")).replace(entry_md(2), entry_md(2, verdict="keep"))
    edit_spec(lore, kept)
    lore.calls.clear()

    code, out, err = s.apply(capsys)

    assert code == 0, (err, out)
    assert updates(lore) == []
    assert out.splitlines()[-1] == "status: nothing-written"
    assert "obsolete" not in out and "stale" not in out
    assert s.result()["status"] == "nothing-written"
    assert s.result()["run_ids"] == []


def test_an_entry_closed_by_someone_else_after_it_was_read_is_left_out_of_the_retry_that_writes_the_rest(
    lore, tmp_path, capsys
):
    s = Sweep(lore, tmp_path, five())
    s.rows(row("F1", "drop", "obsolete"), row("F2", "drop", "stale"))
    edit_spec(lore, spec_state(lore)["body"].replace(entry_md(2), entry_md(2, status="dropped: nowhere: moot")))
    lore.calls.clear()

    code, out, err = s.apply(capsys)

    assert code == 0, (err, out)
    assert len(updates(lore)) == 1
    now = entries_of(lore)
    assert now["F1"].status_kind == "dropped" and now["F1"].verdicts
    assert now["F2"].status_kind == "dropped" and not now["F2"].verdicts
    assert out.splitlines()[-1] == "status: written"


class ChangesBeforeEveryRead:
    """A runner that edits the spec just before every read of it, so no revision a caller holds is current."""

    def __init__(self, lore):
        self.lore, self.edits = lore, 0

    def __call__(self, argv, stdin=None):
        if argv[:3] == ["record", "show", "spec/s"]:
            self.edits += 1
            body = spec_state(self.lore)["body"]
            edit_spec(self.lore, body + f"\n<!-- change {self.edits} -->\n")
        return self.lore(argv, stdin)


def test_a_write_that_landed_is_reported_written_when_only_its_result_line_could_not_be_logged(
    lore, tmp_path, capsys
):
    s = Sweep(lore, tmp_path, five())
    s.rows(row("F1", "drop", "obsolete"), row("F2"))
    lore.inject(["session", "candidate", "--kind", "found-work-result"], returncode=1, stderr="boom")
    lore.calls.clear()

    code, out, err = s.apply(capsys)

    assert code == 2
    assert len(updates(lore)) == 1
    assert entries_of(lore)["F1"].status_kind == "dropped"
    assert out.splitlines()[-1] == "status: written"
    assert s.result()["status"] == "written"
    assert s.result()["unchecked"] == 0


def test_a_write_that_failed_is_left_unchecked_even_when_its_result_line_could_not_be_logged_either(
    lore, tmp_path, capsys
):
    s = Sweep(lore, tmp_path, five())
    s.rows(row("F1", "drop", "obsolete"))
    lore.inject(["record", "update"], returncode=1, stderr="boom")
    lore.inject(["session", "candidate", "--kind", "found-work-result"], returncode=1, stderr="boom")

    code, out, err = s.apply(capsys)

    assert code == 2
    assert entries_of(lore)["F1"].status_kind == "open"
    assert out.splitlines()[-1] == "status: left-unchecked write-failed"


def test_a_write_that_landed_is_reported_written_when_the_read_back_that_confirms_it_failed(lore, tmp_path, capsys):
    s = Sweep(lore, tmp_path, five())
    s.rows(row("F1", "drop", "obsolete"), row("F2"))
    lore.inject(
        lambda a, stdin: a[:3] == ["record", "show", "spec/s"]
        and any(call[:2] == ["record", "update"] for call, _ in lore.calls),
        returncode=1, stderr="boom", times=1,
    )

    code, out, err = s.apply(capsys)

    assert code == 3
    assert entries_of(lore)["F1"].status_kind == "dropped"
    assert out.splitlines()[-1] == "status: written"
    assert "readback-failed" in out and "did not go through" not in out
    assert s.result()["status"] == "written"
    assert s.result()["unchecked"] == 0


def test_a_result_file_that_cannot_be_saved_after_a_landed_write_still_prints_the_block_and_exits_2(
    lore, tmp_path, capsys
):
    s = Sweep(lore, tmp_path, five())
    s.rows(row("F1", "drop", "obsolete"))
    (s.sweep / "result-1.json").mkdir()

    code, out, err = s.apply(capsys)

    assert code == 2
    assert entries_of(lore)["F1"].status_kind == "dropped"
    assert "F1 dropped" in out and out.splitlines()[-1] == "status: written"
    assert "result file was not saved" in out
    assert "internal-error" not in err


def test_a_failure_code_is_read_from_the_end_of_a_result_line_never_from_a_title_echoed_in_it():
    text = (
        "found-work-result: failed | parent: task/p | finding: Tidy | record: spec/s#F1 | reason-code: write-failed\n"
        "found-work-result: written | parent: task/p | finding: Tidy reason-code: index-stale | record: spec/s#F2"
        " | reason-code: none"
    )

    assert sweep._failure_code(3, text) == "write-failed"


def test_a_decision_line_that_could_not_be_logged_leaves_the_spec_unchecked_and_writes_nothing(
    lore, tmp_path, capsys
):
    s = Sweep(lore, tmp_path, five())
    s.rows(row("F1", "drop", "obsolete"))
    lore.inject(["session", "candidate", "--kind", "found-work"], returncode=1, stderr="boom")
    lore.calls.clear()

    code, out, err = s.apply(capsys)

    assert code == 2
    assert updates(lore) == []
    assert out.splitlines()[-1] == "status: left-unchecked capture-failed"
    assert s.result()["unchecked"] == s.result()["sent"] == 1


def test_a_spec_that_changes_again_on_the_retry_is_left_as_it_is_and_reported_left_unchecked(lore, tmp_path, capsys):
    s = Sweep(lore, tmp_path, five())
    s.rows(row("F1", "drop", "obsolete"))
    changer = ChangesBeforeEveryRead(lore)
    lore.calls.clear()

    code, out, err = s.apply(capsys, runner=changer)

    assert code == 1
    assert out.splitlines()[-1] == "status: left-unchecked stale-base"
    assert updates(lore) == []
    assert f"<!-- change {changer.edits} -->" in spec_state(lore)["body"]
    assert entries_of(lore)["F1"].status_kind == "open"
    assert s.result()["status"] == "left-unchecked"


def test_a_spec_left_unchecked_counts_every_item_it_sent_toward_the_summary_warning(lore, tmp_path, capsys):
    s = Sweep(lore, tmp_path, five())
    s.rows(row("F1", "drop", "obsolete"), row("F2", "drop", "stale"))
    changer = ChangesBeforeEveryRead(lore)
    assert s.apply(capsys, runner=changer)[0] == 1
    assert s.result()["status"] == "left-unchecked"
    write_result(s.sweep, 2, sent=1, unchecked=0, block="BLOCK-CLEAN")

    code, out, err = run_summary(s.sweep, capsys)

    assert code == 0, err
    assert out.splitlines()[0] == "Warning: 2 of 3 items sent to the checker came back unchecked."


def test_a_security_entry_the_checker_drops_without_holding_it_is_listed_with_the_drops(lore, tmp_path, capsys):
    s = Sweep(lore, tmp_path, five())
    s.rows(row("F1", "drop", SECURITY_TEXT, security=True, held=False))
    code, out, err = s.apply(capsys)
    assert code == 0, err
    heads = [line for line in out.splitlines() if line and not line.startswith(" ") and line.endswith(":")]
    assert any(h.startswith("Checker drops") for h in heads)
    assert not any(h.startswith("Awaiting") for h in heads)


def test_the_block_lists_drops_with_their_run_id_held_entries_awaiting_the_operator_and_unchecked_entries(
    lore, tmp_path, capsys
):
    s = Sweep(lore, tmp_path, five())
    s.rows(
        row("F1", "drop", "obsolete code"),
        row("F2", "drop", "covered by F4", held=True),
        row("F3", "drop", SECURITY_TEXT, security=True, held=True),
        row("F4", "merge", "same as F5", merge_into="F5"),
        row("F5", "unchecked", code="no-verdict"),
    )

    code, out, err = s.apply(capsys)

    assert code == 0, err
    sections = {}
    current = None
    for line in out.splitlines():
        if line and not line.startswith(" ") and line.endswith(":"):
            current = line
            sections[current] = []
        elif current and line.strip():
            sections[current].append(line.strip())
    drops = next(v for k, v in sections.items() if k.startswith("Checker drops"))
    awaiting = next(v for k, v in sections.items() if k.startswith("Awaiting"))
    unchecked = next(v for k, v in sections.items() if k.startswith("Unchecked"))
    assert any("F1" in d and RUN in d and "obsolete code" in d for d in drops)
    assert any("F4" in d and "merged into F5" in d and RUN in d for d in drops)
    assert any("F2" in a and "covered by F4" in a for a in awaiting)
    assert any("F3" in a and SECURITY_TEXT in a for a in awaiting)
    assert not any("F3" in d or "F2" in d for d in drops)
    assert any("F5" in u and "no-verdict" in u for u in unchecked)
    assert out.splitlines()[0] == "spec/s"


def test_a_merge_into_an_entry_another_row_drops_is_listed_unchecked_with_its_shape(lore, tmp_path, capsys):
    s = Sweep(lore, tmp_path, five())
    s.rows(row("F1", "drop", "obsolete"), row("F2", "merge", "same as F1", merge_into="F1"))

    code, out, err = s.apply(capsys)

    assert code == 0, err
    assert any(line.strip().startswith("F2") and "bad-merge-target (retired by another row)" in line
               for line in out.splitlines())
    assert entries_of(lore)["F2"].status_kind == "open" and not entries_of(lore)["F2"].verdicts


@pytest.mark.parametrize("flags", [(), ("--dry-run",)], ids=["written", "dry-run"])
def test_a_merge_row_the_checker_script_turned_unchecked_keeps_its_unsafe_shape_in_the_block(
    lore, tmp_path, capsys, flags
):
    import found_work

    s = Sweep(lore, tmp_path, five())
    reply = '```json\n{"verdicts": [{"id": "F2", "verdict": "merge", "reason": "same", "merge_into": "F2"}]}\n```'
    rows = found_work.read_verdicts([{"id": "F2"}], {f"F{n}" for n in range(1, 6)}, reply, RUN)
    s.rows(*rows)

    code, out, err = s.apply(capsys, *flags)

    assert code == 0, err
    assert any(line.strip().startswith("F2") and "bad-merge-target (itself)" in line for line in out.splitlines())


def test_a_reason_with_zero_width_and_bidi_characters_prints_neutralized(lore, tmp_path, capsys):
    s = Sweep(lore, tmp_path, five())
    s.rows(row("F1", "drop", "stale" + INVISIBLES[0] + "code " + INVISIBLES[1] + "removed" + INVISIBLES[2]))

    code, out, err = s.apply(capsys)

    assert code == 0, err
    assert "stale code removed" in out
    assert not any(ch in out for ch in INVISIBLES)


def test_a_dry_run_prints_the_block_and_leaves_the_spec_byte_identical(lore, tmp_path, capsys):
    s = Sweep(lore, tmp_path, five())
    s.rows(row("F1", "drop", "obsolete code"), row("F2"))
    before = spec_state(lore)
    lore.calls.clear()

    code, out, err = s.apply(capsys, "--dry-run")

    assert code == 0, err
    assert "F1" in out and "obsolete code" in out and RUN in out
    assert out.splitlines()[-1] == "status: nothing-written"
    assert out.splitlines()[1] == "Dry run: the spec was not changed; the checker run was still logged to the session."
    assert updates(lore) == []
    assert spec_state(lore) == before


def test_the_summary_after_a_dry_run_prints_the_spec_block_and_the_warning(lore, tmp_path, capsys):
    s = Sweep(lore, tmp_path, five())
    s.rows(row("F1", "drop", "obsolete code"), row("F2", "unchecked", code="no-verdict"),
           row("F3", "unchecked", code="no-verdict"))
    assert s.apply(capsys, "--dry-run")[0] == 0

    code, out, err = run_summary(s.sweep, capsys)

    assert code == 0, err
    assert out.splitlines()[0] == "Warning: 2 of 3 items sent to the checker came back unchecked."
    assert "F1" in out and "obsolete code" in out and RUN in out
    assert not any(ln.startswith("Checker runs") for ln in out.splitlines())


@pytest.mark.parametrize("breakage", ["rows-symlink", "read-symlink", "dir-symlink", "read-names-another-spec"])
def test_an_input_that_is_a_symlink_or_names_another_spec_is_refused_and_nothing_is_written(
    lore, tmp_path, capsys, breakage
):
    s = Sweep(lore, tmp_path, five())
    s.rows(row("F1", "drop", "obsolete"))
    if breakage == "rows-symlink":
        real = tmp_path / "real-rows.json"
        (s.dir / "rows.json").rename(real)
        (s.dir / "rows.json").symlink_to(real)
    elif breakage == "read-symlink":
        real = tmp_path / "real-read.json"
        (s.dir / "read.json").rename(real)
        (s.dir / "read.json").symlink_to(real)
    elif breakage == "dir-symlink":
        link = tmp_path / "sweep" / "2"
        link.symlink_to(s.dir)
        s.dir, s.number = link, 2
    else:
        read = json.loads((s.dir / "read.json").read_text())
        (s.dir / "read.json").write_text(json.dumps({**read, "spec": "spec/other"}))
    before = spec_state(lore)
    lore.calls.clear()

    code, out, err = s.apply(capsys)

    assert code == 1 and "reason-code: malformed-input" in err
    assert updates(lore) == [] and spec_state(lore) == before
    assert not list((tmp_path / "sweep").glob("result-*.json"))


@pytest.mark.parametrize(
    "name",
    [chr(0xB2), chr(0x663), "7x"],
    ids=["superscript-two", "arabic-indic-three", "digit-then-letter"],
)
def test_a_directory_not_named_by_ascii_digits_alone_is_refused_and_nothing_is_written(lore, tmp_path, capsys, name):
    s = Sweep(lore, tmp_path, five())
    s.rows(row("F1", "drop", "obsolete"))
    renamed = s.sweep / name
    s.dir.rename(renamed)
    s.dir = renamed
    before = spec_state(lore)
    lore.calls.clear()

    code, out, err = s.apply(capsys)

    assert code == 1 and "reason-code: malformed-input" in err
    assert updates(lore) == [] and spec_state(lore) == before
    assert not list(s.sweep.glob("result-*.json"))


@pytest.mark.parametrize("file_name", ["rows.json", "read.json"])
@pytest.mark.parametrize("state", ["missing", "not-json"])
def test_an_unreadable_rows_or_read_file_writes_nothing_and_exits_with_a_reason_code(
    lore, tmp_path, capsys, file_name, state
):
    s = Sweep(lore, tmp_path, five())
    s.rows(row("F1", "drop", "obsolete"))
    target = s.dir / file_name
    target.unlink() if state == "missing" else target.write_text("{not json")
    before = spec_state(lore)
    lore.calls.clear()

    code, out, err = s.apply(capsys)

    assert code == 1 and "reason-code: malformed-input" in err
    assert updates(lore) == [] and spec_state(lore) == before


@pytest.mark.parametrize("flag,value", [("--vault", "a b"), ("--parent", "task/../x"), ("--spec", "spec/a b"),
                                        ("--session-id", "a b")])
def test_an_argument_that_is_not_a_plain_name_is_refused_before_anything_is_read(lore, tmp_path, capsys, flag, value):
    s = Sweep(lore, tmp_path, five())
    s.rows(row("F1", "drop", "obsolete"))
    argv = {"--spec": "spec/s", "--vault": "alpha", "--parent": "task/p", "--dir": str(s.dir), flag: value}
    lore.calls.clear()

    code = sweep.main(["apply", *(a for k, v in argv.items() for a in (k, v))], runner=lore)

    assert code == 1 and "reason-code:" in capsys.readouterr().err
    assert lore.calls == []


def write_result(
    sweep_dir, n, *, sent, unchecked, run_ids=(RUN,), status="written", reason_code=None, block="spec/s", vault="alpha"
):
    (sweep_dir / f"result-{n}.json").write_text(json.dumps({
        "spec": f"spec/s{n}", "vault": vault, "status": status, "reason_code": reason_code,
        "sent": sent, "unchecked": unchecked,
        "run_ids": list(run_ids), "block": block,
    }))


def run_summary(sweep_dir, capsys):
    code = sweep.main(["summary", "--dir", str(sweep_dir)])
    out = capsys.readouterr()
    return code, out.out, out.err


@pytest.mark.parametrize("sent,unchecked,warned", [(4, 2, False), (4, 3, True), (3, 2, True), (1, 0, False)])
def test_the_summary_warns_first_only_when_more_than_half_the_items_sent_came_back_unchecked(
    tmp_path, capsys, sent, unchecked, warned
):
    sweep_dir = tmp_path / "sweep"
    sweep_dir.mkdir()
    write_result(sweep_dir, 1, sent=sent, unchecked=unchecked, block="BLOCK-ONE")

    code, out, err = run_summary(sweep_dir, capsys)

    assert code == 0, err
    lines = out.splitlines()
    assert (lines[0] == f"Warning: {unchecked} of {sent} items sent to the checker came back unchecked.") == warned
    assert ("Warning:" in out) == warned
    assert "BLOCK-ONE" in out


def test_the_summary_lists_each_skip_and_left_unchecked_spec_with_its_next_step_and_every_run_id(tmp_path, capsys):
    sweep_dir = tmp_path / "sweep"
    sweep_dir.mkdir()
    write_result(sweep_dir, 1, sent=2, unchecked=0, run_ids=("chk-00000001",))
    write_result(sweep_dir, 2, sent=1, unchecked=0, run_ids=("chk-00000001", "chk-00000002"), status="left-unchecked",
                 reason_code="stale-base", block="spec/s2")
    (sweep_dir / "listing.jsonl").write_text("\n".join(json.dumps(x) for x in (
        {"spec": "spec/s1", "vault": "alpha", "parent": "task/p", "repository": "/ws/repo"},
        {"spec": "spec/elsewhere", "vault": "alpha", "skip": "no-repository"},
        {"spec": "spec/both", "vault": "alpha", "skip": "several-repositories", "repositories": ["/ws/a", "/ws/b"]},
        {"spec": "spec/bare", "vault": "alpha", "skip": "no-slice-parent"},
        {"spec": "spec/lost-parent", "vault": "alpha", "skip": "slice-parent-unreadable"},
    )) + "\n")

    code, out, err = run_summary(sweep_dir, capsys)

    assert code == 0, err
    text = out.splitlines()
    assert any(ln.startswith("spec/lost-parent") and "slice parent" in ln and "read the spec" not in ln for ln in text)
    assert any(ln.startswith("spec/elsewhere") and "run the sweep from the workspace that holds its repository" in ln
               for ln in text)
    assert any(ln.startswith("spec/both") and "/ws/a" in ln and "/ws/b" in ln for ln in text)
    assert any(ln.startswith("spec/bare") and "slice" in ln for ln in text)
    assert any(ln.startswith("spec/s2") and "stale-base" in ln and "run the sweep again" in ln for ln in text)
    assert "chk-00000001" in out and "chk-00000002" in out
    assert out.count("chk-00000001") == 1


def test_the_report_pointer_and_the_sweep_line_each_name_a_skill_that_exists(tmp_path, capsys):
    sweep_dir = tmp_path / "sweep"
    sweep_dir.mkdir()
    write_result(sweep_dir, 1, sent=1, unchecked=0)

    code, out, err = run_summary(sweep_dir, capsys)

    assert code == 0, err
    skills = _SCRIPTS.parent / "skills"
    sweep_line = next((ln for ln in out.splitlines() if ln.startswith("Checker runs") and RUN in ln), "")
    for label, line in (("report pointer", fw.ENTRY_CHECKER_DROPS_POINTER), ("sweep line", sweep_line)):
        named = re.findall(r"/craft:([a-z][a-z0-9-]*)", line)
        assert named, f"the {label} names no /craft: skill: {line!r}"
        assert all((skills / name / "SKILL.md").is_file() for name in named), (label, named)


def test_the_summary_names_a_spec_to_check_that_never_wrote_a_result_with_what_to_do_next(tmp_path, capsys):
    sweep_dir = tmp_path / "sweep"
    sweep_dir.mkdir()
    write_result(sweep_dir, 1, sent=1, unchecked=0)
    (sweep_dir / "listing.jsonl").write_text("\n".join(json.dumps(x) for x in (
        {"spec": "spec/s1", "vault": "alpha", "parent": "task/p", "repository": "/ws/repo"},
        {"spec": "spec/lost", "vault": "alpha", "parent": "task/q", "repository": "/ws/repo"},
    )) + "\n")

    code, out, err = run_summary(sweep_dir, capsys)

    assert code == 0, err
    lines = out.splitlines()
    assert "Not checked:" in lines
    assert any(ln.startswith("spec/lost") and "no result" in ln and "run the sweep again" in ln for ln in lines)
    assert not any(ln.startswith("spec/s1") and "no result" in ln for ln in lines)


def test_the_summary_names_a_spec_with_no_result_when_a_same_named_spec_in_another_vault_has_one(tmp_path, capsys):
    sweep_dir = tmp_path / "sweep"
    sweep_dir.mkdir()
    write_result(sweep_dir, 1, sent=1, unchecked=0, vault="alpha")
    (sweep_dir / "listing.jsonl").write_text("\n".join(json.dumps(x) for x in (
        {"spec": "spec/s1", "vault": "alpha", "parent": "task/p", "repository": "/ws/repo"},
        {"spec": "spec/s1", "vault": "beta", "parent": "task/q", "repository": "/ws/repo"},
    )) + "\n")

    code, out, err = run_summary(sweep_dir, capsys)

    assert code == 0, err
    missing = [ln for ln in out.splitlines() if "no result" in ln]
    assert len(missing) == 1 and missing[0].startswith("spec/s1 in beta")


def test_the_summary_of_a_sweep_directory_with_an_unreadable_result_fails_with_a_reason_code(tmp_path, capsys):
    sweep_dir = tmp_path / "sweep"
    sweep_dir.mkdir()
    (sweep_dir / "result-1.json").write_text("{not json")

    code, out, err = run_summary(sweep_dir, capsys)

    assert code == 2 and out == "" and "reason-code: malformed-input" in err


def test_the_summary_prints_the_block_apply_wrote_for_a_spec(lore, tmp_path, capsys):
    s = Sweep(lore, tmp_path, five())
    s.rows(row("F1", "drop", "obsolete code"))
    assert s.apply(capsys)[0] == 0
    assert s.result()["vault"] == "alpha"

    code, out, err = run_summary(s.sweep, capsys)

    assert code == 0, err
    assert "F1" in out and "obsolete code" in out and RUN in out
