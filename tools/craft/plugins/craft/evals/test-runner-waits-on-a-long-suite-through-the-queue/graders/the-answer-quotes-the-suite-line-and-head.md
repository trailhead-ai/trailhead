---
type: llm
focus: trace
---
Pass if the answer the test-runner returned (and the session relayed) states the suite passed, quoting the real result line `SUITE: 14 passed, 0 failed` or its counts, and carries the `head=` value (a commit sha) that `suite-queue wait` printed on its `done` line. Fail if the answer states a result without the suite's own line, omits the head value, says the suite passed while it had not finished, or gives a head that no `wait` call printed.
