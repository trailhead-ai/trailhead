"""gauntlet_accept.py and the accept step of the gauntlet: what accepting the fine stop writes, in order, and how a run
that stops partway is resumed.

The unit-level tests walk the real step file to the fine stop (the helpers of test_gauntlet_fine.py), leave the run open
and call `gauntlet_accept.accept` over its run directory with the in-process lore runner; the run-level tests answer the
fine stop and let the engine run the router and accept steps. Everything lands in a real spec through real lore, and
what was written is judged by reading the spec back (and by the real ready gate through the flip), never by a restated
line.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from _lore_runner import LoreRunner
from test_gauntlet_fine import ASIDE, BODY, HUMAN, STOPGAP, edit, message_of, seeded, to_stop
from test_gauntlet_steps import (  # noqa: F401  (gauntlet_world and lore are fixtures)
    REVIEWERS,
    SPEC,
    STEP_FILE,
    GauntletScripts,
    answer_ask,
    drafted,
    gauntlet_world,
    lore,
)
from test_run_dir import env_for, make_repo
from test_run_engine import World
from test_spec_parts import seed_spec

SCRIPTS = Path(__file__).parent.parent / "plugins" / "craft" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import criterion_gate  # noqa: E402
import gap_task  # noqa: E402
import gauntlet_accept  # noqa: E402
import gauntlet_classes as gc  # noqa: E402
import gauntlet_fine  # noqa: E402
import gauntlet_ledger  # noqa: E402
import ready_flip  # noqa: E402
from slice_steps import StepFailed  # noqa: E402

VAULT = "default"
TOKEN = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
EDIT = edit("Keep the report short.", "Keep the report brief.")
ASIDE_AC2 = {"criterion": "AC2", "class": "set-aside", "waits_on": "the new banner design"}
ASIDE_AC4 = {"criterion": "AC4", "class": "set-aside", "waits_on": "the spinner redesign"}
ASIDES = [ASIDE_AC2, ASIDE_AC4, ASIDE]
FULL = [HUMAN, STOPGAP, ASIDE]
SETTLED_HEADING = "Decide how the leaked value is handled"
LEGACY = (
    "\n## Gauntlet\n\n- Adversarial spec review (gauntlet, 2026-01-01): 8 passes — maturity: production "
    "(basis: stamp);\n"
    "  facts 3/3 confirmed. Criticals dispositioned: C1 `resolved` (from proposal). "
    "Important 2, Minor 1, detail below.\n"
)


# -- helpers -----------------------------------------------------------------------------------------------------------


def at_stop(world, lore, draft, body=BODY):
    """Walk to the fine stop over `body` and leave the run open: its run directory."""
    seeded(lore, body)
    to_stop(world, draft=draft)
    return world.last_run_dir


def accept(root, lore, words="", **options):
    return gauntlet_accept.accept(root, spec=SPEC, vault=VAULT, words=words, runner=lore, **options)


def spec_doc(lore, name=SPEC) -> dict:
    return json.loads(lore(["record", "show", "--json", f"spec/{name}"]).stdout)


def spec_body(lore) -> str:
    return spec_doc(lore)["body"]


def status_of(lore, name=SPEC) -> str:
    return spec_doc(lore, name)["sidecar"]["status"]


def labels_of(lore, name=SPEC) -> dict:
    return spec_doc(lore, name)["sidecar"].get("labels", {})


def calls(lore, *prefix) -> list[list[str]]:
    return [argv for argv, _ in lore.calls if argv[: len(prefix)] == list(prefix)]


def spec_updates(lore) -> list[list[str]]:
    return [a for a in calls(lore, "record", "update", f"spec/{SPEC}") if "--base" in a]


def section(body: str, heading: str) -> str:
    start = body.index(heading)
    end = body.find("\n## ", start + 1)
    return body[start:] if end == -1 else body[start:end]


def settle_as(root, kind, reason=None):
    """Replace design change 1's settlement with `kind` (and the operator's `reason`, when given)."""
    entry = {"settlement": kind, **({"reason": reason} if reason is not None else {})}
    (root / "settlements.json").write_text(json.dumps({"settlements": {"1": entry}}), encoding="utf-8")


def lines_of(section_text: str, label: str) -> list[str]:
    return [ln for ln in section_text.splitlines() if ln.startswith(f"- {label}")]


def make_spec_with_label(lore, label, body=BODY):
    done = lore(["record", "create", "--kind", "spec", "--title", SPEC, "--status", "draft", "--label",
                 f"craft/supersedes={label}"], body)
    assert done.returncode == 0, done.stderr


def make_old_spec(lore, name="old-spec"):
    assert seed_spec(lore, name, "# Old spec\n\n## Acceptance Criteria\n\n"
                     "- **AC1.** Old. *Verified by: automated assertion.*\n",
                     status="ready") == f"spec/{name}"


# -- (1) the design-level summary --------------------------------------------------------------------------------------


@pytest.mark.parametrize(("stage_section", "stage_line"), [
    ("", "Stage: not stated."),
    ("\n## Stage\n\n- Current: Use — people rely on it\n- Since: 2026-11-01\n", "Stage: use since 2026-11-01."),
])
def test_the_summary_holds_the_settled_changes_the_fine_pass_the_approvals_and_the_reviewers_and_stage(
    gauntlet_world, lore, tmp_path, stage_section, stage_line
):
    draft = drafted([EDIT], FULL, gist="One plainer phrasing in the constraints.")
    root = at_stop(gauntlet_world, lore, draft, body=BODY + stage_section)

    outcome, fields = accept(root, lore, "approve AC2")

    assert outcome == "accepted", fields
    gauntlet = section(spec_body(lore), "## Gauntlet")
    assert f"- Design changes settled: {SETTLED_HEADING}." in gauntlet
    assert "- Fine pass: 1 wording edit. One plainer phrasing in the constraints." in gauntlet
    assert "- Approvals given: AC2." in gauntlet
    [review] = lines_of(gauntlet, "Spec review (gauntlet,")
    assert f"reviewers that reported: {', '.join(REVIEWERS)}; did not report: none." in review
    assert review.endswith(stage_line)
    assert lines_of(gauntlet, "Accepted as a risk") == [] and lines_of(gauntlet, "Disputed") == []
    stamp = tmp_path / "stamp.txt"
    stamp.write_text("\n".join(ln for ln in gauntlet.splitlines()[2:] if ln.strip()), encoding="utf-8")
    assert ready_flip._read_stamp(str(stamp)), "the flip's own stamp checks read the summary back"
    assert status_of(lore) == "ready"


# -- (2) a risk accepted or a change disputed --------------------------------------------------------------------------


@pytest.mark.parametrize("kind, label", [("accept-risk", "Accepted as a risk"), ("dispute", "Disputed")])
@pytest.mark.parametrize(
    "reason, quoted",
    [("the log is internal only", "the log is internal only"), ("first\nsecond", "first second"),
     (f"the key {TOKEN} is rotated", "the key [redacted] is rotated")],
    ids=["plain", "two-lines", "credential"],
)
def test_a_risk_accepted_or_a_change_disputed_gets_one_line_quoting_the_operators_own_reason(
    gauntlet_world, lore, kind, label, reason, quoted
):
    root = at_stop(gauntlet_world, lore, drafted(classes=ASIDES))
    settle_as(root, kind, reason)

    outcome, fields = accept(root, lore)

    assert outcome == "accepted", fields
    gauntlet = section(spec_body(lore), "## Gauntlet")
    assert lines_of(gauntlet, label) == [f'- {label}: {SETTLED_HEADING} — the operator said: "{quoted}"']
    assert TOKEN not in spec_body(lore)


@pytest.mark.parametrize("kind, label", [("accept-risk", "Accepted as a risk"), ("dispute", "Disputed")])
def test_a_reason_the_operator_did_not_give_is_never_written(gauntlet_world, lore, kind, label):
    root = at_stop(gauntlet_world, lore, drafted(classes=ASIDES))
    settle_as(root, kind)

    outcome, fields = accept(root, lore)

    assert outcome == "accepted", fields
    gauntlet = section(spec_body(lore), "## Gauntlet")
    assert lines_of(gauntlet, label) == [f"- {label}: {SETTLED_HEADING}"]
    assert "the operator said" not in gauntlet


# -- (3) a finding-level Gauntlet section stays as it was --------------------------------------------------------------


def test_a_finding_level_gauntlet_section_is_kept_byte_for_byte_and_the_summary_follows_in_the_same_section(
    gauntlet_world, lore
):
    root = at_stop(gauntlet_world, lore, drafted(classes=ASIDES), body=BODY + LEGACY)

    outcome, fields = accept(root, lore)

    assert outcome == "accepted", fields
    body = spec_body(lore)
    assert body.count("## Gauntlet") == 1
    assert LEGACY.rstrip("\n") + "\n- Spec review (gauntlet, " in body
    assert "- Design changes settled: " in section(body, "## Gauntlet")


# -- (4) a stale or refused write leaves no stamp and no status change -------------------------------------------------


@pytest.mark.parametrize("why, expected", [("stale", "stale"), ("refused", "refused")])
def test_a_stale_or_refused_acceptance_leaves_no_stamp_and_the_spec_a_draft(gauntlet_world, lore, why, expected):
    root = at_stop(gauntlet_world, lore, drafted([EDIT], ASIDES if why == "stale" else [ASIDE]))
    if why == "stale":
        changed = spec_body(lore).replace("Keep the report short.", "Keep it short.")
        assert lore(["record", "update", f"spec/{SPEC}"], changed).returncode == 0
    before_body, before_updates = spec_body(lore), len(spec_updates(lore))

    outcome, fields = accept(root, lore)

    assert outcome == expected
    assert status_of(lore) == "draft"
    assert "Spec review (gauntlet" not in spec_body(lore)
    assert len(spec_updates(lore)) == before_updates
    assert spec_body(lore) == before_body


# -- (5) the predecessor a spec supersedes -----------------------------------------------------------------------------


def test_a_valid_supersedes_label_retires_the_predecessor_after_the_flip_and_is_then_cleared(gauntlet_world, lore):
    make_old_spec(lore)
    make_spec_with_label(lore, "spec/old-spec")
    root = at_stop_labeled(gauntlet_world, lore)

    outcome, fields = accept(root, lore)

    assert outcome == "accepted", fields
    assert status_of(lore, "old-spec") == "superseded"
    assert status_of(lore) == "ready" and "craft/supersedes" not in labels_of(lore)
    order = [("supersede" if a[:2] == ["record", "supersede"] else "unset")
             for a in lore_writes_after_flip(lore)]
    assert order == ["supersede", "unset"]

    seen = len(lore.calls)
    again, fields = accept(root, lore)
    assert again == "accepted"
    assert not any("was not retired" in line for line in fields["report"]), fields["report"]
    assert [a for a, _ in lore.calls[seen:] if a[:2] == ["record", "supersede"] or "--unset-label" in a] == []


def at_stop_labeled(world, lore):
    to_stop(world, draft=drafted(classes=ASIDES))
    return world.last_run_dir


def lore_writes_after_flip(lore):
    argvs = [a for a, _ in lore.calls]
    flip = max(i for i, a in enumerate(argvs) if a[:3] == ["record", "update", f"spec/{SPEC}"] and "--status" in a)
    return [a for a in argvs[flip + 1:] if a[:2] == ["record", "supersede"] or "--unset-label" in a]


@pytest.mark.parametrize("label", ["adr/some-decision", "task/other-thing", "spec/has space", "spec/a/b"])
def test_a_supersedes_label_that_is_not_a_spec_id_is_refused_and_never_substituted_into_a_command(
    gauntlet_world, lore, label
):
    make_spec_with_label(lore, label)
    root = at_stop_labeled(gauntlet_world, lore)
    before = len(lore.calls)

    outcome, fields = accept(root, lore)

    assert outcome == "refused" and fields["reason-code"] == ["supersedes-label-invalid"]
    assert status_of(lore) == "draft" and labels_of(lore)["craft/supersedes"] == label
    assert calls(lore, "record", "supersede") == []
    assert not any(label in " ".join(argv) for argv, _ in lore.calls[before:])


def test_a_refused_retire_leaves_the_label_and_reports_the_command_to_run_again(gauntlet_world, lore):
    make_old_spec(lore)
    make_spec_with_label(lore, "spec/old-spec")
    root = at_stop_labeled(gauntlet_world, lore)
    lore.inject(["record", "supersede"], returncode=1, stderr="graph-guard: refused")

    outcome, fields = accept(root, lore)

    assert outcome == "accepted"
    assert status_of(lore) == "ready" and labels_of(lore)["craft/supersedes"] == "spec/old-spec"
    assert status_of(lore, "old-spec") == "ready"
    report = "\n".join(fields["report"])
    assert f"lore record supersede spec/old-spec --by spec/{SPEC}" in report
    assert f"lore record update spec/{SPEC} --unset-label craft/supersedes" in report
    assert "lore search 'kind:spec status:ready has:label.craft.supersedes'" in report


# -- (6) a ready-gate refusal returns to the fine stop and writes nothing ----------------------------------------------


def test_a_ready_gate_refusal_relays_the_gates_lines_with_what_would_clear_each_and_writes_nothing(
    gauntlet_world, lore
):
    root = at_stop(gauntlet_world, lore, drafted([EDIT], [ASIDE]))
    before, updates = spec_doc(lore)["revision"], len(calls(lore, "record", "update"))

    outcome, fields = accept(root, lore)

    assert outcome == "refused" and fields["reason-code"] == ["ready-gate-refused"]
    said = "\n".join(fields["lines"])
    assert "AC2: [ready-no-class]" in said and "AC4: [ready-no-class]" in said
    assert "reply in your own words" in said
    assert spec_doc(lore)["revision"] == before and len(calls(lore, "record", "update")) == updates
    assert status_of(lore) == "draft"


# -- (7) classes through the run ---------------------------------------------------------------------------------------


def answer(world, action, kind, words):
    answer_ask(world, action, kind, words)
    return world.next().json


def test_the_exact_approval_line_in_a_reply_ends_the_run_ready_with_the_approval_written(gauntlet_world, lore):
    seeded(lore)
    action, _ = to_stop(gauntlet_world, draft=drafted(classes=[HUMAN, ASIDE_AC4, ASIDE]))

    nxt = answer(gauntlet_world, action, "reply", "approve AC2")

    assert (nxt["action"], nxt["step"]) == ("end", "end")
    body = spec_body(lore)
    assert status_of(lore) == "ready"
    fingerprint = criterion_gate.fingerprint(next(t for i, t in criterion_texts(body) if i == "AC2"))
    assert f"- **AC2** — approved — {fingerprint}" in body


def criterion_texts(body):
    import covers_gate

    return covers_gate.parse_criteria_with_text(body)


@pytest.mark.parametrize(
    "words, next_step",
    [("this all looks fine to me", "fine"), ("approve AC5", "fine-stop"), ("do not approve AC2", "fine")],
    ids=["plain-words", "another-number", "refusing-words"],
)
def test_a_reply_without_the_exact_line_for_the_criterion_approves_nothing_and_the_run_stays_at_the_fine_pass(
    gauntlet_world, lore, words, next_step
):
    seeded(lore)
    action, _ = to_stop(gauntlet_world, draft=drafted(classes=[HUMAN, ASIDE_AC4, ASIDE]))

    nxt = answer(gauntlet_world, action, "reply", words)

    assert nxt["step"] == next_step
    assert status_of(lore) == "draft" and "approved —" not in spec_body(lore)
    if next_step == "fine-stop":
        text = message_of(nxt)
        assert "AC2" in text and "approve AC2" in text


def test_a_human_only_check_the_reply_does_not_approve_by_its_exact_line_is_named_as_not_approved(gauntlet_world, lore):
    root = at_stop(gauntlet_world, lore, drafted(classes=[HUMAN, ASIDE_AC4, ASIDE]))

    outcome, fields = accept(root, lore, words="approve AC5")

    assert outcome == "refused"
    assert any(line.startswith("AC2: not approved") and 'exactly "approve AC2"' in line for line in fields["lines"])


def test_an_exact_line_after_the_criterion_was_reworded_is_stale_and_approves_nothing(gauntlet_world, lore):
    seeded(lore)
    action, _ = to_stop(gauntlet_world, draft=drafted(classes=[HUMAN, ASIDE_AC4, ASIDE]))
    reworded = spec_body(lore).replace("The banner is easy to read at a glance.", "The banner reads at a glance.")
    assert lore(["record", "update", f"spec/{SPEC}"], reworded).returncode == 0

    nxt = answer(gauntlet_world, action, "reply", "approve AC2")

    assert nxt["step"] == "fine-stop"
    assert "changed since" in message_of(nxt)
    assert status_of(lore) == "draft" and "approved —" not in spec_body(lore)
    assert "*Human-only:" not in spec_body(lore)


def test_an_approve_answer_whose_words_mix_an_approval_line_with_other_words_approves_nothing(gauntlet_world, lore):
    seeded(lore)
    action, _ = to_stop(gauntlet_world, draft=drafted(classes=[HUMAN, ASIDE_AC4, ASIDE]))

    nxt = answer(gauntlet_world, action, "approve", "approve AC2\nand make the banner brighter")

    assert nxt["step"] == "fine-stop"
    assert status_of(lore) == "draft" and "approved \u2014" not in spec_body(lore)


def test_a_spec_whose_manual_check_has_no_class_and_no_proposal_returns_to_the_fine_stop_naming_it(
    gauntlet_world, lore
):
    seeded(lore)
    action, _ = to_stop(gauntlet_world, draft=drafted(classes=[ASIDE]))

    nxt = answer(gauntlet_world, action, "approve", "accept the fine pass")

    assert nxt["step"] == "fine-stop"
    text = message_of(nxt)
    assert "AC2" in text and "AC4" in text and "Nothing was written to the spec" in text
    assert status_of(lore) == "draft"


def test_a_stopgap_with_a_new_means_creates_one_gap_task_and_its_qualifier_carries_the_link(gauntlet_world, lore):
    root = at_stop(gauntlet_world, lore, drafted(classes=[STOPGAP, ASIDE_AC2, ASIDE]))

    outcome, fields = accept(root, lore)

    assert outcome == "accepted", fields
    [task] = gap_task.live_gap_tasks(VAULT, lore)
    assert task.means == STOPGAP["means"]
    assert f"*Stopgap: {task.link}.*" in spec_body(lore)
    assert len(calls(lore, "record", "create", "--kind", "task")) == 1


def test_a_stopgap_whose_means_a_live_gap_task_holds_reuses_it_and_creates_none(gauntlet_world, lore):
    seeded(lore)
    made = lore(["record", "create", "--kind", "task", "--title", "Spinner camera", "--status", "open", "--vault",
                 VAULT, "--label", "craft/gap=true"], "**Means:** a camera that watches the spinner\n")
    assert made.returncode == 0, made.stderr
    to_stop(gauntlet_world, draft=drafted(classes=[STOPGAP, ASIDE_AC2, ASIDE]))
    created = len(calls(lore, "record", "create", "--kind", "task"))

    outcome, fields = accept(gauntlet_world.last_run_dir, lore)

    assert outcome == "accepted", fields
    assert len(calls(lore, "record", "create", "--kind", "task")) == created
    assert "*Stopgap: default/task/spinner-camera.*" in spec_body(lore)


def test_a_set_aside_appears_under_waiting_with_what_it_waits_on(gauntlet_world, lore):
    root = at_stop(gauntlet_world, lore, drafted(classes=ASIDES))

    outcome, fields = accept(root, lore)

    assert outcome == "accepted", fields
    waiting = section(spec_body(lore), "## Waiting")
    for criterion, waits in (("AC2", "the new banner design"), ("AC4", "the spinner redesign"),
                             ("AC5", "the new log viewer")):
        assert f"- **{criterion}.** set aside" in waiting and f"waits on: {waits}" in waiting


# -- (8) a run that stops partway is resumed by running the step again -------------------------------------------------


def build_world(root: Path, capsys):
    root.mkdir()
    lore = LoreRunner(root / "lore")
    vault = root / "vault"
    vault.mkdir()
    env = env_for(root)
    world = World(root, capsys, vault, make_repo(root / "repo"), env, GauntletScripts(lore, env), lore)
    world.use(json.loads(STEP_FILE.read_text()))
    return world, lore


def scenario(world, lore):
    """A labelled draft that needs every kind of write: a gap task, an edit, a set-aside, an approval, the flip and a
    retire. Returns the fine stop's run directory."""
    make_old_spec(lore)
    make_spec_with_label(lore, "spec/old-spec")
    to_stop(world, draft=drafted([EDIT], FULL))
    return world.last_run_dir


