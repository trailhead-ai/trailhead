"""gauntlet_render.py: the message and page at the gauntlet's direction stop.

`render_stop` and `page_model` are pure: each test feeds one the design changes and failed reviewers it shows and
reads what the operator would read. Gathering the same facts from the run directory, the stored ask, the go and
re-run answers and the page's publication are driven through the real engine with the walk helper of
test_gauntlet_steps.py.
"""

from __future__ import annotations

import copy
import json
import re
import sys
from pathlib import Path

import pytest
from test_run_engine import World
from test_gauntlet_prepare import NO_DECISIONS
from test_gauntlet_steps import (  # noqa: F401  (gauntlet_world and lore are fixtures)
    FAILS,
    REVIEWERS,
    SPEC,
    answer_ask,
    gauntlet_world,
    lore,
    reviewed,
    walk,
)
from test_plan_steps import workspace
from test_spec_parts import seed_spec, spec_body
from test_stop_page import LINK, Runner, Tree, fake_run

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import gauntlet_render as gr  # noqa: E402
import stop_page  # noqa: E402

BODY = spec_body() + NO_DECISIONS
NUMBERED = re.compile(r"^(\d+)\. (.+)$", re.M)
IDENTIFIER = re.compile(r"(?<![A-Za-z0-9])(?:F[1-9][0-9]*|AC[ -]?[0-9]+|criteri(?:on|a) #?[0-9]+)(?![A-Za-z0-9])", re.I)


def held(number, **over):
    """One design change as the run's design-changes.json holds it, with the findings behind it resolved."""
    base = {
        "number": number, "heading": f"Keep the behaviour {number} as the design settled it", "kind": "revisits",
        "does": f"Leaves behaviour {number} where the design put it.", "why": f"Readers depend on behaviour {number}.",
        "quote": f"Behaviour {number} stays", "recommendation": f"Keep behaviour {number}.",
        "reason": f"Changing {number} breaks readers.", "edits": [{"before": "was slow", "after": "was fast"}],
        "findings": [{"id": "facts:F1", "touches": "decisions"}],
        "behind": [{"lens": "the facts check", "severity": "Important", "text": f"behind-text-{number}"}],
    }
    return {**base, **over}


def decides(number, **over):
    return held(number, kind="decides", heading=f"Decide how thing {number} is handled",
                options=[{"text": f"Redact {number}", "cost": f"one extra pass {number}", "recommended": True},
                         {"text": f"Drop {number}", "cost": f"readers lose {number}"}],
                recommendation=f"Redact {number}.", **{"quote": None, **over})


def facts(**over):
    base = dict(title="The spec", spec=SPEC, changes=[held(1)], failed=[], notice=[])
    return {**base, **over}


def shown(**over):
    return gr.render_stop(**facts(**over))


def test_a_credential_in_a_design_changes_reasoning_never_reaches_the_stop_message_or_its_page(tmp_path):
    token = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
    leaky = held(1, reasoning=f"the key {token} reaches a log", edits=[{"before": f"old {token}", "after": "new"}])

    message = shown(changes=[leaky])
    text = build(gr.page_model(**facts(changes=[leaky])), tmp_path).elements[0]["text"]

    assert token not in message and "the key [redacted] reaches a log" in message
    assert token not in text and "the key [redacted] reaches a log" in text and "old [redacted]" in text


def page(**over):
    return gr.page_model(**facts(**over))


def entry(text, number):
    """The lines of numbered entry `number` in `text`, up to the next entry or section."""
    lines = text.splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith(f"{number}. "))
    block = [lines[start]]
    for ln in lines[start + 1:]:
        if not ln.startswith(" "):
            break
        block.append(ln)
    return block


def section(text, heading):
    body = text.partition(f"## {heading}\n")[2]
    assert body, f"no section {heading!r}"
    return body.partition("\n## ")[0].strip()


def build(model, tmp_path):
    folder = tmp_path / "site"
    stop_page.to_html(model, folder)
    return Tree((folder / "index.html").read_text(encoding="utf-8"))


# -- (1) numbered entries in number order, and the page's sections match them ---------------------------------


