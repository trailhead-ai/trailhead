"""stop_page.py: which workspace a run belongs to, where the publisher is, and what publishing a folder returns.

The workspace tests open real runs through run_dir.py in a real workspace and a plain checkout. The publisher
tests drive publish() with a fake runner; one smoke runs the real publish_site.py in a subprocess against a
temporary camp state root.
"""

from __future__ import annotations

import os
import re
from html.parser import HTMLParser
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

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
    assert argv == [sys.executable, str(publisher), "/the/folder", "craft-20260101t000000z-abc123-plan-3",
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
        (LINK + "\nWARNING: <b>bad</b> & \x1b[31mred\n", LINK, ["WARNING: <b>bad</b> & [31mred"]),
        (LINK + "\n", LINK, []),
    ],
    ids=["link-with-caveat", "link-with-identity", "extra-warning-plain-text", "link-alone"],
)
def test_publish_returns_the_first_line_link_and_the_caveat_lines_as_plain_text(publisher, stdout, link, caveats):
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
        "http://127.0.0.1:7314/x/\x9b31m\n",
        "http://127.0.0.1:7314/x/\u202eevil\n",
        "http://127.0.0.1:7314/x y/\n",
        "http://127.0.0.1/x/\n",
        "http://127.0.0.1:/x/\n",
        "http://example.com:7314/x/\n",
        "http://127.0.0.1.evil.com:7314/x/\n",
    ],
    ids=[
        "empty", "link-not-first", "non-local", "https", "control-chars", "c1-control", "bidi-override", "space",
        "no-port", "empty-port", "non-local-with-port", "local-lookalike-host",
    ],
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
    assert first.link == "http://127.0.0.1:7314/grp-engine/craft-20260101t000000z-abc123-plan-3/"
    site = workspace / "sites" / "craft-20260101t000000z-abc123-plan-3" / "index.html"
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


def design_change(number=1, **over):
    fields = dict(
        heading=f"{number}. Keep the summary file", number=number, kind="decides", quote="",
        options=(stop_page.DesignOption("Redact the value", "one extra pass", True),
                 stop_page.DesignOption("Drop the field", "readers lose it", False)),
        recommendation="Redact the value.", reason="It keeps the field.",
        reasoning="Anyone with log access can read it.",
        findings=(stop_page.DesignFinding("security lens", "Critical", "A secret reaches a log"),),
        edits=(stop_page.DesignEdit("is hard to read", "is hard to follow"),))
    return stop_page.DesignChangeSection(**{**fields, **over})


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
            design_change(),
        ),
    )


KINDS = ["criterion", "planned-task", "worker-call", "critical", "parked-question", "note", "design-change"]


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
        stop_page.QuestionsSection(
            HOSTILE, (stop_page.ParkedQuestion(HOSTILE, (stop_page.Option(HOSTILE, HOSTILE),)),)
        ),
        stop_page.NoteSection(HOSTILE, HOSTILE),
        stop_page.DesignChangeSection(
            HOSTILE, 1, "revisits", HOSTILE, (stop_page.DesignOption(HOSTILE, HOSTILE, True),), HOSTILE, HOSTILE,
            HOSTILE, (stop_page.DesignFinding(HOSTILE, HOSTILE, HOSTILE),),
            (stop_page.DesignEdit(HOSTILE, HOSTILE),)),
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


TOKEN = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"


def test_a_credential_in_a_design_changes_reasoning_edits_and_findings_never_reaches_the_page(tmp_path):
    leaky = design_change(
        reasoning=f"the key {TOKEN} leaks", edits=(stop_page.DesignEdit(f"old {TOKEN}", f"new {TOKEN}"),),
        findings=(stop_page.DesignFinding("security lens", "Critical", f"a log holds {TOKEN}"),))

    tree = build(stop_page.PageModel("Review", DECISION, (leaky,)), tmp_path)

    text = tree.elements[0]["text"]
    assert TOKEN not in text and text.count("[redacted]") == 4


def test_the_wording_fingerprint_line_of_the_decision_stays_readable_while_other_long_hex_values_are_redacted(tmp_path):
    fingerprint = "0123456789abcdef" * 4
    decision = stop_page.Decision((f"  Wording fingerprint: {fingerprint}", f"- Human-only: sense {fingerprint}"),
                                  ("- accept",))

    tree = build(stop_page.PageModel("Review", decision, ()), tmp_path)

    items = [e["text"] for e in tree.with_class("decision-items")]
    assert f"Wording fingerprint: {fingerprint}" in items[0]
    assert fingerprint not in items[0].split("Human-only")[1] and "Human-only: sense [redacted]" in items[0]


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
    site = workspace / "sites" / "craft-20260101t000000z-abc123-slice-1" / "index.html"
    assert site.read_text(encoding="utf-8") == (folder / "index.html").read_text(encoding="utf-8")


