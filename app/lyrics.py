from __future__ import annotations

import re

import aiohttp


class LyricsError(Exception):
    pass


def clean_query(title: str) -> str:
    """YouTube title ko lyrics search ke layak banao."""
    text = re.sub(r"\(.*?\)|\[.*?\]", " ", title)
    text = re.sub(
        r"\b(official|video|audio|lyrics?|hd|4k|full song|music video)\b",
        " ",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"\s+", " ", text).strip(" -|")
    return text or title


async def fetch_lyrics(query: str) -> tuple[str, str]:
    """LRCLIB (free, no API key) se lyrics. Return (title, lyrics)."""
    cleaned = clean_query(query)
    async with aiohttp.ClientSession() as session:
        async with session.get(
            "https://lrclib.net/api/search",
            params={"q": cleaned},
            headers={"User-Agent": "telegram-vc-music-bot/1.0"},
            timeout=aiohttp.ClientTimeout(total=20),
        ) as resp:
            if resp.status != 200:
                raise LyricsError("Lyrics service abhi jawab nahi de raha.")
            results = await resp.json()
    for item in results if isinstance(results, list) else []:
        lyrics = (item.get("plainLyrics") or "").strip()
        if lyrics:
            name = item.get("trackName") or cleaned
            artist = item.get("artistName") or ""
            title = f"{artist} - {name}" if artist else name
            return title, lyrics
    raise LyricsError(f"\"{cleaned}\" ke lyrics nahi mile.")
