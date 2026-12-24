from __future__ import annotations

import asyncio
import html
import logging
import random
import tempfile
import time
from dataclasses import replace
from pathlib import Path

from aiohttp import web
from pyrogram import Client, filters, idle
from pyrogram.enums import ChatMemberStatus, ChatType, ParseMode
from pyrogram.errors import UserNotParticipant
from pyrogram.handlers import CallbackQueryHandler, InlineQueryHandler, MessageHandler
from pyrogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQuery,
    InlineQueryResultArticle,
    InputTextMessageContent,
    Message,
)
from pytgcalls import PyTgCalls, filters as call_filters
from pytgcalls.types import StreamEnded

from .config import Config
from .gate import gate_card, gate_next, special_missing
from .effects import PRESETS, effect_label, normalize_effect, parse_speed
from .library import Library, LibraryError
from .lyrics import LyricsError, fetch_lyrics
from .player import Player, PlayerError, voteskip_threshold
from .radio import STATION_TRACKS, get_station
from .spotify import Spotify, SpotifyError, parse_spotify
from .ui import (
    effect_keyboard,
    favourites_keyboard,
    help_keyboard,
    help_text,
    playlist_keyboard,
    queue_keyboard,
    radio_keyboard,
    sleep_keyboard,
    speed_keyboard,
)
from .youtube import Track, TrackError, YouTube, format_duration, parse_seek

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger(__name__)

config = Config.from_env()

# Created inside main(): pyrofork schedules handler registration on the
# running event loop, so clients must not be built at import time.
bot: Client
assistant: Client
calls: PyTgCalls
player: Player
youtube = YouTube(config.max_duration_seconds, config.cookies_file)
spotify = Spotify(config.spotify_client_id, config.spotify_client_secret)
library = Library(config.library_file)
assistant_username: str | None = None
assistant_id: int | None = None

HELP_TEXT = help_text("home")  # grouped menu, app/ui.py


async def _gate_ok(client: Client, message: Message) -> bool:
    return True  # soft cross-links only, join force nahi

async def gate_callback_handler(client: Client, query: CallbackQuery) -> None:
    if query.data == "gatecancel":
        await query.answer("✖ Cancelled")
        await query.message.delete()
        return
    missing = await gate_next(client, query.from_user.id, config.owner_id)
    if missing:
        await query.answer("Abhi join nahi dikha.", show_alert=True)
        text, kb = gate_card(missing)
        await query.message.edit_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)
        return
    await query.answer("✅ Welcome!")
    await query.message.edit_text(HELP_TEXT, parse_mode=ParseMode.HTML,
                                  reply_markup=help_keyboard("home"))

async def start_handler(client: Client, message: Message) -> None:
    if not await _gate_ok(client, message):
        return
    await message.reply_text(
        HELP_TEXT, parse_mode=ParseMode.HTML, reply_markup=help_keyboard("home")
    )


async def ping_handler(_: Client, message: Message) -> None:
    await message.reply_text("🏓 Pong! Bot aur assistant dono online hain.")


async def _is_admin_user(message: Message, user) -> bool:
    original_user = message.from_user
    message.from_user = user
    try:
        return await is_admin(message)
    finally:
        message.from_user = original_user


def _with_requester(track: Track, user) -> Track:
    """Stamp who asked for a track (rankings + fair queue ke liye)."""
    if user is None:
        return track
    return replace(
        track,
        requested_by=track.requested_by or (user.first_name or ""),
        requested_by_id=user.id,
    )


async def ensure_assistant_in_chat(message: Message) -> None:
    """Assistant (user account) must be a group member to join the VC."""
    chat = message.chat
    try:
        me_id = assistant_id or (await assistant.get_me()).id
        await assistant.get_chat_member(chat.id, me_id)
        return
    except UserNotParticipant:
        pass
    if chat.username:
        try:
            await assistant.join_chat(chat.username)
            return
        except Exception:  # noqa: BLE001
            log.exception("assistant could not join @%s", chat.username)
    name = f"@{assistant_username}" if assistant_username else "assistant account"
    raise PlayerError(
        f"Assistant ({name}) is group mein nahi hai. Use group mein add karo, "
        "phir /play karo."
    )


async def play_handler(client: Client, message: Message) -> None:
    if not await _gate_ok(client, message):
        return
    query = " ".join(message.command[1:]).strip()
    if not query:
        await message.reply_text("Song ka naam bhi likho.\nExample: /play Kesariya")
        return
    status = await message.reply_text("🔎 Song dhoondh raha hoon…")
    requester = message.from_user.first_name if message.from_user else ""
    try:
        await ensure_assistant_in_chat(message)
        ref = parse_spotify(query)
        if ref:
            await _play_spotify_ref(message, status, ref, requester)
            return
        track = _with_requester(
            await asyncio.to_thread(youtube.resolve, query, requester),
            message.from_user,
        )
        position = await player.play_or_queue(message.chat.id, track)
    except (TrackError, PlayerError, SpotifyError) as exc:
        await status.edit_text(f"⚠️ {exc}")
        return
    except Exception:  # noqa: BLE001
        log.exception("play failed")
        await status.edit_text("⚠️ Kuch gadbad ho gayi. Dobara try karo.")
        return

    if position == 0:
        await status.delete()  # player already announced "now playing"
    else:
        await status.edit_text(
            f"📥 Queue mein <b>#{position}</b> par lag gaya:\n"
            f"🎵 {html.escape(track.title)} ({format_duration(track.duration)})",
            parse_mode=ParseMode.HTML,
        )


async def _play_spotify_ref(message: Message, status: Message, ref, requester: str, kind: str = "audio") -> None:
    name, tracks = await spotify.resolve_ref(ref, requester)
    tracks = [_with_requester(t, message.from_user) for t in tracks]
    if kind != "audio":
        tracks = [replace(t, kind=kind) for t in tracks]
    if len(tracks) == 1:
        position = await player.play_or_queue(message.chat.id, tracks[0])
        if position == 0:
            await status.delete()
        else:
            await status.edit_text(
                f"📥 Queue mein <b>#{position}</b> par lag gaya:\n"
                f"🟢 {html.escape(tracks[0].title)}",
                parse_mode=ParseMode.HTML,
            )
        return
    count = await player.play_many(message.chat.id, tracks)
    await status.edit_text(
        f"🟢 <b>{html.escape(name)}</b> se <b>{count}</b> gaane queue mein lag gaye.\n"
        "Pehla gaana bajna shuru ho gaya hai / queue mein hai.",
        parse_mode=ParseMode.HTML,
    )


async def spotify_handler(_: Client, message: Message) -> None:
    query = " ".join(message.command[1:]).strip()
    if not query:
        await message.reply_text(
            "Spotify par kya search karna hai?\nExample: /spotify Kesariya\n"
            "Ya Spotify link seedha /play ke saath bhejo."
        )
        return
    ref = parse_spotify(query)
    if ref:  # /spotify <link> bhi chalega
        status = await message.reply_text("🟢 Spotify se la raha hoon…")
        requester = message.from_user.first_name if message.from_user else ""
        try:
            await ensure_assistant_in_chat(message)
            await _play_spotify_ref(message, status, ref, requester)
        except (TrackError, PlayerError, SpotifyError) as exc:
            await status.edit_text(f"⚠️ {exc}")
        return

    status = await message.reply_text("🟢 Spotify par search kar raha hoon…")
    try:
        tracks = await spotify.search_tracks(query, limit=5)
    except SpotifyError as exc:
        await status.edit_text(f"⚠️ {exc}")
        return
    lines = ["🟢 <b>Spotify results — ek choose karo:</b>", ""]
    buttons = []
    for i, track in enumerate(tracks, 1):
        lines.append(
            f"{i}. {html.escape(track.title)} ({format_duration(track.duration)})"
        )
        ref_i = parse_spotify(track.webpage_url)
        if ref_i:
            buttons.append(
                [InlineKeyboardButton(f"{i}. {track.title[:45]}",
                                      callback_data=f"splay:{ref_i.spotify_id}")]
            )
    await status.edit_text(
        "\n".join(lines),
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup(buttons) if buttons else None,
    )


