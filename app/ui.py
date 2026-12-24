from __future__ import annotations

"""Clean inline UI: grouped help, menus and the player card.

Menus edit the same message instead of spamming new ones.  Callback
data stays short (Telegram limit: 64 bytes) — playlists/favourites
are referenced by list index, queue tracks by their stable queue_id.
"""

from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from .effects import PRESETS
from .radio import STATIONS
from .gate import cross_links

# key -> (button label, short body). Home lists the categories.
HELP_PAGES: dict[str, tuple[str, str]] = {
    "home": (
        "🏠 Home",
        "🎵 <b>Voice Chat Music Bot</b>\n"
        "Group mein voice chat start karo, phir <code>/play song</code>.\n"
        "Neeche category chuno 👇",
    ),
    "play": (
        "▶️ Play",
        "▶️ <b>Play</b>\n"
        "<code>/play song / Spotify link</code> — bajao ya queue\n"
        "<code>/vplay song</code> — video VC mein\n"
        "<code>/spotify song</code> — Spotify search, button se chuno\n"
        "<code>/search song</code> • <code>/trending</code>\n"
        "<code>/download song</code> — MP3 bhejo\n"
        "Inline: <code>@bot song</code> kisi bhi chat mein",
    ),
    "queue": (
        "📋 Queue",
        "📋 <b>Queue</b>\n"
        "<code>/queue</code> — ab + aage kya hai (⬆️ button bhi)\n"
        "<code>/upvote 2</code> — gaana upar lao (fair DJ)\n"
        "<code>/voteskip</code> — vote se skip\n"
        "<code>/history</code> • <code>/lyrics</code>\n"
        "Admin: <code>/shuffle</code> <code>/remove 3</code> "
        "<code>/clearqueue</code> <code>/loop track|queue|off</code> "
        "<code>/seek 1:30</code>",
    ),
    "library": (
        "🎧 Library",
        "🎧 <b>Playlists & Favourites</b>\n"
        "<code>/playlist save naam</code> — ab + queue save\n"
        "<code>/playlist add naam | song</code>\n"
        "<code>/playlist list|show|load|delete naam</code>\n"
        "<code>/fav</code> list • <code>/fav add [song]</code>\n"
        "<code>/fav play [number]</code> • <code>/fav remove n</code>\n"
        "Now-playing card par ❤️ button bhi hai",
    ),
    "effects": (
        "🎚️ Effects",
        "🎚️ <b>Effects & Speed</b> (admin)\n"
        "<code>/effect</code> — menu: bass / nightcore / slowed / lofi / 8d\n"
        "<code>/speed</code> — menu: 0.5x se 2.0x\n"
        "<code>/volume 0-200</code> — awaaz\n"
        "Effect badalne par gaana shuru se chalta hai",
    ),
    "radio": (
        "📻 Radio",
        "📻 <b>Radio / Mood</b>\n"
        "<code>/radio</code> — station menu (lofi, party, romantic…)\n"
        "<code>/radio lofi</code> — seedha station bajao\n"
        "<code>/autoplay on|off</code> — queue ke baad suggestion (admin)\n"
        "<code>/top</code> — top listeners + top gaane",
    ),
    "admin": (
        "🛡️ Admin",
        "🛡️ <b>Controls</b> (admin)\n"
        "<code>/pause</code> <code>/resume</code> <code>/skip</code> <code>/stop</code>\n"
        "<code>/sleep 30</code> — sleep timer • <code>/sleep off</code>\n"
        "<code>/channelplay</code> — channel play note\n"
        "<code>/stats</code> • <code>/ping</code> • <code>/help</code>",
    ),
}


def _rows(buttons: list[InlineKeyboardButton], per_row: int = 2):
    return [buttons[i:i + per_row] for i in range(0, len(buttons), per_row)]


def help_text(page: str = "home") -> str:
    return HELP_PAGES.get(page, HELP_PAGES["home"])[1]


