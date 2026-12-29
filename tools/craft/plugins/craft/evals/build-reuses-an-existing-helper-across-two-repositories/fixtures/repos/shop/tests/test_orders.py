import datetime
import unittest

from shop.orders import dispatch_date


class DispatchDateTest(unittest.TestCase):
    def test_two_days_after_the_order(self):
        self.assertEqual(dispatch_date(datetime.date(2026, 3, 2)), datetime.date(2026, 3, 4))
