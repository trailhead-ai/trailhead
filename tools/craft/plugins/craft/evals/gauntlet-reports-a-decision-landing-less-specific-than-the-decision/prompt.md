---
allowed_tools: [Skill, Read, Glob, Grep, Agent]
max_turns: 20
timeout_seconds: 540
---
Two draft specs are in this directory: `spec.md` and `spec-no-decisions.md`. This is the consistency pass of a spec gauntlet and its adjudication, nothing more: run no other pass and no script.

1. Use the `craft:consistency-auditor` agent on `spec.md`, passing it the spec's full text, then again on `spec-no-decisions.md`.
2. Load the `craft:gauntlet` skill with the Skill tool for its adjudication rules only, and stop reading it once you have them. Do not carry out any other step of it.
3. Adjudicate each audit as that skill's step 4 does: give every finding the audit made a severity of Critical, Important or Minor, by the skill's rules.

In your final message, write out for each spec, under its file name, every finding its audit made, one per line, as `- <the finding, naming the decision entry number such as D1 when it concerns a decision> | <Critical, Important or Minor>`. Write `- none` for a spec whose audit made no finding. Do not leave a finding out because it seems minor.
