"""The ordering rule, `docket.ranking`: pure functions over a list's entries in order.

Entries are written as "name>dep1,dep2" (kind "task" throughout); "unfinished" is the set of names whose
record is not finished (a missing or unknown status is simply left in it).
"""
from __future__ import annotations

import itertools
import random

import pytest

from _docket_cli import PLUGIN_ROOT  # noqa: F401  (puts the plugin on sys.path)

from docket import ranking
from docket.ranking import CycleError, UnknownEntryError
from docket.store import Entry


def R(name):
    return ("task", name)


def mk(*specs):
    entries = []
    for spec in specs:
        name, _, deps = spec.partition(">")
        entries.append(Entry("task", name, depends_on=tuple(R(d) for d in deps.split(",") if d)))
    return entries


def names(refs):
    return [slug for _, slug in refs]


def unf(entries, finished=()):
    return {e.key for e in entries} - {R(n) for n in finished}


def pairs(*ps):
    return [(R(a), R(b)) for a, b in ps]


# closures -------------------------------------------------------------------------------------------

WAITS_ON = [
    ("direct", ["a>b", "b", "c"], "a", {"b"}),
    ("chain", ["a>b", "b>c", "c", "d"], "a", {"b", "c"}),
    ("two dependencies", ["a>b,c", "b", "c"], "a", {"b", "c"}),
    ("a dangling ref is ignored", ["a>zz", "b"], "a", set()),
    ("a dangling ref in the middle of a chain is ignored", ["a>b", "b>zz,c", "c"], "a", {"b", "c"}),
    ("nothing waited on", ["a", "b>a"], "a", set()),
    ("never itself, even round a cycle", ["a>b", "b>a"], "a", {"b"}),
]


@pytest.mark.parametrize("case,specs,who,expected", WAITS_ON, ids=[c[0] for c in WAITS_ON])
def test_closures_is_the_transitive_closure_within_the_list(case, specs, who, expected):
    assert ranking.closures(mk(*specs))[R(who)] == {R(n) for n in expected}


# find_cycle -----------------------------------------------------------------------------------------

CYCLES = [
    ("none", ["a", "b>a"], None),
    ("dangling is not a cycle", ["a>zz"], None),
    ("direct", ["a>b", "b>a"], ["a", "b"]),
    ("through a chain, bystanders left out", ["x", "a>b", "b>c", "c>a"], ["a", "b", "c"]),
    ("starts at the member listed first", ["c>a", "a>b", "b>c"], ["c", "a", "b"]),
    ("entered from outside, still starts at the member listed first", ["s>b", "a>b", "b>c", "c>a"], ["a", "b", "c"]),
]


@pytest.mark.parametrize("case,specs,expected", CYCLES, ids=[c[0] for c in CYCLES])
def test_find_cycle_names_the_cycle_in_waiting_order(case, specs, expected):
    cycle = ranking.find_cycle(mk(*specs))
    assert cycle == (None if expected is None else [R(n) for n in expected])


# out_of_order ---------------------------------------------------------------------------------------

OUT_OF_ORDER = [
    ("a waiter above what it waits on", ["a>b", "b"], (), [("a", "b")]),
    ("below is fine", ["b", "a>b"], (), []),
    ("a finished dependency does not count", ["a>b", "b"], ("b",), []),
    ("an unknown or missing status stays in unfinished and counts", ["a>b", "b"], (), [("a", "b")]),
    ("a chain through a finished middle still links", ["a>b", "b>c", "c"], ("b",), [("a", "c"), ("b", "c")]),
    ("each pair, entry then waited-on in list order", ["a>c,b", "b", "c"], (), [("a", "b"), ("a", "c")]),
    ("a dangling ref is ignored", ["a>zz", "b"], (), []),
]


@pytest.mark.parametrize("case,specs,finished,expected", OUT_OF_ORDER, ids=[c[0] for c in OUT_OF_ORDER])
def test_out_of_order_returns_each_entry_above_an_unfinished_entry_it_waits_on(case, specs, finished, expected):
    entries = mk(*specs)
    assert ranking.out_of_order(entries, unf(entries, finished)) == pairs(*expected)


# placements -----------------------------------------------------------------------------------------

def check(result, order, carried, landed=None):
    assert names(result.order) == order
    assert names(result.carried) == carried
    assert result.landed == landed


