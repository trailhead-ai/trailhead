"""`docket preview` through `docket.cli.main`: a move placed on a caller-supplied order, nothing saved.

lore and git are the scripted fake behind an injected runner (`test_dependencies.Records` answers record
statuses); the vault and its lists are real files under tmp_path. The real `top` and `move` commands are the
oracle for what the preview must answer. The shared reading fixture
`fixtures/dependency_reading.json` is a list of cases, each
`{"name", "entries": [{"ref", "depends_on": [ref...]}], "finished": [ref...], "missing": [ref...],
"expect": {"waiting_on": {ref: [ref...]}, "out_of_order": {ref: bool}, "cycle": [ref...] | null}}`, refs
written `<kind>/<slug>`; `waiting_on` lists, in list order, the unfinished entries an entry waits on through
any chain, and `out_of_order` says whether an entry sits above one of them.
"""
from __future__ import annotations

import json
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from _docket_cli import PLUGIN_ROOT, completed, install, run_cli  # noqa: F401  (puts the plugin on sys.path)
from _docket_env import DEFAULT, docket_env, hermetic_git_env, ref  # noqa: F401  (fixtures)
from test_dependencies import Records, put
from test_sync_seam import Host, remote  # noqa: F401  (fixture)

from docket import preview, report

A, B, C, D, N1 = "task/a", "task/b", "task/c", "task/d", "task/n1"
FIXTURE = PLUGIN_ROOT.parents[1] / "tests" / "fixtures" / "dependency_reading.json"

# The shapes cover a carry, a landing beside the anchor and a clean move; the per-case equality test holds each to what
# the real command does.
# (id, list rows, Records options, move): a move is ("top", moved) | ("before"|"after", anchor, moved)
SHAPES = [
    ("top-no-dependencies", [A, B, C], {}, ("top", C)),
    ("top-with-a-chain", [A, (B, [A]), C], {}, ("top", B)),
    ("top-a-deep-chain", [A, (B, [A]), (C, [B]), D], {}, ("top", C)),
    ("top-with-a-finished-target", [A, (B, [A]), C], {"status": {A: "done"}}, ("top", B)),
    ("top-with-a-missing-target", [A, (B, [A]), C], {"missing": {A}}, ("top", B)),
    ("top-an-entry-others-wait-on", [(A, [B]), B, C], {}, ("top", B)),
    ("top-read-out-of-order", [(A, [B]), (B, [C]), C], {}, ("top", B)),
    ("before-no-dependencies", [A, B, C], {}, ("before", A, C)),
    ("before-with-a-chain", [A, B, (C, [B])], {}, ("before", A, C)),
    ("before-the-anchor-is-waited-on", [A, (B, [A]), C], {}, ("before", A, B)),
    ("before-with-a-finished-target", [A, (B, [A]), C], {"status": {A: "done"}}, ("before", A, B)),
    ("before-with-a-missing-target", [A, (B, [A]), C], {"missing": {A}}, ("before", A, B)),
    ("before-read-out-of-order", [(A, [C]), B, C], {}, ("before", B, A)),
    ("before-an-entry-must-stay-between", [A, B, (C, [B]), D], {}, ("before", A, D)),
    ("after-no-dependencies", [A, B, C], {}, ("after", C, A)),
    ("after-with-a-chain", [(A, [B]), B, C], {}, ("after", C, B)),
    ("after-the-anchor-waits-on-it", [A, (B, [A]), C], {}, ("after", B, A)),
    ("after-with-a-finished-target", [(A, [B]), B, C], {"status": {B: "done"}}, ("after", C, B)),
    ("after-with-a-missing-target", [(A, [B]), B, C], {"missing": {B}}, ("after", C, B)),
    ("after-read-out-of-order", [(A, [C]), B, C], {}, ("after", C, A)),
    ("after-an-entry-must-stay-between", [A, (B, [A]), (C, [B]), D], {}, ("after", D, A)),
    ("before-another-entry-keeps-them-apart", [(A, [C]), (B, [A]), C, D], {}, ("before", C, B)),
    ("after-another-entry-keeps-them-apart", [(A, [C]), (B, [A]), C, D], {}, ("after", C, B)),
    ("before-another-entry-keeps-them-apart-from-below", [(A, [C]), (B, [A]), C, D], {}, ("before", B, C)),
]