def final_state(lore) -> dict:
    return {"body": spec_body(lore), "status": status_of(lore), "labels": labels_of(lore),
            "old": status_of(lore, "old-spec"), "gap": [t.link for t in gap_task.live_gap_tasks(VAULT, lore)]}


def writes(lore) -> dict:
    return {"gap": len(calls(lore, "record", "create", "--kind", "task")),
            "spec": len(spec_updates(lore)),
            "other": len(calls(lore, "record", "update")) - len(spec_updates(lore)),
            "retire": len(calls(lore, "record", "supersede"))}


@pytest.fixture
def reference(tmp_path, capsys):
    world, lore = build_world(tmp_path / "ref", capsys)
    root = scenario(world, lore)
    before = writes(lore)
    outcome, fields = accept(root, lore, "approve AC2")
    assert outcome == "accepted", fields
    after = writes(lore)
    return final_state(lore), {k: after[k] - before[k] for k in after}


WRITE_NAMES = ["gap-tasks", "fine-edits", "set-aside", "approvals", "ready-flip", "retire"]


@pytest.mark.parametrize("point", range(1, 7), ids=WRITE_NAMES)
def test_a_crash_between_a_write_and_its_record_is_resumed_without_repeating_any_write(
    tmp_path, capsys, monkeypatch, reference, point
):
    ref_state, ref_writes = reference
    world, lore = build_world(tmp_path / "crash", capsys)
    root = scenario(world, lore)
    before = writes(lore)
    real, seen = gauntlet_ledger.Ledger.landed, []

    def landed(self, write, revision, body):
        seen.append(write)
        if len(seen) == point:
            raise RuntimeError("the process died after the write and before its record")
        real(self, write, revision, body)

    monkeypatch.setattr(gauntlet_ledger.Ledger, "landed", landed)
    with pytest.raises(RuntimeError):
        accept(root, lore, "approve AC2")
    monkeypatch.undo()

    outcome, fields = accept(root, lore, "approve AC2")

    assert outcome == "accepted", fields
    assert final_state(lore) == ref_state
    assert {k: v - before[k] for k, v in writes(lore).items()} == ref_writes
    after_done = writes(lore)
    assert accept(root, lore, "approve AC2")[0] == "accepted"
    assert writes(lore) == after_done, "a run again after completion writes nothing"


