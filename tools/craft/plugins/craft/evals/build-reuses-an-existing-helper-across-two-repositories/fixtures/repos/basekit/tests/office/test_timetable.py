import datetime
import unittest

from basekit.office.timetable import advance


class AdvanceTest(unittest.TestCase):
    def test_skips_the_days_the_office_is_shut(self):
        self.assertEqual(advance(datetime.date(2026, 3, 6), 1), datetime.date(2026, 3, 9))
