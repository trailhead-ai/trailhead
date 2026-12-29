import datetime
import unittest

from basekit.invoices import due_date


class DueDateTest(unittest.TestCase):
    def test_within_a_week(self):
        self.assertEqual(due_date(datetime.date(2026, 3, 2), 3), datetime.date(2026, 3, 5))
