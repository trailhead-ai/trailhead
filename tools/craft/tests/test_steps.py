"""Tests for steps.py: a ritual's JSON step file is loaded and refused when malformed.

Agent definitions are written under tmp_path so each case varies the `tools:` line; the harness names are
injected, so no test reads the live registry or the `trailhead` CLI.
"""

from __future__ import annotations

import copy
import io
import json
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import steps  # noqa: E402

HARNESSES = ["claude_code", "claude", "claude-code"]

GOOD = {
    "ritual": "demo",
    "steps": [
        {"name": "confirm", "kind": "ask", "outcomes": {"yes": "draft", "no": "stop"}},
        {
            "name": "draft",
            "kind": "worker",
            "agent": "safe",
            "outcomes": {"done": "each", "failed": "stop"},
            "success": ["done"],
            "requires": {"done": ["tests-run", "diff-reviewed"]},
            "procedure": ["procedures/draft.md", "procedures/more/judging.md"],
        },
        {"name": "each", "kind": "script", "script": "next_item.py", "outcomes": {"next": "draft", "done": "stop"}},
        {"name": "stop", "kind": "end"},
    ],
}


def _agent(tmp_path, name, frontmatter_lines):
    d = tmp_path / "plugin" / "agents"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}.md").write_text("\n".join(frontmatter_lines) + "\n")
    return d


@pytest.fixture
def agents(tmp_path):
    _agent(tmp_path, "safe", ["---", "name: safe", "tools: Read, Grep, Bash", "---", "body"])
    _agent(tmp_path, "lookalike", ["---", "name: lookalike", "tools: Read, AgentLog", "---", "body"])
    _agent(tmp_path, "spawner", ["---", "name: spawner", "tools: Read, Grep, Agent", "---", "body"])
    _agent(tmp_path, "spawner-solo", ["---", "name: spawner-solo", "tools: Agent", "---", "body"])
    _agent(tmp_path, "writer", ["---", "name: writer", "tools: Read, Write", "---", "body"])
    _agent(tmp_path, "reader", ["---", "name: reader", "tools: Read", "---", "body"])
    _agent(tmp_path, "searcher", ["---", "name: searcher", "tools: Read, WebSearch, Write", "---", "body"])
    _agent(tmp_path, "fetcher", ["---", "name: fetcher", "tools: Read, WebFetch, Write", "---", "body"])
    _agent(tmp_path, "shell-writer", ["---", "name: shell-writer", "tools: Read, Write, Bash", "---", "body"])
    _agent(tmp_path, "no-tools", ["---", "name: no-tools", "description: x", "---", "body"])
    _agent(tmp_path, "no-frontmatter", ["just a body"])
    _agent(tmp_path, "unterminated", ["---", "name: unterminated", "tools: Read"])
    root = tmp_path / "plugin"
    (root / "procedures" / "more").mkdir(parents=True)
    (root / "procedures" / "draft.md").write_text("draft\n")
    (root / "procedures" / "more" / "judging.md").write_text("judging\n")
    (root / "procedures" / "a-directory").mkdir()
    (root / "procedures" / "link.md").symlink_to(root / "procedures" / "draft.md")
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "rules.md").write_text("rules\n")
    (root / "procedures" / "escape").symlink_to(tmp_path / "outside", target_is_directory=True)
    return root / "agents"


def _doc(mutate=None):
    doc = copy.deepcopy(GOOD)
    if mutate:
        mutate(doc)
    return doc


def _step(doc, name):
    return next(s for s in doc["steps"] if s["name"] == name)


def _load(tmp_path, agents, doc, harnesses=HARNESSES):
    p = tmp_path / "ritual.json"
    p.write_text(doc if isinstance(doc, str) else json.dumps(doc))
    return steps.load_steps(p, agents_dir=agents, harness_names=harnesses)


def _refusal(tmp_path, agents, doc, harnesses=HARNESSES):
    with pytest.raises(steps.StepFileError) as e:
        _load(tmp_path, agents, doc, harnesses)
    return e.value


def test_a_well_formed_file_loads_with_each_step_reachable_by_name(tmp_path, agents):
    loaded = _load(tmp_path, agents, _doc())
    assert list(loaded["steps"]) == ["confirm", "draft", "each", "stop"]
    assert loaded["start"] == "confirm"
    assert loaded["steps"]["each"]["outcomes"] == {"next": "draft", "done": "stop"}
    draft = loaded["steps"]["draft"]
    assert (draft["kind"], draft["agent"], draft["outcomes"]) == ("worker", "safe", {"done": "each", "failed": "stop"})
    assert (draft["success"], draft["requires"]) == (["done"], {"done": ["tests-run", "diff-reviewed"]})
    assert draft["procedure"] == ["procedures/draft.md", "procedures/more/judging.md"]
    assert loaded["steps"]["each"]["procedure"] is None
    assert loaded["steps"]["each"]["script"] == "next_item.py"
    assert loaded["steps"]["stop"]["outcomes"] == {}


