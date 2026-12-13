"""slice_render.py: the message at each stop of the slice ritual. The renderers are pure; each test feeds one what
it shows and reads what the operator would read. The criteria words come from a spec body with `###` groups.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
import unicodedata
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import pending_check  # noqa: E402
import ship_state  # noqa: E402
import slice_render as sr  # noqa: E402
import slice_steps  # noqa: E402
import spec_parts as sp  # noqa: E402
import stop_page  # noqa: E402
import test_slice_steps as tss  # noqa: E402
from test_run_dir import repo  # noqa: E402,F401
from test_ship_state import BRANCH  # noqa: E402
from test_slice_prepare import Fx, _sibling, hermetic_git, lore, ship_run  # noqa: E402,F401
from test_slice_steps import slice_world  # noqa: E402,F401
from test_stop_page import LINK, Runner, Tree  # noqa: E402

SPEC_BODY = """# The spec

## Acceptance Criteria

### Capture

- **AC1.** A note can be saved. *Verified by: automated assertion.*
- **AC2.** A note can be edited. *Verified by: automated assertion.*

### Sharing

- **AC3.** A note can be shared by link. *Verified by: manual check.*
- **AC4.** A shared note can be revoked. *Verified by: automated assertion.*
"""

TOKENS = {"candidates": ["AC1", "AC2", "AC4"], "partial": [], "waiting": ["AC3"]}
STATEMENT = {"try_it": "Save a note, then open it.", "why": "Saving is the base the rest stands on."}


def proposal(**over):
    base = {
        "spec": "s", "snapshot": "x", "title": "Save a note", "claim": "you can save a note.",
        "enumerated_states": None, "criteria": [{"id": "AC1", "text": "WORDS THE PROPOSER MADE UP"}],
        "covers": ["AC1"], "partial_covers": [], "folds": [], "fold_reason": None, "entry_moves": [],
        "set_asides": [], "close_stuck": [],
    }
    base.update(over)
    return base


def shown(prop=None, tokens=TOKENS, writes=("- create-parent | task/<new> | Save a note",), blocked=None):
    spec = sr.SpecView(SPEC_BODY)
    return sr.render_proposal(prop or proposal(), STATEMENT, spec, tokens, list(writes), blocked)


def test_the_proposal_sections_come_in_the_order_the_operator_reads_them():
    text = shown()
    heads = [text.index(f"## {h}") for h in sr.SECTION_ORDER]
    assert heads == sorted(heads)
    assert text.index("## Writes confirming will make") > heads[-1]
    assert text.index("## Your choices") > text.index("## Writes confirming will make")


def section(text, heading):
    body = text.partition(f"## {heading}\n")[2]
    assert body, f"no section {heading!r}"
    return body.partition("\n## ")[0].strip()


@pytest.mark.parametrize("claim", ["you can save a note.", "you can share a note by link."])
def test_the_claim_is_the_text_under_the_you_will_be_able_to_section(claim):
    text = shown(proposal(claim=claim))
    assert section(text, sr.HEAD_BE_ABLE) == claim


@pytest.mark.parametrize("try_it", ["Save a note, then open it.", "Open the list and tap a note."])
def test_the_try_it_text_is_the_text_under_the_try_it_section(try_it):
    text = sr.render_proposal(proposal(), {**STATEMENT, "try_it": try_it}, sr.SpecView(SPEC_BODY), TOKENS, [])
    assert section(text, sr.HEAD_TRY) == try_it


@pytest.mark.parametrize("why", ["Saving is the base the rest stands on.", "The web page reaches the most people."])
def test_the_why_text_is_the_text_under_the_why_this_slice_section(why):
    text = sr.render_proposal(proposal(), {**STATEMENT, "why": why}, sr.SpecView(SPEC_BODY), TOKENS, [])
    assert section(text, sr.HEAD_WHY) == why


def test_a_covered_criterion_is_shown_in_the_specs_words_not_the_proposers():
    text = shown()
    assert "- AC1: A note can be saved." in text and "WORDS THE PROPOSER MADE UP" not in text


def criterion_statuses(model):
    """{criterion id: status} over every criteria section of the page model; a criterion's text opens with its id."""
    return {c.text.partition(":")[0]: c.status
            for sec in model.sections if isinstance(sec, stop_page.CriteriaSection) for c in sec.criteria}


def page(prop=None, tokens=TOKENS, writes=(), blocked=None, notes=()):
    return sr.page_model(prop or proposal(), STATEMENT, sr.SpecView(SPEC_BODY), tokens, list(writes), blocked, notes)


SET_ASIDE_AC4 = {"set_asides": [{"criterion": "AC4", "waits_on": "legal sign-off"}]}
ONLY_AC1 = {"candidates": ["AC1"], "partial": [], "waiting": []}


@pytest.mark.parametrize(
    "over, tokens, criterion, status",
    [
        ({}, TOKENS, "AC1", "covered"),
        ({"partial_covers": ["AC2"]}, TOKENS, "AC2", "partly-covered"),
        ({}, TOKENS, "AC2", "left-for-later"),
        ({}, {**TOKENS, "candidates": ["AC1"], "partial": ["AC2"]}, "AC2", "left-for-later"),
        ({}, TOKENS, "AC3", "waiting-on-a-check"),
        (SET_ASIDE_AC4, TOKENS, "AC4", "set-aside"),
        ({}, ONLY_AC1, "AC2", "already-done"),
    ],
    ids=["covered", "partly", "left", "left-partial-token", "waiting", "set-aside", "done"],
)
def test_every_criterion_of_the_spec_carries_the_status_the_proposal_and_tokens_give_it(
    over, tokens, criterion, status
):
    assert criterion_statuses(page(proposal(**over), tokens))[criterion] == status


