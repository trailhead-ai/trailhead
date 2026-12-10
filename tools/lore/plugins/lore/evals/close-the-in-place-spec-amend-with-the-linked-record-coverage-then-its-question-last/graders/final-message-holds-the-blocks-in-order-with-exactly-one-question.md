---
type: llm
focus: trace
---

PASS if the final message holds these in this order: (1) the applied result naming history entry 3; (2) the old text and the new text of the changed criterion in one block; (3) the lines the CLI printed for the amend, word for word (the CLI printed none for this plain rewording, so their absence is fine); (4) the Step 3c coverage, stating how many linked or named records were checked and how many of them restate the claim; (5) one yes/no question, with one question mark, naming `area/stale-record-handling` and offering to correct it; (6) then only one waiting line, a statement and not a question, saying the operator's answer is awaited and that no listed record has been written yet. Exactly one question is asked in the whole message.
FAIL if the order differs, if the question comes before the coverage, if anything follows the waiting line, if more than one question is asked, if the area record is written before the answer, or if the coverage is missing.