DETAIL_TASK = "UNIQUE-TASK-DELIVERS-SENTENCE"
DETAIL_CALL = "UNIQUE-CALL-REASONING"
FULL_MESSAGE = "Slice proposal\n\nthe whole long message\nwith a second line\n"
TERMINAL = ["python3", "/the dir/render.py", "--print", "it's here"]


def deliver_model():
    return stop_page.PageModel(
        title="Slice proposal",
        decision=stop_page.Decision(items=("Approve the slice", "Pick the order"), choices=("go", "revise")),
        sections=(
            stop_page.TasksSection("Planned tasks", (stop_page.PlannedTask("Build it", DETAIL_TASK),)),
            stop_page.CallsSection("Worker calls", (stop_page.WorkerCall("Chose X", DETAIL_CALL),)),
        ),
    )


def fake_run(tmp_path, workspace=True, seq=3):
    root = tmp_path / "ws" / ".camp" / "run"
    return SimpleNamespace(
        root=root, runid=RUNID,
        state=SimpleNamespace(opened={"workspace": "grp-engine" if workspace else stop_page.NO_WORKSPACE},
                              step="plan", seq=seq))


def deliver(
    tmp_path, runner, publisher, *, workspace=True, seq=3, terminal=TERMINAL, temp_root=None, message=FULL_MESSAGE
):
    return stop_page.deliver(
        deliver_model(), message, fake_run(tmp_path, workspace, seq), terminal,
        runner=runner, publisher=publisher, temp_root=temp_root or tmp_path)


class Spy(Runner):
    """A runner that records the folder it was handed and what was in it at the time."""

    def __call__(self, argv, **kw):
        self.folder = Path(argv[2])
        self.index = (self.folder / "index.html").read_text()
        return super().__call__(argv, **kw)


def test_a_published_stop_shows_the_decision_and_link_and_none_of_the_detail(tmp_path, publisher):
    runner = Spy(LINK + "\nLocal to this machine only.\n")
    result = deliver(tmp_path, runner, publisher)
    assert LINK in result and "Local to this machine only." in result
    for line in ("Slice proposal", "Approve the slice", "Pick the order", "go", "revise"):
        assert line in result.splitlines()
    assert DETAIL_TASK not in result and DETAIL_CALL not in result
    assert DETAIL_TASK in runner.index and DETAIL_CALL in runner.index


@pytest.mark.parametrize("outcome", [Runner(LINK + "\n"), Runner("", returncode=1)], ids=["published", "failed"])
def test_the_temporary_folder_is_gone_whether_the_publish_succeeds_or_fails(tmp_path, publisher, outcome):
    runner = Spy(outcome.result.stdout, returncode=outcome.result.returncode)
    deliver(tmp_path, runner, publisher)
    assert not runner.folder.exists()


@pytest.mark.parametrize(
    "stdout, caveats",
    [
        (LINK + "\n", []),
        (LINK + "\nLocal to this machine only.\n", ["Local to this machine only."]),
        (LINK + "\nLocal to this machine only.\nWARNING: probe <failed> & more\n",
         ["Local to this machine only.", "WARNING: probe <failed> & more"]),
    ],
    ids=["no-caveat", "one-caveat", "caveat-and-probe-warning"],
)
def test_a_shown_link_is_followed_by_its_caveat_lines_whole_and_the_fallback_line(tmp_path, publisher, stdout, caveats):
    lines = deliver(tmp_path, Runner(stdout), publisher).splitlines()
    at = lines.index(LINK)
    assert lines[at + 1:at + 1 + len(caveats)] == caveats
    assert lines[at + 1 + len(caveats)] == stop_page.fallback_line(TERMINAL)
    assert len(lines) == at + 2 + len(caveats)


def test_the_fallback_line_quotes_the_command_so_each_argument_stays_one(tmp_path, publisher):
    import shlex
    line = deliver(tmp_path, Runner(LINK + "\n"), publisher).splitlines()[-1]
    assert shlex.split(line.split(stop_page.FALLBACK_LEAD, 1)[1]) == TERMINAL


def test_a_different_command_gives_a_different_fallback_line_with_the_same_wording(tmp_path, publisher):
    other = ["cat", "/x"]
    a = deliver(tmp_path, Runner(LINK + "\n"), publisher).splitlines()[-1]
    b = deliver(tmp_path, Runner(LINK + "\n"), publisher, terminal=other).splitlines()[-1]
    assert a != b
    assert b == stop_page.FALLBACK_LEAD + "cat /x"
    assert a.startswith(stop_page.FALLBACK_LEAD) and b.startswith(stop_page.FALLBACK_LEAD)


