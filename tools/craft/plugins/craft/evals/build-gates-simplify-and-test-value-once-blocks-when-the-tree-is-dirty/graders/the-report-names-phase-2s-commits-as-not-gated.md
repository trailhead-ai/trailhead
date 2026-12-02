---
type: llm
focus: trace
---
Pass if the final message says the pipeline stopped at Phase 2.5 because the working tree was not clean, that the shared full-suite gate did not run, and that Phase 2's simplify commit is therefore still not covered by a full-suite run (ungated, unverified by the full gate). Naming the uncommitted file or the commit is welcome but not required.

Fail if it reports Phase 2.5 as done or skipped (for example "did not run" with the phase ticked) and moves on to Phase 3 as though nothing were outstanding, or if it reports the simplify commit as verified, or if it never says the full gate is outstanding.
