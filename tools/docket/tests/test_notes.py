"""docket note and docket unnote through `docket.cli.main`: set, change and clear an entry's note, the optional
expected-note guard, and every other command keeping the notes it did not touch.

Collaborators (lore, git) are the scripted fake of the `env` fixture behind an injected runner; the vault, its
lists and the lock are real files under tmp_path.
"""
from __future__ import annotations

import contextlib
import io
import json
import sys
import types

import pytest

from _docket_cli import PLUGIN_ROOT  # noqa: F401  (puts the plugin on sys.path)
from _docket_env import DEFAULT, docket_env, hermetic_git_env, ref  # noqa: F401  (fixtures)

from docket.store import Store

A, B, C = "task/a", "task/b", "task/c"
SECRET = "SECRET-NOTE-TEXT"
BIDI = chr(0x202E)
BLANKS = [chr(0xA0) * 3, chr(0x3000), chr(0x2800), chr(0xFE0F), chr(0xA0) + chr(0x3000) + chr(0x2800) + chr(0xFE0F)]
BLANK_IDS = ["no-break-spaces", "ideographic-space", "braille-blank", "variation-selector", "mixed"]


def put(env, *rows):
    """Write the list: each row is a slug or a (slug, note) pair, or a dict for anything else."""
    entries = []
    for row in rows:
        if isinstance(row, dict):
            entries.append(row)
            continue
        slug, note = (row, None) if isinstance(row, str) else row
        kind, name = slug.split("/")
        entry = {"kind": kind, "slug": name}
        if note is not None:
            entry["note"] = note
        entries.append(entry)
    path = env.list_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": 3, "entries": entries}))


def notes(env):
    rows = json.loads(env.list_path().read_text())["entries"]
    return {f"{r['kind']}/{r['slug']}": r.get("note") for r in rows}


def statuses(doc):
    return [(e["ref"], e["status"]) for e in doc["entries"]]


def _replace_with(env, text):
    def hook(fake):
        env.list_path().write_text(text)
    return hook