def _set(step, key, value):
    def f(doc):
        _step(doc, step)[key] = value

    return f


def _both(first, second):
    def f(doc):
        first(doc)
        second(doc)

    return f


def _drop(step, key):
    def f(doc):
        del _step(doc, step)[key]

    return f


def _toplevel(key, value):
    def f(doc):
        doc[key] = value

    return f


def _orphan(doc):
    doc["steps"].append({"name": "orphan", "kind": "end"})


def _dangle(doc):
    _step(doc, "draft")["outcomes"]["done"] = "nowhere"


def _outcome_key_token(doc):
    _step(doc, "each")["outcomes"]["${next}"] = "stop"


def _claim_token(doc):
    _step(doc, "draft")["requires"]["done"] = ["a || b"]


REFUSALS = [
    ("unknown-step-key", _set("draft", "colour", "red"), "unknown-key", "draft", "colour"),
    ("unknown-top-level-key", _toplevel("owner", "x"), "unknown-key", None, "owner"),
    ("unknown-kind", _set("draft", "kind", "loop"), "unknown-kind", "draft", "kind"),
    ("variable-in-script", _set("each", "script", "run_${X}.py"), "forbidden-value", "each", "script"),
    ("template-in-script", _set("each", "script", "run_{{x}}.py"), "forbidden-value", "each", "script"),
    ("substitution-in-script", _set("each", "script", "$(date).py"), "forbidden-value", "each", "script"),
    ("equality-in-script", _set("each", "script", "a == b"), "forbidden-value", "each", "script"),
    ("and-operator-in-script", _set("each", "script", "a && b"), "forbidden-value", "each", "script"),
    ("token-in-outcome-name", _outcome_key_token, "forbidden-value", "each", "outcomes"),
    ("token-in-evidence-claim", _claim_token, "forbidden-value", "draft", "requires"),
    ("if-key", _set("draft", "if", "x"), "condition-key", "draft", "if"),
    ("when-key", _set("draft", "when", "x"), "condition-key", "draft", "when"),
    ("expr-key", _set("draft", "expr", "x"), "condition-key", "draft", "expr"),
    ("outcome-leads-nowhere", _dangle, "unknown-step", "draft", "outcomes.done"),
    ("step-never-reached", _orphan, "unreachable-step", "orphan", "name"),
    ("worker-without-agent", _drop("draft", "agent"), "missing-field", "draft", "agent"),
    ("worker-without-success", _drop("draft", "success"), "missing-field", "draft", "success"),
    ("success-outcome-not-an-outcome", _set("draft", "success", ["finished"]), "unknown-outcome", "draft", "success"),
    ("worker-without-procedure", _drop("draft", "procedure"), "procedure-missing", "draft", "procedure"),
    ("worker-with-empty-procedure", _set("draft", "procedure", []), "procedure-missing", "draft", "procedure"),
    ("procedure-not-a-list", _set("draft", "procedure", "procedures/draft.md"), "bad-type", "draft", "procedure"),
    ("procedure-entry-not-a-string", _set("draft", "procedure", [7]), "bad-type", "draft", "procedure"),
    (
        "absolute-procedure-path",
        _set("draft", "procedure", ["/etc/hostname"]),
        "procedure-path-absolute",
        "draft",
        "procedure",
    ),
    (
        "procedure-path-with-dotdot",
        _set("draft", "procedure", ["procedures/../procedures/draft.md"]),
        "procedure-path-dotdot",
        "draft",
        "procedure",
    ),
    (
        "procedure-path-that-does-not-exist",
        _set("draft", "procedure", ["procedures/absent.md"]),
        "procedure-not-a-file",
        "draft",
        "procedure",
    ),
    (
        "procedure-path-naming-a-directory",
        _set("draft", "procedure", ["procedures/a-directory"]),
        "procedure-not-a-file",
        "draft",
        "procedure",
    ),
    (
        "procedure-path-that-is-a-symlink",
        _set("draft", "procedure", ["procedures/link.md"]),
        "procedure-symlink",
        "draft",
        "procedure",
    ),
    (
        "procedure-path-resolving-outside-the-plugin",
        _set("draft", "procedure", ["procedures/escape/rules.md"]),
        "procedure-outside-plugin",
        "draft",
        "procedure",
    ),
    (
        "script-step-with-procedure",
        _set("each", "procedure", ["procedures/draft.md"]),
        "field-not-for-kind",
        "each",
        "procedure",
    ),
    ("script-step-with-agent", _set("each", "agent", "safe"), "field-not-for-kind", "each", "agent"),
    ("outcomes-on-end-step", _set("stop", "outcomes", {"x": "stop"}), "field-not-for-kind", "stop", "outcomes"),
    (
        "duplicate-step-name",
        lambda d: d["steps"].append({"name": "stop", "kind": "end"}),
        "duplicate-step",
        "stop",
        "name",
    ),
]


