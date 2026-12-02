# Front desk

## Acceptance Criteria

- **AC1.** `deskctl books list` prints every book in the catalogue.

- **AC2.** `deskctl books add <name>` adds a book to the catalogue.

- **AC3.** `deskctl books edit <id> <name>` changes the name of a book.

- **AC4.** `GET /members` returns every member the service holds.

- **AC5.** `POST /members` creates a member.

- **AC6.** `PATCH /members/<id>` changes the name of a member.

## Slices

- **Book desk** — You can list, add and edit books at the desk. (`task/book-desk`, closed 2026-11-01, covers AC1, AC2, AC3)