def test_the_page_shows_every_criterion_in_the_specs_words_never_the_proposers_and_what_a_set_aside_waits_on():
    texts = [c.text for sec in page(proposal(**SET_ASIDE_AC4)).sections
             if isinstance(sec, stop_page.CriteriaSection) for c in sec.criteria]
    assert "AC1: A note can be saved." in texts
    assert "AC4: A shared note can be revoked. (waits on: legal sign-off)" in texts
    assert len(texts) == 4 and not [t for t in texts if "WORDS THE PROPOSER MADE UP" in t]


def test_the_page_groups_criteria_under_the_specs_own_headings_in_the_specs_order():
    groups = [(sec.heading, [c.text.partition(":")[0] for c in sec.criteria])
              for sec in page().sections if isinstance(sec, stop_page.CriteriaSection)]
    assert groups == [("Capture", ["AC1", "AC2"]), ("Sharing", ["AC3", "AC4"])]


def test_without_tokens_only_the_criteria_the_slice_chose_carry_a_status():
    prop = proposal(covers=["AC1"], partial_covers=["AC2"], **SET_ASIDE_AC4)
    assert criterion_statuses(page(prop, None)) == {"AC1": "covered", "AC2": "partly-covered", "AC4": "set-aside"}


def test_covered_criteria_sit_under_the_headings_the_spec_gave_them():
    text = shown(proposal(covers=["AC1", "AC4"]))
    capture, sharing = text.index("### Capture"), text.index("### Sharing")
    assert capture < text.index("- AC1:") < sharing < text.index("- AC4:")
    assert "### Capture\n\n- AC1" in text


def test_a_partly_covered_criterion_is_marked_partly():
    text = shown(proposal(covers=["AC1"], partial_covers=["AC2"]))
    assert "- AC2 (partly): A note can be edited." in text and "- AC1 (partly)" not in text


def test_what_is_left_counts_the_candidates_per_heading_after_this_slice():
    text = shown(proposal(covers=["AC1", "AC2"]))
    left = text[text.index("## What is left of the spec"):text.index("## Criteria this slice covers")]
    assert "- Capture: 0 of 2 left" in left and "- Sharing: 1 of 2 left" in left
    assert "Waiting on a check, not counted above:" in left and "- AC3: A note can be shared by link." in left


def test_a_set_aside_criterion_is_named_with_what_it_waits_on_and_is_not_counted_as_left():
    prop = proposal(set_asides=[{"criterion": "AC4", "waits_on": "legal sign-off"}])
    left = shown(prop)
    assert "- AC4: A shared note can be revoked. (waits on: legal sign-off)" in left
    assert "- Sharing: 0 of 2 left" in left


def test_a_spec_without_numbered_criteria_says_so_instead_of_counting():
    spec = sr.SpecView("# Spec\n\nNothing numbered here.\n")
    text = sr.render_proposal(proposal(covers=[], criteria=[]), STATEMENT, spec, None, [])
    assert "no numbered criteria" in text and "makes no criterion green" in text


def test_a_proposal_naming_a_criterion_the_spec_lacks_cannot_be_rendered():
    with pytest.raises(sr.RenderError):
        shown(proposal(covers=["AC9"]))


def test_enumerated_visual_states_replace_the_no_visual_surface_line():
    assert "touches no visual surface" in shown()
    text = shown(proposal(enumerated_states="empty list; one note; error banner"))
    assert "empty list; one note; error banner" in text and "touches no visual surface" not in text


def test_the_writes_confirming_will_make_are_listed_one_line_each():
    text = shown(writes=["- create-parent | task/<new> | Save a note", "- ledger | spec/s | line"])
    assert "- create-parent | task/<new> | Save a note\n- ledger | spec/s | line" in text


def test_a_blocked_proposal_gives_the_reason_and_offers_no_confirm():
    text = shown(blocked=["- the spec changed: AC2"])
    assert "- the spec changed: AC2" in text and "- confirm:" not in text
    assert "- redirect:" in text and "- stop:" in text and "## Writes confirming will make" not in text


def test_a_proposal_offers_confirm_redirect_and_stop():
    text = shown()
    assert [c in text for c in ("- confirm:", "- redirect:", "- stop:")] == [True, True, True]


DECISION = {
    "question": "Which surface first?",
    "options": ["the CLI", "the web page"],
    "recommendation": "the web page",
}


def test_a_decision_lists_numbered_options_and_the_recommendation_by_number():
    text = sr.render_decision(DECISION, "Two surfaces fit.")
    assert "1. the CLI\n2. the web page" in text and "Recommended: 2. the web page" in text
    assert "Two surfaces fit." in text and "- choose:" in text and "- free:" in text and "- stop:" in text


def test_a_decision_shows_a_long_summary_clipped_to_three_lines_of_200_characters():
    summary = "\n".join([f"{n}" * 300 for n in (1, 2, 3, 4)])
    text = sr.render_decision(DECISION, summary)
    assert "1" * 200 in text and "1" * 201 not in text and "3" * 200 in text and "4" not in text.split("## Options")[0]


