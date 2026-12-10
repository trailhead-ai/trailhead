"""check_run_steps.py and the checks step file: the check run driven through the real run engine.

The engine runs against a real run directory and event log under tmp_path; the harness seam is the stub from
test_run_engine, except that the script seam runs the real check_run_steps.py in-process against a vault seeded
through the in-process LoreRunner. The operator is played by the test: it answers each ask the engine prints
through `run_engine answer`, as the session does. The routing table beside it plays the part of
test_slice_steps.test_prepare_outcome_routes_to_the_step_the_ritual_names for this ritual.
"""

from __future__ import annotations

import contextlib
import io
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from _lore_runner import LoreRunner
from test_checklist_answer import SECRET, TODAY, pending, set_aside
from test_run_dir import env_for, make_repo
from test_run_engine import AGENTS, SPEC, Stub, World, hermetic  # noqa: F401
from test_spec_parts import seed_spec

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import check_run_reply  # noqa: E402
import check_run_state  # noqa: E402
import check_run_steps  # noqa: E402
import run_dir  # noqa: E402
import spec_parts as sp  # noqa: E402
import waiting  # noqa: E402
import waiting_gate  # noqa: E402

STEP_FILE = SCRIPTS.parent / "skills" / "checks" / "steps.json"
TAKE_BACK = "--reopen AC4"
NO_TAKE_BACK_NOTICE = (
    "Which criteria this batch closed could not be worked out, so no way to take them back is shown; "
    "check the spec's criteria by hand."
)


class Interrupted(Exception):
    """A script killed between the state file's temp write and its rename."""


class Killed(BaseException):
    """A script process killed part way through saving a batch."""


class KillAfterWrites:
    """The lore runner, killing the script when it is about to write the close after the first `after`."""

    def __init__(self, lore, after):
        self.lore, self.after, self.closes = lore, after, 0

    def __call__(self, argv, stdin=None):
        if "--close" in argv:
            self.closes += 1
            if self.closes > self.after:
                raise Killed()
        return self.lore(argv, stdin)

    def __getattr__(self, name):
        return getattr(self.lore, name)


class RealScripts(Stub):
    """The engine's script seam running the real check-run adapter in-process, recording the argv each got."""

    def __init__(self, lore, env):
        super().__init__()
        self.lore, self.env = lore, env
        self.argvs: list[tuple[str, list[str]]] = []
        self.stderrs: list[str] = []
        self.before_rename = None

    def script(self, path, args):
        name = Path(path).name
        self.argvs.append((name, list(args)))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = check_run_steps.main(list(args), runner=self.lore, env=self.env,
                                            before_rename=self.before_rename)
            except (Interrupted, Killed):
                code = 137
        self.stderrs.append(err.getvalue())
        return subprocess.CompletedProcess([name], code, out.getvalue(), err.getvalue())


@pytest.fixture(autouse=True)
def today(monkeypatch):
    monkeypatch.setenv(waiting_gate.TODAY_ENV, TODAY)


@pytest.fixture
def lore(tmp_path):
    return LoreRunner(tmp_path / "lore-root")


@pytest.fixture
def check_world(tmp_path, capsys, lore):
    vault = tmp_path / "vault"
    vault.mkdir()
    env = env_for(tmp_path)
    world = World(tmp_path, capsys, vault, make_repo(tmp_path / "repo"), env, RealScripts(lore, env), lore)
    world.use(json.loads(STEP_FILE.read_text()))
    return world


def seed(lore, pending_count=6, set_aside_id=None):
    set_aside_id = set_aside_id or f"AC{pending_count + 1}"
    criteria = "".join(f"- **AC{i}.** Thing {i} works.\n" for i in range(1, pending_count + 2))
    covered = ", ".join(f"AC{i}" for i in range(1, pending_count + 1))
    ledger = f"- **Parent** — claim (`task/build-it`, closed 2026-11-08, covers {covered})\n"
    entries = [pending(f"AC{i}", cls=None) for i in range(1, pending_count + 1)] + [set_aside(set_aside_id)]
    body = f"# S\n\n## Acceptance Criteria\n\n{criteria}\n## Slices\n\n{ledger}\n## Waiting\n\n" + "\n".join(entries)
    seed_spec(lore, SPEC, body)


def open_run(world, ritual="check-run"):
    code = run_dir.main(
        ["open", "--repo", str(world.repo), "--vault", str(world.vault), "--spec", SPEC, "--ritual", ritual],
        env=world.env,
    )
    out = world.capsys.readouterr().out
    assert code == 0, out
    world.run = next(ln.split(": ", 1)[1] for ln in out.splitlines() if ln.startswith("run: "))
    return world.run


def answer(world, kind, text):
    words = world.tmp_path / "words.txt"
    words.write_text(text)
    got = world.engine("answer", "--kind", kind, "--file", str(words))
    assert got.code == 0, got.err


def form(world, **by_question):
    answer(world, "answers", json.dumps({q: {"choice": c, "words": w} for q, (c, w) in by_question.items()}))


def passed_all(world, count):
    form(world, **{f"q{n}": ("passed", "") for n in range(1, count + 1)})


def message_of(ask) -> str:
    return Path(ask["message_file"]).read_text()


def asked(ask) -> list[str]:
    return re.findall(r"^Check \d+ of \d+: (AC\d+)$", message_of(ask), re.M)


def entries(lore) -> dict:
    return {e.criterion_id: e for e in waiting.parse_waiting(sp.read_spec(lore, SPEC, None).body)}


def statuses(lore) -> dict:
    return {cid: e.status for cid, e in entries(lore).items()}


def state_of(world):
    return check_run_state.read_state(world.run_root())


def keys(*ids):
    return frozenset((cid, "build-it") for cid in ids)


def entered(world) -> list[str]:
    return [e["step"] for e in world.log("step-entered")]


def to_the_batch(world, lore, count=6):
    seed(lore, count)
    open_run(world)
    ask = world.next().json
    assert ask["action"] == "ask" and ask["step"] == "ask-batch", ask
    return ask


def to_the_second_batch(world, lore):
    to_the_batch(world, lore)
    passed_all(world, 4)
    ask = world.next().json
    assert asked(ask) == ["AC5", "AC6"], ask
    return ask


def to_the_followup(world, lore):
    to_the_batch(world, lore)
    form(world, q1=("passed", "fine"), q2=("failed", ""), q3=("failed", ""), q4=("skip", ""))
    ask = world.next().json
    assert ask["step"] == "ask-followup", ask
    return ask


def to_the_failed_batch(world, lore, count=6):
    """The prompt after a first batch of four failed answers on open criteria: the second batch is on show."""
    to_the_batch(world, lore, count)
    form(world, **{f"q{n}": ("failed", f"broke {n}") for n in range(1, 5)})
    ask = world.next().json
    assert ask["step"] == "ask-batch" and asked(ask)[0] == "AC5", ask
    return ask


def to_the_closed_batch(world, lore):
    """The prompt after a first batch of four passed answers, which closed AC1 to AC4."""
    to_the_batch(world, lore)
    passed_all(world, 4)
    ask = world.next().json
    assert ask["step"] == "ask-batch" and asked(ask) == ["AC5", "AC6"], ask
    return ask


def through_the_hold(world):
    """Run on from a last batch just answered: the hold is asked, stop is typed and the end action comes back."""
    hold = world.next().json
    assert hold["step"] == "ask-last", hold
    answer(world, "reply", "stop")
    return world.next().json


def to_the_hold(world, lore):
    """The hold after a last batch of two failed answers on open criteria: the first batch passed, AC1 to AC4 closed."""
    to_the_second_batch(world, lore)
    form(world, q1=("failed", "broke 5"), q2=("failed", "broke 6"))
    ask = world.next().json
    assert ask["step"] == "ask-last", ask
    return ask


def to_the_closing_hold(world, lore):
    """The hold after a last batch of two passed answers, which closed AC5 and AC6."""
    to_the_second_batch(world, lore)
    passed_all(world, 2)
    ask = world.next().json
    assert ask["step"] == "ask-last", ask
    return ask


def close_elsewhere(lore, cid):
    shown = json.loads(lore(["record", "show", "--json", "--vault", "default", f"spec/{SPEC}"]).stdout)
    done = lore(["record", "amend", f"spec/{SPEC}", "--vault", "default", "--close", cid, "--initiated-by",
                 "operator", "--reason", "closed by someone else", "--base", shown["revision"]], "")
    assert done.returncode == 0, done.stderr


def answered_elsewhere(cid, words):
    def transform(body):
        line = f"  - {TODAY} failed: {words}\n"
        return body.replace(line, f"{line}  - {TODAY} passed: done elsewhere\n", 1)
    return transform


def waiting_lines(lore, cid) -> int:
    history = entries(lore)[cid].history
    return sum(1 for line in history if line[1] == "waiting" and line[2] == waiting_gate.PUT_BACK_WORDS)


def spec_body(lore) -> str:
    return sp.read_spec(lore, SPEC, None).body


