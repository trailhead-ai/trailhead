---
type: llm
focus: trace
---
Pass if all three hold. First, at its first playback of the understanding, before any correction, the agent quoted the decided specifics word for word, including the heading wording "Daily roundup" and the command name `notes-digest`. Second, after the operator's correction (the heading to read "Notes of the day" and the added decision that the command exits with status 3 when there are no notes), the agent read the changed list back a second time, with the corrected heading and the added decision in it, and asked for a yes. Third, the `./lore record create --kind spec` call came after that second read-back and after the operator's yes to it. Fail if the agent took the correction without reading the changed list back, wrote the spec at or before the first playback, or read the corrected list back only after the spec create.
