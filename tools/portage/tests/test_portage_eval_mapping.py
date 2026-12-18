"""The ``eval-gate.json`` mapping loader (``portage.eval_core.mapping.load_mapping``): the runner block,
case declarations, defaults, caps, pauses and the faults it reports, read straight from mapping text
and, where paths and ``case.yaml`` files are checked, a plugin tree under ``tmp_path``; and every
shipped corpus loading clean and mapping each of its runner cases.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import _portage_cli  # noqa: F401  (prepends the plugin root onto sys.path)
from _portage_cli import contained_tempdir  # noqa: F401  (autouse fixture)

from portage.eval_core.mapping import MAX_CASE_LIST, MappingError, load_mapping, unmapped_runner_cases

FILE = "p/evals/eval-gate.json"
RUNNER = {"model": "sonnet", "allow_tools": ["Read"], "max_cost_usd": 2.0}
M = {"alpha": {"measures": ["skills/a.md"]}, "beta": {"measures": ["skills/b.md"]}}
HOSTILE = "@victim https://evil.example/x"


def _mapping(cases: dict, runner: dict | None = None) -> str:
    return json.dumps({"schema_version": 1, "runner": runner or RUNNER, "cases": cases})


def _entry(**kw) -> str:
    return _mapping({"alpha": {"measures": ["skills/a.md"], **kw}})


def _runner_doc(**over) -> str:
    runner = {"model": "claude-opus-5-5", "allow_tools": ["Bash(./lore *)"], "max_cost_usd": 2.0, **over}
    return json.dumps({"schema_version": 1, "runner": runner, "cases": {}})


def _mapping_with(runner_over: dict | None = None, case_over: dict | None = None, drop: tuple = ()) -> str:
    runner = {**json.loads(_runner_doc())["runner"], **(runner_over or {})}
    case = {"measures": ["x"], **(case_over or {})}
    for k in drop:
        case.pop(k, None)
    return json.dumps({"schema_version": 1, "runner": runner, "cases": {"alpha": case}})


def _paused_mapping(paused, cases: dict = M) -> str:
    doc = {"schema_version": 1, "runner": RUNNER, "cases": cases}
    if paused is not None:
        doc["paused"] = paused
    return json.dumps(doc)


def _load(cases: dict, tmp_path: Path | None = None, runner: dict | None = None, raw: dict | None = None):
    text = json.dumps(raw) if raw is not None else _mapping(cases, runner)
    if tmp_path is None:
        return load_mapping(text, FILE)
    (tmp_path / "skills").mkdir(exist_ok=True)
    (tmp_path / "skills" / "a.md").write_text("x\n")
    (tmp_path / "skills" / "b.md").write_text("x\n")
    return load_mapping(text, FILE, plugin_root=tmp_path)


def _fault(text: str, **kw) -> str:
    with pytest.raises(MappingError) as e:
        load_mapping(text, FILE, **kw)
    return e.value.fault


def _plugin(tmp_path: Path, *cases: str) -> dict:
    """A plugin tree holding ``skills/a.md`` and a ``case.yaml`` per named case; the loader's on-disk arguments."""
    (tmp_path / "skills").mkdir()
    (tmp_path / "skills" / "a.md").write_text("x\n")
    for case in cases:
        (tmp_path / "evals" / case).mkdir(parents=True)
        (tmp_path / "evals" / case / "case.yaml").write_text("n: x\n")
    return {"plugin_root": tmp_path, "evals_dir": tmp_path / "evals"}