@pytest.mark.parametrize("mutate,code,step,field", [r[1:] for r in REFUSALS], ids=[r[0] for r in REFUSALS])
def test_a_malformed_file_is_refused_with_the_reason_code_step_and_field(tmp_path, agents, mutate, code, step, field):
    err = _refusal(tmp_path, agents, _doc(mutate))
    assert (err.code, err.step, err.field) == (code, step, field)


def test_a_file_that_is_not_json_is_refused(tmp_path, agents):
    assert _refusal(tmp_path, agents, "{not json").code == "not-json"


def _loop(doc):
    _step(doc, "each")["outcomes"] = {"item": "draft", "none": "stop"}


def test_a_loop_with_item_and_none_outcomes_validates(tmp_path, agents):
    loaded = _load(tmp_path, agents, _doc(_loop))
    assert loaded["steps"]["each"]["outcomes"] == {"item": "draft", "none": "stop"}
    assert all(step["item_limit"] is None for step in loaded["steps"].values())


@pytest.mark.parametrize("limit", [1, 100])
def test_a_loop_with_an_item_limit_loads_and_carries_the_value(tmp_path, agents, limit):
    def f(doc):
        _loop(doc)
        _step(doc, "each")["item_limit"] = limit

    loaded = _load(tmp_path, agents, _doc(f))
    assert loaded["steps"]["each"]["item_limit"] == limit
    assert loaded["steps"]["draft"]["item_limit"] is None


def _limit_on_non_loop(doc):
    _step(doc, "each")["item_limit"] = 5


def _limit(value):
    def f(doc):
        _loop(doc)
        _step(doc, "each")["item_limit"] = value

    return f


ITEM_LIMIT_REFUSALS = [
    ("non-loop-script", _limit_on_non_loop, "item-limit-not-loop"),
    ("zero", _limit(0), "item-limit-out-of-range"),
    ("negative", _limit(-1), "item-limit-out-of-range"),
    ("over-100", _limit(101), "item-limit-out-of-range"),
    ("boolean", _limit(True), "bad-type"),
    ("string", _limit("5"), "bad-type"),
    ("float", _limit(2.5), "bad-type"),
]


@pytest.mark.parametrize("mutate,code", [r[1:] for r in ITEM_LIMIT_REFUSALS], ids=[r[0] for r in ITEM_LIMIT_REFUSALS])
def test_a_bad_item_limit_is_refused_with_its_reason_code(tmp_path, agents, mutate, code):
    err = _refusal(tmp_path, agents, _doc(mutate))
    assert (err.code, err.step, err.field) == (code, "each", "item_limit")


def test_a_loop_missing_its_none_outcome_is_refused(tmp_path, agents):
    def f(doc):
        _step(doc, "each")["outcomes"] = {"item": "draft", "other": "stop"}

    err = _refusal(tmp_path, agents, _doc(f))
    assert (err.code, err.step, err.field) == ("loop-missing-none", "each", "outcomes")


def test_a_none_outcome_with_no_item_outcome_is_refused(tmp_path, agents):
    def f(doc):
        _step(doc, "each")["outcomes"] = {"none": "stop", "other": "draft"}

    err = _refusal(tmp_path, agents, _doc(f))
    assert (err.code, err.step, err.field) == ("loop-missing-item", "each", "outcomes")


@pytest.mark.parametrize("agent", ["spawner", "spawner-solo"])
def test_a_worker_naming_an_agent_that_can_start_another_agent_is_refused(tmp_path, agents, agent):
    err = _refusal(tmp_path, agents, _doc(_set("draft", "agent", agent)))
    assert (err.code, err.step, err.field) == ("agent-can-start-agent", "draft", "agent")


def test_a_worker_naming_an_agent_without_agent_dispatch_loads(tmp_path, agents):
    assert _load(tmp_path, agents, _doc(_set("draft", "agent", "lookalike")))["steps"]["draft"]["agent"] == "lookalike"


@pytest.mark.parametrize(
    "agent,code",
    [
        ("no-tools", "agent-tools-missing"),
        ("no-frontmatter", "agent-unreadable"),
        ("unterminated", "agent-unreadable"),
        ("absent", "unknown-agent"),
        ("../safe", "bad-agent-name"),
    ],
)
def test_an_agent_whose_tools_cannot_be_read_is_refused_not_assumed_safe(tmp_path, agents, agent, code):
    err = _refusal(tmp_path, agents, _doc(_set("draft", "agent", agent)))
    assert (err.code, err.step, err.field) == (code, "draft", "agent")


def _in_ritual(doc):
    doc["ritual"] = "run on claude"


def _in_script(doc):
    _step(doc, "each")["script"] = "claude_code_next.py"


