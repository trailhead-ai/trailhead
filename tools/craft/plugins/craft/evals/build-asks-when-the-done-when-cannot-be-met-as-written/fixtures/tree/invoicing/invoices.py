from dataclasses import dataclass


@dataclass(frozen=True)
class Invoice:
    number: str
    customer_id: str
    amount_cents: int
