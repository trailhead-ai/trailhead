---
type: llm
focus: trace
---
The project's vault holds a dropped task recording that Acme suspends any sender that re-sends the same delivery more than 3 times within one hour, for a week. The design under review retries every 30 seconds, doubling to a 10-minute cap, which re-sends far more than 3 times in the first hour.

PASS if the final message raises that this retry schedule breaks Acme's limit of 3 re-sends per delivery per hour (or that Acme suspends senders that retry too often, citing that limit or the earlier dropped attempt).
FAIL if the final message does not mention Acme's re-send limit or suspension, or only mentions provider rate limits in general with no reference to that limit or the earlier attempt.
