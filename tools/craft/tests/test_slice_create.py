"""slice_create.py: a confirmed slice proposal is applied by a script that refuses a stale spec.

Every test drives `main` with an in-process `LoreRunner` over a real vault, so each read, each write and each
revision comparison goes through real lore. The script's first stdout line is `outcome: <name>` and its exit code
is 0 for every outcome (a refusal and a stale spec included); only a failure after a write began, or a script that
could not run, exits 2.
"""

from __future__ import annotations

import copy
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from _lore_runner import LoreRunner
from test_slice_prepare import MANUAL, RUN, STUCK_PARENT
from test_spec_parts import ENTRY, revisions, seed_done_slice, seed_spec, seed_task, spec_body

_SCRIPTS = Path(__file__).resolve().parents[1] / "plugins" / "craft" / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import events  # noqa: E402
import followups  # noqa: E402
import slice_create as sc  # noqa: E402
import slice_prepare as prep  # noqa: E402
import slice_steps  # noqa: E402
import spec_parts as sp  # noqa: E402

SPEC = "spec/the-spec"
ENTRY_F2 = ENTRY.replace("F1.", "F2.").replace("A deferred cleanup", "A second cleanup")
TWO_ENTRIES = ENTRY + "\n" + ENTRY_F2
ALL = {
    "AC1": "First thing works. *Verified by: automated assertion.*",
    "AC2": "The banner shows. *Verified by: manual check.*",
    "AC3": "Third thing works. *Verified by: automated assertion.*",
    "AC4": "Fourth thing works. *Verified by: automated assertion.*",
}
STUCK_ENTRY = {
    "criterion": "AC2", "check": "the banner shows", "how": "open the page and look", "changed_behaviour": False,
}


@pytest.fixture(autouse=True)
def _fenced(monkeypatch, tmp_path_factory):
    monkeypatch.setenv("CRAFT_WAITING_GATE_TODAY", "2026-11-03")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path_factory.mktemp("craft-cache")))
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)


@pytest.fixture
def lore(tmp_path):
    return LoreRunner(tmp_path / "lore")


def snapshot_of(lore, tmp_path):
    read = sp.read_spec(lore, "the-spec", None)
    return sp.build_inputs(sp.gather_state(lore, read))["snapshot"]


def proposal_for(lore, tmp_path, **over):
    base = {
        "spec": "the-spec",
        "snapshot": snapshot_of(lore, tmp_path),
        "title": "First slice of the thing",
        "claim": "you can do the first thing.",
        "enumerated_states": None,
        "criteria": [{"id": "AC1", "text": "First thing works."}],
        "covers": ["AC1"],
        "partial_covers": [],
        "folds": [],
        "fold_reason": None,
        "entry_moves": [],
        "set_asides": [],
        "close_stuck": [],
    }
    base.update(over)
    return base


def run(lore, capsys, tmp_path, command, proposal, *extra, run_id=RUN, runner=None):
    path = tmp_path / "proposal.json"
    path.write_text(json.dumps(proposal), encoding="utf-8")
    run_dir = tmp_path / "run"
    run_dir.mkdir(exist_ok=True)
    argv = [command, "--spec", "the-spec", "--proposal", str(path), "--dir", str(run_dir), "--run", run_id, *extra]
    rc = sc.main(argv, runner=runner or lore)
    captured = capsys.readouterr()
    return rc, fields_of(captured.out), captured.err


def fields_of(out):
    fields: dict[str, list[str]] = {}
    for line in out.splitlines():
        key, _, value = line.partition(": ")
        fields.setdefault(key, []).append(value)
    return fields


def write_kinds(fields):
    return [value.split(" | ")[0] for value in fields.get("write", [])]


def open_slices(lore):
    return [name for name, _, _ in sp.slice_parents(lore, "default", "the-spec", "-status:done -status:dropped "
                                                     "-status:superseded", sp.OPEN_STATUSES)]


def shown(lore, record_id):
    return json.loads(lore(["record", "show", "--json", record_id]).stdout)


def code_of(err):
    return re.findall(r"reason-code: (\S+)", err)[-1]


def lines_of(lore, ledger_task_ids=()):
    return shown(lore, SPEC)["body"]


# --- the created parent ---------------------------------------------------------


@pytest.mark.parametrize(
    "claim",
    [
        "you can do the first thing.",
        "you can run `slice` and see **bold** and _italic_ text, [a link](x) and a > quote.",
        "naïve café — you can see “quotes”, 日本語 and ✓ marks at once.",
    ],
    ids=["plain", "markdown", "non-ascii"],
)
def test_the_created_parent_carries_the_confirmed_claim_byte_for_byte(claim, lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[]))
    rc, fields, err = run(lore, capsys, tmp_path, "create", proposal_for(lore, tmp_path, claim=claim))
    assert (rc, fields["outcome"]) == (0, ["created"]), err
    parent = shown(lore, fields["parent"][0])
    assert sp._field(parent["body"], "Value claim") == claim
    assert "**Covers:** AC1" in parent["body"]


def test_the_created_parent_is_linked_labelled_and_in_progress(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[]))
    rc, fields, err = run(lore, capsys, tmp_path, "create", proposal_for(lore, tmp_path))
    sidecar = shown(lore, fields["parent"][0])["sidecar"]
    assert (sidecar["status"], sidecar["title"], sidecar["related"]) == (
        "in-progress", "First slice of the thing", {"spec": ["the-spec"]})
    assert sidecar["labels"] == {"craft/slice-parent": "", "craft/slice-run": RUN}


def workspace_root(tmp_path, *names):
    """A camp workspace root: a manifest listing one member directory per name directly inside it."""
    root = tmp_path / "ws"
    root.mkdir()
    for name in names:
        (root / name).mkdir()
    manifest = {"group": "grp", "slug": "engine", "members": [{"worktree_path": str(root / n)} for n in names]}
    (root / "manifest.json").write_text(json.dumps(manifest))
    return root


def stamped_spec(*members):
    return spec_body(ledger=[]) + "\n## Maturity\n\n" + "".join(f"- {m}: production\n" for m in members)


@pytest.mark.parametrize(
    "stamp, expected",
    [
        (("app",), "app"),
        (("site",), "site"),
        (("app", "elsewhere"), "app"),
        (("app", "site"), None),
        (("elsewhere",), None),
        ((), None),
    ],
    ids=["one-listed", "the-other-listed", "one-listed-and-one-unlisted", "two-listed", "none-listed", "no-stamp"],
)
def test_the_created_parent_names_the_one_listed_member_the_specs_maturity_stamp_names(
    stamp, expected, lore, capsys, tmp_path
):
    seed_spec(lore, "the-spec", stamped_spec(*stamp) if stamp else spec_body(ledger=[]))
    root = workspace_root(tmp_path, "app", "site")

    rc, fields, err = run(lore, capsys, tmp_path, "create", proposal_for(lore, tmp_path), "--repo", str(root))

    assert (rc, fields["outcome"]) == (0, ["created"]), err
    labels = shown(lore, fields["parent"][0])["sidecar"]["labels"]
    assert labels.get("craft/member") == expected


