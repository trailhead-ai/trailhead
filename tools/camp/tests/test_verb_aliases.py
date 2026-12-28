"""Test contract: verb alias machinery + canonical normalizer.

verb_taxonomy gains an alias layer (VERB_ALIASES + canonical_verb) consulted by
both dispatchers before dispatch, preserving the FIX-9 single-source-of-truth
pattern. The aliases (rm→remove, ls→list) resolve to their canonical verbs.

Contract:
- VERB_ALIASES maps the short aliases rm→remove, ls→list.
- canonical_verb normalizes an alias to its canonical verb (identity otherwise).
- Every canonical needs-group verb reaches the needs-group path from a cwd where
  no group resolves.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[3]  # trailhead root
_PLUGIN_DIR = _REPO_ROOT / "tools" / "camp" / "plugins" / "camp"
_CLI_CAMP = _PLUGIN_DIR / "cli" / "camp"

if str(_PLUGIN_DIR) not in sys.path:
    sys.path.insert(0, str(_PLUGIN_DIR))


def _run(args: list[str], *, env: dict | None = None) -> subprocess.CompletedProcess:
    """Run the real camp CLI — the consumer that actually reads these tables."""
    base_env = {**os.environ}
    if env:
        base_env.update(env)
    return subprocess.run(
        [sys.executable, str(_CLI_CAMP), *args],
        capture_output=True,
        text=True,
        env=base_env,
    )


@pytest.fixture()
def groupless_env(tmp_path: Path) -> dict[str, str]:
    """Env where no group resolves, so verb routing is what decides the outcome."""
    (tmp_path / "groups").mkdir(parents=True)
    return {"CAMP_CONFIG_DIR": str(tmp_path), "CAMP_STATE_DIR": str(tmp_path / "state")}


# ---------------------------------------------------------------------------
# VERB_ALIASES + canonical_verb
# ---------------------------------------------------------------------------


def test_canonical_verb_normalizes_aliases() -> None:
    """canonical_verb resolves an alias to its canonical verb."""
    from camp.workspace.verb_taxonomy import canonical_verb

    assert canonical_verb("rm") == "remove"
    assert canonical_verb("ls") == "list"


def test_canonical_verb_identity_for_non_aliases() -> None:
    """canonical_verb returns the verb unchanged when it is not an alias."""
    from camp.workspace.verb_taxonomy import canonical_verb

    for verb in ("new", "remove", "activate", "list", "setup", "status", "pwd", "group"):
        assert canonical_verb(verb) == verb


# ---------------------------------------------------------------------------
# NEEDS_GROUP_VERBS — canonical set
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "verb", ["new", "remove", "pwd", "activate", "setup"]
)
def test_needs_group_verb_asks_for_a_group_rather_than_erroring_as_a_slug(
    verb: str, groupless_env: dict[str, str]
) -> None:
    """Run from a cwd where no group resolves, each canonical verb must reach the
    needs-group path. The bare-slug error means the dispatcher did not recognise
    it as a verb at all — which is the failure NEEDS_GROUP_VERBS exists to
    prevent.
    """
    combined = _run([verb], env=groupless_env)
    text = (combined.stdout + combined.stderr).lower()
    assert "group" in text, f"{verb!r} did not reach the needs-group path: {text!r}"


# ---------------------------------------------------------------------------
# RESERVED — derived from the taxonomy, pinned by an explicit membership assertion
# ---------------------------------------------------------------------------


def _taxonomy_tokens() -> set[str]:
    from camp.workspace.verb_taxonomy import NEEDS_GROUP_VERBS, VERB_ALIASES

    return set(VERB_ALIASES) | set(VERB_ALIASES.values()) | set(NEEDS_GROUP_VERBS)


def test_no_reserved_token_is_dispatched_as_a_bare_slug(groupless_env) -> None:
    """RESERVED exists to stop a token being taken for a workspace slug. Run the
    real CLI on every reserved token and require that none of them reaches the
    bare-slug error — that error IS the failure the set prevents.

    Asserted through the CLI rather than over set membership, because membership
    is only a proxy: a token could be in RESERVED and still fall through if the
    dispatcher stopped consulting the set.
    """
    from camp.spine import RESERVED

    assert RESERVED, "RESERVED is empty — nothing under test"
    offenders = []
    for token in sorted(RESERVED):
        out = _run([token], env=groupless_env)
        if "bare slug dispatch is no longer supported" in (out.stdout + out.stderr):
            offenders.append(token)
    assert not offenders, (
        f"reserved tokens dispatched as bare slugs: {offenders} — RESERVED no "
        "longer protects them"
    )


def test_every_taxonomy_token_is_protected_from_bare_slug_dispatch(groupless_env) -> None:
    """The derivation cannot silently drop a taxonomy-owned token: each one, run
    through the CLI, must avoid the bare-slug error."""
    tokens = _taxonomy_tokens()
    assert tokens, "taxonomy declares no tokens — nothing under test"
    offenders = [
        t
        for t in sorted(tokens)
        if "bare slug dispatch is no longer supported"
        in (lambda r: r.stdout + r.stderr)(_run([t], env=groupless_env))
    ]
    assert not offenders, (
        f"taxonomy tokens fell through to bare-slug dispatch: {offenders} — the "
        "RESERVED derivation dropped them"
    )


def test_which_dispatches_as_a_bare_verb_like_its_meta_siblings(groupless_env) -> None:
    """`which` is a meta verb, and both its siblings answer in bare form.

    `version` and `help` each dispatch as a bare token, and `which` sits beside
    them in `_STATIC_RESERVED` under the same "Meta verbs" comment. It was
    reserved but never routed: only the `--which` FLAG had a handler, so the bare
    token fell through every branch to the bare-slug error. Membership in RESERVED
    never made the dispatcher route it.

    Asserts the answer, not merely the absence of the error — a token that
    dispatched to nothing at all would satisfy a negative check.
    """
    out = _run(["which"], env=groupless_env)
    flag = _run(["--which"], env=groupless_env)

    assert "bare slug dispatch is no longer supported" not in (out.stdout + out.stderr)
    assert out.returncode == 0, (out.stdout + out.stderr)
    assert out.stdout.strip(), "`camp which` printed nothing"
    assert out.stdout == flag.stdout, (
        "`camp which` and `camp --which` must name the same binary; got "
        f"{out.stdout!r} vs {flag.stdout!r}"
    )
