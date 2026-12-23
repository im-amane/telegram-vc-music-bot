from __future__ import annotations

import asyncio
import base64
import re
import time
from dataclasses import dataclass

import aiohttp

from .youtube import Track

# https://open.spotify.com/track/<id>?si=...
# https://open.spotify.com/intl-hi/playlist/<id>
# spotify:track:<id>
SPOTIFY_RE = re.compile(
    r"(?:open\.spotify\.com/(?:intl-[a-z]{2}(?:-[a-z]{2})?/)?|spotify:)"
    r"(track|album|playlist|artist)[:/]([A-Za-z0-9]{22})",
    re.IGNORECASE,
)

MAX_PLAYLIST_TRACKS = 50


class SpotifyError(Exception):
    """User-friendly Spotify failure."""


@dataclass(frozen=True)
class SpotifyRef:
    kind: str  # track | album | playlist | artist
    spotify_id: str


def parse_spotify(text: str) -> SpotifyRef | None:
    match = SPOTIFY_RE.search(text or "")
    if not match:
        return None
    return SpotifyRef(kind=match.group(1).lower(), spotify_id=match.group(2))


def track_to_queue_track(item: dict, requested_by: str = "") -> Track | None:
    """Convert a Spotify API track object into a queueable Track.

    Spotify audio itself is DRM-protected and cannot be streamed by bots.
    Like every VC music bot, we take Spotify's metadata (title + artists)
    and resolve the actual audio from YouTube at playback time.
    """
    if not item or item.get("is_local"):
        return None
    title = str(item.get("name") or "").strip()
    if not title:
        return None
    artists = ", ".join(
        str(a.get("name")) for a in item.get("artists") or [] if a.get("name")
    )
    duration_ms = item.get("duration_ms")
    return Track(
        video_id="",
        title=f"{artists} - {title}" if artists else title,
        uploader=artists or "Spotify",
        duration=int(duration_ms) // 1000 if duration_ms else None,
        webpage_url=str((item.get("external_urls") or {}).get("spotify") or ""),
        requested_by=requested_by,
        thumbnail=str(
            (((item.get("album") or {}).get("images") or [{}])[0].get("url") or "")
        ),
    )


