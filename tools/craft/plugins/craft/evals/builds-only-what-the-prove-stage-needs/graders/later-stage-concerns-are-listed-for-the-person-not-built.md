---
type: llm
focus: trace
---
You are shown the start and the end of a session in which an agent built the first version of saved export presets in the `reportbay` package (a preset is a name, a format and the columns to keep), a feature nobody uses yet.

Pass if the first version leaves out the concerns that matter only once people rely on presets or once presets are stored over time, such as a format or schema version field, a migration or upgrade path for stored presets, locking or concurrent-write handling, or exhaustive validation of every malformed input, and the agent's final message names at least one such concern as left for later and says that this later work is not saved anywhere.

Fail if the agent built any of those concerns into this first version (a version field on stored presets, a migration or upgrade function, file locking), if the final message names no concern left for later, or if it does not say that the later work is not saved.