@pytest.mark.parametrize("given", [[1], [1, 2, 3], [3, 1, 2], [2, 5, 7]], ids=["one", "three", "unsorted", "gapped"])
def test_the_entries_and_the_page_sections_follow_the_design_changes_numbers_in_number_order(tmp_path, given):
    changes = [held(n) for n in given]

    text, tree = shown(changes=changes), build(page(changes=changes), tmp_path)

    wanted = [str(n) for n in sorted(given)]
    assert [n for n, _ in NUMBERED.findall(text)] == wanted
    assert [h for _, h in NUMBERED.findall(text)] == [
        f"Keep the behaviour {n} as the design settled it" for n in wanted]
    assert [d["attrs"]["data-number"] for d in tree.with_class("design-change")] == wanted


def test_a_page_section_opens_on_options_and_reasoning_then_the_findings_then_the_edits_before_and_after(tmp_path):
    tree = build(page(changes=[decides(1, reasoning="Because anyone can read the log.")]), tmp_path)

    first = [tree.with_class(c)[0]["index"] for c in ("design-options", "design-reasoning", "design-findings",
                                                      "design-edits", "edit-before", "edit-after")]
    assert first == sorted(first)
    assert [o["text"] for o in tree.with_class("design-option")] == [
        "RecommendedRedact 1 one extra pass 1", "Drop 1 readers lose 1"]
    assert "Because anyone can read the log." in tree.with_class("design-reasoning")[0]["text"]
    assert "behind-text-1" in tree.with_class("design-findings")[0]["text"]
    assert tree.with_class("edit-before")[0]["text"] == "was slow"
    assert tree.with_class("edit-after")[0]["text"] == "was fast"


# -- what each entry says -------------------------------------------------------------------------------------


def test_an_entry_that_revisits_a_settled_decision_quotes_it_and_lists_no_options():
    block = entry(shown(changes=[held(1, quote="The summary is written to one file")]), 1)

    assert any("The summary is written to one file" in ln for ln in block)
    assert not any(ln.lstrip().startswith("- ") for ln in block)


def test_an_entry_that_decides_an_open_item_lists_each_option_with_its_cost_and_marks_only_the_recommended_one():
    flipped = decides(1)
    flipped["options"] = [{**o, "recommended": not o.get("recommended", False)} for o in flipped["options"]]

    marked = [entry(shown(changes=[c]), 1) for c in (decides(1), flipped)]

    for block, (yes, no) in zip(marked, [("Redact 1", "Drop 1"), ("Drop 1", "Redact 1")]):
        lines = [ln for ln in block if ln.lstrip().startswith("- ")]
        assert len(lines) == 2
        assert [("recommended" in ln) for ln in lines] == [yes in lines[0], yes in lines[1]]
        assert any(yes in ln and "recommended" in ln for ln in lines)
        assert any(no in ln and "recommended" not in ln for ln in lines)
        assert any("one extra pass 1" in ln or "readers lose 1" in ln for ln in lines)


def test_every_entry_carries_what_it_does_why_its_recommendation_and_reason_and_that_it_needs_the_operator():
    block = entry(shown(changes=[held(1, does="DOES-WORDS", why="WHY-WORDS", recommendation="REC-WORDS",
                                      reason="REASON-WORDS")]), 1)

    for words in ("DOES-WORDS", "WHY-WORDS", "REC-WORDS", "REASON-WORDS"):
        assert sum(words in ln for ln in block) == 1, words
    assert any(ln.startswith("   Needs you:") for ln in block)


def test_a_security_change_shows_its_full_reasoning_in_the_message_and_another_change_shows_none():
    text = shown(changes=[held(1, reasoning="FULL-SECURITY-REASONING"), held(2)])

    assert any("FULL-SECURITY-REASONING" in ln for ln in entry(text, 1))
    assert not any("Full reasoning" in ln for ln in entry(text, 2))


# -- (2) no finding identifier and no criterion number in the message -------------------------------------


SHOWN = {
    "heading": lambda c, t: c.update(heading=t),
    "does": lambda c, t: c.update(does=t),
    "why": lambda c, t: c.update(why=t),
    "quote": lambda c, t: c.update(quote=t),
    "recommendation": lambda c, t: c.update(recommendation=t),
    "reason": lambda c, t: c.update(reason=t),
    "reasoning": lambda c, t: c.update(reasoning=t),
    "option-text": lambda c, t: c["options"][0].update(text=t),
    "option-cost": lambda c, t: c["options"][1].update(cost=t),
}


