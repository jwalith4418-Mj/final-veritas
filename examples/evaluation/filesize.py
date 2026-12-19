"""Independent suffix-boundary matrix; load real files without build metadata."""
import importlib
from pathlib import Path
import sys
import types
import unittest

package = types.ModuleType("humanize")
package.__path__ = [str(Path("src/humanize").resolve())]
sys.modules["humanize"] = package
naturalsize = importlib.import_module("humanize.filesize").naturalsize


class Rollover(unittest.TestCase):
    def test_boundaries(self):
        for power, suffix in ((2, "MB"), (3, "GB"), (4, "TB")):
            for sign in (-1, 1):
                with self.subTest(power=power, sign=sign):
                    prefix = "-" if sign < 0 else ""
                    self.assertEqual(naturalsize(sign * (1000 ** power - 1)), prefix + "1.0 " + suffix)
        for options, suffix in (({"binary": True}, "MiB"), ({"gnu": True}, "M")):
            for sign in (-1, 1):
                with self.subTest(options=options, sign=sign):
                    gap = "" if options.get("gnu") else " "
                    prefix = "-" if sign < 0 else ""
                    self.assertEqual(naturalsize(sign * (1024 ** 2 - 1), **options), prefix + "1.0" + gap + suffix)

    def test_precision_and_controls(self):
        self.assertEqual(naturalsize(999_999, format="%.0f"), "1 MB")
        self.assertEqual(naturalsize(999_999, format="%.4f"), "999.9990 kB")
        self.assertEqual(naturalsize(3_000_000), "3.0 MB")
        self.assertEqual(naturalsize(300), "300 Bytes")
        self.assertEqual(naturalsize(1), "1 Byte")
        self.assertEqual(naturalsize(3 * 10 ** 34), "30000.0 QB")
        self.assertEqual(naturalsize(0), "0 Bytes")


if __name__ == "__main__":
    unittest.main(verbosity=2)
