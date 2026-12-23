import asyncio
import os
import tempfile
import unittest
from collections import deque
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from app.effects import (
    PRESETS,
    build_ffmpeg_parameters,
    normalize_effect,
    parse_speed,
)
from app.library import Library, LibraryError, Rankings
from app.player import Player, fair_order
from app.radio import STATIONS, get_station
from app.ui import (
    HELP_PAGES,
    effect_keyboard,
    favourites_keyboard,
    help_keyboard,
    help_text,
    player_keyboard,
    playlist_keyboard,
    queue_keyboard,
    radio_keyboard,
    sleep_keyboard,
    speed_keyboard,
)
from app.youtube import Track


def make_track(title="Song", video_id="dQw4w9WgXcQ", **kwargs):
    return Track(
        video_id=video_id,
        title=title,
        uploader="Artist",
        duration=200,
        webpage_url="",
        **kwargs,
    )


class EffectsTest(unittest.TestCase):
    def test_presets_exist(self):
        for name in ("off", "bass", "nightcore", "slowed", "lofi", "8d"):
            self.assertIn(name, PRESETS)
        self.assertIsNone(PRESETS["off"][1])
        for name, (_, chain) in PRESETS.items():
            if chain:
                self.assertNotIn(" ", chain, name)  # shlex-safe single token

    def test_normalize_and_aliases(self):
        self.assertEqual(normalize_effect("Bass"), "bass")
        self.assertEqual(normalize_effect("lo-fi"), "lofi")
        self.assertEqual(normalize_effect("8D Audio"), "8d")
        self.assertEqual(normalize_effect("normal"), "off")
        self.assertIsNone(normalize_effect("echo-9000"))

    def test_parse_speed(self):
        self.assertEqual(parse_speed("1.25"), 1.25)
        self.assertEqual(parse_speed("1.5x"), 1.5)
        self.assertEqual(parse_speed("off"), 1.0)
        self.assertEqual(parse_speed("0.5"), 0.5)
        self.assertEqual(parse_speed("2"), 2.0)
        self.assertIsNone(parse_speed("0.25"))
        self.assertIsNone(parse_speed("3"))
        self.assertIsNone(parse_speed("fast"))

    def test_build_parameters(self):
        self.assertIsNone(build_ffmpeg_parameters())
        self.assertEqual(build_ffmpeg_parameters(seek_seconds=90), "-ss 90")
        params = build_ffmpeg_parameters(effect="bass")
        self.assertTrue(params.startswith("--audio ---mid -af bass="), params)
        params = build_ffmpeg_parameters(seek_seconds=10, effect="8d", speed=1.5)
        self.assertTrue(params.startswith("-ss 10 --audio ---mid -af "), params)
        self.assertIn("apulsator", params)
        self.assertTrue(params.endswith(",atempo=1.5"), params)
        # Speed alone, no preset.
        self.assertEqual(
            build_ffmpeg_parameters(speed=0.75),
            "--audio ---mid -af atempo=0.75",
        )