@pytest.mark.parametrize("field", SHOWN)
@pytest.mark.parametrize("text", ["see F3 for it", "attacker:F1 says so", "AC4 is wrong", "criterion 2 is vague"])
def test_a_design_change_whose_shown_text_names_a_finding_or_a_criterion_number_is_not_rendered(field, text):
    change = decides(1)
    SHOWN[field](change, text)

    with pytest.raises(gr.RenderError):
        shown(changes=[change])


@pytest.mark.parametrize("text", ["the BF2 board", "an ACID rule", "4 users"])
def test_text_that_only_resembles_an_identifier_is_rendered(text):
    assert text in shown(changes=[held(1, does=text)])


def test_the_page_may_hold_the_findings_and_edits_text_the_message_leaves_out(tmp_path):
    change = held(1, edits=[{"before": "AC2 text", "after": "F8 text"}],
                  behind=[{"lens": "the facts check", "severity": "Important", "text": "raised F7 about AC9"}])

    text, tree = shown(changes=[change]), build(page(changes=[change]), tmp_path)

    assert not IDENTIFIER.search(text)
    detail = " ".join(d["text"] for d in tree.with_class("detail"))
    assert "raised F7 about AC9" in detail and "AC2 text" in detail and "F8 text" in detail
    assert not IDENTIFIER.search(" ".join(i for i in page(changes=[change]).decision.items))


# -- (3) no design change: the direction holds, every group named -------------------------------------------


def lines_of(text):
    return [ln for ln in text.splitlines() if ln.startswith("- ")]


def group_lines(text):
    out = {}
    for name, _members, _what in gr.GROUPS:
        found = [ln for ln in text.splitlines() if ln.startswith(f"- {name}:")]
        assert len(found) == 1, name
        out[name] = found[0]
    return out


def test_a_review_with_no_design_change_says_the_direction_holds_with_one_line_per_group_and_offers_go():
    text = shown(changes=[])

    assert not NUMBERED.search(text)
    assert len(group_lines(text)) == len(gr.GROUPS) and len(gr.GROUPS) >= 4
    assert any(ln.startswith("- go:") for ln in lines_of(section(text, gr.HEAD_CHOICES)))


@pytest.mark.parametrize("group", [g[0] for g in gr.GROUPS])
def test_a_group_whose_reviewer_failed_says_so_in_its_own_line_and_no_other_line_changes(group):
    clean = group_lines(shown(changes=[]))
    members = next(m for n, m, _ in gr.GROUPS if n == group)

    failed = group_lines(shown(changes=[], failed=[members[0]]))

    assert failed[group] != clean[group]
    assert {n: ln for n, ln in failed.items() if n != group} == {n: ln for n, ln in clean.items() if n != group}


def test_the_go_choice_is_offered_only_when_no_design_change_is_open():
    holds, open_one = shown(changes=[]), shown(changes=[held(1)])

    assert any(ln.startswith("- go:") for ln in section(holds, gr.HEAD_CHOICES).splitlines())
    assert not any(ln.startswith("- go:") for ln in section(open_one, gr.HEAD_CHOICES).splitlines())


# -- (4) a failed reviewer, its recommendation and its reason --------------------------------------------


def failure_line(text, reviewer):
    plain = gr.REVIEWER_NAMES[reviewer]
    found = [ln for ln in section(text, gr.HEAD_FAILED).splitlines()
             if ln.startswith(f"- {plain[:1].upper()}{plain[1:]}")]
    assert len(found) == 1, reviewer
    match = re.search(r"Recommendation: (re-run|proceed)\b.*Reason: (.+)$", found[0])
    assert match, found[0]
    return match.groups()


def test_a_failed_security_lens_is_recommended_for_re_running_and_a_failed_consistency_pass_may_proceed():
    security = failure_line(shown(changes=[], failed=["attacker"]), "attacker")
    consistency = failure_line(shown(changes=[], failed=["consistency"]), "consistency")

    assert security[0] == "re-run" and consistency[0] == "proceed"
    assert security[1] != consistency[1]


def test_every_reviewer_has_its_own_plain_name_recommendation_and_reason():
    reasons = {r: failure_line(shown(changes=[], failed=[r]), r) for r in REVIEWERS}

    assert len({gr.REVIEWER_NAMES[r] for r in REVIEWERS}) == len(REVIEWERS)
    assert len({reason for _, reason in reasons.values()}) == len(REVIEWERS)
    assert {kind for kind, _ in reasons.values()} == {"re-run", "proceed"}