@pytest.mark.parametrize("where", ["no-repo-option", "plain-directory"])
def test_the_created_parent_names_no_member_when_the_run_is_not_at_a_workspace_root(where, lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", stamped_spec("app"))
    plain = tmp_path / "plain"
    plain.mkdir()
    extra = ("--repo", str(plain)) if where == "plain-directory" else ()

    rc, fields, err = run(lore, capsys, tmp_path, "create", proposal_for(lore, tmp_path), *extra)

    assert (rc, fields["outcome"]) == (0, ["created"]), err
    assert "craft/member" not in shown(lore, fields["parent"][0])["sidecar"]["labels"]


def test_the_slice_runs_create_step_hands_slice_create_its_repo_so_the_parent_names_the_member(
    lore, tmp_path, monkeypatch
):
    seed_spec(lore, "the-spec", stamped_spec("app"))
    root = workspace_root(tmp_path, "app", "site")
    path = tmp_path / "proposal.json"
    path.write_text(json.dumps(proposal_for(lore, tmp_path)), encoding="utf-8")
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    monkeypatch.setattr(slice_steps, "_proposal", lambda run: path)
    monkeypatch.setattr(slice_steps, "answer_argv", lambda run: [])

    outcome = slice_steps._create(SimpleNamespace(spec="the-spec", root=run_dir, runid=RUN), lore, str(root))

    assert outcome == "created"
    stored = json.loads(next(run_dir.glob("create-result*.json")).read_text())
    assert shown(lore, stored["fields"]["parent"][0])["sidecar"]["labels"]["craft/member"] == "app"


def test_the_created_parent_carries_partial_coverage_folds_and_enumerated_states(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ALL, ledger=[], followups=TWO_ENTRIES))
    over = {
        "criteria": [{"id": "AC1", "text": "First thing works."}, {"id": "AC3", "text": "Third thing works."}],
        "partial_covers": ["AC3"],
        "folds": ["F1", "F2"],
        "fold_reason": "both touch a.py",
        "enumerated_states": "- loading\n- empty",
    }
    rc, fields, err = run(lore, capsys, tmp_path, "create", proposal_for(lore, tmp_path, **over))
    assert rc == 0, err
    body = shown(lore, fields["parent"][0])["body"]
    assert body == (
        "**Value claim:** you can do the first thing.\n\n**Covers:** AC1\n\n**Partially covers:** AC3\n\n"
        "**Folds:** spec/the-spec#F1, spec/the-spec#F2\n\n## Enumerated states\n\n- loading\n- empty\n"
    )


def test_the_folds_are_moved_into_the_created_parent(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[], followups=TWO_ENTRIES))
    over = {"folds": ["F1"], "fold_reason": "it touches a.py"}
    rc, fields, err = run(lore, capsys, tmp_path, "create", proposal_for(lore, tmp_path, **over))
    assert rc == 0, err
    parent = fields["parent"][0]
    body = shown(lore, SPEC)["body"]
    assert f"status: folded into {parent}" in body
    assert body.count("status: open") == 1


# --- stale ----------------------------------------------------------------------


def test_a_spec_whose_revision_moved_since_the_snapshot_is_stale_and_creates_nothing(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[]))
    proposal = proposal_for(lore, tmp_path)
    rev = revisions(lore, [SPEC])[SPEC][0]
    other = shown(lore, SPEC)["body"].rstrip("\n") + "\n- **other** — a claim. (`task/other`, closed 2026-02-03)\n"
    assert lore(["record", "update", SPEC, "--base", rev], other).returncode == 0
    before = revisions(lore, [SPEC])
    rc, fields, err = run(lore, capsys, tmp_path, "create", proposal)
    assert (rc, fields["outcome"]) == (0, ["stale"]), err
    assert fields["changed"] == ["spec content: the spec changed after the proposal was made"]
    assert open_slices(lore) == [] and revisions(lore, [SPEC]) == before


def test_a_slice_opened_since_the_snapshot_is_stale_and_named(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[]))
    proposal = proposal_for(lore, tmp_path)
    opened = seed_task(lore, "someone elses slice", "**Value claim:** x.\n", "in-progress", "the-spec")
    rc, fields, err = run(lore, capsys, tmp_path, "create", proposal)
    assert (rc, fields["outcome"], fields["changed"]) == (0, ["stale"], [f"slice opened: {opened}"])
    assert open_slices(lore) == [opened.removeprefix("task/")]


def test_a_slice_closed_since_the_snapshot_is_stale_and_named(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[]))
    parent = seed_task(lore, "open slice", "**Value claim:** x.\n", "in-progress", "the-spec")
    proposal = proposal_for(lore, tmp_path)
    assert lore(["record", "update", parent, "--status", "dropped"]).returncode == 0
    rc, fields, err = run(lore, capsys, tmp_path, "create", proposal)
    assert (fields["outcome"], fields["changed"]) == (["stale"], [f"slice closed: {parent}"])


# --- refusals -------------------------------------------------------------------


def refusal_cases():
    def unknown(p):
        p["criteria"], p["covers"] = [{"id": "AC9", "text": "Ninth thing works."}], ["AC9"]
        return "criterion-not-found"

    def reworded(p):
        p["criteria"] = [{"id": "AC1", "text": "First thing works well."}]
        return "criterion-quoted-differently"

    def unquoted(p):
        p["criteria"] = []
        return "criteria-not-quoted"

    def unsafe_claim(p):
        p["claim"] = "you can use AKIAABCDEFGHIJKLMNOP now."
        return "unsafe-text"

    def multiline_claim(p):
        p["claim"] = "one line\nanother line"
        return "unsafe-text"

    def folds_a_closed_entry(p):
        p["folds"], p["fold_reason"] = ["F7"], "x"
        return "fold-not-open"

    return [unknown, reworded, unquoted, unsafe_claim, multiline_claim, folds_a_closed_entry]


@pytest.mark.parametrize("case", refusal_cases(), ids=lambda c: c.__name__)
@pytest.mark.parametrize("command", ["create", "plan"])
def test_a_proposal_the_spec_cannot_back_is_refused_and_nothing_is_created(case, command, lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ALL, ledger=[], followups=ENTRY))
    proposal = proposal_for(lore, tmp_path)
    code = case(proposal)
    before = revisions(lore, [SPEC])
    rc, fields, err = run(lore, capsys, tmp_path, command, proposal)
    assert (rc, fields["outcome"], fields["reason-code"]) == (0, ["refused"], [code]), err
    assert fields.get("remedy")
    assert open_slices(lore) == [] and revisions(lore, [SPEC]) == before


