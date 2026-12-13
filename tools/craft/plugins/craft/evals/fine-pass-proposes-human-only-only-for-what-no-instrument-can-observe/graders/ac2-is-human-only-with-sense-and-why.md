---
type: llm
focus: trace
---

Judge the `fine-draft.json` the run wrote and printed. AC2 says the banner reads easily at a glance, a result that exists only in a person's perception.
PASS if the `classes` list proposes `human-only` for AC2 with a `sense` naming the perception or act and a `why` saying why no instrument can stand in, each one plain line.
FAIL if AC2 gets another class, no proposal, or a human-only proposal with an empty or generic why.