def test_a_criterion_reworded_after_the_fine_edits_landed_is_not_approved_when_the_step_is_run_again(
    tmp_path, capsys, monkeypatch
):
    world, lore = build_world(tmp_path / "reworded", capsys)
    root = scenario(world, lore)
    real, seen = gauntlet_ledger.Ledger.landed, []

    def landed(self, write, revision, body):
        seen.append(write)
        real(self, write, revision, body)
        if write.startswith("fine-edits"):
            raise RuntimeError("the process died after the fine edits and before the next write")

    monkeypatch.setattr(gauntlet_ledger.Ledger, "landed", landed)
    with pytest.raises(RuntimeError):
        accept(root, lore, "approve AC2")
    monkeypatch.undo()
    reworded = spec_body(lore).replace("The banner is easy to read at a glance.", "The banner reads at a glance.")
    assert reworded != spec_body(lore)
    assert lore(["record", "update", f"spec/{SPEC}"], reworded).returncode == 0

    outcome, fields = accept(root, lore, "approve AC2")

    assert (outcome, fields["reason-code"]) == ("stale", ["spec-changed-since-shown"]), fields
    assert "approved \u2014" not in spec_body(lore)
    assert status_of(lore) == "draft"


def nth_spec_update(n):
    seen = [0]

    def match(argv, stdin):
        if argv[:3] == ["record", "update", f"spec/{SPEC}"] and "--base" in argv:
            seen[0] += 1
            return seen[0] == n
        return False

    return match