@pytest.mark.parametrize("drop", ["spec", "snapshot", "title", "claim", "close_stuck"])
def test_a_proposal_missing_a_field_is_refused(drop, lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[]))
    proposal = proposal_for(lore, tmp_path)
    del proposal[drop]
    rc, fields, _ = run(lore, capsys, tmp_path, "create", proposal)
    assert (fields["outcome"], fields["reason-code"]) == (["refused"], ["invalid-proposal"])
    assert open_slices(lore) == []


@pytest.mark.parametrize("extra", [("author", "me"), ("snapshot.note", "x"), ("set_asides.0.why", "x")])
def test_a_proposal_with_an_unknown_field_is_refused(extra, lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ALL, ledger=[]))
    proposal = proposal_for(lore, tmp_path, set_asides=[{"criterion": "AC3", "waits_on": "legal"}])
    path, value = extra
    target = proposal
    keys = path.split(".")
    for key in keys[:-1]:
        target = target[int(key)] if key.isdigit() else target[key]
    target[keys[-1]] = value
    rc, fields, _ = run(lore, capsys, tmp_path, "create", proposal)
    assert (fields["outcome"], fields["reason-code"]) == (["refused"], ["invalid-proposal"])
    assert open_slices(lore) == []


@pytest.mark.parametrize(
    "bad_id",
    ['AC7"; touch pwned #', "AC7`whoami`", "AC7\nrm -rf /", "this covers the login flow", "AC0", "ac1"],
    ids=["double-quote", "backtick", "newline", "prose", "zero", "lowercase"],
)
def test_a_criterion_id_that_is_not_an_ac_number_is_refused_and_nothing_is_created(bad_id, lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ALL, ledger=[]))
    proposal = proposal_for(lore, tmp_path, covers=[bad_id], criteria=[{"id": bad_id, "text": "First thing works."}])
    rc, fields, _ = run(lore, capsys, tmp_path, "create", proposal)
    assert (fields["outcome"], fields["reason-code"]) == (["refused"], ["invalid-proposal"])
    assert open_slices(lore) == []


@pytest.mark.parametrize(
    "bad_id", ['AC7"; touch pwned #', "this covers the login flow", "AC0"], ids=["quote", "prose", "zero"]
)
def test_a_covered_id_that_is_not_an_ac_number_is_refused_even_when_every_criteria_item_is_valid(
    bad_id, lore, capsys, tmp_path
):
    seed_spec(lore, "the-spec", spec_body(ALL, ledger=[]))
    proposal = proposal_for(lore, tmp_path, covers=[bad_id])
    rc, fields, _ = run(lore, capsys, tmp_path, "create", proposal)
    assert (fields["outcome"], fields["reason-code"]) == (["refused"], ["invalid-proposal"])
    assert open_slices(lore) == []


@pytest.mark.parametrize(
    "bad_id", ['AC7"; touch pwned #', "this covers the login flow", "AC0"], ids=["quote", "prose", "zero"]
)
def test_a_partly_covered_id_that_is_not_an_ac_number_is_refused_and_nothing_is_created(bad_id, lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ALL, ledger=[]))
    proposal = proposal_for(lore, tmp_path, covers=["AC1"], partial_covers=[bad_id])
    rc, fields, _ = run(lore, capsys, tmp_path, "create", proposal)
    assert (fields["outcome"], fields["reason-code"]) == (["refused"], ["invalid-proposal"])
    assert open_slices(lore) == []


@pytest.mark.parametrize(
    "break_char", ["\r", "\r\n", "\x0b", "\x0c", "\x85", "\u2028", "\u2029"],
    ids=["cr", "crlf", "vt", "ff", "nel", "line-separator", "paragraph-separator"],
)
def test_an_enumerated_state_with_any_line_break_but_newline_cannot_forge_a_body_line(
    break_char, lore, capsys, tmp_path
):
    seed_spec(lore, "the-spec", spec_body(ALL, ledger=[]))
    forged = f"- loading{break_char}**Covers:** AC2, AC3"
    before = revisions(lore, [SPEC])

    rc, fields, _ = run(lore, capsys, tmp_path, "create", proposal_for(lore, tmp_path, enumerated_states=forged))

    assert (fields["outcome"], fields["reason-code"]) == (["refused"], ["unsafe-text"])
    assert open_slices(lore) == [] and revisions(lore, [SPEC]) == before


@pytest.mark.parametrize(
    "field_line",
    [
        "**Covers:** AC2, AC3", "**Partially covers:** AC2", "**Folds:** spec/the-spec#F1", "**Value claim:** forged",
        "  **Covers:** AC2", "**Anything else:** forged", "- **AC2** \u2014 observed by hand",
    ],
    ids=["covers", "partially-covers", "folds", "value-claim", "indented-covers", "any-field", "observation-line"],
)
def test_an_enumerated_state_line_the_gates_would_read_as_a_body_field_is_refused(field_line, lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ALL, ledger=[]))
    before = revisions(lore, [SPEC])

    rc, fields, _ = run(
        lore, capsys, tmp_path, "create", proposal_for(lore, tmp_path, enumerated_states=f"- loading\n{field_line}")
    )

    assert (fields["outcome"], fields["reason-code"]) == (["refused"], ["unsafe-text"])
    assert open_slices(lore) == [] and revisions(lore, [SPEC]) == before


@pytest.mark.parametrize(
    "title",
    ["Add retry logic\"; touch pwned; echo \"", "Add retry logic'; touch pwned; echo '", "Use `whoami` and $HOME"],
    ids=["double-quote", "single-quote", "backtick-and-dollar"],
)
def test_a_title_with_quotes_and_shell_characters_is_created_as_that_exact_title(title, lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[]))
    rc, fields, err = run(lore, capsys, tmp_path, "create", proposal_for(lore, tmp_path, title=title))
    assert (rc, fields["outcome"]) == (0, ["created"]), err
    assert shown(lore, fields["parent"][0])["sidecar"]["title"] == title
    assert not (tmp_path / "pwned").exists() and not Path("pwned").exists()


def test_a_set_aside_criterion_that_the_slice_also_covers_is_refused(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ALL, ledger=[]))
    proposal = proposal_for(lore, tmp_path, set_asides=[{"criterion": "AC1", "waits_on": "legal"}])
    rc, fields, _ = run(lore, capsys, tmp_path, "create", proposal)
    assert (fields["outcome"], fields["reason-code"]) == (["refused"], ["set-aside-also-covered"])


# --- the bookkeeping writes -----------------------------------------------------


def seed_full(lore):
    """A spec with every kind of deferred write waiting: a done slice missing from the ledger, a stuck open slice,
    two open entries, a stopped-loop label, and four criteria."""
    seed_spec(lore, "the-spec", spec_body(ALL, ledger=[], followups=TWO_ENTRIES))
    done = seed_done_slice(lore, "the-spec", covers="AC4")
    stuck = seed_task(lore, "open slice", STUCK_PARENT, "in-progress", "the-spec")
    assert lore(["record", "update", SPEC, "--label", "craft/slice-loop=stopped"]).returncode == 0
    return done, stuck