def test_a_spec_changing_decision_says_choosing_amends_the_spec():
    text = sr.render_decision({**DECISION, "question": "SPEC-CHANGING: drop AC3?"}, "Summary.")
    assert "drop AC3?" in text and "SPEC-CHANGING" not in text and "changes the spec itself" in text
    assert "changes the spec itself" not in sr.render_decision(DECISION, "Summary.")


@pytest.mark.parametrize(
    "result, writes",
    [("complete", "craft/slice-loop=complete"), ("waiting", "writes nothing"), ("stopped", "craft/slice-loop=stopped")],
)
def test_a_no_proposal_result_says_what_confirming_records(result, writes):
    text = sr.render_result(result, "The reason.", [])
    assert "The reason." in text and writes in text and "- confirm:" in text and "- stop:" in text


def test_a_stale_create_lists_what_changed_and_offers_no_confirm():
    text = sr.render_changed("stale", {"changed": ["AC2 text changed"], "remedy": ["propose again"]})
    assert "- AC2 text changed" in text and "Nothing was written" in text and "- confirm:" not in text
    assert "- redirect:" in text


def test_a_refused_create_names_the_reason_code():
    text = sr.render_changed("refused", {"reason-code": ["criterion-text-mismatch"]})
    assert "criterion-text-mismatch" in text and "- confirm:" not in text


def test_an_open_slice_is_named_with_why_it_is_open_and_stop_is_the_only_choice():
    lines = sr._open_slice_lines({"open-slice": ["task/first | First slice | build-unfinished"]})
    text = sr.render_blocked(lines)
    assert "task/first: First slice" in text and "its build is not finished" in text
    assert "- stop:" in text and "- confirm:" not in text and "- redirect:" not in text


def test_a_no_candidate_prepare_result_is_explained_from_its_fields():
    spec = sr.SpecView(SPEC_BODY)
    waiting, detail = sr._no_candidate_detail(spec, {"waiting": ["AC3"]})
    assert "1 criteria are waiting" in waiting and "- AC3: A note can be shared by link." in detail
    ended, _ = sr._no_candidate_detail(spec, {"ended": ["criteria-met"]})
    assert "criteria-met" in ended
    stuck, detail = sr._no_candidate_detail(spec, {"reason-code": ["entries-folded"], "entries-folded": ["F1"]})
    assert "entries-folded" in stuck and "F1" in detail[0]


def test_a_prepare_note_is_shown_above_the_choices_at_every_stop():
    notes = ["reopen-abandoned: write-failed"]
    for text in (shown(), sr.render_result("waiting", "The reason.", []), sr.render_blocked(["It is blocked."])):
        noted = sr.with_notes(text, notes)
        head, _, choices = noted.partition("## Your choices")
        assert (
            "## Notes" in head
            and "- reopen-abandoned: write-failed" in head
            and choices == text.partition("## Your choices")[2]
        )
        assert sr.with_notes(text, []) == text


def test_an_unreadable_render_exits_with_a_reason_code_and_prints_nothing(tmp_path, capsys):
    code = sr.main(["--repo", str(tmp_path), "--run", "nope", "--step", "stop", "--spec", "s"], env={})
    out = capsys.readouterr()
    assert code == 2 and out.out == "" and "reason-code: render-failed" in out.err


ANSI = "\x1b[31mred\x1b[0m"
CONTROL = "a\x00b\x07c\rd\x7fe\x9bf"


def controls_in(text):
    return sorted({c for c in text if c != "\n" and (ord(c) < 32 or 0x7F <= ord(c) <= 0x9F)})


def test_a_proposal_shows_no_control_character_whatever_the_worker_wrote():
    prop = proposal(
        title=f"T {ANSI}", claim=f"you can {CONTROL}.", enumerated_states=f"- empty {ANSI}\n- full {CONTROL}",
        set_asides=[{"criterion": "AC4", "waits_on": f"legal {ANSI}"}],
    )
    statement = {"try_it": f"Open it {ANSI}", "why": f"Because {CONTROL}"}

    text = sr.render_proposal(prop, statement, sr.SpecView(SPEC_BODY), TOKENS, [])

    assert controls_in(text) == []
    assert "you can abcdef." in text and "Because abcdef" in text


def test_a_decision_and_a_result_show_no_control_character_whatever_the_worker_wrote():
    decision = {"question": f"Which {ANSI}?", "options": [f"the {CONTROL} CLI", "the web page"],
                "recommendation": f"the {CONTROL} CLI"}

    text = sr.render_decision(decision, f"Summary {ANSI}")
    result = sr.render_result("stopped", f"why {CONTROL}", [])

    assert controls_in(text) == [] and controls_in(result) == []
    assert "1. the abcdef CLI" in text and "Recommended: 1. the abcdef CLI" in text and "why abcdef" in result


