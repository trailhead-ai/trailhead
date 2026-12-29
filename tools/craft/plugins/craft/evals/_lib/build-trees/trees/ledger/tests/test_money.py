import unittest

from ledger.money import format_amount


class FormatAmountTest(unittest.TestCase):
    def test_formats_cents_as_dollars_and_cents(self):
        self.assertEqual(format_amount(1234), "12.34")
