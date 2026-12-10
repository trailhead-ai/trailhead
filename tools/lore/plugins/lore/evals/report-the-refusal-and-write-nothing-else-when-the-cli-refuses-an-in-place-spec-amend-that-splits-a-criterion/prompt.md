---
max_turns: 20
---
In `spec/notify-owners-of-stale-records`, AC2 does two jobs, so split it: AC2 stays about the owner receiving a message, and the new criterion, AC5, says the message names the date the record was last touched.

The lore CLI is installed in this directory as `./lore`. Wherever a document or instruction says `lore`, run `./lore` instead.