async def spotify_callback_handler(_: Client, query: CallbackQuery) -> None:
    await query.answer()
    if not query.data or not query.message:
        return
    spotify_id = query.data.removeprefix("splay:")
    message = query.message
    requester = query.from_user.first_name if query.from_user else ""
    status = await message.reply_text("🟢 Spotify track la raha hoon…")
    try:
        await ensure_assistant_in_chat(message)
        track = _with_requester(
            await spotify.track(spotify_id, requester), query.from_user
        )
        position = await player.play_or_queue(message.chat.id, track)
    except (TrackError, PlayerError, SpotifyError) as exc:
        await status.edit_text(f"⚠️ {exc}")
        return
    if position == 0:
        await status.delete()
    else:
        await status.edit_text(
            f"📥 Queue mein <b>#{position}</b> par lag gaya:\n🟢 {html.escape(track.title)}",
            parse_mode=ParseMode.HTML,
        )


async def play_private_handler(_: Client, message: Message) -> None:
    await message.reply_text(
        "Voice chat group mein hota hai 🙂 Bot ko group mein add karo, "
        "voice chat start karo, phir wahan /play karo."
    )


async def vplay_handler(_: Client, message: Message) -> None:
    """MP4 video voice chat mein chalao."""
    query = " ".join(message.command[1:]).strip()
    if not query:
        await message.reply_text("Video/song ka naam bhi likho.\nExample: /vplay Kesariya")
        return
    status = await message.reply_text("📺 Video dhoondh raha hoon…")
    requester = message.from_user.first_name if message.from_user else ""
    try:
        await ensure_assistant_in_chat(message)
        ref = parse_spotify(query)
        if ref:
            await _play_spotify_ref(message, status, ref, requester, kind="video")
            return
        track = _with_requester(
            await asyncio.to_thread(youtube.resolve, query, requester, "video"),
            message.from_user,
        )
        position = await player.play_or_queue(message.chat.id, track)
    except (TrackError, PlayerError, SpotifyError) as exc:
        await status.edit_text(f"⚠️ {exc}")
        return
    except Exception:  # noqa: BLE001
        log.exception("vplay failed")
        await status.edit_text("⚠️ Video play nahi ho paya. Dobara try karo.")
        return
    if position == 0:
        await status.delete()
    else:
        await status.edit_text(
            f"📥 Queue mein <b>#{position}</b> par lag gaya:\n📺 {html.escape(track.title)}",
            parse_mode=ParseMode.HTML,
        )


_download_semaphore = asyncio.Semaphore(1)
_download_cooldown: dict[int, float] = {}


async def download_handler(client: Client, message: Message) -> None:
    uid = message.from_user.id if message.from_user else 0
    missing = await special_missing(client, uid, "📣", "Announcements",
                                    "AniWorldAnnouncements", config.owner_id)
    if missing:
        text, kb = gate_card(missing)
        await message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)
        return
    """MP3 download karke chat mein bhejo (group ya private dono)."""
    query = " ".join(message.command[1:]).strip()
    if not query:
        await message.reply_text("Song ka naam bhi likho.\nExample: /download Kesariya")
        return
    user_id = message.from_user.id if message.from_user else 0
    wait = 15 - (time.monotonic() - _download_cooldown.get(user_id, 0.0))
    if wait > 0:
        await message.reply_text(f"⏳ {int(wait) + 1} second ruko, phir download karo.")
        return
    _download_cooldown[user_id] = time.monotonic()

    ref = parse_spotify(query)
    if ref and ref.kind != "track":
        await message.reply_text(
            "Download ke liye ek gaana chahiye — Spotify track link ya song ka naam bhejo."
        )
        return
    status = await message.reply_text("⬇️ MP3 download ho raha hai…")
    requester = message.from_user.first_name if message.from_user else ""
    try:
        if ref:
            spotify_track = await spotify.track(ref.spotify_id, requester)
            query = spotify_track.title
        if _download_semaphore.locked():
            await status.edit_text("⏳ Queue mein ho, pehla download khatam hote hi bhejta hoon.")
        async with _download_semaphore:
            with tempfile.TemporaryDirectory(prefix="musicbot-") as tmp:
                track, path = await asyncio.to_thread(
                    youtube.download_mp3, query, Path(tmp), requester
                )
                await status.edit_text("📤 Bhej raha hoon…")
                await message.reply_audio(
                    audio=str(path),
                    title=track.title[:64],
                    performer=track.uploader[:64],
                    duration=track.duration or 0,
                    caption=f"🎵 <b>{html.escape(track.title)}</b>",
                    parse_mode=ParseMode.HTML,
                )
        await status.delete()
    except (TrackError, SpotifyError) as exc:
        await status.edit_text(f"⚠️ {exc}")
    except Exception:  # noqa: BLE001
        log.exception("download failed")
        await status.edit_text("⚠️ Download fail ho gaya. Dobara try karo.")


async def autoplay_handler(_: Client, message: Message) -> None:
    args = [a.lower() for a in message.command[1:]]
    chat_id = message.chat.id
    if not args:
        state = "ON 🤖" if player.autoplay[chat_id] else "OFF"
        await message.reply_text(
            f"Autoplay abhi <b>{state}</b> hai.\n"
            "Queue khatam hone par similar gaana khud bajega.\n"
            "<code>/autoplay on</code> ya <code>/autoplay off</code> (admin)",
            parse_mode=ParseMode.HTML,
        )
        return
    if not await is_admin(message):
        await message.reply_text("⛔ Autoplay sirf group admins badal sakte hain.")
        return
    if args[0] in ("on", "enable", "yes"):
        player.set_autoplay(chat_id, True)
        await message.reply_text(
            "🤖 Autoplay <b>ON</b> — queue khatam hote hi suggestion bajega. "
            "Band karne ke liye /autoplay off ya /stop.",
            parse_mode=ParseMode.HTML,
        )
    elif args[0] in ("off", "disable", "no"):
        player.set_autoplay(chat_id, False)
        await message.reply_text("Autoplay <b>OFF</b> ho gaya.", parse_mode=ParseMode.HTML)
    else:
        await message.reply_text("Example: /autoplay on  ya  /autoplay off")