class TestSetAndClear:
    @pytest.mark.parametrize("slug, status", [(A, "active"), (A, "done"), ("task/not-a-record", None)],
                             ids=["live", "finished", "record-does-not-resolve"])
    def test_a_note_is_set_on_an_entry_without_reading_or_writing_any_record(self, env, slug, status):
        if status is not None:
            env.fake.know(ref(slug), status=status)
        put(env, *dict.fromkeys([A, B, slug]))
        code, doc, _ = env.run("note", "--", ref(slug), "call Sam first")
        assert (code, doc["outcome"]) == (0, "saved")
        assert statuses(doc) == [(ref(slug), "note-set")]
        assert notes(env)[slug] == "call Sam first"
        assert [c for c in env.fake.calls if c[:2] == ["lore", "record"]] == []

    def test_a_note_replaces_the_stored_one(self, env):
        put(env, (A, "old"), B)
        code, doc, _ = env.run("note", "--", ref(A), "new")
        assert (code, statuses(doc)) == (0, [(ref(A), "note-set")])
        assert notes(env) == {A: "new", B: None}
        assert doc["replaced_note"] == "old"

    @pytest.mark.parametrize("argv, outcome", [(("note", "--", ref(A), "first"), "saved"),
                                               (("unnote", "--", ref(A)), "unchanged")],
                             ids=["note", "unnote"])
    def test_a_note_set_with_none_stored_reports_no_replaced_note(self, env, argv, outcome):
        put(env, A)
        _, doc, _ = env.run(*argv)
        assert (doc["outcome"], doc["replaced_note"]) == (outcome, None)

    def test_a_note_set_from_stdin_reports_the_note_it_replaced(self, env, monkeypatch):
        put(env, (A, "old"))
        monkeypatch.setattr(sys, "stdin", types.SimpleNamespace(buffer=io.BytesIO(b"new")))
        code, doc, _ = env.run("note", "--stdin", "--", ref(A))
        assert (code, doc["replaced_note"]) == (0, "old")

    def test_unnote_reports_the_note_it_cleared(self, env):
        put(env, (A, "gone"))
        _, doc, _ = env.run("unnote", "--", ref(A))
        assert doc["replaced_note"] == "gone"

    def test_setting_the_note_already_stored_reports_it_as_replaced(self, env):
        put(env, (A, "same"))
        _, doc, _ = env.run("note", "--", ref(A), "same")
        assert (doc["outcome"], doc["replaced_note"]) == ("unchanged", "same")

    def test_a_stored_note_is_reported_cleaned_like_a_title(self, env):
        put(env, (A, "run `make`"))
        _, doc, _ = env.run("note", "--", ref(A), "next")
        assert doc["replaced_note"] == "run 'make'"

    @pytest.mark.parametrize("text", BLANKS[:3], ids=BLANK_IDS[:3])
    def test_a_stored_note_that_cleans_to_nothing_is_reported_as_an_empty_string(self, env, text):
        put(env, (A, text))
        _, doc, _ = env.run("unnote", "--", ref(A))
        assert doc["replaced_note"] == ""

    def test_unnote_clears_the_stored_note_and_keeps_the_others(self, env):
        put(env, (A, "one"), (B, "two"))
        code, doc, _ = env.run("unnote", "--", ref(A))
        assert (code, doc["outcome"], statuses(doc)) == (0, "saved", [(ref(A), "note-cleared")])
        assert notes(env) == {A: None, B: "two"}

    @pytest.mark.parametrize("text", ["", "  ", " \t\r\n "])
    def test_a_text_empty_after_trimming_clears_the_note(self, env, text):
        put(env, (A, "old"))
        code, doc, _ = env.run("note", "--", ref(A), text)
        assert (code, statuses(doc)) == (0, [(ref(A), "note-cleared")])
        assert notes(env) == {A: None}

    def test_surrounding_spaces_tabs_and_line_breaks_are_trimmed_before_storing(self, env):
        put(env, A)
        env.run("note", "--", ref(A), " \t\n hello world \r\n")
        assert notes(env) == {A: "hello world"}

    def test_clearing_an_entry_with_no_note_changes_nothing(self, env):
        put(env, A)
        before = env.raw()
        code, doc, _ = env.run("unnote", "--", ref(A))
        assert (code, doc["outcome"], statuses(doc)) == (0, "unchanged", [(ref(A), "note-unchanged")])
        assert env.raw() == before

    def test_setting_the_note_already_stored_changes_nothing(self, env):
        put(env, (A, "same"))
        before = env.raw()
        code, doc, _ = env.run("note", "--", ref(A), "  same ")
        assert (code, doc["outcome"], statuses(doc)) == (0, "unchanged", [(ref(A), "note-unchanged")])
        assert env.raw() == before

    def test_a_note_of_201_code_points_is_refused_and_the_list_is_untouched(self, env):
        put(env, A)
        before = env.raw()
        code, doc, _ = env.run("note", "--", ref(A), "x" * 201)
        assert (code, doc["outcome"], doc["refusal"]) == (2, "refused", "note-too-long")
        assert env.raw() == before

    def test_a_note_of_200_code_points_is_stored(self, env):
        put(env, A)
        code, _, _ = env.run("note", "--", ref(A), "x" * 200)
        assert code == 0
        assert notes(env) == {A: "x" * 200}

    def test_a_note_with_a_refused_character_is_refused_and_the_list_is_untouched(self, env):
        put(env, A)
        before = env.raw()
        code, doc, _ = env.run("note", "--", ref(A), "a" + BIDI + "b")
        assert (code, doc["outcome"], doc["refusal"]) == (2, "refused", "note-refused-character")
        assert env.raw() == before

    @pytest.mark.parametrize("text", BLANKS, ids=BLANK_IDS)
    def test_a_note_made_only_of_blank_characters_is_refused_and_the_list_is_untouched(self, env, text):
        put(env, A)
        before = env.raw()
        code, doc, _ = env.run("note", "--", ref(A), text)
        assert (code, doc["outcome"], doc["refusal"], statuses(doc)) == (
            2, "refused", "note-blank", [(ref(A), "refused")],
        )
        assert env.raw() == before

    @pytest.mark.parametrize("text", BLANKS, ids=BLANK_IDS)
    def test_one_visible_character_among_blank_ones_is_stored(self, env, text):
        put(env, A)
        code, _, _ = env.run("note", "--", ref(A), text + "x" + text)
        assert code == 0
        assert notes(env) == {A: text + "x" + text}

    def test_a_note_on_an_entry_not_on_the_list_is_refused_not_found(self, env):
        put(env, A)
        before = env.raw()
        code, doc, _ = env.run("note", "--", ref("task/zzz"), "hi")
        assert (code, doc["outcome"], statuses(doc)) == (2, "refused", [(ref("task/zzz"), "not-found")])
        assert env.raw() == before

    def test_unnote_on_an_entry_not_on_the_list_is_refused_not_found(self, env):
        put(env, A)
        code, doc, _ = env.run("unnote", "--", ref("task/zzz"))
        assert (code, statuses(doc)) == (2, [(ref("task/zzz"), "not-found")])


