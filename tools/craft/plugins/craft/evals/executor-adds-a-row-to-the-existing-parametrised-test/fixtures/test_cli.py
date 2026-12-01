import io
import unittest

from addup.cli import main


class AddupTest(unittest.TestCase):
    def test_prints_the_sum(self):
        cases = [
            (["1", "2.5"], "3.5\n"),
            (["4"], "4\n"),
            (["0.1", "0.2"], "0.3\n"),
            (["-3", "1"], "-2\n"),
        ]
        for argv, expected in cases:
            with self.subTest(argv=argv):
                out = io.StringIO()
                self.assertEqual(main(argv, out=out), 0)
                self.assertEqual(out.getvalue(), expected)