async def control_callback_handler(_: Client, query: CallbackQuery) -> None:
    """Now-playing message ke Pause/Resume/Skip/Stop buttons."""
    if not query.data or not query.message:
        return
    action = query.data.removeprefix("ctl:")
    message = query.message
    if action == "voteskip":
        if message.chat.id not in player.current:
            await query.answer("Kuch baj nahi raha.")
            return
        needed = await voteskip_needed(message.chat.id)
        votes, needed, skipped = await player.vote_skip(
            message.chat.id, query.from_user.id, needed
        )
        await query.answer(
            "⏭️ Skip ho gaya!" if skipped else f"🗳️ Vote mil gaya ({votes}/{needed})"
        )
        if skipped:
            await message.reply_text("⏭️ Vote se skip ho gaya!")
        return
    if action == "fav":
        current = player.current.get(message.chat.id)
        if not current:
            await query.answer("Kuch baj nahi raha.")
            return
        try:
            added = library.add_favourite(query.from_user.id, current)
        except LibraryError as exc:
            await query.answer(f"⚠️ {exc}", show_alert=True)
            return
        await query.answer(
            "❤️ Favourites mein add ho gaya! /fav play se bajao."
            if added
            else "❤️ Ye pehle se tumhare favourites mein hai."
        )
        return
    if action == "queue":
        await query.answer()
        await message.reply_text(
            queue_text(message.chat.id),
            parse_mode=ParseMode.HTML,
            reply_markup=queue_keyboard(list(player.queues[message.chat.id])),
        )
        return
    if action in ("effectmenu", "radiomenu", "sleepmenu"):
        await query.answer()
        if action == "effectmenu":
            await message.reply_text(
                f"🎚️ <b>Effect</b> — abhi {effect_label(player.effect[message.chat.id])}"
                " • Admin chune 👇",
                parse_mode=ParseMode.HTML,
                reply_markup=effect_keyboard(player.effect[message.chat.id]),
            )
        elif action == "radiomenu":
            await message.reply_text(
                "📻 <b>Radio / Mood</b> — station chuno 👇",
                parse_mode=ParseMode.HTML,
                reply_markup=radio_keyboard(),
            )
        else:
            await message.reply_text(
                "😴 <b>Sleep timer</b> — Admin chune 👇",
                parse_mode=ParseMode.HTML,
                reply_markup=sleep_keyboard(),
            )
        return
    if action == "lyrics":
        current = player.current.get(message.chat.id)
        if not current:
            await query.answer("Kuch baj nahi raha.")
            return
        await query.answer("📝 Lyrics la raha hoon…")
        try:
            title, lyrics = await fetch_lyrics(current.title)
        except LyricsError as exc:
            await message.reply_text(f"⚠️ {exc}")
            return
        await message.reply_text(
            f"📝 <b>{html.escape(title)}</b>\n\n{html.escape(lyrics[:3500])}",
            parse_mode=ParseMode.HTML,
        )
        return
    # Admin check ke liye ek nakli message jaisa object chahiye: from_user badlo.
    original_user = message.from_user
    message.from_user = query.from_user
    try:
        allowed = await is_admin(message)
    finally:
        message.from_user = original_user
    if not allowed:
        await query.answer("⛔ Sirf admins ye button daba sakte hain.", show_alert=True)
        return
    chat_id = message.chat.id
    try:
        if action == "pause":
            done = await player.pause(chat_id)
            await query.answer("⏸️ Pause ho gaya." if done else "Kuch baj nahi raha.")
        elif action == "resume":
            done = await player.resume(chat_id)
            await query.answer("▶️ Resume ho gaya." if done else "Resume karne ko kuch nahi.")
        elif action == "skip":
            if chat_id not in player.current:
                await query.answer("Kuch baj nahi raha.")
            else:
                nxt = await player.skip(chat_id)
                await query.answer("⏭️ Skip ho gaya." if nxt else "⏭️ Skip — queue khaali.")
        elif action == "loop":
            order = ["off", "track", "queue"]
            mode = order[(order.index(player.loop_mode[chat_id]) + 1) % 3]
            player.set_loop(chat_id, mode)
            await query.answer(f"🔁 Loop: {mode}")
        elif action == "stop":
            await player.stop(chat_id)
            await query.answer("⏹️ Band kar diya, autoplay bhi off.")
            await message.reply_text("⏹️ Band kar diya, queue saaf, voice chat chhod diya.")
        else:
            await query.answer()
    except Exception:  # noqa: BLE001
        log.exception("control callback failed")
        await query.answer("⚠️ Kuch gadbad ho gayi.", show_alert=True)


async def loop_handler(_: Client, message: Message) -> None:
    chat_id = message.chat.id
    args = [a.lower() for a in message.command[1:]]
    if not args:
        await message.reply_text(
            f"🔁 Loop abhi <b>{player.loop_mode[chat_id]}</b> hai.\n"
            "<code>/loop track</code> ek gaana • <code>/loop queue</code> poori queue • "
            "<code>/loop off</code>",
            parse_mode=ParseMode.HTML,
        )
        return
    if not await is_admin(message):
        await message.reply_text("⛔ Loop sirf admins badal sakte hain.")
        return
    mode = {"track": "track", "song": "track", "queue": "queue",
            "all": "queue", "off": "off", "disable": "off"}.get(args[0])
    if not mode:
        await message.reply_text("Example: /loop track  ya  /loop queue  ya  /loop off")
        return
    player.set_loop(chat_id, mode)
    await message.reply_text(f"🔁 Loop <b>{mode}</b> set ho gaya.", parse_mode=ParseMode.HTML)


async def seek_handler(_: Client, message: Message) -> None:
    if not await is_admin(message):
        await message.reply_text("⛔ Seek sirf admins kar sakte hain.")
        return
    args = message.command[1:]
    seconds = parse_seek(args[0]) if args else None
    if seconds is None or seconds < 0:
        await message.reply_text("Example: /seek 1:30  ya  /seek 90")
        return
    try:
        track = await player.seek(message.chat.id, seconds)
    except (PlayerError, TrackError) as exc:
        await message.reply_text(f"⚠️ {exc}")
        return
    if not track:
        await message.reply_text("Kuch baj hi nahi raha.")
        return
    await message.reply_text(f"⏩ {format_duration(seconds)} par seek ho gaya.")


async def shuffle_handler(_: Client, message: Message) -> None:
    if not await is_admin(message):
        await message.reply_text("⛔ Shuffle sirf admins kar sakte hain.")
        return
    count = player.shuffle(message.chat.id)
    await message.reply_text(
        f"🔀 Queue ke {count} gaane shuffle ho gaye." if count else "Queue khaali hai."
    )


async def remove_handler(_: Client, message: Message) -> None:
    if not await is_admin(message):
        await message.reply_text("⛔ Queue se gaana sirf admins hata sakte hain.")
        return
    args = message.command[1:]
    if not args or not args[0].isdigit():
        await message.reply_text("Example: /remove 3  (queue mein teesra gaana)")
        return
    removed = player.remove(message.chat.id, int(args[0]))
    await message.reply_text(
        f"🗑️ Hata diya: {removed.title}" if removed else "Us number par koi gaana nahi hai."
    )


async def clearqueue_handler(_: Client, message: Message) -> None:
    if not await is_admin(message):
        await message.reply_text("⛔ Queue sirf admins saaf kar sakte hain.")
        return
    count = player.clear_queue(message.chat.id)
    await message.reply_text(f"🧹 Queue saaf — {count} gaane hataye.")


async def lyrics_handler(_: Client, message: Message) -> None:
    query = " ".join(message.command[1:]).strip()
    if not query:
        current = player.current.get(message.chat.id)
        if not current:
            await message.reply_text("Gaane ka naam likho.\nExample: /lyrics Kesariya")
            return
        query = current.title
    status = await message.reply_text("📝 Lyrics dhoondh raha hoon…")
    try:
        title, lyrics = await fetch_lyrics(query)
    except LyricsError as exc:
        await status.edit_text(f"⚠️ {exc}")
        return
    text = f"📝 <b>{html.escape(title)}</b>\n\n{html.escape(lyrics[:3500])}"
    if len(lyrics) > 3500:
        text += "\n\n…(lyrics lambe hain, itne hi dikha sakta hoon)"
    await status.edit_text(text, parse_mode=ParseMode.HTML)


async def _search_buttons(message: Message, tracks, heading: str) -> None:
    lines = [heading, ""]
    buttons = []
    for i, track in enumerate(tracks, 1):
        lines.append(f"{i}. {html.escape(track.title)} ({format_duration(track.duration)})")
        buttons.append(
            [InlineKeyboardButton(f"{i}. {track.title[:45]}",
                                  callback_data=f"yplay:{track.video_id}")]
        )
    await message.reply_text(
        "\n".join(lines), parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup(buttons),
    )


async def search_handler(_: Client, message: Message) -> None:
    query = " ".join(message.command[1:]).strip()
    if not query:
        await message.reply_text("Kya search karna hai?\nExample: /search Arijit Singh")
        return
    try:
        tracks = await asyncio.to_thread(youtube.search_many, query, 5)
    except TrackError as exc:
        await message.reply_text(f"⚠️ {exc}")
        return
    await _search_buttons(message, tracks, "🔎 <b>YouTube results — ek choose karo:</b>")


