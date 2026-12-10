"""plan_recommend.py: the brief the recommend step's worker reads and the shape check a recommendation file must pass.
The brief tests seed a parent through the in-process LoreRunner and read the file the writer leaves in a run
directory; the shape tests hand shape_problem a recommendation and read the reason-code it names."""

from __future__ import annotations

import json
import stat
import sys
from pathlib import Path

import pytest
from _lore_runner import LoreRunner
from test_plan_view import PARENT, seed_plan

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import plan_prepare  # noqa: E402
import plan_recommend  # noqa: E402
import plan_view  # noqa: E402

PLAN = ("\n## Plan\n\n**Goal:** save notes.\n\n**Calls made alone:**\n"
        "- D1. Where does sync live? | choice: in the client | reasoning: it keeps the server stateless\n\n"
        "**Answers:**\n- Q2. sqlite, for the backups\n\n"
        "**Parked questions:**\n"
        "- Q1. Which store holds notes? | option: sqlite | cost: one file | option: postgres | cost: a server | "
        "recommendation: sqlite\n"
        "- Q2. Which format? | option: json | cost: big | option: text | cost: lossy | recommendation: json\n\n"
        "## Council Review\n\n*Reviewed at:* 2026-12-07T20:10:29Z\n\n*Critical:*\n"
        "- C1. The endpoint has no admin guard (raised by: Security)\n"
        "- C2. Notes are not encrypted (raised by: Security) — *Disposition:* `accepted-as-risk: vpn`\n\n"
        "*Important:* none\n\n*Minor:* none\n")
BODY = "**Value claim:** you can keep notes.\n" + PLAN
CRITERIA = {"AC1": "A note can be saved and read back.", "AC2": "An empty note is refused."}
FINGERPRINT = "a" * 63 + "0"


@pytest.fixture
def lore(tmp_path):
    return LoreRunner(tmp_path / "lore")


@pytest.fixture
def brief(lore, tmp_path):
    seed_plan(lore, BODY)
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / plan_prepare.INPUTS_FILE).write_text(json.dumps(
        {"value_claim": "you can keep notes.", "covers": ["AC1", "AC2"], "criteria": CRITERIA}))
    path = plan_recommend.write_brief(lore, PARENT, run_dir)
    return path, json.loads(path.read_text())


def test_the_brief_lists_exactly_the_open_criticals_unanswered_questions_and_calls(brief):
    _, doc = brief

    assert (doc["open_criticals"], doc["unanswered_questions"], doc["calls_made_alone"]) == (["C1"], ["Q1"], ["D1"])


def test_the_brief_carries_the_value_claim_and_covered_criteria_from_the_plan_inputs(brief):
    _, doc = brief

    assert (doc["value_claim"], doc["covers"], doc["criteria"]) == ("you can keep notes.", ["AC1", "AC2"], CRITERIA)


def test_the_brief_is_the_recommend_inputs_file_with_exactly_its_keys_in_owner_only_mode(brief, tmp_path):
    path, doc = brief

    assert path == tmp_path / "run" / plan_recommend.INPUTS_FILE == tmp_path / "run" / "recommend-inputs.json"
    assert tuple(doc) == plan_recommend.INPUT_KEYS
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_the_brief_names_the_parent_and_its_title(brief):
    _, doc = brief

    assert (doc["parent"], doc["title"]) == (PARENT, "Plan the notes")


def test_the_brief_holds_the_plan_view_and_its_fingerprint(brief, lore):
    _, doc = brief
    view = plan_view.read_plan(lore, PARENT)

    assert doc["view"] == view and doc["fingerprint"] == plan_view.fingerprint(view)


def good(**changes):
    doc = {"fingerprint": FINGERPRINT, "kind": "revise", "reason": "Two Criticals are open and one needs a fix.",
           "reply": "C1 fix add an admin guard to the endpoint", "criticals": ["C1 fix add an admin guard", "C2 accept"]}
    return {**doc, **changes}


def without(key):
    return {k: v for k, v in good().items() if k != key}


