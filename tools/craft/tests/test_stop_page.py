"""stop_page.py: which workspace a run belongs to, where the publisher is, and what publishing a folder returns.

The workspace tests open real runs through run_dir.py in a real workspace and a plain checkout. The publisher
tests drive publish() with a fake runner; one smoke runs the real publish_site.py in a subprocess against a
temporary camp state root.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest
from test_run_dir import SPEC, call, env, hermetic, open_run, repo, vault, ws  # noqa: F401

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import slice_steps  # noqa: E402
import stop_page  # noqa: E402

PUBLISHER_SRC = (
    Path(__file__).resolve().parents[2]
    / "outpost" / "plugins" / "outpost" / "skills" / "publish-site" / "publish_site.py"
)
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
RUNID = "20260101T000000Z-AbC123"


def opened(call, vault, env, checkout):
    runid = open_run(call, checkout)
    return slice_steps.open_run(str(checkout), runid, str(vault), env=env)


@pytest.mark.parametrize("opened_from", ["workspace-root", "member-checkout"])
def test_workspace_of_a_run_opened_in_a_workspace_is_that_workspace(call, vault, env, ws, opened_from):
    root, member = ws
    run = opened(call, vault, env, root if opened_from == "workspace-root" else member)
    assert stop_page.workspace_of(run) == root.resolve()


def test_workspace_of_a_run_opened_from_a_plain_checkout_is_none(call, vault, env, repo):
    run = opened(call, vault, env, repo)
    assert stop_page.workspace_of(run) is None


class Runner:
    def __init__(self, stdout="", returncode=0, stderr="", raises=None):
        self.result = subprocess.CompletedProcess([], returncode, stdout, stderr)
        self.raises = raises
        self.calls: list[tuple[list[str], dict]] = []

    def __call__(self, argv, **kw):
        self.calls.append((list(argv), kw))
        if self.raises:
            raise self.raises
        return self.result


@pytest.fixture
def publisher(tmp_path):
    path = tmp_path / "publish_site.py"
    path.write_text("")
    return path


LINK = "http://127.0.0.1:7314/grp-engine/slug/"


def go(runner, publisher, seq=3, **kw):
    return stop_page.publish(Path("/the/folder"), RUNID, "plan", seq, Path("/the/ws"), publisher, runner=runner, **kw)


def test_publish_runs_the_publisher_with_the_folder_a_lowercase_slug_and_overwrite(publisher):
    runner = Runner(LINK + "\n")
    go(runner, publisher)
    argv, _ = runner.calls[0]
    assert argv == [sys.executable, str(publisher), "/the/folder", "20260101t000000z-abc123-plan-3",
                    "--workspace-path", "/the/ws", "--overwrite"]
    assert SLUG_RE.match(argv[3])


def test_publish_gives_a_different_slug_for_each_seq(publisher):
    runner = Runner(LINK + "\n")
    go(runner, publisher, seq=3)
    go(runner, publisher, seq=4)
    assert runner.calls[0][0][3] != runner.calls[1][0][3]


@pytest.mark.parametrize(
    "stdout, link, caveats",
    [
        (LINK + "\nLocal to this machine only.\n", LINK, ["Local to this machine only."]),
        ("http://127.0.0.1:7314/@hosta/grp/engine/slug/\nOpens on any host.\n",
         "http://127.0.0.1:7314/@hosta/grp/engine/slug/", ["Opens on any host."]),
        (LINK + "\nWARNING: <b>bad</b> & \x1b[31mred\n", LINK, ["WARNING: &lt;b&gt;bad&lt;/b&gt; &amp; [31mred"]),
        (LINK + "\n", LINK, []),
    ],
    ids=["link-with-caveat", "link-with-identity", "extra-warning-escaped", "link-alone"],
)
def test_publish_returns_the_first_line_link_and_the_escaped_caveat_lines(publisher, stdout, link, caveats):
    result = go(Runner(stdout), publisher)
    assert result == stop_page.Published(link, tuple(caveats))


@pytest.mark.parametrize(
    "stdout",
    [
        "",
        "Published ok\n" + LINK + "\n",
        "http://example.com/x/\n",
        "https://127.0.0.1:7314/x/\n",
        "http://127.0.0.1:7314/x/\x1b[31m\n",
        "http://127.0.0.1:7314/x y/\n",
        "http://127.0.0.1/x/\n",
        "http://127.0.0.1:/x/\n",
        "http://example.com:7314/x/\n",
        "http://127.0.0.1.evil.com:7314/x/\n",
    ],
    ids=["empty", "link-not-first", "non-local", "https", "control-chars", "space", "no-port", "empty-port",
         "non-local-with-port", "local-lookalike-host"],
)
def test_publish_with_stdout_that_does_not_open_with_a_local_link_is_no_link(publisher, stdout):
    assert go(Runner(stdout), publisher) == stop_page.NotPublished("no-link")


def test_publish_with_a_nonzero_exit_is_publish_failed_and_carries_none_of_stderr(publisher):
    result = go(Runner(LINK + "\n", returncode=1, stderr="secret-token-xyz exploded"), publisher)
    assert result == stop_page.NotPublished("publish-failed")
    assert "secret" not in repr(result)


def test_publish_that_times_out_is_publish_timed_out(publisher):
    runner = Runner(raises=subprocess.TimeoutExpired("x", 5))
    assert go(runner, publisher, timeout=5) == stop_page.NotPublished("publish-timed-out")
    assert runner.calls[0][1]["timeout"] == 5


def test_publish_with_a_missing_publisher_file_is_publisher_missing(tmp_path):
    runner = Runner(LINK + "\n")
    assert go(runner, tmp_path / "absent.py") == stop_page.NotPublished("publisher-missing")
    assert runner.calls == []


def test_publish_with_no_publisher_path_is_publisher_missing():
    assert go(Runner(LINK + "\n"), None) == stop_page.NotPublished("publisher-missing")


def test_publish_that_cannot_start_the_publisher_is_publish_failed(publisher):
    assert go(Runner(raises=PermissionError("denied")), publisher) == stop_page.NotPublished("publish-failed")


def test_find_publisher_resolves_the_outpost_script_beside_craft(tmp_path):
    scripts = tmp_path / "plugins" / "craft" / "scripts"
    scripts.mkdir(parents=True)
    script = tmp_path / "plugins" / "outpost" / "skills" / "publish-site" / "publish_site.py"
    script.parent.mkdir(parents=True)
    script.write_text("")
    assert stop_page.find_publisher(scripts) == script


def test_find_publisher_is_none_when_outpost_is_absent(tmp_path):
    scripts = tmp_path / "plugins" / "craft" / "scripts"
    scripts.mkdir(parents=True)
    assert stop_page.find_publisher(scripts) is None


def test_the_real_publisher_publishes_a_folder_and_replaces_it_on_a_second_publish(tmp_path):
    state = tmp_path / "camp-state"
    workspace = state / "grp" / "worktrees" / "engine"
    workspace.mkdir(parents=True)
    config = tmp_path / "camp-config"
    config.mkdir()
    folder = tmp_path / "page"
    folder.mkdir()
    (folder / "index.html").write_text("<p>first</p>")
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path / "home"), "CAMP_STATE_DIR": str(state),
           "CAMP_CONFIG_DIR": str(config)}
    args = (folder, RUNID, "plan", 3, workspace, PUBLISHER_SRC)

    first = stop_page.publish(*args, env=env)
    assert isinstance(first, stop_page.Published), first
    assert first.link == "http://127.0.0.1:7314/grp-engine/20260101t000000z-abc123-plan-3/"
    site = workspace / "sites" / "20260101t000000z-abc123-plan-3" / "index.html"
    assert site.read_text() == "<p>first</p>"
    assert first.caveats

    (folder / "index.html").write_text("<p>second</p>")
    second = stop_page.publish(*args, env=env)
    assert second == first
    assert site.read_text() == "<p>second</p>"