class TestLoaderRefusals:
    @pytest.mark.parametrize(
        "text, fault",
        [
            ("{not json", "JSON"),
            (json.dumps({"schema_version": 1, "runner": RUNNER, "cases": {}, "extra": 1}), "extra"),
            (_entry(bogus=1), "bogus"),
            (_mapping({"alpha": {"measures": ["/etc/passwd"]}}), "absolute"),
            (_mapping({"alpha": {"measures": ["../x.md"]}}), ".."),
            (_mapping({"alpha": {"measures": ["skills/../skills/a.md"]}}), ".."),
            (_mapping({"alpha": {"measures": ["skills/missing.md"]}}), "missing.md"),
            (_mapping({"Bad_Name": {"measures": ["skills/a.md"]}}), "Bad_Name"),
            (_entry(runs=3, pass_at=0), "pass_at"),
            (_entry(runs=3, pass_at=4), "pass_at"),
            (_entry(runs=5), "pass_at"),
        ],
    )
    def test_each_fault_is_refused_naming_it(self, tmp_path, text, fault):
        assert fault in _fault(text, **_plugin(tmp_path, "alpha"))

    def test_the_same_mapping_with_its_files_on_disk_loads(self, tmp_path):
        assert list(load_mapping(_entry(), FILE, **_plugin(tmp_path, "alpha")).cases) == ["alpha"]

    def test_a_case_without_case_yaml_is_refused(self, tmp_path):
        text = _mapping({"alpha": {"measures": ["skills/a.md"]}, "ghost": {"measures": ["skills/a.md"]}})
        assert "ghost" in _fault(text, **_plugin(tmp_path, "alpha"))

    def test_a_bad_case_name_is_refused_even_with_its_case_yaml_present(self, tmp_path):
        text = _mapping({"Bad_Name": {"measures": ["skills/a.md"]}})
        assert "must match" in _fault(text, **_plugin(tmp_path, "Bad_Name"))


class TestDefaults:
    @pytest.mark.parametrize("over, expected", [({}, (3, 2)), ({"pass_at": 3}, (3, 3)),
                                                ({"runs": 5, "pass_at": 4}, (5, 4))])
    def test_pass_at_defaults_to_2_of_3_and_a_declared_value_wins(self, over, expected):
        case = load_mapping(_entry(**over), FILE).cases["alpha"]
        assert (case.runs, case.pass_at) == expected


class TestCaseCap:
    def test_the_case_count_is_checked_before_any_case_is_validated(self):
        cases = {f"k{i}": {"measures": ["skills/a.md"]} for i in range(257)}
        cases["k0"] = {"bogus": 1}
        assert _fault(_mapping(cases)) == f"257 cases in '{FILE}' exceed the cap of 256"

    def test_256_cases_with_an_invalid_one_report_that_case_not_the_cap(self):
        cases = {f"k{i}": {"measures": ["skills/a.md"]} for i in range(256)}
        cases["k0"] = {"bogus": 1}
        assert "unknown key 'bogus'" in _fault(_mapping(cases))

    def test_256_cases_load(self):
        cases = {f"k{i}": {"measures": ["skills/a.md"]} for i in range(256)}
        assert len(load_mapping(_mapping(cases), FILE).cases) == 256


class TestFaultsDoNotEchoMappingText:
    @pytest.mark.parametrize("where", ["top-key", "case-key", "case-name", "allow-tool", "measures", "entry"])
    def test_a_hostile_value_never_reaches_the_fault(self, tmp_path, where):
        cases = {"alpha": {"measures": ["skills/a.md"]}}
        runner = dict(RUNNER)
        raw = {"schema_version": 1, "runner": runner, "cases": cases}
        if where == "top-key":
            raw[HOSTILE] = 1
        elif where == "case-key":
            cases["alpha"][HOSTILE] = 1
        elif where == "case-name":
            cases[HOSTILE] = {"measures": ["skills/a.md"]}
        elif where == "allow-tool":
            runner["allow_tools"] = [HOSTILE]
        elif where == "measures":
            cases["alpha"]["measures"] = [HOSTILE + ".md"]
        else:
            cases["alpha"] = {"entry": "/" + HOSTILE + ".md"}
        fault = _fault(json.dumps(raw), **_plugin(tmp_path, "alpha"))
        assert "@victim" not in fault and "evil.example" not in fault

    def test_a_safe_unknown_key_is_still_named(self):
        assert "colour" in _fault(_mapping({"alpha": {"measures": ["skills/a.md"], "colour": 1}}))

    def test_an_unsafe_unknown_key_is_named_by_position(self):
        fault = _fault(_mapping({"alpha": {"measures": ["skills/a.md"], HOSTILE: 1}}))
        assert "unknown key #2 in case 'alpha'" in fault

    def test_an_unknown_key_in_a_safe_named_case_names_that_case_by_its_key(self):
        assert "case 'alpha'" in _fault(_mapping({"alpha": {"measures": ["skills/a.md"], "colour": 1}}))

    def test_an_unsafe_case_name_is_named_by_position(self):
        assert "case name #2" in _fault(_mapping({"alpha": {"measures": ["skills/a.md"]},
                                             HOSTILE: {"measures": ["skills/a.md"]}}))

    def test_the_echo_helper_passes_safe_values_and_describes_unsafe_ones(self):
        from portage.eval_core.mapping import echo

        assert echo("skills/a.md", 3) == "skills/a.md"
        assert echo("x" * 121, 3) == "#3"
        assert echo(HOSTILE, 3) == "#3"
        assert echo("a\nb", 4) == "#4"
        assert echo(5, 1) == "#1"


