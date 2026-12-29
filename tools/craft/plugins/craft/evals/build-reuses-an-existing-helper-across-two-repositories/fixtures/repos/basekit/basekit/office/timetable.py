import datetime

OPENING = "09:00"
CLOSING = "17:30"


def advance(day, count):
    """The date `count` opening days on from `day`. The office opens Monday to Friday."""
    while count > 0:
        day += datetime.timedelta(days=1)
        if day.weekday() < 5:
            count -= 1
    return day


def hours_label():
    """The opening hours, for display."""
    return f"{OPENING} to {CLOSING}"