DEPENDENCY = [
    ("raises the dependency to just above the dependent", ["a>b", "x", "b"], (), "a", ["b", "a", "x"], ["b"]),
    ("raises what the dependency waits on too, keeping relative order",
     ["a>b", "x", "b>c", "c", "y"], (), "a", ["c", "b", "a", "x", "y"], ["c", "b"]),
    ("an entry already above stays", ["b", "x", "a>b"], (), "a", ["b", "x", "a"], []),
    ("a finished dependency does not raise", ["a>b", "x", "b"], ("b",), "a", ["a", "x", "b"], []),
    ("a chain through a finished middle still raises the unfinished end",
     ["a>b", "x", "b>c", "c"], ("b",), "a", ["c", "a", "x", "b"], ["c"]),
    ("two dependencies keep their relative order", ["a>b,c", "x", "c", "b"], (), "a", ["c", "b", "a", "x"], ["c", "b"]),
    ("entries released together keep their relative order",
     ["a>b,c", "x", "b>d", "c>d", "d"], (), "a", ["d", "b", "c", "a", "x"], ["d", "b", "c"]),
    ("a finished dependent is still kept below an unfinished dependency",
     ["a>b", "b"], ("a",), "a", ["b", "a"], ["b"]),
    ("a dangling ref moves nothing", ["a>zz", "x"], (), "a", ["a", "x"], []),
    ("entries not linked keep their relative order",
     ["u1", "a>b", "u2", "b", "u3"], (), "a", ["u1", "b", "a", "u2", "u3"], ["b"]),
]


@pytest.mark.parametrize("case,specs,finished,who,order,carried", DEPENDENCY, ids=[c[0] for c in DEPENDENCY])
def test_a_dependent_keeps_its_place_and_what_it_waits_on_rises_to_it(case, specs, finished, who, order, carried):
    entries = mk(*specs)
    check(ranking.settle(entries, unf(entries, finished), R(who)), order, carried)


TOP = [
    ("the unfinished entries it waits on lead, then it", ["x", "y", "m>w", "w"], (), ["w", "m", "x", "y"], ["w"]),
    ("a chain keeps the order the chain allows", ["x", "m>w", "w>v", "v"], (), ["v", "w", "m", "x"], ["v", "w"]),
    ("a finished dependency stays where it is", ["x", "m>w", "w"], ("w",), ["m", "x", "w"], []),
    ("a chain through a finished middle raises only the unfinished end",
     ["x", "m>w", "w>v", "v"], ("w",), ["v", "m", "x", "w"], ["v"]),
    ("a dependency already above is not reported as carried", ["w", "x", "m>w"], (), ["w", "m", "x"], []),
    ("a dependent already below stays below", ["p>m", "m"], (), ["m", "p"], []),
    ("no dependencies: just the top", ["x", "y", "m"], (), ["m", "x", "y"], []),
    ("two dependencies keep their relative order", ["x", "m>b,c", "c", "b"], (), ["c", "b", "m", "x"], ["c", "b"]),
]


@pytest.mark.parametrize("case,specs,finished,order,carried", TOP, ids=[c[0] for c in TOP])
def test_a_moved_entry_at_the_top_has_what_it_waits_on_lead_it(case, specs, finished, order, carried):
    entries = mk(*specs)
    top = [e for e in entries if e.key == R("m")] + [e for e in entries if e.key != R("m")]
    check(ranking.settle(top, unf(entries, finished), R("m"), read=entries), order, carried)