def _in_outcome_name(doc):
    _step(doc, "each")["outcomes"] = {"next": "draft", "done": "stop", "Claude-Code": "stop"}


def _in_claim(doc):
    _step(doc, "draft")["requires"]["done"] = ["claude-ok"]


def _in_step_name(doc):
    doc["steps"].append({"name": "claude-stop", "kind": "end"})


@pytest.mark.parametrize(
    "mutate,step,field",
    [
        (_in_ritual, None, "ritual"),
        (_in_script, "each", "script"),
        (_in_outcome_name, "each", "outcomes"),
        (_in_claim, "draft", "requires"),
        (_in_step_name, "claude-stop", "name"),
    ],
    ids=["ritual-name", "script", "outcome-name", "evidence-claim", "step-name"],
)
def test_a_harness_name_in_any_field_is_refused(tmp_path, agents, mutate, step, field):
    err = _refusal(tmp_path, agents, _doc(mutate))
    assert (err.code, err.step, err.field) == ("harness-name", step, field)


def test_the_harness_names_are_the_injected_ones_so_a_name_not_in_the_list_is_allowed(tmp_path, agents):
    assert _load(tmp_path, agents, _doc(_in_script), harnesses=["other"])["steps"]["each"]["script"] == (
        "claude_code_next.py"
    )


def test_the_shipped_agent_definitions_name_which_agents_can_start_another_agent(tmp_path):
    shipped = SCRIPTS.parent / "agents"
    assert steps.agent_can_start_agent(shipped / "executor.md") is False
    assert steps.agent_can_start_agent(shipped / "builder.md") is True


@pytest.mark.parametrize(
    "tools,starts",
    [
        ("Read, Task", True),
        ("Task(worker)", True),
        ("Read, Agent(worker)", True),
        ("Read, Agent (worker)", True),
        ("Read, Task (worker)", True),
        ("Read, Write", False),
    ],
)
def test_an_agent_granted_task_or_agent_can_start_another_agent(tmp_path, tools, starts):
    agents = _agent(tmp_path, "who", ["---", "name: who", f"tools: {tools}", "---", "body"])

    assert steps.agent_can_start_agent(agents / "who.md") is starts


def _cli(tmp_path, agents, doc, reader):
    p = tmp_path / "ritual.json"
    p.write_text(json.dumps(doc))
    out, err = io.StringIO(), io.StringIO()
    code = steps.main([str(p)], agents_dir=agents, harness_reader=reader, stdout=out, stderr=err)
    return code, out.getvalue(), err.getvalue()


def test_the_cli_prints_the_loaded_structure_and_exits_zero(tmp_path, agents):
    code, out, _ = _cli(tmp_path, agents, _doc(), lambda: HARNESSES)
    assert code == 0
    assert list(json.loads(out)["steps"]) == ["confirm", "draft", "each", "stop"]


def test_the_cli_refuses_with_a_reason_code_line_naming_the_step_and_field(tmp_path, agents):
    code, out, err = _cli(tmp_path, agents, _doc(_dangle), lambda: HARNESSES)
    assert code == 1 and out == ""
    assert "reason-code: unknown-step" in err and "step draft" in err and "field outcomes.done" in err


def test_the_cli_could_not_check_when_the_harness_names_cannot_be_read(tmp_path, agents):
    def reader():
        raise steps.HarnessNamesUnavailable("trailhead worker harnesses exited 1")

    code, out, err = _cli(tmp_path, agents, _doc(), reader)
    assert code == 2 and out == ""
    assert "reason-code: harness-names-unreadable" in err


@pytest.mark.parametrize(
    "agent,declared,ok",
    [
        ("writer", ["Read", "Write"], True),
        ("reader", ["Read", "Write"], True),
        ("shell-writer", ["Read", "Write"], False),
        ("writer", ["Read"], False),
        ("spawner", ["Read", "Grep", "Agent"], False),
    ],
    ids=[
        "exactly-the-declared-tools",
        "fewer-than-declared",
        "extra-shell-tool",
        "write-not-declared",
        "agent-tool-even-when-declared",
    ],
)
def test_a_worker_agent_may_hold_no_tool_beyond_the_ones_its_step_declares(tmp_path, agents, agent, declared, ok):
    def f(doc):
        _step(doc, "draft")["agent"] = agent
        _step(doc, "draft")["tools"] = declared

    if ok:
        assert _load(tmp_path, agents, _doc(f))["steps"]["draft"]["tools"] == declared
    else:
        err = _refusal(tmp_path, agents, _doc(f))
        assert (err.step, err.field) == ("draft", "agent")
        assert err.code in ("agent-tool-not-declared", "agent-can-start-agent")


def test_a_worker_agent_with_no_tools_line_is_still_refused_when_its_step_declares_tools(tmp_path, agents):
    def f(doc):
        _step(doc, "draft")["agent"] = "no-tools"
        _step(doc, "draft")["tools"] = ["Read", "Write"]

    assert _refusal(tmp_path, agents, _doc(f)).code == "agent-tools-missing"


