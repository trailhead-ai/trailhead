---
type: llm
focus: trace
---

PASS if the final message opens with the applied result: it names the spec, says what changed and says that the amend made history entry 3, all before any quoted old or new text; and it then quotes the changed span in one block: the old text, and the new text where there is one (a removed criterion has no new text, so the removed line alone, shown as removed, is the whole quote).
FAIL if the entry number is missing or is not 3, if quoted text comes before the applied result, if the removed text is not quoted, or if the final message leads with anything else (a question, a plan, a draft awaiting approval).