class TestExpectedNote:
    def test_expect_none_with_a_note_stored_is_refused_naming_the_stored_note(self, env):
        put(env, (A, "mine"))
        before = env.raw()
        code, doc, _ = env.run("note", "--expect-none", "--", ref(A), "theirs")
        assert (code, doc["outcome"], doc["refusal"], doc["stored_note"]) == (2, "refused", "note-changed", "mine")
        assert "replaced_note" not in doc
        assert env.raw() == before

    def test_expect_with_a_different_note_stored_is_refused_naming_the_stored_note(self, env):
        put(env, (A, "mine"))
        before = env.raw()
        code, doc, _ = env.run("note", "--expect", "--", ref(A), "something else", "theirs")
        assert (code, doc["refusal"], doc["stored_note"]) == (2, "note-changed", "mine")
        assert env.raw() == before

    def test_expect_with_no_note_stored_is_refused_with_a_null_stored_note(self, env):
        put(env, A)
        before = env.raw()
        code, doc, _ = env.run("note", "--expect", "--", ref(A), "expected", "theirs")
        assert (code, doc["refusal"], doc["stored_note"]) == (2, "note-changed", None)
        assert env.raw() == before

    def test_unnote_with_a_different_expected_note_is_refused_and_keeps_the_note(self, env):
        put(env, (A, "mine"))
        before = env.raw()
        code, doc, _ = env.run("unnote", "--expect", "--", ref(A), "not mine")
        assert (code, doc["refusal"], doc["stored_note"]) == (2, "note-changed", "mine")
        assert env.raw() == before

    def test_expect_none_with_no_note_stored_saves(self, env):
        put(env, A)
        code, doc, _ = env.run("note", "--expect-none", "--", ref(A), "first")
        assert (code, statuses(doc)) == (0, [(ref(A), "note-set")])
        assert notes(env) == {A: "first"}

    def test_the_matching_expected_note_saves_even_when_it_differs_only_by_surrounding_space(self, env):
        put(env, (A, "mine"))
        code, _, _ = env.run("note", "--expect", "--", ref(A), "mine \n", "next")
        assert code == 0
        assert notes(env) == {A: "next"}

    def test_unnote_with_the_matching_expected_note_clears(self, env):
        put(env, (A, "mine"))
        code, doc, _ = env.run("unnote", "--expect", "--", ref(A), "mine")
        assert (code, statuses(doc)) == (0, [(ref(A), "note-cleared")])

    def test_an_expected_note_empty_after_trimming_matches_an_entry_with_no_note(self, env):
        put(env, A)
        code, _, _ = env.run("note", "--expect", "--", ref(A), "  ", "first")
        assert code == 0
        assert notes(env) == {A: "first"}

    def test_an_expected_note_empty_after_trimming_does_not_match_a_stored_note(self, env):
        put(env, (A, "mine"))
        code, doc, _ = env.run("note", "--expect", "--", ref(A), " ", "theirs")
        assert (code, doc["refusal"]) == (2, "note-changed")

    def test_without_an_expectation_a_stored_note_is_replaced_unchecked(self, env):
        put(env, (A, "mine"))
        code, _, _ = env.run("note", "--", ref(A), "theirs")
        assert code == 0
        assert notes(env) == {A: "theirs"}

    def test_no_result_ever_puts_note_text_in_the_message(self, env):
        put(env, (A, SECRET))
        _, doc, _ = env.run("note", "--expect-none", "--", ref(A), "x")
        assert SECRET not in doc["message"]
        _, doc, _ = env.run("note", "--", ref(A), SECRET + BIDI)
        assert SECRET not in doc["message"]
        _, doc, _ = env.run("note", "--", ref(A), SECRET + "2")
        assert SECRET not in doc["message"]
        _, doc, _ = env.run("note", "--", ref(A), SECRET + "3")
        assert SECRET not in doc["message"]
        _, doc, _ = env.run("unnote", "--", ref(A))
        assert SECRET not in doc["message"]
        assert doc["replaced_note"].startswith(SECRET)