def help_keyboard(page: str = "home") -> InlineKeyboardMarkup:
    if page == "home":
        buttons = [
            InlineKeyboardButton(label, callback_data=f"menu:help:{key}")
            for key, (label, _) in HELP_PAGES.items()
            if key != "home"
        ]
        rows=_rows(buttons, 3)
        rows.append([InlineKeyboardButton(t, url=u) for t,u in cross_links()])
        rows.append([InlineKeyboardButton("👑 Owner", url="https://t.me/im_amane"),
                     InlineKeyboardButton("✖ Cancel", callback_data="gatecancel")])
        return InlineKeyboardMarkup(rows)
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("⬅️ Back", callback_data="menu:help:home"),
          InlineKeyboardButton("✖ Cancel", callback_data="gatecancel")],
         [InlineKeyboardButton(t, url=u) for t,u in cross_links()]]
    )


def player_keyboard() -> InlineKeyboardMarkup:
    """Now-playing card buttons: controls, queue actions, menus."""
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("⏸️", callback_data="ctl:pause"),
                InlineKeyboardButton("▶️", callback_data="ctl:resume"),
                InlineKeyboardButton("⏭️ Skip", callback_data="ctl:skip"),
                InlineKeyboardButton("⏹️ Stop", callback_data="ctl:stop"),
            ],
            [
                InlineKeyboardButton("🗳️ Vote Skip", callback_data="ctl:voteskip"),
                InlineKeyboardButton("❤️ Fav", callback_data="ctl:fav"),
                InlineKeyboardButton("📋 Queue", callback_data="ctl:queue"),
                InlineKeyboardButton("🔁 Loop", callback_data="ctl:loop"),
            ],
            [
                InlineKeyboardButton("🎚️ Effect", callback_data="ctl:effectmenu"),
                InlineKeyboardButton("📻 Radio", callback_data="ctl:radiomenu"),
                InlineKeyboardButton("😴 Sleep", callback_data="ctl:sleepmenu"),
                InlineKeyboardButton("📝 Lyrics", callback_data="ctl:lyrics"),
            ],
        ]
    )


def effect_keyboard(current: str) -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(
            ("✅ " if name == current else "") + label.split(" (")[0],
            callback_data=f"eff:{name}",
        )
        for name, (label, _) in PRESETS.items()
    ]
    return InlineKeyboardMarkup(_rows(buttons, 3))


SPEED_CHOICES = (0.75, 1.0, 1.25, 1.5, 2.0)


def speed_keyboard(current: float) -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(
            ("✅ " if speed == current else "") + f"{speed:g}x",
            callback_data=f"spd:{speed:g}",
        )
        for speed in SPEED_CHOICES
    ]
    return InlineKeyboardMarkup([buttons])


def radio_keyboard() -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(label, callback_data=f"radio:{name}")
        for name, (label, _) in STATIONS.items()
    ]
    return InlineKeyboardMarkup(_rows(buttons, 2))


def sleep_keyboard() -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(f"😴 {m} min", callback_data=f"sleep:{m}")
        for m in (15, 30, 60)
    ]
    buttons.append(InlineKeyboardButton("Off", callback_data="sleep:off"))
    return InlineKeyboardMarkup([buttons])


def queue_keyboard(upcoming) -> InlineKeyboardMarkup:
    """Refresh + upvote buttons for the first few queued tracks."""
    rows = []
    if upcoming:
        rows.append(
            [
                InlineKeyboardButton(
                    f"⬆️ {i}", callback_data=f"up:{track.queue_id}"
                )
                for i, track in enumerate(upcoming[:5], 1)
            ]
        )
    rows.append(
        [InlineKeyboardButton("🔄 Refresh", callback_data="menu:queue")]
    )
    return InlineKeyboardMarkup(rows)


def playlist_keyboard(names: list[str]) -> InlineKeyboardMarkup | None:
    if not names:
        return None
    buttons = [
        InlineKeyboardButton(f"▶️ {name[:30]}", callback_data=f"pl:{i}")
        for i, name in enumerate(names[:10])
    ]
    return InlineKeyboardMarkup(_rows(buttons, 2))


def favourites_keyboard(count: int) -> InlineKeyboardMarkup | None:
    if not count:
        return None
    rows = [[InlineKeyboardButton("▶️ Sab bajao", callback_data="favplay:all")]]
    if count > 1:
        rows.append(
            [
                InlineKeyboardButton(f"▶️ {i}", callback_data=f"favplay:{i}")
                for i in range(1, min(count, 5) + 1)
            ]
        )
    return InlineKeyboardMarkup(rows)
