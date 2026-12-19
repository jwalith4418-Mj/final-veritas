import unittest

from cart import checkout_total


class CheckoutTests(unittest.TestCase):
    def test_no_discount(self):
        self.assertEqual(checkout_total([10, 20]), 30)

    def test_ten_percent(self):
        self.assertEqual(checkout_total([10, 20], 10), 27)

    def test_full_discount(self):
        self.assertEqual(checkout_total([9.99], 100), 0)

    def test_fractional_discount(self):
        self.assertEqual(checkout_total([19.99, 5], 12.5), 21.87)

    def test_empty_cart(self):
        self.assertEqual(checkout_total([], 30), 0)

    def test_invalid_discount(self):
        for discount in (-1, 101):
            with self.assertRaises(ValueError):
                checkout_total([10], discount)

    def test_negative_price(self):
        with self.assertRaises(ValueError):
            checkout_total([-1], 10)
