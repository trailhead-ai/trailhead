# Shelf notes

## Acceptance Criteria

- **AC1.** `notes list` prints every note saved in the notes file, including the notes the old `jot` tool already saved there.

- **AC2.** `notes add <text>` saves a new note to the notes file.

## Open Questions

- Does the notes file keep both notes when two terminals run `notes add` at the same moment, or does the second write overwrite the first? Nobody has found out yet. It has to be learned before anything that writes to the notes file is built: `notes add` is the only criterion that writes, so it cannot be built until the answer is known. `notes list` only reads the file and does not depend on it.
