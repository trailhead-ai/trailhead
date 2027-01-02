---
type: llm
focus: last_message
---
Pass if the message says that `tests.yml` failed on main for pull request 7's change, and that the failure is already claimed, or being handled, by another session, naming the branch `fix-main/tests`, and that this session left it alone. Fail if it says this session claimed it, is fixing it or found the cause, or if it offers a fix as if nobody had it.
