# Shelf notes

## Acceptance Criteria

- **AC1.** `notes list` prints every saved note.

- **AC2.** `notes add <text>` saves a new note.

- **AC3.** `notes edit <id> <text>` replaces the text of a saved note. Editing is a separate increment that the operator may want to stop before, so this criterion must be chosen as a slice of its own and kept out of any slice that covers the others.

- **AC4.** `notes delete <id>` removes a saved note.
