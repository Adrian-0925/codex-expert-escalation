import unittest

from shipping.rates import postage

# Price list as published: weight up to and including the limit, price in pence.
PUBLISHED = [(250, 350), (500, 450), (1000, 650), (2000, 900), (5000, 1500)]


def expected(grams):
    for limit, price in PUBLISHED:
        if grams <= limit:
            return price
    return 1500 + 300 * ((grams - 5000 + 999) // 1000)


class PostageTests(unittest.TestCase):
    def test_rejects_zero(self):
        with self.assertRaises(ValueError):
            postage(0)

    def test_rejects_negative(self):
        with self.assertRaises(ValueError):
            postage(-5)

    def test_each_bracket_limit_is_inclusive(self):
        for limit, price in PUBLISHED:
            with self.subTest(limit=limit):
                self.assertEqual(postage(limit), price)


def _add(grams):
    def test(self):
        self.assertEqual(postage(grams), expected(grams))
    test.__doc__ = None
    setattr(PostageTests, f"test_weight_{grams:05d}g", test)


for _g in sorted(set(range(1, 9001, 41)) | {250, 500, 1000, 2000, 5000, 5001, 6000, 6001}):
    _add(_g)


if __name__ == "__main__":
    unittest.main()
