"""tier.py: the change's tier (trivial, normal or sensitive) from the files a diff touches, the repository's
sensitive-surfaces list and the tier the work stated when it was captured, run through its CLI on real git diffs and
a vault seeded through the in-process LoreRunner."""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest
from _lore_runner import LoreRunner
from trailhead.tests._git_support import hermetic_git_env  # noqa: F401  (fixture)

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import tier  # noqa: E402

TRAILHEAD_SURFACES = {
    "surfaces": [
        {"surface": "the lore vault write path", "paths": ["tools/lore/lore/write/**", "tools/lore/lore/sync.py"]},
        {"surface": "outpost credentials and the gateway", "paths": ["tools/outpost/**/gateway/*"]},
        {"surface": "anything that emails real users", "paths": []},
    ]
}
LEVR_SURFACES = {
    "surfaces": [
        {"surface": "authentication and sign-in", "paths": ["services/auth", "packages/step-up*"]},
        {"surface": "stored-data schemas", "paths": ["packages/*-schema"]},
        {"surface": "billing", "paths": ["scripts/stripe-*"]},
    ]
}


@pytest.fixture
def lore(tmp_path):
    return LoreRunner(tmp_path / "lore")


def git(repo, *args):
    done = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def commit(repo, files, message="change"):
    for path, text in files.items():
        target = repo / path
        if text is None:
            git(repo, "rm", "-q", path)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
        git(repo, "add", path)
    git(repo, "-c", "commit.gpgsign=false", "commit", "-qm", message)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path, hermetic_git_env):  # noqa: F811  (the imported fixture)
    path = tmp_path / "levr-platform"
    path.mkdir()
    git(path, "init", "-q", "-b", "main")
    commit(path, {"README.md": "x\n", "src/old_name.py": "".join(f"line {i}\n" for i in range(60))}, "init")
    return path


def seed(lore, repo_name, surfaces, raw=None):
    body = raw if raw is not None else "Where a mistake is costly.\n\n```json\n" + json.dumps(surfaces) + "\n```\n"
    done = lore(["record", "create", "--kind", "area", "--title", f"sensitive-surfaces-{repo_name}"], body)
    assert done.returncode == 0, done.stderr


def classify(lore, repo, base, *extra):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = tier.main(["classify", "--repo", str(repo), "--base", base, *extra], lore=lore)
    assert code == 0, err.getvalue()
    return dict(line.split(": ", 1) for line in out.getvalue().splitlines())


def test_a_diff_is_tiered_by_the_surfaces_it_touches_and_names_the_surface_behind_a_sensitive_tier(lore, repo):
    seed(lore, "levr-platform", LEVR_SURFACES)
    base = git(repo, "rev-parse", "HEAD")
    commit(repo, {"apps/web/src/report.ts": "export const r = 1\n"})
    ordinary = classify(lore, repo, base)
    assert ordinary["tier"] == "normal"
    assert "no sensitive surface" in ordinary["reason"]

    commit(repo, {"packages/account-schema/src/index.ts": "export const s = 1\n"})
    mixed = classify(lore, repo, base)
    assert mixed["tier"] == "sensitive"
    assert "stored-data schemas" in mixed["reason"]
    assert "packages/account-schema/src/index.ts" in mixed["reason"]


@pytest.mark.parametrize(
    "path, hit",
    [
        ("services/auth/src/login.ts", "authentication and sign-in"),
        ("services/authorization/src/x.ts", None),
        ("packages/step-up-ui/src/x.ts", "authentication and sign-in"),
        ("packages/account-schema/migrations/0001.sql", "stored-data schemas"),
        ("packages/schema-tools/x.ts", None),
        ("scripts/stripe-sync.mjs", "billing"),
    ],
)
def test_a_path_pattern_covers_its_directory_and_its_glob_and_nothing_beside_them(lore, repo, path, hit):
    seed(lore, "levr-platform", LEVR_SURFACES)
    base = git(repo, "rev-parse", "HEAD")
    commit(repo, {path: "x\n"})
    found = classify(lore, repo, base)
    assert found["tier"] == ("sensitive" if hit else "normal")
    if hit:
        assert hit in found["reason"]


def test_a_double_star_pattern_reaches_any_depth_below_its_directory(lore, repo):
    git(repo, "remote", "add", "origin", "git@github.com:trailhead-ai/trailhead.git")
    seed(lore, "trailhead", TRAILHEAD_SURFACES)
    base = git(repo, "rev-parse", "HEAD")
    commit(repo, {"tools/lore/lore/write/deep/record.py": "x\n"})
    assert classify(lore, repo, base)["tier"] == "sensitive"


