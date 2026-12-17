"""Tests for lessons.py, the lesson-corpus helper behind /cairn:consolidate.

Subcommands run in-process through `main(argv, lore=...)` against craft's in-process lore runner,
so every query is checked against what a real lore search returns.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

_SCRIPTS = Path(__file__).resolve().parents[1] / "plugins" / "cairn" / "scripts"
_CRAFT_TESTS = Path(__file__).resolve().parents[2] / "craft" / "tests"
_CRAFT_SCRIPTS = _CRAFT_TESTS.parent / "plugins" / "craft" / "scripts"
for _p in (_SCRIPTS, _CRAFT_TESTS, _CRAFT_SCRIPTS):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import _lore_runner  # noqa: E402
import lessons  # noqa: E402
import test_value  # noqa: E402
from _lore_runner import LoreRunner  # noqa: E402

lore_runner = _lore_runner.lore_runner  # fixture, bound under its own name so tests can request it

THIS_REPO = "acme/widgets"


def run(capsys, argv, **kw):
    code = lessons.main(argv, **kw)
    cap = capsys.readouterr()
    return code, cap.out, cap.err


def reason_codes(err):
    return re.findall(r"^reason-code: (\S+)$", err, re.MULTILINE)


def write_lesson(lore, title, repo=THIS_REPO, tier=None, dispatch="test-value", vault=None):
    argv = ["record", "create", "--kind", "lesson", "--title", title, "--status", "active"]
    argv += ["--label", f"craft/dispatch-lesson={dispatch}", "--label", f"craft/repo={repo}"]
    if tier:
        argv += ["--label", f"craft/test-value-lesson={tier}"]
    if vault:
        argv += ["--vault", vault]
    done = lore(argv, f"# body of {title}\n")
    assert done.returncode == 0, done.stderr


def searches(lore):
    return [argv for argv, _ in lore.calls if argv[:1] == ["search"]]


# --- query ---------------------------------------------------------------------------


def query(capsys, *argv):
    return run(capsys, ["query", *argv])


def test_query_prints_the_executor_corpus_query_exactly(capsys):
    rc, out, err = query(capsys, "--label", "executor")
    assert (rc, out) == (0, "kind:lesson label.craft.dispatch-lesson:executor\n")


def test_query_for_test_value_returns_this_repos_lessons_and_not_another_repos(capsys, lore_runner):
    write_lesson(lore_runner, "mine-recurring", tier="recurring")
    write_lesson(lore_runner, "mine-kept", tier="kept")
    write_lesson(lore_runner, "theirs", repo="acme/other", tier="recurring")
    write_lesson(lore_runner, "executor-note", dispatch="executor", tier="recurring")
    rc, out, err = query(capsys, "--label", "test-value", "--repo", THIS_REPO)
    assert rc == 0
    found = lore_runner(["search", out.strip()]).stdout
    assert "mine-recurring" in found and "mine-kept" in found
    assert "theirs" not in found and "executor-note" not in found


def test_query_refuses_test_value_without_a_repo(capsys):
    rc, out, err = query(capsys, "--label", "test-value")
    assert (rc, out, reason_codes(err)) == (2, "", ["repo-required"])


@pytest.mark.parametrize("label", ["Executor", "test value", 'exec"utor', "exec)OR(kind:x", ""])
def test_query_refuses_a_label_outside_the_safe_shape(capsys, label):
    rc, out, err = query(capsys, "--label", label)
    assert (rc, out, reason_codes(err)) == (2, "", ["unsafe-label"])
    assert label not in err or label == ""


@pytest.mark.parametrize("repo", ['a"b/c', "a b/c", "a)OR(kind:x/c", "acme/.."])
def test_query_refuses_a_hostile_repo(capsys, repo):
    rc, out, err = query(capsys, "--label", "test-value", "--repo", repo)
    assert (rc, out, reason_codes(err)) == (2, "", ["unsafe-repo"])


# --- repos ---------------------------------------------------------------------------


def repos(capsys, lore):
    return run(capsys, ["repos"], lore=lore)


def test_repos_counts_each_valid_repo_across_vaults_and_skips_a_hostile_label(capsys, tmp_path):

    lore = LoreRunner(tmp_path / "lore", vaults=("default", "team"))
    write_lesson(lore, "a-one", repo="acme/alpha", tier="kept")
    write_lesson(lore, "a-two", repo="acme/alpha", tier="recurring", vault="team")
    write_lesson(lore, "b-one", repo="acme/beta", tier="recurring")
    write_lesson(lore, "hostile", repo='x"/ OR kind:task', tier="recurring")
    write_lesson(lore, "executor-note", repo="acme/gamma", dispatch="executor")
    rc, out, err = repos(capsys, lore)
    assert (rc, out) == (0, "repo: acme/alpha 2\nrepo: acme/beta 1\nskipped: 1\n")
    assert "OR kind" not in out + err and reason_codes(err) == []


def test_repos_walks_every_page_of_the_corpus(capsys, lore_runner, monkeypatch):
    monkeypatch.setattr(lessons, "REPOS_PAGE_SIZE", 2)
    for i in range(5):
        write_lesson(lore_runner, f"lesson-{i}", repo="acme/alpha" if i < 3 else "acme/beta")
    rc, out, err = repos(capsys, lore_runner)
    assert (rc, out) == (0, "repo: acme/alpha 3\nrepo: acme/beta 2\nskipped: 0\n")
    assert len([a for a in searches(lore_runner) if "--offset" in a]) == 3


def test_repos_skips_a_hit_from_a_vault_that_is_not_configured(capsys, tmp_path):

    lore = LoreRunner(tmp_path / "lore", vaults=("default", "team"))
    write_lesson(lore, "mine", repo="acme/alpha")
    write_lesson(lore, "theirs", repo="acme/beta", vault="team")
    listing = lore(["vault", "ls"]).stdout
    kept = "".join(line + "\n" for line in listing.splitlines() if line.startswith("default"))
    lore.inject(["vault", "ls"], returncode=0, stdout=kept)
    rc, out, err = repos(capsys, lore)
    assert (rc, out) == (0, "repo: acme/alpha 1\nskipped: 1\n")


@pytest.mark.parametrize("failing", [["search"], ["vault", "ls"]])
def test_repos_reports_lore_failed_and_prints_no_repo_when_lore_fails(capsys, lore_runner, failing):
    write_lesson(lore_runner, "mine", repo="acme/alpha")
    lore_runner.inject(failing, returncode=1, stderr="boom")
    rc, out, err = repos(capsys, lore_runner)
    assert (rc, out, reason_codes(err)) == (2, "", ["lore-failed"])


@pytest.mark.parametrize("repo", [THIS_REPO, "acme/other"])
def test_the_test_value_corpus_is_the_one_review_loads_lessons_from(repo):
    """Consolidation walks the lessons craft's review loads, so its query is review's without the tier term."""
    assert lessons.lesson_query("test-value", repo) == test_value.lesson_query(repo)
