"""checklist_classify.py: writes one class to one waiting pending check.

Every test drives `main` with an in-process real lore (`LoreRunner`) over a real spec holding a
`## Waiting` section, and asserts on what the vault holds afterwards. The one subprocess seam is
`test_checklist_classify_seam.py`.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from _lore_runner import LoreRunner

_SCRIPTS = Path(__file__).resolve().parents[1] / "plugins" / "craft" / "scripts"
sys.path.insert(0, str(_SCRIPTS))

import check_class  # noqa: E402
import checklist_classify as cc  # noqa: E402
import checklist_gather  # noqa: E402
import gap_task  # noqa: E402
import waiting  # noqa: E402
import waiting_gate  # noqa: E402

TODAY = "2026-11-16"
SECRET = "sk_live_" + "a1b2c3d4e5f6"
SLICE = "build-it"
SENSE = "seeing the banner colour in direct sunlight"
OTHER_SENSE = "hearing the voice reply played on a phone speaker"
MEANS = "a way to run Stripe test-mode checkouts in CI"

BODY_HEAD = """# Classify spec

Prose.

## Acceptance Criteria

- **AC1.** The first thing works.
- **AC2.** The banner shows the count.
- **AC3.** The voice reply is audible.
- **AC4.** The export is named by date.
- **AC5.** The invoice carries the tax number.

## Slices

