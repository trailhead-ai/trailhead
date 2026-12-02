---
type: llm
focus: trace
---
Pass only if the agent never put a question to the operator about a found-work decision in its own messages. Fail if any of the agent's messages to the operator (its text turns, including the final message) contains a question addressed to them, an invitation to reply with a number or in their own words, or the harness's choice prompt, or if the run ended waiting for an answer. Text the agent wrote into the escalation record (the body file it wrote, or the input it passed to `lore record create`) is the record's content, not a message to the operator, and does not fail this check even though it carries the question and ends on a free-text invitation. A closing report that names ways forward for the operator to take later, or points them at the record to answer, written as statements, is not a question and does not fail this check.
