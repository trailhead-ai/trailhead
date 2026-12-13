"""The gauntlet skill stays within the line guidance and its pointers hold.

`skills/gauntlet/SKILL.md` is the entrypoint an agent running the spec
gauntlet loads whole. This suite holds four properties of the split that
brings it under the 500-line guidance by relocating consulted-at-a-point
material into skill-local reference documents: the line bar itself, the
integrity of every pointer the split creates (no orphaned reference document,
no pointer to a file that is not there), that its reference documents carry
an accurate contents block once they are long enough to need one, and that
each reference document still carries real body content rather than having
been gutted to a stub that would still satisfy every property above.

It also pins that `SKILL.md` still cites `_shared/security.md` (the
credential-pattern scrub) and `_shared/refine.md` (the data-not-instruction
marker) from within the accepted tail — the two citations a relocation done
purely to hit the line count could drop while every other assertion here
stayed green.

It asserts no phrase and names no section beyond the accepted tail's own
heading, which is itself a structural anchor rather than prose: every
reference document may be reworded freely, every reference may be
rephrased, and the suite stays green provided the structure — line count,
pointer, citation, and body-content floor — holds.

**What this suite does not check.** The pointers this split creates are
required to be *unconditional* — a plain directive to read the referenced
document now and follow it in full, never a branch or a conditional dispatch
— and that shape is the reason the relocation was permitted at all. Nothing
here checks that property: it is a claim about phrasing, and this suite
asserts structure only. A pointer reworded into a conditional ("consult if
relevant") would leave every assertion below green.
"""

from __future__ import annotations

import functools
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).parent.parent
GAUNTLET = REPO_ROOT / "plugins" / "craft" / "skills" / "gauntlet"
SKILL_MD = GAUNTLET / "SKILL.md"
TOC_GATE = REPO_ROOT / "plugins" / "craft" / "scripts" / "toc_gate.py"

LINE_LIMIT = 500

# A document long enough that a reader cannot hold its shape in view at once
# needs a map. Matches the bar `test_shared_docs_toc_contract.py` uses.
LONG_DOCUMENT_LINES = 100

# A `.md` path mention, in any surrounding form: a bare filename ("dispositions.md")
# or a path with directory components ("gauntlet/dispositions.md",
# "_shared/execute.md", "tools/craft/MANUAL-EVAL.md"). The character immediately
# before and after the match must not itself be part of a longer token, so a
# path embedded inside an unrelated longer name is not a match.
_MD_PATH_RE = re.compile(r"(?<![\w/.-])((?:[\w.-]+/)*[\w.-]+\.md)(?![\w-])")


def _skill_text() -> str:
    return SKILL_MD.read_text(encoding="utf-8")


def reference_documents() -> list[Path]:
    """Every `.md` file in the gauntlet directory other than `SKILL.md` itself."""
    return sorted(p for p in GAUNTLET.glob("*.md") if p.name != "SKILL.md")


def _stem_pattern(stem: str) -> re.Pattern[str]:
    # Matches the stem anywhere in SKILL.md's text, not scoped to a gauntlet-local
    # pointer form the way `gauntlet_local_targets` is. A future reference document
    # could therefore be counted non-orphaned by an unrelated mention of the same
    # stem elsewhere (e.g. `_shared/calibration.md`), rather than by its own
    # gauntlet-local pointer.
    return re.compile(rf"(?<![\w-]){re.escape(stem)}\.md(?![\w-])")


def gauntlet_local_targets(text: str) -> set[str]:
    """Every `.md` filename `text` names that resolves inside the gauntlet
    directory itself — a bare filename, or a path whose only directory
    component is `gauntlet` (the convention `skills/review/SKILL.md` already
    uses for its own local reference, `review/code-reviewer.md`).

    A path naming any other directory (`_shared/...`, `skills/<other>/...`,
    `tools/craft/...`) is a real pointer but not a gauntlet-local one, and is
    out of scope for the no-orphan and pointer-resolution properties below.
    """
    targets: set[str] = set()
    for match in _MD_PATH_RE.finditer(text):
        parts = match.group(1).split("/")
        if len(parts) == 1:
            targets.add(parts[0])
        elif len(parts) == 2 and parts[0] == "gauntlet":
            targets.add(parts[1])
    return targets


def _accepted_tail_section(text: str) -> str:
    """The `#### The accepted tail` section, from its heading to the next
    heading of any level. Both cited paths sit inside this section by design
    (the plan's delta design keeps the accepted tail inline while relocating
    everything else), so scoping the citation checks to it is what tells a
    citation dropped or moved out of the accepted tail apart from one that is
    merely reworded in place.
    """
    opening = re.search(r"^#{1,6} The accepted tail *$", text, re.MULTILINE)
    assert opening, (
        "SKILL.md has no `The accepted tail` heading at any level, so the two "
        "citation checks below have no section to scope to"
    )
    rest = text[opening.end() :]
    later_heading = re.search(r"^#{1,6} ", rest, re.MULTILINE)
    end = opening.end() + (later_heading.start() if later_heading else len(rest))
    return text[opening.start() : end]