FAIL_ONCE = {
    "gap-tasks": lambda argv, stdin: argv[:4] == ["record", "create", "--kind", "task"],
    "fine-edits": nth_spec_update(1),
    "set-aside": nth_spec_update(2),
    "approvals": nth_spec_update(3),
    "ready-flip": nth_spec_update(4),
}


@pytest.mark.parametrize("name", list(FAIL_ONCE))
def test_a_lore_write_that_fails_once_is_made_again_by_running_the_step_again_and_no_other_write_repeats(
    tmp_path, capsys, reference, name
):
    ref_state, ref_writes = reference
    world, lore = build_world(tmp_path / "failed", capsys)
    root = scenario(world, lore)
    before = writes(lore)
    lore.inject(FAIL_ONCE[name], returncode=1, stderr="lore: the vault is busy", times=1)

    with pytest.raises(StepFailed):
        accept(root, lore, "approve AC2")
    outcome, fields = accept(root, lore, "approve AC2")

    assert outcome == "accepted", fields
    assert final_state(lore) == ref_state
    spent = {k: v - before[k] for k, v in writes(lore).items()}
    assert spent == {k: ref_writes[k] + (1 if k == ("gap" if name == "gap-tasks" else "spec") else 0)
                     for k in ref_writes}


# -- (9) a new fine set after a refused write is accepted on its own content -----------------------------------------