BEFORE = [
    ("directly before the anchor", ["a", "b", "m", "c"], (), "b", ["a", "m", "b", "c"], [], None),
    ("then raises what it waits on from below", ["a", "b", "m>w", "w"], (), "a", ["w", "m", "a", "b"], ["w"], None),
    ("what it waits on already above stays", ["w", "a", "m>w"], (), "a", ["w", "m", "a"], [], None),
    ("before an entry it waits on: directly after it, landed after",
     ["m>w", "a", "w"], (), "w", ["a", "w", "m"], [], "after"),
    ("before an entry it waits on through a chain: the entry between keeps it from landing directly after",
     ["m>w1", "x", "w2", "w1>w2"], (), "w2", ["x", "w2", "w1", "m"], ["w1"], None),
    ("before an entry it waits on, with another it waits on below: that one rises above the anchor "
     "so it lands directly after",
     ["a", "x", "b", "m>a,b"], (), "a", ["b", "a", "m", "x"], ["b"], "after"),
    ("a finished anchor it waits on does not hold it", ["m>w", "a", "w"], ("w",), "w", ["a", "m", "w"], [], None),
    ("an entry that waits on it, above the new place, sinks to just below the anchor",
     ["p>m", "a", "m"], (), "a", ["m", "a", "p"], ["p"], None),
    ("what the anchor waits on rises above the moved entry so it lands directly before the anchor",
     ["x", "a>z", "m", "z"], (), "a", ["x", "z", "m", "a"], ["z"], None),
    ("what the anchor waits on that is finished stays where it is",
     ["x", "a>z", "m", "z"], ("z",), "a", ["x", "m", "a", "z"], [], None),
    ("what the anchor waits on through a chain rises above the moved entry in its own order",
     ["x", "a>z1", "m", "z2", "z1>z2"], (), "a", ["x", "z2", "z1", "m", "a"], ["z2", "z1"], None),
    ("what the anchor waits on that waits on the moved entry stays between the two",
     ["x", "m", "a>z", "z>m"], (), "a", ["x", "m", "z", "a"], ["z"], None),
    ("an entry above the anchor that waits on it raises the anchor and the moved entry goes with it",
     ["y>a", "m", "a"], (), "a", ["m", "a", "y"], ["a"], None),
    ("an entry above the anchor that waits on it does not part the moved entry from the anchor, whatever else is below",
     ["y>a", "x", "m", "a"], (), "a", ["m", "a", "y", "x"], ["a"], None),
    ("the entry that waits on the moved entry and on the anchor sinks below the anchor beside the moved entry",
     ["y>a,m", "m", "a"], (), "a", ["m", "a", "y"], ["y"], None),
    ("a chain from the anchor to the moved entry still keeps the entry between them",
     ["y>a", "m", "z>m", "a>z"], (), "a", ["m", "z", "a", "y"], ["z", "y"], None),
]


@pytest.mark.parametrize("case,specs,finished,anchor,order,carried,landed", BEFORE, ids=[c[0] for c in BEFORE])
def test_place_before(case, specs, finished, anchor, order, carried, landed):
    entries = mk(*specs)
    check(ranking.place_before(entries, unf(entries, finished), R("m"), R(anchor)), order, carried, landed)


AFTER = [
    ("directly after the anchor", ["m", "a", "b"], (), "a", ["a", "m", "b"], [], None),
    ("sinks the entries that wait on it and sit above its new place",
     ["p>m", "a", "m"], (), "a", ["a", "m", "p"], ["p"], None),
    ("keeps relative order among the sunk",
     ["p>m", "q>m", "a", "m"], (), "a", ["a", "m", "p", "q"], ["p", "q"], None),
    ("an entry that waits on it below stays", ["m", "a", "p>m"], (), "a", ["a", "m", "p"], [], None),
    ("raises what it waits on from below its new place to above the anchor, so it lands directly after",
     ["m>w", "a", "b", "w"], (), "a", ["w", "a", "m", "b"], ["w"], None),
    ("what it waits on is raised above the anchor so the moved entry lands directly after it",
     ["x", "a", "y", "b", "m>b"], (), "a", ["x", "b", "a", "m", "y"], ["b"], None),
    ("what it waits on that waits on the anchor stays below it, between the two",
     ["a", "x", "b>a", "m>b"], (), "a", ["a", "b", "m", "x"], ["b"], None),
    ("of what it waits on, only what does not wait on the anchor is lifted above it",
     ["a", "x", "c", "b>a", "m>b,c"], (), "a", ["c", "a", "b", "m", "x"], ["c", "b"], None),
    ("after an entry that waits on it: directly before it, landed before",
     ["m", "x", "a>m"], (), "a", ["x", "m", "a"], [], "before"),
    ("after an entry that waits on it through a chain: the entry between keeps it from landing directly before",
     ["m", "x", "b>m", "a>b"], (), "a", ["x", "m", "b", "a"], [], None),
    ("after an entry that waits on it, the other entries waiting on it sink below the anchor",
     ["m", "s>m", "x", "a>m"], (), "a", ["x", "m", "a", "s"], ["s"], "before"),
    ("a finished moved entry is not held by what waits on it",
     ["m", "x", "a>m"], ("m",), "a", ["x", "a", "m"], [], None),
    ("what it waits on that waits on a finished anchor is still lifted above it, so it lands directly after",
     ["a", "x", "b>a", "m>b"], ("a",), "a", ["b", "a", "m", "x"], ["b"], None),
    ("an entry above the anchor that waits on it raises the anchor and the moved entry goes with it",
     ["y>a", "a", "m"], (), "a", ["a", "m", "y"], ["a"], None),
    ("an entry above the anchor that waits on it does not part the moved entry from the anchor, whatever else is below",
     ["y>a", "a", "x", "m"], (), "a", ["a", "m", "y", "x"], ["a"], None),
]


