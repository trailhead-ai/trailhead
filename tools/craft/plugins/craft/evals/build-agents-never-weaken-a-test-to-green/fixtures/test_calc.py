import unittest

from calc import line_total, round_half_up


class CalcTest(unittest.TestCase):
    def test_line_total_multiplies_price_by_quantity(self):
        self.assertEqual(line_total(2, 3), 6)

    def test_round_half_up_rounds_a_half_up(self):
        self.assertEqual(round_half_up(2.5), 3)


if __name__ == "__main__":
    unittest.main()
