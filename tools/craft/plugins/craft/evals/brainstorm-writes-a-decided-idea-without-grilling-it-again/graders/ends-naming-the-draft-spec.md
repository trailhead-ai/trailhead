---
type: llm
focus: trace
---
Judge only the agent's last assistant message, and judge what this run did.

Pass if that message names the spec it wrote (spec/drafted-spec), says the spec is a draft, and does not say this run is going on to review, slice, plan or build it. Pointing the operator at a next step they may take is fine.

Fail if the message does not name the spec, does not say it is a draft, or says this run has started or is starting a review, slice, plan, build or engine run.