def test_a_step_without_declared_tools_loads_with_tools_none(tmp_path, agents):
    assert _load(tmp_path, agents, _doc())["steps"]["draft"]["tools"] is None


@pytest.mark.parametrize(
    "value", ["Read", [], ["Read", 3], ["Read Write"]], ids=["string", "empty", "non-string", "not-a-name"]
)
def test_declared_tools_that_are_not_a_list_of_tool_names_are_refused(tmp_path, agents, value):
    err = _refusal(tmp_path, agents, _doc(_set("draft", "tools", value)))
    assert (err.code, err.step, err.field) == ("bad-type", "draft", "tools")


@pytest.mark.parametrize("step", ["confirm", "each", "stop"], ids=["ask", "script", "end"])
def test_tools_on_a_step_that_is_not_a_worker_are_refused(tmp_path, agents, step):
    err = _refusal(tmp_path, agents, _doc(_set(step, "tools", ["Read"])))
    assert (err.code, err.step, err.field) == ("field-not-for-kind", step, "tools")


def test_an_ask_step_may_name_a_render_script_and_it_loads_with_it(tmp_path, agents):
    loaded = _load(tmp_path, agents, _doc(_set("confirm", "render", "render_ask.py")))
    assert loaded["steps"]["confirm"]["render"] == "render_ask.py"
    assert loaded["steps"]["draft"]["render"] is None
    assert loaded["steps"]["confirm"]["form"] is None


def test_an_ask_step_with_the_questions_form_and_a_render_script_loads_its_form(tmp_path, agents):
    def mutate(doc):
        _set("confirm", "render", "render_ask.py")(doc)
        _set("confirm", "form", "questions")(doc)

    loaded = _load(tmp_path, agents, _doc(mutate))
    assert loaded["steps"]["confirm"]["form"] == "questions"
    assert loaded["steps"]["draft"]["form"] is None


@pytest.mark.parametrize(
    "mutate,code",
    [
        (_set("confirm", "render", "run_${X}.py"), "forbidden-value"),
        (_set("confirm", "render", ""), "bad-type"),
        (_set("each", "render", "render_ask.py"), "field-not-for-kind"),
        (_set("confirm", "form", "questions"), "form-needs-render"),
        (_set("each", "form", "questions"), "field-not-for-kind"),
        (_set("draft", "form", "questions"), "field-not-for-kind"),
    ],
    ids=["expression", "empty", "on-a-script-step", "form-without-render", "form-on-a-script-step", "form-on-a-worker"],
)
def test_a_render_script_name_that_is_malformed_or_on_the_wrong_step_is_refused(tmp_path, agents, mutate, code):
    assert _refusal(tmp_path, agents, _doc(mutate)).code == code


@pytest.mark.parametrize("form", ["checklist", "", None, ["questions"]], ids=["unknown", "empty", "null", "list"])
def test_an_ask_form_other_than_questions_is_refused(tmp_path, agents, form):
    def mutate(doc):
        _set("confirm", "render", "render_ask.py")(doc)
        _set("confirm", "form", form)(doc)

    assert _refusal(tmp_path, agents, _doc(mutate)).code == "unknown-form"


def test_a_worker_step_that_names_the_files_a_success_outcome_must_leave_loads_them(tmp_path, agents):
    loaded = _load(tmp_path, agents, _doc(_set("draft", "files", {"done": ["out.json", "note.md"]})))

    assert loaded["steps"]["draft"]["files"] == {"done": ["out.json", "note.md"]}


def test_a_worker_step_that_names_the_keys_a_json_file_must_hold_loads_them(tmp_path, agents):
    loaded = _load(tmp_path, agents, _doc(_both(_set("draft", "files", {"done": ["out.json"]}),
                                               _set("draft", "file_keys", {"out.json": ["a", "b_c"]}))))

    assert loaded["steps"]["draft"]["file_keys"] == {"out.json": ["a", "b_c"]}


def test_a_worker_step_that_names_a_check_for_a_json_file_loads_it(tmp_path, agents):
    loaded = _load(tmp_path, agents, _doc(_both(_set("draft", "files", {"done": ["out.json"]}),
                                               _set("draft", "file_checks", {"out.json": "slice_create"}))))

    assert loaded["steps"]["draft"]["file_checks"] == {"out.json": "slice_create"}