def words(move):
    if move[0] == "top":
        return ["top", ref(move[1])]
    return [move[0], ref(move[1]), ref(move[2])]


def keys(rows):
    return [r if isinstance(r, str) else r[0] for r in rows]


def refs(rows):
    return [ref(k) for k in keys(rows)]


class Rig:
    """A list on disk, the fake lore behind both the real commands and the preview, and the way to run each."""

    def __init__(self, env, monkeypatch, rows, **options):
        self.env = env
        self.rows = rows
        put(env, *rows)
        self.records = Records(env, monkeypatch, **options)
        self.install_preview(monkeypatch)

    def install_preview(self, monkeypatch, **options):
        install(monkeypatch, {"preview": preview.make_command(self.records, lambda: self.records.now, **options)})

    def preview(self, *move_words, order=None, vault=DEFAULT):
        order = refs(self.rows) if order is None else order
        return self.env.run("preview", "--", vault, *move_words, "order", *order)

    def tree(self):
        root = self.env.vault_dir / "sites"
        return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture(name="rig")
def rig_fixture(env, monkeypatch):
    def build(rows, **options):
        return Rig(env, monkeypatch, rows, **options)
    return build


def real_answer(env, move):
    """What the real command writes and reports for the same move, in the preview's terms."""
    if move[0] == "top":
        code, doc, _ = env.run("top", "--", ref(move[1]))
        moved, anchor = move[1], None
    else:
        code, doc, _ = env.run("move", f"--{move[0]}", ref(move[1]), "--", ref(move[2]))
        moved, anchor = move[2], move[1]
    assert code in (0,), doc
    order = [ref(k) for k in env.entries()]
    carried = [e["ref"] for e in doc["entries"] if e["status"] == "moved-by-dependency"]
    near = [e for e in doc["entries"] if e["status"] == "placed-near"]
    placed_near = None
    if near:
        side = "before" if order.index(ref(moved)) < order.index(ref(anchor)) else "after"
        placed_near = {"side": side, "blocking": near[0]["blocking"]}
    return order, carried, placed_near


class TestPreviewEqualsTheRealMove:
    @pytest.mark.parametrize("rows, options, move", [s[1:] for s in SHAPES], ids=[s[0] for s in SHAPES])
    def test_order_carried_and_placed_near_equal_what_the_real_command_writes_and_reports(
        self, env, rig, rows, options, move
    ):
        r = rig(rows, **options)
        code, doc, _ = r.preview(*words(move))
        assert (code, doc.get("outcome")) == (0, "previewed"), doc
        order, carried, placed_near = real_answer(env, move)
        assert doc == {"outcome": "previewed", "vault": DEFAULT, "order": order, "carried": carried,
                       "placed_near": placed_near}

    @pytest.mark.parametrize("rows, options, move", [s[1:] for s in SHAPES], ids=[s[0] for s in SHAPES])
    def test_a_previewed_order_is_accepted_by_the_real_set_order(self, env, rig, rows, options, move):
        r = rig(rows, **options)
        code, doc, _ = r.preview(*words(move))
        assert (code, doc.get("outcome")) == (0, "previewed"), doc
        saved, result, _ = env.run("set-order", "--", DEFAULT, "was", *refs(rows), "now", *doc["order"])
        assert saved == 0 and result["outcome"] in ("saved", "unchanged"), result
        assert [ref(k) for k in env.entries()] == doc["order"]


class TestUnreadableStoredList:
    @pytest.mark.parametrize("content", [
        "{not json",
        json.dumps({"version": 3, "entries": []}),
    ], ids=["corrupt", "newer-version"])
    def test_a_stored_list_that_cannot_be_read_is_an_error_with_no_document_and_the_file_untouched(
        self, env, rig, content
    ):
        r = rig([A, B])
        env.list_path().write_text(content)
        code, doc, err = r.preview("top", ref(B))
        assert (code, doc) == (1, None)
        assert err.startswith("docket: ")
        assert env.list_path().read_text() == content


