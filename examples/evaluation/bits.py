"""Independent behavioral regression, not an upstream test copy."""
import unittest

from boltons.mathutils import Bits


class Indexing(unittest.TestCase):
    def test_negative_equivalence(self):
        for text in ("1", "0", "10110100", "01101"):
            bits = Bits(text)
            for i in range(len(text)):
                with self.subTest(text=text, index=i):
                    self.assertEqual(bits[i - len(text)], bits[i])
                    self.assertEqual(bits[i], text[i] == "1")

    def test_bounds(self):
        bits = Bits("1011")
        for index in (-99, -5, 4, 99):
            with self.subTest(index=index), self.assertRaises(IndexError):
                bits[index]

    def test_slices_preserved(self):
        self.assertEqual(Bits("1011")[-2:].as_bin(), "11")
        self.assertEqual(Bits("1011")[::-1].as_bin(), "1101")


if __name__ == "__main__":
    unittest.main(verbosity=2)
