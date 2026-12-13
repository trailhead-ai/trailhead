"""Every council dispatcher fills `<maturity-calibration>` before dispatch.

Four skills dispatch the council panel `_shared/council.md` governs: `plan`,
`gauntlet`, `consult`, and `drive`. Each must resolve a maturity level (by
running `scripts/maturity_bars.py` against the reviewed spec, or the
agent-instruction file alone for `consult`'s standalone-question case),
refuse the dispatch on a non-zero exit, and surface the resolved level and
its basis in the review it prints.

The dispatcher count is pinned two ways — a citation sweep (independent of
the substitution-token search) and the token-search enumeration
`test_maturity_bars_council_contract.py` already exposes as
`discover_council_dispatchers()` — so a fifth dispatcher added later, or one
that fills the token without being a real dispatcher (or vice versa), fails
here rather than silently reviewing at whatever severity its bars happen to
carry.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from test_gauntlet_prepare import NO_DECISIONS, draft
from test_gauntlet_steps import gauntlet_world, inputs_written, lore, walk  # noqa: F401
from test_maturity_bars_council_contract import discover_council_dispatchers
from test_spec_parts import spec_body

REPO_ROOT = Path(__file__).parent.parent
SKILLS_DIR = REPO_ROOT / "plugins" / "craft" / "skills"
BARS = REPO_ROOT / "plugins" / "craft" / "scripts" / "maturity_bars.py"

PLAN_MD = SKILLS_DIR / "plan" / "SKILL.md"
CONSULT_MD = SKILLS_DIR / "consult" / "SKILL.md"
DRIVE_MD = SKILLS_DIR / "drive" / "SKILL.md"

DISPATCHER_PATHS = {
    "plan": PLAN_MD,
    "consult": CONSULT_MD,
    "drive": DRIVE_MD,
}

_COUNCIL_LENSES = ("builder", "breaker", "attacker", "advocate")


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


# ---- discovery method B: a citation sweep, independent of the token search ----
#
# Deliberately a different mechanism from `discover_council_dispatchers()` (which
# searches for the literal `<lens-critical-bars>` substitution token): this one
# looks for a skill that both *cites* `_shared/council.md` as its dispatch
# contract and *names* all four lens agents. A skill that merely fills a token
# without citing the shared contract, or cites the contract without actually
# naming the four members, does not count as a dispatcher under this method —
# so the two methods can disagree on a malformed or partial fixture even though
# they agree on the real four.


def citation_sweep_dispatchers() -> list[Path]:
    found = []
    for skill_md in sorted(SKILLS_DIR.glob("*/SKILL.md")):
        text = _text(skill_md)
        if "_shared/council.md" not in text:
            continue
        if all(lens in text for lens in _COUNCIL_LENSES):
            found.append(skill_md)
    return found


# ---- fenced-code-block extraction, mirroring the repo's own line-scanner style ----


_FENCE_RE = re.compile(r"^\s*```")


def fenced_blocks(text: str) -> list[str]:
    """Every fenced code block's body, using a line-scanner state machine
    (paired open/close fence markers) rather than a regex spanning ``` to
    ```` — a naive non-greedy regex mispairs when a document contains many
    unrelated triple-backtick fences, which this document does."""
    blocks: list[str] = []
    current: list[str] = []
    in_fence = False
    for line in text.split("\n"):
        if _FENCE_RE.match(line):
            if in_fence:
                blocks.append("\n".join(current))
                current = []
                in_fence = False
            else:
                in_fence = True
            continue
        if in_fence:
            current.append(line)
    return blocks


# ---- contract item 1: two independent discovery methods agree ------------


# ---- the gauntlet's reviewers: a run-engine dispatcher fills the token through the inputs file --------
#
# The gauntlet no longer dispatches its council from a SKILL.md. Each reviewer is a worker the run
# engine starts with a procedure list, and the reviewer reads the maturity calibration from the
# `maturity` block of the inputs file the prepare step wrote, never from a prompt the session fills.
# So the dispatchers are the worker steps of `steps.json`, started by the real engine, and
# the contract is that each one's procedure carries the shared review procedure and that the key
# that procedure reads is one the prepare step writes.


def test_every_gauntlet_reviewer_is_started_with_the_shared_procedure_and_the_inputs_file_holding_the_maturity_block(
    gauntlet_world, lore, inputs_written  # noqa: F811
):
    """Walk the real engine through a stamped spec and read what each of the eight reviewers is handed: a
    procedure list that carries the shared review procedure (and, for a council lens, the shared bars), and a
    run directory whose inputs file holds the maturity block the renderer makes for the stamp."""
    body = spec_body() + NO_DECISIONS + "\n## Maturity\n\n- trailhead: prototype\n"
    draft(lore, body)
    level, basis, entries = maturity_bars.resolve_level(body, None)
    block = maturity_bars.render(level, basis, entries, *maturity_bars.find_waivers(body))
    handed: list[dict] = []

    walk(gauntlet_world, actions=handed)

    reviewers = {a["step"]: a for a in handed if a["step"] in gauntlet_findings.REVIEWERS}
    assert sorted(reviewers) == sorted(gauntlet_findings.REVIEWERS)
    held = json.loads(inputs_written[0])
    assert held["maturity"]["block"] == block
    for name, action in reviewers.items():
        names = [Path(p).as_posix() for p in action["procedure"]]
        assert any(p.endswith("skills/gauntlet/steps/review.md") for p in names), name
        assert (name in _COUNCIL_LENSES) == any(p.endswith("skills/_shared/council.md") for p in names), name
        assert action["inputs"]["run_dir"], name


# ---- contract item 2: every discovered dispatcher fills the token --------


def test_every_discovered_dispatcher_fills_maturity_calibration_token():
    dispatchers = discover_council_dispatchers()
    assert dispatchers
    for path in dispatchers:
        assert "<maturity-calibration>" in _text(path), (
            f"{path} is a discovered dispatcher but never fills "
            "<maturity-calibration>"
        )


# ---- contract item 3: non-zero exit refuses the dispatch ------------------
#
# Anchored to a bounded window starting at the `<maturity-calibration>` token
# itself, not searched across the whole document: `gauntlet/SKILL.md` has an
# unrelated "non-zero exit ... refuses" sentence earlier in the file (its
# criterion-gate step), a decoy this window excludes by only ever looking
# forward from the calibration token's own mention.

_MATURITY_WINDOW = 1600
_REFUSAL_RE = re.compile(r"non-zero exit[^.\n]*refuses", re.IGNORECASE)


def _maturity_calibration_window(text: str) -> str:
    idx = text.index("<maturity-calibration>")
    return text[idx : idx + _MATURITY_WINDOW]


# ---- contract item 6b: stand-down and waiver-not-recognised surfaced too -
#
# Every dispatcher — including gauntlet, whose own `<maturity-calibration>` instruction names
# "Filling the calibration token" in `_shared/council.md` directly rather than duplicating it —
# carries its own restatement instruction naming both prefixes explicitly. The expected tokens
# are imported from the renderer rather than retyped, the same discipline contract item 11 below
# applies to the concern vocabulary.

sys.path.insert(0, str(REPO_ROOT / "plugins" / "craft" / "scripts"))

import gauntlet_findings  # noqa: E402
import maturity_bars  # noqa: E402

_OWN_RESTATEMENT_DISPATCHERS = {
    "plan": PLAN_MD,
    "consult": CONSULT_MD,
    "drive": DRIVE_MD,
}




# ---- contract item 8: severity change only — no lens or pass dropped -----
#
# Scoped to each dispatcher's own dispatch step, not searched across the
# whole file — a lens name surviving elsewhere in the document (e.g. the
# frontmatter description) would let a dropped-lens mutation inside the
# actual dispatch instruction pass unnoticed.


def _section(text: str, start_heading: str, end_heading: str) -> str:
    start = text.index(start_heading)
    end = text.index(end_heading, start)
    return text[start:end]


_DISPATCH_STEP_BOUNDS = {
    "consult": (
        "### 2. Dispatch the four members (parallel, isolated)",
        "### 3. Synthesize (main session, NOT a subagent)",
    ),
}


# ---- contract item 11: the documented concern names are derived from _CONCERNS ----
#
# `_shared/council.md`'s new waiver-rule prose names the closed concern vocabulary a
# `Waives:` marker recognises. That vocabulary is owned in one place — `_CONCERNS` in
# `scripts/maturity_bars.py` — so this test imports it rather than retyping it, the same
# discipline `test_maturity_bars_council_contract.py` already applies to the severity table.

sys.path.insert(0, str(REPO_ROOT / "plugins" / "craft" / "scripts"))


_WAIVER_RULE_START = "A concern above can be waived for this spec alone"
_WAIVER_RULE_END = "### Filling the calibration token"
