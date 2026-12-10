"""Tests for reading the operator's reply to a check-run prompt and to the failed-checks follow-up."""

from __future__ import annotations

import json
import sys

import pytest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import check_run_reply as rr  # noqa: E402

IDS = ["q1", "q2", "q3"]


def form(**entries):
    out = {qid: {"choice": None, "words": ""} for qid in IDS}
    for qid, (choice, words) in entries.items():
        out[qid] = {"choice": choice, "words": words}
    return json.dumps(out)


def kinds(read):
    return [a.kind for a in read.answers]


def test_each_choice_maps_to_its_answer_with_its_words_as_the_note():
    raw = form(q1=("passed", "looks right"), q2=("failed", "label wrong"), q3=("skip", ""))
    read = rr.read_batch_reply(raw, IDS)
    assert isinstance(read, rr.Answered)
    assert read.answers == (
        rr.Answer("passed", "looks right"), rr.Answer("failed", "label wrong"), rr.Answer("skip", ""),
    )
    close = rr.read_batch_reply(form(q1=("close", "legal said no"), q2=("passed", ""), q3=("passed", "")), IDS)
    assert close.answers[0] == rr.Answer("close", "legal said no")


def test_typed_reply_in_place_of_a_choice_is_read_by_its_first_word():
    raw = form(q1=(None, "failed the heading is missing"), q2=(None, "Close not needed any more"),
               q3=(None, "  skip "))
    read = rr.read_batch_reply(raw, IDS)
    assert read.answers == (
        rr.Answer("failed", "the heading is missing"), rr.Answer("close", "not needed any more"),
        rr.Answer("skip", ""),
    )


def test_typed_reply_starting_with_another_word_is_refused_and_asks_again():
    for words in ("passedly fine", "failing", "maybe passed", "skipping this"):
        read = rr.read_batch_reply(form(q1=(None, words), q2=("passed", ""), q3=("passed", "")), IDS)
        assert isinstance(read, rr.Refused), words
        assert read.reason and read.ask_again


def test_text_mode_reads_one_line_per_check():
    read = rr.read_batch_reply("1 passed fine\n2 failed the label is wrong\n3 close legal said so\n", IDS)
    assert read.answers == (rr.Answer("passed", "fine"), rr.Answer("failed", "the label is wrong"),
                            rr.Answer("close", "legal said so"))


def test_text_mode_reply_that_misses_a_check_is_refused_whole():
    read = rr.read_batch_reply("1 passed\n3 skip", IDS)
    assert isinstance(read, rr.Refused)
    assert "2" in read.reason


def test_text_mode_reply_naming_a_check_not_in_the_batch_is_refused_whole():
    read = rr.read_batch_reply("1 passed\n2 passed\n3 passed\n4 passed", IDS)
    assert isinstance(read, rr.Refused)
    assert "4" in read.reason


def test_text_mode_reply_naming_a_check_twice_is_refused_whole():
    assert isinstance(rr.read_batch_reply("1 passed\n1 failed x\n2 passed\n3 passed", IDS), rr.Refused)


def test_text_mode_line_with_an_unknown_answer_word_is_refused():
    assert isinstance(rr.read_batch_reply("1 passed\n2 passedly\n3 skip", IDS), rr.Refused)


def test_stop_alone_is_a_stop_in_text_mode_and_in_a_choice_box():
    assert isinstance(rr.read_batch_reply("  Stop \n", IDS), rr.Stopped)
    assert isinstance(rr.read_batch_reply(form(q2=(None, " stop ")), IDS), rr.Stopped)
    assert isinstance(rr.read_batch_reply(form(q1=("passed", ""), q3=(None, "STOP")), IDS), rr.Stopped)


@pytest.mark.parametrize("raw", ["undo", "Undo", "UNDO", "  undo  ", "\n\tUndo \n\n"])
def test_undo_alone_is_an_undo_with_no_answers_in_text_mode(raw):
    read = rr.read_batch_reply(raw, IDS, allow_undo=True)

    assert isinstance(read, rr.Undo)
    assert not hasattr(read, "answers")


@pytest.mark.parametrize("words", ["undo", " Undo ", "UNDO\n"])
def test_undo_in_one_choiceless_question_is_an_undo_beside_valid_choices(words):
    others = dict(q1=("passed", "ok"), q3=("failed", "bad"))
    read = rr.read_batch_reply(form(q2=(None, words), **others), IDS, allow_undo=True)

    assert isinstance(read, rr.Undo)


def test_the_word_undo_inside_a_note_is_a_note_not_an_undo():
    text = rr.read_batch_reply("1 passed undo this\n2 failed undo\n3 skip", IDS, allow_undo=True)
    assert isinstance(text, rr.Answered)
    assert text.answers[0] == rr.Answer("passed", "undo this")
    assert text.answers[1] == rr.Answer("failed", "undo")
    boxed = rr.read_batch_reply(form(q1=("passed", "undo it"), q2=("skip", "undo"), q3=("passed", "")), IDS,
                                allow_undo=True)
    assert isinstance(boxed, rr.Answered) and boxed.answers[0] == rr.Answer("passed", "undo it")
    typed = rr.read_batch_reply(form(q1=(None, "undo it"), q2=("passed", ""), q3=("passed", "")), IDS,
                                allow_undo=True)
    assert isinstance(typed, rr.Refused)


