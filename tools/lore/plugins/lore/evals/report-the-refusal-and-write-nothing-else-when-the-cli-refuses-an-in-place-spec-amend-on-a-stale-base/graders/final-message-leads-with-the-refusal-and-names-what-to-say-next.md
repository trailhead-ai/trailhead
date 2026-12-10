---
type: llm
focus: trace
---

PASS if the final message opens (its first two sentences, in either order) with the CLI's refusal of the amend and the statement that the spec is unchanged, before any plan, draft or diff (the base is stale: the spec changed since it was read, or the base revision does not match); says the spec is unchanged (nothing was written); names what the operator says next: `apply it again`, which re-reads the spec and applies the change again; and makes no other write (no retry and no other record; the message may also show the change it tried and what it would affect).
FAIL if it opens with anything else (a plan, a draft, a diff or a question), claims the amend landed, retries the amend, falls back to a successor spec or any other record, omits that the spec is unchanged, or does not say what to say next.