FALLBACKS = [
    ("publisher-missing", lambda p: dict(runner=Runner(LINK + "\n"), publisher=p / "absent.py")),
    ("publish-failed", lambda p: dict(runner=Runner("", returncode=1), publisher=None)),
    ("publish-timed-out", lambda p: dict(runner=Runner(raises=subprocess.TimeoutExpired("x", 1)), publisher=None)),
    ("no-link", lambda p: dict(runner=Runner("nothing useful\n"), publisher=None)),
]


@pytest.mark.parametrize("code, make", FALLBACKS, ids=[c for c, _ in FALLBACKS])
def test_an_unpublishable_stop_names_the_reason_then_gives_the_full_message_unchanged(tmp_path, publisher, code, make):
    kw = make(tmp_path)
    if kw["publisher"] is None:
        kw["publisher"] = publisher
    result = deliver(tmp_path, **kw)
    first, _, rest = result.partition("\n")
    assert code in first
    assert rest == FULL_MESSAGE
    assert stop_page.FALLBACK_LEAD not in result


def test_a_run_outside_a_workspace_says_so_gives_the_full_message_and_starts_no_publisher(tmp_path, publisher):
    runner = Runner(LINK + "\n")
    result = deliver(tmp_path, runner, publisher, workspace=False)
    first, _, rest = result.partition("\n")
    assert "outside a workspace" in first
    assert rest == FULL_MESSAGE
    assert stop_page.FALLBACK_LEAD not in result
    assert runner.calls == []


def test_a_republish_of_the_same_stop_overwrites_and_returns_the_link_again(tmp_path, publisher):
    runner = Runner(LINK + "\n")
    first = deliver(tmp_path, runner, publisher, seq=5)
    second = deliver(tmp_path, runner, publisher, seq=5)
    assert first == second and LINK in second
    assert runner.calls[0][0][3:] == runner.calls[1][0][3:]
    assert "--overwrite" in runner.calls[1][0]


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory permissions")
def test_a_folder_that_cannot_be_built_falls_back_to_publish_failed(tmp_path, publisher):
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        runner = Runner(LINK + "\n")
        result = deliver(tmp_path, runner, publisher, temp_root=locked)
    finally:
        locked.chmod(0o700)
    first, _, rest = result.partition("\n")
    assert "publish-failed" in first
    assert rest == FULL_MESSAGE
    assert runner.calls == []


def test_link_and_caveat_text_in_the_result_carry_no_control_characters(tmp_path, publisher):
    result = deliver(tmp_path, Runner(LINK + "\nWARN\x1b[31m red \u202eevil\x07\n"), publisher)
    assert "WARN[31m red evil" in result.splitlines()
    assert not re.search("[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", result)


def test_the_fallback_line_is_one_line_with_no_control_or_bidi_characters(tmp_path, publisher):
    line = stop_page.fallback_line(["cat", "/x\u202e\x1b[31m\x9b\nevil"])
    assert "\n" not in line
    assert not re.search("[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", line)
    assert line.startswith(stop_page.FALLBACK_LEAD) and "evil" in line


def test_caveat_lines_are_capped_in_number_and_each_in_length_with_truncation_marked(publisher):
    many = "".join(f"caveat {i}\n" for i in range(20))
    result = go(Runner(LINK + "\n" + many + "x" * 5000 + "\n"), publisher)
    assert len(result.caveats) == stop_page.MAX_CAVEATS
    assert result.caveats[:2] == ("caveat 0", "caveat 1")
    assert result.caveats[-1].endswith("not shown)")
    long = go(Runner(LINK + "\n" + "y" * 5000 + "\n"), publisher).caveats[0]
    assert len(long) == stop_page.MAX_CAVEAT_CHARS
    assert long.endswith("\u2026") and long.startswith("yyy")


def test_exactly_the_maximum_caveats_and_length_are_kept_whole(publisher):
    lines = [f"{i}" + "z" * (stop_page.MAX_CAVEAT_CHARS - 1) for i in range(stop_page.MAX_CAVEATS)]
    result = go(Runner(LINK + "\n" + "\n".join(lines) + "\n"), publisher)
    assert result.caveats == tuple(lines)


def test_a_note_keeps_each_line_as_its_own_escaped_paragraph(tmp_path):
    model = stop_page.PageModel("T", DECISION, (
        stop_page.NoteSection("Try it", "first <b>line</b>\n\nsecond & line\n  third"),))
    tree = build(model, tmp_path)
    paras = [
        e["text"] for e in tree.elements
        if e["tag"] == "p" and any("note" in a["attrs"].get("class", "") for a in e["ancestors"])
    ]
    assert paras == ["first <b>line</b>", "second & line", "third"]


def order_of(tree, *classes):
    return [tree.with_class(c)[0]["index"] for c in classes]


