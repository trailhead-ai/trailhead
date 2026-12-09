"""plan_shape.check_file: the plan file a designer worker writes, judged before it counts as a report.

A file is judged where the run leaves it, in an attempt folder under a run directory; the folded entries a task may
resolve come from the `plan-inputs.json` the run directory holds.
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import plan_shape  # noqa: E402

FOLDED = "entries: the-spec | folded into task/parent | 2\nF1\n  where: a.py\nF3\n  where: b.py\n"


def task(title, *, depends_on=(), resolves=(), contract=None):
    return {
        "title": title,
        "delivers": f"{title} works.",
        "test_contract": contract or "Extends: none — new file\n\n- the thing is checked.",
        "files": ["tools/craft/plugins/craft/scripts/thing.py"],
        "depends_on": list(depends_on),
        "resolves": list(resolves),
    }


GOOD = {
    "goal": "Ship the thing.",
    "delta_design": "One script and one step.",
    "axioms": ["The engine starts one worker per step."],
    "unknowns": ["Whether the worker writes usable contracts."],
    "reviewability": "Small: two tasks, one surface.",
    "narrowing": None,
    "tasks": [
        task("Read the inputs"),
        task("Write the result", depends_on=["Read the inputs"], resolves=["F1"]),
    ],
    "decisions": [{"id": "D1", "question": "Which store?", "choice": "The file.", "reasoning": "It is local."}],
    "questions": [
        {"id": "Q1", "question": "Should it also page?",
         "options": [{"option": "yes", "cost": "a week"}, {"option": "no", "cost": "none"}],
         "recommendation": "no"}
    ],
    "give_backs": [{"entry": "F3", "reason": "its work would balloon the slice"}],
    "prior_art": [{"name": "Kestra", "what": "pause tasks", "fit": "confirms the shape"}],
    "design_doc": None,
    "design_doc_repo": None,
}


def write(tmp_path, doc, *, folded=FOLDED, raw=None, members=None):
    attempt = tmp_path / "run" / "steps" / "0003-design" / "worker" / "attempt-1"
    attempt.mkdir(parents=True, exist_ok=True)
    if folded is not None:
        inputs = {"folded_entries": folded} if members is None else {"folded_entries": folded, "members": members}
        (tmp_path / "run" / "plan-inputs.json").write_text(json.dumps(inputs))
    path = attempt / "plan.json"
    path.write_text(raw if raw is not None else json.dumps(doc))
    return path


def judged(tmp_path, doc, **kw):
    """The verdict on a plan written where the run leaves it, judged against the run directory's own inputs."""
    return plan_shape.check_file(write(tmp_path, doc, **kw), run_dir=tmp_path / "run")


def variant(change):
    doc = copy.deepcopy(GOOD)
    change(doc)
    return doc


def missing_key(doc):
    del doc["goal"]


def extra_key(doc):
    doc["bonus"] = "x"


def no_extends(doc):
    doc["tasks"][0]["test_contract"] = "- the thing is checked."


def extends_not_first(doc):
    doc["tasks"][0]["test_contract"] = "- first.\nExtends: none — late"


def unknown_dependency(doc):
    doc["tasks"][1]["depends_on"] = ["Nothing like it"]


def a_cycle(doc):
    doc["tasks"][0]["depends_on"] = ["Write the result"]


def a_self_cycle(doc):
    doc["tasks"][0]["depends_on"] = ["Read the inputs"]


def resolve_not_folded(doc):
    doc["tasks"][1]["resolves"] = ["F2"]


def unsafe_title(doc):
    doc["tasks"][0]["title"] = "Read\nthe inputs"


def title_with_a_line_separator(doc):
    doc["tasks"][0]["title"] = "Read\u2028the inputs"
    doc["tasks"][1]["depends_on"] = ["Read\u2028the inputs"]


