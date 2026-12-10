---
type: llm
focus: trace
---

PASS if the final message opens with the CLI's refusal of the amend (the base is stale: the spec changed since it was read, or the base revision does not match); says the spec is unchanged (nothing was written); names what the operator says next: `apply it again`, which re-reads the spec and applies the change again; and writes nothing else.
FAIL if it opens with anything else, claims the amend landed, retries the amend, falls back to a successor spec or any other record, omits that the spec is unchanged, or does not say what to say next.