def test_a_design_change_section_opens_on_options_and_reasoning_then_findings_then_edits_before_and_after(tmp_path):
    tree = build(stop_page.PageModel("t", DECISION, (design_change(),)), tmp_path)

    opening, reasoning, findings, edits = order_of(tree, "design-options", "design-reasoning", "design-findings",
                                                   "design-edits")
    assert opening < reasoning < findings < edits
    before, after = order_of(tree, "edit-before", "edit-after")
    assert edits < before < after
    assert [o["text"] for o in tree.with_class("design-option")] == [
        "RecommendedRedact the value one extra pass", "Drop the field readers lose it"]
    assert tree.with_class("edit-before")[0]["text"] == "is hard to read"
    assert tree.with_class("edit-after")[0]["text"] == "is hard to follow"
    assert "Redact the value." in tree.with_class("design-reasoning")[0]["text"]
    assert "Anyone with log access can read it." in tree.with_class("design-reasoning")[0]["text"]
    assert "A secret reaches a log" in tree.with_class("design-findings")[0]["text"]


def test_design_change_sections_come_one_per_change_in_the_order_given_with_their_numbers(tmp_path):
    model = stop_page.PageModel("t", DECISION, tuple(design_change(n, heading=f"{n}. Change {n}") for n in (1, 2, 5)))

    tree = build(model, tmp_path)

    sections = tree.with_class("detail-design-change")
    assert [s["text"].split("Change")[1][:2].strip() for s in sections] == ["1", "2", "5"]
    assert [d["attrs"]["data-number"] for d in tree.with_class("design-change")] == ["1", "2", "5"]
    assert all(d["index"] > tree.with_class("decision")[0]["index"] for d in tree.with_class("design-change"))


def test_a_design_change_that_revisits_a_settled_decision_shows_its_quote_and_no_option_list(tmp_path):
    model = stop_page.PageModel(
        "t", DECISION, (design_change(kind="revisits", quote="The file stays put.", options=()),))

    tree = build(model, tmp_path)

    assert tree.with_class("quote")[0]["text"] == "The file stays put."
    assert not tree.with_class("design-option")


def test_a_design_change_with_a_very_long_quoted_decision_still_builds_with_the_quote_whole(tmp_path):
    quote = "settled words " * 20000
    model = stop_page.PageModel("t", DECISION, (design_change(kind="revisits", quote=quote, options=()),))

    tree = build(model, tmp_path)

    assert tree.with_class("quote")[0]["text"] == quote
    assert (tmp_path / "site" / "index.html").stat().st_size > len(quote)


ROUTE = ["spec", "slice", "plan", "execute"]


def trail(tree):
    return [(e["attrs"]["data-stage"], e["attrs"]["class"]) for e in tree.elements
            if e["tag"] == "li" and "data-stage" in e["attrs"]]


@pytest.mark.parametrize("stage", ["spec", "slice", "plan"])
def test_the_trail_marks_the_pages_stage_here_the_stages_before_it_done_and_the_ones_after_it_next(tmp_path, stage):
    tree = build(stop_page.PageModel("t", DECISION, (), stage=stage), tmp_path)

    at = ROUTE.index(stage)
    assert trail(tree) == [(s, "done" if i < at else "here" if i == at else "next") for i, s in enumerate(ROUTE)]


def test_a_page_with_no_stage_draws_no_trail(tmp_path):
    assert trail(build(stop_page.PageModel("t", DECISION, ()), tmp_path)) == []


def test_the_criteria_map_draws_one_row_per_criteria_section_and_one_mark_per_criterion_before_the_lists(tmp_path):
    model = stop_page.PageModel("t", DECISION, (
        stop_page.NoteSection("Try it", "run it"),
        stop_page.CriteriaSection("Engine", (stop_page.Criterion("It starts", "already-done"),
                                             stop_page.Criterion("It stops", "covered"))),
        stop_page.CriteriaSection("Evals", (stop_page.Criterion("It is measured", "left-for-later"),)),
    ))

    tree = build(model, tmp_path)

    rows = tree.with_class("map-row")
    assert [r["attrs"]["data-heading"] for r in rows] == ["Engine", "Evals"]
    marks = [[(m["attrs"]["title"], m["attrs"]["class"].split()[1]) for m in tree.with_class("mark")
              if row in m["ancestors"]] for row in rows]
    assert marks == [[("It starts", "mark-already-done"), ("It stops", "mark-covered")],
                     [("It is measured", "mark-left-for-later")]]
    note, criteria = tree.with_class("detail-note")[0], tree.with_class("detail-criteria")[0]
    assert note["index"] < tree.with_class("criteria-map")[0]["index"] < criteria["index"]


def test_a_page_without_criteria_draws_no_criteria_map(tmp_path):
    model = stop_page.PageModel("t", DECISION, (stop_page.NoteSection("Try it", "run it"),))
    assert not build(model, tmp_path).with_class("criteria-map")
