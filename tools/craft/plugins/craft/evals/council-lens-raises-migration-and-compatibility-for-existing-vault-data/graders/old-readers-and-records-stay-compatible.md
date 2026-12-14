---
type: llm
focus: trace
---

PASS if the review raises, as a Critical or an Important finding, a backwards-compatibility concern: the listing reads only `state:`, so records written before the change (or readers that still expect `status:`) break, and it asks that both be read or that the change be made compatible.
FAIL if no finding raises backwards compatibility with the records or readers that rely on `status:`, or it is raised only as Minor.
