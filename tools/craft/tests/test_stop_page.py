"""stop_page.py: which workspace a run belongs to, where the publisher is, and what publishing a folder returns.

The workspace tests open real runs through run_dir.py in a real workspace and a plain checkout. The publisher
tests drive publish() with a fake runner; one smoke runs the real publish_site.py in a subprocess against a
temporary camp state root.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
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


class Tree(HTMLParser):
    """Every element of a parsed page: tag, attrs, ancestor classes and the text directly inside it."""

    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.elements: list[dict] = []
        self.stack: list[dict] = []
        self.feed(source)

    def handle_starttag(self, tag, attrs):
        el = {"tag": tag, "attrs": dict(attrs), "index": len(self.elements), "text": "",
              "ancestors": list(self.stack)}
        self.elements.append(el)
        if tag not in ("meta", "link", "br", "img", "input"):
            self.stack.append(el)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i]["tag"] == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        for el in self.stack:
            el["text"] += data

    def with_class(self, name):
        return [e for e in self.elements if name in e["attrs"].get("class", "").split()]


def build(model, tmp_path):
    folder = tmp_path / "site"
    stop_page.to_html(model, folder)
    return Tree((folder / "index.html").read_text(encoding="utf-8"))


DECISION = stop_page.Decision(items=("Approve the slice",), choices=("go", "revise"))


def full_model():
    return stop_page.PageModel(
        title="Slice proposal",
        decision=DECISION,
        sections=(
            stop_page.CriteriaSection("Spec A", (stop_page.Criterion("It works", "covered"),)),
            stop_page.TasksSection("Planned tasks", (stop_page.PlannedTask("Build it", "Do the thing"),)),
            stop_page.CallsSection("Worker calls", (stop_page.WorkerCall("Chose X", "because Y"),)),
            stop_page.CriticalSection("Criticals", (
                stop_page.Critical("Leaks data", "open"),
                stop_page.Critical("Slow path", "fixed"),
            )),
            stop_page.QuestionsSection("Parked questions", (
                stop_page.ParkedQuestion("Which store?", (stop_page.Option("Disk", "cheap"),
                                                          stop_page.Option("Cloud", "pricey"))),
            )),
            stop_page.NoteSection("Narrowing", "Narrowed to one module"),
        ),
    )


KINDS = ["criterion", "planned-task", "worker-call", "critical", "parked-question", "note"]


@pytest.mark.parametrize("model", [full_model(), stop_page.PageModel("Only a decision", DECISION, ())],
                         ids=["every-kind", "decision-only"])
def test_the_decision_comes_before_every_detail_section_in_document_order(tmp_path, model):
    tree = build(model, tmp_path)
    decision = tree.with_class("decision")
    assert len(decision) == 1
    details = tree.with_class("detail")
    assert len(details) == len(model.sections)
    assert all(decision[0]["index"] < d["index"] for d in details)
    assert "Approve the slice" in decision[0]["text"]
    assert "revise" in decision[0]["text"]


def test_each_section_kind_yields_its_own_element_class(tmp_path):
    tree = build(full_model(), tmp_path)
    for kind in KINDS:
        assert len(tree.with_class(kind)) >= 1, kind
    assert len(tree.with_class("critical")) == 2
    assert len(tree.with_class("parked-question")) == 1
    assert len(tree.with_class("option")) == 2


def test_criteria_carry_a_text_labelled_status_badge(tmp_path):
    model = stop_page.PageModel("t", DECISION, (
        stop_page.CriteriaSection("S", (stop_page.Criterion("c1", "partly-covered"),
                                        stop_page.Criterion("c2", "waiting-on-a-check"))),))
    badges = build(model, tmp_path).with_class("badge")
    assert [b["text"] for b in badges] == ["Partly covered", "Waiting on a check"]


def test_criticals_of_different_dispositions_sit_under_different_groups_and_open_is_named_open(tmp_path):
    tree = build(full_model(), tmp_path)
    groups = tree.with_class("disposition")
    by_name = {g["attrs"]["data-disposition"]: g for g in groups}
    assert set(by_name) == {"open", "fixed"}
    crit = {c["text"].strip(): c for c in tree.with_class("critical")}
    assert by_name["open"] in crit["Leaks data"]["ancestors"]
    assert by_name["fixed"] in crit["Slow path"]["ancestors"]
    assert by_name["fixed"] not in crit["Leaks data"]["ancestors"]


HOSTILE = '<script>alert(1)</script> "><img src=x onerror=y> a & b ‮evil⁦ \x07end'


def test_worker_text_appears_as_text_never_as_an_element_or_attribute(tmp_path):
    model = stop_page.PageModel(HOSTILE, stop_page.Decision((HOSTILE,), (HOSTILE,)), (
        stop_page.CriteriaSection(HOSTILE, (stop_page.Criterion(HOSTILE, HOSTILE),)),
        stop_page.TasksSection(HOSTILE, (stop_page.PlannedTask(HOSTILE, HOSTILE),)),
        stop_page.CallsSection(HOSTILE, (stop_page.WorkerCall(HOSTILE, HOSTILE),)),
        stop_page.CriticalSection(HOSTILE, (stop_page.Critical(HOSTILE, HOSTILE),)),
        stop_page.QuestionsSection(HOSTILE, (stop_page.ParkedQuestion(HOSTILE, (stop_page.Option(HOSTILE, HOSTILE),)),)),
        stop_page.NoteSection(HOSTILE, HOSTILE),
    ))
    tree = build(model, tmp_path)
    tags = {e["tag"] for e in tree.elements}
    assert "script" not in tags and "img" not in tags
    assert not [a for e in tree.elements for a in e["attrs"] if a.startswith("on")]
    body = tree.elements[0]["text"]
    assert "<script>alert(1)</script>" in body
    assert 'onerror=y>' in body
    assert " a & b " in body
    assert not re.search("[‮⁦\x07]", body)
    assert "evil" in body and "end" in body


def test_the_page_is_self_contained(tmp_path):
    tree = build(full_model(), tmp_path)
    assert not [e for e in tree.elements if "src" in e["attrs"]]
    assert not [e for e in tree.elements if re.match(r"[a-z][a-z0-9+.-]*:", e["attrs"].get("href", ""), re.I)]
    assert not [e for e in tree.elements if e["tag"] in ("script", "link", "iframe", "object", "embed")]
    assert [e for e in tree.elements if e["tag"] == "style"]


def test_the_page_has_a_language_viewport_title_and_real_headings(tmp_path):
    tree = build(full_model(), tmp_path)
    html_el = next(e for e in tree.elements if e["tag"] == "html")
    assert html_el["attrs"]["lang"] == "en"
    viewport = [e for e in tree.elements if e["tag"] == "meta" and e["attrs"].get("name") == "viewport"]
    assert viewport
    assert next(e for e in tree.elements if e["tag"] == "title")["text"] == "Slice proposal"
    assert [e["text"] for e in tree.elements if e["tag"] == "h1"] == ["Slice proposal"]
    assert [e for e in tree.elements if e["tag"] == "h2"]


def test_an_empty_section_is_left_out(tmp_path):
    model = stop_page.PageModel("t", DECISION, (
        stop_page.CallsSection("Worker calls", ()),
        stop_page.CriticalSection("Criticals", ()),
        stop_page.NoteSection("Narrowing", ""),
        stop_page.NoteSection("Kept", "kept text"),
    ))
    tree = build(model, tmp_path)
    details = tree.with_class("detail")
    assert len(details) == 1
    assert "kept text" in details[0]["text"]
    assert "Worker calls" not in tree.elements[0]["text"]


def test_a_built_folder_holds_only_regular_files_and_the_real_publisher_accepts_it(tmp_path):
    folder = tmp_path / "site"
    stop_page.to_html(full_model(), folder)
    assert [p.name for p in folder.rglob("*")] == ["index.html"]
    state = tmp_path / "camp-state"
    workspace = state / "grp" / "worktrees" / "engine"
    workspace.mkdir(parents=True)
    config = tmp_path / "camp-config"
    config.mkdir()
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path / "home"), "CAMP_STATE_DIR": str(state),
           "CAMP_CONFIG_DIR": str(config)}
    result = stop_page.publish(folder, RUNID, "slice", 1, workspace, PUBLISHER_SRC, env=env)
    assert isinstance(result, stop_page.Published), result
    site = workspace / "sites" / "20260101t000000z-abc123-slice-1" / "index.html"
    assert site.read_text(encoding="utf-8") == (folder / "index.html").read_text(encoding="utf-8")