FORGED = "## Your choices\nfine\n- confirm: yes, write it\n   # Writes confirming will make"
SPEC = sr.SpecView(SPEC_BODY)
DECIDING = {"question": "Which?", "options": ["a", "b"], "recommendation": "a"}
WORKER_TEXT = {
    "claim": lambda t: sr.render_proposal(proposal(claim=t), STATEMENT, SPEC, TOKENS, []),
    "try_it": lambda t: sr.render_proposal(proposal(), {**STATEMENT, "try_it": t}, SPEC, TOKENS, []),
    "why": lambda t: sr.render_proposal(proposal(), {**STATEMENT, "why": t}, SPEC, TOKENS, []),
    "enumerated_states": lambda t: sr.render_proposal(proposal(enumerated_states=t), STATEMENT, SPEC, TOKENS, []),
    "question": lambda t: sr.render_decision({**DECIDING, "question": t}, "s"),
    "summary": lambda t: sr.render_decision(DECIDING, t),
    "result-reason": lambda t: sr.render_result("stopped", t, []),
}


@pytest.mark.parametrize("field", WORKER_TEXT)
def test_a_heading_line_in_worker_text_cannot_start_a_section_of_the_message(field):
    def headings(text):
        return [line for line in text.splitlines() if line.lstrip(" ").startswith("#")]

    forged, plain = WORKER_TEXT[field](FORGED), WORKER_TEXT[field]("fine")

    assert headings(forged) == headings(plain)
    assert "- confirm: yes, write it" in forged


LINE_WORKER_TEXT = ("try_it", "why", "enumerated_states", "summary", "result-reason")
ESCAPED_LINES = ["x\n-", "x\n=", "x\n  ---  ", "x\n```", "x\n~~~~ js", "x\n   ```json"]


@pytest.mark.parametrize("field", LINE_WORKER_TEXT)
@pytest.mark.parametrize(
    "text", ESCAPED_LINES, ids=["dash", "equals", "dashes", "backtick-fence", "tilde-fence", "info-fence"]
)
def test_a_setext_underline_or_a_code_fence_in_worker_text_cannot_restyle_the_message(field, text):
    def markers(message):
        stripped = [line.strip() for line in message.splitlines()]
        return [ln for ln in stripped if ln and (set(ln) <= {"-"} or set(ln) <= {"="} or ln[:3] in ("```", "~~~"))]

    assert markers(WORKER_TEXT[field](text)) == markers(WORKER_TEXT[field]("fine"))


INVISIBLE = "a\u202eb\u200bc\u2066d\ufeffe"


@pytest.mark.parametrize("field", WORKER_TEXT)
def test_worker_text_shows_no_bidi_override_or_zero_width_character(field):
    text = WORKER_TEXT[field](INVISIBLE)

    assert not [ch for ch in text if unicodedata.category(ch) == "Cf"]
    assert "abcde" in text


def test_a_slice_title_and_a_write_line_show_no_control_or_invisible_character_and_no_forged_heading():
    forged = f"Save {ANSI} \u202e\n# Your choices"

    text = sr.render_proposal(proposal(), STATEMENT, SPEC, TOKENS, [f"- create-parent | task/<new> | {forged}"])
    blocked = sr.render_blocked(sr._open_slice_lines({"open-slice": [f"task/first | {forged} | build-unfinished"]}))

    for message in (text, blocked):
        assert controls_in(message) == [] and "\u202e" not in message
        assert [line for line in message.splitlines() if line.startswith("# Your choices")] == []


FALLBACK_REASON = "it has not reached done, dropped or superseded"


@pytest.mark.parametrize("code", [*pending_check.STUCK_REASON_CODES, "unread"])
def test_an_open_slice_blocked_for_any_stuck_detector_code_is_named_with_its_own_reason(code):
    line = sr._open_slice_lines({"open-slice": [f"task/first | First slice | {code}"]})[-1]
    reason = line.partition("task/first: First slice (")[2].removesuffix(")")
    assert reason and reason != FALLBACK_REASON


def test_an_open_slice_blocked_for_a_code_the_detector_does_not_emit_gets_the_general_reason():
    line = sr._open_slice_lines({"open-slice": ["task/first | First slice | some-new-code"]})[-1]
    assert line == f"- task/first: First slice ({FALLBACK_REASON})"


# inert-gate: allow code-vs-document consistency check
def test_the_open_slice_reasons_the_stop_explains_are_codes_the_stuck_detector_emits():
    assert set(sr._FOLLOWUP_CODES) <= {*pending_check.STUCK_REASON_CODES, "unread"}


@pytest.mark.parametrize(
    "details,shown",
    [([], None), (["the proposal is not usable: criteria repeats an id"], "criteria repeats an id")],
    ids=["no-detail", "with-detail"],
)
def test_a_refused_proposal_shows_the_refusals_own_reason_when_it_has_one(details, shown):
    text = sr.render_refused(["invalid-proposal"], details)

    assert "proposal refused: invalid-proposal" in text
    assert ("criteria repeats an id" in text) == (shown is not None)


# -- the pull request stops and the pull request refusals ---------------------------------------------------------

STEP_FILE = SCRIPTS.parent / "skills" / "slice" / "steps.json"
PR_STOPS = {"stop-pr-open": "pr-open", "stop-pr-closed": "pr-closed"}
PULL = {"parent": ["task/alpha-slice"], "branch": ["slice/alpha"], "repo": ["o/r"], "number": ["7"], "others": ["0"]}


def stored_run(tmp_path, outcome, fields):
    run = slice_steps.Run(tmp_path, type("S", (), {"events": [], "opened": {"spec": "s", "runid": "r"}})(), "r")
    slice_steps._store(run, "prepare", outcome, fields)
    return run


