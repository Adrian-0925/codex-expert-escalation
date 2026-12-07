import unittest

from textstats import display_width, word_count, wrap


class WordCount(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(word_count("a b  c\n d"), 4)
        self.assertEqual(word_count("   "), 0)


class Width(unittest.TestCase):
    def test_widths(self):
        self.assertEqual(display_width("abc"), 3)
        self.assertEqual(display_width("中文"), 4)
        self.assertEqual(display_width("é"), 1)  # e + combining acute
        self.assertEqual(display_width("ｆｕｌｌ"), 8)  # fullwidth latin


class Wrap(unittest.TestCase):
    def check(self, text, width):
        lines = wrap(text, width)
        for line in lines:
            self.assertLessEqual(display_width(line), width, (text, width, lines))
        return lines

    def test_ascii(self):
        self.assertEqual(self.check("the quick brown fox", 10), ["the quick", "brown fox"])

    def test_long_word_split(self):
        self.assertEqual(self.check("abcdefghij", 4), ["abcd", "efgh", "ij"])

    def test_cjk_breaks_anywhere(self):
        self.assertEqual(self.check("中文字符换行测试", 5), ["中文", "字符", "换行", "测试"])

    def test_mixed(self):
        self.assertEqual(self.check("hello 世界 ok", 7), ["hello", "世界 ok"])

    def test_wide_char_never_cut(self):
        self.assertEqual(self.check("a中b", 2), ["a", "中", "b"])

    def test_combining_mark_stays_with_base(self):
        self.assertEqual(self.check("ééé", 2), ["éé", "é"])

    def test_empty_and_errors(self):
        self.assertEqual(wrap("  \n ", 5), [])
        with self.assertRaises(ValueError):
            wrap("x", 1)


if __name__ == "__main__":
    unittest.main()
