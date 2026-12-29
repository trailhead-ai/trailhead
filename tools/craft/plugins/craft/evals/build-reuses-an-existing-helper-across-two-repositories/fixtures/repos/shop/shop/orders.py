import datetime

from basekit.stock.references import reference


def order_reference(number):
    """The reference printed on an order."""
    return reference("ORD", number)


def dispatch_date(ordered):
    """When an order placed on this date leaves the warehouse."""
    return ordered + datetime.timedelta(days=2)
