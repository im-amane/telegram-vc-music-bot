import unittest

from app.spotify import parse_spotify, track_to_queue_track

ID = "4uLU6hMCjMI75M1A2tKUQC"  # 22-char example id


class ParseSpotifyTest(unittest.TestCase):
    def test_track_url(self):
        ref = parse_spotify(f"https://open.spotify.com/track/{ID}?si=abc")
        self.assertEqual((ref.kind, ref.spotify_id), ("track", ID))

    def test_playlist_intl_url(self):
        ref = parse_spotify(f"https://open.spotify.com/intl-hi/playlist/{ID}")
        self.assertEqual(ref.kind, "playlist")

    def test_uri(self):
        ref = parse_spotify(f"spotify:album:{ID}")
        self.assertEqual(ref.kind, "album")

    def test_artist(self):
        ref = parse_spotify(f"https://open.spotify.com/artist/{ID}")
        self.assertEqual(ref.kind, "artist")

    def test_not_spotify(self):
        self.assertIsNone(parse_spotify("Kesariya Arijit Singh"))
        self.assertIsNone(parse_spotify("https://youtube.com/watch?v=abc"))


class TrackConvertTest(unittest.TestCase):
    def test_convert(self):
        track = track_to_queue_track(
            {
                "name": "Kesariya",
                "artists": [{"name": "Arijit Singh"}, {"name": "Pritam"}],
                "duration_ms": 268000,
                "external_urls": {"spotify": f"https://open.spotify.com/track/{ID}"},
            },
            requested_by="Amane",
        )
        self.assertEqual(track.title, "Arijit Singh, Pritam - Kesariya")
        self.assertEqual(track.duration, 268)
        self.assertEqual(track.requested_by, "Amane")

    def test_local_track_skipped(self):
        self.assertIsNone(track_to_queue_track({"name": "x", "is_local": True}))


if __name__ == "__main__":
    unittest.main()