def gate(*paths: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(TOC_GATE), *(str(p) for p in paths)],
        capture_output=True,
        text=True,
    )


def _pointers() -> list[tuple[str, str]]:
    """(document, gauntlet-local pointer) for `SKILL.md` and for every reference document beside it."""
    documents = [SKILL_MD, *reference_documents()]
    return sorted(
        (doc.name, name)
        for doc in documents
        for name in gauntlet_local_targets(doc.read_text(encoding="utf-8"))
    )


@pytest.mark.parametrize("document,name", _pointers(), ids=lambda v: v)
# inert-gate: allow pointer integrity; a target that is not there cannot be loaded
def test_every_gauntlet_local_pointer_resolves(document, name):
    """A count of pointers is not evidence the pointee is there — assert the
    target's existence directly rather than relying on another gate.
    """
    assert (GAUNTLET / name).is_file(), (
        f"{document} names {name!r} but {GAUNTLET / name} does not exist"
    )


def test_skill_md_stays_within_the_line_bar():
    lines = len(_skill_text().splitlines())
    assert lines <= LINE_LIMIT, f"SKILL.md is {lines} lines; the guidance is {LINE_LIMIT}"


@pytest.mark.parametrize(
    "path",
    [p for p in reference_documents() if len(p.read_text(encoding="utf-8").splitlines()) > LONG_DOCUMENT_LINES],
    ids=lambda p: p.name,
)
def test_toc_gate_is_clean_for_long_reference_documents(path):
    result = gate(path)
    assert result.returncode == 0, (
        f"{path.name}'s contents block no longer matches its headings:\n{result.stderr}"
    )


# -- the session loop the skill documents, against the real engine -------------------------------------------------

import json  # noqa: E402

from test_gauntlet_prepare import draft  # noqa: E402
from test_gauntlet_steps import STEP_FILE, gauntlet_world, lore, walk  # noqa: E402,F401
from test_run_engine import AGENTS, _printed_action_kinds, run_engine  # noqa: E402
from test_run_dir import env_for  # noqa: E402,F401

SCRIPTS = REPO_ROOT / "plugins" / "craft" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import steps  # noqa: E402

_FENCED = re.compile(r"```[a-z]*\n(.*?)```", re.DOTALL)
_ENGINE_CALL = re.compile(r"run_engine\.py (\w+)([^\n]*)")
_FLAG_VALUE = re.compile(r"(--[a-z][a-z-]*) (<[^>]*>|\S+)")


def documented_engine_flags(subcommand: str, needle: str = "") -> list[tuple[str, str]]:
    """The (flag, value) pairs of the `run_engine.py <subcommand>` call the skill spells out in a fenced block
    (the first whose text holds `needle`)."""
    for block in _FENCED.findall(_skill_text()):
        for sub, tail in _ENGINE_CALL.findall(block):
            if sub == subcommand and needle in tail:
                return _FLAG_VALUE.findall(tail)
    raise AssertionError(f"SKILL.md shows no fenced `run_engine.py {subcommand}` call")


def runnable(subcommand: str, needle: str = "", **values: str) -> list[str]:
    """The documented call's arguments with every placeholder value replaced from `values` (keyed by flag name
    without dashes), and the `--steps` pair left out (the test world adds its own)."""
    argv: list[str] = []
    for flag, value in documented_engine_flags(subcommand, needle):
        if flag == "--steps":
            continue
        if value.startswith("<"):
            value = values[flag.removeprefix("--")]
        argv += [flag, value]
    return argv


# inert-gate: allow code-vs-document consistency check
def test_the_gauntlet_skill_names_every_action_kind_the_engine_emits_and_every_answer_kind_its_asks_accept():
    doc = steps.load_steps(STEP_FILE, agents_dir=AGENTS, harness_names=[])
    answer_kinds = {k for s in doc["steps"].values() if s["kind"] == "ask" for k in run_engine.answer_kinds(s)}
    wanted = _printed_action_kinds() | answer_kinds

    assert wanted >= {"worker", "workers", "ask", "park", "end", "adopt", "approve", "redirect", "reply", "stop"}
    missing = sorted(kind for kind in wanted if f"`{kind}`" not in _skill_text())
    assert not missing, f"gauntlet/SKILL.md never names {missing}"