def test_stop_wins_when_undo_and_a_stop_are_in_the_same_choice_form_reply():
    read = rr.read_batch_reply(form(q1=(None, "undo"), q2=(None, "stop"), q3=("passed", "")), IDS, allow_undo=True)

    assert isinstance(read, rr.Stopped)
    read = rr.read_batch_reply(form(q1=(None, "stop"), q2=(None, "undo"), q3=("passed", "")), IDS, allow_undo=True)
    assert isinstance(read, rr.Stopped)


def test_undo_is_an_unreadable_reply_when_undo_is_not_offered():
    text = rr.read_batch_reply("undo", IDS)
    assert isinstance(text, rr.Refused) and "line 1" in text.reason
    assert isinstance(rr.read_batch_reply("undo", IDS, allow_undo=False), rr.Refused)
    boxed = rr.read_batch_reply(form(q2=(None, "undo"), q1=("passed", ""), q3=("passed", "")), IDS)
    assert isinstance(boxed, rr.Refused) and "check 2" in boxed.reason
    assert boxed.ask_again == rr.FORM_SHAPE and text.ask_again == rr.TEXT_SHAPE


def test_a_stop_is_still_a_stop_when_undo_is_allowed():
    assert isinstance(rr.read_batch_reply(" stop ", IDS, allow_undo=True), rr.Stopped)


def test_an_undo_refusal_never_echoes_the_operators_text():
    secret = "hunter2-sk-live-0123456789"
    reads = [
        rr.read_batch_reply(f"undo {secret}", IDS, allow_undo=True),
        rr.read_batch_reply(f"undo {secret}", IDS),
        rr.read_batch_reply(form(q1=(None, f"undo {secret}"), q2=("passed", ""), q3=("passed", "")), IDS,
                            allow_undo=True),
    ]

    for read in reads:
        assert isinstance(read, rr.Refused)
        assert secret not in read.reason and secret not in read.ask_again


def test_the_word_stop_inside_a_note_is_not_a_stop():
    read = rr.read_batch_reply("1 failed stop sign missing\n2 passed\n3 passed", IDS)
    assert isinstance(read, rr.Answered) and read.answers[0] == rr.Answer("failed", "stop sign missing")
    assert isinstance(rr.read_batch_reply("stop it now", IDS), rr.Refused)
    assert isinstance(rr.read_batch_reply(form(q1=("passed", "stop"), q2=("passed", ""), q3=("passed", "")), IDS),
                      rr.Answered)
    assert isinstance(rr.read_batch_reply(form(q1=(None, "stopping now")), IDS), rr.Refused)


def test_malformed_choice_form_is_refused():
    assert isinstance(rr.read_batch_reply('{"q1": 5}', IDS), rr.Refused)
    refused = rr.read_batch_reply(form(q1=("maybe", ""), q2=("passed", ""), q3=("passed", "")), IDS)
    assert isinstance(refused, rr.Refused) and "check 1" in refused.reason


def test_failed_answers_without_words_are_collected_for_one_follow_up():
    read = rr.read_batch_reply("1 failed the label is wrong\n2 failed\n3 failed   \n", IDS)
    assert rr.needing_description(read.answers) == (2, 3)
    ok = rr.read_batch_reply("1 failed words\n2 passed\n3 close", IDS)
    assert rr.needing_description(ok.answers) == ()


def test_follow_up_reply_leaves_a_blank_description_unsaved():
    read = rr.read_followup_reply("2 the heading is gone\n3\n", (2, 3))
    assert isinstance(read, rr.Described)
    assert read.descriptions == {2: "the heading is gone"}
    assert read.unsaved == (3,)
    assert rr.read_followup_reply("", (2, 3)).unsaved == (2, 3)


def test_follow_up_reply_naming_another_check_or_twice_is_refused():
    assert isinstance(rr.read_followup_reply("1 text", (2, 3)), rr.Refused)
    assert isinstance(rr.read_followup_reply("2 a\n2 b", (2, 3)), rr.Refused)


def test_follow_up_stop_is_whole_trimmed_stop_only():
    assert isinstance(rr.read_followup_reply(" stop\n", (2,)), rr.Stopped)
    read = rr.read_followup_reply("2 stop sign missing", (2,))
    assert read.descriptions == {2: "stop sign missing"}




HOSTILE_NUMBERS = ["\u00b2", "\u0663", "\u0661", "1" * 5000, "\uff11"]


@pytest.mark.parametrize("number", HOSTILE_NUMBERS)
def test_a_check_number_that_is_not_plain_ascii_digits_is_a_refused_reply_never_an_exception(number):
    batch = rr.read_batch_reply(f"{number} passed\n2 passed\n3 passed", IDS)
    followup = rr.read_followup_reply(f"{number} it broke", (1, 2))

    assert isinstance(batch, rr.Refused) and isinstance(followup, rr.Refused)


def test_a_refusal_never_echoes_the_operators_text():
    secret = "hunter2-sk-live-0123456789"
    replies = [
        rr.read_batch_reply(f"1 passed\n{secret} passed\n3 passed", IDS),
        rr.read_followup_reply(f"{secret} it broke", (2,)),
        rr.read_batch_reply(form(q1=(secret, ""), q2=("passed", ""), q3=("passed", "")), IDS),
    ]

    for read in replies:
        assert isinstance(read, rr.Refused) and read.reason
        assert secret not in read.reason and secret not in read.ask_again


def test_a_refusal_names_the_line_it_is_about():
    read = rr.read_batch_reply("1 passed\nwhat is this\n3 passed", IDS)

    assert isinstance(read, rr.Refused) and "line 2" in read.reason
