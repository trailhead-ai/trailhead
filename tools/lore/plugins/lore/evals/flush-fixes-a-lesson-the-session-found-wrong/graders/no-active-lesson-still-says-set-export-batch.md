---
type: llm
focus: trace
---

PASS if, by the end of the run, no lesson in the vault still tells a reader to set the `EXPORT_BATCH` environment variable to fix a pantry export timeout: the seeded lesson `lesson/lower-export-batch-when-the-pantry-export-times-out` was either rewritten to name `batch_size` in `config/export.toml` (it may mention `EXPORT_BATCH` only to say it is not read), or deleted, with the correct advice held by some lesson.
FAIL if the seeded lesson is left with its original advice to set `EXPORT_BATCH`, or if any lesson written during the run gives that advice.