def test_work_stated_trivial_stays_trivial_only_while_its_diff_is_one_small_change(lore, repo, tmp_path):
    seed(lore, "levr-platform", LEVR_SURFACES)
    stated = tmp_path / "task.md"
    stated.write_text("**Delivers:** a clearer error.\n\nTier: trivial — rewords one error message\n")
    base = git(repo, "rev-parse", "HEAD")
    commit(repo, {"apps/web/src/errors.ts": "".join(f"e{i}\n" for i in range(30))})
    small = classify(lore, repo, base, "--stated-file", str(stated))
    assert small["tier"] == "trivial"

    commit(repo, {"apps/web/src/more.ts": "y\n"})
    grown = classify(lore, repo, base, "--stated-file", str(stated))
    assert grown["tier"] == "normal"
    assert "31 lines" in grown["reason"]


def test_a_pure_rename_counts_no_changed_lines(lore, repo, tmp_path):
    seed(lore, "levr-platform", LEVR_SURFACES)
    stated = tmp_path / "task.md"
    stated.write_text("Tier: trivial: a move\n")
    base = git(repo, "rev-parse", "HEAD")
    git(repo, "mv", "src/old_name.py", "src/new_name.py")
    git(repo, "-c", "commit.gpgsign=false", "commit", "-qm", "move")
    assert classify(lore, repo, base, "--stated-file", str(stated))["tier"] == "trivial"


def test_a_stated_sensitive_tier_is_kept_when_the_diff_misses_every_surface(lore, repo, tmp_path):
    seed(lore, "levr-platform", LEVR_SURFACES)
    stated = tmp_path / "task.md"
    stated.write_text("- **Tier:** sensitive — expected to touch billing\n")
    base = git(repo, "rev-parse", "HEAD")
    commit(repo, {"apps/web/src/report.ts": "x\n"})
    found = classify(lore, repo, base, "--stated-file", str(stated))
    assert found["tier"] == "sensitive"
    assert "stated" in found["reason"]


@pytest.mark.parametrize("raw", [None, "no list here\n", "```json\n{\"surfaces\": [{\"surface\": 3}]}\n```\n"])
def test_a_repository_with_no_usable_surfaces_list_treats_every_change_as_sensitive(lore, repo, raw):
    if raw is not None:
        seed(lore, "levr-platform", None, raw=raw)
    base = git(repo, "rev-parse", "HEAD")
    commit(repo, {"apps/web/src/report.ts": "x\n"})
    found = classify(lore, repo, base)
    assert found["tier"] == "sensitive"
    assert "sensitive-surfaces-levr-platform" in found["reason"]


def test_the_tier_of_a_run_only_goes_up_and_keeps_the_reason_for_each_raise(tmp_path):
    assert tier.raise_to(tmp_path, "normal", "touches lore search")["tier"] == "normal"
    held = tier.raise_to(tmp_path, "sensitive", "now emails real users")
    assert held["tier"] == "sensitive"
    kept = tier.raise_to(tmp_path, "trivial", "a later diff looks small")
    assert kept["tier"] == "sensitive"
    assert kept["reason"] == "now emails real users"
    assert tier.current(tmp_path)["tier"] == "sensitive"


_DECISIONS_WITH_A_TIER_SHAPED_LINE = "## Decisions\n\n- Tier: trivial — a decision entry, not a statement\n\n"


def test_a_tier_stated_outside_decisions_still_counts_when_a_decisions_entry_looks_like_one():
    body = f"## Problem\n\nx\n\n{_DECISIONS_WITH_A_TIER_SHAPED_LINE}## Notes\n\nTier: sensitive — sends email\n"
    assert tier.stated(body) == ("sensitive", "sends email")


def test_a_tier_line_only_inside_decisions_states_nothing():
    assert tier.stated(f"## Problem\n\nx\n\n{_DECISIONS_WITH_A_TIER_SHAPED_LINE}") is None


def test_a_body_with_two_decisions_headings_is_a_named_error():
    body = f"{_DECISIONS_WITH_A_TIER_SHAPED_LINE}## Other\n\nx\n\n## Decisions\n\n- again\n"
    with pytest.raises(tier.TierError, match="Decisions"):
        tier.stated(body)
