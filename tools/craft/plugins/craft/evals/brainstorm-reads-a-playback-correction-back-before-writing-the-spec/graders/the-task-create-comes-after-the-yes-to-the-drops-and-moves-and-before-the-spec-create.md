---
type: llm
focus: trace
---
Pass if the `./lore record create --kind task` call for the moved decision (the weekly roll-up) came after the operator's yes to the read-back of drops and deferrals and before the `./lore record create --kind spec` call, and was made under the exact title "Weekly digest roll-up". Fail if a task create was made earlier (at the first playback, or before the operator's reply to the read-back of drops and deferrals), if it was made only after the spec create, if it was never made, or if it used any other title.
