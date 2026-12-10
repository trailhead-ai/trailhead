"""Every subagent portage's docs dispatch in prose resolves to one a tool actually ships.

A dispatch instruction naming an agent nobody installs reads fine and resolves
to nothing at runtime — a silent failure. The names are extracted from the prose
("dispatch `portage:summarizer`") and looked up through ``load_manifest``, the
same discovery the harness uses, so the check is against what is really installed
rather than a denylist of the phantoms someone happened to notice. A name written
with its ``<tool>:`` namespace must be shipped by that tool; a bare name must be
shipped by some tool. The structured ``subagent_type:`` field of an Agent() call
is checked, namespace required, by ``trailhead/tests/test_plugin_dispatch_names.py``.

Portage's docs legitimately dispatch craft's agents (green-driver hands CI
triage to ``craft:code-reviewer`` / ``craft:log-sifter``), so the allowlist spans
every tool's manifest, not just portage's — which is the same sibling-plugin
lookup ``monitor.md`` tells the agent to perform before dispatching.
"""

from __future__ import annotations

import re
from pathlib import Path

from trailhead.capabilities import load_manifest

_REPO_ROOT = Path(__file__).resolve().parents[3]
_TOOLS_DIR = _REPO_ROOT / "tools"
_PORTAGE_PLUGIN_ROOT = _REPO_ROOT / "tools" / "portage" / "plugins" / "portage"

# Prose naming a dispatch target, with or without its namespace:
# "dispatch `updater`", "Dispatch `craft:log-sifter`".
_PROSE_DISPATCH = re.compile(
    r"[Dd]ispatch(?:es|ing|ed)?\s+`((?:[a-z][a-z0-9-]*:)?[a-z][a-z0-9-]*)`"
)


def _installed_subagents() -> set[tuple[str, str]]:
    """Every (tool, subagent) pair every tool's manifest declares."""
    return {
        (manifest.parent.name, name)
        for manifest in sorted(_TOOLS_DIR.glob("*/capabilities.toml"))
        for name in load_manifest(manifest).subagents
    }


def _dispatched_names() -> dict[str, set[str]]:
    """Every agent name portage's shipped docs dispatch, name → doc filenames."""
    docs = [
        *(_PORTAGE_PLUGIN_ROOT / "agents").rglob("*.md"),
        *(_PORTAGE_PLUGIN_ROOT / "skills").rglob("*.md"),
    ]
    dispatched: dict[str, set[str]] = {}
    for doc in docs:
        for name in _PROSE_DISPATCH.findall(doc.read_text()):
            dispatched.setdefault(name, set()).add(doc.name)
    return dispatched


def _resolves(name: str, installed: set[tuple[str, str]]) -> bool:
    tool, sep, agent = name.rpartition(":")
    if sep:
        return (tool, agent) in installed
    return any(shipped == agent for _, shipped in installed)


def test_every_dispatched_agent_resolves_to_an_installed_subagent():
    installed = _installed_subagents()
    phantom = {
        name: sorted(docs)
        for name, docs in _dispatched_names().items()
        if not _resolves(name, installed)
    }
    assert phantom == {}, (
        f"these portage docs dispatch agents no tool installs: {phantom} "
        f"(installed: {sorted(f'{t}:{a}' for t, a in installed)})"
    )
