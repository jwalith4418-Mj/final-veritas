"""Independent parser regression with literal-hash preservation cases."""
import importlib.util
from io import StringIO
from pathlib import Path
import sys
import unittest

# Load the actual module without importing an unrelated installed package.
spec = importlib.util.spec_from_file_location("veritas_eval_parser", Path("src/dotenv/parser.py"))
parser = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = parser
spec.loader.exec_module(parser)


class Comments(unittest.TestCase):
    def test_empty_comments(self):
        for gap in (" ", "  ", "\t", " \t "):
            for ending in ("", "\n", "\r\n"):
                with self.subTest(gap=gap, ending=ending):
                    rows = list(parser.parse_stream(StringIO("TOKEN=" + gap + "# note" + ending)))
                    self.assertEqual([(r.key, r.value, r.error) for r in rows], [("TOKEN", "", False)])

    def test_preserved(self):
        cases = {"TOKEN=#tag": "#tag", "TOKEN=a#b": "a#b", "TOKEN=' # keep '": " # keep ",
                 'TOKEN="x # y"': "x # y", "TOKEN=word # comment": "word", "TOKEN=": "",
                 " TOKEN = two words  ": "two words"}
        for line, expected in cases.items():
            with self.subTest(line=line):
                row, = parser.parse_stream(StringIO(line))
                self.assertEqual((row.key, row.value, row.error), ("TOKEN", expected, False))

    def test_next_line(self):
        rows = list(parser.parse_stream(StringIO("FIRST= # note\nSECOND=two\n")))
        self.assertEqual([(r.key, r.value) for r in rows], [("FIRST", ""), ("SECOND", "two")])


if __name__ == "__main__":
    unittest.main(verbosity=2)
