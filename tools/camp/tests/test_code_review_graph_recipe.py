"""The example config's code-review-graph task runs at activation, not at creation.

The real `code-review-graph` CLI is never invoked here — that verification stays
a manual end-to-end run (see tools/camp/scripts/e2e_code_review_graph.sh).
"""

from __future__ import annotations

import sys
from pathlib import Path

from ._helpers import camp_state_env, init_git_repo

_REPO_ROOT = Path(__file__).resolve().parents[3]  # trailhead root
_PLUGIN_DIR = _REPO_ROOT / "tools" / "camp" / "plugins" / "camp"
_GROUPS_EXAMPLE_DIR = _REPO_ROOT / "tools" / "camp" / "groups.example"

if str(_PLUGIN_DIR) not in sys.path:
    sys.path.insert(0, str(_PLUGIN_DIR))


_TASK_NAME = "code-review-graph"


# ---------------------------------------------------------------------------
# End-to-end: a workspace created from the example config runs mcp-config
#    at creation and does NOT run the reassigned code-review-graph task until
#    activation. This is the headline assertion for the whole plan — a
#    workspace creation that used to pay ~914s now pays only mcp-config's
#    sub-second copy.
# ---------------------------------------------------------------------------


def test_workspace_creation_runs_mcp_config_but_not_reassigned_tasks_until_activation(
    tmp_path: Path,
) -> None:
    import copy

    from camp.group.config import load_group
    from camp.group.manifest import read_central_manifest
    from camp.group.resolve import central_state_dir
    from camp.provision.activation import run_activate_tasks_in_background
    from camp.provision.reconcile import reconcile_worktree

    cfg = load_group(_GROUPS_EXAMPLE_DIR / "trailhead.toml")
    trailhead_member = copy.deepcopy(
        next(m for m in cfg["members"] if m["name"] == "trailhead")
    )

    repo = tmp_path / "trailhead"
    init_git_repo(repo, origin=True)
    trailhead_member["repo_root"] = str(repo)
    trailhead_member["base"] = "origin/main"

    group = {
        "group": {"name": "e2ereassigng"},
        "members": [trailhead_member],
        "branch_pattern": "worktree-{slug}",
    }
    env = camp_state_env(tmp_path)

    # Creation: only the provision-phase mcp-config task runs.
    reconcile_worktree(group, "s", env=env)

    mpath = central_state_dir("e2ereassigng", env=env) / "worktrees" / "s" / "manifest.json"
    entry = read_central_manifest(mpath)["members"][0]
    assert entry["tasks"]["mcp-config"]["state"] == "ok"
    assert _TASK_NAME not in entry["tasks"], (
        "code-review-graph must not run at workspace creation now that it is "
        "an activate-phase task"
    )

    # Activation: the reassigned task now runs.
    run_activate_tasks_in_background(group, "s", "trailhead", env=env)

    entry = read_central_manifest(mpath)["members"][0]
    assert _TASK_NAME in entry["tasks"], (
        "code-review-graph must run once the member is activated"
    )