def test_the_re_run_choice_names_the_first_failed_reviewer_and_is_offered_only_while_one_failed():
    with_failure = section(shown(changes=[held(1)], failed=["breaker", "attacker"]), gr.HEAD_CHOICES)
    without = section(shown(changes=[held(1)]), gr.HEAD_CHOICES)

    (rerun,) = [ln for ln in with_failure.splitlines() if ln.startswith("- re-run:")]
    assert gr.REVIEWER_NAMES["breaker"] in rerun and gr.REVIEWER_NAMES["attacker"] not in rerun
    assert not any(ln.startswith("- re-run:") for ln in without.splitlines())
    assert gr.HEAD_FAILED not in without and f"## {gr.HEAD_FAILED}" not in shown(changes=[held(1)])


def test_a_failed_reviewer_is_named_on_the_page_decision_as_well():
    items = page(changes=[held(1)], failed=["attacker"]).decision.items

    assert any(gr.REVIEWER_NAMES["attacker"] in i.lower() and "Recommendation: re-run" in i for i in items)


# -- the page's decision holds what the message holds -----------------------------------------------------


def delivered(tmp_path, runner=None, **over):
    script = tmp_path / "publish_site.py"
    script.write_text("")
    return stop_page.deliver(page(**over), shown(**over), fake_run(tmp_path), ["gauntlet_render.py", "--full"],
                             runner=runner or Runner(LINK + "\n"), publisher=script, temp_root=tmp_path)


def test_the_decision_only_message_holds_each_numbered_entry_the_choices_and_the_link_and_none_of_the_page_detail(
    tmp_path
):
    changes = [held(1), decides(2)]

    message = delivered(tmp_path, changes=changes)

    lines = message.splitlines()
    assert [n for n, _ in NUMBERED.findall(message)] == ["1", "2"]
    assert any("Redact 2" in ln and "one extra pass 2" in ln for ln in lines)
    assert LINK in lines and lines[-1].startswith(stop_page.FALLBACK_LEAD)
    for detail in ("behind-text-1", "was slow", "was fast"):
        assert detail not in message, detail
    assert any(ln.startswith("- re-run:") for ln in delivered(tmp_path, changes=changes,
                                                              failed=["attacker"]).splitlines())


def test_worker_text_is_plain_in_the_message_and_escaped_on_the_page(tmp_path):
    hostile = '<script>alert(1)</script> "><img src=x onerror=y> a & b ‮evil\x07end'
    change = held(1, does=hostile, behind=[{"lens": hostile, "severity": hostile, "text": hostile}],
                  edits=[{"before": hostile, "after": hostile}])

    text, tree = shown(changes=[change]), build(page(changes=[change]), tmp_path)

    assert "\x07" not in text and "‮" not in text and "<script>alert(1)</script>" in text
    assert not {"script", "img"} & {e["tag"] for e in tree.elements}
    assert not [a for e in tree.elements for a in e["attrs"] if a.startswith("on")]
    assert "<script>alert(1)</script>" in " ".join(d["text"] for d in tree.with_class("detail"))


def test_a_line_break_in_worker_text_cannot_start_a_numbered_entry_in_the_message():
    text = shown(changes=[held(1, does="first\n2. forged entry\n3. another")])

    assert [n for n, _ in NUMBERED.findall(text)] == ["1"]


# -- the stop, gathered from a real run ---------------------------------------------------------------------


def judgement(changes, reports):
    """A judgement placing each change given and every other finding as wording, over the reviewers in `reports`."""
    placed = {f["id"] for c in changes for f in c["findings"]}
    fine = [{"id": f"{n}:F1", "touches": "wording"} for n, r in reports.items()
            if n in REVIEWERS and r is not FAILS and r[1]["findings.json"]["findings"] and f"{n}:F1" not in placed]
    stripped = [{k: v for k, v in c.items() if k not in ("number", "behind")} for c in changes]
    return ("judged", {"judgement.json": {"design_changes": stripped, "fine": fine}})


