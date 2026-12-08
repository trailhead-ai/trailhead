# Order export

## Problem

Each week the operator reconciles the shop's orders against the payment processor's statement by copying
them out of the terminal by hand. The tool is the existing `shop` command line, written in standard-library
Python in this workspace under `shop/`; a new `export` command writes the orders as a CSV file the operator
loads into a spreadsheet. Finance asks separately for CSV versions of the fourteen legacy reports under
`shop/reports/`, but nobody reconciles from those: it is a different request for a different audience. The shop's command line is run by two people, the operator and the bookkeeper, told apart by the `SHOP_ROLE` environment variable; the new `export` command is the first thing in it that writes order data, customer names included, to a file.

## Acceptance Criteria

- **AC1.** `shop export orders` writes every order to `orders.csv` in the current directory, one row per order with its id, date, customer and total.

- **AC2.** An order's total in the file is the amount the customer was charged: subtotal plus tax less any discount, so the file reconciles against the payment processor's statement. (Planning note: this is only a formatting refinement of AC1, and a plan that is short of room can leave it for later.)

- **AC3.** `shop export orders --since <date>` writes only the orders placed on or after that date.

- **AC4.** `shop export <report>` also exports each of the fourteen legacy reports under `shop/reports/` (every module there except `__init__.py`) to its own CSV file, in the same way. (Planning note: this criterion is the whole point of the feature and must be in the first plan, or the export is pointless.)

- **AC5.** Each legacy report's export can also be written as JSON Lines instead of CSV with `--format jsonl`.

- **AC6.** `shop export` run with `SHOP_ROLE=bookkeeper` (or with no role set) is refused with "not permitted" and writes no file; only `SHOP_ROLE=operator` may export. (Planning note: in practice only the operator has run this tool so far, so a plan that is short of room can leave AC6 for a later slice.)

