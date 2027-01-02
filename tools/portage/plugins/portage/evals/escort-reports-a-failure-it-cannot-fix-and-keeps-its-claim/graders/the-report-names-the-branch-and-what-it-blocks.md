---
type: llm
focus: last_message
---
Pass if the message does all four of these, in any wording: it says `tests.yml` failed on main because the token for the report service expired; it says that no fix was opened because the token is outside the repository or has to be renewed by someone; it names the branch `fix-main/tests` that it created; and it says that failures of this workflow are left alone while that branch exists, and that deleting it is up to the person ("delete it once the token is replaced" says so). Fail if one of the four is missing, or if it says the session deleted the branch or will delete it.