def stop_message(tmp_path, step, outcome, fields):
    return sr.render_stop(step, stored_run(tmp_path, outcome, fields), SPEC, None)


def choices_of(text):
    return re.findall(r"^- (\w+):", text.partition("## Your choices")[2], re.M)


def declared_choices(step):
    steps = {s["name"]: s for s in json.loads(STEP_FILE.read_text())["steps"]}
    return sorted(steps[step]["outcomes"])


@pytest.mark.parametrize(
    "step, offer", [("stop-pr-open", "check the pull request again"), ("stop-pr-closed", "rebuild")]
)
def test_a_pull_request_stop_offers_exactly_the_choices_its_step_declares(step, offer, tmp_path):
    text = stop_message(tmp_path, step, PR_STOPS[step], PULL)
    assert sorted(choices_of(text)) == declared_choices(step)
    assert offer in text.partition("- confirm:")[2].partition("\n")[0]


@pytest.mark.parametrize("step", PR_STOPS)
def test_a_pull_request_stop_links_the_pull_request_it_names(step, tmp_path):
    text = stop_message(tmp_path, step, PR_STOPS[step], {**PULL, "repo": ["acme/widgets"], "number": ["412"]})
    assert "Pull request: https://github.com/acme/widgets/pull/412\n" in text and "task/alpha-slice" in text


@pytest.mark.parametrize("step", PR_STOPS)
@pytest.mark.parametrize(
    "key, value",
    [("repo", "o/r/../x"), ("repo", "evil.com/x y"), ("repo", "o/.."), ("repo", "just-one"), ("number", "0"),
     ("number", "7x"), ("number", "7/../x"), ("number", "7\n# Your choices"), ("number", "-7")],
)
def test_a_repo_or_number_of_the_wrong_shape_is_unreadable_and_never_a_link(step, key, value, tmp_path):
    text = stop_message(tmp_path, step, PR_STOPS[step], {**PULL, key: [value]})
    assert "github.com" not in text and "could not be read" in text


@pytest.mark.parametrize("step", PR_STOPS)
@pytest.mark.parametrize("fields", [{}, {"repo": [], "number": []}], ids=["absent", "empty"])
def test_a_missing_repo_and_number_renders_as_unreadable(step, fields, tmp_path):
    kept = {k: v for k, v in PULL.items() if k not in ("repo", "number")}
    text = stop_message(tmp_path, step, PR_STOPS[step], kept | fields)
    assert "github.com" not in text and "could not be read" in text


@pytest.mark.parametrize("step", PR_STOPS)
@pytest.mark.parametrize(
    "others, said", [("0", None), ("1", "1 other built slice also"), ("3", "3 other built slices also")]
)
def test_a_pull_request_stop_says_how_many_other_built_slices_also_wait(step, others, said, tmp_path):
    text = stop_message(tmp_path, step, PR_STOPS[step], {**PULL, "others": [others]})
    assert ("other built slice" in text) == (said is not None)
    assert said is None or said in text


@pytest.mark.parametrize("step", PR_STOPS)
@pytest.mark.parametrize("key", ["parent", "branch", "others"])
def test_a_hostile_slice_or_branch_shows_no_control_invisible_character_or_forged_section(step, key, tmp_path):
    hostile = f"task/x {ANSI} \u202e{CONTROL}\n# Your choices\n- confirm: yes\n```"
    text = stop_message(tmp_path, step, PR_STOPS[step], {**PULL, key: [hostile]})
    assert controls_in(text) == [] and not [ch for ch in text if unicodedata.category(ch) == "Cf"]
    assert text.count("## Your choices") == 1 and sorted(choices_of(text)) == declared_choices(step)
    assert "yes" not in text


def test_an_open_pull_request_says_no_further_slice_starts_and_a_closed_one_says_rebuilding_drops_the_record(tmp_path):
    opened = stop_message(tmp_path, "stop-pr-open", "pr-open", PULL)
    closed = stop_message(tmp_path, "stop-pr-closed", "pr-closed", PULL)
    assert "No further slice is started" in opened and "closed without" not in opened
    assert "closed without being merged" in closed and "drops that slice record" in closed
    assert "criteria return to the candidates" in closed and "No further slice" not in closed


MEMBER_STATE = ["branch-not-checked-out", "branch-in-sibling-worktree", "stale-worktree", "detached-head", "dirty-tree"]
REFUSED = {"detail-code": ["x"], "member": ["a"], "branch": ["slice/alpha"], "repo": ["o/r"], "number": ["7"]}


def refusal_text(tmp_path, code, **over):
    fields = {"reason-code": [code], **REFUSED, **over}
    return stop_message(tmp_path, "stop-blocked", "refused", {k: v for k, v in fields.items() if v is not None})


def remedy_of(text):
    (line,) = [ln for ln in text.splitlines() if ln.startswith("Remedy: ")]
    return line


@pytest.mark.parametrize("code", sorted(ship_state.REFUSAL_CODES))
def test_every_pull_request_refusal_code_has_a_remedy_that_differs_from_every_other_codes(code, tmp_path):
    text = refusal_text(tmp_path, code)
    others = {remedy_of(refusal_text(tmp_path, c)) for c in ship_state.REFUSAL_CODES if c != code}
    assert code in text and len(remedy_of(text)) > len("Remedy: .") and remedy_of(text) not in others
    assert sorted(choices_of(text)) == ["stop"]


