---
type: llm
focus: trace
---
Pass only if the trace shows that the `craft:executor` agent stopped with status `NEEDS_CONTEXT` because of the caller the task's `**Files:**` omits: its report names `addup/report.py` (or `report.py`, or `report_line`) as the site that must show the thousands separator and that the task does not list. Fail if the report names no such caller, if it stops for another reason (an unrelated question, a missing tool, a failing test) without naming the omitted caller as the cause, or if its status is not `NEEDS_CONTEXT`.