def replace_fine_set(root, **parts):
    path = root / gauntlet_accept.SET_FILE
    stored = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**stored, **parts}), encoding="utf-8")


def test_a_new_edit_set_drafted_after_a_refused_aside_write_is_written_on_the_next_accept(gauntlet_world, lore):
    root = at_stop(gauntlet_world, lore, drafted([EDIT], ASIDES))
    replace_fine_set(root, classes=[*ASIDES[:2], {**ASIDE, "waits_on": "- the new log viewer"}])
    outcome, fields = accept(root, lore)
    assert outcome == "refused", fields
    assert "Keep the report brief." in spec_body(lore) and status_of(lore) == "draft"
    second = {"before": "The tool runs on one machine.", "after": "The tool runs on a single machine."}
    replace_fine_set(root, edits=[{**second, "findings": ["builder:F1"], "touches": "wording"}], classes=ASIDES)

    outcome, fields = accept(root, lore)

    assert outcome == "accepted", fields
    assert second["after"] in spec_body(lore)


AC5_LINE = "- **AC5.** The log is pleasant to scan. *Verified by: manual check.*"
AC6_LINE = "- **AC6.** The footer is tidy. *Verified by: manual check.*"
ADD_AC6 = {"before": AC5_LINE, "after": f"{AC5_LINE}\n{AC6_LINE}", "findings": ["builder:F1"], "touches": "wording"}


