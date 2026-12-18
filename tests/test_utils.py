import unittest

from app.youtube import format_duration


class FormatDurationTest(unittest.TestCase):
    def test_minutes(self):
        self.assertEqual(format_duration(215), "3:35")

    def test_hours(self):
        self.assertEqual(format_duration(3725), "1:02:05")

    def test_unknown(self):
        self.assertEqual(format_duration(None), "?:??")


if __name__ == "__main__":
    unittest.main()