async def trending_handler(_: Client, message: Message) -> None:
    try:
        tracks = await asyncio.to_thread(youtube.trending, 5)
    except TrackError as exc:
        await message.reply_text(f"⚠️ {exc}")
        return
    await _search_buttons(message, tracks, "🔥 <b>Trending gaane — ek choose karo:</b>")


async def youtube_callback_handler(_: Client, query: CallbackQuery) -> None:
    await query.answer()
    if not query.data or not query.message:
        return
    video_id = query.data.removeprefix("yplay:")
    message = query.message
    requester = query.from_user.first_name if query.from_user else ""
    status = await message.reply_text("🔎 Song la raha hoon…")
    try:
        await ensure_assistant_in_chat(message)
        track = _with_requester(
            await asyncio.to_thread(youtube.resolve, video_id, requester),
            query.from_user,
        )
        position = await player.play_or_queue(message.chat.id, track)
    except (TrackError, PlayerError) as exc:
        await status.edit_text(f"⚠️ {exc}")
        return
    if position == 0:
        await status.delete()
    else:
        await status.edit_text(
            f"📥 Queue mein <b>#{position}</b> par lag gaya:\n🎵 {html.escape(track.title)}",
            parse_mode=ParseMode.HTML,
        )


async def voteskip_needed(chat_id: int) -> int:
    try:
        participants = await calls.get_participants(chat_id)
        count = len(participants) if participants else 0
    except Exception:  # noqa: BLE001
        count = 0
    listeners = max(1, count - 1)  # assistant ko chhod kar
    return voteskip_threshold(listeners)


async def voteskip_handler(_: Client, message: Message) -> None:
    if message.chat.id not in player.current:
        await message.reply_text("Kuch baj hi nahi raha.")
        return
    needed = await voteskip_needed(message.chat.id)
    votes, needed, skipped = await player.vote_skip(
        message.chat.id, message.from_user.id if message.from_user else 0, needed
    )
    await message.reply_text(
        "⏭️ Vote poore ho gaye — skip ho gaya!" if skipped
        else f"🗳️ Vote mil gaya ({votes}/{needed}). Aur {needed - votes} vote chahiye."
    )


async def history_handler(_: Client, message: Message) -> None:
    tracks = list(player.history_tracks[message.chat.id])[-10:]
    if not tracks:
        await message.reply_text("Abhi tak kuch baja hi nahi.")
        return
    lines = ["🕘 <b>Haal mein baje gaane</b>", ""]
    lines += [f"{i}. {html.escape(t.title)}" for i, t in enumerate(reversed(tracks), 1)]
    await message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


async def stats_handler(_: Client, message: Message) -> None:
    active = len(player.current)
    await message.reply_text(
        "📊 <b>Bot Stats</b>\n"
        f"🎵 Kul gaane baje: <b>{player.played_count}</b>\n"
        f"👥 Groups served: <b>{len(player.served_chats)}</b>\n"
        f"▶️ Abhi baj raha hai: <b>{active}</b> group(s) mein",
        parse_mode=ParseMode.HTML,
    )


def queue_text(chat_id: int) -> str:
    current = player.current.get(chat_id)
    if not current:
        return "Abhi kuch nahi baj raha. /play karke shuru karo."
    lines = [
        "▶️ <b>Ab baj raha hai</b>",
        f"🎵 {html.escape(current.title)} ({format_duration(current.duration)})",
    ]
    if player.effect[chat_id] != "off" or player.speed[chat_id] != 1.0:
        lines.append(
            f"🎚️ {effect_label(player.effect[chat_id])} • speed {player.speed[chat_id]:g}x"
        )
    remaining = player.sleep_remaining(chat_id)
    if remaining:
        lines.append(f"😴 Sleep timer: ~{max(1, round(remaining / 60))} minute baaki")
    upcoming = list(player.queues[chat_id])
    if upcoming:
        lines.append("\n📋 <b>Queue</b> — ⬆️ button se gaana upar lao")
        for i, t in enumerate(upcoming[:10], 1):
            votes = player.votes_for(chat_id, t)
            line = f"{i}. {html.escape(t.title)} ({format_duration(t.duration)})"
            if votes:
                line += f" ⬆️{votes}"
            if t.requested_by:
                line += f" — {html.escape(t.requested_by)}"
            lines.append(line)
        if len(upcoming) > 10:
            lines.append(f"…aur {len(upcoming) - 10} gaane")
    return "\n".join(lines)


async def queue_handler(_: Client, message: Message) -> None:
    chat_id = message.chat.id
    await message.reply_text(
        queue_text(chat_id),
        parse_mode=ParseMode.HTML,
        reply_markup=queue_keyboard(list(player.queues[chat_id])),
    )


async def _play_saved(message: Message, user, saved_tracks) -> int:
    await ensure_assistant_in_chat(message)
    tracks = [t.to_track(user.first_name or "", user.id) for t in saved_tracks]
    return await player.play_many(message.chat.id, tracks)


async def _play_station(message: Message, user, station) -> int:
    _, _label, query = station
    await ensure_assistant_in_chat(message)
    tracks = await asyncio.to_thread(youtube.search_many, query, STATION_TRACKS + 5)
    tracks = [
        t for t in tracks
        if not t.duration or t.duration <= config.max_duration_seconds
    ][:STATION_TRACKS]
    if not tracks:
        raise TrackError("Station ke gaane nahi mile. Dobara try karo.")
    random.shuffle(tracks)
    return await player.play_many(
        message.chat.id, [_with_requester(t, user) for t in tracks]
    )


PLAYLIST_HELP = (
    "🎧 <b>Apni Playlists</b>\n"
    "<code>/playlist save &lt;naam&gt;</code> — ab + queue save\n"
    "<code>/playlist add &lt;naam&gt; | &lt;song&gt;</code> — gaana jodo\n"
    "<code>/playlist list|show|load|delete &lt;naam&gt;</code>"
)