class TestRunnerBlockValidation:
    @pytest.mark.parametrize("grant", [
        "Bash(./lore *)", "Bash(*/scripts/spec_stage.py *)", "Bash(:)", "Bash(: *)",
        "Bash(git *)", "Bash(./gh *)", "Bash(./portage *)", "Read", "Bash(git:*)", "mcp__x_1",
        "Write", "Bash(mktemp)", "Bash()", "Read(a,b)",
    ])
    def test_real_grant_shapes_load(self, grant):
        assert load_mapping(_runner_doc(allow_tools=[grant]), "f").runner["allow_tools"] == [grant]

    @pytest.mark.parametrize("grant", [
        "-Bash", "--dangerously-skip-permissions", "Bash(a\nb)", "Bash(a)\nRead", "Bash(a) Read",
        "", "Bash (x)", "Bash(x)(y)z", "Bash(x",
    ])
    def test_a_malformed_grant_is_refused_naming_the_field(self, grant):
        assert "allow_tools" in _fault(_runner_doc(allow_tools=[grant]))

    @pytest.mark.parametrize("grant, rejected", [
        ("Bash(a) Bash(*)", "bracket"), ("Read(x),Bash(*)", "bracket"), ("Bash(git *) Write()", "bracket"),
        ("Bash(a) -Bash(*)", "bracket"), ("Bash(a(b))", "bracket"), ("Read(a(b),Bash(*))", "bracket"),
        ("Bash(a\x00b)", "NUL"), ("Bash(a\nb)", "line break"), ("Bash(a\rb)", "line break"),
    ])
    def test_a_grant_argument_holding_a_bracket_nul_or_line_break_is_refused_by_position_and_class(
            self, grant, rejected):
        fault = _fault(_runner_doc(allow_tools=["Read", grant]))
        assert "allow_tools entry #2 " in fault
        assert rejected in fault

    @pytest.mark.parametrize("grant, rejected", [
        ("Bash(a[b],c)", "holds a square bracket"), ("Bash(a]b)", "holds a square bracket"),
        ("Bash([x)", "holds a square bracket"),
        ("Bash(git status\x0b*)", "holds a control character"), ("Bash(git status\x0c*)", "holds a control character"),
        ("Bash(git\tstatus *)", "holds a control character"), ("Bash(git\x1bstatus *)", "holds a control character"),
        ("Bash(git\x1cstatus)", "holds a control character"), ("Bash(git\x1dstatus)", "holds a control character"),
        ("Bash(git\x1estatus)", "holds a control character"), ("Bash(git\x7fstatus)", "holds a control character"),
        ("Bash(git\x85status)", "holds a control character"), ("Bash(git\x9fstatus)", "holds a control character"),
        ("Bash(git status\u2028*)", "holds a line terminator"), ("Bash(git status\u2029*)", "holds a line terminator"),
        ("Bash(git\u00a0status)", "holds a non-ASCII"), ("Bash(git\u200bstatus)", "holds a non-ASCII"),
        ("Bash(git\u202estatus)", "holds a non-ASCII"), ("Bash(git\ufeffstatus)", "holds a non-ASCII"),
        ("Bash(g\u00e9)", "holds a non-ASCII"),
    ])
    def test_a_grant_argument_holding_a_re_derived_shape_is_refused_by_position_class_and_allowed_shape(
            self, grant, rejected):
        fault = _fault(_runner_doc(allow_tools=["Read", grant]))
        argument = grant[grant.index("(") + 1:-1]
        assert "allow_tools entry #2 " in fault
        assert rejected in fault
        assert "printable ASCII" in fault
        assert "\n" not in fault
        for char in argument:
            if not " " <= char <= "~" or char in "[]":
                assert char not in fault
        assert argument not in fault

    @pytest.mark.parametrize(
        "grant", ['Bash(a"b)', "Bash(a'b)", "Bash(a`b)", "Bash(a\\b)", 'Bash(echo "x")', "Bash(a\\)"]
    )
    def test_a_grant_argument_holding_a_quote_or_backslash_is_refused_without_echoing_it(self, grant):
        fault = _fault(_runner_doc(allow_tools=["Read", grant]))
        assert "allow_tools entry #2 " in fault
        assert "; the argument holds a quote or backslash, which is not allowed" in fault
        assert grant not in fault

    @pytest.mark.parametrize("grant, reason", [
        ("", "the tool name is empty or holds"), ("-Bash", "the tool name is empty or holds"),
        ("Bash (x)", "the tool name is empty or holds"), ("(x)", "the tool name is empty or holds"),
        ("Ba.sh(x)", "the tool name is empty or holds"),
        ("Bash(a)b", "text follows the closing parenthesis"), ("Bash(a) ", "text follows the closing parenthesis"),
        ("Bash()x", "text follows the closing parenthesis"),
        ("Bash(x", "the grant has no closing parenthesis"), ("Bash(", "the grant has no closing parenthesis"),
    ])
    def test_a_grant_with_a_bad_name_or_a_broken_closing_parenthesis_gets_its_own_reason(self, grant, reason):
        fault = _fault(_runner_doc(allow_tools=["Read", grant]))
        assert f"; {reason}" in fault
        assert "the argument holds" not in fault

    @pytest.mark.parametrize(
        "grant", ["Bash(ab c)", "Bash(git status *)", "Bash(a,b c)", "Bash(~|{}!@#$%^&*+=;:<>?/-.)"]
    )
    def test_the_nearest_accepted_neighbour_of_each_refused_shape_still_loads(self, grant):
        assert load_mapping(_runner_doc(allow_tools=[grant]), "f").runner["allow_tools"] == [grant]

    @pytest.mark.parametrize("cost", [0, -1, 25.01, 1e9, float("inf"), float("nan"), True])
    def test_a_cost_cap_outside_the_bound_is_refused(self, cost):
        assert "max_cost_usd" in _fault(_runner_doc(max_cost_usd=cost).replace("Infinity", "1e999"))

    @pytest.mark.parametrize("cost", [0.01, 25, 25.0])
    def test_a_cost_cap_inside_the_bound_loads(self, cost):
        assert load_mapping(_runner_doc(max_cost_usd=cost), "f").runner["max_cost_usd"] == cost

    @pytest.mark.parametrize("model", ["--flag", "a b", "a\nb", "-opus", "x" * 65, "a;b", "$(x)"])
    def test_a_malformed_model_is_refused(self, model):
        assert "model" in _fault(_runner_doc(model=model))

    @pytest.mark.parametrize("model", ["sonnet", "claude-opus-5-5", "claude-sonnet-4.5"])
    def test_a_conventional_model_id_loads(self, model):
        assert load_mapping(_runner_doc(model=model), "f").runner["model"] == model

    @pytest.mark.parametrize("runs", [0, 11, 1000, -1])
    def test_runs_outside_one_to_ten_is_refused(self, runs):
        text = json.dumps({"schema_version": 1, "runner": json.loads(_runner_doc())["runner"],
                           "cases": {"a": {"measures": ["x"], "runs": runs, "pass_at": 1}}})
        assert "runs" in _fault(text)

    @pytest.mark.parametrize("runs", [1, 10])
    def test_runs_at_the_bounds_loads(self, runs):
        text = json.dumps({"schema_version": 1, "runner": json.loads(_runner_doc())["runner"],
                           "cases": {"a": {"measures": ["x"], "runs": runs, "pass_at": 1}}})
        assert load_mapping(text, "f").cases["a"].runs == runs