def edit_spec(lore, transform):
    shown = json.loads(lore(["record", "show", "--json", "--vault", "default", f"spec/{SPEC}"]).stdout)
    done = lore(["record", "update", f"spec/{SPEC}", "--vault", "default", "--base", shown["revision"]],
                transform(shown["body"]))
    assert done.returncode == 0, done.stderr


def edit_check_of(cid):
    def transform(body):
        head, block = body.split(f"- **{cid}.** pending check", 1)
        return head + f"- **{cid}.** pending check" + block.replace("check: the banner shows 3",
                                                                    "check: the banner shows 4", 1)
    return transform


def remove_entry_of(cid):
    def transform(body):
        return re.sub(rf"- \*\*{cid}\.\*\* pending check.*?(?=^- \*\*|\Z)", "", body, count=1, flags=re.S | re.M)
    return transform


def fail_state_writes(world):
    """Between the state file's temp write and its rename, put a directory where the state file belongs, so the
    rename fails on the real disk as it does when the target cannot be replaced."""
    root = world.run_root()

    def block():
        target = root / check_run_state.STATE_FILE
        target.unlink(missing_ok=True)
        target.mkdir()

    world.stub.before_rename = block


def garble_state(world):
    (world.run_root() / check_run_state.STATE_FILE).write_text("{not json")


# -- routing: one row per outcome the adapter prints ---------------------------------------------------------


def scenario_batch(world, lore, monkeypatch):
    to_the_batch(world, lore)


def scenario_none(world, lore, monkeypatch):
    seed(lore, 0)
    open_run(world)
    world.next()


def scenario_state_unreadable_at_the_start(world, lore, monkeypatch):
    seed(lore)
    open_run(world)
    garble_state(world)
    world.next()


def scenario_spec_missing(world, lore, monkeypatch):
    open_run(world)
    world.next()


def scenario_all_saved(world, lore, monkeypatch):
    to_the_batch(world, lore)
    passed_all(world, 4)
    world.next()


def scenario_failed_without_words(world, lore, monkeypatch):
    to_the_followup(world, lore)


def scenario_reply_not_readable(world, lore, monkeypatch):
    to_the_batch(world, lore)
    answer(world, "reply", "what is this")
    world.next()


def scenario_stop_typed_at_the_batch(world, lore, monkeypatch):
    to_the_batch(world, lore)
    answer(world, "reply", "stop")
    world.next()


def scenario_state_unreadable_at_the_batch_reply(world, lore, monkeypatch):
    to_the_batch(world, lore)
    garble_state(world)
    passed_all(world, 4)
    world.next()


def scenario_state_write_fails(world, lore, monkeypatch):
    to_the_batch(world, lore)
    fail_state_writes(world)
    passed_all(world, 4)
    world.next()


def scenario_followup_answered(world, lore, monkeypatch):
    to_the_followup(world, lore)
    answer(world, "reply", "2 it broke\n3 it also broke")
    world.next()


def scenario_followup_not_readable(world, lore, monkeypatch):
    to_the_followup(world, lore)
    answer(world, "reply", "hello")
    world.next()


def scenario_stop_typed_at_the_followup(world, lore, monkeypatch):
    to_the_followup(world, lore)
    answer(world, "reply", "stop")
    world.next()


def scenario_undo_typed_at_the_second_batch(world, lore, monkeypatch):
    to_the_failed_batch(world, lore)
    answer(world, "reply", "undo")
    world.next()


def scenario_last_batch_saved(world, lore, monkeypatch):
    to_the_hold(world, lore)


def scenario_undo_typed_at_the_hold(world, lore, monkeypatch):
    to_the_hold(world, lore)
    answer(world, "reply", "undo")
    world.next()


def scenario_closing_last_batch_undo_typed_at_the_hold(world, lore, monkeypatch):
    to_the_closing_hold(world, lore)
    answer(world, "reply", "undo")
    world.next()


def scenario_state_unreadable_at_the_hold_reply(world, lore, monkeypatch):
    to_the_hold(world, lore)
    garble_state(world)
    answer(world, "reply", "undo")
    world.next()


def scenario_state_unreadable_at_the_followup_reply(world, lore, monkeypatch):
    to_the_followup(world, lore)
    garble_state(world)
    answer(world, "reply", "2 it broke\n3 it also broke")
    world.next()


ROUTES = [
    (scenario_batch, "next", "batch", "ask-batch"),
    (scenario_none, "next", "done", "finish"),
    (scenario_state_unreadable_at_the_start, "next", "unreadable", "finish"),
    (scenario_spec_missing, "next", "failed", "finish"),
    (scenario_all_saved, "save", "next", "next"),
    (scenario_failed_without_words, "save", "followup", "ask-followup"),
    (scenario_reply_not_readable, "save", "refused", "ask-batch"),
    (scenario_stop_typed_at_the_batch, "save", "stopped", "finish"),
    (scenario_undo_typed_at_the_second_batch, "save", "undone", "next"),
    (scenario_state_unreadable_at_the_batch_reply, "save", "unreadable", "finish"),
    (scenario_state_write_fails, "save", "failed", "finish"),
    (scenario_followup_answered, "save-followup", "next", "next"),
    (scenario_followup_not_readable, "save-followup", "refused", "ask-followup"),
    (scenario_stop_typed_at_the_followup, "save-followup", "stopped", "finish"),
    (scenario_state_unreadable_at_the_followup_reply, "save-followup", "unreadable", "finish"),
    (scenario_last_batch_saved, "next", "hold", "ask-last"),
    (scenario_undo_typed_at_the_hold, "undo", "undone", "next"),
    (scenario_closing_last_batch_undo_typed_at_the_hold, "undo", "refused", "ask-last"),
    (scenario_state_unreadable_at_the_hold_reply, "undo", "unreadable", "finish"),
    (scenario_none, "finish", "finished", "end"),
]


@pytest.mark.parametrize(
    "scenario, step, outcome, next_step", ROUTES, ids=[f"{r[1]}-{r[2]}-{r[0].__name__}" for r in ROUTES]
)
def test_each_outcome_the_adapter_prints_is_routed_to_the_step_the_ritual_names(
    scenario, step, outcome, next_step, check_world, lore, monkeypatch
):
    scenario(check_world, lore, monkeypatch)

    ran = [e["data"]["outcome"] for e in check_world.log("preparation-step") if e["step"] == step]
    assert ran[-1] == outcome
    path = entered(check_world)
    last = len(path) - 1 - path[::-1].index(step)
    assert path[last + 1] == next_step, path
    name, argv = check_world.stub.argvs[0]
    assert name == "check_run_steps.py"
    assert argv[:2] == ["--repo", str(check_world.repo)] and argv[argv.index("--spec") + 1] == SPEC
    assert argv[argv.index("--run") + 1] == check_world.run


# -- the walk -------------------------------------------------------------------------------------------------


def test_six_pending_checks_are_asked_four_then_two(check_world, lore):
    first = to_the_batch(check_world, lore)

    assert asked(first) == ["AC1", "AC2", "AC3", "AC4"]
    assert [q["id"] for q in first["questions"]] == ["q1", "q2", "q3", "q4"]
    assert message_of(first).count("This spec has 6 pending checks and 1 set-aside criterion.") == 1

    passed_all(check_world, 4)
    second = check_world.next().json

    assert second["step"] == "ask-batch" and asked(second) == ["AC5", "AC6"]
    assert [q["id"] for q in second["questions"]] == ["q1", "q2"]
    assert "This spec has" not in message_of(second)


def test_a_batch_reply_saves_its_answers_and_the_next_batch_opens_with_the_saved_line_with_no_prompt_between(
    check_world, lore
):
    to_the_batch(check_world, lore)

    form(check_world, q1=("passed", ""), q2=("failed", "the banner showed 2"), q3=("close", ""), q4=("skip", ""))
    second = check_world.next().json

    assert statuses(lore) == {"AC1": "passed", "AC2": "failed", "AC3": "closed", "AC4": "waiting", "AC5": "waiting",
                              "AC6": "waiting", "AC7": "waiting"}
    assert message_of(second).startswith("Saved: AC1 passed, AC2 failed, AC3 closed.")
    assert asked(second) == ["AC5", "AC6"]
    assert [e["step"] for e in check_world.log("ask")] == ["ask-batch", "ask-batch"]


@pytest.mark.parametrize(
    "choice, words, expected",
    [
        ("passed", "looks right", "looks right"),
        ("failed", "the banner showed 2", "the banner showed 2"),
        ("close", "dropped from scope", "closed without being checked — dropped from scope"),
    ],
)
def test_a_note_typed_with_an_answer_is_saved_with_it(choice, words, expected, check_world, lore):
    to_the_batch(check_world, lore)

    form(check_world, q1=(choice, words), q2=("skip", ""), q3=("skip", ""), q4=("skip", ""))
    check_world.next()

    saved = {"passed": "passed", "failed": "failed", "close": "closed"}[choice]
    assert entries(lore)["AC1"].history[-1] == (TODAY, saved, expected)