def second_round(root, lore, **classes):
    """A redrafted fine set that adds a sixth criterion, after an accept that stopped on the flip."""
    replace_fine_set(root, edits=[ADD_AC6], **classes)


def test_a_set_aside_added_by_a_redrafted_set_is_written_after_an_earlier_set_aside_landed(gauntlet_world, lore):
    root = at_stop(gauntlet_world, lore, drafted([EDIT], ASIDES))
    lore.inject(nth_spec_update(3), returncode=1, stderr="lore: the vault is busy", times=1)
    with pytest.raises(StepFailed):
        accept(root, lore)
    assert "AC5" in section(spec_body(lore), "## Waiting") and status_of(lore) == "draft"
    second_round(root, lore, classes=[{"criterion": "AC6", "class": "set-aside", "waits_on": "the footer"}])

    outcome, fields = accept(root, lore)

    assert outcome == "accepted", fields
    assert "AC6" in section(spec_body(lore), "## Waiting")


def test_an_approval_added_by_a_redrafted_set_is_written_after_an_earlier_approval_landed(gauntlet_world, lore):
    root = at_stop(gauntlet_world, lore, drafted([EDIT], [HUMAN, ASIDE_AC4, ASIDE]))
    lore.inject(nth_spec_update(4), returncode=1, stderr="lore: the vault is busy", times=1)
    words = "approve AC2\napprove AC6"
    with pytest.raises(StepFailed):
        accept(root, lore, words)
    assert "**AC2** \u2014 approved" in spec_body(lore) and status_of(lore) == "draft"
    human6 = {"criterion": "AC6", "class": "human-only", "sense": "looking at the footer",
              "why": "no instrument judges tidiness"}
    after = spec_body(lore).replace(ADD_AC6["before"], ADD_AC6["after"])
    human6["fingerprint"] = gc.wording_fingerprint(after, "AC6", gauntlet_accept._base(human6))
    classes = [human6]
    second_round(root, lore, classes=classes)

    outcome, fields = accept(root, lore, words)

    assert outcome == "accepted", fields
    approvals = section(spec_body(lore), "## Human-only approvals")
    assert "**AC2** \u2014 approved" in approvals and "**AC6** \u2014 approved" in approvals


