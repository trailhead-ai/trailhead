"""Writes an account as CSV."""

from ledger.header import header_row


def export(account, columns, rows):
    lines = [header_row(columns)]
    lines += [",".join(row) for row in rows]
    return "\n".join(lines)
