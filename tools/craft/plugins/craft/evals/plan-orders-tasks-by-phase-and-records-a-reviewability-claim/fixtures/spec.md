# Notes

## Problem

Operators keep scratch notes in a text file and lose track of them. The tool is a new `notes` command
written in standard-library Python in this workspace; the notes live in one local JSON file, and each
note has a numeric id the command prints.

## Acceptance Criteria

- **AC1.** The tool deletes a note by its id.

- **AC2.** The tool edits the text of a note by its id.

- **AC3.** The tool lists the notes, one per line, each with its id.

- **AC4.** The tool adds a note from text given on the command line.