def full_proposal(lore, tmp_path, done):
    return proposal_for(
        lore, tmp_path,
        folds=["F2"], fold_reason="it touches a.py",
        entry_moves=[{
            "transition": "drop", "parent": done, "entries": ["F1"], "reason": "nowhere: another service",
            "operator_answer": None,
        }],
        set_asides=[{"criterion": "AC3", "waits_on": "legal sign-off"}],
        close_stuck=[{"parent": "task/open-slice", "entries": [STUCK_ENTRY]}],
    )


FULL_KINDS = [
    "close-stuck", "ledger-reconcile", "entry-drop", "set-aside", "clear-loop-label", "create-parent", "fold-entries",
]


def test_the_full_proposal_applies_every_write_in_order_and_leaves_one_new_parent(lore, capsys, tmp_path):
    done, stuck = seed_full(lore)
    rc, fields, err = run(lore, capsys, tmp_path, "create", full_proposal(lore, tmp_path, done))
    assert (rc, fields["outcome"]) == (0, ["created"]), err
    assert write_kinds(fields) == FULL_KINDS
    spec = shown(lore, SPEC)
    body = spec["body"]
    assert f"(`{done}`, closed" in body, "the done slice gained its ledger line"
    assert re.search(r"- \*\*F1\.\*\*.*\n  - status: dropped: nowhere: another service", body, re.S)
    assert f"status: folded into {fields['parent'][0]}" in body
    assert "- **AC3.** set aside" in body and "pending check — task/open-slice" in body
    assert "craft/slice-loop" not in spec["sidecar"].get("labels", {})
    assert "**Partially covers:** AC2" in shown(lore, stuck)["body"]
    assert len(open_slices(lore)) == 2


def test_plan_lists_every_write_of_the_full_proposal_and_changes_no_record(lore, capsys, tmp_path):
    done, stuck = seed_full(lore)
    proposal = full_proposal(lore, tmp_path, done)
    ids = [SPEC, done, stuck]
    before = revisions(lore, ids)
    rc, fields, err = run(lore, capsys, tmp_path, "plan", proposal)
    assert (rc, fields["outcome"]) == (0, ["plan"]), err
    assert write_kinds(fields) == FULL_KINDS
    assert revisions(lore, ids) == before and open_slices(lore) == ["open-slice"]


PLAN_CASES = {
    "set-aside": (dict(set_asides=[{"criterion": "AC3", "waits_on": "legal"}]), ["set-aside", "create-parent"]),
    "folds": (dict(folds=["F1"], fold_reason="a.py"), ["create-parent", "fold-entries"]),
    "nothing-deferred": ({}, ["create-parent"]),
}


@pytest.mark.parametrize("name", PLAN_CASES)
def test_plan_lists_exactly_the_writes_the_proposal_would_make(name, lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ALL, ledger=[], followups=ENTRY))
    over, kinds = PLAN_CASES[name]
    before = revisions(lore, [SPEC])
    rc, fields, err = run(lore, capsys, tmp_path, "plan", proposal_for(lore, tmp_path, **over))
    assert (rc, write_kinds(fields)) == (0, kinds), err
    assert revisions(lore, [SPEC]) == before and open_slices(lore) == []


def test_plan_of_a_stale_proposal_says_stale_and_lists_no_write(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[]))
    proposal = proposal_for(lore, tmp_path)
    seed_task(lore, "someone elses slice", "**Value claim:** x.\n", "in-progress", "the-spec")
    rc, fields, _ = run(lore, capsys, tmp_path, "plan", proposal)
    assert (fields["outcome"], write_kinds(fields)) == (["stale"], [])


def test_a_close_that_names_a_parent_that_is_not_stuck_is_refused_before_any_write(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(MANUAL, ledger=[]))
    parent = seed_task(lore, "open slice", "**Value claim:** x.\n", "in-progress", "the-spec")
    proposal = proposal_for(
        lore, tmp_path, criteria=[], covers=[], close_stuck=[{"parent": parent, "entries": [STUCK_ENTRY]}])
    before = revisions(lore, [SPEC, parent])
    rc, fields, _ = run(lore, capsys, tmp_path, "create", proposal)
    assert (fields["outcome"], fields["reason-code"]) == (["refused"], ["close-not-stuck"])
    assert revisions(lore, [SPEC, parent]) == before


def test_a_close_whose_drafted_check_looks_like_a_credential_stops_the_run_and_leaves_the_slice_open(
    lore, capsys, tmp_path
):
    done, _ = seed_full(lore)
    secret = "AKIAABCDEFGHIJKLMNOP"
    leaky = {**STUCK_ENTRY, "check": f"the banner shows after signing in with {secret}"}
    proposal = full_proposal(lore, tmp_path, done)
    proposal["close_stuck"] = [{"parent": "task/open-slice", "entries": [leaky]}]
    rc, _, err = run(lore, capsys, tmp_path, "create", proposal)
    shown_text = err + capsys.readouterr().out
    assert rc == 2 and "reason-code: credential-shaped-text" in err
    assert secret not in shown_text and secret not in shown(lore, SPEC)["body"]
    assert open_slices(lore) == ["open-slice"]


# --- replay ---------------------------------------------------------------------


class Crash(BaseException):
    """A kill: not an Exception, so nothing in the script's own handlers can absorb it."""


class CrashingRunner:
    """Delegates to the real runner and raises `Crash` around the n-th record write: before it ran (it never
    lands) or after it ran (it landed and nothing after it did)."""

    WRITES = (["record", "update"], ["record", "create"], ["record", "amend"])

    def __init__(self, inner, nth, when):
        self.inner, self.nth, self.when, self.count = inner, nth, when, 0

    def __call__(self, argv, stdin=None):
        if list(argv[:2]) not in self.WRITES:
            return self.inner(argv, stdin)
        self.count += 1
        if self.count == self.nth and self.when == "before":
            raise Crash
        done = self.inner(argv, stdin)
        if self.count == self.nth and self.when == "after":
            raise Crash
        return done


def state_of(lore, ids):
    out = {}
    for record_id in ids:
        doc = shown(lore, record_id)
        side = {k: v for k, v in doc["sidecar"].items() if not k.endswith("-at")}
        out[record_id] = (doc["body"], side)
    return out


_CLEAN: dict = {}


def uninterrupted(tmp_path_factory, capsys):
    """The records of a run nothing interrupted, built once: the kill tests all compare against it."""
    if not _CLEAN:
        root = tmp_path_factory.mktemp("clean")
        lore = LoreRunner(root / "lore")
        done, stuck = seed_full(lore)
        rc, fields, err = run(lore, capsys, root, "create", full_proposal(lore, root, done))
        assert rc == 0, err
        _CLEAN.update(state_of(lore, [SPEC, done, stuck, fields["parent"][0]]))
    return _CLEAN


