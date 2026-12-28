import unittest

from invoicing.fees import amount_due


class AmountDueTest(unittest.TestCase):
    def test_an_invoice_paid_on_time_owes_its_balance(self):
        self.assertEqual(amount_due(10000, 0), 10000)
