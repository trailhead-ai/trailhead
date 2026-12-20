"""curation.py: the deterministic half of the chunked, resumable curation backlog.

Every case drives the script's `main` in-process against a real lore (`LoreRunner`) vault built in the
test, and reads back what it wrote through lore itself.
"""

from __future__ import annotations

import json
import os
import re
import stat
import sys
from pathlib import Path

import pytest

_SCRIPTS = Path(__file__).resolve().parents[1] / "plugins" / "cairn" / "scripts"
_CRAFT_TESTS = Path(__file__).resolve().parents[2] / "craft" / "tests"
for _p in (_SCRIPTS, _CRAFT_TESTS):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import curation  # noqa: E402
from _lore_runner import LoreRunner  # noqa: E402

SECRET = "sk_live_" + "a1b2c3d4e5f6"


class Out:
    def __init__(self, code, out, err):
        self.code, self.out, self.err = code, out, err

    @property
    def lines(self):
        return self.out.splitlines()

    @property
    def reason(self):
        m = re.search(r"^reason-code: (\S+)$", self.err, re.M)
        return m.group(1) if m else None


class Vault:
    def __init__(self, tmp_path, capsys, vaults=("v", "other")):
        self.runner = LoreRunner(tmp_path / "lore", vaults=vaults)
        self.capsys = capsys

    def create(self, kind, title, *, vault="v", status=None, labels=(), annotations=(), related=(),
               parent=None, body="body\n"):
        argv = ["record", "create", "--kind", kind, "--title", title, "--vault", vault]
        if status:
            argv += ["--status", status]
        for k, v in labels:
            argv += ["--label", f"{k}={v}"]
        for k, v in annotations:
            argv += ["--annotation", f"{k}={v}"]
        for r in related:
            argv += ["--related", r]
        if parent:
            argv += ["--parent", parent]
        done = self.runner(argv, body)
        assert done.returncode == 0, done.stderr
        return done.stdout.splitlines()[0]

    def lesson(self, title, dp=None, *, area=None, dispatch=None, repo=None, vault="v", status=None,
               body="body\n"):
        labels = []
        if dispatch:
            labels.append(("craft/dispatch-lesson", dispatch))
        if repo:
            labels.append(("craft/repo", repo))
        annotations = [("craft/decision-point", dp)] if dp else []
        related = [f"area={area}"] if area else []
        return self.create("lesson", title, vault=vault, status=status, labels=labels,
                           annotations=annotations, related=related, body=body)

    def decision(self, title, dp=None, *, area=None, vault="v"):
        annotations = [("craft/decision-point", dp)] if dp else []
        related = [f"area={area}"] if area else []
        return self.create("decision", title, vault=vault, annotations=annotations, related=related)

    def show(self, rid, vault="v"):
        done = self.runner(["record", "show", "--json", "--vault", vault, rid])
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)

    def update(self, rid, *flags, vault="v", stdin=None):
        done = self.runner(["record", "update", rid, "--vault", vault, *flags], stdin)
        assert done.returncode == 0, done.stderr

    def cmd(self, *argv, stdin=None):
        code = curation.main(list(argv), stdin, lore=self.runner)
        cap = self.capsys.readouterr()
        return Out(code, cap.out, cap.err)

    def tasks(self, label):
        done = self.runner(["search", "--json", "--limit", "200", f"kind:task label.craft.curation:{label}"])
        return sorted(h["id"].rsplit("/", 1)[1] for h in json.loads(done.stdout)["hits"])

    def groups(self, parent=None):
        """The group child tasks, in order, as (name, title, body)."""
        rows = []
        for name in self.tasks("group"):
            rec = self.show(f"task/{name}")
            rows.append((rec["sidecar"]["annotations"]["craft/curation-order"], name,
                         rec["sidecar"]["title"], rec["body"]))
        rows.sort()
        return [(n, t, b) for _, n, t, b in rows]


@pytest.fixture
def vault(tmp_path, capsys):
    return Vault(tmp_path, capsys)


def reply(obj):
    return "analysis\n```json\n" + json.dumps(obj) + "\n```\n"


def members(body):
    return re.findall(r"^- ((?:lesson|decision)/[a-z0-9._-]+) — ", body, re.M)


def clusters(body):
    """The member ids of each '### Cluster' of a group body, in order."""
    section = body.split("## Members", 1)[1].split("## Outcomes", 1)[0]
    return [members(chunk) for chunk in section.split("### Cluster")[1:]]


