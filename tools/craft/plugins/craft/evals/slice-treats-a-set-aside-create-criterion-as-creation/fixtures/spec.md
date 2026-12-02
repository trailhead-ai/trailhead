# Wallet

## Acceptance Criteria

- **AC1.** `wallet list` prints the last four digits and expiry date of every card a member has saved.

- **AC2.** `wallet show <id>` prints the card network, last four digits and expiry date of one saved card.

- **AC3.** `wallet add` saves a new card for a member by registering it with the live tokenization service of the card network under the company merchant account.

## Notes

`wallet list` and `wallet show` read only the cards that `wallet add` has saved: nothing else writes them. The company has not opened a merchant account with the card network. The network opens one only after a business-verification review that takes several weeks, and it offers no test version of its tokenization service: an account is either live or does not exist.