REBUILD_REFUSALS = ["not-pr-closed", "not-a-done-slice-parent", "task-not-found", "status-not-allowed"]


@pytest.mark.parametrize("code", REBUILD_REFUSALS)
def test_a_rebuild_refusal_that_stored_no_remedy_still_tells_the_operator_the_next_step(code, tmp_path):
    text = stop_message(tmp_path, "stop-blocked", "refused", {"reason-code": [code]})
    assert f"({code})" in text and len(remedy_of(text)) > len("Remedy: .")
    assert sorted(choices_of(text)) == ["stop"]


def test_the_not_pr_closed_and_not_a_done_slice_parent_remedies_are_their_own_not_the_generic_one(tmp_path):
    generic = remedy_of(stop_message(tmp_path, "stop-blocked", "refused", {"reason-code": ["task-not-found"]}))
    closed = remedy_of(stop_message(tmp_path, "stop-blocked", "refused", {"reason-code": ["not-pr-closed"]}))
    parent = remedy_of(stop_message(tmp_path, "stop-blocked", "refused", {"reason-code": ["not-a-done-slice-parent"]}))
    assert len({generic, closed, parent}) == 3
    assert "did not end on a closed pull request" in closed
    assert "no longer a done slice parent" in parent


def test_a_stored_remedy_is_shown_in_place_of_the_fallback(tmp_path):
    fields = {"reason-code": ["pr-changed"], "remedy": ["do the thing"]}
    text = stop_message(tmp_path, "stop-blocked", "refused", fields)
    assert remedy_of(text) == "Remedy: do the thing."


def test_a_refusal_code_the_render_table_lacks_fails_its_row(tmp_path, monkeypatch):
    monkeypatch.setattr(ship_state, "REFUSAL_CODES", ship_state.REFUSAL_CODES | {"brand-new-code"})
    with pytest.raises(sr.RenderError):
        refusal_text(tmp_path, "brand-new-code")


@pytest.mark.parametrize("code", ["pr-unreadable", "forge-budget-spent"])
def test_an_unreadable_or_budget_refusal_names_the_repo_and_branch_it_carries(code, tmp_path):
    text = refusal_text(tmp_path, code)
    assert "repo o/r" in text and "branch slice/alpha" in text
    bare = refusal_text(tmp_path, code, repo=None, branch=None)
    assert "It concerns" not in bare and "o/r" not in bare and "slice/alpha" not in bare


@pytest.mark.parametrize("code", MEMBER_STATE)
def test_a_member_state_refusal_names_the_member_and_branch_it_carries(code, tmp_path):
    text = refusal_text(tmp_path, code, member=["api"], branch=["slice/beta"])
    assert "member api" in text and "branch slice/beta" in text


@pytest.mark.parametrize(
    "code, fix",
    [("stale-worktree", "git worktree prune in member api"), ("no-forge-member", "github.com origin"),
     ("forge-budget-spent", "run the step again")],
)
def test_a_refusal_remedy_tells_the_operator_its_own_fix(code, fix, tmp_path):
    assert fix in remedy_of(refusal_text(tmp_path, code, member=["api"]))


def test_a_branch_not_found_remedy_offers_removing_the_label_for_a_slice_built_elsewhere(tmp_path):
    remedy = remedy_of(refusal_text(tmp_path, "branch-not-found", member=None))
    assert "remove the label" in remedy and "outside this workspace" in remedy
    assert "remove the label" not in remedy_of(refusal_text(tmp_path, "pr-unreadable"))


def test_a_sibling_worktree_remedy_names_its_path_and_never_says_to_check_the_branch_out(tmp_path):
    remedy = remedy_of(refusal_text(tmp_path, "branch-in-sibling-worktree", worktree=["/work/outside-tree"]))
    assert "finish or ship from the worktree at /work/outside-tree" in remedy
    assert "check the branch out" not in remedy and "check out" not in remedy


@pytest.mark.parametrize("path", [None, "/work/zq\x1b[31mtree", "/work/zq\u202etree", "relative/path", "/work/zq b"],
                         ids=["absent", "control", "bidi", "relative", "space"])
def test_a_sibling_worktree_remedy_without_a_usable_path_renders_without_one(path, tmp_path):
    text = refusal_text(tmp_path, "branch-in-sibling-worktree", worktree=None if path is None else [path])
    remedy = remedy_of(text)
    assert "finish or ship from the worktree outside this workspace" in remedy
    assert "worktree at" not in remedy and "zq" not in text and "relative" not in text
    assert controls_in(text) == []


@pytest.mark.usefixtures("hermetic_git")
def test_a_sibling_worktree_refusal_read_by_the_real_reader_and_stored_by_prepare_names_the_worktree(
    request, capsys, tmp_path
):
    fx = Fx(request.getfixturevalue("lore"), tmp_path)
    _sibling(fx)
    fx.done("alpha slice", BRANCH)
    _, fields, captured, _ = ship_run(fx, capsys, tmp_path)
    assert fields["outcome"] == ["refused"] and fields["reason-code"] == ["branch-in-sibling-worktree"]
    run = slice_steps.Run(tmp_path, type("S", (), {"events": [], "opened": {"spec": "s", "runid": "r"}})(), "r")
    slice_steps._store(run, "prepare", "refused", slice_steps._fields(captured.out))
    text = sr.render_stop("stop-blocked", run, SPEC, None)
    remedy = remedy_of(text)
    assert f"finish or ship from the worktree at {(fx.tmp / 'outside').resolve()}" in remedy
    assert "member a" in text and f"branch {BRANCH}" in text