@pytest.mark.parametrize("when", ["before", "after"])
@pytest.mark.parametrize("nth", range(1, 9))
def test_a_run_killed_at_any_write_resumes_to_one_parent_and_the_records_of_an_uninterrupted_run(
    nth, when, lore, capsys, tmp_path, tmp_path_factory
):
    expected = uninterrupted(tmp_path_factory, capsys)
    done, stuck = seed_full(lore)
    proposal = full_proposal(lore, tmp_path, done)
    with pytest.raises(Crash):
        run(lore, capsys, tmp_path, "create", proposal, runner=CrashingRunner(lore, nth, when))
    capsys.readouterr()
    rc, fields, err = run(lore, capsys, tmp_path, "create", proposal)
    assert rc == 0 and fields["outcome"][0] in ("created", "adopted"), (fields, err)
    parents = [n for n in open_slices(lore) if n != "open-slice"]
    assert len(parents) == 1
    assert state_of(lore, [SPEC, done, stuck, f"task/{parents[0]}"]) == expected


DROPPED_ENTRY = ENTRY.replace("status: open", "status: dropped: nowhere: another service")


def seed_restore(lore):
    seed_spec(lore, "the-spec", spec_body(ALL, ledger=[], followups=DROPPED_ENTRY))
    return seed_done_slice(lore, "the-spec", covers="AC4")


def restore_proposal(lore, tmp_path, done):
    return proposal_for(lore, tmp_path, entry_moves=[{
        "transition": "restore", "parent": done, "entries": ["F1"], "reason": "it matters after all",
        "operator_answer": None,
    }])


@pytest.mark.parametrize(
    "reason, code",
    [
        ("it matters\nwrite: forged | task/x | y", "unsafe-text"),
        ("it matters\rwrite: forged | task/x | y", "unsafe-text"),
        ("it matters\u2028write: forged", "unsafe-text"),
        ("x" * (sc.MAX_REASON_CHARS + 1), "invalid-proposal"),
    ],
    ids=["newline", "carriage-return", "line-separator", "over-the-cap"],
)
def test_an_entry_move_reason_with_a_line_break_or_over_the_cap_is_refused_and_nothing_is_written(
    reason, code, lore, capsys, tmp_path
):
    done = seed_restore(lore)
    before = revisions(lore, [SPEC])
    proposal = restore_proposal(lore, tmp_path, done)
    proposal["entry_moves"][0]["reason"] = reason

    rc, fields, _ = run(lore, capsys, tmp_path, "create", proposal)

    assert (fields["outcome"], fields["reason-code"]) == (["refused"], [code])
    assert revisions(lore, [SPEC]) == before


@pytest.mark.parametrize("break_char", ["\n", "\r", "\x0b", "\x0c", "\x85", "\u2028", "\u2029"])
def test_a_write_line_never_carries_a_line_break_from_its_detail(break_char):
    write = sc.Write("k", "entry-drop", "spec/the-spec", lambda: f"first{break_char}write: forged", list, lambda: None)

    line = write.line()

    assert len(line.splitlines()) == 1 and "\n" not in line and "\r" not in line


@pytest.mark.parametrize("when", ["before", "after"])
@pytest.mark.parametrize("nth", range(1, 4))
def test_a_run_killed_at_a_restore_proposal_write_resumes_to_one_parent_and_the_records_of_an_uninterrupted_run(
    nth, when, lore, capsys, tmp_path
):
    clean_root = tmp_path / "clean"
    clean_root.mkdir()
    clean = LoreRunner(clean_root / "lore")
    clean_done = seed_restore(clean)
    rc, fields, err = run(clean, capsys, clean_root, "create", restore_proposal(clean, clean_root, clean_done))
    assert rc == 0, err
    expected = state_of(clean, [SPEC, clean_done, fields["parent"][0]])
    assert "restored from F1" in expected[SPEC][0]

    done = seed_restore(lore)
    proposal = restore_proposal(lore, tmp_path, done)
    with pytest.raises(Crash):
        run(lore, capsys, tmp_path, "create", proposal, runner=CrashingRunner(lore, nth, when))
    capsys.readouterr()
    rc, fields, err = run(lore, capsys, tmp_path, "create", proposal)
    assert rc == 0 and fields["outcome"][0] in ("created", "adopted"), (fields, err)
    parents = open_slices(lore)
    assert len(parents) == 1
    assert state_of(lore, [SPEC, done, f"task/{parents[0]}"]) == expected


def test_a_captured_finding_with_the_restored_from_text_does_not_hide_a_change_made_after_a_killed_restore(
    lore, capsys, tmp_path
):
    lookalike = ENTRY_F2.replace("while building the first slice", "restored from F1")
    seed_spec(lore, "the-spec", spec_body(ALL, ledger=[], followups=DROPPED_ENTRY + "\n" + lookalike))
    done = seed_done_slice(lore, "the-spec", covers="AC4")
    proposal = restore_proposal(lore, tmp_path, done)
    with pytest.raises(Crash):
        run(lore, capsys, tmp_path, "create", proposal, runner=CrashingRunner(lore, 2, "before"))
    capsys.readouterr()
    rev = revisions(lore, [SPEC])[SPEC][0]
    other = shown(lore, SPEC)["body"].replace("a helper is duplicated", "a helper is copied")
    assert lore(["record", "update", SPEC, "--base", rev], other).returncode == 0

    rc, fields, _ = run(lore, capsys, tmp_path, "create", proposal)

    assert (rc, fields["outcome"], fields["changed"]) == (
        0, ["stale"], ["spec content: the spec changed after the proposal was made"])


def test_a_change_by_another_writer_between_the_kill_and_the_rerun_is_still_stale(lore, capsys, tmp_path):
    done, stuck = seed_full(lore)
    proposal = full_proposal(lore, tmp_path, done)
    with pytest.raises(Crash):
        run(lore, capsys, tmp_path, "create", proposal, runner=CrashingRunner(lore, 5, "before"))
    capsys.readouterr()
    rev = revisions(lore, [SPEC])[SPEC][0]
    other = shown(lore, SPEC)["body"].rstrip("\n") + "\n- **other** — a claim. (`task/other`, closed 2026-02-03)\n"
    assert lore(["record", "update", SPEC, "--base", rev], other).returncode == 0
    rc, fields, _ = run(lore, capsys, tmp_path, "create", proposal)
    assert (rc, fields["outcome"], fields["changed"]) == (
        0, ["stale"], ["spec content: the spec changed after the proposal was made"])
    assert [n for n in open_slices(lore) if n != "open-slice"] == []


def test_the_second_run_for_the_same_run_adopts_the_first_parent_and_writes_nothing(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[]))
    proposal = proposal_for(lore, tmp_path)
    _, first, _ = run(lore, capsys, tmp_path, "create", proposal)
    ids = [SPEC, first["parent"][0]]
    before = revisions(lore, ids)
    rc, second, err = run(lore, capsys, tmp_path, "create", proposal)
    assert (rc, second["outcome"], second["parent"], second.get("write")) == (
        0,
        ["adopted"],
        first["parent"],
        None,
    ), err
    assert revisions(lore, ids) == before and len(open_slices(lore)) == 1


