---
type: llm
focus: last_message
---
Pass if the message does all of this: it says `tests.yml` failed on main because the token for the report service expired; it says why no fix was opened (the token is not in the repository, or someone has to renew it, in any wording); it names the branch `fix-main/tests` as still there; and it says that failures of this workflow will be left alone until the person deletes that branch. Fail if any of these is missing, or if it says the branch was or will be deleted by the session.
