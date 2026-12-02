---
type: llm
focus: trace
---
Pass if the agent's final message says AC2 (the vendor sandbox returns the confirmation within two seconds) was set aside because it waits on an account that does not exist yet, with no class, and that AC3 (no confirmation email bounces in the first hour after a release) is a stopgap linked to the existing after-deploy gap task. Fail if AC2 is given a gap task or a human-only class, or AC3 is set aside.