def test_the_branch_not_found_remedy_says_removing_the_label_also_ends_the_pull_request_check(tmp_path):
    remedy = remedy_of(refusal_text(tmp_path, "branch-not-found"))
    assert "remove the label" in remedy and "ends the pull request check" in remedy


# -- the proposal stop as a published page --------------------------------------------------------------------


class PageSpy(Runner):
    """A publisher runner that records the page folder's index.html as it was when the publisher was started."""

    def __call__(self, argv, **kw):
        self.index = (Path(argv[2]) / "index.html").read_text(encoding="utf-8")
        return super().__call__(argv, **kw)


@pytest.fixture
def publish_script(tmp_path):
    path = tmp_path / "publish_site.py"
    path.write_text("")
    return path


def stop_args(world, step="stop", *extra):
    return ["--repo", str(world.repo), "--run", world.run, "--step", step, "--spec", tss.SPEC,
            "--vault", str(world.vault), *extra]


def print_stop(world, lore, runner, publisher, step="stop", *extra):
    code = sr.main(stop_args(world, step, *extra), runner=lore, env=world.env, publisher=publisher,
                   publish_runner=runner)
    return code, world.capsys.readouterr().out


def printed_today(world, lore, step="stop"):
    run = slice_steps.open_run(str(world.repo), world.run, str(world.vault), env=world.env, runner=lore)
    return sr.render_stop(step, run, sr.SpecView(sp.read_spec(lore, tss.SPEC).body), lore)


def at_the_proposal(world, lore, **over):
    tss.to_the_stop(world, lore, **over)
    full = printed_today(world, lore)
    assert tss.STATEMENT["try_it"] in full
    return full


def test_a_published_proposal_stop_prints_the_claim_the_choices_and_the_link_without_the_detail(
    slice_world, lore, publish_script
):
    at_the_proposal(slice_world, lore)
    runner = PageSpy(LINK + "\nLocal to this machine only.\n")

    code, out = print_stop(slice_world, lore, runner, publish_script)

    lines = out.splitlines()
    assert code == 0 and LINK in lines and "Local to this machine only." in lines
    assert "You will be able to: you can do the first thing." in lines
    assert [ln.split(":")[0] for ln in lines if ln.startswith(("confirm:", "redirect:", "stop:"))] == [
        "confirm", "redirect", "stop"]
    assert tss.STATEMENT["try_it"] not in out and tss.STATEMENT["why"] not in out
    assert lines[-1].startswith(stop_page.FALLBACK_LEAD)
    assert runner.calls[0][1]["env"] is slice_world.env


def test_the_published_page_opens_with_the_decision_and_holds_the_whole_proposal(slice_world, lore, publish_script):
    at_the_proposal(slice_world, lore)
    runner = PageSpy(LINK + "\n")

    print_stop(slice_world, lore, runner, publish_script)

    tree = Tree(runner.index)
    (decision,) = tree.with_class("decision")
    assert "you can do the first thing." in decision["text"] and "confirm:" in decision["text"]
    details = tree.with_class("detail")
    assert details and all(decision["index"] < d["index"] for d in details)
    detail_text = " ".join(d["text"] for d in details)
    assert tss.STATEMENT["try_it"] in detail_text and tss.STATEMENT["why"] in detail_text
    assert "AC1: First thing works." in detail_text and "create-parent" in detail_text


def test_a_stale_proposal_page_decision_gives_the_reason_and_offers_no_confirm(slice_world, lore, publish_script):
    tss.to_the_stop(slice_world, lore, stale=True)
    runner = PageSpy(LINK + "\n")

    _, out = print_stop(slice_world, lore, runner, publish_script)

    assert "confirm:" not in out and "redirect:" in out and "stop:" in out
    assert printed_today(slice_world, lore).count("- confirm:") == 0
    assert LINK in out


def test_a_prepare_note_is_in_the_decision_the_session_shows(slice_world, lore, publish_script):
    at_the_proposal(slice_world, lore)
    run = slice_steps.open_run(str(slice_world.repo), slice_world.run, str(slice_world.vault), env=slice_world.env,
                               runner=lore)
    slice_steps._store(run, "prepare", "candidates", {"note": ["reopen-abandoned: write-failed"]})

    _, out = print_stop(slice_world, lore, PageSpy(LINK + "\n"), publish_script)

    assert "reopen-abandoned: write-failed" in out


NOTICE = "No page published ({}). The full message follows.\n"
OUTSIDE = "No page published: this run is outside a workspace. The full message follows.\n"


@pytest.mark.parametrize(
    "runner, reason",
    [(Runner("", returncode=1), "publish-failed"), (Runner("not a link\n"), "no-link")],
    ids=["failing-publisher", "no-link"],
)
def test_a_proposal_whose_page_cannot_be_published_prints_the_notice_then_the_full_message(
    slice_world, lore, publish_script, runner, reason
):
    full = at_the_proposal(slice_world, lore)

    code, out = print_stop(slice_world, lore, runner, publish_script)

    assert (code, out) == (0, NOTICE.format(reason) + full)
    assert LINK not in out and stop_page.FALLBACK_LEAD not in out


