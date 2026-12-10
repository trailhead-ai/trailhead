import unittest

from totals import invoice_total


class TotalsTest(unittest.TestCase):
    def test_sums_whole_cents(self):
        self.assertEqual(invoice_total([1.10, 2.20]), 3.30)