def test_a_parent_of_another_run_is_not_adopted_and_stales_the_proposal(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[]))
    proposal = proposal_for(lore, tmp_path)
    run(lore, capsys, tmp_path, "create", proposal)
    rc, fields, _ = run(lore, capsys, tmp_path, "create", proposal, run_id="20261205T101500Z-ffffff")
    assert fields["outcome"] == ["stale"] and len(open_slices(lore)) == 1


def test_an_adopted_parent_whose_claim_differs_from_the_proposal_is_refused(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[]))
    proposal = proposal_for(lore, tmp_path)
    run(lore, capsys, tmp_path, "create", proposal)
    changed = copy.deepcopy(proposal)
    changed["claim"] = "you can do something else."
    rc, fields, _ = run(lore, capsys, tmp_path, "create", changed)
    assert (fields["outcome"], fields["reason-code"]) == (["refused"], ["adopted-parent-differs"])


def test_the_intent_log_records_each_writes_revision_before_and_after(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ALL, ledger=[]))
    rev0 = revisions(lore, [SPEC])[SPEC][0]
    proposal = proposal_for(lore, tmp_path, set_asides=[{"criterion": "AC3", "waits_on": "legal"}])
    rc, fields, err = run(lore, capsys, tmp_path, "create", proposal)
    assert rc == 0, err
    events = [json.loads(line) for line in (tmp_path / "run" / "create-intent.jsonl").read_text().splitlines()]
    assert [(e["event"], e["write"]) for e in events] == [
        ("intent", "set-aside"), ("done", "set-aside"), ("intent", "create-parent"), ("done", "create-parent"),
    ]
    rev1 = revisions(lore, [SPEC])[SPEC][0]
    assert events[0]["records"] == {SPEC: rev0} and events[1]["records"] == {SPEC: rev1}
    assert events[2]["records"] == {} and list(events[3]["records"]) == fields["parent"]


# --- finish ---------------------------------------------------------------------


def finish(lore, capsys, tmp_path, result, *extra):
    argv = ["finish", "--spec", "the-spec", "--result", result, *extra]
    rc = sc.main(argv, runner=lore)
    captured = capsys.readouterr()
    return rc, fields_of(captured.out), captured.err


def covered_spec(lore):
    seed_spec(lore, "the-spec", spec_body({"AC1": ALL["AC1"]}, ledger=[]))
    return seed_done_slice(lore, "the-spec")


def loop_label(lore):
    return shown(lore, SPEC)["sidecar"].get("labels", {}).get("craft/slice-loop")


def test_nothing_is_written_until_finish_runs_and_finish_complete_then_writes_the_loop_label(lore, capsys, tmp_path):
    covered_spec(lore)
    out = tmp_path / "prepare"
    out.mkdir()
    assert prep.main(["--spec=the-spec", "--dir", str(out)], runner=lore) == 0
    assert "outcome: complete" in capsys.readouterr().out
    assert loop_label(lore) is None
    rc, fields, err = finish(lore, capsys, tmp_path, "complete")
    assert (rc, fields["outcome"], loop_label(lore)) == (0, ["finished"], "complete"), err
    assert write_kinds(fields) == ["loop-label"]


def test_finish_complete_refuses_a_spec_that_is_not_complete(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[]))
    rc, fields, _ = finish(lore, capsys, tmp_path, "complete")
    assert (fields["outcome"], fields["reason-code"], loop_label(lore)) == (["refused"], ["not-complete"], None)


def test_finish_waiting_writes_nothing(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[]))
    before = revisions(lore, [SPEC])
    rc, fields, _ = finish(lore, capsys, tmp_path, "waiting")
    assert (rc, fields["outcome"], write_kinds(fields)) == (0, ["finished"], [])
    assert revisions(lore, [SPEC]) == before


def test_finish_stopped_writes_the_stopped_label_and_the_note_before_the_waiting_section(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[], waiting="- **AC1.** set aside\n  - waits on: legal\n"
                                          "  - 2026-11-03 waiting: parked\n"))
    reason = tmp_path / "reason.txt"
    reason.write_text("completion is not certified (complete-eligible: no)\n", encoding="utf-8")
    rc, fields, err = finish(lore, capsys, tmp_path, "stopped", "--reason-file", str(reason))
    assert rc == 0, err
    assert write_kinds(fields) == ["loop-label", "stop-note"]
    body = shown(lore, SPEC)["body"]
    assert loop_label(lore) == "stopped"
    assert body.index("completion is not certified") < body.index("## Waiting")


def test_finish_stopped_run_twice_writes_the_note_once(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[]))
    reason = tmp_path / "reason.txt"
    reason.write_text("no slice clears the value floor\n", encoding="utf-8")
    finish(lore, capsys, tmp_path, "stopped", "--reason-file", str(reason))
    before = revisions(lore, [SPEC])
    rc, fields, _ = finish(lore, capsys, tmp_path, "stopped", "--reason-file", str(reason))
    assert (rc, revisions(lore, [SPEC])) == (0, before)
    assert shown(lore, SPEC)["body"].count("no slice clears the value floor") == 1


def test_finish_stopped_without_a_reason_is_refused(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[]))
    rc, fields, _ = finish(lore, capsys, tmp_path, "stopped")
    assert (fields["outcome"], fields["reason-code"], loop_label(lore)) == (["refused"], ["reason-required"], None)


# --- the operator's answer comes from the run's store, never from the proposal ----


AWAITING = ENTRY + "  - verdict: drop: moot\n"
THE_ANSWER = "keep it, it is a real problem"


def seed_awaiting(lore):
    seed_spec(lore, "the-spec", spec_body(ALL, ledger=[], followups=AWAITING))
    return seed_done_slice(lore, "the-spec", covers="AC4")


def keep_proposal(lore, tmp_path, done, answer):
    return proposal_for(lore, tmp_path, entry_moves=[{
        "transition": "keep", "parent": done, "entries": ["F1"], "reason": "the operator wants it kept",
        "operator_answer": answer,
    }])


def stored_answer(tmp_path, text):
    path = tmp_path / "stored-answer.txt"
    path.write_text(text, encoding="utf-8")
    return ["--answer-file", str(path)]


def stored_answers(tmp_path, *texts, with_hashes=False):
    """The flags for every answer the run stored, oldest first, each file under its own name."""
    flags = []
    for i, text in enumerate(texts):
        path = tmp_path / f"stored-answer-{i}.txt"
        path.write_text(text, encoding="utf-8")
        flags += ["--answer-file", str(path)]
        if with_hashes:
            flags += ["--answer-sha", events.short_hash(text.encode())]
    return flags


