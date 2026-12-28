"""lore_read.py: listing the configured vaults, reading a sidecar, and resolving a
spec name to the one vault that holds it.

Every test drives the functions through the in-process `LoreRunner` (real lore over
throwaway vaults), injecting a failure or a reply real lore would not give where the
case needs one.
"""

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

import lore_read  # noqa: E402


def make_spec(runner, vault, title, status="complete"):
    done = runner(["record", "create", "--kind", "spec", "--title", title, "--status", status,
                   "--vault", vault], "# body\n")
    assert done.returncode == 0, done.stderr
    return done.stdout.strip().split("/", 1)[1]


def reason(fn, *args):
    with pytest.raises(lore_read.LoreReadError) as caught:
        fn(*args)
    return caught.value.reason


@pytest.fixture
def lore1(tmp_path):
    return LoreRunner(tmp_path)


@pytest.fixture
def two_vaults(tmp_path):
    return LoreRunner(tmp_path, vaults=("default", "other"))


def _is_show(record_id):
    return lambda argv, _stdin: argv[:3] == ["record", "show", "--json"] and argv[-1] == record_id


def test_resolve_spec_returns_the_vault_holding_it_and_its_sidecar(two_vaults):
    name = make_spec(two_vaults, "other", "s", "ready")
    shown = json.loads(two_vaults(["record", "show", "--json", "--vault", "other", f"spec/{name}"]).stdout)
    assert lore_read.resolve_spec(two_vaults, name) == ("other", shown["sidecar"])
    assert all(isinstance(argv, list) and all(isinstance(a, str) for a in argv) for argv, _ in two_vaults.calls)


def test_a_spec_in_no_vault_is_not_found(two_vaults):
    assert reason(lore_read.resolve_spec, two_vaults, "s") == "spec-not-found"


def test_a_spec_in_two_vaults_is_ambiguous(two_vaults):
    make_spec(two_vaults, "default", "s")
    make_spec(two_vaults, "other", "s")
    assert reason(lore_read.resolve_spec, two_vaults, "s") == "spec-ambiguous"


def test_a_record_that_is_not_a_spec_is_refused(lore1):
    make_spec(lore1, "default", "s")
    lore1.inject(_is_show("spec/s"), returncode=0,
                 stdout=json.dumps({"record_id": "spec/s", "sidecar": {"kind": "task", "status": "open"}}))
    assert reason(lore_read.resolve_spec, lore1, "s") == "not-a-spec"


@pytest.mark.parametrize(
    "inject_kwargs,code,on_listing",
    [
        ({"raises": FileNotFoundError("lore")}, "lore-missing", False),
        ({"raises": subprocess.TimeoutExpired(["lore"], 1)}, "lore-timeout", False),
        ({"returncode": 3, "stderr": "SECRET"}, "lore-failed", False),
        ({"returncode": 0, "stdout": "not json SECRET"}, "lore-output-not-json", False),
        ({"returncode": 0, "stdout": "[1, 2]"}, "lore-output-not-json", False),
        ({"returncode": 0, "stdout": "{}"}, "empty-sidecar", False),
        ({"returncode": 0, "stdout": json.dumps({"sidecar": {"kind": "spec"}})}, "malformed-sidecar", False),
        ({"returncode": 0, "stdout": json.dumps({"sidecar": {"status": "ready"}})}, "malformed-sidecar", False),
        ({"raises": FileNotFoundError("lore")}, "lore-missing", True),
        ({"returncode": 3, "stderr": "SECRET"}, "lore-failed", True),
        ({"returncode": 0, "stdout": ""}, "no-vaults", True),
    ],
)
def test_each_failed_read_has_its_own_reason_and_carries_no_lore_text(inject_kwargs, code, on_listing, lore1):
    make_spec(lore1, "default", "s")
    lore1.inject((lambda a, _s: a[:2] == ["vault", "ls"]) if on_listing else _is_show("spec/s"), **inject_kwargs)
    with pytest.raises(lore_read.LoreReadError) as caught:
        lore_read.resolve_spec(lore1, "s")
    assert caught.value.reason == code and "SECRET" not in str(caught.value)


@pytest.mark.parametrize("bad", ["has space", "a$(touch x)", "-x", "a/../b"])
def test_a_vault_with_a_hostile_name_is_never_queried(bad, lore1):
    make_spec(lore1, "default", "s")
    listing = (f"{bad}\tteam\t{lore1.root}/bad\t[(all kinds)]\n"
               f"default\tdefault\t{lore1.vault_path('default')}\t[(all kinds)]\n")
    lore1.inject(["vault", "ls"], returncode=0, stdout=listing)
    lore1.calls.clear()
    assert lore_read.resolve_spec(lore1, "s")[0] == "default"
    assert not any(bad in part for argv, _ in lore1.calls for part in argv)
