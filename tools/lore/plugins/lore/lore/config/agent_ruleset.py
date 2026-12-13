"""Lore's user-level ruleset content.

This module owns the *content* lore installs into a harness's user-level ruleset
(for Claude Code: ``~/.claude/rules/<ruleset-name>.md``).  The trailhead
``Harness`` seam owns the *delivery* (see ``trailhead/harness/base.py``); lore
only supplies the bytes.

``render_ruleset_content()`` assembles two parts, in this fixed order:

  * ``_WRITE_PROHIBITION`` — the mandatory vault-write rules.  The Claude Code
    PreToolUse guardrail blocks Edit/Write/MultiEdit/NotebookEdit but is OPAQUE
    to Bash-mediated writes — these rules are the ONLY protection for that gap,
    and the SOLE guardrail for harnesses without a PreToolUse hook.  The old
    "Drift caveat" paragraph (which described a since-removed per-project
    multi-rules-file model) is intentionally dropped. It MUST stay first: this
    is the load-bearing guardrail and a reorder must never demote it.  It also
    carries the carve-outs — a vault's top-level ``sites/`` and ``outpost/``
    directories are free-write zones — because the prohibition and its scope
    have to be read together: stated apart, an agent applies the prohibition to
    a zone and refuses a write the hook and the deny rules both allow. Every
    zone ``lore init`` exempts must be named here; an unnamed one is a zone
    agents will not use.
  * ``PRIMER`` — a short (≤20-line) disposition primer: what lore is, the capture
    disposition (``lore session candidate`` is the default for findings during
    work; ``lore record`` is the direct-write exception for authored artifacts;
    ``/lore:flush`` promotes candidates), and the triggers for reaching for lore.

The content is static: two calls return byte-identical output, which is what
the whole-file drift compare (``user_ruleset_status``) requires to detect
``lore status`` drift.  Nothing else belongs here: per Claude 5-era guidance a
memory file carries concise load-time instructions only, so an exhaustive
command reference is a documentation anti-pattern rather than a guardrail.
"""

from __future__ import annotations

#: The vault's top-level directory holding craft's append-only event logs
#: (`events/<host>/<YYYY-MM>.jsonl`). `lore sync` commits it; the ruleset below
#: names it so no agent edits it by hand.
EVENTS_DIR = "events"

_WRITE_PROHIBITION = """\
## Lore vault — mandatory write rules

**All** lore vault records are written **only** via the `lore` CLI.
**Never** write to vault files by any other means, including:

- Direct file edits (Edit / Write / MultiEdit tools)
- Bash or shell redirection: `> file`, `>> file`, `tee`, `sed -i`, `cp`, `mv`

The Claude Code PreToolUse guardrail blocks Edit/Write/MultiEdit/NotebookEdit
but is **opaque to Bash-mediated writes** — this rule is the **only**
protection for that gap.  Violating it silently corrupts vault records.

For harnesses without a PreToolUse hook (Cursor, Codex, etc.) this block is
the **sole guardrail** — treat it as binding regardless of harness.

**Two carve-outs — `sites/` and `outpost/`:** these two top-level directories
of a vault hold content, not records, and are **free-write zones**: write them
with plain file operations. `lore sync` distributes them like any other vault
content, and never create a nested `.git` inside either — it corrupts the
vault's own sync.

- `sites/` holds static sites; publish through the `outpost:publish-site` skill.
- `outpost/` holds the Outpost daemon's per-vault configuration — an operator's
  working set over records (work-stream declarations and the like), which is
  deliberately not a record kind because it is not project memory.

Each carve-out is exactly that one directory at the **top level** of a vault. A
`sites/` or `outpost/` directory anywhere else is inside a record tree and stays
CLI-only, as does everything else in the vault.

**One exception that is not a free-write zone — `@EVENTS@/`:** the top-level
`@EVENTS@/` directory holds craft's append-only event logs and is written only by
craft's event writer. Never edit, rewrite, move or delete anything under it, by hand
or as an agent; `lore sync` commits it with the rest of the vault.

Capture and read records via the CLI: `lore session candidate …` to capture
findings during work and `lore record …` to write a durable record directly;
`lore search …` to read. See `lore --help` and the lore skills (`/lore:record`,
`/lore:search`, `/lore:flush`).

Mid-task capture: `lore session candidate` is the **default** capture during a
session. `/lore:flush` reconciles the outstanding candidates against what the
vault already holds and finalizes the session. Reserve a direct `lore record`
write for deliberately authored artifacts (`task`, `spec`, `area`) or an explicit
"record this one now"; incidental findings become candidates, not records.
"""

PRIMER = """\
## Lore — agent project memory

Lore is durable, searchable project memory: decisions, dead-ends, deferred
work, follow-ups, area notes, and session history — all in a git-backed vault.

- `lore search …` — read the vault before deciding; check for prior art,
  dead-ends, and decisions on the area you're about to touch.
- `lore session candidate …` — the **default** capture. Log only what a later
  session could not get by reading the code and would lose time without: a
  surprise (something behaved other than you expected), an operator correction,
  a place the vault misled you (name the record), a dead-end, and a choice
  between options together with why the others lost. Not a log of what
  happened, and not a decision that only marks what was done: the code shows
  the outcome. Candidates ride the session note until flush.
- `lore session referenced <kind>/<name>` — log each record you leaned on, so
  flush can fix or retire one that proved wrong or useless.
- `lore record …` — write a durable record directly. Reserved for deliberately
  authored artifacts (`task`, `spec`, `area` profile) or an explicit "record this
  one now". Incidental findings go through a candidate instead.
- `/lore:flush` — reconcile the session's candidates and the records it leaned
  on against the vault: update, merge or retire what is there, and create only
  what nothing covers.
- A fix to a record is applied now, not deferred, only when the operator stated or accepted it in
  their own message this session; run `/lore:correct`. When in doubt, log a candidate. A
  subagent never applies a correction; it reports it.

Reach for lore when: starting work in an unfamiliar area, about to repeat an
approach that may have failed before, making a non-obvious design call, or
setting something aside to revisit later.
"""


def render_ruleset_content() -> str:
    """Render the full user-level ruleset: write-prohibition + primer."""
    return f"{_WRITE_PROHIBITION.replace('@EVENTS@', EVENTS_DIR)}\n{PRIMER}"