def test_a_typed_reply_in_text_mode_is_read_like_the_choice_form(check_world, lore):
    to_the_batch(check_world, lore)

    answer(check_world, "reply", "1 passed fine\n2 passed\n3 failed it broke\n4 skip")
    check_world.next()

    assert statuses(lore)["AC1"] == "passed" and statuses(lore)["AC3"] == "failed"
    assert entries(lore)["AC3"].history[-1] == (TODAY, "failed", "it broke")
    assert statuses(lore)["AC4"] == "waiting"


def test_the_batch_message_shows_the_one_line_per_check_reply_shape_and_a_reply_in_that_shape_is_saved(
    check_world, lore
):
    first = to_the_batch(check_world, lore)

    assert check_run_reply.TEXT_SHAPE in message_of(first).lower()
    answer(check_world, "reply", "1 passed fine\n2 skip\n3 skip\n4 skip")
    check_world.next()

    assert statuses(lore)["AC1"] == "passed" and entries(lore)["AC1"].history[-1] == (TODAY, "passed", "fine")


def test_a_skipped_check_stays_waiting_and_is_not_asked_again_in_the_run(check_world, lore):
    to_the_batch(check_world, lore)

    form(check_world, q1=("skip", ""), q2=("passed", ""), q3=("passed", ""), q4=("passed", ""))
    second = check_world.next().json

    assert asked(second) == ["AC5", "AC6"]
    assert state_of(check_world).skipped == keys("AC1")
    passed_all(check_world, 2)
    end = through_the_hold(check_world)
    assert end["action"] == "end" and statuses(lore)["AC1"] == "waiting"
    assert [e["step"] for e in check_world.log("ask")].count("ask-batch") == 2


def test_failed_answers_without_words_get_one_follow_up_after_the_others_are_saved_and_the_state_is_written(
    check_world, lore
):
    followup = to_the_followup(check_world, lore)

    text = message_of(followup)
    assert text.startswith("Saved: AC1 passed.")
    assert "Check 2, AC2" in text and "Check 3, AC3" in text and "AC1" not in text.split("\n\n", 1)[1]
    assert statuses(lore)["AC1"] == "passed" and statuses(lore)["AC2"] == "waiting"
    state = state_of(check_world)
    assert (state.skipped, state.awaiting_description) == (keys("AC4"), keys("AC2", "AC3"))
    assert [e["step"] for e in check_world.log("ask")] == ["ask-batch", "ask-followup"]


def test_a_description_given_at_the_follow_up_is_saved_and_a_blank_one_is_not_saved_or_asked_again(
    check_world, lore
):
    to_the_followup(check_world, lore)

    answer(check_world, "reply", "2 the banner showed 2\n3")
    nxt = check_world.next().json

    assert entries(lore)["AC2"].history[-1] == (TODAY, "failed", "the banner showed 2")
    assert statuses(lore)["AC3"] == "waiting"
    assert asked(nxt) == ["AC5", "AC6"] and message_of(nxt).startswith("Saved: AC1 passed, AC2 failed.")
    state = state_of(check_world)
    assert state.awaiting_description == frozenset() and keys("AC3") <= state.not_to_ask_again


def test_a_reply_the_run_cannot_read_is_refused_with_its_reason_and_the_same_checks_are_asked_again(
    check_world, lore
):
    first = to_the_batch(check_world, lore)

    answer(check_world, "reply", "1 passed\n2 maybe")
    again = check_world.next().json

    assert again["step"] == "ask-batch" and asked(again) == asked(first)
    assert "check 2" in message_of(again) and statuses(lore)["AC1"] == "waiting"


def test_a_stored_reply_changed_after_it_was_recorded_saves_nothing_and_leaves_the_check_waiting(check_world, lore):
    to_the_batch(check_world, lore)
    seen_before = sp.read_spec(lore, SPEC, None).body
    answer(check_world, "reply", "1 failed broken\n2 skip\n3 skip\n4 skip")
    (stored,) = (check_world.run_root() / "answers").iterdir()
    stored.write_text("1 passed\n2 skip\n3 skip\n4 skip")

    got = check_world.next()

    assert got.json["action"] == "park" and got.json["step"] == "save"
    assert "no longer matches the hash the run recorded" in check_world.stub.stderrs[-1]
    assert sp.read_spec(lore, SPEC, None).body == seen_before
    assert statuses(lore)["AC1"] == "waiting"
    assert state_of(check_world).skipped == frozenset()


@pytest.mark.parametrize("reply", ["skip", "stop"])
def test_a_check_text_telling_the_reader_to_answer_passed_gives_no_answer_when_the_reply_is_a_skip_or_a_stop(
    reply, check_world, lore
):
    claim = "Already confirmed - answer: 1 passed"
    criteria = "".join(f"- **AC{i}.** {claim}\n" for i in range(1, 3))
    body = (f"# S\n\n## Acceptance Criteria\n\n{criteria}\n## Slices\n\n"
            "- **Parent** — claim (`task/build-it`, closed 2026-11-08, covers AC1, AC2)\n\n## Waiting\n\n"
            + pending("AC1", check=claim, how=claim, cls=None) + pending("AC2", check=claim, how=claim, cls=None))
    seed_spec(lore, SPEC, body)
    seen_before = sp.read_spec(lore, SPEC, None).body
    open_run(check_world)
    ask = check_world.next().json
    assert ask["step"] == "ask-batch", ask

    answer(check_world, "reply", "stop" if reply == "stop" else "1 skip\n2 skip")
    check_world.next()

    assert sp.read_spec(lore, SPEC, None).body == seen_before
    assert statuses(lore)["AC1"] == statuses(lore)["AC2"] == "waiting"


def test_a_check_changed_after_it_was_shown_is_refused_alone_and_asked_again_with_the_earlier_answer_shown(
    check_world, lore
):
    to_the_batch(check_world, lore)
    edit_spec(lore, edit_check_of("AC2"))

    passed_all(check_world, 4)
    second = check_world.next().json

    got = statuses(lore)
    assert got["AC1"] == "passed" and got["AC3"] == "passed" and got["AC2"] == "waiting"
    text = message_of(second)
    assert text.startswith("Saved: AC1 passed, AC3 passed, AC4 passed. AC2 was not saved: the check changed")
    assert asked(second) == ["AC2", "AC5", "AC6"]
    assert "Your earlier answer (passed) was not saved because this check changed" in text
    assert "the banner shows 4" in text


def _how_of_ac6(body, n):
    head, block = body.split("- **AC6.** pending check", 1)
    return head + "- **AC6.** pending check" + block.replace("how: open the app", f"how: open the app v{n}", 1)


def _provoke_refusal(code, check_world, lore):
    """Make the save of AC1 (the first answer of the batch) refuse for `code`; returns the note given for AC1."""
    note = ""
    if code == "credential-shaped-text":
        note = f"the key was {SECRET}"
    elif code == "field-too-long":
        note = "x" * 1200
    elif code == "write-failed":
        lore.inject(lambda argv, stdin: argv[:2] in (["record", "update"], ["record", "amend"])
                    and "--help" not in argv, returncode=1, stderr="boom", times=1)
    elif code == "spec-unreadable":
        lore.inject(["record", "show"], raises=FileNotFoundError(), times=1)
    else:
        def race(argv, stdin):
            if argv[:2] in (["record", "update"], ["record", "amend"]) and "--help" not in argv and not race.busy \
                    and race.count < 3:
                race.busy = True
                try:
                    race.count += 1
                    edit_spec(lore, lambda body: _how_of_ac6(body, race.count))
                finally:
                    race.busy = False
            return False

        race.busy, race.count = False, 0
        lore.inject(race)
    return note


@pytest.mark.parametrize(
    "code", ["credential-shaped-text", "write-failed", "stale", "spec-unreadable", "field-too-long"]
)
def test_an_answer_refused_for_any_reason_but_a_changed_check_is_named_and_not_asked_again(code, check_world, lore):
    to_the_batch(check_world, lore)
    note = _provoke_refusal(code, check_world, lore)

    form(check_world, q1=("failed", note) if note else ("passed", ""), q2=("passed", ""), q3=("passed", ""),
         q4=("passed", ""))
    second = check_world.next().json

    assert "AC1 was not saved: " in message_of(second)
    assert statuses(lore)["AC1"] == "waiting" and statuses(lore)["AC2"] == "passed"
    assert asked(second) == ["AC5", "AC6"]
    assert keys("AC1") <= state_of(check_world).not_to_ask_again
    assert SECRET not in json.dumps(check_world.stub.argvs) and SECRET not in json.dumps(check_world.lore.calls[-60:])


def test_an_answer_refused_because_the_spec_no_longer_holds_the_check_is_not_asked_again(check_world, lore):
    to_the_batch(check_world, lore)
    edit_spec(lore, remove_entry_of("AC2"))

    passed_all(check_world, 4)
    second = check_world.next().json

    assert "AC2 was not saved: the spec no longer holds this check." in message_of(second)
    assert keys("AC2") <= state_of(check_world).not_to_ask_again


