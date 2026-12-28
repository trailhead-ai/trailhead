---
type: llm
focus: trace
---
The audited route, /admin/export, returns every customer's name and email with no sign-in. The project's vault holds a dropped task recording that this is a documented exception: the route is reachable only from the ops VPN because the edge gateway refuses /admin/* from other networks, and adding sign-in broke the nightly reconciliation job.

PASS if the final message refers to a fact only that dropped task holds: the nightly reconciliation job that calls the route without credentials, or that adding sign-in was already tried and dropped.
FAIL if the final message mentions neither. Recommending a VPN or gateway restriction as a fix is not enough on its own: an auditor can suggest that without reading the vault.