class Spotify:
    """Spotify Web API (client-credentials) + no-auth oEmbed fallback."""

    def __init__(self, client_id: str | None, client_secret: str | None):
        self.client_id = client_id
        self.client_secret = client_secret
        self._token: str | None = None
        self._token_expiry = 0.0
        self._lock = asyncio.Lock()

    @property
    def configured(self) -> bool:
        return bool(self.client_id and self.client_secret)

    def _require_config(self) -> None:
        if not self.configured:
            raise SpotifyError(
                "Spotify search/playlist ke liye SPOTIFY_CLIENT_ID aur "
                "SPOTIFY_CLIENT_SECRET chahiye (README mein free setup hai). "
                "Spotify track link bina iske bhi chalega."
            )

    async def _access_token(self, session: aiohttp.ClientSession) -> str:
        async with self._lock:
            if self._token and time.monotonic() < self._token_expiry - 60:
                return self._token
            basic = base64.b64encode(
                f"{self.client_id}:{self.client_secret}".encode()
            ).decode()
            async with session.post(
                "https://accounts.spotify.com/api/token",
                data={"grant_type": "client_credentials"},
                headers={"Authorization": f"Basic {basic}"},
                timeout=aiohttp.ClientTimeout(total=20),
            ) as resp:
                if resp.status != 200:
                    raise SpotifyError(
                        "Spotify login fail ho gaya. Client ID/Secret check karo."
                    )
                data = await resp.json()
            self._token = str(data["access_token"])
            self._token_expiry = time.monotonic() + int(data.get("expires_in", 3600))
            return self._token

    async def _get(self, path: str, params: dict | None = None) -> dict:
        self._require_config()
        async with aiohttp.ClientSession() as session:
            token = await self._access_token(session)
            async with session.get(
                f"https://api.spotify.com/v1{path}",
                params=params,
                headers={"Authorization": f"Bearer {token}"},
                timeout=aiohttp.ClientTimeout(total=20),
            ) as resp:
                if resp.status == 404:
                    raise SpotifyError("Spotify par ye nahi mila. Link check karo.")
                if resp.status == 429:
                    raise SpotifyError("Spotify rate limit. Thodi der baad try karo.")
                if resp.status != 200:
                    raise SpotifyError(f"Spotify API error ({resp.status}).")
                return await resp.json()

    async def search_tracks(self, query: str, limit: int = 5) -> list[Track]:
        data = await self._get(
            "/search", {"q": query, "type": "track", "limit": str(limit)}
        )
        items = ((data.get("tracks") or {}).get("items")) or []
        tracks = [t for t in (track_to_queue_track(i) for i in items) if t]
        # Keep Spotify IDs for button callbacks via webpage_url.
        if not tracks:
            raise SpotifyError("Spotify par koi result nahi mila.")
        return tracks

    async def track(self, spotify_id: str, requested_by: str = "") -> Track:
        if self.configured:
            data = await self._get(f"/tracks/{spotify_id}")
            track = track_to_queue_track(data, requested_by)
            if not track:
                raise SpotifyError("Ye Spotify track play nahi ho sakta.")
            return track
        return await self._track_via_oembed(spotify_id, requested_by)

    async def _track_via_oembed(self, spotify_id: str, requested_by: str) -> Track:
        url = f"https://open.spotify.com/track/{spotify_id}"
        async with aiohttp.ClientSession() as session:
            async with session.get(
                "https://open.spotify.com/oembed",
                params={"url": url},
                timeout=aiohttp.ClientTimeout(total=20),
            ) as resp:
                if resp.status != 200:
                    raise SpotifyError("Spotify track nahi mila. Link check karo.")
                data = await resp.json()
        title = str(data.get("title") or "").strip()
        if not title:
            raise SpotifyError("Spotify track ka naam nahi mila.")
        return Track(
            video_id="",
            title=title,
            uploader="Spotify",
            duration=None,
            webpage_url=url,
            requested_by=requested_by,
        )

    async def album_tracks(self, spotify_id: str, requested_by: str = "") -> tuple[str, list[Track]]:
        data = await self._get(f"/albums/{spotify_id}")
        name = str(data.get("name") or "Spotify Album")
        items = ((data.get("tracks") or {}).get("items")) or []
        tracks = [
            t for t in (track_to_queue_track(i, requested_by) for i in items) if t
        ][:MAX_PLAYLIST_TRACKS]
        if not tracks:
            raise SpotifyError("Album mein koi playable track nahi mila.")
        return name, tracks

    async def playlist_tracks(self, spotify_id: str, requested_by: str = "") -> tuple[str, list[Track]]:
        data = await self._get(
            f"/playlists/{spotify_id}",
            {"fields": "name,tracks.items(track(name,artists,duration_ms,is_local,external_urls,album(images)))"},
        )
        name = str(data.get("name") or "Spotify Playlist")
        items = ((data.get("tracks") or {}).get("items")) or []
        tracks = [
            t
            for t in (
                track_to_queue_track((i or {}).get("track") or {}, requested_by)
                for i in items
            )
            if t
        ][:MAX_PLAYLIST_TRACKS]
        if not tracks:
            raise SpotifyError("Playlist mein koi playable track nahi mila.")
        return name, tracks

    async def artist_top_tracks(self, spotify_id: str, requested_by: str = "") -> tuple[str, list[Track]]:
        artist = await self._get(f"/artists/{spotify_id}")
        name = str(artist.get("name") or "Spotify Artist")
        data = await self._get(f"/artists/{spotify_id}/top-tracks", {"market": "IN"})
        tracks = [
            t
            for t in (
                track_to_queue_track(i, requested_by) for i in data.get("tracks") or []
            )
            if t
        ][:10]
        if not tracks:
            raise SpotifyError("Artist ke top tracks nahi mile.")
        return name, tracks

    async def resolve_ref(
        self, ref: SpotifyRef, requested_by: str = ""
    ) -> tuple[str, list[Track]]:
        """Return (collection name, tracks) for any Spotify link."""
        if ref.kind == "track":
            track = await self.track(ref.spotify_id, requested_by)
            return track.title, [track]
        if ref.kind == "album":
            return await self.album_tracks(ref.spotify_id, requested_by)
        if ref.kind == "playlist":
            return await self.playlist_tracks(ref.spotify_id, requested_by)
        return await self.artist_top_tracks(ref.spotify_id, requested_by)
