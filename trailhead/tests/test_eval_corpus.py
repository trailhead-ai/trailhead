"""Structural hygiene for every tool's behavioural eval corpus.

`docs/eval-protocol.md` defines the shape an eval case takes: a directory holding
an `expected.md` written before any arm runs, plus a non-empty `fixtures/` the run
is pointed at. This suite pins that shape across every tool, so a case that would
be unrunnable — or worse, one whose verdict was written after the fact and cannot
be told apart from one that was not — fails the test suite and CI.

**What this cannot check.** Whether a case is worth running, whether its fixture is
contaminated by the prose's own worked example, and whether `expected.md` was
genuinely written first are all judgment calls that no structural check reaches.
They are the reader's job, and `docs/eval-protocol.md` says how to do it. This
suite is the floor, not the standard.

A tool with no cases is not a failure — an empty corpus is an honest report that
nobody has written an eval for that tool yet. The `README.md` each corpus carries
is scaffolding, not a case, and is skipped.

**Runner shape.** Every case directory under `tools/*/plugins/*/evals/` carries a
`case.yaml` and is run by the plugin eval runner; a hand-run case is not accepted.
This is a hygiene check on case shape, not a security control; it fails the test
suite and CI, not a commit.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_TOOLS = ["lore", "camp", "craft", "portage", "outpost", "trailhead", "docket"]
_PROTOCOL = _REPO_ROOT / "docs" / "eval-protocol.md"

_RUNNER_GUIDANCE = (
    "write a runner case per docs/eval-protocol.md; prose outside a plugin (a user "
    "ruleset, CLAUDE.md) cannot be loaded by the runner, so record that limitation "
    "in the task instead of writing a hand-run case"
)


def _check_runner_shape(root: Path) -> list[str]:
    """Violations of the rule that every case is runner-shaped.

    `root` is a repository root; cases are the directories under
    `tools/*/plugins/*/evals/`. Plain files beside them (README.md, eval-gate.json,
    scaffold.sh) are not cases.
    """
    violations = []
    for evals in sorted(root.glob("tools/*/plugins/*/evals")):
        tool = evals.parent.parent.parent.name
        for case in _case_dirs(evals):
            if not (case / "case.yaml").is_file():
                violations.append(f"{tool}:{case.name} has no case.yaml; {_RUNNER_GUIDANCE}")
    return violations


def _case_dirs(evals: Path) -> list[Path]:
    """The case directories of a corpus; a `_`-prefixed directory (`_lib`) holds helpers shared by cases."""
    return sorted(d for d in evals.iterdir() if d.is_dir() and not d.name.startswith("_"))


def _corpus(tool: str) -> Path:
    return _REPO_ROOT / "tools" / tool / "plugins" / tool / "evals"


def _cases(tool: str) -> list[Path]:
    corpus = _corpus(tool)
    if not corpus.is_dir():
        return []
    return _case_dirs(corpus)


_CASES = [(tool, case) for tool in _TOOLS for case in _cases(tool)]


@pytest.mark.parametrize(
    "tool,case", _CASES, ids=[f"{t}:{c.name}" for t, c in _CASES] or None
)
# inert-gate: allow eval corpus is test material; its shape has no runnable consumer
def test_every_eval_case_is_runnable(tool: str, case: Path):
    """A case missing either half cannot be dispatched at all."""
    expected = case / "expected.md"
    assert expected.is_file(), (
        f"{tool}:{case.name} has no expected.md — the pass condition is what "
        "stops a result being retrofitted into a pass"
    )
    fixtures = case / "fixtures"
    assert fixtures.is_dir(), f"{tool}:{case.name} has no fixtures/ directory"
    assert any(fixtures.iterdir()), (
        f"{tool}:{case.name} has an empty fixtures/, so an arm has nothing to run against"
    )


@pytest.mark.parametrize(
    "tool,case", _CASES, ids=[f"{t}:{c.name}" for t, c in _CASES] or None
)
# inert-gate: allow eval corpus is test material; its shape has no runnable consumer
def test_every_expected_verdict_states_its_subject_and_pass_condition(tool: str, case: Path):
    """An `expected.md` that names neither is not a pre-registered verdict — it is
    a note, and it cannot be graded against.
    """
    text = (case / "expected.md").read_text(encoding="utf-8").lower()
    assert "under test" in text, (
        f"{tool}:{case.name}'s expected.md never says what is under test"
    )
    assert "pass condition" in text or "pass:" in text, (
        f"{tool}:{case.name}'s expected.md states no pass condition, so a run "
        "cannot be graded against it"
    )


# inert-gate: allow eval corpus is test material; its shape has no runnable consumer
def test_the_protocol_the_corpora_point_at_exists():
    """Every MANUAL-EVAL.md sends its reader here; a dead link makes the rules
    unreachable at exactly the moment someone is authoring a case.
    """
    assert _PROTOCOL.is_file(), f"missing {_PROTOCOL.relative_to(_REPO_ROOT)}"


def _case(root: Path, tool: str, name: str, *, runner: bool) -> Path:
    case = root / "tools" / tool / "plugins" / tool / "evals" / name
    (case / "fixtures").mkdir(parents=True)
    (case / "expected.md").write_text("under test: x\npass condition: y\n")
    (case / "fixtures" / "f.txt").write_text("x")
    if runner:
        (case / "case.yaml").write_text("name: x\n")
    return case


def test_hand_shaped_case_is_a_violation(tmp_path: Path):
    _case(tmp_path, "lore", "new-case", runner=False)
    violations = _check_runner_shape(tmp_path)
    assert len(violations) == 1
    assert "lore:new-case" in violations[0]
    assert "runner case" in violations[0]
    assert "docs/eval-protocol.md" in violations[0]
    assert "outside a plugin" in violations[0]
    assert "record that limitation" in violations[0]


def test_runner_shaped_case_is_allowed(tmp_path: Path):
    _case(tmp_path, "craft", "ported-case", runner=True)
    assert _check_runner_shape(tmp_path) == []


def test_only_the_hand_shaped_case_beside_a_runner_case_is_reported(tmp_path: Path):
    _case(tmp_path, "craft", "runner-case", runner=True)
    _case(tmp_path, "craft", "hand-case", runner=False)
    violations = _check_runner_shape(tmp_path)
    assert len(violations) == 1
    assert "craft:hand-case" in violations[0]


def test_an_underscore_directory_of_shared_helpers_is_skipped_but_a_hand_case_beside_it_is_reported(tmp_path: Path):
    evals = tmp_path / "tools" / "craft" / "plugins" / "craft" / "evals"
    (evals / "_lib").mkdir(parents=True)
    (evals / "_lib" / "extract_step.sh").write_text("#!/bin/sh")
    _case(tmp_path, "craft", "hand-case", runner=False)
    violations = _check_runner_shape(tmp_path)
    assert len(violations) == 1
    assert "craft:hand-case" in violations[0]


def test_corpus_readme_and_gate_file_are_not_cases(tmp_path: Path):
    evals = tmp_path / "tools" / "lore" / "plugins" / "lore" / "evals"
    evals.mkdir(parents=True)
    (evals / "README.md").write_text("scaffolding")
    (evals / "eval-gate.json").write_text("{}")
    (evals / "scaffold.sh").write_text("#!/bin/sh")
    assert _check_runner_shape(tmp_path) == []


# inert-gate: allow the real corpus is the seam: it proves the checker is wired to the tree
def test_real_corpus_is_runner_shaped():
    assert _check_runner_shape(_REPO_ROOT) == []


# The runner reads a regex grader's `pattern` and `flags` and builds a JavaScript
# RegExp from them, so a pattern only Python accepts (an inline `(?m)`, say) throws
# at grading time on every run and scores the grader as failed. The check compiles
# each one with node, the engine the runner uses.
_NODE = shutil.which("node")
_COMPILE_JS = (
    "const items = JSON.parse(require('fs').readFileSync(0, 'utf8'));"
    "const bad = [];"
    "for (const [where, pattern, flags] of items) {"
    "  try { new RegExp(pattern, flags); } catch (e) { bad.push(where + ': ' + e.message); }"
    "}"
    "process.stdout.write(JSON.stringify(bad));"
)


def _frontmatter_scalar(text: str, key: str) -> str | None:
    """A single-line scalar from a grader's frontmatter: bare, or YAML single-quoted."""
    match = re.search(rf"^{key}:[ \t]*(.*)$", text.split("\n---", 1)[0], re.M)
    if match is None:
        return None
    value = match.group(1).strip()
    if len(value) >= 2 and value[0] == value[-1] == "'":
        return value[1:-1].replace("''", "'")
    return value


