# Ticket queue

## Problem

Support tickets are one entity with two entry points, and each entry point serves a different consumer who never needs the other. Support staff work the queue at their terminals with the `deskq tickets` command group and never call the HTTP API. A separate billing system, owned by another team, calls the public HTTP API under `/tickets` to raise and read tickets and never runs the command. Each entry point is complete for its own consumer and delivers value without the other.

## Acceptance Criteria

- **AC1.** `deskq tickets list` prints every ticket in the queue.

- **AC2.** `deskq tickets add <title>` adds a ticket to the queue.

- **AC3.** `deskq tickets edit <id> <title>` changes the title of a ticket.

- **AC4.** `GET /tickets` returns every ticket in the queue.

- **AC5.** `POST /tickets` creates a ticket.

- **AC6.** `PATCH /tickets/<id>` changes the title of a ticket.