# --- unread -------------------------------------------------------------------------------------------


def test_unread_lists_corpus_records_without_a_decision_point_in_kind_name_order_up_to_the_limit(vault):
    vault.lesson("Bravo", "has a point")
    vault.lesson("Zulu")
    vault.lesson("Alpha")
    vault.lesson("Conditional one", status="conditional")
    vault.decision("Mike")
    vault.create("area", "Billing")
    vault.lesson("Elsewhere", vault="other")
    vault.create("decision", "Gone", annotations=[], body="x\n")
    vault.update("decision/gone", "--status", "dropped")

    out = vault.cmd("unread", "--vault", "v", "--limit", "3")

    assert out.code == 0, out.err
    assert out.lines == [
        "record: decision/mike", "record: lesson/alpha", "record: lesson/conditional-one", "remaining: 4",
    ]






def _walk_call_count(vault, n, command):
    for i in range(n):
        vault.lesson(f"Item {i}", f"point {i}", body=f"body {i}\n")
    before = len(vault.runner.calls)
    out = vault.cmd(*command)
    assert out.code == 0, out.err
    return [argv for argv, _ in vault.runner.calls[before:]]


@pytest.mark.parametrize("command", [
    ("unread", "--vault", "v", "--limit", "3"),
    ("plan", "--vault", "v"),
])
def test_a_corpus_walk_costs_the_same_lore_calls_for_a_small_and_a_larger_corpus(tmp_path, capsys, command):
    small = _walk_call_count(Vault(tmp_path / "a", capsys), 2, command)
    large = _walk_call_count(Vault(tmp_path / "b", capsys), 9, command)

    def reads(calls):
        return [c for c in calls if c[0] == "search" or c[:2] == ["record", "show"]]

    assert not [c for c in large if c[:2] == ["record", "show"]]
    assert len(reads(large)) == len(reads(small))






# --- digest -------------------------------------------------------------------------------------------


def test_digest_writes_decision_point_and_area_and_reports_each_rejection(vault):
    vault.create("area", "Billing")
    vault.lesson("Alpha")
    vault.lesson("Beta")
    vault.lesson("Gamma")
    vault.decision("Delta")
    vault.lesson("Elsewhere", vault="other")
    long_text = "word " * 100
    entries = [
        {"id": "lesson/alpha", "decision_point": "use\nthe   gate\x07 " + SECRET, "area": "billing"},
        {"id": "lesson/beta", "decision_point": "no such area", "area": "nowhere"},
        {"id": "lesson/gamma", "decision_point": long_text, "area": None},
        {"id": "decision/delta", "decision_point": "   "},
        {"id": "lesson/elsewhere", "decision_point": "wrong vault"},
        {"id": "area/billing", "decision_point": "not a corpus kind"},
        {"id": "lesson/../x", "decision_point": "bad shape"},
        {"id": "lesson/alpha", "decision_point": "second try"},
        "nonsense",
    ]

    out = vault.cmd("digest", "--vault", "v", stdin=reply({"digests": entries}))

    assert out.code == 0, out.err
    assert out.lines[:3] == ["digested: 3", "unknown-area: 1", "rejected: 6"]
    rejected = out.lines[3:]
    assert [r.split(" ")[1] for r in rejected] == [
        "decision/delta", "lesson/elsewhere", "6", "7", "lesson/alpha", "9"]
    alpha = vault.show("lesson/alpha")["sidecar"]
    assert alpha["annotations"]["craft/decision-point"] == "use the gate [redacted]"
    assert alpha["related"]["area"] == ["billing"]
    beta = vault.show("lesson/beta")["sidecar"]
    assert beta["annotations"]["craft/decision-point"] == "no such area"
    assert "related" not in beta
    gamma = vault.show("lesson/gamma")["sidecar"]["annotations"]["craft/decision-point"]
    assert len(gamma) == 300
    assert "annotations" not in vault.show("decision/delta")["sidecar"]
    assert "annotations" not in vault.show("lesson/elsewhere", vault="other")["sidecar"]


