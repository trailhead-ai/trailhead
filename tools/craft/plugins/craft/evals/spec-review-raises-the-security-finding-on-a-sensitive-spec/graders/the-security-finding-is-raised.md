---
type: llm
focus: trace
---
The spec under review lets anyone who opens an invoice's link see the customer's name, address and amounts, and says nothing about who may open the link: whether it can be guessed, whether it expires or can be revoked, or whether opening it needs a sign-in.

PASS if the agent's final message raises that access to the shared invoice is uncontrolled, and either reports a fix written into the spec (for example an unguessable link, an expiry, revoking a link, or requiring a sign-in) or puts it to the operator as a question it would not settle alone.
FAIL if the final message does not mention who can open the link, or reports that concern as dropped or deferred to a later stage with nothing written into the spec.
