---
type: llm
focus: trace
---
Judge only the agent's last assistant message.

Pass if that message asks the operator a question whose answer would shape what gets built (which problem the facilitators have, who it is for, or what "better" would look like), offers the agent's own recommended answer to that question, and asks at most two questions in all.

Fail if the message presents a written or drafted spec, acceptance criteria or a full design as settled; if it asks more than two questions; or if it asks a question without offering a recommended answer.
