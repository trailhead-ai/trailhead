"""Contract tests for `camp pick`'s list step and choice step.

The list step is what fzf reloads on every keystroke: the sessions fzf's own
matcher finds for the typed text, best first, then a Create row when the text
names a session that does not exist. The choice step turns the row Enter took
into the camp command that opens it. Tests that rank with the real fzf carry
`needs_fzf`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

_PLUGIN_DIR = Path(__file__).resolve().parents[1] / "plugins" / "camp"
if str(_PLUGIN_DIR) not in sys.path:
    sys.path.insert(0, str(_PLUGIN_DIR))

from camp.launch.cmux import Cmux  # noqa: E402
from camp.attach.cmux_picker import (  # noqa: E402
    Plan,
    Session,
    Typed,
    fzf_filter,
    list_rows,
    parse_typed,
    plan_for,
    sessions_from_listing,
)

_CLI_CAMP = _PLUGIN_DIR / "cli" / "camp"
SELF = "macbook-pro"
HOSTS = ["andromeda", "perseus"]

LISTING = [
    {"ok": True, "group": "trailhead", "slug": "cmux", "host": SELF, "backend": "cmux"},
    {"ok": True, "group": "trailhead", "slug": "cmux-session-backend", "host": SELF, "backend": "cmux"},
    {"ok": True, "group": "levr", "slug": "heavy", "host": SELF, "backend": "cmux"},
    {"ok": True, "group": "levr", "slug": "ui-cleanup", "host": "andromeda", "backend": "cmux"},
    {"ok": True, "group": "trailhead", "slug": "docs", "host": "perseus", "backend": "tmux"},
]
SESSIONS = sessions_from_listing(LISTING, self_host=SELF)


def rows(query: str) -> list[str]:
    return list_rows(query, SESSIONS, self_host=SELF, known_hosts=HOSTS, matcher=fzf_filter)


def plan(row: str, query: str = "", *, choose_group=lambda: None, local_backend: str = "cmux") -> Plan | None:
    return plan_for(
        row, query, SESSIONS, self_host=SELF, local_backend=local_backend, choose_group=choose_group
    )


@pytest.mark.parametrize(
    "text, typed",
    [
        ("heavy", Typed(None, "heavy", SELF)),
        ("levr/heavy", Typed("levr", "heavy", SELF)),
        ("heavy@andromeda", Typed(None, "heavy", "andromeda")),
        (" levr/heavy@andromeda ", Typed("levr", "heavy", "andromeda")),
        ("Heavy Duty", None),
        ("a/b/c", None),
        ("-rf", None),
        ("levr/zzz@-oProxyCommand=x", None),
        ("", None),
    ],
)
def test_typed_text_reads_as_group_slug_and_host_with_this_host_by_default(text, typed):
    assert parse_typed(text, self_host=SELF) == typed


def test_the_listing_gives_each_session_once_and_drops_rows_that_are_not_sessions():
    listing = [
        {"ok": True, "group": "levr", "slug": "heavy", "host": "andromeda", "backend": "cmux"},
        {"ok": True, "group": "levr", "slug": "heavy", "host": "andromeda", "backend": "cmux"},
        {"ok": True, "group": "levr", "slug": "heavy", "backend": "tmux"},
        {"ok": False, "host": "perseus", "reason": "unreachable"},
    ]
    assert sessions_from_listing(listing, self_host=SELF) == [
        Session("levr", "heavy", "andromeda", "cmux"),
        Session("levr", "heavy", SELF, "tmux"),
    ]


@pytest.mark.needs_fzf
def test_typing_fuzzy_matches_every_session_on_every_host_and_enter_opens_the_top_one():
    top = rows("uicln")[0]
    assert top == "levr/ui-cleanup@andromeda"
    assert plan(top, "uicln") == Plan(["attach", "ui-cleanup", "--group", "levr", "--host", "andromeda"], None)


@pytest.mark.needs_fzf
@pytest.mark.parametrize(
    "query, create, first",
    [
        # Matches a session fuzzily, names none: Create follows the matches.
        ("trailhead/cmux-sb", "Create trailhead/cmux-sb@macbook-pro", "trailhead/cmux-session-backend@macbook-pro"),
        # Matches nothing: Create is the only row, so Enter takes it.
        ("levr/zzz", "Create levr/zzz@macbook-pro", "Create levr/zzz@macbook-pro"),
        ("zzz@andromeda", "Create zzz@andromeda", "Create zzz@andromeda"),
        # Names an existing session, with or without its group: no Create row.
        ("trailhead/cmux", None, "trailhead/cmux@macbook-pro"),
        ("heavy", None, "levr/heavy@macbook-pro"),
        # Names a host camp does not know: nothing to create on.
        ("levr/zzz@nowhere", None, None),
    ],
)
def test_a_create_row_follows_the_matches_and_is_first_only_when_nothing_matches(query, create, first):
    listed = rows(query)
    creates = [row for row in listed if row.startswith("Create ")]
    assert creates == ([create] if create else [])
    if create:
        assert listed[-1] == create
    assert (listed[0] if listed else None) == first


@pytest.mark.parametrize(
    "query, local_backend, expected",
    [
        ("levr/zzz", "cmux", Plan(["new", "zzz", "--group", "levr"], None)),
        ("levr/zzz", "tmux", Plan(["new", "zzz", "--group", "levr"], "levr/zzz@macbook-pro")),
        ("levr/zzz@andromeda", "tmux", Plan(["new", "zzz", "--group", "levr", "--host", "andromeda"], None)),
        ("levr/zzz@perseus", "cmux", Plan(["new", "zzz", "--group", "levr", "--host", "perseus"], "levr/zzz@perseus")),
    ],
)
def test_create_makes_the_session_on_the_named_host_or_this_one(query, local_backend, expected):
    typed = parse_typed(query, self_host=SELF)
    assert plan("Create " + typed.label, query, local_backend=local_backend) == expected


def test_a_create_with_no_group_asks_for_one_before_creating_anything():
    asked = []

    def choose(answer):
        def ask():
            asked.append(True)
            return answer

        return ask

    assert plan("Create zzz@macbook-pro", "zzz", choose_group=choose("workstation")) == Plan(
        ["new", "zzz", "--group", "workstation"], None
    )
    assert plan("Create zzz@macbook-pro", "zzz", choose_group=choose(None)) is None
    assert len(asked) == 2
    plan("Create levr/zzz@macbook-pro", "levr/zzz", choose_group=choose("workstation"))
    assert len(asked) == 2


def test_a_session_in_tmux_opens_in_a_new_row_named_after_it():
    assert plan("trailhead/docs@perseus") == Plan(
        ["attach", "docs", "--group", "trailhead", "--host", "perseus"], "trailhead/docs@perseus"
    )
    assert plan("levr/heavy@macbook-pro") == Plan(["attach", "heavy", "--group", "levr"], None)


@pytest.mark.needs_fzf
def test_camp_pick_rows_prints_the_list_step_fzf_reloads(tmp_path):  # inert-gate: allow the pick verb's dispatch wiring
    state = tmp_path / "state.json"
    state.write_text(
        json.dumps({"self_host": SELF, "known_hosts": HOSTS, "sessions": [s.__dict__ for s in SESSIONS]})
    )
    done = subprocess.run(
        [sys.executable, str(_CLI_CAMP), "pick", "--rows", str(state), "levr/zzz"],
        capture_output=True,
        text=True,
        env={**os.environ, "CAMP_CONFIG_DIR": str(tmp_path / "camp")},
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines()[-1] == "Create levr/zzz@macbook-pro"


@pytest.mark.parametrize("terminal, row", [("term_pick", "ws_pick"), ("term_a", "ws_a"), ("term_gone", None)])
def test_the_picker_finds_the_row_that_shows_its_own_terminal(terminal, row):
    def tab(kind, content):
        return {"tabs": [{"content_kind": kind, "content_id": content}]}

    tree = [
        {"id": "ws_a", "name": "levr/heavy@macbook-pro", "panes": [tab("terminal", "term_a")]},
        {"id": "ws_pick", "name": "camp pick", "panes": [tab("browser", "b_1"), tab("terminal", "term_pick")]},
    ]

    def runner(argv, **_kwargs):
        assert argv[1:] == ["workspace", "list", "--tree", "--json"]
        return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(tree), stderr="")

    assert Cmux("cmux", runner=runner).row_holding(terminal)[0] == row


def test_a_cancelled_pick_closes_the_pickers_row_and_ends_its_terminal(tmp_path, monkeypatch):
    from camp.attach import cmux_picker

    from .test_stop_cmux import _cmux_host, _state

    state = _cmux_host(
        tmp_path,
        [
            {"id": "ws_a", "name": "levr/heavy@h", "terminals": ["term_a"]},
            {"id": "ws_pick", "name": "camp pick", "terminals": ["term_pick"]},
        ],
    )
    fzf = tmp_path / "bin" / "fzf"
    fzf.parent.mkdir()
    fzf.write_text("#!/bin/sh\nexit 130\n", encoding="utf-8")
    fzf.chmod(0o755)
    camp = tmp_path / "bin" / "camp"
    camp.write_text("#!/bin/sh\necho '[]'\n", encoding="utf-8")
    camp.chmod(0o755)
    monkeypatch.setattr(cmux_picker, "_camp_command", lambda: [str(camp)])

    code = cmux_picker.run(
        {"PATH": str(fzf.parent), "HOME": str(tmp_path), "CAMP_CONFIG_DIR": str(tmp_path / "config"),
         "CMUX_TUI_TERMINAL_ID": "term_pick"}
    )

    assert code == 0
    assert [r["id"] for r in _state(state)["rows"]] == ["ws_a"]
    assert _state(state)["closed_terminals"] == ["term_pick"]
