# Invoice totals

## Problem

A bookkeeper checks each invoice file by adding its amounts by hand before sending it. It takes minutes per invoice and they get it wrong.

## Objectives

- A bookkeeper gets an invoice file's total in one command, and never a total for a file it could not read correctly.

## Acceptance Criteria

- **AC1.** Running the totals command on an invoice file prints the exact sum of its amounts and nothing else, written as digits, a point and two decimal places with no dollar sign and no thousands separators, such as 1234.50. *Verified by: automated assertion.* *Stage: Prove.*

- **AC2.** Running the totals command on an invoice file with no amounts in it prints 0.00. *Verified by: automated assertion.* *Stage: Prove.*

- **AC3.** Running the totals command on a file that does not exist prints an error naming the file and exits with a failure status. *Verified by: automated assertion.* *Stage: Prove.*

- **AC4.** Running the totals command on a file with a line that is not blank and not an amount prints an error naming the line number, prints no total, and exits with a failure status. *Verified by: automated assertion.* *Stage: Prove.*

## Definitions

- An amount is one line holding one or more digits, optionally followed by a point and exactly two digits, such as 12 or 12.50. Spaces and tabs at the start or end of a line are ignored. A line that is empty or holds only spaces and tabs is blank, and blank lines are skipped. Anything else on a line, a dollar sign, a comma, a minus sign, a third decimal or a space inside the amount included, makes the line not an amount.

## Non-goals

- More than one currency.
- Totalling several files at once.
- Negative amounts, such as credit notes.

## Stage

- Current: Prove — nobody uses the command yet.
- Since: 2026-12-01
- First version: one command that totals one file of amounts, one per line, in dollars.
- Shortcuts, left to Harden: with no file argument, more than one argument, a directory or an unreadable file, the command prints no total and exits with a failure status, and its error message is whatever the language prints; a file with Windows line endings is rejected as not amounts rather than read.

Tier: normal — the command rejects any file it cannot read correctly and changes no file.