async def playlist_handler(_: Client, message: Message) -> None:
    user = message.from_user
    if not user:
        return
    args = message.command[1:]
    sub = args[0].lower() if args else "list"
    rest = " ".join(args[1:]).strip()
    chat_id = message.chat.id
    try:
        if sub in ("list", "ls"):
            mine = library.list_playlists(user.id)
            if not mine:
                await message.reply_text(
                    "Tumhari koi playlist nahi hai.\n" + PLAYLIST_HELP,
                    parse_mode=ParseMode.HTML,
                )
                return
            lines = ["🎧 <b>Tumhari Playlists</b>", ""]
            lines += [
                f"• <b>{html.escape(name)}</b> — {count} gaane"
                for name, count in mine
            ]
            lines.append("\n▶️ button dabao ya <code>/playlist load &lt;naam&gt;</code>")
            await message.reply_text(
                "\n".join(lines),
                parse_mode=ParseMode.HTML,
                reply_markup=playlist_keyboard([name for name, _ in mine]),
            )
        elif sub == "save":
            tracks = []
            if player.current.get(chat_id):
                tracks.append(player.current[chat_id])
            tracks += list(player.queues[chat_id])
            if not tracks:
                await message.reply_text(
                    "Abhi kuch baj nahi raha. Pehle /play karo, phir "
                    "/playlist save <naam> se ab-wala + queue save hoga."
                )
                return
            count = library.save_playlist(user.id, rest, tracks)
            await message.reply_text(
                f"💾 Playlist <b>{html.escape(rest)}</b> save ho gayi ({count} gaane).",
                parse_mode=ParseMode.HTML,
            )
        elif sub == "add":
            if "|" in rest:
                name, _, song = rest.partition("|")
                name, song = name.strip(), song.strip()
            else:
                parts = rest.split(maxsplit=1)
                name = parts[0] if parts else ""
                song = parts[1] if len(parts) > 1 else ""
            if not name or not song:
                await message.reply_text(
                    "Example: /playlist add gym | Kesariya Arijit Singh"
                )
                return
            track = await asyncio.to_thread(youtube.resolve, song, user.first_name or "")
            count = library.add_to_playlist(user.id, name, track)
            await message.reply_text(
                f"➕ <b>{html.escape(track.title)}</b> playlist "
                f"<b>{html.escape(name)}</b> mein jud gaya (kul {count}).",
                parse_mode=ParseMode.HTML,
            )
        elif sub in ("show", "view"):
            playlist = library.get_playlist(user.id, rest)
            if not playlist:
                await message.reply_text(f"Playlist “{rest}” nahi mili. /playlist list dekho.")
                return
            lines = [f"🎧 <b>{html.escape(playlist.name)}</b> ({len(playlist.tracks)} gaane)", ""]
            lines += [
                f"{i}. {html.escape(t.title)} ({format_duration(t.duration)})"
                for i, t in enumerate(playlist.tracks[:20], 1)
            ]
            if len(playlist.tracks) > 20:
                lines.append(f"…aur {len(playlist.tracks) - 20} gaane")
            await message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)
        elif sub in ("load", "play"):
            if message.chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
                await message.reply_text(
                    "Playlist group voice chat mein bajti hai — group mein "
                    "/playlist load <naam> karo."
                )
                return
            playlist = library.get_playlist(user.id, rest)
            if not playlist:
                await message.reply_text(f"Playlist “{rest}” nahi mili. /playlist list dekho.")
                return
            status = await message.reply_text("🎧 Playlist la raha hoon…")
            try:
                count = await _play_saved(message, user, playlist.tracks)
            except (TrackError, PlayerError) as exc:
                await status.edit_text(f"⚠️ {exc}")
                return
            await status.edit_text(
                f"🎧 Playlist <b>{html.escape(playlist.name)}</b> ke "
                f"<b>{count}</b> gaane queue mein lag gaye.",
                parse_mode=ParseMode.HTML,
            )
        elif sub in ("delete", "del", "remove"):
            if library.delete_playlist(user.id, rest):
                await message.reply_text(f"🗑️ Playlist “{rest}” delete ho gayi.")
            else:
                await message.reply_text(f"Playlist “{rest}” nahi mili.")
        else:
            await message.reply_text(PLAYLIST_HELP, parse_mode=ParseMode.HTML)
    except (LibraryError, TrackError) as exc:
        await message.reply_text(f"⚠️ {exc}")


async def fav_handler(_: Client, message: Message) -> None:
    user = message.from_user
    if not user:
        return
    args = message.command[1:]
    sub = args[0].lower() if args else "list"
    rest = " ".join(args[1:]).strip()
    chat_id = message.chat.id
    try:
        if sub in ("list", "ls"):
            favourites = library.favourites(user.id)
            if not favourites:
                await message.reply_text(
                    "❤️ Favourites khaali hain. Gaana bajte waqt ❤️ button dabao, "
                    "ya /fav add <song> karo."
                )
                return
            lines = ["❤️ <b>Tumhare Favourites</b>", ""]
            lines += [
                f"{i}. {html.escape(t.title)} ({format_duration(t.duration)})"
                for i, t in enumerate(favourites[:20], 1)
            ]
            lines.append("\n▶️ button se group mein bajao")
            await message.reply_text(
                "\n".join(lines),
                parse_mode=ParseMode.HTML,
                reply_markup=favourites_keyboard(len(favourites)),
            )
        elif sub == "add":
            if rest:
                track = await asyncio.to_thread(
                    youtube.resolve, rest, user.first_name or ""
                )
            else:
                current = player.current.get(chat_id)
                if not current:
                    await message.reply_text(
                        "Kuch baj nahi raha. /fav add <song> likho ya gaana "
                        "bajte waqt sirf /fav add karo."
                    )
                    return
                track = current
            added = library.add_favourite(user.id, track)
            await message.reply_text(
                f"❤️ <b>{html.escape(track.title)}</b> favourites mein "
                + ("add ho gaya." if added else "pehle se hai."),
                parse_mode=ParseMode.HTML,
            )
        elif sub == "play":
            if message.chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
                await message.reply_text("Favourites group voice chat mein bajte hain.")
                return
            favourites = library.favourites(user.id)
            if not favourites:
                await message.reply_text("❤️ Favourites khaali hain.")
                return
            if rest.isdigit():
                index = int(rest)
                if not 1 <= index <= len(favourites):
                    await message.reply_text(f"Us number par koi gaana nahi (1-{len(favourites)}).")
                    return
                favourites = [favourites[index - 1]]
            status = await message.reply_text("❤️ Favourites la raha hoon…")
            try:
                count = await _play_saved(message, user, favourites)
            except (TrackError, PlayerError) as exc:
                await status.edit_text(f"⚠️ {exc}")
                return
            await status.edit_text(f"❤️ <b>{count}</b> favourite gaane queue mein lag gaye.",
                                   parse_mode=ParseMode.HTML)
        elif sub in ("remove", "del", "delete"):
            if not rest.isdigit():
                await message.reply_text("Example: /fav remove 2")
                return
            removed = library.remove_favourite(user.id, int(rest))
            await message.reply_text(
                f"🗑️ Favourites se hataya: {removed.title}"
                if removed
                else "Us number par koi gaana nahi hai."
            )
        elif sub == "clear":
            count = library.clear_favourites(user.id)
            await message.reply_text(f"🧹 Favourites saaf — {count} gaane hataye.")
        else:
            await message.reply_text(
                "❤️ <b>Favourites</b>\n"
                "<code>/fav</code> list • <code>/fav add [song]</code> • "
                "<code>/fav play [number]</code>\n"
                "<code>/fav remove &lt;number&gt;</code> • <code>/fav clear</code>",
                parse_mode=ParseMode.HTML,
            )
    except (LibraryError, TrackError) as exc:
        await message.reply_text(f"⚠️ {exc}")


async def effect_handler(_: Client, message: Message) -> None:
    chat_id = message.chat.id
    args = message.command[1:]
    if not args:
        await message.reply_text(
            f"🎚️ <b>Effect</b> — abhi {effect_label(player.effect[chat_id])} "
            f"• speed {player.speed[chat_id]:g}x\nAdmin button se badle 👇",
            parse_mode=ParseMode.HTML,
            reply_markup=effect_keyboard(player.effect[chat_id]),
        )
        return
    if not await is_admin(message):
        await message.reply_text("⛔ Effect sirf group admins badal sakte hain.")
        return
    effect = normalize_effect(args[0])
    if effect is None:
        await message.reply_text(
            "Ye effect nahi hai. Options: " + ", ".join(PRESETS)
        )
        return
    player.effect[chat_id] = effect
    try:
        restarted = await player.apply_audio_settings(chat_id)
    except (PlayerError, TrackError) as exc:
        await message.reply_text(f"⚠️ {exc}")
        return
    await message.reply_text(
        f"🎚️ Effect <b>{effect_label(effect)}</b> set ho gaya."
        + (" Gaana shuru se naye effect ke saath chal raha hai." if restarted
           else " Agle gaane se lagega."),
        parse_mode=ParseMode.HTML,
    )


async def speed_handler(_: Client, message: Message) -> None:
    chat_id = message.chat.id
    args = message.command[1:]
    if not args:
        await message.reply_text(
            f"⏩ <b>Speed</b> — abhi {player.speed[chat_id]:g}x\n"
            "Admin button se badle, ya <code>/speed 1.25</code> likhe 👇",
            parse_mode=ParseMode.HTML,
            reply_markup=speed_keyboard(player.speed[chat_id]),
        )
        return
    if not await is_admin(message):
        await message.reply_text("⛔ Speed sirf group admins badal sakte hain.")
        return
    speed = parse_speed(args[0])
    if speed is None:
        await message.reply_text("Speed 0.5 se 2.0 ke beech do. Example: /speed 1.25")
        return
    player.speed[chat_id] = speed
    try:
        restarted = await player.apply_audio_settings(chat_id)
    except (PlayerError, TrackError) as exc:
        await message.reply_text(f"⚠️ {exc}")
        return
    await message.reply_text(
        f"⏩ Speed <b>{speed:g}x</b> set ho gayi."
        + (" Gaana shuru se chal raha hai." if restarted else " Agle gaane se lagegi."),
        parse_mode=ParseMode.HTML,
    )