def sized(size, unit):
    """Spaced words of `unit` (5 bytes each with the space, `size` a multiple of 5) that hold no credential-like run."""
    return f"{unit} " * (size // len(f"{unit} ".encode()))


LIMIT = plan_recommend.MAX_LINE_BYTES
REFUSED = {
    "a missing key": ("missing-key", without("reply")),
    "an extra key": ("extra-key", {**good(), "note": "x"}),
    "an unknown move kind": ("unknown-kind", good(kind="merge")),
    "a revise with no reply": ("reply-missing", good(kind="revise", reply=None)),
    "an answer with no reply": ("reply-missing", good(kind="answer", reply=None)),
    "an override with no reply": ("reply-missing", good(kind="override", reply="")),
    "an approve with a reply": ("reply-unexpected", good(kind="approve", reply="Q1: sqlite")),
    "a council with a reply": ("reply-unexpected", good(kind="council", reply="Q1: sqlite")),
    "a reason over two lines": ("unsafe-line", good(reason="first line\nsecond line")),
    "a reply with a control character": ("unsafe-line", good(reply="Q1: sqlite\x1b[2J")),
    "a Critical line with a line separator": ("unsafe-line", good(criticals=["C1 accept C2 accept"])),
    "a reason with a bidi override": ("unsafe-line", good(reason="fine \u202etxet")),
    "a reason holding a credential": ("credential-like", good(reason="use api_key=abcd1234efgh5678ijkl for it")),
    "a reply holding a credential": ("credential-like", good(reply="Q1: password=hunter2hunter2")),
    "a Critical line holding a credential": ("credential-like", good(criticals=["C1 accept token=abcd1234efgh5678"])),
    "a Critical line with an unknown verb": ("bad-critical-verb", good(criticals=["C1 approve it"])),
    "a Critical line with no verb": ("bad-critical-verb", good(criticals=["C1"])),
    "a Critical line naming no Critical": ("bad-critical-verb", good(criticals=["accept it"])),
    "a reason over the size limit": ("too-long", good(reason=sized(LIMIT, "word") + "a")),
    "a Critical line over the size limit": ("too-long", good(criticals=["C1 accept " + sized(LIMIT, "word")])),
    "a list where the reason belongs": ("wrong-type", good(reason=["a", "b"])),
    "a number where the reply belongs": ("wrong-type", good(reply=7)),
    "a string where the Criticals belong": ("wrong-type", good(criticals="C1 accept")),
    "a number in the Criticals": ("wrong-type", good(criticals=[1])),
    "an object for the kind": ("wrong-type", good(kind={"a": 1})),
    "a fingerprint that is not 64 hex digits": ("wrong-type", good(fingerprint="abc")),
    "an empty reason": ("wrong-type", good(reason="  ")),
    "a list for the recommendation": ("wrong-type", ["not", "an", "object"]),
}


def test_a_well_formed_recommendation_has_no_problem():
    assert plan_recommend.shape_problem(good()) is None


@pytest.mark.parametrize("doc", [good(kind="approve", reply=None, criticals=[]), good(kind="council", reply=None),
                                 good(kind="answer", reply="Q1: sqlite"), good(kind="override", reply="D1: change it"),
                                 good(criticals=["c1: Dispute - the guard exists", "C12 FIX move it"])],
                         ids=["approve", "council", "answer", "override", "critical-verb-spellings"])
def test_each_move_kind_and_each_accepted_critical_spelling_has_no_problem(doc):
    assert plan_recommend.shape_problem(doc) is None


@pytest.mark.parametrize("code, doc", REFUSED.values(), ids=REFUSED.keys())
def test_a_malformed_recommendation_is_named_by_its_reason_code(code, doc):
    problem = plan_recommend.shape_problem(doc)

    assert problem is not None and problem[0] == code


@pytest.mark.parametrize("unit", ["word", "éé"], ids=["one-byte-letters", "two-byte-letters"])
def test_a_string_of_exactly_the_size_limit_in_bytes_holds(unit):
    assert len(sized(LIMIT, unit).encode()) == LIMIT
    assert plan_recommend.shape_problem(good(reason=sized(LIMIT, unit))) is None


@pytest.mark.parametrize("unit", ["word", "éé"], ids=["one-byte-letters", "two-byte-letters"])
def test_a_string_one_byte_over_the_size_limit_is_refused(unit):
    over = sized(LIMIT, unit) + "a"
    assert len(over.encode()) == LIMIT + 1

    assert plan_recommend.shape_problem(good(reason=over))[0] == "too-long"