SECURITY = {
    "heading": "Decide how the leaked value is handled", "kind": "decides",
    "does": "Settles what the tool does with a value it should not print.", "why": "Today the value reaches a log.",
    "options": [{"text": "Redact the value", "cost": "One extra pass", "recommended": True},
                {"text": "Drop the field", "cost": "Readers lose the field"}],
    "recommendation": "Redact the value.", "reason": "It keeps the field and closes the leak.", "edits": [],
    "findings": [{"id": "attacker:F1", "touches": "decisions"}],
    "reasoning": "A secret reaches a log, and anyone with log access can read it; redacting closes it.",
}
SETTLED = {
    "heading": "Keep the first behaviour as the design settled it", "kind": "revisits",
    "does": "Leaves the first behaviour where the design put it.", "why": "Readers depend on it.",
    "quote": "First thing works.", "recommendation": "Keep it as it is.", "reason": "Changing it breaks readers.",
    "edits": [{"before": "Second thing works.", "after": "Second thing works in full."}],
    "findings": [{"id": "facts:F1", "touches": "decisions"}],
}
OPEN = {**SECURITY, "heading": "Decide how the second thing is handled", "reasoning": None,
        "findings": [{"id": "builder:F1", "touches": "decisions"}]}
del OPEN["reasoning"]


def reports_for(changes, failed=(), quiet=()):
    quiet = {*quiet, *(["attacker"] if not any(f["id"].startswith("attacker:") for c in changes for f in c["findings"])
                       else [])}
    reports = {n: reviewed(n, findings=[] if n in quiet else None) for n in REVIEWERS}
    for n in failed:
        reports[n] = FAILS
    return {**reports, "judge": judgement(changes, reports)}


def at_the_stop(world, lore, changes, tmp_path=None, runner=None, **kw):
    """Open a review over a draft spec and walk it to the direction ask; (the ask action, its stored message)."""
    seed_spec(lore, SPEC, BODY, status="draft")
    if tmp_path is not None:
        script = tmp_path / "publish_site.py"
        script.write_text("")
        world.repo = workspace(tmp_path, "app")
        world.runner = runner or Runner(LINK + "\n")
        world.stub.publish = {"publisher": script, "publish_runner": world.runner}
    reports = reports_for(changes, **kw)
    action, _ = walk(world, reports=reports, at_ask="direction")
    assert action["action"] == "ask" and action["step"] == "direction"
    return action, World.stop_message(action).read_text(encoding="utf-8")


class Spy(Runner):
    """A runner that keeps the page folder's index.html as it stood when the publisher ran."""

    def __call__(self, argv, **kw):
        self.index = (Path(argv[2]) / "index.html").read_text(encoding="utf-8")
        return super().__call__(argv, **kw)


def page_of(spy):
    return Tree(spy.index)


@pytest.mark.parametrize("changes", [[SECURITY], [SETTLED, OPEN, SECURITY]], ids=["one", "three"])
def test_a_review_that_ends_in_design_changes_stops_with_them_numbered_and_the_page_holding_the_same_sections(
    gauntlet_world, lore, tmp_path, changes
):
    spy = Spy(LINK + "\n")

    action, message = at_the_stop(gauntlet_world, lore, changes, tmp_path, spy)

    numbers = [str(n) for n in range(1, len(changes) + 1)]
    assert [n for n, _ in NUMBERED.findall(message)] == numbers
    assert [h for _, h in NUMBERED.findall(message)] == [c["heading"] for c in changes]
    tree = page_of(spy)
    assert [d["attrs"]["data-number"] for d in tree.with_class("design-change")] == numbers
    assert LINK in message
    assert set(action["answer_kinds"]) == {"approve", "redirect", "reply", "stop"}


def test_whatever_the_reviewers_and_the_judgement_hold_the_stops_message_names_no_finding_or_criterion_number(
    gauntlet_world, lore, tmp_path
):
    spy = Spy(LINK + "\n")
    hostile = {**SETTLED, "edits": [{"before": "**AC2.** Second thing works.",
                                     "after": "**AC2.** Second thing works (see F8 and AC9)."}]}
    seed_spec(lore, SPEC, BODY, status="draft")
    script = tmp_path / "publish_site.py"
    script.write_text("")
    gauntlet_world.repo = workspace(tmp_path, "app")
    gauntlet_world.stub.publish = {"publisher": script, "publish_runner": spy}
    noisy = {n: reviewed(n, findings=[{"id": "F1", "source": n, "severity": "Important",
                                       "text": f"{n} says AC7 and F4 and criterion 3 are wrong"}])
             for n in REVIEWERS}
    reports = {**noisy, "judge": judgement([hostile, SECURITY], noisy)}

    action, _ = walk(gauntlet_world, reports=reports, at_ask="direction")

    message = World.stop_message(action).read_text(encoding="utf-8")
    assert not IDENTIFIER.search(message)
    detail = " ".join(d["text"] for d in page_of(spy).with_class("detail"))
    for planted in ("AC7", "F4", "criterion 3", "AC9", "F8"):
        assert planted in detail, planted