def _check_regex_graders(root: Path) -> list[str]:
    """Regex graders under `tools/*/plugins/*/evals/*/graders/` whose pattern and flags
    a JavaScript RegExp refuses, each named by its path from `root` and the error."""
    items = []
    for grader in sorted(root.glob("tools/*/plugins/*/evals/*/graders/*.md")):
        text = grader.read_text(encoding="utf-8")
        if _frontmatter_scalar(text, "type") != "regex":
            continue
        pattern = _frontmatter_scalar(text, "pattern")
        if pattern is None:
            continue
        items.append([str(grader.relative_to(root)), pattern, _frontmatter_scalar(text, "flags") or ""])
    if not items:
        return []
    assert _NODE is not None, "node is required to compile a JavaScript RegExp"
    done = subprocess.run(
        [_NODE, "-e", _COMPILE_JS], input=json.dumps(items), capture_output=True, text=True, check=True
    )
    return json.loads(done.stdout)


_needs_node = pytest.mark.skipif(_NODE is None, reason="node is not installed")


def _grader(root: Path, name: str, frontmatter: str) -> None:
    graders = root / "tools" / "craft" / "plugins" / "craft" / "evals" / "a-case" / "graders"
    graders.mkdir(parents=True, exist_ok=True)
    (graders / f"{name}.md").write_text(f"---\n{frontmatter}---\n")


@_needs_node
def test_a_regex_grader_javascript_refuses_is_reported_and_its_valid_neighbours_are_not(tmp_path: Path):
    _grader(tmp_path, "inline-flag", "type: regex\npattern: '(?m)^## Done'\ntarget:\n  source: file\n  path: x.log\n")
    _grader(tmp_path, "flag-field", "type: regex\npattern: '^## Done'\nflags: m\n")
    _grader(tmp_path, "not-regex", "type: llm\npattern: '(?m)ignored'\n")
    problems = _check_regex_graders(tmp_path)
    assert len(problems) == 1
    assert problems[0].startswith("tools/craft/plugins/craft/evals/a-case/graders/inline-flag.md: ")
    assert "Invalid regular expression" in problems[0]


@_needs_node
def test_a_flag_javascript_does_not_know_is_reported(tmp_path: Path):
    _grader(tmp_path, "bad-flag", "type: regex\npattern: 'x'\nflags: mx\n")
    assert len(_check_regex_graders(tmp_path)) == 1


@_needs_node
def test_every_regex_grader_compiles_as_the_runner_compiles_it():
    """A grader that throws scores every run as failed, whatever the run did."""
    assert _check_regex_graders(_REPO_ROOT) == []