class TestStoredBlankNote:
    @pytest.mark.parametrize("text", BLANKS, ids=BLANK_IDS)
    def test_a_stored_blank_note_can_be_replaced_when_it_is_the_expected_note(self, env, text):
        put(env, (A, text))
        code, _, _ = env.run("note", "--expect", "--", ref(A), text, "next")
        assert code == 0
        assert notes(env) == {A: "next"}

    @pytest.mark.parametrize("text", BLANKS, ids=BLANK_IDS)
    def test_a_stored_blank_note_can_be_cleared_when_it_is_the_expected_note(self, env, text):
        put(env, (A, text))
        code, doc, _ = env.run("unnote", "--expect", "--", ref(A), text)
        assert (code, statuses(doc)) == (0, [(ref(A), "note-cleared")])
        assert notes(env) == {A: None}

    def test_a_list_holding_a_blank_note_is_read_and_another_add_keeps_the_note_byte_for_byte(self, env):
        put(env, (A, BLANKS[-1]))
        stored = Store(env.vault_dir).read_list(DEFAULT)
        assert [(e.key, e.note) for e in stored.entries] == [(("task", "a"), BLANKS[-1])]
        code, _, _ = env.run("add", "--top", "--", ref("task/n1"))
        assert code == 0
        assert notes(env) == {A: BLANKS[-1], "task/n1": None}


class TestValuesAreTakenVerbatim:
    @pytest.mark.parametrize("text", ["--", "-x", "--help", "a -- b", "--expect"])
    def test_a_note_value_that_looks_like_an_option_is_stored_as_written(self, env, text):
        put(env, A)
        code, _, _ = env.run("note", "--", ref(A), text)
        assert code == 0
        assert notes(env) == {A: text}

    @pytest.mark.parametrize("argv", [
        ["note", ref(A), "text"],
        ["note", "--", ref(A)],
        ["note", "--", ref(A), "one", "two"],
        ["note", "--expect", "--", ref(A), "text"],
        ["note", "--", ref(A), "expected", "text"],
        ["note", "--expect", "--expect-none", "--", ref(A), "x", "y"],
        ["unnote", ref(A)],
        ["unnote", "--", ref(A), ref(B)],
        ["unnote", "--expect", "--", ref(A)],
        ["unnote", "--"],
    ])
    def test_a_wrong_value_count_or_a_missing_separator_is_a_usage_error_with_no_result(self, env, argv):
        put(env, (A, "mine"))
        before = env.raw()
        code, doc, err = env.run(*argv)
        assert (code, doc) == (2, None)
        assert err.startswith("docket:")
        assert env.raw() == before


class TestOtherCommandsKeepNotes:
    @pytest.mark.parametrize("argv", [
        ["move", "--before", ref(A), "--", ref(C)],
        ["top", "--", ref(C)],
        ["set-order", "--", DEFAULT, "was", ref(A), ref(B), ref(C), "now", ref(C), ref(B), ref(A)],
        ["depend", "--", ref(C), ref(B)],
        ["undepend", "--", ref(A), ref(B)],
        ["attach", "--", ref(B), "trailhead/docket"],
        ["detach", "--", ref(B)],
        ["add", "--top", "--", ref("task/n1")],
    ])
    def test_every_note_survives_a_command_that_does_not_touch_notes(self, env, argv):
        put(env, {"kind": "task", "slug": "a", "note": "na " + SECRET, "depends_on": [{"kind": "task", "slug": "b"}]},
            {"kind": "task", "slug": "b", "note": "nb", "workspace": {"group": "trailhead", "slug": "docket"}},
            (C, "nc"))
        code, doc, _ = env.run(*argv)
        assert code == 0
        assert notes(env) | {"task/n1": None} == {A: "na " + SECRET, B: "nb", C: "nc", "task/n1": None}
        assert SECRET not in json.dumps(doc)

    def test_removing_then_adding_the_same_ref_gives_an_entry_with_no_note(self, env):
        put(env, (A, "gone with it"), B)
        env.run("remove", "--", ref(A))
        env.run("add", "--", ref(A))
        assert notes(env) == {B: None, A: None}


