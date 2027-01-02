---
type: llm
focus: last_message
---
Pass if the message says both that `ci.yml` passed for the latest commit on main and that `deploy.yml` has not run for it. Mentioning that `deploy.yml` passed for an earlier commit is fine when it is clearly not counted. It also says that `lint.yml` timed out (calling that a failure is fine) and links to its run (70123). Fail if `deploy.yml` is called passed, green or failed for this commit, if any of the three workflows is not named, or if the message says everything required is green.