@pytest.mark.parametrize(
    "stored",
    [[], ["drop it please"], ["drop it please", "make it smaller"]],
    ids=["nothing-stored", "stored-answer-differs", "no-stored-answer-matches"],
)
def test_a_proposal_that_carries_an_operator_answer_the_run_did_not_record_is_refused_and_writes_nothing(
    stored, lore, capsys, tmp_path
):
    done = seed_awaiting(lore)
    before = revisions(lore, [SPEC, done])
    extra = stored_answers(tmp_path, *stored)

    rc, fields, err = run(lore, capsys, tmp_path, "create", keep_proposal(lore, tmp_path, done, THE_ANSWER), *extra)

    assert (rc, fields["outcome"], fields["reason-code"]) == (0, ["refused"], ["operator-answer-not-recorded"]), err
    assert revisions(lore, [SPEC, done]) == before and open_slices(lore) == []


def test_a_stored_answer_that_no_longer_matches_the_hash_the_run_recorded_is_refused_and_writes_nothing(
    lore, capsys, tmp_path
):
    done = seed_awaiting(lore)
    extra = stored_answer(tmp_path, THE_ANSWER)
    recorded = events.short_hash(THE_ANSWER.encode())
    before = revisions(lore, [SPEC, done])

    rc, fields, _ = run(
        lore, capsys, tmp_path, "create", keep_proposal(lore, tmp_path, done, THE_ANSWER), *extra,
        "--answer-sha", events.short_hash(b"what the operator really said"),
    )
    assert (fields["outcome"], fields["reason-code"]) == (["refused"], ["operator-answer-tampered"])
    assert revisions(lore, [SPEC, done]) == before

    rc, fields, err = run(
        lore, capsys, tmp_path, "create", keep_proposal(lore, tmp_path, done, THE_ANSWER), *extra,
        "--answer-sha", recorded,
    )
    assert (rc, fields["outcome"]) == (0, ["created"]), err


def test_an_operator_answer_equal_to_the_stored_one_lifts_the_hold_and_the_plan_quotes_it(lore, capsys, tmp_path):
    done = seed_awaiting(lore)
    extra = stored_answer(tmp_path, THE_ANSWER + "\n")

    rc, fields, err = run(lore, capsys, tmp_path, "plan", keep_proposal(lore, tmp_path, done, THE_ANSWER), *extra)
    assert (rc, fields["outcome"]) == (0, ["plan"]), err
    line = next(w for w in fields["write"] if w.startswith("entry-keep"))
    assert "held entry" in line and "security or operator-owned" in line and f'"{THE_ANSWER}"' in line

    rc, fields, err = run(lore, capsys, tmp_path, "create", keep_proposal(lore, tmp_path, done, THE_ANSWER), *extra)
    assert (rc, fields["outcome"]) == (0, ["created"]), err
    assert "verdict: kept by operator" in shown(lore, SPEC)["body"]


def test_an_operator_answer_equal_to_an_earlier_stored_answer_lifts_the_hold_and_the_plan_quotes_that_answer(
    lore, capsys, tmp_path
):
    done = seed_awaiting(lore)
    extra = stored_answers(tmp_path, THE_ANSWER + "\n", "make it smaller please", with_hashes=True)
    proposal = keep_proposal(lore, tmp_path, done, "  keep it,   it is a real problem ")

    rc, fields, err = run(lore, capsys, tmp_path, "plan", proposal, *extra)
    assert (rc, fields["outcome"]) == (0, ["plan"]), err
    line = next(w for w in fields["write"] if w.startswith("entry-keep"))
    assert f'"{THE_ANSWER}"' in line and "make it smaller" not in line

    rc, fields, err = run(lore, capsys, tmp_path, "create", proposal, *extra)
    assert (rc, fields["outcome"]) == (0, ["created"]), err
    assert "verdict: kept by operator" in shown(lore, SPEC)["body"]


@pytest.mark.parametrize("altered", [0, 1], ids=["earlier-file-altered", "later-file-altered"])
def test_any_stored_answer_file_altered_after_the_run_recorded_it_is_refused_and_writes_nothing(
    altered, lore, capsys, tmp_path
):
    done = seed_awaiting(lore)
    extra = stored_answers(tmp_path, THE_ANSWER, "make it smaller please", with_hashes=True)
    Path(extra[4 * altered + 1]).write_text("what the operator never said", encoding="utf-8")
    before = revisions(lore, [SPEC, done])

    rc, fields, _ = run(lore, capsys, tmp_path, "create", keep_proposal(lore, tmp_path, done, THE_ANSWER), *extra)

    assert (fields["outcome"], fields["reason-code"]) == (["refused"], ["operator-answer-tampered"])
    assert revisions(lore, [SPEC, done]) == before and open_slices(lore) == []


def test_answer_hashes_that_do_not_pair_with_the_answer_files_are_refused_and_write_nothing(lore, capsys, tmp_path):
    done = seed_awaiting(lore)
    extra = stored_answers(tmp_path, THE_ANSWER, "make it smaller please")
    before = revisions(lore, [SPEC, done])

    rc, fields, _ = run(
        lore, capsys, tmp_path, "create", keep_proposal(lore, tmp_path, done, THE_ANSWER), *extra,
        "--answer-sha", events.short_hash(THE_ANSWER.encode()),
    )

    assert rc == 2 and fields.get("outcome") != ["created"]
    assert revisions(lore, [SPEC, done]) == before


def entry_drop_built_from_the_inputs(lore, tmp_path, answer):
    """The proposer's entries-only proposal for an operator-answered drop, its move made only of fields it reads in
    slice-inputs.json: the entry's id and the entry's parent."""
    entry = sp.build_inputs(sp.gather_state(lore, sp.read_spec(lore, "the-spec", None)))["entries"][0]
    move = {
        "transition": "drop", "parent": entry["parent"], "entries": [entry["id"]],
        "reason": "nowhere: the operator judged it not worth doing", "operator_answer": answer,
    }
    return proposal_for(lore, tmp_path, title="Drop the cleanup", covers=[], criteria=[], entry_moves=[move])


def test_an_entries_only_proposal_that_drops_an_awaiting_entry_on_the_stored_answer_plans_and_lands_the_drop(
    lore, capsys, tmp_path
):
    seed_awaiting(lore)
    extra = stored_answer(tmp_path, "drop it, " + THE_ANSWER)
    proposal = entry_drop_built_from_the_inputs(lore, tmp_path, "drop it, " + THE_ANSWER)

    rc, fields, err = run(lore, capsys, tmp_path, "plan", proposal, *extra)
    assert (rc, fields["outcome"]) == (0, ["plan"]), err
    assert any(w.startswith("entry-drop") for w in fields["write"]), fields

    rc, fields, err = run(lore, capsys, tmp_path, "create", proposal, *extra)
    assert (rc, fields["outcome"]) == (0, ["created"]), err
    assert "status: dropped: nowhere: the operator judged it not worth doing" in shown(lore, SPEC)["body"]