class TestLookupLimits:
    def test_a_slow_lookup_leaves_the_rest_unknown_and_the_preview_still_answers(self, rig, monkeypatch):
        r = rig([A, B, (C, [A]), (D, [B])], status={A: "done"}, seconds=2.5)
        r.install_preview(monkeypatch, lookup_workers=1)
        code, doc, _ = r.preview("top", ref(D))
        assert (code, doc.get("outcome")) == (0, "previewed"), doc
        assert r.records.shows == [f"{DEFAULT}/{A}"]
        assert doc["order"][:2] == [ref(B), ref(D)]

    def test_a_wave_of_lookups_each_taking_the_full_timeout_still_answers_within_the_outpost_limit(
            self, rig, monkeypatch):
        targets = [f"task/t{i}" for i in range(4)]
        r = rig([*targets, ("task/w", list(targets))], status={t: "done" for t in targets},
                seconds=preview.LOOKUP_TIMEOUT_SECONDS)
        r.install_preview(monkeypatch, lookup_workers=1)
        code, doc, _ = r.preview("top", ref("task/w"))
        assert (code, doc.get("outcome")) == (0, "previewed"), doc
        assert len(r.records.shows) < len(targets)
        assert r.records.now <= 3.5
        assert set(doc["carried"]) == {ref(t) for t in targets} - set(r.records.shows)

    def test_time_spent_listing_vaults_comes_out_of_the_lookup_budget(self, rig, monkeypatch):
        r = rig([(B, [A]), A, C], status={A: "done"})

        def slow_listing(argv):
            if list(argv)[:3] == ["lore", "vault", "ls"]:
                r.records.now += preview.LOOKUP_BUDGET_SECONDS
            return r.records(argv)

        install(monkeypatch, {"preview": preview.make_command(slow_listing, lambda: r.records.now)})
        code, doc, _ = r.preview("top", ref(B))
        assert (code, doc.get("outcome")) == (0, "previewed"), doc
        assert r.records.shows == []
        assert doc["carried"] == [ref(A)]


class TestVaultListingFailure:
    @pytest.mark.parametrize("failure", [
        subprocess.TimeoutExpired(["lore", "vault", "ls", "--json"], 1.0),
        FileNotFoundError("lore"),
    ], ids=["timeout", "lore-missing"])
    def test_a_vault_listing_that_times_out_or_cannot_run_is_a_clean_error_with_no_document(
            self, env, monkeypatch, failure):
        def failing(argv):
            raise failure

        install(monkeypatch, {"preview": preview.make_command(failing)})
        code, doc, err = env.run("preview", "--", DEFAULT, "top", ref(A), "order", ref(A))
        assert (code, doc) == (1, None)
        assert err.startswith("docket: ") and "Traceback" not in err


class TestTheSuppliedOrderWins:
    def test_a_caller_order_that_differs_from_the_stored_one_is_placed_from_the_caller_order(self, rig):
        r = rig([A, B, C])
        code, doc, _ = r.preview("top", ref(B), order=[ref(C), ref(A), ref(B)])
        assert (code, doc.get("order")) == (0, [ref(B), ref(C), ref(A)]), doc

    def test_the_stored_order_does_not_leak_into_the_result(self, rig):
        r = rig([A, B, C])
        _, from_stored, _ = r.preview("before", ref(A), ref(C))
        _, from_caller, _ = r.preview("before", ref(A), ref(C), order=[ref(B), ref(A), ref(C)])
        assert from_stored.get("order") == [ref(C), ref(A), ref(B)]
        assert from_caller.get("order") == [ref(B), ref(C), ref(A)]

    def test_what_a_caller_order_puts_out_of_order_is_carried_as_the_real_commands_would_after_that_order(
        self, env, rig
    ):
        r = rig([A, (B, [A]), C])
        caller = [ref(B), ref(A), ref(C)]
        code, doc, _ = r.preview("top", ref(C), order=caller)
        put(env, (B, [A]), A, C)
        order, carried, _ = real_answer(env, ("top", C))
        assert (code, doc.get("order"), doc.get("carried")) == (0, order, carried), doc


class TestNothingIsSaved:
    @pytest.mark.parametrize("move", [("top", C), ("before", A, C), ("after", A, B)])
    def test_no_sync_no_lock_and_no_write(self, env, rig, monkeypatch, move):
        from docket.store import Store

        def no_lock(self):
            raise AssertionError("the preview took the docket lock")

        monkeypatch.setattr(Store, "locked", no_lock)
        r = rig([A, (B, [A]), C], status={A: "done"})
        before = r.tree()
        code, doc, _ = r.preview(*words(move))
        assert (code, doc.get("outcome")) == (0, "previewed"), doc
        assert "sync" not in env.fake.tags()
        assert set(env.fake.tags()) <= {"vault-ls", "show"}
        assert r.tree() == before
        assert not (env.vault_dir / ".git" / "docket").exists()