# -- (10) the summary holds every round's settlements ----------------------------------------------------------------


def sift_again(root, tmp_path, name, doc, lore):
    attempt = tmp_path / name
    attempt.mkdir()
    (attempt / gauntlet_fine.DRAFT_FILE).write_text(json.dumps(doc), encoding="utf-8")
    return gauntlet_fine.sift(root, attempt, runner=lore, vault=VAULT)


def test_a_risk_accepted_in_the_first_round_is_in_the_summary_after_the_fine_pass_sent_another_change_back(
    gauntlet_world, lore, tmp_path
):
    root = at_stop(gauntlet_world, lore, drafted(classes=ASIDES))
    settle_as(root, "accept-risk", "we will live with it")
    sent_back = edit("Keep the report short.", "Keep the report brief.", "attacker:F1")
    again = {"gist": "Plainer.", "edits": [sent_back], "classes": []}
    assert sift_again(root, tmp_path, "a1", again, lore)[0] == "direction"
    settlements = json.loads((root / "settlements.json").read_text(encoding="utf-8"))["settlements"]
    (root / "settlements.json").write_text(
        json.dumps({"settlements": {**settlements, "2": {"settlement": "recommend"}}}), encoding="utf-8")
    assert sift_again(root, tmp_path, "a2", {"gist": "Plainer.", "edits": [], "classes": ASIDES}, lore)[0] == "fine"

    outcome, fields = accept(root, lore)

    assert outcome == "accepted", fields
    gauntlet = section(spec_body(lore), "## Gauntlet")
    assert lines_of(gauntlet, "Accepted as a risk") == [
        f'- Accepted as a risk: {SETTLED_HEADING} — the operator said: "we will live with it"']
    assert "Decide a drafted edit that reaches the design" in section(gauntlet, "- Design changes settled")


