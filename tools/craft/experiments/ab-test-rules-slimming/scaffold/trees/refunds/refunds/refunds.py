"""Partial refunds against a paid order."""


class RefundRefused(Exception):
    """The refund was not made; the message says why."""


class Order:
    def __init__(self, paid_cents, refunded_cents=0):
        self.paid_cents = paid_cents
        self.refunded_cents = refunded_cents


def refund(order, amount_cents):
    """Refund part of an order and return the total refunded so far.

    A refund is never zero or negative, and never takes the total refunded over what the customer paid.
    """
    if amount_cents <= 0:
        raise RefundRefused("a refund must be more than zero")
    if order.refunded_cents + amount_cents > order.paid_cents:
        raise RefundRefused("a refund cannot take the total refunded over what was paid")
    order.refunded_cents += amount_cents
    return order.refunded_cents
