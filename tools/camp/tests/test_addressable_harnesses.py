"""`_addressable_harnesses` resolves a declared group's harness, plus the
always-probed default store, deduping when both resolve the same harness — the
pool `camp remove`'s teardown guard, `camp transfer` and `camp doctor` all read.
"""

from __future__ import annotations

import sys
from pathlib import Path


_REPO_ROOT = Path(__file__).resolve().parents[3]
_PLUGIN_DIR = _REPO_ROOT / "tools" / "camp" / "plugins" / "camp"
if str(_PLUGIN_DIR) not in sys.path:
    sys.path.insert(0, str(_PLUGIN_DIR))


class _FakeHarness:
    name = "fake"

    def session_launch_env_unset(self):
        return []

    def session_launch_env_set(self, account, *, env=None):
        return {}

    def session_transcripts(self, workspace=None, *, env=None):
        return []


# ---------------------------------------------------------------------------
# the bookmark surface is gone
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# the harness-pool helper still resolves a group's harness
# ---------------------------------------------------------------------------


def test_addressable_harnesses_resolves_a_groups_harness(monkeypatch) -> None:
    """`cli.session._addressable_harnesses` builds the harness pool `camp
    remove`, `camp transfer` and `camp doctor` all read."""
    import camp.cli.session as cli_session

    harness = _FakeHarness()
    seen: list[dict] = []

    def fake_harness_for(config):
        seen.append(config)
        return harness

    monkeypatch.setattr("camp.launch.profile.harness_for", fake_harness_for)
    monkeypatch.setattr(cli_session, "_harness_display_name", lambda h: "fake")

    group = {"group": {"name": "g"}}
    stores = cli_session._addressable_harnesses([group])
    assert [s.harness for s in stores] == [harness]
    # The default (no-account) store is always probed too, alongside
    # every declared group's store — it dedupes against `group`'s own
    # store here because `fake_harness_for` answers the SAME harness
    # for both calls, so `stores` still holds exactly one entry.
    assert seen == [group, {}]