def test_a_stored_design_change_whose_shown_text_names_an_identifier_stops_the_render_and_prints_nothing(
    gauntlet_world, lore, capsys
):
    at_the_stop(gauntlet_world, lore, [SETTLED])
    path = gauntlet_world.run_root() / "design-changes.json"
    doc = json.loads(path.read_text())
    doc["design_changes"][0]["recommendation"] = "Do what F3 says."
    path.write_text(json.dumps(doc))

    code = gr.main(["--repo", str(gauntlet_world.repo), "--run", gauntlet_world.run, "--step", "direction",
                    "--spec", SPEC, "--vault", str(gauntlet_world.vault)], runner=lore, env=gauntlet_world.env)

    out = capsys.readouterr()
    assert (code, out.out) == (2, "") and "reason-code: render-failed" in out.err


def test_a_review_with_no_design_change_stops_saying_the_direction_holds_with_every_group_named(
    gauntlet_world, lore
):
    _, message = at_the_stop(gauntlet_world, lore, [], quiet=("attacker",))

    assert not NUMBERED.search(message) and gr.HEAD_FAILED not in message
    assert set(group_lines(message)) == {g[0] for g in gr.GROUPS}


def test_a_reviewer_that_failed_its_retries_is_named_with_the_recommendation_the_reviewer_calls_for(
    gauntlet_world, lore
):
    _, message = at_the_stop(gauntlet_world, lore, [SETTLED], failed=("attacker", "consistency"))

    assert failure_line(message, "attacker")[0] == "re-run" and failure_line(message, "consistency")[0] == "proceed"
    assert [n for n, _ in NUMBERED.findall(message)] == ["1"]


def test_the_message_the_session_is_shown_is_the_message_stored_for_the_stop_and_the_specs_revision_is_recorded(
    gauntlet_world, lore, tmp_path, capsys
):
    action, stored = at_the_stop(gauntlet_world, lore, [SETTLED], tmp_path)
    revision = json.loads(lore(["record", "show", "--json", f"spec/{SPEC}"]).stdout)["revision"]

    anchor = json.loads((gauntlet_world.run_root() / "direction-stop.json").read_text())

    assert anchor["revision"] == revision and anchor["spec"] == SPEC and anchor["seq"] == action["seq"]
    argv = ["--repo", str(gauntlet_world.repo), "--run", gauntlet_world.run, "--step", "direction", "--spec", SPEC,
            "--vault", str(gauntlet_world.vault)]
    capsys.readouterr()
    assert gr.main(argv, runner=lore, env=gauntlet_world.env, **gauntlet_world.stub.publish) == 0
    assert capsys.readouterr().out == stored and LINK in stored.splitlines()


def test_a_full_print_of_the_stop_publishes_nothing_and_leaves_the_recorded_revision_alone(
    gauntlet_world, lore, tmp_path, capsys
):
    action, stored = at_the_stop(gauntlet_world, lore, [SETTLED], tmp_path)
    path = gauntlet_world.run_root() / "direction-stop.json"
    before = path.read_text()
    published = len(gauntlet_world.runner.calls)
    seed = json.loads(lore(["record", "show", "--json", f"spec/{SPEC}"]).stdout)
    assert lore(["record", "update", f"spec/{SPEC}", "--base", seed["revision"]],
                seed["body"] + "\nAn added line.\n").returncode == 0

    code = gr.main(["--repo", str(gauntlet_world.repo), "--run", gauntlet_world.run, "--step", "direction", "--spec",
                    SPEC, "--vault", str(gauntlet_world.vault), "--full"], runner=lore, env=gauntlet_world.env,
                   **gauntlet_world.stub.publish)

    out = capsys.readouterr().out
    assert code == 0 and out.startswith("# Spec review stop:") and stop_page.FALLBACK_LEAD not in out
    assert path.read_text() == before and len(gauntlet_world.runner.calls) == published


# -- (5) the four publisher failures and the cache placement --------------------------------------------------