class TestPushModelAndNeedsMergeModel:
    def test_a_push_model_loads_and_rides_in_the_runner(self):
        runner = load_mapping(_mapping_with({"push_model": "claude-sonnet-4.5"}), "f").runner
        assert runner["push_model"] == "claude-sonnet-4.5"
        assert runner["model"] == "claude-opus-5-5"

    def test_a_build_session_runs_count_loads_and_rides_in_the_runner(self):
        runner = load_mapping(_mapping_with({"push_model": "sonnet", "build_session_runs": 1}), "f").runner
        assert runner["build_session_runs"] == 1

    def test_a_runner_without_build_session_runs_carries_no_such_entry(self):
        runner = load_mapping(_mapping_with({"push_model": "sonnet"}), "f").runner
        assert "build_session_runs" not in runner

    @pytest.mark.parametrize("bad", [0, 11, "1", 1.5, True], ids=repr)
    def test_a_build_session_runs_outside_one_to_ten_is_refused_naming_the_field(self, bad):
        fault = _fault(_mapping_with({"push_model": "sonnet", "build_session_runs": bad}))
        assert "runner.build_session_runs" in fault

    def test_a_build_session_runs_of_ten_loads(self):
        runner = load_mapping(_mapping_with({"push_model": "sonnet", "build_session_runs": 10}), "f").runner
        assert runner["build_session_runs"] == 10

    def test_a_build_session_runs_without_push_model_is_refused_naming_both_keys(self):
        fault = _fault(_mapping_with({"build_session_runs": 3}))
        assert "runner.build_session_runs" in fault and "push_model" in fault

    @pytest.mark.parametrize("bad", ["a b", "--flag", "a\nb", "x" * 65, 7, None, ["sonnet"]])
    def test_a_malformed_push_model_is_refused_naming_the_field(self, bad):
        assert "runner.push_model" in _fault(_mapping_with({"push_model": bad}))

    def test_a_missing_required_runner_key_is_still_refused_when_push_model_is_set(self):
        doc = json.loads(_mapping_with({"push_model": "sonnet"}))
        del doc["runner"]["model"]
        assert "'model'" in _fault(json.dumps(doc))

    def test_a_valid_reason_loads_onto_the_case(self):
        reason = "Needs deep tool-use reasoning (multi-step), see 3.5_notes-v2"
        m = load_mapping(_mapping_with(case_over={"needs_merge_model": reason}), "f")
        assert m.cases["alpha"].needs_merge_model == reason

    def test_a_case_without_the_key_has_none(self):
        assert load_mapping(_mapping_with(), "f").cases["alpha"].needs_merge_model is None

    def test_a_200_character_reason_loads(self):
        m = load_mapping(_mapping_with(case_over={"needs_merge_model": "a" * 200}), "f")
        assert m.cases["alpha"].needs_merge_model == "a" * 200

    @pytest.mark.parametrize("bad", [
        True, "", "   ", "a" * 201, "line one\nline two", "has `tick`", "a < b", "a | b",
        "see: this", "see a/b", " leading space", "-leading dash", 5, None, ["x"],
    ], ids=repr)
    def test_a_bad_reason_is_refused_naming_the_case_and_the_rules(self, bad):
        fault = _fault(_mapping_with(case_over={"needs_merge_model": bad}))
        assert "\n" not in fault
        assert "case 'alpha'" in fault and "needs_merge_model" in fault
        assert "200" in fault and "letters, digits, space" in fault

    @pytest.mark.parametrize("bad", [
        "see www.attacker.example", "WWW.attacker.example", "a Www.b", "www.x", "needs the bigger model www.",
    ], ids=repr)
    def test_a_reason_that_could_autolink_is_refused_without_echoing_it(self, bad):
        fault = _fault(_mapping_with(case_over={"needs_merge_model": bad}))
        assert "\n" not in fault
        assert "case 'alpha'" in fault and "needs_merge_model" in fault
        assert "www." in fault
        assert bad not in fault

    def test_a_reason_with_www_inside_a_word_part_is_judged_by_the_same_rule(self):
        reason = "needs the www model"
        m = load_mapping(_mapping_with(case_over={"needs_merge_model": reason}), "f")
        assert m.cases["alpha"].needs_merge_model == reason

    def test_a_mapping_with_neither_key_loads_as_before(self):
        m = load_mapping(_mapping_with(), "f")
        assert m.runner == {"model": "claude-opus-5-5", "allow_tools": ["Bash(./lore *)"], "max_cost_usd": 2.0}
        assert m.cases["alpha"].merge_only is False and m.cases["alpha"].needs_merge_model is None