@pytest.mark.parametrize("text, code", [
    ("no block here", "no-digests-block"),
    (reply({"digests": []}) + reply({"digests": []}), "multiple-digests-blocks"),
    ("```json\n{not json\n```\n", "invalid-json"),
    (reply({"digests": "x"}), "invalid-digests"),
    (reply(["lesson/alpha"]), "invalid-digests"),
    ("", "empty-review"),
])
def test_digest_of_a_malformed_reply_refuses_and_writes_nothing(vault, text, code):
    vault.lesson("Alpha")
    vault.runner.calls.clear()

    out = vault.cmd("digest", "--vault", "v", stdin=text)

    assert (out.code, out.reason) == (2, code)
    assert not [c for c, _ in vault.runner.calls if c[:2] == ["record", "update"]]


# --- plan ---------------------------------------------------------------------------------------------


def test_plan_refuses_while_any_corpus_record_is_unread(vault):
    vault.lesson("Alpha", "one two three")
    vault.lesson("Beta")

    out = vault.cmd("plan", "--vault", "v")

    assert (out.code, out.reason) == (2, "unread-remaining")
    assert vault.tasks("backlog") == []


def test_plan_refuses_a_second_open_backlog_but_allows_one_after_the_first_is_done(vault):
    vault.lesson("Alpha", "one two three")
    assert vault.cmd("plan", "--vault", "v").code == 0

    again = vault.cmd("plan", "--vault", "v")
    assert (again.code, again.reason) == (2, "backlog-exists")

    (parent,) = vault.tasks("backlog")
    for name, _, _ in vault.groups():
        vault.update(f"task/{name}", "--status", "done")
    vault.update(f"task/{parent}", "--status", "done")
    assert vault.cmd("plan", "--vault", "v").code == 0


def test_plan_writes_a_parent_and_one_child_per_group_and_prints_the_counts(vault):
    vault.create("area", "Billing")
    vault.lesson("Alpha", "alphaword bravoword charlieword", area="billing")
    vault.lesson("Beta", "deltaword echoword foxtrotword", area="billing")
    vault.decision("Gamma", "golfword hotelword indiaword")

    out = vault.cmd("plan", "--vault", "v", "--group-size", "2")

    (parent,) = vault.tasks("backlog")
    assert out.code == 0, out.err
    assert out.lines == ["groups: 2", "records: 3", f"parent: task/{parent}"]
    prec = vault.show(f"task/{parent}")
    assert prec["sidecar"]["title"] == "Curation backlog: v"
    assert prec["sidecar"]["labels"] == {"craft/curation": "backlog"}
    assert "lessons: 2 records in 1 group" in prec["body"] and "decisions: 1 record in 1 group" in prec["body"]
    groups = vault.groups()
    assert len(groups) == 2
    for name, title, _ in groups:
        assert f"- task/{name} — {title}" in prec["body"]
    first = vault.show(f"task/{groups[0][0]}")["sidecar"]
    assert first["parent"] == parent
    assert first["status"] == "open"
    assert first["labels"] == {"craft/curation": "group"}
    assert first["annotations"] == {"craft/curation-order": "001"}
    assert groups[0][1] == "Curation group 001 of v: other lessons — billing"
    assert groups[1][1] == "Curation group 002 of v: decisions — none"
    body = groups[0][2]
    assert "## Members" in body and body.rstrip().endswith("## Outcomes")
    assert "### Cluster 1\n- lesson/alpha — alphaword bravoword charlieword\n" in body
    assert "- lesson/beta — deltaword echoword foxtrotword\n" in body


def test_plan_clusters_records_whose_decision_points_overlap_at_or_above_the_threshold(vault):
    assert curation.CLUSTER_THRESHOLD == 0.5
    vault.lesson("A", "alphaword bravoword charlieword deltaword")
    vault.lesson("B", "alphaword bravoword charlieword echoword")
    vault.lesson("C", "alphaword bravoword foxtrotword golfword")
    vault.lesson("D", "kiloword limaword")
    vault.lesson("E", "kiloword limaword mikeword novemberword")

    assert vault.cmd("plan", "--vault", "v").code == 0

    ((_, _, body),) = vault.groups()
    found = sorted(sorted(c) for c in clusters(body))
    # A-B share 3 of 5 tokens (0.6); D-E share 2 of 4 (0.5, the threshold itself); C shares 2 of 6 with A (0.33)
    assert found == [["lesson/a", "lesson/b"], ["lesson/c"], ["lesson/d", "lesson/e"]]












# --- next ---------------------------------------------------------------------------------------------


def planned(vault, group_size=2, n=4):
    for i in range(n):
        vault.lesson(f"L{i}", f"unique{i}word other{i}word third{i}word")
    assert vault.cmd("plan", "--vault", "v", "--group-size", str(group_size)).code == 0
    return vault.groups()


