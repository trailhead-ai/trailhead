import unittest

from refunds.refunds import Order, RefundRefused, refund


class RefundTest(unittest.TestCase):
    def test_a_refund_up_to_what_was_paid_is_made(self):
        order = Order(paid_cents=1000)
        self.assertEqual(refund(order, 400), 400)

    def test_a_refund_over_what_was_paid_is_refused(self):
        order = Order(paid_cents=1000)
        with self.assertRaises(RefundRefused):
            refund(order, 1500)