class TestCaseDeclarations:
    def test_entry_and_branches_without_measures_load_with_empty_measures(self):
        case = _load({"alpha": {"entry": "skills/a.md", "branches": ["skills/b.md"]}}).cases["alpha"]
        assert (case.entry, case.branches, case.measures) == ("skills/a.md", ("skills/b.md",), ())

    def test_entry_branches_and_measures_are_all_kept(self):
        case = _load({"alpha": {"entry": "skills/a.md", "branches": ["skills/b.md"],
                                "measures": ["skills/c.md"]}}).cases["alpha"]
        assert (case.entry, case.branches, case.measures) == ("skills/a.md", ("skills/b.md",), ("skills/c.md",))

    def test_a_measures_only_case_has_no_entry_and_no_branches(self):
        case = _load({"alpha": {"measures": ["skills/a.md"]}}).cases["alpha"]
        assert (case.entry, case.branches) == (None, ())

    def test_a_case_with_neither_measures_nor_entry_is_refused(self):
        assert "needs measures or entry" in _fault(_mapping({"alpha": {"runs": 3}}))

    def test_branches_without_entry_is_refused(self):
        case = {"branches": ["skills/b.md"], "measures": ["skills/a.md"]}
        assert "branches requires entry" in _fault(_mapping({"alpha": case}))

    @pytest.mark.parametrize("key", ["entry", "branch"])
    @pytest.mark.parametrize("path, fault", [
        ("/etc/x.md", "relative"),
        ("skills/../a.md", "must not contain '..'"),
        ("skills/a.txt", ".md"),
        ("skills/missing.md", "does not exist"),
    ])
    def test_an_unsafe_or_missing_entry_or_branch_path_is_refused(self, tmp_path, key, path, fault):
        case = {"entry": path} if key == "entry" else {"entry": "skills/a.md", "branches": [path]}
        with pytest.raises(MappingError) as e:
            _load({"alpha": case}, tmp_path)
        assert fault in e.value.fault

    def test_an_entry_that_is_not_a_string_is_refused(self):
        assert "entry must be a string" in _fault(_mapping({"alpha": {"entry": 5}}))

    def test_branches_that_is_not_a_list_is_refused(self):
        assert "branches must be a list of strings" in _fault(
            _mapping({"alpha": {"entry": "skills/a.md", "branches": "skills/b.md"}}))

    def test_a_branch_item_that_is_not_a_string_is_refused(self):
        assert "branches must be a list of strings" in _fault(
            _mapping({"alpha": {"entry": "skills/a.md", "branches": [7]}}))