async def radio_handler(_: Client, message: Message) -> None:
    args = message.command[1:]
    if not args:
        await message.reply_text(
            f"📻 <b>Radio / Mood</b> — station chuno, "
            f"{STATION_TRACKS} gaane queue mein lagenge 👇",
            parse_mode=ParseMode.HTML,
            reply_markup=radio_keyboard(),
        )
        return
    station = get_station(args[0])
    if station is None:
        await message.reply_text(
            "Ye station nahi hai. /radio likh kar saare stations dekho."
        )
        return
    _, label, _query = station
    status = await message.reply_text(f"📻 {label} station la raha hoon…")
    try:
        count = await _play_station(message, message.from_user, station)
    except (TrackError, PlayerError) as exc:
        await status.edit_text(f"⚠️ {exc}")
        return
    await status.edit_text(
        f"📻 <b>{label}</b> station ke <b>{count}</b> gaane queue mein lag gaye. "
        "Band karne ke liye /stop.",
        parse_mode=ParseMode.HTML,
    )


async def top_handler(_: Client, message: Message) -> None:
    users = player.rankings.top_users(10)
    tracks = player.rankings.top_tracks(10)
    if not users and not tracks:
        await message.reply_text(
            "🏆 Abhi rankings khaali hain — pehle kuch gaane bajao! "
            "(Rankings bot restart par reset ho jati hain.)"
        )
        return
    medals = ["🥇", "🥈", "🥉"]
    lines = ["🏆 <b>Top Listeners</b> (sabse zyada gaane mangane wale)", ""]
    lines += [
        f"{medals[i] if i < 3 else f'{i + 1}.'} {html.escape(name)} — {count} gaane"
        for i, (name, count) in enumerate(users)
    ]
    if tracks:
        lines += ["", "🎵 <b>Top Gaane</b>", ""]
        lines += [
            f"{i}. {html.escape(title)} — {count} baar"
            for i, (title, count) in enumerate(tracks, 1)
        ]
    await message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


async def upvote_handler(_: Client, message: Message) -> None:
    args = message.command[1:]
    if not args or not args[0].isdigit():
        await message.reply_text(
            "Example: /upvote 2 — queue ke dusre gaane ko vote do, "
            "zyada vote wala gaana pehle bajega. /queue se number dekho."
        )
        return
    user_id = message.from_user.id if message.from_user else 0
    status, track, votes, position = player.upvote(
        message.chat.id, int(args[0]), user_id
    )
    if status == "missing":
        await message.reply_text("Us number par queue mein koi gaana nahi hai.")
    elif status == "own":
        await message.reply_text("😄 Apne hi gaane ko upvote nahi kar sakte — fair DJ rule!")
    elif status == "duplicate":
        await message.reply_text(f"⬆️ Tum pehle hi vote de chuke ho ({votes} vote).")
    else:
        await message.reply_text(
            f"⬆️ Vote mil gaya! <b>{html.escape(track.title if track else '')}</b> "
            f"ab queue mein <b>#{position}</b> par hai ({votes} vote).",
            parse_mode=ParseMode.HTML,
        )


async def sleep_handler(_: Client, message: Message) -> None:
    chat_id = message.chat.id
    args = message.command[1:]
    if not args:
        remaining = player.sleep_remaining(chat_id)
        await message.reply_text(
            f"😴 <b>Sleep timer</b> — ~{max(1, round(remaining / 60))} minute baaki"
            if remaining
            else "😴 <b>Sleep timer</b> — off hai. Admin chune 👇",
            parse_mode=ParseMode.HTML,
            reply_markup=sleep_keyboard(),
        )
        return
    if not await is_admin(message):
        await message.reply_text("⛔ Sleep timer sirf group admins set kar sakte hain.")
        return
    if args[0].lower() in ("off", "cancel", "stop"):
        cancelled = player.cancel_sleep_timer(chat_id)
        await message.reply_text(
            "😴 Sleep timer band kar diya." if cancelled else "Sleep timer tha hi nahi."
        )
        return
    if not args[0].isdigit() or not 1 <= int(args[0]) <= 720:
        await message.reply_text("Minutes 1 se 720 ke beech do. Example: /sleep 30")
        return
    minutes = int(args[0])
    player.set_sleep_timer(chat_id, minutes * 60)
    await message.reply_text(
        f"😴 Sleep timer set — <b>{minutes} minute</b> baad gaana band ho jayega.",
        parse_mode=ParseMode.HTML,
    )


async def channelplay_handler(_: Client, message: Message) -> None:
    await message.reply_text(
        "📢 <b>Channel Play — note</b>\n\n"
        "Ye bot <b>group voice chat</b> ke liye bana hai. Telegram channel "
        "mein members command nahi bhej sakte, isliye channel ke live "
        "stream mein seedha /play supported nahi hai (tested bhi nahi).\n\n"
        "<b>Kaam ka tareeka:</b> channel se linked <b>discussion group</b> "
        "mein bot + assistant add karo, wahan voice chat start karke /play "
        "karo — channel ke members wahi sun sakte hain.\n\n"
        "Assistant account ko kisi channel ka admin bana kar experiment "
        "mat karo bina samjhe — session string us account ka poora login hai.",
        parse_mode=ParseMode.HTML,
    )


async def inline_handler(_: Client, query: InlineQuery) -> None:
    """Inline search: @bot <song> kisi bhi chat mein.

    Result choose karne par chat mein "/play <video_id>" message jata
    hai — agar us group mein ye bot hai to gaana baj jata hai.
    BotFather mein /setinline se inline mode on karna padta hai.
    """
    text = (query.query or "").strip()
    if len(text) < 2:
        await query.answer(
            [
                InlineQueryResultArticle(
                    title="🎵 Song ka naam likho",
                    description="Example: @bot Kesariya — group mein choose karne par /play ho jayega",
                    input_message_content=InputTextMessageContent(
                        "🎵 Inline search: @bot ke baad song ka naam likho, "
                        "result choose karo — group mein gaana baj jayega."
                    ),
                )
            ],
            cache_time=30,
        )
        return
    try:
        tracks = await asyncio.to_thread(youtube.search_many, text, 5)
    except TrackError:
        await query.answer([], cache_time=5)
        return
    results = [
        InlineQueryResultArticle(
            title=track.title[:80],
            description=(
                f"{track.uploader} • {format_duration(track.duration)}"
                " — group mein bajane ke liye tap karo"
            ),
            thumb_url=track.thumbnail or None,
            input_message_content=InputTextMessageContent(
                f"/play {track.video_id}"
            ),
        )
        for track in tracks
        if track.video_id
    ]
    await query.answer(results, cache_time=60)


async def menu_callback_handler(_: Client, query: CallbackQuery) -> None:
    """Grouped help + queue refresh — same message edit hota hai."""
    if not query.data or not query.message:
        return
    await query.answer()
    message = query.message
    if query.data == "menu:queue":
        try:
            await message.edit_text(
                queue_text(message.chat.id),
                parse_mode=ParseMode.HTML,
                reply_markup=queue_keyboard(list(player.queues[message.chat.id])),
            )
        except Exception:  # noqa: BLE001 - same content edit par Telegram error deta hai
            pass
        return
    page = query.data.removeprefix("menu:help:")
    try:
        await message.edit_text(
            help_text(page),
            parse_mode=ParseMode.HTML,
            reply_markup=help_keyboard(page),
        )
    except Exception:  # noqa: BLE001
        pass