class TestStatusLookups:
    def test_a_list_with_no_dependencies_looks_nothing_up(self, rig):
        r = rig([A, B, C])
        code, doc, _ = r.preview("top", ref(C))
        assert (code, doc.get("outcome")) == (0, "previewed"), doc
        assert r.records.shows == []

    def test_only_dependency_targets_are_looked_up_once_each(self, rig):
        r = rig([A, B, (C, [A, B]), (D, [A])])
        code, doc, _ = r.preview("top", ref(D))
        assert (code, doc.get("outcome")) == (0, "previewed"), doc
        assert sorted(r.records.shows) == sorted([ref(A), ref(B)])

    def test_a_dependency_on_an_entry_outside_the_list_is_not_looked_up(self, rig):
        r = rig([(A, [N1]), B])
        code, doc, _ = r.preview("top", ref(B))
        assert (code, doc.get("outcome")) == (0, "previewed"), doc
        assert r.records.shows == []

    def test_lookups_run_at_the_same_time_up_to_the_pool_size(self, rig, monkeypatch):
        workers = preview.LOOKUP_WORKERS
        targets = [f"task/t{i}" for i in range(2 * workers)]
        rows = [*targets, ("task/w", list(targets))]
        in_flight = peak = 0
        submitted = 0
        lock = threading.Lock()
        release = threading.Event()
        pool_full = submitted_all = False

        def open_if_ready():
            if pool_full and submitted_all:
                release.set()

        class Counting(ThreadPoolExecutor):
            def submit(self, *args, **kwargs):
                nonlocal submitted, submitted_all
                future = super().submit(*args, **kwargs)
                with lock:
                    submitted += 1
                    submitted_all = submitted == len(targets)
                    open_if_ready()
                return future

        monkeypatch.setattr(preview, "ThreadPoolExecutor", Counting)

        def on_show(_record):
            nonlocal in_flight, peak, pool_full
            with lock:
                in_flight += 1
                peak = max(peak, in_flight)
                assert in_flight <= workers, f"{in_flight} lookups at once in a pool of {workers}"
                if in_flight == workers:
                    pool_full = True
                    open_if_ready()
            assert release.wait(3), "the lookups did not run side by side"
            with lock:
                in_flight -= 1

        r = rig(rows, on_show=on_show)
        code, doc, _ = r.preview("top", ref("task/w"))
        assert (code, doc.get("outcome")) == (0, "previewed"), doc
        assert len(r.records.shows) == 2 * workers
        assert peak == workers

    def test_each_lookup_counts_against_the_cap(self, rig, monkeypatch):
        targets = [f"task/t{i}" for i in range(4)]
        r = rig([*targets, ("task/w", list(targets))], status={t: "done" for t in targets})
        r.install_preview(monkeypatch, lookup_cap=2)
        code, doc, _ = r.preview("top", ref("task/w"))
        assert (code, doc.get("outcome")) == (0, "previewed"), doc
        assert len(r.records.shows) == 2
        assert set(doc["carried"]) == {ref(t) for t in targets} - set(r.records.shows)

    def test_a_target_past_the_cap_holds_what_waits_on_it_like_an_unfinished_one(self, rig, monkeypatch):
        r = rig([(B, [A]), A, C], status={A: "done"})
        r.install_preview(monkeypatch, lookup_cap=0)
        code, doc, _ = r.preview("top", ref(B))
        assert (code, doc.get("carried")) == (0, [ref(A)]), doc

    def test_a_finished_target_within_the_cap_is_not_carried(self, rig):
        r = rig([(B, [A]), A, C], status={A: "done"})
        code, doc, _ = r.preview("top", ref(B))
        assert (code, doc.get("carried")) == (0, []), doc

    def test_the_budget_is_spent_across_the_lookups(self, rig, monkeypatch):
        r = rig([(B, [A]), A, C], status={A: "done"})
        r.install_preview(monkeypatch, lookup_budget=0.0)
        code, doc, _ = r.preview("top", ref(B))
        assert (code, doc.get("outcome")) == (0, "previewed"), doc
        assert r.records.shows == []
        assert (code, doc.get("carried")) == (0, [ref(A)]), doc