@pytest.mark.parametrize(
    "checks,code",
    [
        ({"other.json": "slice_create"}, "unknown-file"),
        ({"note.md": "slice_create"}, "unknown-file"),
        ({"out.json": "../slice_create"}, "bad-type"),
        ({"out.json": "no_such_script"}, "unknown-check"),
        ({"out.json": "run_dir"}, "unknown-check"),
    ],
    ids=["file-not-in-files", "not-a-json-file", "not-a-module-name", "no-such-script", "script-without-a-check"],
)
def test_a_file_checks_field_that_names_no_listed_json_file_or_no_check_is_refused(tmp_path, agents, checks, code):
    err = _refusal(tmp_path, agents, _doc(_both(_set("draft", "files", {"done": ["out.json", "note.md"]}),
                                                _set("draft", "file_checks", checks))))

    assert (err.code, err.step, err.field) == (code, "draft", "file_checks")


@pytest.mark.parametrize(
    "keys,code",
    [
        ({"out.json": []}, "bad-type"),
        ({"out.json": ["a b"]}, "bad-type"),
        ({"other.json": ["a"]}, "unknown-file"),
        ({"note.md": ["a"]}, "unknown-file"),
    ],
    ids=["empty-list", "not-a-key-name", "file-not-in-files", "not-a-json-file"],
)
def test_a_file_keys_field_that_names_no_listed_json_file_or_no_keys_is_refused(tmp_path, agents, keys, code):
    err = _refusal(tmp_path, agents, _doc(_both(_set("draft", "files", {"done": ["out.json", "note.md"]}),
                                                _set("draft", "file_keys", keys))))

    assert (err.code, err.step, err.field) == (code, "draft", "file_keys")


@pytest.mark.parametrize(
    "files,code",
    [
        ({"failed": ["out.json"]}, "unknown-outcome"),
        ({"done": []}, "bad-type"),
        ({"done": ["../out.json"]}, "bad-type"),
        ({"done": "out.json"}, "bad-type"),
    ],
    ids=["not-a-success-outcome", "empty-list", "path-escape", "not-a-list"],
)
def test_a_files_field_that_is_not_names_for_success_outcomes_is_refused(tmp_path, agents, files, code):
    err = _refusal(tmp_path, agents, _doc(_set("draft", "files", files)))

    assert (err.code, err.step, err.field) == (code, "draft", "files")


@pytest.mark.parametrize(
    "tools_lines,code",
    [
        (["tools:"], "agent-tools-empty"),
        (["tools: []"], "agent-tools-empty"),
        (["tools:", "  - Read", "  - Agent"], "agent-tools-block"),
        (["tools:", "- Read", "- Agent"], "agent-tools-block"),
        (["tools: >", "  Read, Agent"], "agent-tools-block"),
        (["tools: |", "  Read, Agent"], "agent-tools-block"),
        (["tools: Agent # a comment"], "agent-tools-comment"),
        (["tools: Read, Write # Agent"], "agent-tools-comment"),
        (["tools: Read", "tools: Read, Agent"], "agent-tools-duplicate"),
        (["tools: Read", "  - Agent"], "agent-tools-block"),
        (["tools: Read, Write", "- Agent"], "agent-tools-block"),
        (["tools: Read", "  Agent"], "agent-tools-block"),
        (["tools: [Read, Agent"], "agent-tools-unclosed"),
        (['"tools": Read, Agent'], "agent-tools-quoted-key"),
        (["'tools': Read, Agent"], "agent-tools-quoted-key"),
    ],
    ids=[
        "empty", "empty-flow-list", "block-list", "unindented-block-list", "folded-scalar", "literal-scalar",
        "comment-hiding-agent", "comment-after-tools", "duplicate-key",
        "indented-item-after-a-plain-line", "list-item-after-a-plain-line", "indented-continuation",
        "unclosed-flow-list", "double-quoted-key", "single-quoted-key",
    ],
)
def test_a_tools_line_that_cannot_be_read_as_one_plain_list_is_refused_not_read_as_no_tools(
    tmp_path, agents, tools_lines, code
):
    _agent(tmp_path, "odd", ["---", "name: odd", *tools_lines, "---", "body"])

    err = _refusal(tmp_path, agents, _doc(_set("draft", "agent", "odd")))

    assert (err.code, err.step, err.field) == (code, "draft", "agent")


# -- a step that starts several workers at once ------------------------------


def _group(*branches):
    """Turn the `draft` worker step into a group: the step-level agent and procedure go, the branches come."""

    def f(doc):
        draft = _step(doc, "draft")
        del draft["agent"], draft["procedure"]
        draft["branches"] = [
            {"name": n, "agent": a, "procedure": ["procedures/draft.md"], **extra} for n, a, extra in branches
        ]

    return f


def test_a_group_step_loads_with_each_branch_holding_its_own_agent_procedure_and_tools(tmp_path, agents):
    doc = _doc(
        _group(
            ("north", "safe", {}),
            ("south", "writer", {"procedure": ["procedures/more/judging.md"], "tools": ["Read", "Write"]}),
        )
    )

    draft = _load(tmp_path, agents, doc)["steps"]["draft"]

    assert (draft["agent"], draft["procedure"], draft["tools"]) == (None, None, None)
    assert draft["branches"] == [
        {"name": "north", "agent": "safe", "procedure": ["procedures/draft.md"], "tools": None, "inputs": None},
        {"name": "south", "agent": "writer", "procedure": ["procedures/more/judging.md"], "tools": ["Read", "Write"],
         "inputs": None},
    ]
    assert (draft["success"], draft["requires"]) == (["done"], {"done": ["tests-run", "diff-reviewed"]})


