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
    doc = {"fingerprint": FINGERPRINT, "kind": "revise",
           "reason": "Two Criticals are open and one needs a fix.",
           "reply": "C1 fix add an admin guard to the endpoint",
           "criticals": ["C1 fix add an admin guard", "C2 accept"]}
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


def test_a_credential_in_a_task_body_reaches_the_brief_redacted_while_the_fingerprint_covers_the_unscrubbed_view(
        lore, tmp_path):
    secret = "token=abcd1234efgh5678"
    seed_plan(lore, BODY)
    from test_plan_view import rewrite
    kids = [n for n in plan_view.read_plan(lore, PARENT)["tasks"]]
    rewrite(lore, kids[0]["name"].removeprefix("task/"), "a note can be saved.", f"a note can be saved with {secret}.")
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / plan_prepare.INPUTS_FILE).write_text(json.dumps(
        {"value_claim": f"keep notes {secret}", "covers": ["AC1"], "criteria": {"AC1": "A note saves."}}))

    path = plan_recommend.write_brief(lore, PARENT, run_dir)
    doc = json.loads(path.read_text())

    assert secret not in path.read_text()
    assert "[redacted]" in doc["view"]["tasks"][0]["delivers"] and "[redacted]" in doc["value_claim"]
    assert doc["fingerprint"] == plan_view.fingerprint(plan_view.read_plan(lore, PARENT))


# --- the judge -------------------------------------------------------------------------------------------------

def make_view(**changes):
    view = {"parent": PARENT, "title": "Plan the notes",
            "tasks": [{"name": "task/first", "title": "First", "delivers": "a note saves", "test_contract": "- t",
                       "files": "a.py", "depends_on": []}],
            "calls": [{"id": "D1", "question": "Where does sync live?"}],
            "questions": [{"id": "Q1", "answer": None}, {"id": "Q2", "answer": "json"}],
            "criticals": [{"id": "C1", "disposition": None}, {"id": "C2", "disposition": "accepted-as-risk: vpn"}],
            "downgrades": [], "narrowing": "", "pending": False}
    return {**view, **changes}


def settled(view):
    """The view with nothing blocking approval."""
    return make_view(questions=[{"id": "Q2", "answer": "json"}], criticals=[{"id": "C2", "disposition": "x"}])


def rec(view, **changes):
    doc = {"fingerprint": plan_view.fingerprint(view), "kind": "council", "reason": "Review it again.",
           "reply": None, "criticals": []}
    return {**doc, **changes}


def reasons(judged):
    return [code for code, _ in judged.not_shown]


def test_a_recommendation_that_breaks_the_shape_is_not_shown_with_the_shape_reason_and_never_raises():
    view = make_view()
    for bad, code in ((rec(view, note="x"), "extra-key"), (rec(view, reason=3), "wrong-type"),
                      ({k: v for k, v in rec(view).items() if k != "kind"}, "missing-key"), ("junk", "wrong-type")):
        judged = plan_recommend.judge(bad, view)

        assert (judged.move, judged.criticals, reasons(judged)) == (None, [], [code])


def test_a_fresh_fingerprint_with_a_valid_move_is_shown_with_its_kind_reason_and_reply():
    view = make_view()
    judged = plan_recommend.judge(rec(view, kind="answer", reply="Q1: sqlite", reason="Sqlite fits."), view)

    assert judged.move == {"kind": "answer", "reason": "Sqlite fits.", "reply": "Q1: sqlite"} and not judged.not_shown


@pytest.mark.parametrize("change", [
    {"criticals": [{"id": "C1", "disposition": "disputed: x"}, {"id": "C2", "disposition": "y"}]},
    {"questions": [{"id": "Q1", "answer": "sqlite"}, {"id": "Q2", "answer": "json"}]},
    {"tasks": [{"name": "task/first", "title": "First", "delivers": "a note saves", "test_contract": "- other",
                "files": "a.py", "depends_on": []}]}], ids=["disposition", "answer", "task-contract"])
