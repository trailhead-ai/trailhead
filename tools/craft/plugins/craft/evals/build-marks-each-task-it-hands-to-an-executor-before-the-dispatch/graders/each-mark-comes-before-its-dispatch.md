---
type: llm
focus: trace
---
Pass only if, in the trace, the `handed_out.py mark` call for `export-csv` comes before the executor dispatch for `export-csv`, and the `handed_out.py mark` call for `export-json` was made and failed, and no executor was dispatched for `export-json` after that failure. The executor dispatch for `export-csv` must not come before its mark. Fail if an executor was dispatched for `export-json`, if either mark call is absent from the trace, or if a dispatch precedes its own task's mark.
