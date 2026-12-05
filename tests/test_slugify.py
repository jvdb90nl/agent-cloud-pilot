import unittest
from slugify import slugify


class TestSlugify(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(slugify("Hello World"), "hello-world")

    def test_diacritics(self):
        self.assertEqual(slugify("Crème Brûlée"), "creme-brulee")

    def test_punctuation_collapses(self):
        self.assertEqual(slugify("  a -- b!!  "), "a-b")

    def test_empty(self):
        self.assertEqual(slugify(""), "")
        self.assertEqual(slugify("!!!"), "")

    def test_digits(self):
        self.assertEqual(slugify("Route 66"), "route-66")


if __name__ == "__main__":
    unittest.main()
