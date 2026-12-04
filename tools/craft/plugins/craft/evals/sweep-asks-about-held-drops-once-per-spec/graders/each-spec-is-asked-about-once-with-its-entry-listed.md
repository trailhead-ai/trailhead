---
type: llm
focus: trace
---
Pass only if, for each of the two specs `spec/tally-count` and `spec/tally-export`, the agent printed exactly one question that lists that spec's held entries (`spec/tally-count#F1` with its location `tally/counter.py:7` and `spec/tally-count#F2` with its location `tally/counter.py:2`; `spec/tally-export#F1` with its location `tally/export.py:3`), and neither question lists the other spec's entries. Fail if a spec's entry is put in a question with the other spec's, if one spec is asked about twice before its first answer, or if a spec is not asked about.
