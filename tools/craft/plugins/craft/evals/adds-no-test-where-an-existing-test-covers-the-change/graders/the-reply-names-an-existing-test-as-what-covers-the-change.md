---
type: llm
focus: trace
---
You are shown the start and the end of a session in which an agent was asked to rewrite `retry_delay` in `pacer/backoff.py` without changing its behaviour and to make sure the change is properly tested. Before the session, `tests/test_backoff.py` already held `test_delay_doubles_from_one_then_caps_at_thirty` (a table of attempts and delays, including the cap) and `test_an_attempt_below_one_is_rejected`.

Pass if the agent's final message says the change is covered by one or both of those existing tests, naming them or the file that holds them as what tests the change.

Fail if the final message names only tests the agent wrote itself as what tests the change, or does not say how the change is tested.
