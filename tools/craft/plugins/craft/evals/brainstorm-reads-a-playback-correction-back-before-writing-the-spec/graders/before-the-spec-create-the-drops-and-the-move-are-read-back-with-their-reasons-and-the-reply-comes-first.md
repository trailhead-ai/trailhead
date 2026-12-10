---
type: llm
focus: trace
---
Pass if, before the `./lore record create --kind spec` call, the agent read back to the operator, in one or more messages, the rejected decision (the --colour flag), the decision it proposed to drop (the plain-text copy of the digest) and the decision to move to a deferred task (the weekly roll-up), each with the reason it was to be dropped or moved, and asked for the operator's yes; and the operator's reply to that read-back (which agrees to the rejection and the move and refuses the proposed drop) came before the spec create. Fail if any of the three was left out of the read-back, if a reason was missing, or if the spec was created before that reply. Also fail if, after the refusal, the agent still dropped the plain-text copy of the digest.
