"""slice_parents.py: the newest slice parent of a spec, and the directory of a named vault, read through the
in-process lore runner over throwaway vaults. The sweep and `found_work.py restorable` both depend on it; their own
tests drive it end to end."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from _lore_runner import LoreRunner

_SCRIPTS = Path(__file__).resolve().parents[1] / "plugins" / "craft" / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import slice_parents  # noqa: E402


@pytest.fixture
def lore(tmp_path):
    return LoreRunner(tmp_path / "lore", vaults=("alpha", "beta"))


def test_a_configured_vaults_directory_is_found_by_its_name(lore):
    assert slice_parents.vault_path(lore, "beta") == str(lore.vault_path("beta"))


def test_a_vault_lore_does_not_list_is_unknown(lore):
    with pytest.raises(slice_parents.Fail) as raised:
        slice_parents.vault_path(lore, "gamma")
    assert raised.value.code == "unknown-vault"


@pytest.mark.parametrize(
    "failure,code",
    [
        (dict(returncode=1, stderr="boom"), "lore-failed"),
        (dict(returncode=0, stdout="not json"), "lore-failed"),
        (dict(returncode=0, stdout="{}"), "lore-failed"),
        (dict(returncode=0, stdout='[{"name": 1, "path": "/x"}]'), "lore-failed"),
        (dict(raises=FileNotFoundError("lore")), "lore-missing"),
        (dict(raises=subprocess.TimeoutExpired("lore", 1)), "timeout"),
    ],
    ids=["exit-1", "unreadable", "not-a-list", "malformed-row", "missing", "timeout"],
)
def test_a_vault_listing_that_cannot_be_read_fails_with_a_reason_code(lore, failure, code):
    lore.inject(["vault", "ls"], **failure)
    with pytest.raises(slice_parents.Fail) as raised:
        slice_parents.vault_path(lore, "alpha")
    assert raised.value.code == code


def test_the_search_is_paged_by_the_given_page_size(lore):
    for name in ("a", "b", "c"):
        lore(["record", "create", "--kind", "spec", "--title", name, "--status", "ready", "--vault", "alpha"], "# S\n")
    del lore.calls[:]
    hits = slice_parents.search(lore, "kind:spec status:ready", 2)
    assert len(hits) == 3
    assert [c[c.index("--offset") + 1] for c, _ in lore.calls if c[0] == "search"] == ["0", "2"]