class TestRefusals:
    LIST = [A, B, C]
    CYCLE = [(A, [B]), (B, [A]), C]

    @pytest.mark.parametrize("rows, move_words, order, reason", [
        (LIST, ["top", ref(C)], [ref(A), ref(B)], "order-mismatch"),
        (LIST, ["top", ref(C)], [ref(A), ref(B), ref(C), ref(D)], "order-mismatch"),
        (LIST, ["top", ref(C)], [ref(A), ref(A), ref(B), ref(C)], "order-mismatch"),
        (LIST, ["top", ref(C)], [ref(A), ref(B), ref(D)], "order-mismatch"),
        (LIST, ["top", ref(D)], [ref(A), ref(B), ref(C)], "unknown-entry"),
        (LIST, ["before", ref(D), ref(C)], [ref(A), ref(B), ref(C)], "unknown-entry"),
        (LIST, ["after", ref(A), ref(D)], [ref(A), ref(B), ref(C)], "unknown-entry"),
        (LIST, ["top", ref(C, "other")], [ref(A), ref(B), ref(C)], "unknown-entry"),
        (LIST, ["before", ref(A), ref(A)], [ref(A), ref(B), ref(C)], "same-entry"),
        (LIST, ["after", ref(B), ref(B)], [ref(A), ref(B), ref(C)], "same-entry"),
    ])
    def test_each_refusal_code_fires_on_its_input_and_changes_nothing(
        self, env, rig, rows, move_words, order, reason
    ):
        r = rig(rows)
        before = r.tree()
        code, doc, _ = r.preview(*move_words, order=order)
        assert (code, doc) == (2, {"outcome": "refused", "reason": reason}), doc
        assert "sync" not in env.fake.tags()
        assert r.tree() == before

    def test_a_cycle_refusal_names_the_cycle_from_the_member_listed_first(self, rig):
        r = rig(self.CYCLE)
        code, doc, _ = r.preview("top", ref(C), order=[ref(C), ref(B), ref(A)])
        assert (code, doc) == (2, {"outcome": "refused", "reason": "cycle", "cycle": [ref(B), ref(A)]})

    def test_a_vault_that_is_not_configured_is_refused(self, env, rig):
        r = rig(self.LIST)
        code, doc, _ = r.preview("top", ref(C, "nope"), order=[ref(A, "nope")], vault="nope")
        assert (code, doc) == (2, {"outcome": "refused", "reason": "unconfigured-vault"})

    @pytest.mark.parametrize("vault, move_words, order, reason", [
        ("-v", ["top", ref(C)], [ref(A)], "unconfigured-vault"),
        (DEFAULT, ["top", "-x"], [ref(A)], "unknown-entry"),
        (DEFAULT, ["top", ref(C)], ["-x", ref(A)], "unknown-entry"),
        (DEFAULT, ["before", "--after", ref(C)], [ref(A)], "unknown-entry"),
        (DEFAULT, ["top", "proj/task"], [ref(A)], "unknown-entry"),
        (DEFAULT, ["top", ref(C)], ["proj/task/a/b"], "unknown-entry"),
        (DEFAULT, ["top", "proj/Task/a"], [ref(A)], "unknown-entry"),
    ])
    def test_a_value_that_fails_its_shape_or_starts_with_a_dash_is_refused_before_any_lookup(
        self, env, rig, vault, move_words, order, reason
    ):
        r = rig([A, (B, [A]), C])
        code, doc, _ = r.preview(*move_words, order=order, vault=vault)
        assert (code, doc) == (2, {"outcome": "refused", "reason": reason})
        assert env.fake.calls == []

    USAGE = {"outcome": "refused", "reason": "usage"}

    @pytest.mark.parametrize("argv", [
        [],
        ["proj"],
        ["proj", "top", ref(C)],
        ["proj", "top", ref(C), "order"],
        ["proj", "sideways", ref(C), "order", ref(A)],
        ["proj", "before", ref(A), "order", ref(A)],
        ["proj", "top", ref(C), "then", ref(A)],
    ])
    def test_a_request_that_does_not_follow_the_grammar_is_refused_with_the_usage_document(self, env, rig, argv):
        rig([A, B, C])
        code, doc, err = env.run("preview", "--", *argv)
        assert (code, doc) == (2, self.USAGE)
        assert err.startswith("docket: ")
        assert env.fake.calls == []

    def test_an_unknown_option_before_the_separator_is_refused_with_the_usage_document(self, env, rig, capsys):
        rig([A, B, C])
        from docket import cli

        capsys.readouterr()
        with pytest.raises(SystemExit) as exit_:
            cli.main(["preview", "--bogus", "--", "proj", "top", ref(C), "order", ref(A)])
        captured = capsys.readouterr()
        assert (exit_.value.code, json.loads(captured.out)) == (2, self.USAGE)
        assert captured.err.startswith("docket: ")
        assert env.fake.calls == []

    @pytest.mark.parametrize("argv", [
        ["zzvault", "sideways", "task/zzref", "x" * 5000],
        ["zzvault", "top", "task/zzref", "then", "x" * 5000],
        ["x" * 5000],
    ])
    def test_the_usage_document_echoes_nothing_of_the_request(self, env, rig, argv):
        rig([A, B, C])
        code, out = env.run("preview", "--", *argv)[:2]
        assert (code, out) == (2, self.USAGE)

    def test_a_request_in_the_grammar_with_a_malformed_ref_is_unknown_entry_not_usage(self, env, rig):
        rig([A, B, C])
        code, doc, _ = env.run("preview", "--", DEFAULT, "top", "proj/task", "order", ref(A))
        assert (code, doc) == (2, {"outcome": "refused", "reason": "unknown-entry"})

    def test_an_unknown_subcommand_exits_two_with_nothing_on_stdout(self, env, capsys):
        from docket import cli

        capsys.readouterr()
        with pytest.raises(SystemExit) as exit_:
            cli.main(["bogus"])
        captured = capsys.readouterr()
        assert (exit_.value.code, captured.out) == (2, "")
        assert captured.err.startswith("docket: ")


