"""The header of an export: the account's name on a line of its own, then the columns."""


def header(account, columns):
    return f"{account}\n" + ",".join(columns)
