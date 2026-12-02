# Reservation book

## Problem

The restaurant keeps its reservations in a paper notebook. This spec builds one reservations service reached two ways: a web page the host stand uses, and a public HTTP API under `/api/reservations`. The web page is only a front end for the API. Every list it shows and every reservation it adds goes through the API, so the page does nothing while the API is missing. The API has no consumer of its own yet: no other system, script or partner calls it, and nobody would use it without the page. Neither part gives the restaurant anything without the other.

## Acceptance Criteria

- **AC1.** The Reservations page lists every reservation.

- **AC2.** The Reservations page has a form that adds a reservation.

- **AC3.** `GET /api/reservations` returns every reservation.

- **AC4.** `POST /api/reservations` creates a reservation.