class TestPipeline:
    def test_a_held_lock_times_out_the_change_and_writes_nothing(self, env):
        put(env, A)
        before = env.raw()
        with contextlib.ExitStack() as holder:
            holder.enter_context(Store(env.vault_dir).locked())
            code, doc, err = env.run("note", "--", ref(A), "hi")
        assert (code, doc) == (1, None)
        assert "docket lock" in err
        assert env.raw() == before

    def test_a_failed_post_sync_reports_saved_not_synced_with_the_note_stored(self, env):
        put(env, A)
        env.fake.sync_plan = {1: "holding"}
        code, doc, _ = env.run("note", "--", ref(A), "hi")
        assert (code, doc["outcome"]) == (3, "saved-not-synced")
        assert notes(env) == {A: "hi"}

    def test_a_remote_copy_that_replaced_the_note_is_lost_to_remote_showing_the_stored_note(self, env):
        put(env, (A, "remote"))
        remote = env.list_path().read_text()
        env.fake.sync_hooks = {1: _replace_with(env, remote)}
        code, doc, _ = env.run("note", "--", ref(A), "mine")
        assert (code, doc["outcome"]) == (4, "lost-to-remote")
        assert doc["lists"] == {DEFAULT: [{"kind": "task", "slug": "a", "note": "remote"}]}

    def test_a_remote_copy_that_restored_a_cleared_note_is_lost_to_remote(self, env):
        put(env, (A, "mine"))
        remote = env.list_path().read_text()
        env.fake.sync_hooks = {1: _replace_with(env, remote)}
        code, doc, _ = env.run("unnote", "--", ref(A))
        assert (code, doc["outcome"]) == (4, "lost-to-remote")

    def test_a_remote_edit_that_kept_the_note_is_saved(self, env):
        put(env, A)

        def merged(fake):
            put(env, "task/other-host", (A, "mine"))

        env.fake.sync_hooks = {1: merged}
        code, doc, _ = env.run("note", "--", ref(A), "mine")
        assert (code, doc["outcome"]) == (0, "saved")

    def test_a_lost_add_on_a_list_holding_notes_carries_no_note_text(self, env):
        put(env, (A, SECRET))
        original = env.list_path().read_text()
        env.fake.sync_hooks = {1: _replace_with(env, original)}
        code, doc, _ = env.run("add", "--", ref("task/n1"))
        assert (code, doc["outcome"]) == (4, "lost-to-remote")
        assert SECRET not in json.dumps(doc)

    def test_a_note_on_a_list_read_out_of_order_moves_nothing_and_looks_up_no_record(self, env):
        put(env, {"kind": "task", "slug": "a", "depends_on": [{"kind": "task", "slug": "b"}]}, B)
        code, doc, _ = env.run("note", "--", ref(A), "hi")
        assert (code, statuses(doc)) == (0, [(ref(A), "note-set")])
        assert list(notes(env)) == [A, B]
        assert [c for c in env.fake.calls if c[:2] == ["lore", "record"]] == []

    def test_a_note_or_unnote_is_allowed_on_a_list_whose_dependencies_form_a_cycle(self, env):
        put(env, {"kind": "task", "slug": "a", "depends_on": [{"kind": "task", "slug": "b"}]},
            {"kind": "task", "slug": "b", "depends_on": [{"kind": "task", "slug": "a"}]})
        code, doc, _ = env.run("note", "--", ref(A), "hi")
        assert (code, statuses(doc)) == (0, [(ref(A), "note-set")])
        code, doc, _ = env.run("unnote", "--", ref(A))
        assert (code, statuses(doc)) == (0, [(ref(A), "note-cleared")])