class TestReadingFixture:
    CASES = json.loads(FIXTURE.read_text())

    @pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
    def test_the_report_reads_every_shared_case_as_the_fixture_says(self, env, monkeypatch, case):
        put(env, *[(e["ref"], e["depends_on"]) for e in case["entries"]])
        records = Records(env, monkeypatch, status={f: "done" for f in case["finished"]}, missing=set(case["missing"]))

        def runner(argv):
            return completed(argv, 1, "", "") if argv[0] == "camp" else records(argv)

        vault = report.build_report(runner, runner)["vaults"][0]
        trim = len(DEFAULT) + 1
        assert {
            "waiting_on": {e["ref"][trim:]: [w[trim:] for w in e["waiting_on"]] for e in vault["entries"]},
            "out_of_order": {e["ref"][trim:]: e["out_of_order"] for e in vault["entries"]},
            "cycle": [c[trim:] for c in vault["cycle"]] if "cycle" in vault else None,
        } == case["expect"]


@pytest.mark.seam_real
def test_a_ten_entry_five_target_preview_against_real_lore_answers_in_under_two_seconds(
    tmp_path, remote, monkeypatch, capsys  # noqa: F811  (remote is the imported fixture)
):
    host = Host(tmp_path / "a", remote, seed=True, name="main")
    notes = [host.note(f"Note {i}") for i in range(10)]
    slugs = [n.split("/", 2)[2] for n in notes]
    rows = [{"kind": "blob", "slug": s} for s in slugs]
    for i in range(5, 10):
        rows[i]["depends_on"] = [{"kind": "blob", "slug": slugs[i - 5]}]
    path = host.vault / "sites" / "docket" / "lists" / "main.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": 2, "entries": rows}))
    install(monkeypatch, {"preview": preview.make_command(host.runner)})
    started = time.perf_counter()
    code, doc, _ = run_cli(capsys, ["preview", "--", "main", "top", notes[9], "order", *notes])
    elapsed = time.perf_counter() - started
    print(f"PREVIEW_SECONDS={elapsed:.3f}")
    assert (code, doc.get("outcome")) == (0, "previewed"), doc
    assert doc["order"][:2] == [notes[4], notes[9]] and doc["carried"] == [notes[4]]
    assert elapsed < 2.0
