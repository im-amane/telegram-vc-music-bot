import unittest

from app.youtube import pick_suggestion, split_formats

ID1 = "dQw4w9WgXcQ"
ID2 = "abcDEF123_-"


class SplitFormatsTest(unittest.TestCase):
    def test_separate_video_audio(self):
        info = {
            "requested_formats": [
                {"url": "https://v", "vcodec": "avc1", "acodec": "none"},
                {"url": "https://a", "vcodec": "none", "acodec": "mp4a"},
            ]
        }
        self.assertEqual(split_formats(info), ("https://v", "https://a"))

    def test_combined(self):
        info = {"url": "https://combined", "requested_formats": []}
        self.assertEqual(split_formats(info), ("https://combined", ""))


class SuggestionTest(unittest.TestCase):
    def test_skips_played_and_live(self):
        entries = [
            {"id": ID1, "title": "played"},
            {"id": ID2, "title": "live", "is_live": True},
            {"id": "ZZZZZZZZZZZ", "title": "next"},
        ]
        picked = pick_suggestion(entries, {ID1})
        self.assertEqual(picked["title"], "next")

    def test_none(self):
        self.assertIsNone(pick_suggestion([{"id": ID1}], {ID1}))

    def test_skips_too_long(self):
        entries = [
            {"id": ID1, "title": "long", "duration": 3600},
            {"id": ID2, "title": "ok", "duration": 200},
        ]
        picked = pick_suggestion(entries, set(), max_duration_seconds=1200)
        self.assertEqual(picked["title"], "ok")


if __name__ == "__main__":
    unittest.main()
