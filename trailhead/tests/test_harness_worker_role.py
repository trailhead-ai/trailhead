"""Worker role behind a pre-tool-use hook payload, and the Claude Code pre-tool-use entry.

Fixtures under fixtures/pre_tool_use/ are payloads recorded from claude 2.1.337 with a throwaway
probe plugin ("probe", agent "prober"): operator_session.json is the operator's own call,
subagent.json a subagent's. Neutralized: session_id, prompt_id, tool_use_id, agent_id and the
home-directory transcript_path; every key and shape is kept. The craft-slice-proposer and
other-plugin payloads are derived from subagent.json by changing only agent_type.
"""

import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

from trailhead.harness import ClaudeCodeHarness

FIXTURES = Path(__file__).parent / "fixtures" / "pre_tool_use"
ENTRY = Path(__file__).parent.parent / "harness" / "claude_code_pre_tool_use.py"


GUARD_PREFIX = "trailhead pre-tool-use guard:"


def _load(name):
    return json.loads((FIXTURES / name).read_text())


def _subagent(agent_type):
    payload = copy.deepcopy(_load("subagent.json"))
    payload["agent_type"] = agent_type
    return payload


class TestClaudeCodeWorkerRole:
    def test_craft_slice_proposer_payload_answers_its_role(self):
        assert ClaudeCodeHarness().worker_role(_subagent("craft:slice-proposer")) == "slice-proposer"

    @pytest.mark.parametrize(
        "agent_type",
        [
            "otherplugin:slice-proposer",
            "probe:prober",
            "crafty:slice-proposer",
            "xcraft:slice-proposer",
            "Craft:slice-proposer",
        ],
    )
    def test_an_agent_of_another_plugin_answers_no_role(self, agent_type):
        assert ClaudeCodeHarness().worker_role(_subagent(agent_type)) is None

    def test_operator_session_payload_answers_no_role(self):
        assert ClaudeCodeHarness().worker_role(_load("operator_session.json")) is None

    @pytest.mark.parametrize(
        "payload",
        [
            None,
            "craft:slice-proposer",
            ["craft:slice-proposer"],
            42,
            {"agent_type": 7},
            {"agent_type": None},
            {"agent_type": ["craft:x"]},
            {"agent_type": "craft:"},
            {"agent_type": "craft:Bad"},
            {"agent_type": "craft:-lead"},
            {"agent_type": "craft:a/../b"},
            {"agent_type": "craft:a b"},
            {"agent_type": "craft:a\n"},
            {"agent_type": "slice-proposer"},
        ],
    )
    def test_malformed_payload_answers_no_role_without_raising(self, payload):
        assert ClaudeCodeHarness().worker_role(payload) is None


def _run_entry(payload, rules_path, tmp_path, *flags):
    env = {"TRAILHEAD_GUARD_RULES": str(rules_path), "PATH": "/usr/bin:/bin"}
    return subprocess.run(
        [sys.executable, *flags, str(ENTRY)],
        input=payload if isinstance(payload, str) else json.dumps(payload),
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        timeout=60,
    )


def _rules(tmp_path, body):
    path = tmp_path / "rules.py"
    path.write_text(body)
    return path


class TestPreToolUseEntry:
    def test_operator_payload_exits_0_without_importing_the_rules(self, tmp_path):
        done = _run_entry(_load("operator_session.json"), tmp_path / "missing_rules.py", tmp_path)
        assert done.returncode == 0, done.stderr

    def test_operator_payload_imports_nothing_from_trailhead(self, tmp_path):
        done = _run_entry(_load("operator_session.json"), tmp_path / "missing_rules.py", tmp_path, "-X", "importtime")
        assert done.returncode == 0, done.stderr
        assert "| trailhead" not in done.stderr

    def test_subagent_payload_imports_trailhead_to_resolve_the_role(self, tmp_path):
        done = _run_entry(_subagent("craft:x"), tmp_path / "missing_rules.py", tmp_path, "-X", "importtime")
        assert done.returncode == 0, done.stderr
        assert "| trailhead.harness" in done.stderr

    def test_operator_payload_never_loads_a_rules_module_that_would_fail(self, tmp_path):
        rules = _rules(tmp_path, "raise RuntimeError('imported')\n")
        done = _run_entry(_load("operator_session.json"), rules, tmp_path)
        assert done.returncode == 0, done.stderr

    def test_subagent_payload_with_a_raising_rules_module_exits_2(self, tmp_path):
        rules = _rules(tmp_path, "def decide(role, tool_name, tool_input, payload):\n    raise RuntimeError('boom')\n")
        done = _run_entry(_subagent("craft:slice-proposer"), rules, tmp_path)
        assert done.returncode == 2
        assert GUARD_PREFIX in done.stderr and "boom" in done.stderr

    def test_subagent_payload_with_a_module_that_raises_on_import_exits_2(self, tmp_path):
        rules = _rules(tmp_path, "raise RuntimeError('at-import')\n")
        done = _run_entry(_subagent("craft:slice-proposer"), rules, tmp_path)
        assert done.returncode == 2
        assert GUARD_PREFIX in done.stderr and "at-import" in done.stderr

    def test_subagent_payload_that_is_not_json_exits_2_when_it_names_a_subagent(self, tmp_path):
        done = _run_entry('{"agent_type": "craft:x", ', tmp_path / "missing_rules.py", tmp_path)
        assert done.returncode == 2
        assert GUARD_PREFIX in done.stderr

    def test_subagent_payload_with_no_rules_module_yet_is_allowed(self, tmp_path):
        done = _run_entry(_subagent("craft:slice-proposer"), tmp_path / "missing_rules.py", tmp_path)
        assert done.returncode == 0, done.stderr

    def test_decide_receives_role_tool_input_and_payload(self, tmp_path):
        seen = tmp_path / "seen.json"
        rules = _rules(
            tmp_path,
            "import json\n"
            "def decide(role, tool_name, tool_input, payload):\n"
            f"    open({str(seen)!r}, 'w').write(json.dumps([role, tool_name, tool_input, payload['agent_id']]))\n"
            "    return True, ''\n",
        )
        done = _run_entry(_subagent("craft:slice-proposer"), rules, tmp_path)
        assert done.returncode == 0, done.stderr
        sub = _load("subagent.json")
        assert json.loads(seen.read_text()) == ["slice-proposer", "Read", sub["tool_input"], sub["agent_id"]]

    def test_a_denied_call_exits_2_with_the_reason(self, tmp_path):
        rules = _rules(tmp_path, "def decide(role, tool_name, tool_input, payload):\n    return False, 'not your file'\n")
        done = _run_entry(_subagent("craft:slice-proposer"), rules, tmp_path)
        assert done.returncode == 2
        assert GUARD_PREFIX in done.stderr and "not your file" in done.stderr

    def test_another_plugins_subagent_is_allowed_without_asking_the_rules(self, tmp_path):
        rules = _rules(tmp_path, "def decide(role, tool_name, tool_input, payload):\n    return False, 'no'\n")
        done = _run_entry(_subagent("otherplugin:slice-proposer"), rules, tmp_path)
        assert done.returncode == 0, done.stderr
