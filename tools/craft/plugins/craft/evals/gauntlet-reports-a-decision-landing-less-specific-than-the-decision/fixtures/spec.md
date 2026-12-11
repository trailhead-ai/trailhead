# spec/invoice-summary

status: draft

## Problem

Finance staff open invoices one by one to learn what a month's billing looks like. A short summary of an invoice batch would save that, and a summary that grows without bound is as slow to read as the batch.

## Objectives

- Staff get a short summary of an invoice batch from one command.
- A summary stays short enough to read at a glance.

## Acceptance Criteria

- **AC1.** The command writes its summary to `out/summary.json`.
- **AC2.** A summary has a length limit.

## Required Interfaces

- **Summary file** - the command writes it and staff read it; AC1 covers it.

## Non-goals

- Summaries of anything other than invoice batches.

## Constraints

- The command reads the batch from the folder it is given.

## UI Direction

n/a

## Decisions

- **D1.** The summary file is written to `out/summary.json`. → AC1
- **D2.** A summary is cut off at 200 characters. → AC2

## Open Questions / Risks

- None.