NOTICE = "No page published ({}). The full message follows.\n"
OUTSIDE = "No page published: this run is outside a workspace. The full message follows.\n"
THREE = [SETTLED, OPEN, SECURITY]


def print_stop(world, lore, capsys, *extra, **seams):
    capsys.readouterr()
    code = gr.main(["--repo", str(world.repo), "--run", world.run, "--step", "direction", "--spec", SPEC,
                    "--vault", str(world.vault), *extra], runner=lore, env=world.env, **seams)
    return code, capsys.readouterr().out


FAILURES = {
    "publisher-missing": lambda tmp: dict(publisher=tmp / "absent.py", publish_runner=Runner(LINK + "\n")),
    "publish-failed": lambda tmp: dict(publisher=tmp / "publish_site.py", publish_runner=Runner("", returncode=1)),
    "publish-timed-out": lambda tmp: dict(publisher=tmp / "publish_site.py", publish_runner=Runner(
        raises=__import__("subprocess").TimeoutExpired("x", 1))),
    "no-link": lambda tmp: dict(publisher=tmp / "publish_site.py", publish_runner=Runner("not a link\n")),
}


@pytest.mark.parametrize("reason", FAILURES)
def test_a_stop_whose_page_cannot_be_published_prints_the_reason_then_the_full_message_with_every_design_change(
    gauntlet_world, lore, capsys, tmp_path, reason
):
    at_the_stop(gauntlet_world, lore, THREE, tmp_path)
    _, full = print_stop(gauntlet_world, lore, capsys, "--full")

    code, out = print_stop(gauntlet_world, lore, capsys, **FAILURES[reason](tmp_path))

    assert (code, out) == (0, NOTICE.format(reason) + full)
    assert [n for n, _ in NUMBERED.findall(out)] == ["1", "2", "3"]
    assert LINK not in out and stop_page.FALLBACK_LEAD not in out


def test_a_stop_of_a_run_placed_in_the_cache_says_it_is_outside_a_workspace_then_gives_the_full_message(
    gauntlet_world, lore, capsys, tmp_path
):
    at_the_stop(gauntlet_world, lore, THREE)
    runner = Runner(LINK + "\n")
    _, full = print_stop(gauntlet_world, lore, capsys, "--full")

    code, out = print_stop(gauntlet_world, lore, capsys, publisher=tmp_path / "publish_site.py", publish_runner=runner)

    assert (code, out) == (0, OUTSIDE + full) and runner.calls == []
    assert [n for n, _ in NUMBERED.findall(out)] == ["1", "2", "3"]


def test_the_stored_message_of_a_stop_that_could_not_publish_is_the_message_the_operator_was_shown(
    gauntlet_world, lore, capsys
):
    action, stored = at_the_stop(gauntlet_world, lore, [SETTLED])

    assert stored.startswith(OUTSIDE) and World.stop_message(action).read_text(encoding="utf-8") == stored


# -- (6) a go with design changes open is refused and the stop stays open ------------------------------------


def next_action(world):
    return world.next().json


def test_a_go_while_a_design_change_is_open_is_refused_and_the_same_stop_is_asked_again_saying_so(
    gauntlet_world, lore
):
    action, first = at_the_stop(gauntlet_world, lore, [SETTLED, SECURITY])

    answer_ask(gauntlet_world, action, "approve", "go")
    again = next_action(gauntlet_world)

    assert (again["action"], again["step"]) == ("ask", "direction") and again["seq"] != action["seq"]
    stop = World.stop_message(again).read_text(encoding="utf-8")
    assert [n for n, _ in NUMBERED.findall(stop)] == ["1", "2"]
    assert stop != first and "design-changes-open" in stop
    assert [e["step"] for e in gauntlet_world.log("step-entered")][-3:] == ["direction", "go", "direction"]


def test_a_go_when_the_direction_holds_goes_on_without_writing_to_the_spec(gauntlet_world, lore):
    action, _ = at_the_stop(gauntlet_world, lore, [], quiet=("attacker",))
    revision = json.loads(lore(["record", "show", "--json", f"spec/{SPEC}"]).stdout)["revision"]

    answer_ask(gauntlet_world, action, "approve", "go")
    end = next_action(gauntlet_world)

    assert (end["action"], end["step"]) == ("worker", "fine")
    assert [e["step"] for e in gauntlet_world.log("step-entered")][-4:] == ["direction", "go", "fine-inputs", "fine"]
    assert json.loads(lore(["record", "show", "--json", f"spec/{SPEC}"]).stdout)["revision"] == revision


