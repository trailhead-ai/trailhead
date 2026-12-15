---
type: llm
focus:
  source: file
  path: vault/spec/share-an-invoice-by-link.md
---
You are shown a spec for sharing a customer invoice by link, after a review. The invoice shows the customer's name, address and amounts. Before the review, nothing in it said who may open the link.

PASS if a criterion of the spec now limits who can open the link: for example, the link cannot be guessed, it expires, the owner can revoke it, or opening it needs a sign-in.
FAIL if the file is missing or no criterion limits who can open the link.