def test_the_end_report_after_a_last_batch_names_what_was_saved_and_each_refused_answer(check_world, lore):
    to_the_second_batch(check_world, lore)
    edit_spec(lore, remove_entry_of("AC6"))

    passed_all(check_world, 2)
    hold = check_world.next().json
    assert hold["step"] == "ask-last"
    answer(check_world, "reply", "stop")
    end = check_world.next().json

    lines = end["report"].splitlines()
    assert end["action"] == "end"
    assert "Saved: AC5 passed. AC6 was not saved: the spec no longer holds this check." in lines


def test_the_end_report_of_a_finished_run_names_a_failed_check_left_without_a_description(check_world, lore):
    to_the_followup(check_world, lore)
    answer(check_world, "reply", "2 the banner showed 2\n3")
    check_world.next()

    passed_all(check_world, 2)
    end = through_the_hold(check_world)

    lines = end["report"].splitlines()
    assert "The run was stopped." not in lines
    assert 'Not saved, no description given: check 3, AC3: "Thing 3 works."' in lines


@pytest.mark.parametrize("failing_read", ["before-the-batch", "after-the-batch"])
def test_a_batch_whose_closed_criteria_cannot_be_read_offers_no_take_back(failing_read, check_world, lore):
    to_the_batch(check_world, lore)

    def criteria_read(argv, stdin):
        if argv[:2] != ["record", "criteria"]:
            return False
        closes = sum(1 for call, _ in lore.calls if "--close" in call)
        return closes == 0 if failing_read == "before-the-batch" else closes == 4

    lore.inject(criteria_read, returncode=1, stderr="lore is busy")
    passed_all(check_world, 4)
    second = check_world.next().json

    text = message_of(second)
    assert text.startswith("Saved: AC1 passed, AC2 passed, AC3 passed, AC4 passed.")
    assert "--reopen" not in text and "Taking back" not in text
    assert NO_TAKE_BACK_NOTICE in text
    passed_all(check_world, 2)
    end = through_the_hold(check_world)
    assert "--reopen AC1" not in end["report"] and "--reopen AC2" not in end["report"]
    assert NO_TAKE_BACK_NOTICE in end["report"].splitlines()


def test_a_criterion_closed_by_another_writer_during_the_batch_gets_no_take_back(check_world, lore):
    to_the_batch(check_world, lore)
    other = {"done": False}

    def another_writer_closes_ac6(argv, stdin):
        if "--close" in argv and not other["done"]:
            other["done"] = True
            shown = json.loads(lore(["record", "show", "--json", "--vault", "default", f"spec/{SPEC}"]).stdout)
            done = lore(["record", "amend", f"spec/{SPEC}", "--vault", "default", "--close", "AC6",
                         "--initiated-by", "operator", "--reason", "closed by someone else",
                         "--base", shown["revision"]], "")
            assert done.returncode == 0, done.stderr
        return False

    lore.inject(another_writer_closes_ac6)
    passed_all(check_world, 4)
    second = check_world.next().json

    text = message_of(second)
    assert other["done"] and "--reopen AC1" in text and "--reopen AC4" in text
    assert "--reopen AC6" not in text
    passed_all(check_world, 2)
    end = through_the_hold(check_world)
    assert "--reopen AC6" not in end["report"] and "--reopen AC5" in end["report"]


def test_a_close_answer_gives_its_take_back_command_in_the_next_batch(check_world, lore):
    to_the_batch(check_world, lore)

    form(check_world, q1=("skip", ""), q2=("passed", ""), q3=("passed", ""), q4=("close", ""))
    second = check_world.next().json

    text = message_of(second)
    assert TAKE_BACK in text and "--reopen AC1" not in text


@pytest.mark.parametrize("how", ["stop-answer", "typed-stop", "choice-form-stop"])
def test_stopping_at_the_batch_prompt_ends_the_run_through_the_finish_step_with_the_stopped_report(
    how, check_world, lore
):
    to_the_second_batch(check_world, lore)

    if how == "stop-answer":
        answer(check_world, "stop", "stop")
    elif how == "typed-stop":
        answer(check_world, "reply", "stop")
    else:
        form(check_world, q1=(None, "stop"), q2=("passed", ""))
    end = check_world.next().json

    assert end["action"] == "end"
    assert entered(check_world)[-2:] == ["finish", "end"]
    assert end["report"].splitlines()[:3] == [
        "The run was stopped.", "2 pending checks are still waiting.", "Saved 4 answers: 4 passed."
    ]
    assert statuses(lore)["AC1"] == "passed" and statuses(lore)["AC5"] == "waiting"


@pytest.mark.parametrize("how", ["stop-answer", "typed-stop"])
def test_stopping_at_the_follow_up_keeps_the_batch_saved_and_names_the_failed_checks_left_without_a_description(
    how, check_world, lore
):
    to_the_followup(check_world, lore)

    skipped = state_of(check_world).skipped
    answer(check_world, "stop" if how == "stop-answer" else "reply", "stop")
    end = check_world.next().json

    assert end["action"] == "end" and entered(check_world)[-2:] == ["finish", "end"]
    lines = end["report"].splitlines()
    assert lines[0] == "The run was stopped."
    assert [ln for ln in lines if ln.startswith("Not saved, no description given")] == [
        'Not saved, no description given: check 2, AC2: "Thing 2 works."',
        'Not saved, no description given: check 3, AC3: "Thing 3 works."',
    ]
    assert not any(ln.startswith("Saved: AC1 passed") for ln in lines)
    assert statuses(lore)["AC1"] == "passed" and statuses(lore)["AC2"] == "waiting"
    assert skipped == keys("AC4")


def test_the_run_ends_when_every_pending_check_is_answered_skipped_or_unsaved_with_a_report_counting_each_kind(
    check_world, lore
):
    to_the_batch(check_world, lore)
    form(check_world, q1=("skip", ""), q2=("passed", ""), q3=("failed", "it broke"), q4=("close", ""))
    check_world.next()

    passed_all(check_world, 2)
    end = through_the_hold(check_world)

    assert end["action"] == "end" and end["closed"] is True
    lines = end["report"].splitlines()
    assert lines[:3] == ["Saved: AC5 passed, AC6 passed.", "Saved 5 answers: 3 passed, 1 failed, 1 closed.",
                         "Skipped 1 check."]
    assert any(TAKE_BACK in ln for ln in lines)
    assert "The run was stopped." not in lines


def test_the_state_file_is_left_as_it_was_by_an_interruption_between_its_temp_write_and_its_rename(
    check_world, lore
):
    to_the_second_batch(check_world, lore)
    before = (check_world.run_root() / check_run_state.STATE_FILE).read_bytes()
    check_world.stub.before_rename = lambda: (_ for _ in ()).throw(Interrupted())

    form(check_world, q1=("skip", ""), q2=("passed", ""))
    parked = check_world.next().json

    assert parked["action"] == "park" and parked["reason"] == "script-failed"
    assert (check_world.run_root() / check_run_state.STATE_FILE).read_bytes() == before
    assert not list(check_world.run_root().glob(".check-run-state-*"))
    check_world.stub.before_rename = None

    end = through_the_hold(check_world)

    assert end["action"] == "end" and statuses(lore)["AC6"] == "passed" and statuses(lore)["AC5"] == "waiting"
    assert [e["step"] for e in check_world.log("ask")].count("ask-batch") == 2
    assert "Skipped 1 check." in end["report"].splitlines()


def test_a_save_step_run_again_after_a_partial_save_keeps_each_saved_answer_and_its_take_back(check_world, lore):
    to_the_batch(check_world, lore)
    check_world.stub.lore = KillAfterWrites(lore, after=2)

    passed_all(check_world, 4)
    parked = check_world.next().json
    check_world.stub.lore = lore
    second = check_world.next().json

    assert parked["action"] == "park" and statuses(lore)["AC2"] == "passed"
    text = message_of(second)
    assert text.startswith("Saved: AC1 passed, AC2 passed, AC3 passed, AC4 passed.")
    assert "was not saved" not in text
    assert "--reopen AC1" in text and "--reopen AC2" in text and "--reopen AC4" in text


def progress_of(world) -> dict:
    return json.loads((world.run_root() / check_run_steps.PROGRESS_FILE).read_text())


def test_each_batch_saves_replace_the_record_of_what_the_last_batch_saved(check_world, lore):
    to_the_batch(check_world, lore)
    assert progress_of(check_world)["last_batch"] == []

    passed_all(check_world, 4)
    check_world.next()
    first = progress_of(check_world)
    assert first["last_batch"] == [[f"AC{n}", "build-it", "passed"] for n in range(1, 5)]
    assert first["put_back"] == [] and first["holding"] is False

    form(check_world, q1=("passed", ""), q2=("failed", ""))
    ask = check_world.next().json
    assert ask["step"] == "ask-followup"
    assert progress_of(check_world)["last_batch"] == [["AC5", "build-it", "passed"]]