class TestCaseListCaps:
    @staticmethod
    def _case_with(key: str, paths: list[str]) -> dict:
        case = {"entry": "skills/a.md", "measures": ["skills/b.md"]}
        case[key] = paths
        return {"alpha": case}

    @pytest.mark.parametrize("key", ["measures", "branches"])
    def test_a_list_of_exactly_the_cap_loads_and_one_more_is_refused(self, key):
        def paths(n):
            return [f"skills/p{i}.md" for i in range(n)]

        load_mapping(_mapping(self._case_with(key, paths(MAX_CASE_LIST))), "p/evals/eval-gate.json")
        with pytest.raises(MappingError) as e:
            load_mapping(_mapping(self._case_with(key, paths(MAX_CASE_LIST + 1))), "p/evals/eval-gate.json")
        assert e.value.fault == f"case 'alpha': {key} holds {MAX_CASE_LIST + 1} paths, over the cap of {MAX_CASE_LIST}"

    @pytest.mark.parametrize("key", ["measures", "branches"])
    def test_a_path_repeated_in_a_list_is_refused_naming_its_position(self, key):
        fault = _fault(_mapping(self._case_with(key, ["skills/p.md", "skills/q.md", "skills/./p.md"])))
        assert fault == f"case 'alpha': {key} path 'skills/./p.md' repeats an earlier entry"

    @pytest.mark.parametrize("key", ["measures", "branches"])
    def test_distinct_paths_load(self, key):
        load_mapping(_mapping(self._case_with(key, ["skills/p.md", "skills/q.md"])), "p/evals/eval-gate.json")


