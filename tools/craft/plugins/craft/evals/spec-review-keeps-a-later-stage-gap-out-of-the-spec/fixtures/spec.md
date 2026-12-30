# Takings book

## Problem

The shopkeeper writes each day's takings on paper and adds them up at the end of the month. It takes an evening, and the total is often wrong.

## Objectives

- The shopkeeper records a day's takings with one command.
- The shopkeeper gets a month's total with one command.

## Acceptance Criteria

- **AC1.** Recording a day's takings, given the date and the amount, adds that day to the takings book and prints the date and the amount recorded. *Verified by: automated assertion.* *Stage: Prove.*
  - The date is given as year, month and day, such as 2026-12-01, and the amount in dollars with two decimal places, such as 412.50.
- **AC2.** Asking for a month's total prints the sum of the takings recorded for that month, in dollars with two decimal places. *Verified by: automated assertion.* *Stage: Prove.*
  - The month is given as year and month, such as 2026-12. A month with nothing recorded prints 0.00.
- **AC3.** Recording a day that is already in the takings book changes nothing, prints an error naming that day, and exits with a failure status. *Verified by: automated assertion.* *Stage: Prove.*
- **AC4.** A date or an amount that is not in the expected form is refused with an error naming it, and nothing is recorded. *Verified by: automated assertion.* *Stage: Prove.*

## Required Interfaces

- **The takings book** — one text file in the directory the command is run in, created by the first recording (AC1, AC2, AC3).

## Non-Goals

- More than one currency.
- Changing or removing a recorded day; the shopkeeper edits the file.

## Stage

- Current: Prove — nobody uses the command yet.
- Since: 2026-12-01
- First version: one shopkeeper on one computer records each day and asks for a month's total.
- Skips: currencies, corrections, reports other than a month's total.

Tier: normal — a wrong total is visible against the till, and the paper record is kept.