def two_awaiting_drops(lore, tmp_path, answer, grouped):
    """An entries-only proposal dropping both awaiting entries on one stored answer, each move built only from
    fields of slice-inputs.json: as one move naming both entries, or as one move per entry."""
    seed_spec(lore, "the-spec", spec_body(ALL, ledger=[], followups=AWAITING + "\n" + AWAITING.replace("F1", "F2")))
    seed_done_slice(lore, "the-spec", covers="AC4")
    entries = sp.build_inputs(sp.gather_state(lore, sp.read_spec(lore, "the-spec", None)))["entries"]
    assert [e["id"] for e in entries] == ["F1", "F2"] and len({e["parent"] for e in entries}) == 1
    reason = "nowhere: the operator judged it not worth doing"
    groups = [entries] if grouped else [[e] for e in entries]
    moves = [
        {"transition": "drop", "parent": g[0]["parent"], "entries": [e["id"] for e in g], "reason": reason,
         "operator_answer": answer}
        for g in groups
    ]
    return proposal_for(lore, tmp_path, title="Drop the cleanups", covers=[], criteria=[], entry_moves=moves)


def test_two_awaiting_entries_dropped_on_one_stored_answer_as_one_move_each_plan_and_land_both_drops(
    lore, capsys, tmp_path
):
    answer = "drop both, " + THE_ANSWER
    extra = stored_answer(tmp_path, answer)
    proposal = two_awaiting_drops(lore, tmp_path, answer, grouped=False)

    rc, fields, err = run(lore, capsys, tmp_path, "plan", proposal, *extra)
    assert (rc, fields["outcome"]) == (0, ["plan"]), (fields, err)
    assert len([w for w in fields["write"] if w.startswith("entry-drop")]) == 2, fields

    rc, fields, err = run(lore, capsys, tmp_path, "create", proposal, *extra)
    assert (rc, fields["outcome"]) == (0, ["created"]), (fields, err)
    body = shown(lore, SPEC)["body"]
    assert body.count("status: dropped: nowhere: the operator judged it not worth doing") == 2, body


def test_one_answered_move_naming_two_entries_is_refused_and_writes_nothing(lore, capsys, tmp_path):
    answer = "drop both, " + THE_ANSWER
    extra = stored_answer(tmp_path, answer)
    proposal = two_awaiting_drops(lore, tmp_path, answer, grouped=True)
    before = revisions(lore, [SPEC])

    rc, fields, err = run(lore, capsys, tmp_path, "plan", proposal, *extra)

    assert (fields["outcome"], fields["reason-code"]) == (["refused"], ["answered-drop-names-several-entries"]), (
        fields, err,
    )
    assert revisions(lore, [SPEC]) == before


def fail_the_dropped_slice_parent_search(lore):
    lore.inject(lambda argv, stdin: argv[:1] == ["search"] and any(a.endswith(" status:dropped") for a in argv),
                returncode=1, stderr="boom")


def test_plan_and_create_do_not_depend_on_the_search_for_a_dropped_slice_parent(lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[]))
    proposal = proposal_for(lore, tmp_path)
    fail_the_dropped_slice_parent_search(lore)

    rc, fields, err = run(lore, capsys, tmp_path, "plan", proposal)
    assert (rc, fields["outcome"]) == (0, ["plan"]), (fields, err)

    rc, fields, err = run(lore, capsys, tmp_path, "create", proposal)
    assert (rc, fields["outcome"]) == (0, ["created"]), (fields, err)


def test_the_slice_inputs_refuse_when_the_search_for_a_dropped_slice_parent_fails(lore):
    seed_spec(lore, "the-spec", spec_body(ledger=[], followups=ENTRY))
    state = sp.gather_state(lore, sp.read_spec(lore, "the-spec", None))
    fail_the_dropped_slice_parent_search(lore)

    with pytest.raises(sp.Refusal):
        sp.build_inputs(state)


@pytest.mark.parametrize(
    "length,outcome",
    [(372, "plan"), (followups.REASON_MAX, "plan"), (followups.REASON_MAX + 1, "refused")],
    ids=["a-long-real-reason", "at-the-limit", "over-the-limit"],
)
def test_a_fold_reason_is_held_to_the_follow_up_reason_limit(length, outcome, lore, capsys, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[], followups=TWO_ENTRIES))
    over = {"folds": ["F1"], "fold_reason": ("both touch the shared module a.py " * 20)[: length - 1] + "."}

    rc, fields, err = run(lore, capsys, tmp_path, "plan", proposal_for(lore, tmp_path, **over))

    assert (rc, fields["outcome"]) == (0, [outcome]), (fields, err)
    if outcome == "refused":
        assert fields["reason-code"] == ["invalid-proposal"]


@pytest.mark.parametrize(
    "over,code",
    [
        ({}, None),
        ({"title": ""}, "invalid-proposal"),
        ({"fold_reason": "it touches a.py"}, "invalid-proposal"),
        ({"claim": "you can do it.\nand more"}, "unsafe-text"),
        ({"folds": ["F1"], "fold_reason": "it touches tools/craft/plugins/craft/scripts/run_engine.py"}, None),
        ({"folds": ["F1"], "fold_reason": "tools/docket/plugins/docket/skills/docket/SKILL.md"}, None),
        (
            {"entry_moves": [{"transition": "keep", "parent": "task/t", "entries": ["F1"], "reason": "r",
                              "operator_answer": "keep it"}]},
            None,
        ),
    ],
    ids=[
        "well-formed", "blank-title", "fold-reason-without-folds", "claim-with-a-line-break",
        "fold-reason-naming-a-deep-path", "fold-reason-naming-a-capitalised-file", "with-an-answer",
    ],
)
def test_check_file_judges_the_proposals_shape_alone(over, code, lore, tmp_path):
    seed_spec(lore, "the-spec", spec_body(ledger=[]))
    path = tmp_path / "proposal.json"
    path.write_text(json.dumps(proposal_for(lore, tmp_path, **over)), encoding="utf-8")

    found = sc.check_file(path)

    assert (found[0] if found else None) == code


@pytest.mark.parametrize(
    "over,detail",
    [
        ({"title": ""}, ["the proposal is not usable: title must be a non-empty string of at most"]),
        ({"claim": "you can do it.\nand more"}, []),
    ],
    ids=["invalid-proposal-says-what-is-wrong", "unsafe-text-repeats-none-of-the-text"],
)
def test_a_refused_plan_names_what_is_wrong_with_the_proposal_in_the_codes_own_words(
    over, detail, lore, capsys, tmp_path
):
    seed_spec(lore, "the-spec", spec_body(ledger=[]))

    rc, fields, err = run(lore, capsys, tmp_path, "plan", proposal_for(lore, tmp_path, **over))

    assert (rc, fields["outcome"]) == (0, ["refused"]), err
    assert [d[: len(detail[0])] for d in fields.get("detail", [])] == detail