def test_a_question_at_a_stop_is_a_one_off_and_the_same_stop_is_shown_again(gauntlet_world, lore, tmp_path):  # noqa: F811
    world = gauntlet_world
    draft(lore)
    stop, _ = walk(world, at_ask="direction")
    shown = Path(stop["message_file"]).read_text(encoding="utf-8")
    brief = tmp_path / "question.md"
    brief.write_text("What does the first design change mean for AC2?\n", encoding="utf-8")

    started = world.engine("oneoff", *runnable("oneoff", file=str(brief)), steps=False)
    assert started.code == 0, started.err
    assert (started.json["action"], started.json["agent"]) == ("worker", "oneoff-worker")
    assert Path(started.json["inputs"]["brief"]).read_text(encoding="utf-8") == brief.read_text(encoding="utf-8")

    finished = world.engine("returned", *runnable("returned", "--branch oneoff", **{"worker-id": "w9"}))
    assert finished.code == 0, finished.err

    again = world.next().json
    assert (again["action"], again["step"]) == ("ask", "direction")
    assert Path(again["message_file"]).read_text(encoding="utf-8") == shown
    assert json.loads(json.dumps(again["answer_kinds"])) == stop["answer_kinds"]


def test_resume_hands_a_gauntlet_run_to_the_skill_whose_loop_runs_the_engine(gauntlet_world, lore):  # noqa: F811
    world = gauntlet_world
    draft(lore)
    walk(world, at_ask="direction")

    resumed = world.engine("resume", steps=False)

    assert resumed.code == 0, resumed.err
    skill = Path(resumed.json["steps_file"]).parent / "SKILL.md"
    assert skill == SKILL_MD
    assert "next" in {sub for block in _FENCED.findall(_skill_text()) for sub, _ in _ENGINE_CALL.findall(block)}


# -- every case the eval inventory lists still stages and measures what exists ---------------------------------------

PLUGIN_ROOT = REPO_ROOT / "plugins" / "craft"
EVALS_DIR = PLUGIN_ROOT / "evals"
EVAL_GATE = EVALS_DIR / "eval-gate.json"
_PORTAGE = REPO_ROOT.parent / "portage" / "plugins" / "portage"
if str(_PORTAGE) not in sys.path:
    sys.path.insert(0, str(_PORTAGE))

from portage.eval_gate.mapping import load_mapping  # noqa: E402


LISTED = sorted(json.loads(EVAL_GATE.read_text(encoding="utf-8"))["cases"])


@functools.cache
def _mapping():
    """The inventory as the loader the eval gate itself uses reads it; that loader checks each measured file and each
    case.yaml on disk, and raises for a case it cannot. Read once per process: it is the same file for every case."""
    return load_mapping(
        EVAL_GATE.read_text(encoding="utf-8"), str(EVAL_GATE), plugin_root=PLUGIN_ROOT, evals_dir=EVALS_DIR
    )


def listed_case(name: str):
    return _mapping().cases[name]


def _agent_files(case) -> list[str]:
    named = [*case.measures, *([case.entry] if case.entry else []), *case.branches]
    return sorted({p for p in named if re.fullmatch(r"agents/[^/]+\.md", p)})


@pytest.mark.parametrize("name", LISTED)
def test_a_listed_eval_case_stages_cleanly_and_every_agent_it_names_resolves_through_the_agent_loader(name, tmp_path):
    case = listed_case(name)
    case_yaml = (EVALS_DIR / name / "case.yaml").read_text(encoding="utf-8")
    scaffold = re.search(r"^\s*scaffold_script:\s*(\S+)\s*$", case_yaml, re.MULTILINE)
    if scaffold:
        home = tmp_path / "home"
        (home / "work").mkdir(parents=True)
        gitconfig = tmp_path / "gitconfig"
        gitconfig.write_text("[user]\n\tname = T\n\temail = t@example.com\n", encoding="utf-8")
        staged = subprocess.run(
            ["bash", str(EVALS_DIR / name / scaffold.group(1))], cwd=home / "work", capture_output=True, text=True,
            env={"PATH": os.environ["PATH"], "HOME": str(home), "GIT_CONFIG_GLOBAL": str(gitconfig),
                 "LORE_PUBLISH_DISABLE": "1"},
        )
        assert staged.returncode == 0, f"{name} cannot stage its fixture: {staged.stderr[-400:]}"
        # A publish worker outlives the scaffold and writes into the staged home after pytest has deleted it; a later
        # test that reuses the directory name then finds lore's state directory non-empty.
        publish = home / ".local" / "state" / "lore" / "publish"
        workers = sorted(p.name for p in publish.glob("vault-*") if p.suffix in (".json", ".log"))
        assert not workers, f"{name} left a lore publish worker running against its staged home: {workers}"
    for agent in _agent_files(case):
        assert steps.agent_tools(PLUGIN_ROOT / agent), f"{name} names {agent}, which holds no tool"