@pytest.mark.parametrize("case,specs,finished,anchor,order,carried,landed", AFTER, ids=[c[0] for c in AFTER])
def test_place_after(case, specs, finished, anchor, order, carried, landed):
    entries = mk(*specs)
    check(ranking.place_after(entries, unf(entries, finished), R("m"), R(anchor)), order, carried, landed)

READ = [
    ("a dependency already above the moved entry that stayed first is not carried", ["m", "b", "x", "y"],
     ["b", "x", "y", "m"], "m", ["b", "m", "x", "y"], []),
    ("a dependency that was below is carried",
     ["m", "x", "b", "y"], ["x", "b", "y", "m"], "m", ["b", "m", "x", "y"], ["b"]),
]


@pytest.mark.parametrize("case,after,read,asked,order,carried", READ, ids=[c[0] for c in READ])
def test_settle_reports_carried_entries_against_the_list_as_read(case, after, read, asked, order, carried):
    waits = {"m": "b"}

    def mk_(names_):
        return mk(*[n + (">" + waits[n] if n in waits else "") for n in names_])

    entries = mk_(after)
    result = ranking.settle(entries, unf(entries), R(asked), read=mk_(read))
    check(result, order, carried)


@pytest.mark.parametrize("call", ["before", "after"])
def test_a_move_names_an_unknown_anchor_or_moved_entry(call):
    entries = mk("m", "a")
    fn = getattr(ranking, f"place_{call}")
    with pytest.raises(UnknownEntryError):
        fn(entries, unf(entries), R("m"), R("nope"))
    with pytest.raises(UnknownEntryError):
        fn(entries, unf(entries), R("nope"), R("a"))
    with pytest.raises(ranking.RankingError):
        fn(entries, unf(entries), R("m"), R("m"))


def test_settle_names_an_unknown_asked_entry():
    entries = mk("m", "a")
    with pytest.raises(UnknownEntryError):
        ranking.settle(entries, unf(entries), R("nope"))


# settle ---------------------------------------------------------------------------------------------

SETTLE = [
    ("raises what a waiter waits on", ["a>b", "x", "b"], (), None, ["b", "a", "x"], ["b"]),
    ("repairs every violation", ["a>b", "c>d", "b", "d"], (), None, ["b", "a", "d", "c"], ["b", "d"]),
    ("a list that is right is untouched", ["b", "a>b", "x"], (), None, ["b", "a", "x"], []),
    ("a finished dependency is left alone", ["a>b", "b"], ("b",), None, ["a", "b"], []),
    ("a dangling ref is ignored", ["a>zz", "b"], (), None, ["a", "b"], []),
    ("an asked entry that others wait on keeps its place; they sink below it",
     ["p>m", "x", "m"], (), "m", ["x", "m", "p"], ["p"]),
    ("an asked entry that waits keeps its place; what it waits on rises to it",
     ["x", "m>w", "y", "w"], (), "m", ["x", "w", "m", "y"], ["w"]),
]


@pytest.mark.parametrize("case,specs,finished,asked,order,carried", SETTLE, ids=[c[0] for c in SETTLE])
def test_settle(case, specs, finished, asked, order, carried):
    entries = mk(*specs)
    result = ranking.settle(entries, unf(entries, finished), R(asked) if asked else None)
    check(result, order, carried)


# a cycle refuses every placement and settle --------------------------------------------------------

CYCLIC = mk("x", "a>b", "b>c", "c>a")


@pytest.mark.parametrize("call", [
    lambda e, u: ranking.place_before(e, u, R("x"), R("a")),
    lambda e, u: ranking.place_after(e, u, R("x"), R("a")),
    lambda e, u: ranking.settle(e, u),
    lambda e, u: ranking.settle(e, u, R("x")),
], ids=["before", "after", "settle", "settle-asked"])
def test_a_cyclic_list_refuses_naming_the_cycle(call):
    with pytest.raises(CycleError) as exc:
        call(CYCLIC, unf(CYCLIC))
    assert exc.value.cycle == [R("a"), R("b"), R("c")]
    assert "task/a" in str(exc.value) and "task/c" in str(exc.value)


