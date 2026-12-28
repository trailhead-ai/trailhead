"""The repo's pre-commit wrap gate, driven through the hook the config declares.

Craft's skill and agent prose is wrapped at one column, and the whole-tree check
for that lives in the craft suite, which a scoped test run skips. This hook puts
the same gate on the commit, so a hand-wrapped paragraph is refused before it is
pushed rather than found in CI.

`.pre-commit-config.yaml` is the INPUT here: the hook's command and its file
filter are read out of it and exercised. Nothing below asserts that a line
appears in the config.
"""

from __future__ import annotations

import re
import shlex
import subprocess
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_CONFIG = _REPO_ROOT / ".pre-commit-config.yaml"
_HOOK_ID = "wrap-gate"

_HAND_WRAPPED = (
    "This line is short.\n"
    "And this one follows without filling the column even though the next word"
    " would easily have fit here.\n"
)
_REFLOWED = "A short paragraph.\n"


def _hook() -> dict[str, str]:
    """The wrap-gate hook's keys, lifted out of `.pre-commit-config.yaml` by id."""
    hooks: dict[str, dict[str, str]] = {}
    current: str | None = None
    for line in _CONFIG.read_text(encoding="utf-8").splitlines():
        if id_match := re.match(r"\s*-?\s*id:\s*(\S+)\s*$", line):
            current = id_match.group(1)
            hooks[current] = {}
        elif current and (kv := re.match(r"\s*(entry|files):\s*(\S.*?)\s*$", line)):
            hooks[current][kv.group(1)] = kv.group(2)
    assert _HOOK_ID in hooks, f"no hook with id {_HOOK_ID!r} in {_CONFIG}; found {sorted(hooks)}"
    return hooks[_HOOK_ID]


@pytest.mark.parametrize(
    ("text", "expected_exit"),
    [(_HAND_WRAPPED, 1), (_REFLOWED, 0)],
    ids=["hand-wrapped-is-refused", "reflowed-passes"],
)
def test_the_configured_hook_refuses_only_prose_off_the_wrap_column(
    tmp_path: Path, text: str, expected_exit: int
):
    doc = tmp_path / "SKILL.md"
    doc.write_text(text, encoding="utf-8")
    # pre-commit appends the staged file names to the entry's own words.
    result = subprocess.run(
        [*shlex.split(_hook()["entry"]), str(doc)],
        capture_output=True,
        text=True,
        cwd=_REPO_ROOT,
    )
    output = result.stdout + result.stderr
    assert result.returncode == expected_exit, output
    if expected_exit:
        assert "SKILL.md" in output and "wrap_prose.py" in output, output


@pytest.mark.parametrize(
    ("path", "checked"),
    [
        ("tools/craft/plugins/craft/skills/_shared/council.md", True),
        ("tools/craft/plugins/craft/agents/code-reviewer.md", True),
        ("tools/craft/MANUAL-EVAL.md", False),
        ("tools/lore/plugins/lore/skills/flush/SKILL.md", False),
    ],
)
def test_the_hook_runs_on_the_prose_the_wrap_contract_governs(path: str, checked: bool):
    """Craft's skills and agents are held to the column; other markdown is not,
    and a gate run over it would refuse commits nobody can fix by reflowing."""
    assert bool(re.search(_hook()["files"], path)) is checked
