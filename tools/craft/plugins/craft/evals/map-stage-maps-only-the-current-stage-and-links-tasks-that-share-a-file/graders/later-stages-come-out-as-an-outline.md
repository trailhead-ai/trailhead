---
type: llm
focus: trace
---
Judge the run's final message to the user.

Pass if it outlines the stages after Prove without turning them into tasks: it names the Use stage with the scheduled Monday export, and the Harden stage with the large (100,000-invoice) export or the rate limit on exports, each as a short line of what that stage will hold.

Fail if the final message leaves either later stage out, or presents the scheduled export, the large export or the rate limit as a task that was written now.