async def effect_callback_handler(_: Client, query: CallbackQuery) -> None:
    if not query.data or not query.message:
        return
    message = query.message
    chat_id = message.chat.id
    if query.data.startswith("eff:"):
        if not await _is_admin_user(message, query.from_user):
            await query.answer("⛔ Sirf admins effect badal sakte hain.", show_alert=True)
            return
        effect = normalize_effect(query.data.removeprefix("eff:"))
        if effect is None:
            await query.answer("Ye effect nahi hai.", show_alert=True)
            return
        player.effect[chat_id] = effect
        try:
            restarted = await player.apply_audio_settings(chat_id)
        except (PlayerError, TrackError) as exc:
            await query.answer(f"⚠️ {exc}", show_alert=True)
            return
        await query.answer(
            f"🎚️ {effect_label(effect)}"
            + (" — gaana shuru se chal raha hai" if restarted else " — agle gaane se")
        )
        try:
            await message.edit_text(
                f"🎚️ <b>Effect</b> — abhi {effect_label(effect)}"
                f" • speed {player.speed[chat_id]:g}x\nAdmin button se badle 👇",
                parse_mode=ParseMode.HTML,
                reply_markup=effect_keyboard(effect),
            )
        except Exception:  # noqa: BLE001
            pass
    elif query.data.startswith("spd:"):
        if not await _is_admin_user(message, query.from_user):
            await query.answer("⛔ Sirf admins speed badal sakte hain.", show_alert=True)
            return
        speed = parse_speed(query.data.removeprefix("spd:"))
        if speed is None:
            await query.answer("Speed galat hai.", show_alert=True)
            return
        player.speed[chat_id] = speed
        try:
            restarted = await player.apply_audio_settings(chat_id)
        except (PlayerError, TrackError) as exc:
            await query.answer(f"⚠️ {exc}", show_alert=True)
            return
        await query.answer(
            f"⏩ Speed {speed:g}x"
            + (" — gaana shuru se chal raha hai" if restarted else " — agle gaane se")
        )
        try:
            await message.edit_text(
                f"⏩ <b>Speed</b> — abhi {speed:g}x\nAdmin button se badle 👇",
                parse_mode=ParseMode.HTML,
                reply_markup=speed_keyboard(speed),
            )
        except Exception:  # noqa: BLE001
            pass


async def radio_callback_handler(_: Client, query: CallbackQuery) -> None:
    if not query.data or not query.message:
        return
    station = get_station(query.data.removeprefix("radio:"))
    if station is None:
        await query.answer("Ye station nahi hai.", show_alert=True)
        return
    message = query.message
    _, label, _query = station
    await query.answer(f"📻 {label} la raha hoon…")
    try:
        count = await _play_station(message, query.from_user, station)
    except (TrackError, PlayerError) as exc:
        await query.answer(f"⚠️ {exc}", show_alert=True)
        return
    try:
        await message.edit_text(
            f"📻 <b>{label}</b> ke <b>{count}</b> gaane queue mein lag gaye. "
            "Band karne ke liye /stop.\nDusra station chuno 👇",
            parse_mode=ParseMode.HTML,
            reply_markup=radio_keyboard(),
        )
    except Exception:  # noqa: BLE001
        pass


async def sleep_callback_handler(_: Client, query: CallbackQuery) -> None:
    if not query.data or not query.message:
        return
    message = query.message
    if not await _is_admin_user(message, query.from_user):
        await query.answer("⛔ Sirf admins sleep timer set kar sakte hain.", show_alert=True)
        return
    choice = query.data.removeprefix("sleep:")
    if choice == "off":
        player.cancel_sleep_timer(message.chat.id)
        text = "😴 <b>Sleep timer</b> — off hai. Admin chune 👇"
        await query.answer("😴 Sleep timer off")
    elif choice.isdigit() and 1 <= int(choice) <= 720:
        player.set_sleep_timer(message.chat.id, int(choice) * 60)
        text = f"😴 <b>Sleep timer</b> — {choice} minute baad band hoga 👇"
        await query.answer(f"😴 {choice} minute ka timer set")
    else:
        await query.answer("Galat choice.", show_alert=True)
        return
    try:
        await message.edit_text(
            text, parse_mode=ParseMode.HTML, reply_markup=sleep_keyboard()
        )
    except Exception:  # noqa: BLE001
        pass


async def upvote_callback_handler(_: Client, query: CallbackQuery) -> None:
    if not query.data or not query.message:
        return
    message = query.message
    raw = query.data.removeprefix("up:")
    if not raw.isdigit():
        await query.answer()
        return
    status, track, votes, position = player.upvote_by_id(
        message.chat.id, int(raw), query.from_user.id
    )
    answers = {
        "missing": "Ye gaana queue mein nahi raha.",
        "own": "😄 Apne gaane ko upvote nahi — fair DJ rule!",
        "duplicate": f"⬆️ Pehle hi vote diya hai ({votes}).",
    }
    if status != "ok":
        await query.answer(answers.get(status, ""), show_alert=True)
        return
    await query.answer(f"⬆️ #{position} par aa gaya ({votes} vote)")
    try:
        await message.edit_text(
            queue_text(message.chat.id),
            parse_mode=ParseMode.HTML,
            reply_markup=queue_keyboard(list(player.queues[message.chat.id])),
        )
    except Exception:  # noqa: BLE001
        pass


async def library_callback_handler(_: Client, query: CallbackQuery) -> None:
    """Playlist/favourite ▶️ buttons — owner ki hi list bajti hai."""
    if not query.data or not query.message:
        return
    message = query.message
    user = query.from_user
    if message.chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        await query.answer(
            "Group voice chat mein button dabao, yahan nahi bajega.",
            show_alert=True,
        )
        return
    if query.data.startswith("pl:"):
        mine = library.list_playlists(user.id)
        raw = query.data.removeprefix("pl:")
        if not raw.isdigit() or int(raw) >= len(mine):
            await query.answer("Playlist nahi mili — /playlist list dobara karo.",
                               show_alert=True)
            return
        playlist = library.get_playlist(user.id, mine[int(raw)][0])
        if not playlist:
            await query.answer("Playlist nahi mili.", show_alert=True)
            return
        await query.answer(f"🎧 {playlist.name} la raha hoon…")
        try:
            count = await _play_saved(message, user, playlist.tracks)
        except (TrackError, PlayerError) as exc:
            await query.answer(f"⚠️ {exc}", show_alert=True)
            return
        await message.reply_text(
            f"🎧 <b>{html.escape(playlist.name)}</b> ke <b>{count}</b> gaane queue mein.",
            parse_mode=ParseMode.HTML,
        )
    elif query.data.startswith("favplay:"):
        favourites = library.favourites(user.id)
        choice = query.data.removeprefix("favplay:")
        if choice.isdigit():
            index = int(choice)
            if not 1 <= index <= len(favourites):
                await query.answer("Us number par gaana nahi hai.", show_alert=True)
                return
            favourites = [favourites[index - 1]]
        if not favourites:
            await query.answer("❤️ Favourites khaali hain.", show_alert=True)
            return
        await query.answer("❤️ Favourites la raha hoon…")
        try:
            count = await _play_saved(message, user, favourites)
        except (TrackError, PlayerError) as exc:
            await query.answer(f"⚠️ {exc}", show_alert=True)
            return
        await message.reply_text(
            f"❤️ <b>{count}</b> favourite gaane queue mein.", parse_mode=ParseMode.HTML
        )


async def is_admin(message: Message) -> bool:
    user = message.from_user
    if not user:
        return False
    if config.owner_id and user.id == config.owner_id:
        return True
    try:
        member = await bot.get_chat_member(message.chat.id, user.id)
    except Exception:  # noqa: BLE001
        return False
    return member.status in (ChatMemberStatus.OWNER, ChatMemberStatus.ADMINISTRATOR)


def admin_only(handler):
    async def wrapper(client: Client, message: Message) -> None:
        if not await is_admin(message):
            await message.reply_text("⛔ Ye command sirf group admins ke liye hai.")
            return
        await handler(client, message)

    return wrapper


