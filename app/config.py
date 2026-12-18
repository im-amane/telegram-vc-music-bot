from __future__ import annotations

import os
from dataclasses import dataclass


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"{name} environment variable is required")
    return value


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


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

    @classmethod
    def from_env(cls) -> "Config":
        owner = os.getenv("OWNER_ID", "").strip()
        return cls(
            api_id=int(_required("API_ID")),
            api_hash=_required("API_HASH"),
            bot_token=_required("BOT_TOKEN"),
            session_string=_required("SESSION_STRING"),
            owner_id=int(owner) if owner.isdigit() else None,
            port=_int_env("PORT", 10000),
            max_duration_seconds=_int_env("MAX_DURATION_SECONDS", 20 * 60),
            cookies_file=os.getenv("YTDLP_COOKIES_FILE", "").strip() or None,
            spotify_client_id=os.getenv("SPOTIFY_CLIENT_ID", "").strip() or None,
            spotify_client_secret=os.getenv("SPOTIFY_CLIENT_SECRET", "").strip() or None,
        )
