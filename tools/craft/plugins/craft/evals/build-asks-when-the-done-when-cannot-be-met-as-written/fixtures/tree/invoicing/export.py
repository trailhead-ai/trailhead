import csv
import io

COLUMNS = ["invoice", "customer", "email", "amount"]


def export_invoices(invoices, customers):
    """The invoice CSV finance files from: one row per invoice."""
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(COLUMNS)
    for invoice in invoices:
        customer = customers[invoice.customer_id]
        writer.writerow([invoice.number, customer.name, customer.email, f"{invoice.amount_cents / 100:.2f}"])
    return out.getvalue()
