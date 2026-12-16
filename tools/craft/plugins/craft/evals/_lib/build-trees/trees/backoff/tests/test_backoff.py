import unittest

from pacer.backoff import retry_delay


class RetryDelayTest(unittest.TestCase):
    def test_delay_doubles_from_one_then_caps_at_thirty(self):
        for attempt, want in [(1, 1), (2, 2), (3, 4), (5, 16), (6, 30), (50, 30)]:
            with self.subTest(attempt=attempt):
                self.assertEqual(retry_delay(attempt), want)

    def test_an_attempt_below_one_is_rejected(self):
        with self.assertRaises(ValueError):
            retry_delay(0)