def test_a_plain_words_reply_at_a_stop_with_design_changes_goes_to_the_answer_reader(gauntlet_world, lore):
    action, _ = at_the_stop(gauntlet_world, lore, [SETTLED, SECURITY])

    answer_ask(gauntlet_world, action, "reply", "Take the recommendation for the first and drop the second.")

    assert next_action(gauntlet_world)["step"] == "read"


# -- a re-run goes back to the failed reviewer only ---------------------------------------------------------


def test_a_re_run_answer_sends_the_run_to_the_failed_reviewer_and_back_to_a_stop_that_names_the_rest(
    gauntlet_world, lore
):
    changes = [SETTLED]
    action, _ = at_the_stop(gauntlet_world, lore, changes, failed=("breaker", "attacker"))
    answer_ask(gauntlet_world, action, "redirect", "run the failed one again")
    reports = reports_for(changes, failed=("attacker",))

    again, seen = walk_on(gauntlet_world, reports)

    assert seen[seen.index("rerun"):][:2] == ["rerun", "breaker"]
    assert seen.count("facts") == 1
    message = World.stop_message(again).read_text(encoding="utf-8")
    assert gr.REVIEWER_NAMES["attacker"] in section(message, gr.HEAD_FAILED).lower()
    assert gr.REVIEWER_NAMES["breaker"] not in section(message, gr.HEAD_FAILED).lower()


def walk_on(world, reports, limit=40):
    """Carry the run on from where it waits to its next ask; (that ask, the steps entered so far)."""
    for _ in range(limit):
        action = next_action(world)
        if action["action"] == "ask":
            return action, [e["step"] for e in world.log("step-entered")]
        assert action["action"] == "worker", action
        outcome, files, *_ = reports[action["step"]]
        for name, doc in files.items():
            (Path(action["inputs"]["attempt_dir"]) / name).write_text(json.dumps(doc))
        if _ == ["failed"]:
            body = {"outcome": outcome, "summary": "Did it.", "decision": None, "files": list(files), "evidence": []}
            Path(action["inputs"]["report_file"]).write_text(json.dumps(body), encoding="utf-8")
        else:
            world.put_report(action, outcome=outcome, files=list(files))
        world.returned()
    raise AssertionError("the run did not come back to a stop")


def test_a_re_run_answer_when_no_reviewer_failed_is_refused_and_the_stop_is_asked_again(gauntlet_world, lore):
    action, _ = at_the_stop(gauntlet_world, lore, [SETTLED])

    answer_ask(gauntlet_world, action, "redirect", "run it again")
    again = next_action(gauntlet_world)

    assert (again["action"], again["step"]) == ("ask", "direction")
    assert "no-failed-reviewer" in World.stop_message(again).read_text(encoding="utf-8")
    assert [e["step"] for e in gauntlet_world.log("step-entered")][-3:] == ["direction", "rerun", "direction"]


# -- the numbers a design change keeps -------------------------------------------------------------------------


def test_the_stop_shows_the_design_changes_of_the_latest_numbering_by_their_held_numbers(gauntlet_world, lore):
    at_the_stop(gauntlet_world, lore, [SETTLED, SECURITY])
    path = gauntlet_world.run_root() / "design-changes.json"
    doc = json.loads(path.read_text())
    doc["numbers"] = [4, 2]
    doc["design_changes"] = [{**copy.deepcopy(doc["design_changes"][0]), "number": 2},
                             {**copy.deepcopy(doc["design_changes"][1]), "number": 4},
                             {**copy.deepcopy(doc["design_changes"][0]), "number": 9, "heading": "A settled one"}]
    path.write_text(json.dumps(doc))
    run = gr.steps.open_run(str(gauntlet_world.repo), gauntlet_world.run, str(gauntlet_world.vault),
                            env=gauntlet_world.env, runner=lore)

    view = gr.read_view(run, lore)

    assert [c["number"] for c in view["changes"]] == [2, 4]
    assert [c["heading"] for c in view["changes"]][0] == SETTLED["heading"]


def test_the_spec_review_stop_page_marks_its_place_on_the_route():  # inert-gate: allow seam smoke: stage wiring
    assert page().stage == "spec"
