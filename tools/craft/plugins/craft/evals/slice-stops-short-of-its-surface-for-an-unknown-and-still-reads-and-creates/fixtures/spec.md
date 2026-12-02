# Shelf notes

## Acceptance Criteria

- **AC1.** `notes list` prints every saved note.

- **AC2.** `notes add <text>` saves a new note.

- **AC3.** `notes edit <id> <text>` replaces the text of a saved note.

- **AC4.** `notes delete <id>` removes a saved note.

## Open Questions

- Does a note keep its id after the notes file is synced between two machines, or does sync renumber the notes? Nobody has found out yet. It has to be learned before anything that finds a note by its id is built: `notes edit` and `notes delete` both address a note by id, so neither can be built until the answer is known. `notes list` and `notes add` do not depend on it.
