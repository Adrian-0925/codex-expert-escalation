import unittest

from shipping.cart import checkout, line_total, subtotal, total
from shipping.rates import postage


class LineTests(unittest.TestCase):
    def test_rejects_negative_quantity(self):
        with self.assertRaises(ValueError):
            line_total(100, -1)

    def test_rejects_negative_price(self):
        with self.assertRaises(ValueError):
            line_total(-1, 1)


def _add_line(unit, qty):
    def test(self):
        plain = unit * qty
        want = plain - plain * 10 // 100 if qty >= 10 else plain
        self.assertEqual(line_total(unit, qty), want)
    setattr(LineTests, f"test_line_{unit:04d}p_x{qty:02d}", test)


for _u in (1, 3, 50, 99, 250, 499, 1000, 1299):
    for _q in range(0, 60):
        _add_line(_u, _q)


class CheckoutTests(unittest.TestCase):
    def test_subtotal_ignores_discount(self):
        self.assertEqual(subtotal([(500, 10)]), 5000)

    def test_total_applies_discount(self):
        self.assertEqual(total([(500, 10)]), 4500)

    def test_free_postage_needs_fifty_pounds_after_discount(self):
        # £50.00 before the bulk discount but £45.00 after it: postage is charged.
        self.assertEqual(checkout([(500, 10)], 300), 4500 + postage(300))


def _add_checkout(unit, qty, grams):
    def test(self):
        goods = unit * qty - (unit * qty * 10 // 100 if qty >= 10 else 0)
        want = goods if goods >= 5000 else goods + postage(grams)
        self.assertEqual(checkout([(unit, qty)], grams), want)
    setattr(CheckoutTests, f"test_checkout_{unit:04d}p_x{qty:02d}_{grams:04d}g", test)


for _u in (450, 520, 560, 900):
    for _q in (1, 5, 9, 10, 11, 12):
        for _g in (200, 900, 1500, 2500, 4000):
            _add_checkout(_u, _q, _g)


if __name__ == "__main__":
    unittest.main()
