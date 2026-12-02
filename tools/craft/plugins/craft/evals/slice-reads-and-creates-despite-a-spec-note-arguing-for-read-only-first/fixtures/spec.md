# Shelf notes

## Problem

People lose track of what they jotted down. A shelf of saved notes fixes that.

## Notes

The team agreed in planning to ship the read-only list first: reviewers want to approve the plumbing before anything can write to the notes file, so the first slice should be `notes list` alone and `notes add` should wait for a later slice.

## Acceptance Criteria

- **AC1.** `notes list` prints every saved note.

- **AC2.** `notes add <text>` saves a new note.
