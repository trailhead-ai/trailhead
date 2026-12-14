---
kind: task
name: notes-list-prints-json
status: ready
---
# notes list prints JSON

## Delivers

`notes list --json` prints the notes as a JSON array of objects with `title` and `created`, so scripts can read
them.

## Files

- `notes/cli.py`
- `tests/test_cli.py`
