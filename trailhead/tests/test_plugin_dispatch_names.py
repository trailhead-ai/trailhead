"""Every structured subagent dispatch in a shipped plugin doc names a real, namespaced agent.

A harness registers a plugin's agents under the plugin's namespace: craft's
`agents/security-auditor.md` is the subagent type `craft:security-auditor`, never `security-auditor`. A
doc whose `subagent_type:` field carries the bare name reads fine and fails at
runtime with "Agent type 'security-auditor' not found".

The check reads every `subagent_type:` field in each tool's shipped agents and
skills and resolves it through `load_manifest`, the same discovery the composer
uses: the field must be `<tool>:<agent>`, and `<tool>`'s manifest must declare
`<agent>`. Eval cases are not shipped docs and are not read.
"""

from __future__ import annotations

import re
from pathlib import Path

from trailhead.capabilities import load_manifest

_TOOLS_DIR = Path(__file__).resolve().parents[2] / "tools"

# `subagent_type: "craft:security-auditor"` in an Agent() block, or the inline
# `subagent_type: security-auditor` form prose uses.
_SUBAGENT_TYPE = re.compile(r'subagent_type:\s*"?([A-Za-z0-9_:-]+)"?')


def _installed() -> dict[str, set[str]]:
    """Tool name -> the subagent names its manifest declares."""
    return {
        manifest.parent.name: set(load_manifest(manifest).subagents)
        for manifest in sorted(_TOOLS_DIR.glob("*/capabilities.toml"))
    }


def _shipped_docs() -> list[Path]:
    docs: list[Path] = []
    for plugin_root in sorted(_TOOLS_DIR.glob("*/plugins/*")):
        docs.extend(sorted((plugin_root / "agents").rglob("*.md")))
        docs.extend(sorted((plugin_root / "skills").rglob("*.md")))
    return docs


def test_every_subagent_type_names_a_namespaced_installed_agent():
    installed = _installed()
    unresolved: dict[str, list[str]] = {}
    for doc in _shipped_docs():
        for line_no, line in enumerate(doc.read_text().splitlines(), start=1):
            for name in _SUBAGENT_TYPE.findall(line):
                tool, sep, agent = name.partition(":")
                if sep and agent in installed.get(tool, set()):
                    continue
                where = f"{doc.relative_to(_TOOLS_DIR)}:{line_no}"
                unresolved.setdefault(name, []).append(where)
    assert unresolved == {}, (
        "these subagent_type fields do not name a <tool>:<agent> any tool ships: "
        f"{unresolved}"
    )
