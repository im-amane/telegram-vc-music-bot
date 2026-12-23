from __future__ import annotations

import asyncio
import html
import logging
import tempfile
import time
from dataclasses import replace
from pathlib import Path

from aiohttp import web
from pyrogram import Client, filters, idle
from pyrogram.enums import ChatMemberStatus, ChatType, ParseMode
from pyrogram.errors import UserNotParticipant
from pyrogram.handlers import CallbackQueryHandler, MessageHandler
from pyrogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from pytgcalls import PyTgCalls, filters as call_filters
from pytgcalls.types import StreamEnded

from .config import Config
from .lyrics import LyricsError, fetch_lyrics
from .player import Player, PlayerError, voteskip_threshold
from .spotify import Spotify, SpotifyError, parse_spotify
from .youtube import TrackError, YouTube, format_duration, parse_seek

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
assistant_username: str | None = None
assistant_id: int | None = None

HELP_TEXT = (
    "🎵 <b>Voice Chat Music Bot</b>\n\n"
    "<b>/play</b> &lt;song ya Spotify link&gt; — voice chat mein bajao / queue mein daalo\n"
    "<b>/spotify</b> &lt;song&gt; — Spotify par search, button se choose karo\n"
    "Spotify <b>track / album / playlist / artist</b> link bhi /play se chalta hai\n"
    "<b>/vplay</b> &lt;song&gt; — MP4 video voice chat mein chalao\n"
    "<b>/download</b> &lt;song&gt; — MP3 download karke chat mein bhejo (/song, /mp3 bhi)\n"
    "<b>/autoplay</b> on/off — queue khatam ho to suggestion bajao (admin)\n"
    "<b>/queue</b> — abhi kya baj raha hai aur queue\n"
    "<b>/loop</b> track/queue/off • <b>/seek</b> 1:30 • <b>/shuffle</b> (admin)\n"
    "<b>/remove</b> 3 • <b>/clearqueue</b> — queue se hatao/saaf karo (admin)\n"
    "<b>/lyrics</b> [song] — bol • <b>/search</b> &lt;song&gt; • <b>/trending</b>\n"
    "<b>/voteskip</b> — vote se skip • <b>/history</b> • <b>/stats</b>\n"
    "<b>/pause</b> • <b>/resume</b> • <b>/skip</b> • <b>/stop</b> — controls (admin)\n"
    "<b>/volume</b> 0-200 — awaaz set karo (admin)\n"
    "<b>/ping</b> — bot check\n\n"
    "Pehle group mein <b>voice chat start</b> karo, phir /play karo.\n"
    "Example: <code>/play Kesariya Arijit Singh</code>"
)


async def start_handler(_: Client, message: Message) -> None:
    await message.reply_text(HELP_TEXT, parse_mode=ParseMode.HTML)


async def ping_handler(_: Client, message: Message) -> None:
    await message.reply_text("🏓 Pong! Bot aur assistant dono online hain.")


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


async def play_handler(_: Client, message: Message) -> None:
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
        track = await asyncio.to_thread(youtube.resolve, query, requester)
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
        track = await spotify.track(spotify_id, requester)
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
        track = await asyncio.to_thread(youtube.resolve, query, requester, "video")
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


async def download_handler(_: Client, message: Message) -> None:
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
        track = await asyncio.to_thread(youtube.resolve, video_id, requester)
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


async def queue_handler(_: Client, message: Message) -> None:
    chat_id = message.chat.id
    current = player.current.get(chat_id)
    if not current:
        await message.reply_text("Abhi kuch nahi baj raha. /play karke shuru karo.")
        return
    lines = [
        "▶️ <b>Ab baj raha hai</b>",
        f"🎵 {html.escape(current.title)} ({format_duration(current.duration)})",
    ]
    upcoming = list(player.queues[chat_id])
    if upcoming:
        lines.append("\n📋 <b>Queue</b>")
        lines += [
            f"{i}. {html.escape(t.title)} ({format_duration(t.duration)})"
            for i, t in enumerate(upcoming[:10], 1)
        ]
        if len(upcoming) > 10:
            lines.append(f"…aur {len(upcoming) - 10} gaane")
    await message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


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