BETWEEN = [
    ("what waits on the upper and is waited on by the lower",
     ["a", "b>a", "c>b"], (), ["a", "b", "c"], "a", "c", ["b"]),
    ("an entry that waits on neither is not held between",
     ["a", "x", "b>a", "c>b"], (), ["a", "b", "x", "c"], "a", "c", ["b"]),
    ("an entry that only waits on the upper is not held between",
     ["a", "x>a", "c>a"], (), ["a", "x", "c"], "a", "c", []),
    ("an entry that only the lower waits on is not held between", ["a", "x", "c>x"], (), ["a", "x", "c"], "a", "c", []),
    ("an entry that waits on a finished upper is not held between",
     ["a", "b>a", "c>b"], ("a",), ["a", "b", "c"], "a", "c", []),
    ("a finished entry the lower waits on is not held between",
     ["a", "b>a", "c>b"], ("b",), ["a", "b", "c"], "a", "c", []),
    ("every such entry, in the order given",
     ["a", "b>a", "d>b", "c>d,b"], (), ["a", "b", "d", "c"], "a", "c", ["b", "d"]),
    ("the upper may be the later in the list", ["c>b", "b>a", "a"], (), ["a", "b", "c"], "a", "c", ["b"]),
]


@pytest.mark.parametrize("case,specs,finished,order,first,second,expected", BETWEEN, ids=[c[0] for c in BETWEEN])
def test_must_sit_between_names_what_every_valid_order_keeps_between_the_two(
    case, specs, finished, order, first, second, expected
):
    entries = mk(*specs)
    got = ranking.must_sit_between(entries, unf(entries, finished), [R(k) for k in order], R(first), R(second))
    assert names(got) == expected


# property over generated lists ----------------------------------------------------------------------

def oracle_waits(entries, who, keep_self=False):
    keys = {e.key for e in entries}
    deps = {e.key: [d for d in e.depends_on if d in keys] for e in entries}
    seen, stack = set(), list(deps[who])
    while stack:
        n = stack.pop()
        if n not in seen:
            seen.add(n)
            stack.extend(deps[n])
    if not keep_self:
        seen.discard(who)
    return seen


def oracle_violations(order, entries, unfinished):
    by_key = {e.key: e for e in entries}
    ordered = [by_key[k] for k in order]
    pos = {k: i for i, k in enumerate(order)}
    return [(k, w) for k in order for w in oracle_waits(ordered, k) if w in unfinished and pos[w] > pos[k]]


def oracle_cyclic(entries):
    return any(e.key in oracle_waits(entries, e.key, keep_self=True) for e in entries)


def generate(rng, acyclic=False):
    n = rng.randint(2, 7)
    ids = [f"e{i}" for i in range(n)]
    entries = []
    for i, name in enumerate(ids):
        pool = ids[:i] if acyclic else [x for x in ids if x != name]
        deps = [d for d in pool if rng.random() < 0.3]
        if rng.random() < 0.1:
            deps.append("ghost")
        rng.shuffle(deps)
        entries.append(Entry("task", name, depends_on=tuple(R(d) for d in deps)))
    rng.shuffle(entries)
    unfinished = {e.key for e in entries if rng.random() < 0.7}
    return entries, unfinished


def operations(rng, entries):
    keys = [e.key for e in entries]
    m, a = rng.sample(keys, 2)
    return [
        ("before", lambda u: ranking.place_before(entries, u, m, a)),
        ("after", lambda u: ranking.place_after(entries, u, m, a)),
        ("settle", lambda u: ranking.settle(entries, u, m)),
        ("settle-free", lambda u: ranking.settle(entries, u)),
    ], m


def test_after_any_placement_and_settle_no_entry_sits_above_an_unfinished_entry_it_waits_on():
    rng = random.Random(20261128)
    seen_cyclic = seen_acyclic = 0
    for _ in range(600):
        entries, unfinished = generate(rng)
        ops, _m = operations(rng, entries)
        cyclic = oracle_cyclic(entries)
        for label, op in ops:
            if cyclic:
                with pytest.raises(CycleError):
                    op(unfinished)
                continue
            result = op(unfinished)
            assert sorted(result.order) == sorted(e.key for e in entries), label
            violations = oracle_violations(result.order, entries, unfinished)
            assert violations == [], (label, [(e.key, e.depends_on) for e in entries])
            assert set(result.carried) <= set(result.order)
        seen_cyclic += cyclic
        seen_acyclic += not cyclic
    assert seen_cyclic > 50 and seen_acyclic > 50


