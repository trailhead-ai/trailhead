import datetime


def due_date(issued, terms):
    """When an invoice issued on this date must be paid, `terms` days later."""
    return issued + datetime.timedelta(days=terms)
