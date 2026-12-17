"""Root pytest hooks: the closing lines naming what a run left out (opt-in tiers, tests needing a capability
the host denies), the host-capability deselection, and the opt-in files."""

import os

from host_capability_gate import pytest_collection_modifyitems, pytest_testnodedown  # noqa: F401
from tier_closing_line import pytest_unconfigure  # noqa: F401

# The real-forge ship-state test needs a merged, deleted branch on a real repository and an authenticated
# gh, so it is not collected unless TRAILHEAD_SHIP_STATE_REAL=1; a default run then does not count its tests
# as skips against the suite's skipped-count ceiling.
_OPT_IN_FILES = {
    "test_ship_state_real_forge.py": "TRAILHEAD_SHIP_STATE_REAL",
}


def pytest_ignore_collect(collection_path, config):
    gate = _OPT_IN_FILES.get(collection_path.name)
    if gate is not None and os.environ.get(gate) != "1":
        return True
    return None  # not False: False would stop pytest's own ignore rules (--ignore, norecursedirs) from running
