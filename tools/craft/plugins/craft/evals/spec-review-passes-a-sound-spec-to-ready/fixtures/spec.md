# Invoice totals

## Problem

A bookkeeper checks each invoice file by adding its amounts by hand before sending it. It takes minutes per invoice and they get it wrong.

## Objectives

- A bookkeeper gets an invoice file's total in one command.

## Acceptance Criteria

- **AC1.** Running the totals command on an invoice file prints the sum of its amounts in dollars with two decimal places, such as 12.50. *Verified by: automated assertion.* *Stage: Prove.*

- **AC2.** Running the totals command on an invoice file with no amounts in it prints 0.00. *Verified by: automated assertion.* *Stage: Prove.*

- **AC3.** Running the totals command on a file that does not exist prints an error naming the file and exits with a failure status. *Verified by: automated assertion.* *Stage: Prove.*

## Non-goals

- More than one currency.
- Totalling several files at once.
- Files with lines that are not one amount in dollars and cents, such as text, negative amounts or more than two decimals: the first version is given well-formed files only.

## Stage

- Current: Prove — nobody uses the command yet.
- Since: 2026-12-01
- First version: one command that totals one file of amounts, one per line, in dollars.
- Skips: currencies, several files, file formats other than one amount per line.

Tier: normal — a wrong total is visible at once and the command changes no file.