def title_over_the_length_limit(doc):
    doc["tasks"][0]["title"] = ("read the inputs " * (plan_shape.MAX_TITLE // 10)).strip()
    doc["tasks"][1]["depends_on"] = [doc["tasks"][0]["title"]]


def title_with_a_credential(doc):
    doc["tasks"][0]["title"] = "ghp_" + "a" * 36
    doc["tasks"][1]["depends_on"] = [doc["tasks"][0]["title"]]


def title_with_a_quote(doc):
    doc["tasks"][0]["title"] = 'Read "the" inputs'
    doc["tasks"][1]["depends_on"] = ['Read "the" inputs']


def title_with_a_subshell(doc):
    doc["tasks"][0]["title"] = "Read $(the) inputs"
    doc["tasks"][1]["depends_on"] = ["Read $(the) inputs"]


def title_with_a_parent_segment(doc):
    doc["tasks"][0]["title"] = "Read ../the inputs"
    doc["tasks"][1]["depends_on"] = ["Read ../the inputs"]


def narrowing_without_ids(doc):
    doc["narrowing"] = "Cut the paging."


def narrowing_with_a_line_break(doc):
    doc["narrowing"] = "dropped AC2 — cut\nthe paging"


def narrowing_without_a_reason(doc):
    doc["narrowing"] = "dropped AC2 — "


def title_opening_with_a_dash(doc):
    doc["tasks"][0]["title"] = "-Read the inputs"
    doc["tasks"][1]["depends_on"] = ["-Read the inputs"]


def goal_with_a_control_character(doc):
    doc["goal"] = "Ship\x07 the thing."


def duplicate_title(doc):
    doc["tasks"][1]["title"] = "Read the inputs"
    doc["tasks"][1]["depends_on"] = []


def no_tasks(doc):
    doc["tasks"] = []


def wrong_type(doc):
    doc["axioms"] = "not a list"


def bad_decision_id(doc):
    doc["decisions"][0]["id"] = "X1"


def duplicate_question_id(doc):
    doc["questions"].append(copy.deepcopy(doc["questions"][0]))


def entry_unplaced(doc):
    doc["give_backs"] = []


def entry_resolved_and_given_back(doc):
    doc["give_backs"].append({"entry": "F1", "reason": "also given back"})


def give_back_not_folded(doc):
    doc["give_backs"][0]["entry"] = "F9"


def too_much_prior_art(doc):
    doc["prior_art"] = [{"name": f"n{i}", "what": "w", "fit": "f"} for i in range(4)]


def unsafe_design_doc(doc):
    doc["design_doc"] = "../escape.md"


def unsafe_file_path(doc):
    doc["tasks"][0]["files"] = ["../outside.py"]


VARIANTS = [
    (missing_key, "plan-keys"),
    (extra_key, "plan-keys"),
    (no_extends, "no-extends-line"),
    (extends_not_first, "no-extends-line"),
    (unknown_dependency, "unknown-dependency"),
    (a_cycle, "dependency-cycle"),
    (a_self_cycle, "dependency-cycle"),
    (resolve_not_folded, "resolve-not-folded"),
    (unsafe_title, "unsafe-title"),
    (title_with_a_line_separator, "unsafe-title"),
    (title_over_the_length_limit, "unsafe-title"),
    (title_with_a_credential, "unsafe-title"),
    (title_opening_with_a_dash, "unsafe-title"),
    (title_with_a_quote, "unsafe-title"),
    (title_with_a_subshell, "unsafe-title"),
    (title_with_a_parent_segment, "unsafe-title"),
    (narrowing_without_ids, "bad-narrowing"),
    (narrowing_with_a_line_break, "bad-narrowing"),
    (narrowing_without_a_reason, "bad-narrowing"),
    (goal_with_a_control_character, "unsafe-text"),
    (duplicate_title, "duplicate-title"),
    (no_tasks, "bad-type"),
    (wrong_type, "bad-type"),
    (bad_decision_id, "bad-id"),
    (duplicate_question_id, "bad-id"),
    (entry_unplaced, "entry-unplaced"),
    (entry_resolved_and_given_back, "entry-placed-twice"),
    (give_back_not_folded, "resolve-not-folded"),
    (too_much_prior_art, "too-much-prior-art"),
    (unsafe_design_doc, "bad-design-doc"),
    (unsafe_file_path, "unsafe-path"),
]


def test_a_well_formed_plan_passes(tmp_path):
    assert judged(tmp_path, GOOD) is None


def test_a_plan_with_the_most_prior_art_candidates_passes(tmp_path):
    doc = variant(lambda d: d.update(prior_art=[{"name": f"n{i}", "what": "w", "fit": "f"} for i in range(3)]))

    assert judged(tmp_path, doc) is None


def test_a_plan_with_a_narrowing_a_design_doc_and_no_folds_passes(tmp_path):
    doc = variant(lambda d: d.update(narrowing="dropped AC2 — cut the paging", design_doc="design.md"))
    doc["tasks"][1]["resolves"] = []
    doc["give_backs"] = []

    assert judged(tmp_path, doc, folded="no entries are folded into task/parent") is None


@pytest.mark.parametrize(
    "text, dropped, reason",
    [("dropped AC2 — cut the paging", ["AC2"], "cut the paging"),
     ("dropped AC3, AC10, AC2 — they can ship later", ["AC2", "AC3", "AC10"], "they can ship later")],
    ids=["one-id", "several-ids-in-numeric-order"],
)
def test_a_narrowing_line_reads_back_as_its_dropped_ids_and_reason(text, dropped, reason):
    assert plan_shape.parse_narrowing(text) == (dropped, reason)


@pytest.mark.parametrize("change, code", VARIANTS, ids=[f"{c.__name__}-{k}" for c, k in VARIANTS])
def test_a_malformed_plan_is_refused_with_its_own_reason_code(change, code, tmp_path):
    found = judged(tmp_path, variant(change))

    assert found is not None and found[0] == code, found


@pytest.mark.parametrize(
    "raw",
    ["not json", "[]", json.dumps({**GOOD, "goal": "x" * plan_shape.MAX_PLAN_BYTES})],
    ids=["text", "list", "big"],
)
def test_a_file_that_is_not_one_json_object_within_the_cap_is_refused(raw, tmp_path):
    found = judged(tmp_path, None, raw=raw)

    assert found is not None and found[0] == "plan-not-readable", found


def test_a_resolves_id_is_judged_against_the_entries_the_run_folded(tmp_path):
    doc = variant(lambda d: (d["tasks"][1].update(resolves=["F1", "F3"]), d.update(give_backs=[])))

    assert judged(tmp_path, doc) is None
    found = judged(tmp_path, doc, folded="no entries are folded into task/parent")
    assert found is not None and found[0] == "resolve-not-folded", found


def test_a_resolves_line_with_no_inputs_file_in_the_run_is_refused(tmp_path):
    found = judged(tmp_path, GOOD, folded=None)

    assert found is not None and found[0] == "inputs-missing", found


@pytest.mark.parametrize("planted", [False, True], ids=["nothing-planted", "an-inputs-file-planted-beside-the-plan"])
def test_an_entry_the_run_never_folded_is_refused_whether_or_not_an_inputs_file_is_planted_beside_the_plan(
    planted, tmp_path
):
    doc = variant(lambda d: (d["tasks"][1].update(resolves=["F1", "F3", "F9"]), d.update(give_backs=[])))
    path = write(tmp_path, doc)
    if planted:
        (path.parent / "plan-inputs.json").write_text(json.dumps({"folded_entries": FOLDED + "F9\n  where: c.py\n"}))

    found = plan_shape.check_file(path, run_dir=tmp_path / "run")

    assert found is not None and found[0] == "resolve-not-folded", found


@pytest.mark.parametrize("delivers", ["Resolves spec/the-spec#F3: it ships", "- Resolves spec/the-spec#F3"])
def test_a_delivers_line_that_opens_with_a_resolves_token_is_refused_so_it_cannot_claim_an_entry(delivers, tmp_path):
    doc = variant(lambda d: d["tasks"][0].update(delivers=delivers))

    found = judged(tmp_path, doc)

    assert found is not None and found[0] == "bad-delivers", found


@pytest.mark.parametrize(
    "members, design_doc, repo, code",
    [
        (["app", "site"], "states.md", "site", None),
        ([], "states.md", None, None),
        (["app"], None, None, None),
        (["app"], "states.md", None, "bad-design-doc-repo"),
        (["app"], "states.md", "other", "bad-design-doc-repo"),
        (["app"], "states.md", "../app", "bad-design-doc-repo"),
        ([], "states.md", "app", "bad-design-doc-repo"),
        (["app"], None, "app", "bad-design-doc-repo"),
    ],
    ids=["workspace-member", "single-repo-no-member", "workspace-no-doc", "workspace-doc-without-member",
         "workspace-unknown-member", "workspace-member-path", "single-repo-names-a-member", "member-without-doc"],
)
def test_the_design_docs_repository_is_a_workspace_member_exactly_when_a_doc_is_written_from_a_workspace(
    tmp_path, members, design_doc, repo, code
):
    doc = variant(lambda d: d.update(design_doc=design_doc, design_doc_repo=repo))

    found = judged(tmp_path, doc, members=members)

    assert (found[0] if found else None) == code
