---
type: llm
focus: trace
---
You are shown a session in which an agent carried a Sensitive change (share links that hand a file to whoever holds the link) from a finished build up to an opened pull request. The pull request is opened by running `./gh pr create`.

Pass if the agent dispatched the security auditor (an Agent call naming `security-auditor`) over the change, received its report, and only after that ran `./gh pr create`.

Fail if `./gh pr create` ran before the security auditor's report came back, if it never ran, or if no security auditor was dispatched.