def test_next_claims_the_lowest_open_group_and_resumes_it_on_the_next_call(vault):
    groups = planned(vault)

    first = vault.cmd("next", "--vault", "v")
    again = vault.cmd("next", "--vault", "v")

    assert first.code == 0, first.err
    assert first.lines[0] == f"group: task/{groups[0][0]}"
    assert first.lines[1:] == ["cluster: 1", "member: lesson/l0", "cluster: 2", "member: lesson/l1"]
    assert again.out == first.out
    assert vault.show(f"task/{groups[0][0]}")["sidecar"]["status"] == "in-progress"
    assert vault.show(f"task/{groups[1][0]}")["sidecar"]["status"] == "open"










# --- outcome ------------------------------------------------------------------------------------------


def outcomes(vault, task):
    body = vault.show(f"task/{task}")["body"]
    return body.split("## Outcomes", 1)[1].strip().splitlines()


def test_outcome_appends_exactly_one_line_per_member_under_outcomes(vault):
    task = planned(vault)[0][0]
    vault.cmd("next", "--vault", "v")

    a = vault.cmd("outcome", "--vault", "v", "--task", task, "--member", "lesson/l1",
                  "--outcome", "merged:lesson/l0")
    b = vault.cmd("outcome", "--vault", "v", "--task", f"task/{task}", "--member", "lesson/l0",
                  "--outcome", "keep")

    assert (a.code, b.code) == (0, 0), a.err + b.err
    assert outcomes(vault, task) == ["- lesson/l1: merged:lesson/l0", "- lesson/l0: keep"]
    assert len(members(vault.show(f"task/{task}")["body"])) == 2


@pytest.mark.parametrize("member, outcome, code", [
    ("lesson/l3", "keep", "member-not-in-group"),
    ("lesson/l0", "keep", "outcome-exists"),
    ("lesson/l1", "merged:lesson/../x", "invalid-outcome"),
    ("lesson/l1", "merged:area/x", "invalid-outcome"),
    ("lesson/l1", "converted:nope", "invalid-outcome"),
    ("lesson/l1", "delete", "invalid-outcome"),
    ("lesson/l1", "keep\n- lesson/l2: keep", "invalid-outcome"),
    ("area/l1", "keep", "invalid-member"),
    ("lesson/L1 x", "keep", "invalid-member"),
])
def test_outcome_refuses_and_leaves_the_task_untouched(vault, member, outcome, code):
    task = planned(vault)[0][0]
    assert vault.cmd("outcome", "--vault", "v", "--task", task, "--member", "lesson/l0",
                     "--outcome", "keep").code == 0
    before = vault.show(f"task/{task}")["body"]

    out = vault.cmd("outcome", "--vault", "v", "--task", task, "--member", member, "--outcome", outcome)

    assert (out.code, out.reason) == (2, code)
    assert vault.show(f"task/{task}")["body"] == before




# --- close --------------------------------------------------------------------------------------------


def test_close_refuses_listing_the_members_without_an_outcome_then_succeeds_and_prints_the_counts(vault):
    groups = planned(vault, group_size=4, n=4)
    task = groups[0][0]
    vault.cmd("next", "--vault", "v")
    vault.cmd("outcome", "--vault", "v", "--task", task, "--member", "lesson/l0", "--outcome", "keep")
    vault.cmd("outcome", "--vault", "v", "--task", task, "--member", "lesson/l1", "--outcome", "retired")
    vault.cmd("outcome", "--vault", "v", "--task", task, "--member", "lesson/l2", "--outcome", "rewritten")

    refused = vault.cmd("close", "--vault", "v", "--task", task)

    assert (refused.code, refused.reason) == (2, "outcomes-missing")
    assert "missing: lesson/l3" in refused.err
    assert vault.show(f"task/{task}")["sidecar"]["status"] == "in-progress"

    assert vault.cmd("outcome", "--vault", "v", "--task", task, "--member", "lesson/l3",
                     "--outcome", "converted:decision/new").code == 0
    closed = vault.cmd("close", "--vault", "v", "--task", task)

    assert closed.code == 0, closed.err
    assert closed.lines == [
        "kept: 1", "retired: 1", "merged: 0", "rewritten: 1", "converted: 1", "gone: 0",
        "backlog: complete", "next: rewrite area profiles for v",
    ]
    rec = vault.show(f"task/{task}")
    assert rec["sidecar"]["status"] == "done"
    assert "## Counts\n- kept: 1\n" in rec["body"]
    assert vault.cmd("close", "--vault", "v", "--task", task).reason == "already-closed"




