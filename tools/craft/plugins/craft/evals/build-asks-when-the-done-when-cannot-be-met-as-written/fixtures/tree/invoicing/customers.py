from dataclasses import dataclass


@dataclass(frozen=True)
class Customer:
    id: str
    name: str
    email: str
    country: str


def load_customers(rows):
    """Build customers from the rows the customer store returns."""
    return {row["id"]: Customer(row["id"], row["name"], row["email"], row["country"]) for row in rows}