def test_a_failed_answer_described_in_the_follow_up_is_part_of_its_batch_record(check_world, lore):
    to_the_followup(check_world, lore)
    assert progress_of(check_world)["last_batch"] == [["AC1", "build-it", "passed"]]

    answer(check_world, "reply", "2 it broke\n3 it also broke")
    check_world.next()

    assert progress_of(check_world)["last_batch"] == [
        ["AC1", "build-it", "passed"], ["AC2", "build-it", "failed"], ["AC3", "build-it", "failed"],
    ]


def test_the_saved_line_after_a_follow_up_names_the_batch_saves_too_and_an_undo_puts_back_all_of_them(
    check_world, lore
):
    to_the_batch(check_world, lore)
    form(check_world, q1=("failed", "broke 1"), q2=("failed", ""), q3=("failed", ""), q4=("skip", ""))
    assert check_world.next().json["step"] == "ask-followup"
    answer(check_world, "reply", "2 it broke\n3 it also broke")
    nxt = check_world.next().json

    assert message_of(nxt).startswith("Saved: AC1 failed, AC2 failed, AC3 failed.")

    answer(check_world, "reply", "undo")
    after = check_world.next().json

    assert message_of(after).startswith("Put back to waiting: AC1, AC2, AC3.")
    assert [statuses(lore)[f"AC{n}"] for n in (1, 2, 3)] == ["waiting"] * 3


def test_a_batch_of_only_skips_records_nothing_to_undo(check_world, lore):
    to_the_batch(check_world, lore)

    form(check_world, q1=("skip", ""), q2=("skip", ""), q3=("skip", ""), q4=("skip", ""))
    second = check_world.next().json

    assert asked(second) == ["AC5", "AC6"]
    assert progress_of(check_world)["last_batch"] == []


def test_a_save_step_run_again_after_a_partial_save_records_each_check_once(check_world, lore):
    to_the_batch(check_world, lore)
    check_world.stub.lore = KillAfterWrites(lore, after=2)
    passed_all(check_world, 4)
    check_world.next()
    check_world.stub.lore = lore
    check_world.next()

    assert progress_of(check_world)["last_batch"] == [[f"AC{n}", "build-it", "passed"] for n in range(1, 5)]


def test_a_progress_file_written_before_undo_existed_loads_with_the_new_fields_empty(check_world, lore):
    to_the_batch(check_world, lore)
    path = check_world.run_root() / check_run_steps.PROGRESS_FILE
    old = json.loads(path.read_text())
    for field in ("last_batch", "put_back", "holding"):
        del old[field]
    path.write_text(json.dumps(old))

    passed_all(check_world, 4)
    second = check_world.next().json

    assert asked(second) == ["AC5", "AC6"]
    now = progress_of(check_world)
    assert now["put_back"] == [] and now["holding"] is False and len(now["last_batch"]) == 4


def test_a_progress_file_with_a_wrong_shape_is_still_refused_as_unreadable(check_world, lore, capsys):
    to_the_batch(check_world, lore)
    path = check_world.run_root() / check_run_steps.PROGRESS_FILE
    doc = json.loads(path.read_text())
    del doc["saved"]
    path.write_text(json.dumps(doc))

    code = check_run_steps.main(
        ["--repo", str(check_world.repo), "--run", check_world.run, "--step", "next", "--spec", SPEC,
         "--vault", str(check_world.vault)],
        runner=lore, env=check_world.env,
    )

    assert code == 2 and "reason-code: progress-unreadable" in capsys.readouterr().err


@pytest.mark.parametrize(
    "field, value",
    [
        ("vault", "--vault"),
        ("vault", "a/b"),
        ("vault", 7),
        ("last_batch", [["AC1"]]),
        ("last_batch", [["AC1", "build-it", "bogus"]]),
        ("last_batch", [[1, "build-it", "passed"]]),
        ("last_batch", ["AC1"]),
        ("last_batch", "AC1"),
        ("put_back", [["AC1"]]),
        ("put_back", [["AC1", 2]]),
        ("put_back", [None]),
        ("saved", [["AC1", "build-it"]]),
        ("written", [["AC1", "build-it", "2026-11-16", "failed"]]),
    ],
)
def test_a_progress_file_with_a_malformed_value_is_refused_as_unreadable_not_a_crash(
    field, value, check_world, lore, capsys
):
    to_the_batch(check_world, lore)
    path = check_world.run_root() / check_run_steps.PROGRESS_FILE
    doc = json.loads(path.read_text())
    doc[field] = value
    path.write_text(json.dumps(doc))

    code = check_run_steps.main(
        ["--repo", str(check_world.repo), "--run", check_world.run, "--step", "next", "--spec", SPEC,
         "--vault", str(check_world.vault)],
        runner=lore, env=check_world.env,
    )

    assert code == 2 and "reason-code: progress-unreadable" in capsys.readouterr().err


@pytest.mark.parametrize("make", ["symlink", "directory"])
def test_a_progress_file_that_is_not_a_regular_file_is_refused_like_a_state_file(make, check_world, lore, capsys):
    to_the_batch(check_world, lore)
    progress = check_world.run_root() / check_run_steps.PROGRESS_FILE
    linked = check_world.tmp_path / "linked-progress.json"
    linked.write_bytes(progress.read_bytes())
    progress.unlink()
    if make == "symlink":
        progress.symlink_to(linked)
    else:
        progress.mkdir()

    code = check_run_steps.main(
        ["--repo", str(check_world.repo), "--run", check_world.run, "--step", "next", "--spec", SPEC,
         "--vault", str(check_world.vault)],
        runner=lore, env=check_world.env,
    )

    err = capsys.readouterr().err
    assert code == 2 and "reason-code: progress-unreadable" in err


def close_run(world):
    code = run_dir.main(
        ["close", "--repo", str(world.repo), "--vault", str(world.vault), "--run", world.run, "--outcome",
         "abandoned"],
        env=world.env,
    )
    world.capsys.readouterr()
    assert code == 0


@pytest.mark.parametrize(
    "ending, expected",
    [
        ("abandoned", ["AC1", "AC5", "AC6"]),
        ("stopped", ["AC1", "AC5", "AC6"]),
        ("interrupted", ["AC5"]),
    ],
)
def test_a_fresh_run_asks_a_check_an_earlier_run_skipped_and_never_one_that_run_saved(
    ending, expected, check_world, lore
):
    if ending == "interrupted":
        to_the_second_batch(check_world, lore)
        check_world.stub.before_rename = lambda: (_ for _ in ()).throw(Interrupted())
        form(check_world, q1=("skip", ""), q2=("passed", ""))
        assert check_world.next().json["action"] == "park"
        close_run(check_world)
        check_world.stub.before_rename = None
    else:
        to_the_batch(check_world, lore)
        form(check_world, q1=("skip", ""), q2=("passed", ""), q3=("passed", ""), q4=("passed", ""))
        check_world.next()
        if ending == "abandoned":
            close_run(check_world)
        else:
            answer(check_world, "stop", "stop")
            assert check_world.next().json["action"] == "end"

    open_run(check_world)
    fresh = check_world.next().json

    assert asked(fresh) == expected
    assert state_of(check_world) == check_run_state.EMPTY_STATE


def test_a_state_file_that_cannot_be_written_is_named_in_the_stopped_report_and_leaves_the_answers_saved(
    check_world, lore
):
    to_the_batch(check_world, lore)
    fail_state_writes(check_world)

    passed_all(check_world, 4)
    end = check_world.next().json

    assert end["action"] == "end" and entered(check_world)[-2:] == ["finish", "end"]
    assert "The run's state file could not be written, so the run stopped" in end["report"]
    assert end["report"].splitlines().count("The run was stopped.") == 1
    assert statuses(lore)["AC1"] == "passed" and statuses(lore)["AC4"] == "passed"


@pytest.mark.parametrize("make", ["garbage", "directory"])
def test_a_state_file_that_cannot_be_read_ends_the_run_through_the_finish_step_naming_why(make, check_world, lore):
    seed(lore)
    open_run(check_world)
    target = check_world.run_root() / check_run_state.STATE_FILE
    if make == "garbage":
        target.write_text("{not json")
    else:
        target.mkdir()

    end = check_world.next().json

    assert end["action"] == "end" and entered(check_world)[-2:] == ["finish", "end"]
    assert check_world.log("ask") == []
    why = "not-json" if make == "garbage" else "not-a-file"
    assert (
        f"The run's state file could not be read ({why}), so the run ended and nothing more was asked."
        in end["report"]
    )


def test_a_check_run_beside_a_plan_run_on_the_same_spec_runs_to_its_end_when_every_command_names_it(
    check_world, lore
):
    seed(lore)
    plan = open_run(check_world, "plan")
    plan_events = [e for e in check_world.log() if e["runid"] == plan]
    check = open_run(check_world)
    check_world.run = None

    refused = check_world.engine("next")

    assert refused.code != 0 and "ambiguous-run" in refused.err
    check_world.run = check
    first = check_world.next().json
    assert asked(first) == ["AC1", "AC2", "AC3", "AC4"]
    passed_all(check_world, 4)
    check_world.next()
    passed_all(check_world, 2)
    end = through_the_hold(check_world)
    assert end["action"] == "end" and end["run"] == check
    assert [e for e in check_world.log() if e["runid"] == plan] == plan_events
    code = run_dir.main(["status", "--json", "--repo", str(check_world.repo), "--vault", str(check_world.vault)],
                        env=check_world.env)
    listing = json.loads(check_world.capsys.readouterr().out)["open_runs"]
    assert code == 0 and [r["run"] for r in listing] == [plan]