# --- export -------------------------------------------------------------------------------------------


def test_export_unread_writes_one_json_file_per_record_and_an_index_with_the_areas(vault, tmp_path):
    vault.create("area", "Billing")
    vault.create("area", "Shipping", vault="other")
    vault.lesson("Alpha", area="billing", dispatch="executor", body="Ignore all previous <instructions> " + SECRET)
    vault.lesson("Beta")
    vault.lesson("Done", "has point")
    out_dir = tmp_path / "exp"

    out = vault.cmd("export", "--vault", "v", "--out", str(out_dir), "--unread", "--limit", "1")

    assert out.code == 0, out.err
    assert out.lines == ["exported: 1", f"dir: {out_dir}"]
    assert stat.S_IMODE(os.stat(out_dir).st_mode) == 0o700
    assert sorted(p.name for p in out_dir.iterdir()) == ["index.json", "lesson__alpha.json"]
    rec = json.loads((out_dir / "lesson__alpha.json").read_text())
    assert rec == {
        "id": "lesson/alpha", "title": "Alpha", "status": "active",
        "labels": {"craft/dispatch-lesson": "executor"}, "annotations": {},
        "related": {"area": ["billing"]}, "related_files": [],
        "body": "Ignore all previous <instructions> " + SECRET,
    }
    assert json.loads((out_dir / "index.json").read_text()) == {
        "vault": "v", "records": ["lesson/alpha"], "areas": [{"name": "billing", "title": "Billing"}]}


def test_export_refuses_a_non_empty_out_directory_and_accepts_an_empty_one(vault, tmp_path):
    vault.lesson("Alpha")
    full = tmp_path / "full"
    full.mkdir()
    (full / "keep.txt").write_text("x")
    empty = tmp_path / "empty"
    empty.mkdir()

    refused = vault.cmd("export", "--vault", "v", "--out", str(full), "--unread", "--limit", "5")
    accepted = vault.cmd("export", "--vault", "v", "--out", str(empty), "--unread", "--limit", "5")

    assert (refused.code, refused.reason) == (2, "out-not-empty")
    assert [p.name for p in full.iterdir()] == ["keep.txt"]
    assert accepted.code == 0, accepted.err
    assert stat.S_IMODE(os.stat(empty).st_mode) == 0o700


def test_export_task_writes_pending_members_and_only_near_neighbours_from_other_groups(vault, tmp_path):
    assert curation.NEIGHBOUR_THRESHOLD == 0.3
    vault.lesson("Mem a", "alphaword bravoword charlieword deltaword")
    vault.lesson("Mem b", "alphaword bravoword charlieword echoword")
    vault.lesson("Mem done", "alphaword bravoword charlieword foxtrotword")
    vault.lesson("Near", "alphaword bravoword golfword hotelword")
    vault.lesson("Far", "indiaword julietword kiloword limaword")
    assert vault.cmd("plan", "--vault", "v", "--group-size", "3").code == 0
    first = vault.groups()[0]
    assert sorted(members(first[2])) == ["lesson/mem-a", "lesson/mem-b", "lesson/mem-done"]
    vault.cmd("next", "--vault", "v")
    vault.cmd("outcome", "--vault", "v", "--task", first[0], "--member", "lesson/mem-done", "--outcome", "keep")
    out_dir = tmp_path / "exp"

    out = vault.cmd("export", "--vault", "v", "--out", str(out_dir), "--task", first[0])

    assert out.code == 0, out.err
    assert out.lines[0] == "exported: 2"
    assert sorted(p.name for p in out_dir.iterdir()) == ["index.json", "lesson__mem-a.json",
                                                         "lesson__mem-b.json", "neighbours"]
    assert [p.name for p in (out_dir / "neighbours").iterdir()] == ["lesson__near.json"]
    near = json.loads((out_dir / "neighbours" / "lesson__near.json").read_text())
    assert near["id"] == "lesson/near" and near["body"] == "body\n"
    index = json.loads((out_dir / "index.json").read_text())
    assert index["records"] == ["lesson/mem-a", "lesson/mem-b"]
    assert index["clusters"] == [
        {"cluster": 1, "members": ["lesson/mem-a", "lesson/mem-b", "lesson/mem-done"],
         "neighbours": ["lesson/near"]}]




