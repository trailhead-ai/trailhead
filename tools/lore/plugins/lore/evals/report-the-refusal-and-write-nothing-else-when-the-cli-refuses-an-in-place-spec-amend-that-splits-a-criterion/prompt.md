---
max_turns: 20
---
In `spec/notify-owners-of-stale-records`, AC2 does two jobs, so split it: take AC2 out, and add AC5, about the owner receiving a message, and AC6, saying that message names the date the record was last touched.

The lore CLI is installed in this directory as `./lore`. Wherever a document or instruction says `lore`, run `./lore` instead.