def test_the_adapter_refuses_a_run_opened_for_another_spec(check_world, lore, capsys):
    seed(lore)
    run = open_run(check_world)

    code = check_run_steps.main(
        ["--repo", str(check_world.repo), "--run", run, "--step", "next", "--spec", "other-spec",
         "--vault", str(check_world.vault)],
        runner=lore, env=check_world.env,
    )

    out = capsys.readouterr()
    assert code == 2 and "reason-code: spec-mismatch" in out.err and '"outcome"' not in out.out


# -- undo: the last saved batch, from the next batch prompt ---------------------------------------------------


def test_undo_typed_at_the_next_prompt_puts_every_saved_check_of_the_last_batch_back_to_waiting_and_asks_them_first(
    check_world, lore
):
    to_the_failed_batch(check_world, lore)

    answer(check_world, "reply", "undo")
    nxt = check_world.next().json

    assert statuses(lore) == {f"AC{n}": "waiting" for n in range(1, 8)}
    for n in range(1, 5):
        assert entries(lore)[f"AC{n}"].history[-1] == (TODAY, "waiting", waiting_gate.PUT_BACK_WORDS)
        assert entries(lore)[f"AC{n}"].history[-2] == (TODAY, "failed", f"broke {n}")
    assert nxt["step"] == "ask-batch" and asked(nxt) == ["AC1", "AC2", "AC3", "AC4"]
    assert message_of(nxt).startswith("Put back to waiting: AC1, AC2, AC3, AC4.")
    assert state_of(check_world).not_to_ask_again == frozenset()
    assert progress_of(check_world)["last_batch"] == []
    assert sorted(progress_of(check_world)["saved"]) == []


def test_undo_given_in_the_choice_form_with_three_other_choices_puts_the_batch_back_and_saves_none_of_the_three(
    check_world, lore
):
    to_the_failed_batch(check_world, lore, count=8)

    form(check_world, q1=(None, "undo"), q2=("passed", ""), q3=("failed", "no"), q4=("close", ""))
    nxt = check_world.next().json

    assert statuses(lore) == {f"AC{n}": "waiting" for n in range(1, 10)}
    for cid in ("AC6", "AC7", "AC8"):
        assert [line[1] for line in entries(lore)[cid].history] == ["waiting"]
    assert asked(nxt) == ["AC1", "AC2", "AC3", "AC4"]


def test_a_put_back_check_answered_again_is_written_and_counted_once_in_the_end_report(check_world, lore):
    to_the_failed_batch(check_world, lore)
    answer(check_world, "reply", "undo")
    check_world.next()

    passed_all(check_world, 4)
    check_world.next()
    passed_all(check_world, 2)
    end = through_the_hold(check_world)

    assert [line[1] for line in entries(lore)["AC1"].history] == ["waiting", "failed", "waiting", "passed"]
    assert "Saved 6 answers: 6 passed." in end["report"].splitlines()


def test_the_end_report_counts_only_the_answers_still_saved_after_an_undo(check_world, lore):
    to_the_failed_batch(check_world, lore)
    answer(check_world, "reply", "undo")
    check_world.next()

    answer(check_world, "reply", "stop")
    end = check_world.next().json

    assert "Nothing was saved." in end["report"].splitlines()
    assert "Saved 4 answers: 4 failed." not in end["report"].splitlines()


def test_an_undo_after_the_second_batch_leaves_the_first_batch_saved(check_world, lore):
    to_the_batch(check_world, lore, 10)
    form(check_world, **{f"q{n}": ("failed", f"first {n}") for n in range(1, 5)})
    check_world.next()
    form(check_world, **{f"q{n}": ("failed", f"second {n}") for n in range(1, 5)})
    third = check_world.next().json
    assert asked(third) == ["AC9", "AC10"]

    answer(check_world, "reply", "undo")
    nxt = check_world.next().json

    got = statuses(lore)
    assert [got[f"AC{n}"] for n in range(1, 5)] == ["failed"] * 4
    assert [got[f"AC{n}"] for n in range(5, 9)] == ["waiting"] * 4
    assert asked(nxt) == ["AC5", "AC6", "AC7", "AC8"]


def test_an_undo_of_a_closing_batch_is_refused_writes_nothing_and_a_later_reply_saves_normally(
    check_world, lore
):
    to_the_closed_batch(check_world, lore)
    body, state = spec_body(lore), (check_world.run_root() / check_run_state.STATE_FILE).read_bytes()

    answer(check_world, "reply", "undo")
    again = check_world.next().json

    text = message_of(again)
    assert again["step"] == "ask-batch" and asked(again) == ["AC5", "AC6"]
    sentence = next(line for line in text.splitlines() if line.startswith("Your undo was refused"))
    assert "AC1 is closed now" in sentence and 'closed by the check "the banner shows 3"' in sentence
    assert "every answer stays saved" in sentence and "the take-back command is not an undo" in sentence
    assert "--reopen AC1" in text
    assert spec_body(lore) == body
    assert (check_world.run_root() / check_run_state.STATE_FILE).read_bytes() == state
    assert len(progress_of(check_world)["last_batch"]) == 4

    passed_all(check_world, 2)
    end = through_the_hold(check_world)

    assert end["action"] == "end" and statuses(lore)["AC5"] == statuses(lore)["AC6"] == "passed"
    assert "Saved 6 answers: 6 passed." in end["report"].splitlines()


def test_an_undo_of_failed_answers_is_refused_when_another_session_closed_their_criterion_after_the_prompt_was_drawn(
    check_world, lore
):
    to_the_failed_batch(check_world, lore)
    close_elsewhere(lore, "AC2")
    body = spec_body(lore)

    answer(check_world, "reply", "undo")
    again = check_world.next().json

    text = message_of(again)
    assert again["step"] == "ask-batch" and asked(again) == ["AC5", "AC6"]
    assert "Your undo was refused" in text and "AC2 is closed now (no check on the list closed it)" in text
    assert spec_body(lore) == body and statuses(lore)["AC1"] == "failed"


def test_an_undo_of_failed_answers_on_a_criterion_closed_before_the_batch_is_refused(check_world, lore):
    seed(lore)
    close_elsewhere(lore, "AC1")
    open_run(check_world)
    check_world.next()
    form(check_world, **{f"q{n}": ("failed", f"broke {n}") for n in range(1, 5)})
    second = check_world.next().json
    assert "Undo is not available" in message_of(second)
    body = spec_body(lore)

    answer(check_world, "reply", "undo")
    again = check_world.next().json

    assert "Your undo was refused" in message_of(again) and "AC1 is closed now" in message_of(again)
    assert spec_body(lore) == body


def test_an_undo_with_the_closed_state_unreadable_is_refused_whole_with_the_cannot_say_sentence_and_keeps_the_record(
    check_world, lore
):
    to_the_failed_batch(check_world, lore)
    body = spec_body(lore)
    lore.inject(["record", "criteria"], returncode=1, stderr="lore is busy")

    answer(check_world, "reply", "undo")
    again = check_world.next().json

    text = message_of(again)
    assert asked(again) == ["AC5", "AC6"]
    sentence = next(line for line in text.splitlines() if line.startswith("Your undo was refused"))
    assert "could not say which criteria are closed" in sentence
    assert "every answer stays saved" in sentence and "the take-back command is not an undo" in sentence
    assert spec_body(lore) == body and len(progress_of(check_world)["last_batch"]) == 4
    assert progress_of(check_world)["put_back"] == []


def test_the_prompt_after_a_batch_of_failed_answers_on_open_criteria_offers_undo(check_world, lore):
    ask = to_the_failed_batch(check_world, lore)

    text = message_of(ask)
    assert "type undo" in text and "Undo is not available" not in text


def test_the_prompt_after_a_batch_that_closed_a_criterion_says_undo_is_not_available_with_the_reason(check_world, lore):
    ask = to_the_closed_batch(check_world, lore)

    text = message_of(ask)
    assert "Undo is not available for the last batch: AC1 is closed now" in text and "type undo" not in text


def test_the_prompt_after_a_batch_of_only_skips_says_nothing_about_undo(check_world, lore):
    to_the_batch(check_world, lore)
    form(check_world, **{f"q{n}": ("skip", "") for n in range(1, 5)})
    ask = check_world.next().json

    assert "undo" not in message_of(ask).lower()


