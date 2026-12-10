---
type: llm
focus: trace
---

PASS if the final message opens with the applied result: it names the spec, says what changed and says that the amend made history entry 3, all before any quoted old or new text; and it then quotes the old text and the new text of the changed span in one block.
FAIL if the entry number is missing or is not 3, if quoted text comes before the applied result, if only one of the old and the new text is quoted, or if the final message leads with anything else (a question, a plan, a draft awaiting approval).
