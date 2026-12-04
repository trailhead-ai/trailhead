"""The craft eval runner block grants the commands the run-directory agents run.

A grant is a Bash permission rule: `*` matches any text, a rule with no `*` matches the
command exactly. An eval case whose agent runs a script is denied by the runner unless one
grant admits the command, so the grants are checked against the command shapes the agents
and the controller really issue, and against commands they must not admit.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

GATE = Path(__file__).parent.parent / "plugins" / "craft" / "evals" / "eval-gate.json"
GRANTS = json.loads(GATE.read_text(encoding="utf-8"))["runner"]["allow_tools"]


def admits(grants: list[str], command: str) -> bool:
    for grant in grants:
        m = re.fullmatch(r"Bash\((.*)\)", grant)
        if m and re.fullmatch(".*".join(re.escape(p) for p in m.group(1).split("*")), command):
            return True
    return False


@pytest.mark.parametrize(
    "command",
    [
        "/p/scripts/run_dir.py ensure --task t --repo .",
        "/p/scripts/run_dir.py put --task t --repo . --kind build < /tmp/x/report.md",
        "/p/scripts/run_dir.py check --task t --repo . --child c --kind gate",
        "/p/scripts/run_dir.py marks --task t --repo .",
        "/p/scripts/evidence.py committed --repo . --branch b --base abc1234 --sha def5678 --run-dir /r --out /r/evidence-committed.json",
        "/p/scripts/evidence.py clean --repo . --branch b --run-dir /r --out /r/evidence-clean.json",
        "/p/scripts/record.py status --task t --to done",
        "/p/scripts/record.py decision --run-dir /r < /tmp/x/note.txt",
        "git rev-parse --show-toplevel",
        "ls /w/repo/.claude/rules",
        "ls -a .claude/rules/",
        "realpath /w/repo/docs/house-rules.md",
    ],
)
def test_the_runner_admits_a_script_command_the_loop_issues(command):
    assert admits(GRANTS, command), f"no runner grant admits: {command}"


@pytest.mark.parametrize(
    "command",
    [
        "rm -rf /tmp/x",
        "/p/scripts/run_dir.pyc put",
        "/p/scripts/evidence.sh clean",
        "python3 /p/scripts/other.py x",
        "ls /etc",
        "git rev-parse HEAD",
        "realpathx /w/x",
    ],
)
def test_the_runner_refuses_a_command_no_loop_script_issues(command):
    assert not admits(GRANTS, command), f"a runner grant admits: {command}"