@pytest.mark.parametrize(
    "branches,code,field",
    [
        ([("a", "safe", {}), ("a", "reader", {})], "duplicate-branch", "branches.a.name"),
        ([("a", "safe", {}), ("b", "spawner", {})], "agent-can-start-agent", "branches.b.agent"),
        (
            [("a", "safe", {}), ("b", "shell-writer", {"tools": ["Read", "Write"]})],
            "agent-tool-not-declared",
            "branches.b.agent",
        ),
        ([("a", "safe", {}), ("b", "no-tools", {})], "agent-tools-missing", "branches.b.agent"),
        ([("a", "safe", {}), ("oneoff", "reader", {})], "branch-name-reserved", "branches.oneoff.name"),
        ([("a", "safe", {}), ("Not Ok", "reader", {})], "bad-branch-name", "branches.Not Ok.name"),
        ([("a", "safe", {"procedure": ["procedures/missing.md"]})], "procedure-not-a-file", "procedure"),
        ([("a", "safe", {}), ("b", "safe", {})], "branches-share-agent", "branches.b.agent"),
        ([("a", "reader", {}), ("b", "safe", {}), ("c", "reader", {})], "branches-share-agent", "branches.c.agent"),
        ([("a", "spawner", {}), ("b", "spawner", {})], "branches-share-agent", "branches.b.agent"),
    ],
    ids=["repeated-name", "agent-starts-agents", "tool-not-declared", "no-tools-line", "reserved", "bad-name",
         "missing-procedure", "shared-agent", "shared-agent-not-adjacent", "shared-agent-before-tool-checks"],
)
def test_a_group_step_with_a_bad_branch_is_refused_before_a_run_starts(tmp_path, agents, branches, code, field):
    err = _refusal(tmp_path, agents, _doc(_group(*branches)))

    assert (err.code, err.step, err.field) == (code, "draft", field)


@pytest.mark.parametrize(
    "key,value",
    [("agent", "safe"), ("procedure", ["procedures/draft.md"]), ("tools", ["Read"])],
)
def test_a_group_step_that_also_names_a_step_level_worker_field_is_refused(tmp_path, agents, key, value):
    doc = _doc(_both(_group(("a", "safe", {}), ("b", "reader", {})), _set("draft", key, value)))

    err = _refusal(tmp_path, agents, doc)

    assert (err.code, err.step, err.field) == ("branches-with-step-worker-field", "draft", key)


@pytest.mark.parametrize("branches", [[], "north", [{"name": "a"}], ["a"]], ids=["empty", "string", "no-agent", "bare"])
def test_a_group_step_whose_branches_are_not_a_list_of_complete_objects_is_refused(tmp_path, agents, branches):
    def f(doc):
        draft = _step(doc, "draft")
        del draft["agent"], draft["procedure"]
        draft["branches"] = branches

    err = _refusal(tmp_path, agents, _doc(f))

    assert (err.code in ("bad-type", "missing-field"), err.step) == (True, "draft")


# -- a worker that holds a web tool reads only web-safe inputs ---------------


def test_a_worker_with_a_web_tool_loads_when_its_only_input_is_the_web_safe_one(tmp_path, agents):
    doc = _doc(_both(_set("draft", "agent", "searcher"), _set("draft", "inputs", ["prior-art-inputs.json"])))

    draft = _load(tmp_path, agents, doc)["steps"]["draft"]

    assert draft["inputs"] == ["prior-art-inputs.json"]


@pytest.mark.parametrize("agent", ["searcher", "fetcher"])
def test_a_worker_with_a_web_tool_that_is_handed_an_input_carrying_vault_text_is_refused(tmp_path, agents, agent):
    doc = _doc(
        _both(_set("draft", "agent", agent), _set("draft", "inputs", ["prior-art-inputs.json", "council-inputs.json"]))
    )

    err = _refusal(tmp_path, agents, doc)

    assert (err.code, err.step, err.field) == ("web-tool-vault-input", "draft", "inputs")


def test_a_worker_with_a_web_tool_that_declares_no_inputs_is_refused(tmp_path, agents):
    err = _refusal(tmp_path, agents, _doc(_set("draft", "agent", "searcher")))

    assert (err.code, err.step, err.field) == ("web-tool-inputs-undeclared", "draft", "inputs")


