from __future__ import annotations

import os
from dataclasses import dataclass


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(
            f"{name} environment variable is required "
            "(see .env.example / README setup guide)"
        )
    return value


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        raise RuntimeError(f"{name} must be a number, got {raw!r}") from None


@dataclass(frozen=True)
class Config:
    api_id: int
    api_hash: str
    bot_token: str
    session_string: str
    owner_id: int | None
    port: int
    max_duration_seconds: int
    cookies_file: str | None
    spotify_client_id: str | None
    spotify_client_secret: str | None
    library_file: str | None = None  # playlists/favourites JSON (optional)

    @classmethod
    def from_env(cls) -> "Config":
        api_id_raw = _required("API_ID")
        if not api_id_raw.isdigit():
            raise RuntimeError(
                "API_ID must be numeric (my.telegram.org se mila number)"
            )
        owner = os.getenv("OWNER_ID", "").strip()
        if owner and not owner.isdigit():
            raise RuntimeError("OWNER_ID must be your numeric Telegram ID")
        port = _int_env("PORT", 10000)
        if not 1 <= port <= 65535:
            raise RuntimeError(f"PORT must be between 1 and 65535, got {port}")
        max_duration = _int_env("MAX_DURATION_SECONDS", 20 * 60)
        if max_duration <= 0:
            raise RuntimeError("MAX_DURATION_SECONDS must be positive")
        spotify_id = os.getenv("SPOTIFY_CLIENT_ID", "").strip() or None
        spotify_secret = os.getenv("SPOTIFY_CLIENT_SECRET", "").strip() or None
        if bool(spotify_id) != bool(spotify_secret):
            raise RuntimeError(
                "SPOTIFY_CLIENT_ID aur SPOTIFY_CLIENT_SECRET dono set karo, "
                "ya dono khaali chhodo (Spotify search/playlist ke liye)"
            )
        return cls(
            api_id=int(api_id_raw),
            api_hash=_required("API_HASH"),
            bot_token=_required("BOT_TOKEN"),
            session_string=_required("SESSION_STRING"),
            owner_id=int(owner) if owner else None,
            port=port,
            max_duration_seconds=max_duration,
            cookies_file=os.getenv("YTDLP_COOKIES_FILE", "").strip() or None,
            spotify_client_id=spotify_id,
            spotify_client_secret=spotify_secret,
            library_file=os.getenv("LIBRARY_FILE", "").strip() or None,
        )
