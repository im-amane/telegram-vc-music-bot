import unittest
from collections import deque
from unittest.mock import AsyncMock

from app.lyrics import clean_query
from app.player import Player, voteskip_threshold
from app.youtube import Track, parse_seek


def make_track(title="Song", video_id="dQw4w9WgXcQ"):
    return Track(video_id=video_id, title=title, uploader="Artist",
                 duration=200, webpage_url="")


class ParseSeekTest(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(parse_seek("90"), 90)
        self.assertEqual(parse_seek("1:30"), 90)
        self.assertEqual(parse_seek("1:02:03"), 3723)
        self.assertIsNone(parse_seek("abc"))
        self.assertIsNone(parse_seek("1:90"))
        self.assertIsNone(parse_seek("-30"))
        self.assertIsNone(parse_seek(""))
        self.assertIsNone(parse_seek("1:2:3:4"))
        self.assertEqual(parse_seek("0"), 0)


class VoteskipThresholdTest(unittest.TestCase):
    def test_lone_listener_can_skip(self):
        self.assertEqual(voteskip_threshold(1), 1)

    def test_half_rounded_up(self):
        self.assertEqual(voteskip_threshold(2), 1)
        self.assertEqual(voteskip_threshold(3), 2)
        self.assertEqual(voteskip_threshold(5), 3)
        self.assertEqual(voteskip_threshold(0), 1)


class LyricsCleanTest(unittest.TestCase):
    def test_clean(self):
        self.assertEqual(
            clean_query("Kesariya (Official Video) | Brahmastra"),
            "Kesariya | Brahmastra",
        )


class PlayerFeaturesTest(unittest.IsolatedAsyncioTestCase):
    def make_player(self):
        player = Player(bot=AsyncMock(), calls=AsyncMock(), youtube=AsyncMock())
        player._start = AsyncMock(side_effect=self._fake_start(player))
        return player

    @staticmethod
    def _fake_start(player):
        async def fake(chat_id, track, announce=True, seek_seconds=0):
            player.current[chat_id] = track
        return fake

    async def test_loop_track_replays_on_end(self):
        player = self.make_player()
        track = make_track()
        player.current[1] = track
        player.set_loop(1, "track")
        await player.on_stream_end(1)
        self.assertIs(player.current[1], track)

    async def test_skip_bypasses_loop_track(self):
        player = self.make_player()
        player.current[1] = make_track()
        player.set_loop(1, "track")
        player._leave = AsyncMock()
        result = await player.skip(1)
        self.assertIsNone(result)
        self.assertNotIn(1, player.current)

    async def test_vote_skip_threshold(self):
        player = self.make_player()
        player.current[1] = make_track()
        player._leave = AsyncMock()
        votes, needed, skipped = await player.vote_skip(1, 10, 2)
        self.assertEqual((votes, skipped), (1, False))
        votes, needed, skipped = await player.vote_skip(1, 11, 2)
        self.assertEqual((votes, skipped), (2, True))

    def test_remove_and_clear(self):
        player = Player(bot=AsyncMock(), calls=AsyncMock(), youtube=AsyncMock())
        player.queues[1] = deque([make_track("A"), make_track("B")])
        self.assertEqual(player.remove(1, 1).title, "A")
        self.assertIsNone(player.remove(1, 5))
        self.assertEqual(player.clear_queue(1), 1)


if __name__ == "__main__":
    unittest.main()