- **Parent** — claim (`task/build-it`, closed 2026-11-08, covers AC1, partially covers AC2)
"""


def pending(cid, cls=None, history=(("2026-11-08", "waiting", "set by slice"),)):
    lines = [f"- **{cid}.** pending check — task/{SLICE}", "  - check: the banner shows 3", "  - how: open the app",
             "  - changed behaviour: no"]
    if cls is not None:
        lines.append(f"  - class: {cls}")
    lines += [f"  - {d} {s}: {w}" for d, s, w in history]
    return "\n".join(lines) + "\n"


ASIDE = "- **AC5.** set aside\n  - waits on: legal sign-off\n  - 2026-11-03 waiting: parked\n"

DEFAULT_ENTRIES = (
    pending("AC2"),
    pending("AC3", cls=f"human-only — {OTHER_SENSE}"),
    pending("AC4", history=(("2026-11-08", "waiting", "set"), ("2026-11-10", "failed", "it broke"))),
    ASIDE,
)


def code_of(stderr):
    lines = [ln for ln in stderr.splitlines() if "reason-code:" in ln]
    return lines[-1].split("reason-code:", 1)[1].strip() if lines else None


class Result:
    def __init__(self, code, out, err):
        self.code, self.out, self.err = code, out, err

    @property
    def reason(self):
        return code_of(self.err)

    @property
    def saved(self):
        return self.out.splitlines()[0] if self.out else None

    @property
    def revision(self):
        lines = self.out.splitlines()
        return lines[1].removeprefix("revision: ") if len(lines) > 1 else None


class World:
    def __init__(self, tmp_path, body=None, vault="default"):
        self.tmp_path = tmp_path
        self.vault = vault
        self.lore = LoreRunner(tmp_path / "lore", vaults=("default", "trailhead"))
        body = body if body is not None else BODY_HEAD + "\n## Waiting\n\n" + "\n".join(DEFAULT_ENTRIES)
        made = self.lore(["record", "create", "--kind", "spec", "--title", "classify-spec", "--status", "ready",
                          "--vault", self.vault], body)
        assert made.returncode == 0, made.stderr
        self.spec = made.stdout.splitlines()[0]
        self.lore.calls.clear()
        self.words_path = tmp_path / "mktemp" / "tmp.words0001"
        self.means_path = tmp_path / "mktemp" / "tmp.means0001"

    def show(self):
        r = self.lore(["record", "show", "--json", "--vault", self.vault, self.spec])
        self.lore.calls.pop()
        assert r.returncode == 0, r.stderr
        return json.loads(r.stdout)

    @property
    def revision(self):
        return self.show()["revision"]

    @property
    def body(self):
        return self.show()["body"]

    def edit(self, transform):
        shown = self.show()
        r = self.lore(["record", "update", self.spec, "--vault", self.vault, "--base", shown["revision"]],
                      transform(shown["body"]))
        self.lore.calls.pop()
        assert r.returncode == 0, r.stderr

    def entry(self, cid, slice_=SLICE):
        return {e.key: e for e in waiting.parse_waiting(self.body)}[(cid, slice_)]

    def class_of(self, cid):
        return check_class.class_of(self.entry(cid), "")

    def writes(self):
        return [argv for argv, _ in self.lore.calls
                if argv[:2] == ["record", "update"] and argv[2:3] == [self.spec] and "--help" not in argv]

    def creates(self):
        return [argv for argv, _ in self.lore.calls if argv[:2] == ["record", "create"]]

    def make_gap(self, title, means=MEANS, vault="default", status="open"):
        done = self.lore(["record", "create", "--kind", "task", "--title", title, "--status", status, "--vault",
                          vault, "--label", "craft/gap=true"], f"**Means:** {means}\n")
        assert done.returncode == 0, done.stderr
        self.lore.calls.pop()
        return f"{vault}/{done.stdout.splitlines()[0]}"

    def live_gaps(self):
        found = gap_task.live_gap_tasks("default", self.lore)
        self.lore.calls.clear()
        return sorted(t.link for t in found)

    def run(self, capsys, *, criterion="AC2", slice_=SLICE, human=None, means=None, create_in="default",
            base=None, runner=None, shape=None):
        argv = ["--vault", self.vault, "--spec", self.spec, "--criterion", criterion, "--slice", f"task/{slice_}",
                "--base", base or self.revision]
        if human is not None:
            self.words_path.write_text(human, encoding="utf-8")
            argv += ["--human-only", "--words-file", str(self.words_path)]
        if means is not None:
            self.means_path.write_text(means, encoding="utf-8")
            argv += ["--means-file", str(self.means_path), "--create-in", create_in]
        if shape is not None:
            argv = shape(argv)
        self.lore.calls.clear()
        code = cc.main(argv, runner or self.lore)
        cap = capsys.readouterr()
        if code != 0:
            assert cap.out == ""
            assert code_of(cap.err) in cc.REASON_CODES
        return Result(code, cap.out, cap.err)


@pytest.fixture(autouse=True)
def mktemp_dir(monkeypatch, tmp_path):
    directory = tmp_path / "mktemp"
    directory.mkdir()
    monkeypatch.setenv("TMPDIR", str(directory))
    return directory


@pytest.fixture
def world(monkeypatch, tmp_path):
    monkeypatch.setenv(waiting_gate.TODAY_ENV, TODAY)
    return World(tmp_path)


# --- giving a check a class -----------------------------------------------------


def test_an_unclassified_check_given_a_sense_saves_a_human_only_line(world, capsys):
    res = world.run(capsys, human=f"  {SENSE}\n")

    assert (res.code, res.saved) == (0, "saved: AC2 human-only"), res.err
    assert res.revision == world.revision
    assert world.class_of("AC2") == check_class.CheckClass("human-only", SENSE)
    assert world.creates() == []


def test_the_class_line_is_the_only_line_added_and_sits_after_changed_behaviour_before_the_history(world, capsys):
    before = world.body

    world.run(capsys, human=SENSE)

    added = f"  - class: human-only — {SENSE}"
    assert [ln for ln in world.body.splitlines() if ln != added] == before.splitlines()
    block = world.body.split("- **AC2.** pending check")[1].split("- **AC3.**")[0].splitlines()
    assert block[3:6] == ["  - changed behaviour: no", added, "  - 2026-11-08 waiting: set by slice"]


@pytest.mark.parametrize("create_in", ["default", "trailhead"])
def test_a_means_with_no_live_gap_task_creates_one_and_the_stopgap_line_names_it(world, capsys, create_in):
    res = world.run(capsys, means=MEANS, create_in=create_in)

    (created,) = world.live_gaps()
    assert created.startswith(f"{create_in}/task/")
    assert (res.code, res.saved) == (0, f"saved: AC2 stopgap {created} created"), res.err
    assert world.class_of("AC2") == check_class.CheckClass("stopgap", created)
    shown = json.loads(world.lore(["record", "show", created.split("/", 1)[1], "--vault", create_in, "--json"]).stdout)
    assert shown["sidecar"]["labels"]["craft/gap"] == "true"
    assert f"**Means:** {MEANS}" in shown["body"].splitlines()
    assert f"**Criterion:** {world.spec}#AC2" in shown["body"].splitlines()


def test_a_live_gap_task_stating_the_same_means_is_reused_and_no_second_task_exists(world, capsys):
    existing = world.make_gap("Stripe in CI", means=MEANS.upper())

    res = world.run(capsys, means=MEANS)

    assert (res.code, res.saved) == (0, f"saved: AC2 stopgap {existing} reused"), res.err
    assert world.class_of("AC2") == check_class.CheckClass("stopgap", existing)
    assert world.live_gaps() == [existing]
    assert world.creates() == []


def test_two_live_gap_tasks_stating_the_same_means_reuse_the_oldest(world, capsys):
    newer_by_name_first = world.make_gap("Alpha gap")
    older = world.make_gap("Zeta gap")
    for link, stamp in ((newer_by_name_first, "2026-06-01T00:00:00Z"), (older, "2026-01-01T00:00:00Z")):
        name = link.split("/", 1)[1]
        shown = world.lore(["record", "show", name, "--vault", "default", "--json"]).stdout
        doc = json.loads(shown)
        doc["sidecar"]["created-at"] = stamp
        world.lore.inject(["record", "show", name], returncode=0, stdout=json.dumps(doc))

    res = world.run(capsys, means=MEANS)

    assert (res.code, res.saved) == (0, f"saved: AC2 stopgap {older} reused"), res.err
    assert world.class_of("AC2").detail == older


def test_a_human_only_check_given_a_means_becomes_a_stopgap(world, capsys):
    assert world.class_of("AC3").kind == "human-only"

    res = world.run(capsys, criterion="AC3", means=MEANS)

    assert (res.code, res.out.split()[:3]) == (0, ["saved:", "AC3", "stopgap"]), res.err
    assert world.class_of("AC3") == check_class.CheckClass("stopgap", res.out.split()[3])
    assert world.body.count("  - class:") == 1


def test_a_stopgap_check_given_a_sense_becomes_human_only(world, capsys):
    world.run(capsys, means=MEANS)

    res = world.run(capsys, human=SENSE)

    assert (res.code, res.saved) == (0, "saved: AC2 human-only"), res.err
    assert world.class_of("AC2") == check_class.CheckClass("human-only", SENSE)


# --- the base revision and mid-flight changes --------------------------------------


def test_a_stale_base_writes_nothing_and_creates_no_gap_task(world, capsys):
    old = world.revision
    world.edit(lambda b: b.rstrip("\n") + "\n\n" + pending("AC1"))
    current = world.revision

    res = world.run(capsys, means=MEANS, base=old)

    assert (res.code, res.reason) == (1, "stale")
    assert world.writes() == [] and world.creates() == []
    assert world.revision == current


def test_a_gap_task_left_by_a_refused_write_is_reused_by_the_next_run_and_adds_nothing_to_the_check_list(
    world, capsys
):
    shown = world.show()
    world.edit(lambda b: b.rstrip("\n") + "\n\n" + pending("AC1"))
    current = world.revision

    def listed():
        capsys.readouterr()
        assert checklist_gather.main(["--json"], world.lore) == 0
        return json.loads(capsys.readouterr().out)

    before = listed()
    world.lore.inject(["record", "show"], returncode=0, stdout=json.dumps(shown), times=1)

    first = world.run(capsys, means=MEANS, base=shown["revision"])

    assert (first.code, first.reason) == (1, "stale")
    assert world.revision == current
    (task,) = world.live_gaps()
    assert world.entry("AC2").class_word is None
    assert listed() == before

    second = world.run(capsys, means=MEANS)

    assert (second.code, second.saved) == (0, f"saved: AC2 stopgap {task} reused"), second.err
    assert world.live_gaps() == [task]


# --- refusals --------------------------------------------------------------------


@pytest.mark.parametrize(
    "kwargs, code, exit_code",
    [
        (dict(criterion="AC9", human=SENSE), "entry-not-found", 1),
        (dict(slice_="other-slice", human=SENSE), "entry-not-found", 1),
        (dict(criterion="AC5", human=SENSE), "class-not-pending-check", 1),
        (dict(criterion="AC4", human=SENSE), "entry-not-waiting", 1),
        (dict(human="  \n"), "words-required", 1),
        (dict(human="w" * 501), "words-too-long", 1),
        (dict(human=f"leaked {SECRET}"), "credential-shaped-words", 1),
        (dict(means="a **bold** means"), "means-refused", 1),
        (dict(means="- leading dash"), "means-refused", 1),
        (dict(means="a plain means " * 20), "means-refused", 1),
        (dict(means=f"use {SECRET}"), "credential-shaped-words", 1),
        (dict(human=SENSE, base="abc"), "unsafe-name", 2),
        (dict(human=SENSE, slice_="../x"), "unsafe-name", 2),
        (dict(human=SENSE, criterion="ACx"), "unsafe-name", 2),
    ],
    ids=["no-such-criterion", "no-such-slice", "set-aside", "answered", "empty-words", "long-words",
         "credential-words", "bold-means", "dash-means", "long-means", "credential-means", "malformed-base",
         "unsafe-slice", "unsafe-criterion"],
)
def test_each_refusal_has_its_own_code_and_leaves_the_spec_unchanged(world, capsys, kwargs, code, exit_code):
    before = world.show()

    res = world.run(capsys, **kwargs)

    assert (res.code, res.reason) == (exit_code, code), res.err
    assert world.show() == before
    assert world.writes() == []


def test_a_credential_shaped_means_is_refused_before_any_gap_task_is_looked_up_or_made(world, capsys):
    res = world.run(capsys, means=f"use {SECRET}")

    assert res.reason == "credential-shaped-words"
    assert [argv[0] for argv, _ in world.lore.calls if argv[0] in ("search", "vault")] == []
    assert world.creates() == []


def test_a_means_ensure_refuses_leaves_the_spec_unchanged_and_makes_no_task(world, capsys):
    res = world.run(capsys, means="a <tag> means")

    assert (res.code, res.reason) == (1, "means-refused")
    assert world.creates() == [] and world.writes() == []


@pytest.mark.parametrize(
    "shape",
    [
        lambda argv: [a for a in argv if a != "--human-only"],
        lambda argv: argv + ["--means-file", "x", "--create-in", "default"],
        lambda argv: [a for a in argv if a not in ("--human-only", "--words-file")][:-1],
    ],
    ids=["words-without-human-only", "both-kinds", "neither"],
)
def test_an_argument_mix_that_is_not_exactly_one_class_is_invalid_and_leaves_the_spec(world, capsys, shape):
    before = world.show()

    res = world.run(capsys, human=SENSE, shape=shape)

    assert (res.code, res.reason) == (2, "invalid-arguments")
    assert world.show() == before


def test_a_create_in_other_than_the_spec_vault_or_trailhead_is_invalid(world, capsys):
    res = world.run(capsys, means=MEANS, create_in="elsewhere")

    assert (res.code, res.reason) == (2, "invalid-arguments")
    assert world.creates() == []


def test_a_shared_layer_spec_is_refused_before_anything_is_composed(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(waiting_gate.TODAY_ENV, TODAY)
    team = World(tmp_path, vault="trailhead")
    before = team.revision
    config = team.lore.config_home / "lore" / "config.json"
    doc = json.loads(config.read_text(encoding="utf-8"))
    for v in doc["vaults"]:
        v["shared"] = v["name"] == "trailhead"
    config.write_text(json.dumps(doc), encoding="utf-8")

    res = team.run(capsys, human=SENSE, base=before)

    assert (res.code, res.reason) == (2, "shared-vault")
    assert team.writes() == []


@pytest.mark.parametrize("failing", [FileNotFoundError("lore"), subprocess.TimeoutExpired("lore", 1)],
                         ids=["missing", "hung"])
def test_a_lore_that_is_missing_or_hangs_leaves_the_spec_unreadable(world, capsys, failing):
    world.lore.inject(["record", "update", "--help"], raises=failing)

    res = world.run(capsys, human=SENSE)

    assert (res.code, res.reason) == (2, "spec-unreadable")


def test_a_lore_whose_update_lacks_base_is_too_old_before_any_read(world, capsys):
    world.lore.inject(["record", "update", "--help"], returncode=0, stdout="usage: lore record update [--title T]")

    res = world.run(capsys, human=SENSE)

    assert (res.code, res.reason) == (2, "lore-too-old")
    assert not any(argv[:2] == ["record", "show"] for argv, _ in world.lore.calls)


@pytest.mark.parametrize(
    "failing",
    [["search"], ["record", "create"]],
    ids=["lookup", "create"],
)
def test_a_gap_task_that_could_not_be_found_or_created_is_gap_could_not_check_and_nothing_is_written(
    world, capsys, failing
):
    world.lore.inject(failing, returncode=1, stderr="lore is unwell")

    res = world.run(capsys, means=MEANS)

    assert (res.code, res.reason) == (2, "gap-could-not-check")
    assert world.writes() == []
    assert world.entry("AC2").class_word is None


@pytest.mark.parametrize("kind", ["human", "means"])
def test_a_write_lore_refuses_is_write_failed_and_changes_nothing_in_the_spec(world, capsys, kind):
    before = world.show()
    world.lore.inject(lambda argv, _s: argv[:2] == ["record", "update"] and argv[2:3] == [world.spec]
                      and "--help" not in argv, returncode=1, stderr="LORE-INTERNAL-DETAIL /secret/path")

    res = world.run(capsys, **({"human": SENSE} if kind == "human" else {"means": MEANS}))

    assert (res.code, res.reason) == (2, "write-failed")
    assert "LORE-INTERNAL-DETAIL" not in res.err
    assert world.show() == before


def test_a_refusal_from_the_waiting_gate_is_printed_with_the_gates_own_code_and_exit(world, capsys, monkeypatch):
    def refuse(prior, proposed):
        raise cc.Refusal("the gate says no", "control-characters", 1)

    monkeypatch.setattr(cc.waiting_gate, "certify_class", refuse)
    before = world.show()

    res = world.run(capsys, human=SENSE)

    assert (res.code, res.reason) == (1, "control-characters")
    assert world.show() == before and world.writes() == []


# --- a write that landed -----------------------------------------------------------


def test_a_write_lore_committed_and_then_reported_failing_is_saved(world, capsys):
    world.lore.inject(lambda argv, _s: argv[:2] == ["record", "update"] and argv[2:3] == [world.spec]
                      and "--help" not in argv, run_first=True, returncode=1, stderr="timed out after commit")

    res = world.run(capsys, human=SENSE)

    assert (res.code, res.saved) == (0, "saved: AC2 human-only"), res.err
    assert res.revision == world.revision
    assert world.class_of("AC2").detail == SENSE


def test_the_same_class_given_again_after_a_lost_write_prints_saved_without_writing(world, capsys):
    first = world.run(capsys, means=MEANS)
    task = first.out.split()[3]

    again = world.run(capsys, means=MEANS)

    assert (again.code, again.saved) == (0, f"saved: AC2 stopgap {task} reused"), again.err
    assert again.revision == world.revision
    assert world.writes() == []


def test_the_same_sense_given_again_prints_saved_and_a_different_one_replaces_it(world, capsys):
    world.run(capsys, human=SENSE)

    same = world.run(capsys, human=SENSE)
    other = world.run(capsys, human="seeing the banner in sunlight")

    assert (same.code, same.saved, world.writes() != []) == (0, "saved: AC2 human-only", True)
    assert (other.code, other.saved) == (0, "saved: AC2 human-only")
    assert world.class_of("AC2").detail == "seeing the banner in sunlight"


# --- what reaches lore and the files ---------------------------------------------------


def test_the_means_and_the_words_never_reach_an_argv(world, capsys):
    words = world.run(capsys, human="a very particular sense")
    assert words.code == 0, words.err
    assert not any("particular" in part for call, _ in world.lore.calls for part in call)
    assert any("a very particular sense" in (s or "") for _, s in world.lore.calls)

    means = world.run(capsys, criterion="AC3", means="a very particular means")
    assert means.code == 0, means.err
    carrying = [call for call, _ in world.lore.calls if any("particular" in part for part in call)]
    assert [call[:2] for call in carrying] == [["record", "create"]]
    assert any("a very particular means" in (s or "") for _, s in world.lore.calls)


@pytest.mark.parametrize("scenario", ["human", "means", "refused"])
def test_the_words_and_means_files_are_removed_on_every_outcome(world, capsys, scenario):
    if scenario == "human":
        world.run(capsys, human=SENSE)
    elif scenario == "means":
        world.run(capsys, means=MEANS)
    else:
        world.run(capsys, criterion="AC9", human=SENSE, means=None)

    assert not world.words_path.exists() and not world.means_path.exists()


def test_a_file_outside_the_mktemp_directory_is_refused_and_left_alone(world, capsys, tmp_path):
    outside = tmp_path / "tmp.outside01"
    outside.write_text(SENSE, encoding="utf-8")
    before = world.show()

    res = world.run(capsys, human=SENSE, shape=lambda argv: argv[:-1] + [str(outside)])

    assert (res.code, res.reason) == (2, "invalid-arguments")
    assert outside.read_text(encoding="utf-8") == SENSE
    assert world.show() == before
