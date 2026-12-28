# Lore Roadmap

Tiers capture deferred work in priority order. Tier 1 is shipped. Items within
a tier are roughly ordered by value, not necessarily by implementation order.

## Tier 1 (shipped)

Session lifecycle, five capture skills, `lore` CLI, pre-commit status guard,
vault-sync, and the research agents. See the README for the full feature list.

## Tier 2 — Decoupled rituals

Port the remaining session rituals as standalone lore skills. Each is currently
coupled to a specific project's stack; the port strips those dependencies and
makes them vault-generic.

- *(Session handoff/pickup was retired — the `shelved` session status and its
  `/lore:handoff`/`/lore:pickup` rituals are gone. Resuming a paused worktree is
  handled by **camp session-resume** (`claude -r <slug>`), which preserves the
  session id so the same session note is reused on restart.)*
- **`/lore:morning-briefing`** — synthesize what changed in the vault since the
  last session; surface `open`/`ready` and `blocked` tasks.
- **`/lore:monthly-reflection`** — periodic review: what shipped, which tasks
  have sat the longest, what patterns recur in lessons and dropped approaches.
- **`/lore:brain-review`** — quality review of a harvest candidate before
  promoting it from `harvest-pending.md` into its permanent directory.

These are lower priority because the core capture + lifecycle loop is already
functional without them.

## Tier 3 — Optional semantic search

Add an opt-in semantic-search MCP for the vault. Adopters who want
natural-language search over note bodies (beyond the keyword + Grep approach)
can spin up a local embedding index.

Design constraints:
- Must remain opt-in — lore's MCP-free baseline is a feature, not a gap.
- The MCP must be independently installable and not required for any Tier 1
  functionality.
- Local-first: no cloud embedding APIs by default; support at minimum
  `ollama` or `llama.cpp` for the embedding model.

Implementation is deferred until there is clear demand and at least one
adopter-validated use case that keyword + Grep cannot serve.
