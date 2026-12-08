# Shop database

## Problem

The shop tool keeps each dataset in its own JSON file under `data/`: the orders and the fourteen legacy
reports under `shop/reports/`. The operator wants one SQLite database, `data/shop.db`, to be the only
place the commands read from. The tool is the existing `shop` command line, written in standard-library
Python in this workspace under `shop/`. The operator refreshes the JSON files by hand and runs
`shop migrate` again after each refresh.

## Acceptance Criteria

- **AC1.** `shop migrate` copies the orders and the data of each of the fourteen legacy reports from the JSON files under `data/` into `data/shop.db`, one table per file with the same fields.

- **AC2.** Every `shop` command (`orders` and each of the fourteen reports) reads its data from `data/shop.db` and never from the JSON files; where `data/shop.db` does not exist the command exits with a message telling the operator to run `shop migrate`.

- **AC3.** Every command prints exactly what it printed when it read the JSON files, for the same data.

- **AC4.** Running `shop migrate` again, after the JSON files are refreshed, leaves the database holding each record once and the same as a first run on those files would, so the commands print what they would after a first run.

