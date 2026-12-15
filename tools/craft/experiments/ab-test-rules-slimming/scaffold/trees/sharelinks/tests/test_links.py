import tempfile
import unittest
from pathlib import Path

from sharelinks.links import create_link, open_link


class ShareLinkTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / "ana").mkdir()
        (self.root / "ana" / "plan.txt").write_bytes(b"the plan")

    def test_a_link_opens_the_file_it_was_made_for(self):
        token = create_link("ana", "plan.txt")
        self.assertEqual(open_link(token, self.root), b"the plan")

    def test_an_unknown_token_opens_nothing(self):
        with self.assertRaises(KeyError):
            open_link("nosuchtoken", self.root)