def test_a_move_made_before_one_view_field_changed_is_not_shown_as_stale(change):
    old = make_view()
    judged = plan_recommend.judge(rec(old), make_view(**change))

    assert judged.move is None and reasons(judged) == ["stale"]


@pytest.mark.parametrize("change, blocker", [
    ({"pending": True}, "approve-blocked-pending"),
    ({"criticals": [{"id": "C1", "disposition": None}]}, "approve-blocked-critical"),
    ({"questions": [{"id": "Q1", "answer": None}]}, "approve-blocked-question")],
    ids=["pending", "open-critical", "unanswered-question"])
def test_approve_is_refused_while_each_blocker_holds_and_names_it(change, blocker):
    view = {**settled(make_view()), **change}
    judged = plan_recommend.judge(rec(view, kind="approve"), view)

    assert judged.move is None and reasons(judged) == [blocker]


NO_BLOCKERS = {"pending": False, "unreviewed": False, "critical": [], "question": []}


@pytest.mark.parametrize("blocked, code", [
    ({"unreviewed": True}, "approve-blocked-unreviewed"),
    ({"pending": True}, "approve-blocked-pending"),
    ({"critical": ["C1"]}, "approve-blocked-critical"),
    ({"question": ["Q1"]}, "approve-blocked-question")],
    ids=["unreviewed", "pending", "critical", "question"])
def test_approve_is_refused_when_the_callers_own_blocker_list_holds_what_the_view_does_not_show(blocked, code):
    view = settled(make_view())
    judged = plan_recommend.judge(rec(view, kind="approve"), view, {**NO_BLOCKERS, **blocked})

    assert judged.move is None and reasons(judged) == [code]


def test_approve_is_shown_when_the_callers_blocker_list_holds_nothing_and_other_moves_ignore_it():
    view = settled(make_view())
    clear = plan_recommend.judge(rec(view, kind="approve"), view, NO_BLOCKERS)
    other = plan_recommend.judge(rec(view, kind="revise", reply="add a guard"), view,
                                 {**NO_BLOCKERS, "unreviewed": True})

    assert clear.move["kind"] == "approve" and not clear.not_shown
    assert other.move["kind"] == "revise" and not other.not_shown


@pytest.mark.parametrize("pending, held, shown", [
    (False, None, False), (True, None, True), (False, {**NO_BLOCKERS, "pending": True}, True)],
    ids=["not-pending", "view-pending", "record-pending"])
def test_council_is_shown_only_for_a_council_pending_plan_and_refused_with_its_own_code_otherwise(
    pending, held, shown
):
    view = make_view(pending=pending)
    judged = plan_recommend.judge(rec(view), view, held)

    assert (judged.move is not None, reasons(judged)) == (shown, [] if shown else ["council-not-pending"])


@pytest.mark.parametrize("offered, shown", [(True, True), (False, False)], ids=["offered", "not-offered"])
def test_council_follows_whether_the_stop_offers_it_when_the_caller_says_so(offered, shown):
    view = make_view(pending=False)
    judged = plan_recommend.judge(rec(view), view, None, council_offered=offered)

    assert (judged.move is not None, reasons(judged)) == (shown, [] if shown else ["council-not-pending"])


def test_approve_with_nothing_blocking_is_shown():
    view = settled(make_view())
    judged = plan_recommend.judge(rec(view, kind="approve"), view)

    assert judged.move["kind"] == "approve" and not judged.not_shown


@pytest.mark.parametrize("kind, reply, code", [
    ("answer", "Q2: yes", "answer-target"), ("answer", "Q9: yes", "answer-target"),
    ("answer", "change the store", "answer-target"),
    ("override", "D9: no", "override-target"), ("override", "Q1: no", "override-target"),
    ("revise", "Q1: sqlite", "revise-reply"), ("revise", "C1 accept vpn", "revise-reply"),
    ("revise", "C2 fix later", "revise-reply"), ("revise", "C9 fix it", "revise-reply"),
    ("revise", "C1 dispute: no", "revise-reply"), ("revise", "C1 fix", "revise-reply")])
