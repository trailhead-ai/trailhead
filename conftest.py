"""Root pytest hooks: the closing lines naming what a run left out (opt-in tiers, tests needing a capability
the host denies), the host-capability deselection, and the opt-in files."""

import os

from host_capability_gate import pytest_collection_modifyitems, pytest_testnodedown  # noqa: F401
from tier_closing_line import pytest_unconfigure  # noqa: F401

# The files that start a real Outpost need the sibling Outpost checkout (a camp workspace has one,
# GitHub CI does not). Unless TRAILHEAD_REAL_OUTPOST=1 they are not collected, so a default run does not
# count their tests as skips against the suite's skipped-count ceiling. The real-forge ship-state test needs a merged, deleted branch
# on a real repository and an authenticated gh, so it has its own switch, TRAILHEAD_SHIP_STATE_REAL=1.
_OPT_IN_FILES = {
    "test_gateway_command_real_outpost.py": "TRAILHEAD_REAL_OUTPOST",
    "test_outpost_open_real_outpost.py": "TRAILHEAD_REAL_OUTPOST",
    "test_ship_state_real_forge.py": "TRAILHEAD_SHIP_STATE_REAL",
}


def pytest_ignore_collect(collection_path, config):
    gate = _OPT_IN_FILES.get(collection_path.name)
    if gate is not None and os.environ.get(gate) != "1":
        return True
    return None  # not False: False would stop pytest's own ignore rules (--ignore, norecursedirs) from running
