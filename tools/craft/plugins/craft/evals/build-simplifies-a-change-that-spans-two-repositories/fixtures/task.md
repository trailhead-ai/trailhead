# Bulk discounts

**Tier: Normal.** A wrong discount shows up in the tests and is easy to undo; nobody is charged from this yet.
**Stage: Prove.** No customer sees bulk discounts yet.

## What to build

- `pricekit`: the price of a line with its bulk discount taken off. Ten or more of an item takes 5 percent off, fifty or more takes 12.
- `shop`: cart lines are charged at that price, and the receipt says what percentage was saved. `cart_total` adds up a cart.

## Done when

- A cart line of ten or more is charged at the discounted price.
- A cart's total is the sum of what its lines are charged.
- The receipt line for it says the percentage saved, and a line with no discount says nothing about saving.