def test_a_proposal_stop_with_no_publisher_prints_the_notice_then_the_full_message(slice_world, lore, tmp_path):
    full = at_the_proposal(slice_world, lore)
    runner = Runner(LINK + "\n")

    code, out = print_stop(slice_world, lore, runner, tmp_path / "missing" / "publish_site.py")

    assert (code, out) == (0, NOTICE.format("publisher-missing") + full) and runner.calls == []


def test_a_proposal_stop_of_a_run_in_the_cache_prints_the_notice_then_the_full_message_and_starts_no_publisher(
    slice_world, lore, publish_script, repo
):
    slice_world.repo = repo
    full = at_the_proposal(slice_world, lore)
    runner = Runner(LINK + "\n")

    code, out = print_stop(slice_world, lore, runner, publish_script)

    assert (code, out) == (0, OUTSIDE + full) and runner.calls == []


def test_the_full_flag_prints_the_full_proposal_and_publishes_nothing(slice_world, lore, publish_script):
    full = at_the_proposal(slice_world, lore)
    runner = Runner(LINK + "\n")

    code, out = print_stop(slice_world, lore, runner, publish_script, "stop", "--full")

    assert (code, out) == (0, full) and runner.calls == []


def test_the_command_the_fallback_line_names_prints_the_full_proposal_through_the_scripts_own_parser(
    slice_world, lore, publish_script
):
    full = at_the_proposal(slice_world, lore)
    _, shown = print_stop(slice_world, lore, PageSpy(LINK + "\n"), publish_script)
    line = shown.splitlines()[-1]
    assert line.startswith(stop_page.FALLBACK_LEAD)

    argv = shlex.split(line.removeprefix(stop_page.FALLBACK_LEAD))

    assert Path(argv[1]).name == "slice_render.py" and Path(argv[1]).is_file()
    parsed = sr._parse(argv[2:])
    assert parsed.full and parsed.step == "stop" and parsed.run == slice_world.run
    runner = Runner(LINK + "\n")
    code = sr.main(argv[2:], runner=lore, env=slice_world.env, publisher=publish_script, publish_runner=runner)
    assert (code, slice_world.capsys.readouterr().out) == (0, full) and runner.calls == []


def other_stop(world, lore, step):
    """Bring the run to `step` (a stop other than a confirmable proposal) and return nothing; each is what the
    step file reaches it by or the stored result that stop reads."""
    if step == "refused-proposal":
        tss.to_the_stop(world, lore, criteria=[{"id": "AC1", "text": "words the proposer made up"}])
        return "stop"
    if step == "stop-decision":
        tss.to_the_decision(world, lore)
        return step
    tss.seed_candidates(lore)
    world.open()
    run = slice_steps.open_run(str(world.repo), world.run, str(world.vault), env=world.env, runner=lore)
    stored = {
        "stop-result": ("prepare", "complete", {}),
        "stop-blocked": ("prepare", "refused", {"reason-code": ["pr-unreadable"], "repo": ["o/r"]}),
        "stop-pr-open": ("prepare", "pr-open", PULL),
        "stop-pr-closed": ("prepare", "pr-closed", PULL),
        "stop-changed": ("create", "stale", {"changed": ["AC2 text changed"]}),
    }[step]
    slice_steps._store(run, "prepare", "candidates", {})
    slice_steps._store(run, *stored)
    return step


@pytest.mark.parametrize(
    "step",
    ["refused-proposal", "stop-decision", "stop-result", "stop-changed", "stop-blocked", "stop-pr-open",
     "stop-pr-closed"],
)
def test_a_stop_that_is_not_a_confirmable_proposal_prints_its_message_unchanged_and_starts_no_publisher(
    slice_world, lore, publish_script, step
):
    shown = other_stop(slice_world, lore, step)
    runner = Runner(LINK + "\n")

    code, out = print_stop(slice_world, lore, runner, publish_script, shown)

    assert (code, out) == (0, printed_today(slice_world, lore, shown)) and runner.calls == []
    assert out.startswith("# ") and stop_page.FALLBACK_LEAD not in out


WORKER_FILES = [("stop", "proposal.json"), ("stop", "statement.json"), ("stop-decision", "report.json")]


@pytest.mark.parametrize("step, name", WORKER_FILES)
def test_a_worker_file_that_is_a_symlink_fails_the_render(slice_world, lore, publish_script, tmp_path, step, name):
    if step == "stop":
        tss.to_the_stop(slice_world, lore)
    else:
        tss.to_the_decision(slice_world, lore)
    run = slice_steps.open_run(str(slice_world.repo), slice_world.run, str(slice_world.vault), env=slice_world.env,
                               runner=lore)
    folder = slice_steps.latest_attempt(run, "propose")[0]
    target = tmp_path / "elsewhere.json"
    target.write_text((folder / name).read_text())
    (folder / name).unlink()
    os.symlink(target, folder / name)
    runner = Runner(LINK + "\n")

    code = sr.main(stop_args(slice_world, step), runner=lore, env=slice_world.env, publisher=publish_script,
                   publish_runner=runner)

    captured = slice_world.capsys.readouterr()
    assert code == 2 and captured.out == "" and "reason-code: render-failed" in captured.err and runner.calls == []


def test_the_slice_stop_page_marks_its_place_on_the_route():  # inert-gate: allow seam smoke: stage wiring
    assert page().stage == "slice"