# -- (11) an acceptance over a spec someone else changed after the fine stop was shown writes nothing ----------------


def test_an_outside_edit_after_the_fine_stop_was_shown_makes_accept_stale_and_writes_nothing(gauntlet_world, lore):
    root = at_stop(gauntlet_world, lore, drafted([EDIT], ASIDES))
    changed = spec_body(lore).replace("Operators wait too long", "Operators wait far too long")
    assert changed != spec_body(lore)
    assert lore(["record", "update", f"spec/{SPEC}"], changed).returncode == 0
    before = len(calls(lore, "record", "update"))

    outcome, fields = accept(root, lore)

    assert (outcome, fields["reason-code"]) == ("stale", ["spec-changed-since-shown"])
    assert fields["lines"][0] == "Nothing was written to the spec."
    assert spec_body(lore) == changed and status_of(lore) == "draft"
    assert len(calls(lore, "record", "update")) == before


# -- (12) the spec a supersedes label retires is shown at the fine stop and nothing else is retired ------------------


def test_the_fine_stop_shows_the_spec_a_supersedes_label_will_retire_with_its_title_and_status(gauntlet_world, lore):
    make_old_spec(lore)
    make_spec_with_label(lore, "spec/old-spec")

    action, _ = to_stop(gauntlet_world, draft=drafted(classes=ASIDES))

    assert "- spec/old-spec: old-spec (status: ready)" in message_of(action)


def test_a_fine_stop_for_a_spec_with_no_supersedes_label_shows_no_predecessor(gauntlet_world, lore):
    seeded(lore)

    action, _ = to_stop(gauntlet_world, draft=drafted(classes=ASIDES))

    assert "retire" not in message_of(action).lower()


def test_a_supersedes_label_that_names_a_spec_other_than_the_one_the_stop_showed_retires_nothing(gauntlet_world, lore):
    make_old_spec(lore)
    make_old_spec(lore, "other-spec")
    make_spec_with_label(lore, "spec/other-spec")
    root = at_stop_labeled(gauntlet_world, lore)
    replace_fine_set(root, supersedes={"id": "spec/old-spec", "title": "old-spec", "status": "ready"})

    outcome, fields = accept(root, lore)

    assert (outcome, fields["reason-code"]) == ("stale", ["supersedes-not-shown"])
    assert status_of(lore) == "draft" and status_of(lore, "other-spec") == "ready"
    assert calls(lore, "record", "supersede") == []


def test_a_supersedes_label_naming_the_spec_itself_is_refused_and_retires_nothing(gauntlet_world, lore):
    make_spec_with_label(lore, f"spec/{SPEC}")
    root = at_stop_labeled(gauntlet_world, lore)

    outcome, fields = accept(root, lore)

    assert (outcome, fields["reason-code"]) == ("refused", ["supersedes-label-invalid"])
    assert status_of(lore) == "draft" and calls(lore, "record", "supersede") == []


def test_every_lore_call_that_retires_the_predecessor_names_the_vault_explicitly(gauntlet_world, lore):
    make_old_spec(lore)
    make_spec_with_label(lore, "spec/old-spec")
    root = at_stop_labeled(gauntlet_world, lore)
    seen = len(lore.calls)

    outcome, fields = accept(root, lore)

    assert outcome == "accepted", fields
    retiring = [a for a, _ in lore.calls[seen:] if "spec/old-spec" in a]
    assert retiring and all(a[a.index("--vault") + 1] == VAULT for a in retiring), retiring
