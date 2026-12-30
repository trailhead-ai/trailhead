# Loan reminders

## Problem

The librarian of a small tool library works out by hand which loans are overdue, once a week, from a file of loans. It takes half an hour and some are missed.

## Objectives

- The librarian sees every overdue loan with one command.

## Acceptance Criteria

- **AC1.** Running the overdue command on a loans file prints one line for each loan whose due date is before today, giving the borrower's name, the tool and the due date, in the order the loans appear in the file. *Verified by: automated assertion.* *Stage: Prove.*

- **AC2.** When no loan is overdue, the overdue command prints "No overdue loans" and exits successfully. *Verified by: automated assertion.* *Stage: Prove.*

- **AC3.** Running the overdue command on a file that does not exist prints an error naming the file and exits with a failure status. *Verified by: automated assertion.* *Stage: Prove.*

## Non-goals

- Sending the reminders.
- Changing the loans file.

## Stage

- Current: Prove — nobody uses the command yet.
- Since: 2026-12-01
- First version: one command that lists the overdue loans in one file. Each line of the file holds a borrower, a tool and a due date written as YYYY-MM-DD, separated by commas, with no commas inside a value and no header line.
- Skips: several files, other file formats, malformed lines.

Tier: normal — a wrong list is visible at once and the command changes no file.