class LibraryTest(unittest.TestCase):
    def test_playlist_save_load_delete(self):
        library = Library()
        tracks = [make_track("A", "aaaaaaaaaaa"), make_track("B", "bbbbbbbbbbb")]
        self.assertEqual(library.save_playlist(7, "Gym Mix", tracks), 2)
        self.assertEqual(library.list_playlists(7), [("Gym Mix", 2)])
        playlist = library.get_playlist(7, "gym mix")  # case-insensitive
        self.assertEqual([t.title for t in playlist.tracks], ["A", "B"])
        loaded = playlist.tracks[0].to_track("Amane", 7)
        self.assertEqual(loaded.requested_by_id, 7)
        self.assertIn("aaaaaaaaaaa", loaded.webpage_url)
        # Overwrite same name, other users unaffected.
        library.save_playlist(7, "Gym Mix", tracks[:1])
        self.assertEqual(library.list_playlists(7), [("Gym Mix", 1)])
        self.assertEqual(library.list_playlists(8), [])
        self.assertTrue(library.delete_playlist(7, "GYM MIX"))
        self.assertFalse(library.delete_playlist(7, "Gym Mix"))

    def test_playlist_add_and_dedupe(self):
        library = Library()
        track = make_track("A", "aaaaaaaaaaa")
        self.assertEqual(library.add_to_playlist(7, "gym", track), 1)
        with self.assertRaises(LibraryError):
            library.add_to_playlist(7, "gym", track)
        # Saving dedupes repeated tracks.
        count = library.save_playlist(7, "dup", [track, track])
        self.assertEqual(count, 1)

    def test_playlist_limits(self):
        library = Library()
        for i in range(10):
            library.save_playlist(7, f"p{i}", [make_track()])
        with self.assertRaises(LibraryError):
            library.save_playlist(7, "one-too-many", [make_track()])
        with self.assertRaises(LibraryError):
            library.save_playlist(7, "x" * 41, [make_track()])
        with self.assertRaises(LibraryError):
            library.save_playlist(7, "empty", [])

    def test_favourites(self):
        library = Library()
        track = make_track("A", "aaaaaaaaaaa")
        self.assertTrue(library.add_favourite(7, track))
        self.assertFalse(library.add_favourite(7, track))  # already there
        library.add_favourite(7, make_track("B", "bbbbbbbbbbb"))
        self.assertEqual([t.title for t in library.favourites(7)], ["A", "B"])
        self.assertEqual(library.remove_favourite(7, 1).title, "A")
        self.assertIsNone(library.remove_favourite(7, 9))
        self.assertEqual(library.clear_favourites(7), 1)
        self.assertEqual(library.favourites(7), [])

    def test_json_persistence_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "library.json")
            library = Library(path)
            library.save_playlist(7, "gym", [make_track("A", "aaaaaaaaaaa")])
            library.add_favourite(7, make_track("B", "bbbbbbbbbbb"))
            reloaded = Library(path)
            self.assertEqual(reloaded.list_playlists(7), [("gym", 1)])
            self.assertEqual([t.title for t in reloaded.favourites(7)], ["B"])

    def test_corrupt_file_does_not_crash(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "library.json"
            path.write_text("{not json", encoding="utf-8")
            library = Library(str(path))
            self.assertEqual(library.list_playlists(7), [])


class RankingsTest(unittest.TestCase):
    def test_top_users_and_tracks(self):
        rankings = Rankings()
        rankings.record(make_track("A", "aaaaaaaaaaa", requested_by="Amane",
                                   requested_by_id=7))
        rankings.record(make_track("A", "aaaaaaaaaaa", requested_by="Amane",
                                   requested_by_id=7))
        rankings.record(make_track("B", "bbbbbbbbbbb", requested_by="Ravi",
                                   requested_by_id=8))
        rankings.record(make_track("C", "ccccccccccc", requested_by="Autoplay"))
        self.assertEqual(rankings.top_users(), [("Amane", 2), ("Ravi", 1)])
        self.assertEqual(rankings.top_tracks()[0], ("A", 2))


class RadioTest(unittest.TestCase):
    def test_stations_and_aliases(self):
        self.assertIn("lofi", STATIONS)
        self.assertEqual(get_station("gym")[0], "workout")
        self.assertEqual(get_station("Romantic")[0], "romantic")
        self.assertIsNone(get_station("nope"))


class FairQueueTest(unittest.IsolatedAsyncioTestCase):
    def make_player(self):
        return Player(bot=AsyncMock(), calls=AsyncMock(), youtube=AsyncMock())

    def test_fair_order_votes_then_arrival(self):
        tracks = [
            make_track("A", "aaaaaaaaaaa", queue_id=1),
            make_track("B", "bbbbbbbbbbb", queue_id=2),
            make_track("C", "ccccccccccc", queue_id=3),
        ]
        ordered = fair_order(tracks, {3: {10, 11}, 2: {10}})
        self.assertEqual([t.title for t in ordered], ["C", "B", "A"])
        ordered = fair_order(tracks, {})
        self.assertEqual([t.title for t in ordered], ["A", "B", "C"])

    def test_upvote_reorders_and_rules(self):
        player = self.make_player()
        player.queues[1] = deque([
            make_track("A", "aaaaaaaaaaa", queue_id=1, requested_by_id=100),
            make_track("B", "bbbbbbbbbbb", queue_id=2, requested_by_id=101),
            make_track("C", "ccccccccccc", queue_id=3, requested_by_id=102),
        ])
        player._next_queue_id = 4
        # Own track cannot be upvoted.
        status, *_ = player.upvote(1, 3, 102)
        self.assertEqual(status, "own")
        # Two votes move C to the front.
        status, track, votes, position = player.upvote(1, 3, 200)
        self.assertEqual((status, votes), ("ok", 1))
        status, track, votes, position = player.upvote(
            1, [t.title for t in player.queues[1]].index("C") + 1, 201
        )
        self.assertEqual((status, votes, position), ("ok", 2, 1))
        self.assertEqual(player.queues[1][0].title, "C")
        # Duplicate vote rejected, missing position rejected.
        status, *_ = player.upvote(1, 1, 200)
        self.assertEqual(status, "duplicate")
        status, *_ = player.upvote(1, 99, 200)
        self.assertEqual(status, "missing")

    async def test_new_arrival_does_not_jump_upvoted(self):
        player = self.make_player()
        player.current[1] = make_track("Now", "nnnnnnnnnnn")
        player.queues[1] = deque([
            make_track("Voted", "vvvvvvvvvvv", queue_id=1, requested_by_id=100),
        ])
        player.upvotes[1][1] = {200, 201}
        player._next_queue_id = 2
        position = await player.play_or_queue(
            1, make_track("New", "nnnnnnnnnn2", requested_by_id=101)
        )
        self.assertEqual(position, 2)
        self.assertEqual([t.title for t in player.queues[1]], ["Voted", "New"])


class PlayerEffectsSleepTest(unittest.IsolatedAsyncioTestCase):
    def make_player(self):
        youtube = MagicMock()
        youtube.resolve = MagicMock(
            side_effect=lambda q, by="", kind="audio": make_track(
                "Song", "dQw4w9WgXcQ", requested_by=by, kind=kind,
                stream_url="https://stream.example/audio",
            )
        )
        player = Player(bot=AsyncMock(), calls=AsyncMock(), youtube=youtube)
        return player

    async def test_effect_and_speed_reach_ffmpeg_parameters(self):
        player = self.make_player()
        player.effect[1] = "nightcore"
        player.speed[1] = 1.5
        track = make_track(requested_by="Amane", requested_by_id=7)
        await player._start(1, track)
        stream = player.calls.play.call_args.args[1]
        params = stream._ffmpeg_parameters
        self.assertIn("--audio ---mid -af ", params)
        self.assertIn("asetrate=48000*1.25", params)
        self.assertTrue(params.endswith(",atempo=1.5"), params)
        # Rankings recorded with the requester preserved through resolve.
        self.assertEqual(player.rankings.top_users(), [("Amane", 1)])

    async def test_apply_audio_settings_restarts_current(self):
        player = self.make_player()
        self.assertFalse(await player.apply_audio_settings(1))
        player.current[1] = make_track()
        player.effect[1] = "bass"
        self.assertTrue(await player.apply_audio_settings(1))
        stream = player.calls.play.call_args.args[1]
        self.assertIn("bass=g=10", stream._ffmpeg_parameters)

    async def test_sleep_timer_fires_and_cancels(self):
        player = self.make_player()
        player.current[1] = make_track()
        player.set_sleep_timer(1, 0.05)
        self.assertIsNotNone(player.sleep_remaining(1))
        await asyncio.sleep(0.15)
        self.assertNotIn(1, player.current)
        self.assertIsNone(player.sleep_remaining(1))
        player.bot.send_message.assert_awaited()

        player.current[1] = make_track()
        player.set_sleep_timer(1, 60)
        self.assertTrue(player.cancel_sleep_timer(1))
        self.assertIsNone(player.sleep_remaining(1))
        await asyncio.sleep(0.05)
        self.assertIn(1, player.current)  # cancelled timer did not stop


class InlineSearchTest(unittest.IsolatedAsyncioTestCase):
    async def test_inline_results_send_play_command(self):
        os.environ.setdefault("API_ID", "1234567")
        os.environ.setdefault("API_HASH", "test")
        os.environ.setdefault("BOT_TOKEN", "test")
        os.environ.setdefault("SESSION_STRING", "test")
        from app import main

        main.youtube = MagicMock()
        main.youtube.search_many = MagicMock(return_value=[
            make_track("Kesariya", "aaaaaaaaaaa"),
            make_track("Tum Hi Ho", "bbbbbbbbbbb"),
        ])
        query = MagicMock()
        query.query = "kesariya"
        query.answer = AsyncMock()
        await main.inline_handler(MagicMock(), query)
        results = query.answer.call_args.args[0]
        self.assertEqual(len(results), 2)
        self.assertEqual(
            results[0].input_message_content.message_text, "/play aaaaaaaaaaa"
        )

    async def test_inline_empty_query_shows_hint(self):
        os.environ.setdefault("API_ID", "1234567")
        os.environ.setdefault("API_HASH", "test")
        os.environ.setdefault("BOT_TOKEN", "test")
        os.environ.setdefault("SESSION_STRING", "test")
        from app import main

        query = MagicMock()
        query.query = ""
        query.answer = AsyncMock()
        await main.inline_handler(MagicMock(), query)
        results = query.answer.call_args.args[0]
        self.assertEqual(len(results), 1)


class UiTest(unittest.TestCase):
    def all_buttons(self, markup):
        return [b for row in markup.inline_keyboard for b in row]

    def test_help_grouped_and_short(self):
        self.assertEqual(
            set(HELP_PAGES),
            {"home", "play", "queue", "library", "effects", "radio", "admin"},
        )
        for page, (_, body) in HELP_PAGES.items():
            self.assertLess(len(body), 700, page)
            self.assertEqual(help_text(page), body)
        home = self.all_buttons(help_keyboard("home"))
        self.assertEqual(len(home), 6)
        self.assertTrue(all(b.callback_data.startswith("menu:help:") for b in home))
        back = self.all_buttons(help_keyboard("play"))
        self.assertEqual(back[0].callback_data, "menu:help:home")

    def test_callback_data_within_telegram_limit(self):
        markups = [
            help_keyboard("home"), player_keyboard(), effect_keyboard("bass"),
            speed_keyboard(1.25), radio_keyboard(), sleep_keyboard(),
            queue_keyboard([make_track(queue_id=123)]),
            playlist_keyboard(["gym", "sad songs"]),
            favourites_keyboard(5),
        ]
        for markup in markups:
            for button in self.all_buttons(markup):
                self.assertLessEqual(
                    len(button.callback_data.encode()), 64, button.callback_data
                )

    def test_player_card_buttons(self):
        data = [b.callback_data for b in self.all_buttons(player_keyboard())]
        for expected in (
            "ctl:pause", "ctl:skip", "ctl:stop", "ctl:voteskip", "ctl:fav",
            "ctl:queue", "ctl:loop", "ctl:effectmenu", "ctl:radiomenu",
            "ctl:sleepmenu", "ctl:lyrics",
        ):
            self.assertIn(expected, data)

    def test_current_choices_marked(self):
        effect = self.all_buttons(effect_keyboard("lofi"))
        self.assertTrue(any(b.text.startswith("✅") and b.callback_data == "eff:lofi"
                            for b in effect))
        speed = self.all_buttons(speed_keyboard(1.5))
        self.assertTrue(any(b.text.startswith("✅") and b.callback_data == "spd:1.5"
                            for b in speed))

    def test_upvote_by_id(self):
        player = Player(bot=AsyncMock(), calls=AsyncMock(), youtube=AsyncMock())
        player.queues[1] = deque([
            make_track("A", "aaaaaaaaaaa", queue_id=11, requested_by_id=100),
            make_track("B", "bbbbbbbbbbb", queue_id=12, requested_by_id=101),
        ])
        status, track, votes, position = player.upvote_by_id(1, 12, 200)
        self.assertEqual((status, votes, position), ("ok", 1, 1))
        self.assertEqual(player.upvote_by_id(1, 999, 200)[0], "missing")


class MenuEditTest(unittest.IsolatedAsyncioTestCase):
    async def test_help_menu_edits_same_message(self):
        os.environ.setdefault("API_ID", "1234567")
        os.environ.setdefault("API_HASH", "test")
        os.environ.setdefault("BOT_TOKEN", "test")
        os.environ.setdefault("SESSION_STRING", "test")
        from app import main

        query = MagicMock()
        query.data = "menu:help:effects"
        query.answer = AsyncMock()
        query.message = MagicMock()
        query.message.edit_text = AsyncMock()
        query.message.reply_text = AsyncMock()
        await main.menu_callback_handler(MagicMock(), query)
        query.message.edit_text.assert_awaited_once()
        query.message.reply_text.assert_not_awaited()
        edited = query.message.edit_text.call_args.args[0]
        self.assertIn("/effect", edited)


if __name__ == "__main__":
    unittest.main()
