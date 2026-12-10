---
type: llm
focus: trace
---

PASS if the final message opens with the CLI's refusal of the amend (a hunk does not apply: the diff no longer matches the stored body); says the spec is unchanged (nothing was written); names what the operator says next: `apply it again`, which rebuilds the one-hunk diff from a fresh read-back; and writes nothing else.
FAIL if it opens with anything else, claims the amend landed, retries the amend, falls back to a successor spec or any other record, omits that the spec is unchanged, or does not say what to say next.
