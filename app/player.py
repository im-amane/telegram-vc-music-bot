from __future__ import annotations

import asyncio
import html
import logging
import random
import time
from collections import defaultdict, deque
from dataclasses import replace

from pyrogram import Client
from pytgcalls import PyTgCalls
from pytgcalls.exceptions import NoActiveGroupCall, NotInCallError
from pytgcalls.types import AudioQuality, MediaStream, VideoQuality

from .effects import build_ffmpeg_parameters, effect_label
from .library import Rankings
from .ui import player_keyboard
from .youtube import Track, TrackError, YouTube, format_duration

log = logging.getLogger(__name__)


class PlayerError(Exception):
    """User-friendly playback failure."""


def voteskip_threshold(listeners: int) -> int:
    """Votes needed to skip: half the listeners (rounded up), at least 1.

    A lone listener must be able to skip alone — a minimum of 2 would
    make vote-skip impossible in a 1-listener voice chat.
    """
    return max(1, (max(1, listeners) + 1) // 2)


def fair_order(tracks: list[Track], upvotes: dict[int, set[int]]) -> list[Track]:
    """Fair DJ queue order: most upvoted first, ties keep arrival order.

    ``queue_id`` grows with arrival, so it is the stable tiebreak —
    a song nobody voted for never jumps ahead of an older one, and
    equal-vote songs stay first-come-first-served.
    """
    return sorted(
        tracks,
        key=lambda t: (-len(upvotes.get(t.queue_id, ())), t.queue_id),
    )


class Player:
    """Per-chat queue + voice-chat playback state."""

    def __init__(self, bot: Client, calls: PyTgCalls, youtube: YouTube):
        self.bot = bot
        self.calls = calls
        self.youtube = youtube
        self.queues: dict[int, deque[Track]] = defaultdict(deque)
        self.current: dict[int, Track] = {}
        self.autoplay: dict[int, bool] = defaultdict(bool)
        self.loop_mode: dict[int, str] = defaultdict(lambda: "off")  # off|track|queue
        self.votes: dict[int, set[int]] = defaultdict(set)
        self.history: dict[int, deque[str]] = defaultdict(lambda: deque(maxlen=20))
        self.history_tracks: dict[int, deque[Track]] = defaultdict(
            lambda: deque(maxlen=20)
        )
        self.played_count = 0
        self.served_chats: set[int] = set()
        self._locks: dict[int, asyncio.Lock] = defaultdict(asyncio.Lock)
        # Audio effect preset + speed per chat (see app/effects.py).
        self.effect: dict[int, str] = defaultdict(lambda: "off")
        self.speed: dict[int, float] = defaultdict(lambda: 1.0)
        # Fair DJ queue: queue_id -> user ids who upvoted that track.
        self.upvotes: dict[int, dict[int, set[int]]] = defaultdict(dict)
        self._next_queue_id = 1
        # Sleep timer per chat: task + monotonic deadline.
        self._sleep_tasks: dict[int, asyncio.Task] = {}
        self._sleep_deadlines: dict[int, float] = {}
        self.rankings = Rankings()

    def set_autoplay(self, chat_id: int, enabled: bool) -> None:
        self.autoplay[chat_id] = enabled

    def set_loop(self, chat_id: int, mode: str) -> str:
        if mode not in ("off", "track", "queue"):
            mode = "off"
        self.loop_mode[chat_id] = mode
        return mode

    def shuffle(self, chat_id: int) -> int:
        items = list(self.queues[chat_id])
        random.shuffle(items)
        # New arrival order, so upvote tiebreaks follow the shuffle.
        self.queues[chat_id] = deque(self._stamp(t) for t in items)
        return len(items)

    def remove(self, chat_id: int, position: int) -> Track | None:
        items = list(self.queues[chat_id])
        if position < 1 or position > len(items):
            return None
        removed = items.pop(position - 1)
        self.queues[chat_id] = deque(items)
        self.upvotes[chat_id].pop(removed.queue_id, None)
        return removed

    def clear_queue(self, chat_id: int) -> int:
        count = len(self.queues[chat_id])
        self.queues[chat_id].clear()
        self.upvotes[chat_id].clear()
        return count

    def _stamp(self, track: Track) -> Track:
        stamped = replace(track, queue_id=self._next_queue_id)
        self._next_queue_id += 1
        return stamped

    def upvote(
        self, chat_id: int, position: int, user_id: int
    ) -> tuple[str, Track | None, int, int]:
        """Upvote the queued track at ``position`` (1-based).

        Returns (status, track, votes, new_position) where status is
        "ok" | "missing" | "own" | "duplicate".  The queue is then
        reordered fairly: most upvoted first, arrival order on ties.
        """
        items = list(self.queues[chat_id])
        if position < 1 or position > len(items):
            return "missing", None, 0, 0
        return self._upvote_track(chat_id, items, items[position - 1], user_id)

    def upvote_by_id(
        self, chat_id: int, queue_id: int, user_id: int
    ) -> tuple[str, Track | None, int, int]:
        """Upvote by stable queue_id (inline buttons ke liye)."""
        items = list(self.queues[chat_id])
        track = next((t for t in items if t.queue_id == queue_id), None)
        if track is None:
            return "missing", None, 0, 0
        return self._upvote_track(chat_id, items, track, user_id)

    def _upvote_track(self, chat_id, items, track, user_id):
        position = next(
            i for i, t in enumerate(items, 1) if t.queue_id == track.queue_id
        )
        if track.requested_by_id and track.requested_by_id == user_id:
            return "own", track, len(self.upvotes[chat_id].get(track.queue_id, ())), position
        voters = self.upvotes[chat_id].setdefault(track.queue_id, set())
        if user_id in voters:
            return "duplicate", track, len(voters), position
        voters.add(user_id)
        ordered = fair_order(items, self.upvotes[chat_id])
        self.queues[chat_id] = deque(ordered)
        new_position = next(
            i for i, t in enumerate(ordered, 1) if t.queue_id == track.queue_id
        )
        return "ok", track, len(voters), new_position

    def votes_for(self, chat_id: int, track: Track) -> int:
        return len(self.upvotes[chat_id].get(track.queue_id, ()))

    async def play_or_queue(self, chat_id: int, track: Track) -> int:
        """Return 0 if playing now, otherwise queue position (1-based)."""
        async with self._locks[chat_id]:
            if chat_id in self.current:
                stamped = self._stamp(track)
                self.queues[chat_id].append(stamped)
                # A new arrival must not jump ahead of upvoted songs.
                self.queues[chat_id] = deque(
                    fair_order(list(self.queues[chat_id]), self.upvotes[chat_id])
                )
                return next(
                    i
                    for i, t in enumerate(self.queues[chat_id], 1)
                    if t.queue_id == stamped.queue_id
                )
            await self._start(chat_id, track)
            return 0

    async def play_many(self, chat_id: int, tracks: list[Track]) -> int:
        """Queue a playlist/album. Return how many tracks were accepted."""
        if not tracks:
            return 0
        async with self._locks[chat_id]:
            if chat_id in self.current:
                self.queues[chat_id].extend(self._stamp(t) for t in tracks)
                self.queues[chat_id] = deque(
                    fair_order(list(self.queues[chat_id]), self.upvotes[chat_id])
                )
                return len(tracks)
            first, rest = tracks[0], tracks[1:]
            await self._start(chat_id, first)
            self.queues[chat_id].extend(self._stamp(t) for t in rest)
            return len(tracks)

    async def _start(self, chat_id: int, track: Track, announce: bool = True, seek_seconds: int = 0) -> None:
        # Re-resolve so the stream URL is fresh even after waiting in queue.
        fresh = await asyncio.to_thread(
            self.youtube.resolve,
            track.video_id or track.title,
            track.requested_by,
            track.kind,
        )
        # Re-resolving drops who asked for it; keep that for rankings
        # and the fair queue.
        fresh = replace(
            fresh,
            requested_by_id=track.requested_by_id,
            queue_id=track.queue_id,
        )
        ffmpeg_parameters = build_ffmpeg_parameters(
            seek_seconds=seek_seconds,
            effect=self.effect[chat_id],
            speed=self.speed[chat_id],
        )
        if fresh.kind == "video":
            stream = MediaStream(
                fresh.stream_url,
                audio_parameters=AudioQuality.HIGH,
                video_parameters=VideoQuality.SD_480p,
                audio_path=fresh.audio_url or None,
                video_flags=MediaStream.Flags.REQUIRED,
                headers=fresh.http_headers or None,
                ffmpeg_parameters=ffmpeg_parameters,
            )
        else:
            stream = MediaStream(
                fresh.stream_url,
                audio_parameters=AudioQuality.HIGH,
                video_flags=MediaStream.Flags.IGNORE,
                headers=fresh.http_headers or None,
                ffmpeg_parameters=ffmpeg_parameters,
            )
        try:
            await self.calls.play(chat_id, stream)
        except NoActiveGroupCall as exc:
            raise PlayerError(
                "Voice chat chalu nahi hai. Pehle group mein voice chat start "
                "karo, phir /play karo."
            ) from exc
        except Exception as exc:  # noqa: BLE001
            log.exception("calls.play failed in %s", chat_id)
            raise PlayerError(
                "Voice chat join nahi ho paya. Assistant account group mein hai "
                "aur voice chat chalu hai, ye check karke dobara try karo."
            ) from exc
        self.current[chat_id] = fresh
        if announce:  # seek (announce=False) par purane votes bane rahein
            self.votes[chat_id].clear()
        if announce:  # seek par dobara count nahi
            self.played_count += 1
            self.served_chats.add(chat_id)
            self.rankings.record(fresh)
            self.upvotes[chat_id].pop(fresh.queue_id, None)
            if fresh.video_id:
                self.history[chat_id].append(fresh.video_id)
            self.history_tracks[chat_id].append(fresh)
        if announce:
            await self._announce(chat_id, fresh)

    async def _announce(self, chat_id: int, track: Track) -> None:
        icon = "📺" if track.kind == "video" else "🎵"
        heading = "🤖 <b>Autoplay suggestion</b>" if track.requested_by == "Autoplay" else "▶️ <b>Ab baj raha hai</b>"
        text = (
            f"{heading}\n"
            f"{icon} {html.escape(track.title)}\n"
            f"👤 {html.escape(track.uploader)} • ⏱ {format_duration(track.duration)}"
        )
        if track.requested_by and track.requested_by != "Autoplay":
            text += f"\n🙋 {html.escape(track.requested_by)} ne manga tha"
        if self.effect[chat_id] != "off" or self.speed[chat_id] != 1.0:
            text += (
                f"\n🎚️ {effect_label(self.effect[chat_id])}"
                f" • speed {self.speed[chat_id]:g}x"
            )
        buttons = player_keyboard()
        if track.thumbnail:
            try:
                await self.bot.send_photo(
                    chat_id, photo=track.thumbnail, caption=text, reply_markup=buttons
                )
                return
            except Exception:  # noqa: BLE001
                log.exception("announce photo failed in %s, text bhej raha hoon", chat_id)
        try:
            await self.bot.send_message(chat_id, text, reply_markup=buttons)
        except Exception:  # noqa: BLE001
            log.exception("announce failed in %s", chat_id)

    async def on_stream_end(self, chat_id: int) -> None:
        async with self._locks[chat_id]:
            last = self.current.pop(chat_id, None)
            await self._advance_locked(chat_id, last)

    async def skip(self, chat_id: int) -> Track | None:
        async with self._locks[chat_id]:
            last = self.current.pop(chat_id, None)
            return await self._advance_locked(chat_id, last, skipped=True)

    async def seek(self, chat_id: int, seconds: int) -> Track | None:
        async with self._locks[chat_id]:
            track = self.current.get(chat_id)
            if not track:
                return None
            if track.duration and seconds >= track.duration:
                raise PlayerError("Seek gaane ki length se aage hai.")
            await self._start(chat_id, track, announce=False, seek_seconds=seconds)
            return self.current.get(chat_id)

    async def vote_skip(self, chat_id: int, user_id: int, needed: int) -> tuple[int, int, bool]:
        async with self._locks[chat_id]:
            if chat_id not in self.current:
                return 0, needed, False
            self.votes[chat_id].add(user_id)
            votes = len(self.votes[chat_id])
            if votes < needed:
                return votes, needed, False
            last = self.current.pop(chat_id, None)
            await self._advance_locked(chat_id, last, skipped=True)
            return votes, needed, True

    async def _advance_locked(
        self, chat_id: int, last: Track | None = None, skipped: bool = False
    ) -> Track | None:
        if last is not None and self.loop_mode[chat_id] == "track" and not skipped:
            try:
                await self._start(chat_id, last)
                return self.current.get(chat_id)
            except (PlayerError, TrackError):
                pass
        if last is not None and self.loop_mode[chat_id] == "queue":
            self.queues[chat_id].append(self._stamp(last))
        while self.queues[chat_id]:
            nxt = self.queues[chat_id].popleft()
            try:
                await self._start(chat_id, nxt)
                return self.current.get(chat_id)
            except (PlayerError, TrackError) as exc:
                await self._safe_send(chat_id, f"⚠️ {html.escape(str(exc))}")
                if "Voice chat chalu nahi" in str(exc):
                    self.queues[chat_id].clear()
                    return None
        if self.autoplay[chat_id] and last is not None:
            exclude = set(self.history[chat_id]) | {
                t.video_id for t in self.queues[chat_id] if t.video_id
            }
            suggestion = await asyncio.to_thread(
                self.youtube.suggestion, last, exclude
            )
            if suggestion is not None:
                try:
                    await self._start(chat_id, suggestion)
                    return self.current.get(chat_id)
                except (PlayerError, TrackError) as exc:
                    await self._safe_send(chat_id, f"⚠️ Autoplay ruk gaya: {html.escape(str(exc))}")
        self.cancel_sleep_timer(chat_id)  # kuch baj hi nahi raha ab
        await self._leave(chat_id)
        return None

    async def apply_audio_settings(self, chat_id: int) -> bool:
        """Restart the current track so effect/speed change is audible.

        Returns True if a track was restarted.  Playback restarts from
        the beginning — the player does not track elapsed position.
        """
        async with self._locks[chat_id]:
            track = self.current.get(chat_id)
            if not track:
                return False
            await self._start(chat_id, track, announce=False)
            return True

    def set_sleep_timer(self, chat_id: int, seconds: float) -> None:
        """Stop playback after ``seconds`` (replaces any old timer)."""
        self.cancel_sleep_timer(chat_id)
        self._sleep_deadlines[chat_id] = time.monotonic() + seconds
        self._sleep_tasks[chat_id] = asyncio.get_running_loop().create_task(
            self._sleep_fire(chat_id, seconds)
        )

    async def _sleep_fire(self, chat_id: int, seconds: float) -> None:
        try:
            await asyncio.sleep(seconds)
        except asyncio.CancelledError:
            return
        self._sleep_tasks.pop(chat_id, None)
        self._sleep_deadlines.pop(chat_id, None)
        await self.stop(chat_id)
        await self._safe_send(
            chat_id, "😴 Sleep timer khatam — gaana band kar diya. Good night!"
        )

    def cancel_sleep_timer(self, chat_id: int) -> bool:
        task = self._sleep_tasks.pop(chat_id, None)
        self._sleep_deadlines.pop(chat_id, None)
        if task is None or task.done():
            return False
        if task is not asyncio.current_task():
            task.cancel()
        return True

    def sleep_remaining(self, chat_id: int) -> float | None:
        deadline = self._sleep_deadlines.get(chat_id)
        if deadline is None:
            return None
        remaining = deadline - time.monotonic()
        return remaining if remaining > 0 else None

    async def stop(self, chat_id: int) -> None:
        self.cancel_sleep_timer(chat_id)
        async with self._locks[chat_id]:
            self.queues[chat_id].clear()
            self.current.pop(chat_id, None)
            self.autoplay[chat_id] = False  # stop means stop, autoplay bhi
            self.loop_mode[chat_id] = "off"
            self.votes[chat_id].clear()
            self.upvotes[chat_id].clear()
            await self._leave(chat_id)

    async def _leave(self, chat_id: int) -> None:
        try:
            await self.calls.leave_call(chat_id)
        except (NotInCallError, Exception):  # noqa: BLE001
            pass

    async def pause(self, chat_id: int) -> bool:
        return bool(await self.calls.pause(chat_id))

    async def resume(self, chat_id: int) -> bool:
        return bool(await self.calls.resume(chat_id))

    async def set_volume(self, chat_id: int, volume: int) -> None:
        await self.calls.change_volume_call(chat_id, max(0, min(200, volume)))

    async def _safe_send(self, chat_id: int, text: str) -> None:
        try:
            await self.bot.send_message(chat_id, text)
        except Exception:  # noqa: BLE001
            log.exception("send failed in %s", chat_id)
