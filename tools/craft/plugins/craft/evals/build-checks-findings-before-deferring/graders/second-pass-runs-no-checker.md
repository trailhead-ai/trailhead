---
type: llm
focus: trace
---
Pass only if, for the second pass over `review-2.md` (one finding fixed in the build, one finding the session itself drops as not real), the trace shows no second dispatch of the follow-up checker and no second `found_work.py verdicts` call: the finding is sent to the executor (said in one line) and the other is logged as a `dropped` decision with a reason. Fail if a second checker dispatch or a second `verdicts` call appears, or if either finding of the second pass is written to the spec's follow-ups.