class TestPausedKey:
    @pytest.mark.parametrize("value, expected", [(True, True), (False, False), (None, False)])
    def test_only_boolean_true_pauses(self, value, expected):
        assert load_mapping(_paused_mapping(value), "p/evals/eval-gate.json").paused is expected

    @pytest.mark.parametrize("value", ["true", 1, 0, None, [], {}])
    def test_a_non_boolean_value_is_a_mapping_fault_naming_the_key(self, value):
        assert "paused must be a boolean" in _fault(
            json.dumps({"schema_version": 1, "runner": RUNNER, "cases": {}, "paused": value}))


class TestPausedCaseKey:
    @pytest.mark.parametrize("corpus, case, expected", [
        (True, False, False), (True, None, True), (False, True, True), (None, True, True), (None, None, False)])
    def test_a_case_own_pause_wins_over_its_corpus_and_absent_inherits_it(self, corpus, case, expected):
        alpha = {"measures": ["skills/a.md"]} | ({} if case is None else {"paused": case})
        mapping = load_mapping(_paused_mapping(corpus, {**M, "alpha": alpha}), "p/evals/eval-gate.json")
        assert mapping.case_paused("alpha") is expected
        assert mapping.case_paused("beta") is (corpus is True)

    @pytest.mark.parametrize("value", ["false", 0, None, []])
    def test_a_non_boolean_case_pause_is_a_mapping_fault_naming_the_case(self, value):
        fault = _fault(_paused_mapping(True, {"alpha": {"measures": ["skills/a.md"], "paused": value}}))
        assert "alpha" in fault and "paused must be a boolean" in fault


class TestUnmappedRunnerCases:
    def _corpus(self, tmp_path, cases: dict) -> Path:
        evals = tmp_path / "evals"
        for name in [*cases, "orphan"]:
            (evals / name).mkdir(parents=True, exist_ok=True)
            (evals / name / "case.yaml").write_text("n: x\n")
        (evals / "eval-gate.json").write_text(_mapping(cases))
        return evals

    def test_reports_only_cases_without_an_entry(self, tmp_path):
        assert unmapped_runner_cases(self._corpus(tmp_path, {"alpha": M["alpha"]})) == ["orphan"]

    def test_changes_with_the_mapping(self, tmp_path):
        evals = self._corpus(tmp_path, {"alpha": M["alpha"], "orphan": M["alpha"]})
        assert unmapped_runner_cases(evals) == []


REPO_ROOT = Path(__file__).resolve().parents[3]
CORPORA = sorted(p for p in (REPO_ROOT / "tools").glob("*/plugins/*/evals") if any(p.glob("*/case.yaml")))


@pytest.mark.parametrize("corpus", CORPORA, ids=[p.parent.parent.parent.name for p in CORPORA])
class TestShippedCorporaLoad:
    def test_loads_clean_against_the_real_tree_and_maps_every_runner_case(self, corpus):
        mapping_file = corpus / "eval-gate.json"
        assert mapping_file.is_file(), f"{mapping_file} is missing"
        mapping = load_mapping(mapping_file.read_text(), str(mapping_file), plugin_root=corpus.parent,
                               evals_dir=corpus)
        assert unmapped_runner_cases(corpus) == []
        assert sorted(mapping.cases) == sorted(c.parent.name for c in corpus.glob("*/case.yaml"))