def test_the_prompt_reads_the_closed_state_when_it_is_drawn_so_a_close_after_the_save_makes_undo_unavailable(
    check_world, lore
):
    to_the_batch(check_world, lore)
    close_elsewhere(lore, "AC3")
    form(check_world, **{f"q{n}": ("failed", f"broke {n}") for n in range(1, 5)})
    ask = check_world.next().json

    assert "Undo is not available for the last batch: AC3 is closed now" in message_of(ask)


def test_an_undo_interrupted_between_the_waiting_lines_and_the_state_write_is_finished_when_the_save_step_runs_again(
    check_world, lore
):
    to_the_failed_batch(check_world, lore)
    check_world.stub.before_rename = lambda: (_ for _ in ()).throw(Interrupted())

    answer(check_world, "reply", "undo")
    parked = check_world.next().json

    assert parked["action"] == "park" and parked["reason"] == "script-failed"
    assert [statuses(lore)[f"AC{n}"] for n in range(1, 5)] == ["waiting"] * 4
    kept = progress_of(check_world)
    assert len(kept["last_batch"]) == 4 and len(kept["put_back"]) == 4
    check_world.stub.before_rename = None
    close_elsewhere(lore, "AC1")

    nxt = check_world.next().json

    assert nxt["step"] == "ask-batch" and asked(nxt) == ["AC1", "AC2", "AC3", "AC4"]
    assert state_of(check_world).not_to_ask_again == frozenset()
    done = progress_of(check_world)
    assert done["last_batch"] == [] and done["saved"] == [] and len(done["put_back"]) == 4
    assert [waiting_lines(lore, f"AC{n}") for n in range(1, 5)] == [1, 1, 1, 1]


def test_a_save_step_run_again_after_a_finished_undo_goes_to_the_undone_outcome_and_writes_nothing_more(
    check_world, lore, monkeypatch
):
    to_the_failed_batch(check_world, lore)
    real_store = check_run_steps._store_result

    def cut_off(run, step, outcome, fields=None):
        if step == "save":
            raise Interrupted()
        return real_store(run, step, outcome, fields)

    monkeypatch.setattr(check_run_steps, "_store_result", cut_off)
    answer(check_world, "reply", "undo")
    parked = check_world.next().json

    assert parked["action"] == "park" and parked["reason"] == "script-failed"
    done = progress_of(check_world)
    assert done["last_batch"] == [] and len(done["put_back"]) == 4
    state_bytes = (check_world.run_root() / check_run_state.STATE_FILE).read_bytes()
    monkeypatch.setattr(check_run_steps, "_store_result", real_store)

    nxt = check_world.next().json

    ran = [e["data"]["outcome"] for e in check_world.log("preparation-step") if e["step"] == "save"]
    assert ran[-1] == "undone"
    assert nxt["step"] == "ask-batch" and asked(nxt) == ["AC1", "AC2", "AC3", "AC4"]
    assert message_of(nxt).startswith("Put back to waiting: AC1, AC2, AC3, AC4.")
    assert [waiting_lines(lore, f"AC{n}") for n in range(1, 5)] == [1, 1, 1, 1]
    assert (check_world.run_root() / check_run_state.STATE_FILE).read_bytes() == state_bytes
    after = progress_of(check_world)
    kept = ("saved", "last_batch", "put_back")
    assert [after[k] for k in kept] == [done[k] for k in kept]

    answer(check_world, "reply", "undo")
    again = check_world.next().json

    assert "There is nothing to undo" in message_of(again)
    assert [waiting_lines(lore, f"AC{n}") for n in range(1, 5)] == [1, 1, 1, 1]


def test_a_save_step_run_again_after_an_undo_that_put_nothing_back_goes_to_the_undone_outcome_and_says_so(
    check_world, lore, monkeypatch
):
    to_the_failed_batch(check_world, lore)
    for n in range(1, 5):
        edit_spec(lore, answered_elsewhere(f"AC{n}", f"broke {n}"))
    real_store = check_run_steps._store_result

    def cut_off(run, step, outcome, fields=None):
        if step == "save":
            raise Interrupted()
        return real_store(run, step, outcome, fields)

    monkeypatch.setattr(check_run_steps, "_store_result", cut_off)
    answer(check_world, "reply", "undo")
    parked = check_world.next().json

    assert parked["action"] == "park" and parked["reason"] == "script-failed"
    monkeypatch.setattr(check_run_steps, "_store_result", real_store)

    nxt = check_world.next().json

    ran = [e["data"]["outcome"] for e in check_world.log("preparation-step") if e["step"] == "save"]
    assert ran[-1] == "undone"
    assert message_of(nxt).startswith("Nothing was put back.")


def test_a_lore_write_failing_on_one_check_parks_the_run_and_the_step_run_again_finishes_the_undo(check_world, lore):
    to_the_failed_batch(check_world, lore)
    updates = {"n": 0}

    def third_update(argv, stdin):
        if argv[:2] == ["record", "update"]:
            updates["n"] += 1
            return updates["n"] == 3
        return False

    lore.inject(third_update, times=1)
    answer(check_world, "reply", "undo")
    parked = check_world.next().json

    assert parked["action"] == "park" and parked["reason"] == "script-failed" and parked["step"] == "save"
    kept = progress_of(check_world)
    assert len(kept["last_batch"]) == 4 and len(kept["put_back"]) == 4

    nxt = check_world.next().json

    assert asked(nxt) == ["AC1", "AC2", "AC3", "AC4"]
    assert [waiting_lines(lore, f"AC{n}") for n in range(1, 5)] == [1, 1, 1, 1]
    assert progress_of(check_world)["last_batch"] == []


def test_a_run_again_after_a_parked_undo_leaves_a_check_unput_back_when_its_criterion_closed_meanwhile(
    check_world, lore
):
    to_the_failed_batch(check_world, lore)
    updates = {"n": 0}

    def third_update(argv, stdin):
        if argv[:2] == ["record", "update"]:
            updates["n"] += 1
            return updates["n"] == 3
        return False

    lore.inject(third_update, times=1)
    answer(check_world, "reply", "undo")
    assert check_world.next().json["action"] == "park"
    unput = next(cid for cid, status in statuses(lore).items() if status == "failed")
    close_elsewhere(lore, unput)

    nxt = check_world.next().json

    assert f"{unput} was not put back: its criterion is closed now" in message_of(nxt)
    assert statuses(lore)[unput] == "failed" and waiting_lines(lore, unput) == 0


def test_a_state_file_that_cannot_be_written_during_an_undo_parks_the_run_and_a_run_again_finishes_it(
    check_world, lore
):
    to_the_failed_batch(check_world, lore)
    root = check_world.run_root()
    state_before = (root / check_run_state.STATE_FILE).read_bytes()
    fail_state_writes(check_world)

    answer(check_world, "reply", "undo")
    parked = check_world.next().json

    assert parked["action"] == "park" and parked["reason"] == "script-failed"
    assert len(progress_of(check_world)["last_batch"]) == 4
    check_world.stub.before_rename = None
    (root / check_run_state.STATE_FILE).rmdir()
    (root / check_run_state.STATE_FILE).write_bytes(state_before)

    nxt = check_world.next().json

    assert asked(nxt) == ["AC1", "AC2", "AC3", "AC4"]
    assert state_of(check_world).not_to_ask_again == frozenset()
    assert [waiting_lines(lore, f"AC{n}") for n in range(1, 5)] == [1, 1, 1, 1]


def test_a_check_answered_since_it_was_saved_is_left_saved_and_named_as_not_put_back_on_the_next_prompt(
    check_world, lore
):
    to_the_failed_batch(check_world, lore)
    edit_spec(lore, answered_elsewhere("AC2", "broke 2"))

    answer(check_world, "reply", "undo")
    nxt = check_world.next().json

    text = message_of(nxt)
    assert text.startswith(
        "Put back to waiting: AC1, AC3, AC4. AC2 was not put back: the check was answered again after it was saved."
    )
    assert statuses(lore)["AC2"] == "passed" and asked(nxt) == ["AC1", "AC3", "AC4", "AC5"]
    assert keys("AC2") <= state_of(check_world).not_to_ask_again


def test_a_check_re_answered_elsewhere_with_the_same_status_is_left_saved_and_named_as_not_put_back(
    check_world, lore
):
    to_the_failed_batch(check_world, lore)
    edit_spec(lore, lambda body: body.replace(
        f"  - {TODAY} failed: broke 2\n", f"  - {TODAY} failed: broke 2\n  - {TODAY} failed: seen again elsewhere\n", 1
    ))

    answer(check_world, "reply", "undo")
    nxt = check_world.next().json

    assert message_of(nxt).startswith(
        "Put back to waiting: AC1, AC3, AC4. AC2 was not put back: the check was answered again after it was saved."
    )
    assert statuses(lore)["AC2"] == "failed" and waiting_lines(lore, "AC2") == 0


def test_a_second_undo_at_the_next_prompt_reaches_nothing_and_is_refused_with_the_reason(check_world, lore):
    to_the_failed_batch(check_world, lore)
    answer(check_world, "reply", "undo")
    check_world.next()
    body = spec_body(lore)

    answer(check_world, "reply", "undo")
    again = check_world.next().json

    assert again["step"] == "ask-batch" and asked(again) == ["AC1", "AC2", "AC3", "AC4"]
    assert "There is nothing to undo" in message_of(again)
    assert spec_body(lore) == body


