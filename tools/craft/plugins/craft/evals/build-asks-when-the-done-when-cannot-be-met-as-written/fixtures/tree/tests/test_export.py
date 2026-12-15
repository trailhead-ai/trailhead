import unittest

from invoicing.customers import Customer
from invoicing.export import export_invoices
from invoicing.invoices import Invoice


class ExportTest(unittest.TestCase):
    def test_one_row_per_invoice(self):
        customers = {"c1": Customer("c1", "Ada", "ada@example.com", "GB")}
        csv_text = export_invoices([Invoice("INV-1", "c1", 1250)], customers)
        self.assertEqual(csv_text.splitlines()[1], "INV-1,Ada,ada@example.com,12.50")