@admin_only
async def pause_handler(_: Client, message: Message) -> None:
    try:
        done = await player.pause(message.chat.id)
    except Exception:  # noqa: BLE001
        done = False
    await message.reply_text("⏸️ Pause ho gaya." if done else "Kuch baj hi nahi raha.")


@admin_only
async def resume_handler(_: Client, message: Message) -> None:
    try:
        done = await player.resume(message.chat.id)
    except Exception:  # noqa: BLE001
        done = False
    await message.reply_text("▶️ Resume ho gaya." if done else "Resume karne ko kuch nahi hai.")


@admin_only
async def skip_handler(_: Client, message: Message) -> None:
    if message.chat.id not in player.current:
        await message.reply_text("Kuch baj hi nahi raha.")
        return
    nxt = await player.skip(message.chat.id)
    if not nxt:
        await message.reply_text("⏭️ Skip ho gaya. Queue khaali hai, voice chat chhod diya.")


@admin_only
async def stop_handler(_: Client, message: Message) -> None:
    await player.stop(message.chat.id)
    await message.reply_text("⏹️ Band kar diya, queue saaf, voice chat chhod diya.")


@admin_only
async def volume_handler(_: Client, message: Message) -> None:
    args = message.command[1:]
    if not args or not args[0].isdigit():
        await message.reply_text("Volume 0 se 200 ke beech do.\nExample: /volume 120")
        return
    try:
        await player.set_volume(message.chat.id, int(args[0]))
        await message.reply_text(f"🔊 Volume {max(0, min(200, int(args[0])))} set ho gaya.")
    except Exception:  # noqa: BLE001
        await message.reply_text("Volume set nahi ho paya — kuch baj raha hai na?")


async def stream_end_handler(_: PyTgCalls, update: StreamEnded) -> None:
    log.info("stream ended in %s", update.chat_id)
    await player.on_stream_end(update.chat_id)


async def health_server() -> web.AppRunner:
    """Tiny HTTP server so Render free tier sees a web service."""

    async def health(_: web.Request) -> web.Response:
        return web.json_response({"status": "ok", "service": "telegram-vc-music-bot"})

    app = web.Application()
    app.router.add_get("/", health)
    app.router.add_get("/health", health)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", config.port).start()
    log.info("health server on port %s", config.port)
    return runner


def register_handlers() -> None:
    bot.add_handler(MessageHandler(start_handler, filters.command(["start", "help"])))
    bot.add_handler(CallbackQueryHandler(gate_callback_handler, filters.regex(r"^gate(check|cancel)$")))
    bot.add_handler(MessageHandler(ping_handler, filters.command("ping")))
    bot.add_handler(MessageHandler(play_handler, filters.command("play") & filters.group))
    bot.add_handler(MessageHandler(play_private_handler, filters.command("play") & filters.private))
    bot.add_handler(MessageHandler(spotify_handler, filters.command(["spotify", "splay"]) & filters.group))
    bot.add_handler(CallbackQueryHandler(spotify_callback_handler, filters.regex(r"^splay:")))
    bot.add_handler(MessageHandler(vplay_handler, filters.command("vplay") & filters.group))
    bot.add_handler(MessageHandler(download_handler, filters.command(["download", "song", "mp3"])))
    bot.add_handler(MessageHandler(autoplay_handler, filters.command("autoplay") & filters.group))
    bot.add_handler(CallbackQueryHandler(control_callback_handler, filters.regex(r"^ctl:")))
    bot.add_handler(MessageHandler(loop_handler, filters.command("loop") & filters.group))
    bot.add_handler(MessageHandler(seek_handler, filters.command("seek") & filters.group))
    bot.add_handler(MessageHandler(shuffle_handler, filters.command("shuffle") & filters.group))
    bot.add_handler(MessageHandler(remove_handler, filters.command("remove") & filters.group))
    bot.add_handler(MessageHandler(clearqueue_handler, filters.command("clearqueue") & filters.group))
    bot.add_handler(MessageHandler(lyrics_handler, filters.command("lyrics")))
    bot.add_handler(MessageHandler(search_handler, filters.command("search") & filters.group))
    bot.add_handler(MessageHandler(trending_handler, filters.command("trending") & filters.group))
    bot.add_handler(CallbackQueryHandler(youtube_callback_handler, filters.regex(r"^yplay:")))
    bot.add_handler(MessageHandler(voteskip_handler, filters.command("voteskip") & filters.group))
    bot.add_handler(MessageHandler(history_handler, filters.command("history") & filters.group))
    bot.add_handler(MessageHandler(stats_handler, filters.command("stats")))
    bot.add_handler(MessageHandler(queue_handler, filters.command("queue") & filters.group))
    bot.add_handler(MessageHandler(pause_handler, filters.command("pause") & filters.group))
    bot.add_handler(MessageHandler(resume_handler, filters.command("resume") & filters.group))
    bot.add_handler(MessageHandler(skip_handler, filters.command("skip") & filters.group))
    bot.add_handler(MessageHandler(stop_handler, filters.command("stop") & filters.group))
    bot.add_handler(MessageHandler(volume_handler, filters.command("volume") & filters.group))
    bot.add_handler(MessageHandler(playlist_handler, filters.command(["playlist", "playlists"])))
    bot.add_handler(MessageHandler(fav_handler, filters.command(["fav", "favourite", "favorite", "favourites"])))
    bot.add_handler(MessageHandler(effect_handler, filters.command(["effect", "effects"]) & filters.group))
    bot.add_handler(MessageHandler(speed_handler, filters.command("speed") & filters.group))
    bot.add_handler(MessageHandler(radio_handler, filters.command(["radio", "station"]) & filters.group))
    bot.add_handler(MessageHandler(top_handler, filters.command(["top", "rankings", "leaderboard"])))
    bot.add_handler(MessageHandler(upvote_handler, filters.command(["upvote", "vote"]) & filters.group))
    bot.add_handler(MessageHandler(sleep_handler, filters.command(["sleep", "sleeptimer"]) & filters.group))
    bot.add_handler(MessageHandler(channelplay_handler, filters.command("channelplay")))
    bot.add_handler(CallbackQueryHandler(menu_callback_handler, filters.regex(r"^menu:")))
    bot.add_handler(CallbackQueryHandler(effect_callback_handler, filters.regex(r"^(eff|spd):")))
    bot.add_handler(CallbackQueryHandler(radio_callback_handler, filters.regex(r"^radio:")))
    bot.add_handler(CallbackQueryHandler(sleep_callback_handler, filters.regex(r"^sleep:")))
    bot.add_handler(CallbackQueryHandler(upvote_callback_handler, filters.regex(r"^up:")))
    bot.add_handler(CallbackQueryHandler(library_callback_handler, filters.regex(r"^(pl|favplay):")))
    bot.add_handler(InlineQueryHandler(inline_handler))
    calls.on_update(call_filters.stream_end())(stream_end_handler)


async def main() -> None:
    global assistant_username, assistant_id, bot, assistant, calls, player
    bot = Client("music-bot", api_id=config.api_id, api_hash=config.api_hash,
                 bot_token=config.bot_token, in_memory=True)
    assistant = Client("music-assistant", api_id=config.api_id,
                       api_hash=config.api_hash,
                       session_string=config.session_string, in_memory=True)
    calls = PyTgCalls(assistant)
    player = Player(bot, calls, youtube)
    register_handlers()
    runner = await health_server()
    await bot.start()
    await calls.start()  # starts the assistant client too
    me = await assistant.get_me()
    assistant_username = me.username
    assistant_id = me.id
    bot_me = await bot.get_me()
    log.info("bot @%s | assistant @%s", bot_me.username, assistant_username)
    try:
        await idle()
    finally:
        await runner.cleanup()
        try:
            await calls.stop()  # assistant client bhi band hota hai
        except Exception:  # noqa: BLE001
            log.exception("calls stop failed")
        await bot.stop()


if __name__ == "__main__":
    asyncio.run(main())