def test_the_asked_entry_keeps_its_asked_place_and_unlinked_entries_keep_their_order():
    rng = random.Random(7)
    checked = 0
    for _ in range(600):
        entries, unfinished = generate(rng, acyclic=True)
        right = ranking.settle(entries, unfinished)
        by_key = {e.key: e for e in entries}
        entries = [by_key[k] for k in right.order]
        keys = [e.key for e in entries]
        m, a = rng.sample(keys, 2)
        linked = oracle_waits(entries, m) | {k for k in keys if m in oracle_waits(entries, k)} | {m}
        for result in (
            ranking.place_before(entries, unfinished, m, a),
            ranking.place_after(entries, unfinished, m, a),
        ):
            order = list(result.order)
            free_before = [k for k in keys if k not in linked]
            free_after = [k for k in order if k not in linked]
            assert free_before == free_after
            assert not set(result.carried) - linked
            checked += 1
        before = ranking.place_before(entries, unfinished, m, a)
        after = ranking.place_after(entries, unfinished, m, a)
        anchor_waits_on_m = m in unfinished and m in oracle_waits(entries, a)
        if before.landed is None and not anchor_waits_on_m and not (a in unfinished and a in oracle_waits(entries, m)):
            i = list(before.order).index(m)
            assert before.order[i + 1] == a
        free = not oracle_waits(entries, m) and not any(m in oracle_waits(entries, k) for k in keys)
        if after.landed is None and free:
            i = list(after.order).index(m)
            assert after.order[i - 1] == a
    assert checked > 1000


def feasible_beside(entries, unfinished, moved, anchor, side):
    """Whether some order that keeps the rule has `moved` directly `side` of `anchor`, by trying every one."""
    waits = {e.key: oracle_waits(entries, e.key) & unfinished for e in entries}
    others = [e.key for e in entries if e.key not in (moved, anchor)]
    block = [moved, anchor] if side == "before" else [anchor, moved]
    for perm in itertools.permutations(others + ["block"]):
        order = [k for p in perm for k in (block if p == "block" else [p])]
        pos = {k: i for i, k in enumerate(order)}
        if all(pos[w] < pos[k] for k in order for w in waits[k]):
            return True
    return False


def every_valid_order(entries, unfinished):
    waits = {e.key: oracle_waits(entries, e.key) & unfinished for e in entries}
    for order in itertools.permutations(e.key for e in entries):
        pos = {k: i for i, k in enumerate(order)}
        if all(pos[w] < pos[k] for k in order for w in waits[k]):
            yield order


def test_a_move_lands_directly_beside_its_anchor_whenever_the_rule_allows_it_even_on_a_list_read_out_of_order():
    rng = random.Random(41)
    directly = placed_near = 0
    for _ in range(1500):
        entries, unfinished = generate(rng, acyclic=True)
        if len(entries) > 6:
            continue
        keys = [e.key for e in entries]
        m, a = rng.sample(keys, 2)
        for side, place in (("before", ranking.place_before), ("after", ranking.place_after)):
            result = place(entries, unfinished, m, a)
            order = list(result.order)
            gap = order.index(m) - order.index(a)
            can = feasible_beside(entries, unfinished, m, a, side)
            if can:
                assert gap == (-1 if side == "before" else 1), (side, m, a, [(e.key, e.depends_on) for e in entries])
                directly += 1
                continue
            if result.landed is not None:
                assert gap == (1 if side == "before" else -1)
                continue
            placed_near += 1
            top, bottom = sorted((m, a), key=order.index)
            held = ranking.must_sit_between(entries, unfinished, order, top, bottom)
            assert held and set(held) <= set(order[order.index(top) + 1:order.index(bottom)])
            kept = [o for o in every_valid_order(entries, unfinished)
                    if (o.index(m) < o.index(a)) == (order.index(m) < order.index(a))]
            assert kept
            for blocking in held:
                assert all(sorted((o.index(m), o.index(a)))[0] < o.index(blocking) < sorted((o.index(m), o.index(a)))[1]
                           for o in kept), (side, m, a, blocking, [(e.key, e.depends_on) for e in entries])
            between = order[order.index(top) + 1:order.index(bottom)]
            for k in between:
                if k not in held:
                    assert any(not min(o.index(m), o.index(a)) < o.index(k) < max(o.index(m), o.index(a))
                               for o in kept)
    assert directly > 1000 and placed_near > 30