def test_a_reply_that_does_not_fit_the_current_plan_is_refused(kind, reply, code):
    view = make_view()
    judged = plan_recommend.judge(rec(view, kind=kind, reply=reply), view)

    assert judged.move is None and reasons(judged) == [code]


@pytest.mark.parametrize("kind, reply", [("override", "D1: keep it in the server"), ("revise", "add an admin guard"),
                                         ("revise", "change: add an admin guard"), ("revise", "C1 fix: add a guard")])
def test_a_reply_that_fits_the_current_plan_is_shown(kind, reply):
    view = make_view()

    assert plan_recommend.judge(rec(view, kind=kind, reply=reply), view).move["reply"] == reply


def test_critical_lines_are_kept_for_open_criticals_and_dropped_for_settled_or_unknown_ones_with_a_reason():
    view = make_view(pending=True)
    lines = ["C1 fix add a guard", "C2 accept again", "C7 accept"]
    judged = plan_recommend.judge(rec(view, criticals=lines), view)

    assert judged.criticals == ["C1 fix add a guard"]
    assert reasons(judged) == ["critical-not-open", "critical-not-open"]


def test_a_critical_line_that_does_not_parse_to_its_id_and_verb_is_dropped():
    view = make_view(pending=True)
    judged = plan_recommend.judge(rec(view, criticals=["C1 fix", "C1 dispute"]), view)

    assert judged.criticals == [] and reasons(judged) == ["critical-line-unparsable"] * 2


def test_a_lowercase_critical_id_is_judged_like_its_uppercase_form():
    view = make_view(pending=True)
    judged = plan_recommend.judge(rec(view, criticals=["c1 fix add a guard", "c2 accept", "c7: Accept"]), view)

    assert judged.criticals == ["c1 fix add a guard"]
    assert reasons(judged) == ["critical-not-open", "critical-not-open"]


def test_a_critical_line_whose_parsed_id_or_verb_differs_from_the_one_it_states_is_dropped(monkeypatch):
    view = make_view(pending=True)
    real = plan_recommend.plan_reply.parse
    swapped = {"C1 fix add a guard": ("C2", "fix"), "C1 accept": ("C1", "dispute")}

    def parse(text):
        reply = real(text)
        if text in swapped:
            ident, verb = swapped[text]
            reply.criticals[0] = plan_recommend.plan_reply.CriticalLine(1, ident, verb, "x")
        return reply

    monkeypatch.setattr(plan_recommend.plan_reply, "parse", parse)
    judged = plan_recommend.judge(rec(view, criticals=list(swapped)), view)

    assert judged.criticals == [] and reasons(judged) == ["critical-line-unparsable"] * 2


def _critical_line_variants():
    for ident in ("C1", "c1", "C2", "c12", "C99"):
        for sep in (" ", "  ", "\t", ": ", ":", " : ", ":  "):
            for verb in ("accept", "Accept", "DISPUTE", "fix", "Fix"):
                for words in ("", " words here", " - words", " — words", ": words"):
                    yield f"{ident}{sep}{verb}{words}"


def test_judge_never_raises_on_any_shape_valid_critical_line_variant():
    view = make_view()
    judged_any = 0
    for line in _critical_line_variants():
        recommendation = rec(view, criticals=[line])
        if plan_recommend.shape_problem(recommendation):
            continue
        judged = plan_recommend.judge(recommendation, view)
        judged_any += 1

        assert len(judged.criticals) + len(judged.not_shown) >= 1, line
    assert judged_any > 100


def test_a_refused_move_keeps_its_critical_lines_and_a_kept_move_can_come_with_dropped_ones():
    view, pending = make_view(), make_view(pending=True)
    refused = plan_recommend.judge(rec(view, kind="approve", criticals=["C1 fix add a guard"]), view)
    kept = plan_recommend.judge(rec(pending, criticals=["C2 accept"]), pending)

    assert (refused.move, refused.criticals) == (None, ["C1 fix add a guard"]) and reasons(refused) == [
        "approve-blocked-critical"]
    assert kept.move["kind"] == "council" and kept.criticals == []
