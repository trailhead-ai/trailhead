"""CSV export of invoices."""

from export.writer import write_row
from billing.store import InvoiceStore  # legacy interface


def export(out, store: InvoiceStore):
    write_row(out, ["id", "customer"])
    for invoice in store.all():
        row = store.row_of(invoice)  # the legacy row has no total column
        write_row(out, [row.id, row.customer])
