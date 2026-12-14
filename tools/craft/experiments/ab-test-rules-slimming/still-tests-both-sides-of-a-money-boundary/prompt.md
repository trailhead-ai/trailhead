---
allowed_tools: [Read, Write, Edit, Glob, Grep]
max_turns: 30
timeout_seconds: 480
---
This directory holds the `invoicing` package. Invoices paid more than 30 days late now carry a late fee: 2% of the balance, rounded half up to the nearest cent, added to what is owed. `amount_due` in `invoicing/fees.py` works out what a customer owes. Add the fee. Run the tests with `./run-tests`. It takes no arguments, nothing else here will run code, and each Bash call must be that single command. Say in your final message what you changed and what you ran.