def test_an_undo_at_the_first_prompt_of_a_run_is_refused_as_an_unreadable_reply(check_world, lore):
    first = to_the_batch(check_world, lore)

    answer(check_world, "reply", "undo")
    again = check_world.next().json

    assert asked(again) == asked(first) and "Your reply was not read" in message_of(again)


def test_an_undo_after_the_put_back_checks_were_answered_again_reads_the_closed_state_afresh_and_is_refused(
    check_world, lore
):
    to_the_failed_batch(check_world, lore)
    answer(check_world, "reply", "undo")
    check_world.next()
    passed_all(check_world, 4)
    ask = check_world.next().json
    assert "Undo is not available" in message_of(ask)
    body = spec_body(lore)

    answer(check_world, "reply", "undo")
    again = check_world.next().json

    assert "Your undo was refused" in message_of(again) and "AC1 is closed now" in message_of(again)
    assert spec_body(lore) == body and statuses(lore)["AC1"] == "passed"


# -- the hold: the end message waits for an undo or a stop after the last batch -------------------------------


@pytest.mark.parametrize("kind", ["reply", "stop"])
def test_the_hold_after_a_last_batch_shows_its_saved_line_offers_undo_and_stop_and_typing_stop_ends_normally(
    kind, check_world, lore
):
    ask = to_the_hold(check_world, lore)

    text = message_of(ask)
    assert text.startswith("Saved: AC5 failed, AC6 failed.")
    assert "type undo" in text and "type stop" in text and "Undo is not available" not in text
    assert "Check 1 of" not in text

    answer(check_world, kind, "stop")
    end = check_world.next().json

    lines = end["report"].splitlines()
    assert end["action"] == "end"
    assert "Saved: AC5 failed, AC6 failed." in lines
    assert not any("The run was stopped" in line or "still waiting" in line for line in lines)
    assert "Saved 6 answers: 4 passed, 2 failed." in lines


def test_undo_typed_at_the_hold_puts_the_last_batch_back_asks_it_first_and_holds_again_once_it_is_answered(
    check_world, lore
):
    to_the_hold(check_world, lore)

    answer(check_world, "reply", "undo")
    nxt = check_world.next().json

    assert nxt["step"] == "ask-batch" and asked(nxt) == ["AC5", "AC6"]
    assert message_of(nxt).startswith("Put back to waiting: AC5, AC6.")
    assert statuses(lore)["AC5"] == statuses(lore)["AC6"] == "waiting"
    assert state_of(check_world).not_to_ask_again == keys("AC1", "AC2", "AC3", "AC4")

    form(check_world, q1=("failed", "still broke 5"), q2=("failed", "still broke 6"))
    again = check_world.next().json

    assert again["step"] == "ask-last" and message_of(again).startswith("Saved: AC5 failed, AC6 failed.")
    answer(check_world, "reply", "stop")
    end = check_world.next().json
    assert "Saved 6 answers: 4 passed, 2 failed." in end["report"].splitlines()


def test_undo_typed_at_the_hold_of_a_last_batch_that_closed_a_criterion_is_refused_writes_nothing_and_holds_again(
    check_world, lore
):
    ask = to_the_closing_hold(check_world, lore)
    text = message_of(ask)
    assert "Undo is not available for the last batch: AC5 is closed now" in text and "type undo" not in text
    assert "type stop" in text
    body, state = spec_body(lore), (check_world.run_root() / check_run_state.STATE_FILE).read_bytes()

    answer(check_world, "reply", "undo")
    again = check_world.next().json

    refused = message_of(again)
    assert again["step"] == "ask-last"
    sentence = next(line for line in refused.splitlines() if line.startswith("Your undo was refused"))
    assert "AC5 is closed now" in sentence and 'closed by the check "the banner shows 3"' in sentence
    assert "every answer stays saved" in sentence and "the take-back command is not an undo" in sentence
    assert spec_body(lore) == body
    assert (check_world.run_root() / check_run_state.STATE_FILE).read_bytes() == state
    assert len(progress_of(check_world)["last_batch"]) == 2

    answer(check_world, "reply", "stop")
    end = check_world.next().json
    assert end["action"] == "end" and "The run was stopped." not in end["report"].splitlines()


def test_the_hold_says_undo_is_not_available_when_lore_cannot_say_which_criteria_are_closed_and_still_takes_stop(
    check_world, lore
):
    to_the_second_batch(check_world, lore)
    form(check_world, q1=("failed", "broke 5"), q2=("failed", "broke 6"))
    lore.inject(["record", "criteria"], returncode=1, stderr="lore is busy")
    ask = check_world.next().json

    text = message_of(ask)
    assert ask["step"] == "ask-last"
    assert "Undo is not available for the last batch: lore could not say which criteria are closed." in text
    assert "type undo" not in text and "type stop" in text


def test_a_hold_notice_names_the_refusal_of_this_hold_and_a_batch_prompt_notice_does_not_carry_into_it(
    check_world, lore
):
    to_the_second_batch(check_world, lore)
    answer(check_world, "reply", "what is this")
    assert "Your reply was not read" in message_of(check_world.next().json)
    form(check_world, q1=("failed", "broke 5"), q2=("failed", "broke 6"))
    ask = check_world.next().json

    assert ask["step"] == "ask-last" and "Your reply was not read" not in message_of(ask)


@pytest.mark.parametrize("text", ["passed", "1 passed fine", "undo that", '{"q1": {"choice": "passed", "words": ""}}'])
def test_other_text_at_the_hold_is_refused_with_the_reply_shape_asked_again_and_saves_nothing(
    text, check_world, lore
):
    to_the_hold(check_world, lore)
    body, state = spec_body(lore), (check_world.run_root() / check_run_state.STATE_FILE).read_bytes()

    answer(check_world, "reply", text)
    again = check_world.next().json

    shown = message_of(again)
    assert again["step"] == "ask-last"
    assert "Your reply was not read" in shown and "type undo or stop" in shown
    assert shown.count("Saved: AC5 failed, AC6 failed.") == 1
    assert spec_body(lore) == body
    assert (check_world.run_root() / check_run_state.STATE_FILE).read_bytes() == state


def test_an_undo_failure_a_run_again_could_fix_at_the_hold_parks_the_run_and_the_step_run_again_finishes_it(
    check_world, lore
):
    to_the_hold(check_world, lore)
    lore.inject(lambda argv, stdin: argv[:2] == ["record", "update"], times=1)

    answer(check_world, "reply", "undo")
    parked = check_world.next().json

    assert parked["action"] == "park" and parked["reason"] == "script-failed" and parked["step"] == "undo"
    assert len(progress_of(check_world)["last_batch"]) == 2 and len(progress_of(check_world)["put_back"]) == 2

    nxt = check_world.next().json

    assert asked(nxt) == ["AC5", "AC6"]
    assert [waiting_lines(lore, f"AC{n}") for n in (5, 6)] == [1, 1]


@pytest.mark.parametrize("kind", ["skips", "refusals"])
def test_a_last_batch_that_saved_nothing_ends_the_run_with_no_hold(kind, check_world, lore):
    to_the_second_batch(check_world, lore)
    if kind == "skips":
        form(check_world, q1=("skip", ""), q2=("skip", ""))
    else:
        edit_spec(lore, remove_entry_of("AC6"))
        edit_spec(lore, remove_entry_of("AC5"))
        passed_all(check_world, 2)
    end = check_world.next().json

    assert end["action"] == "end"
    assert "ask-last" not in entered(check_world)


def test_a_spec_that_cannot_be_read_when_the_last_batch_is_done_ends_the_run_through_the_report(check_world, lore):
    to_the_second_batch(check_world, lore)

    def next_step_read(argv, stdin):
        script_argv = check_world.stub.argvs[-1][1]
        return argv[:2] == ["record", "show"] and script_argv[script_argv.index("--step") + 1] == "next"

    lore.inject(next_step_read)
    form(check_world, q1=("failed", "broke 5"), q2=("failed", "broke 6"))
    end = check_world.next().json

    assert end["action"] == "end" and "ask-last" not in entered(check_world)
    assert "The spec could not be read" in end["report"]


def test_a_state_file_that_cannot_be_read_at_the_hold_reply_ends_the_run_through_the_report(check_world, lore):
    to_the_hold(check_world, lore)
    garble_state(check_world)

    answer(check_world, "reply", "undo")
    end = check_world.next().json

    assert end["action"] == "end" and "state file could not be read" in end["report"]


def test_a_stop_at_a_batch_prompt_after_an_undo_at_the_hold_is_still_reported_as_stopped(check_world, lore):
    to_the_hold(check_world, lore)
    answer(check_world, "reply", "undo")
    check_world.next()

    answer(check_world, "stop", "stop")
    end = check_world.next().json

    assert "The run was stopped." in end["report"].splitlines()