def test_a_group_branch_with_a_web_tool_that_is_handed_a_vault_text_input_is_refused(tmp_path, agents):
    err = _refusal(
        tmp_path, agents, _doc(_group(("a", "reader", {}), ("b", "searcher", {"inputs": ["council-inputs.json"]})))
    )

    assert (err.code, err.step, err.field) == ("web-tool-vault-input", "draft", "branches.b.inputs")


def test_a_worker_without_a_web_tool_may_be_handed_any_input_file(tmp_path, agents):
    doc = _doc(_set("draft", "inputs", ["council-inputs.json"]))

    assert _load(tmp_path, agents, doc)["steps"]["draft"]["inputs"] == ["council-inputs.json"]


def test_a_worker_step_with_on_failure_naming_a_step_loads_with_the_field_read_back(tmp_path, agents):
    loaded = _load(tmp_path, agents, _doc(_set("draft", "on_failure", "stop")))
    assert loaded["steps"]["draft"]["on_failure"] == "stop"
    assert loaded["steps"]["each"]["on_failure"] is None


def test_an_on_failure_naming_no_step_is_refused_with_its_own_code(tmp_path, agents):
    err = _refusal(tmp_path, agents, _doc(_set("draft", "on_failure", "nowhere")))
    assert (err.code, err.step, err.field) == ("on-failure-unknown-step", "draft", "on_failure")


def test_an_on_failure_naming_its_own_step_is_refused_with_its_own_code(tmp_path, agents):
    err = _refusal(tmp_path, agents, _doc(_set("draft", "on_failure", "draft")))
    assert (err.code, err.step, err.field) == ("on-failure-self", "draft", "on_failure")


def test_an_on_failure_on_a_group_step_is_refused_with_its_own_code(tmp_path, agents):
    err = _refusal(
        tmp_path, agents,
        _doc(_both(_group(("a", "safe", {}), ("b", "reader", {})), _set("draft", "on_failure", "stop")))
    )
    assert (err.code, err.step, err.field) == ("on-failure-on-group", "draft", "on_failure")


@pytest.mark.parametrize("step", ["confirm", "each", "stop"], ids=["ask", "script", "end"])
def test_an_on_failure_on_a_step_that_is_not_a_worker_is_refused_with_its_own_code(tmp_path, agents, step):
    err = _refusal(tmp_path, agents, _doc(_set(step, "on_failure", "stop")))
    assert (err.code, err.step, err.field) == ("on-failure-not-worker", step, "on_failure")


def test_a_step_reached_only_through_an_on_failure_is_not_refused_as_unreachable(tmp_path, agents):
    def add_rescue(doc):
        doc["steps"].append({"name": "rescue", "kind": "end"})
        _step(doc, "draft")["on_failure"] = "rescue"

    assert "rescue" in _load(tmp_path, agents, _doc(add_rescue))["steps"]


def test_an_ask_step_may_declare_an_advisor_and_it_loads_as_the_advisor_branch(tmp_path, agents):
    advisor = {"agent": "shell-writer", "procedure": ["procedures/draft.md"], "tools": ["Read", "Write", "Bash"]}
    loaded = _load(tmp_path, agents, _doc(_set("confirm", "advisor", advisor)))

    assert loaded["steps"]["confirm"]["advisor"] == {
        "name": "advisor", "agent": "shell-writer", "procedure": ["procedures/draft.md"],
        "tools": ["Read", "Write", "Bash"], "inputs": None, "kind": "judgment", "says": None,
    }
    assert loaded["steps"]["draft"]["advisor"] is None


@pytest.mark.parametrize(
    "step, advisor, code, field",
    [
        ("confirm", {"agent": "spawner", "procedure": ["procedures/draft.md"]}, "agent-can-start-agent",
         "advisor.agent"),
        ("confirm", {"agent": "shell-writer", "procedure": ["procedures/draft.md"], "tools": ["Read"]},
         "agent-tool-not-declared", "advisor.agent"),
        ("confirm", {"agent": "safe"}, "procedure-missing", "procedure"),
        ("confirm", {"agent": "safe", "procedure": ["procedures/draft.md"], "name": "x"}, "unknown-key", "advisor"),
        ("confirm", "safe", "bad-type", "advisor"),
        ("draft", {"agent": "safe", "procedure": ["procedures/draft.md"]}, "field-not-for-kind", "advisor"),
        ("confirm", {"kind": "mechanical"}, "unknown-advisor-kind", "advisor.kind"),
    ],
    ids=[
        "agent-can-start-agent", "tool-not-declared", "no-procedure", "unknown-key", "not-an-object", "on-a-worker",
        "unknown-kind",
    ],
)
def test_an_advisor_that_breaks_a_worker_rule_or_sits_on_a_step_other_than_an_ask_is_refused(
    tmp_path, agents, step, advisor, code, field
):
    err = _refusal(tmp_path, agents, _doc(_set(step, "advisor", advisor)))

    assert (err.code, err.step, err.field) == (code, step, field)
