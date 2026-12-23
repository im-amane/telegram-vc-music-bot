from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError

VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
MAX_DOWNLOAD_BYTES = 45 * 1024 * 1024  # Telegram bot upload limit is 50 MB


class TrackError(Exception):
    """User-friendly search/stream/download failure."""


@dataclass(frozen=True)
class Track:
    video_id: str
    title: str
    uploader: str
    duration: int | None
    webpage_url: str
    stream_url: str = ""
    audio_url: str = ""  # separate audio stream for video playback
    http_headers: dict = field(default_factory=dict)
    requested_by: str = ""
    requested_by_id: int = 0  # Telegram user id, rankings/fair-queue ke liye
    queue_id: int = 0  # player queue mein dalte waqt deta hai (upvotes)
    kind: str = "audio"  # audio | video
    thumbnail: str = ""


def format_duration(seconds: int | float | None) -> str:
    if not seconds:
        return "?:??"
    seconds = int(seconds)
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def split_formats(info: dict) -> tuple[str, str]:
    """Return (video_or_combined_url, separate_audio_url) from yt-dlp info."""
    requested = info.get("requested_formats") or []
    video_url = ""
    audio_url = ""
    for fmt in requested:
        url = fmt.get("url") or ""
        if not url:
            continue
        has_video = fmt.get("vcodec") not in (None, "none")
        has_audio = fmt.get("acodec") not in (None, "none")
        if has_video and not has_audio:
            video_url = url
        elif has_audio and not has_video:
            audio_url = url
        elif has_video and has_audio:
            video_url = url
            audio_url = ""
    if video_url:
        return video_url, audio_url
    return str(info.get("url") or ""), ""


def parse_seek(text: str) -> int | None:
    """Parse "90", "1:30" or "1:02:03" into seconds; None if invalid."""
    parts = text.strip().split(":")
    if not 1 <= len(parts) <= 3 or any(not p.isdigit() for p in parts):
        return None
    numbers = [int(p) for p in parts]
    # Minutes/seconds components must be < 60 ("1:90" is not a time).
    if any(n >= 60 for n in numbers[1:]):
        return None
    seconds = 0
    for n in numbers:
        seconds = seconds * 60 + n
    return seconds



def pick_suggestion(
    entries: list[dict],
    exclude_ids: set[str],
    max_duration_seconds: int | None = None,
) -> dict | None:
    """First search entry that is not already played / queued / too long."""
    for entry in entries or []:
        if not entry:
            continue
        video_id = str(entry.get("id") or "")
        if not VIDEO_ID_RE.match(video_id) or video_id in exclude_ids:
            continue
        if entry.get("is_live"):
            continue
        duration = entry.get("duration")
        if (
            max_duration_seconds
            and duration
            and duration > max_duration_seconds
        ):
            continue
        return entry
    return None


class YouTube:
    """Resolve queries to stream URLs, MP3 downloads and suggestions.

    Stream URLs are resolved right before playback (not when queued),
    because YouTube stream URLs expire after a few hours.
    """

    def __init__(self, max_duration_seconds: int, cookies_file: str | None = None):
        self.max_duration_seconds = max_duration_seconds
        self.cookies_file = cookies_file

    def _opts(self, fmt: str = "bestaudio/best", **extra) -> dict:
        opts: dict = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "skip_download": True,
            "format": fmt,
            "socket_timeout": 30,
            "retries": 3,
            "extractor_retries": 3,
            **extra,
        }
        if self.cookies_file and os.path.isfile(self.cookies_file):
            opts["cookiefile"] = self.cookies_file
        return opts

    @staticmethod
    def _target(query_or_id: str) -> str:
        if VIDEO_ID_RE.match(query_or_id):
            return f"https://www.youtube.com/watch?v={query_or_id}"
        if query_or_id.startswith(("http://", "https://")):
            return query_or_id
        return f"ytsearch1:{query_or_id}"

    def _extract(self, target: str, opts: dict) -> dict:
        try:
            with YoutubeDL(opts) as ydl:
                info = ydl.extract_info(target, download=False)
        except DownloadError as exc:
            raise TrackError(self._friendly(exc)) from exc
        if info and info.get("entries"):
            entries = [e for e in info["entries"] if e]
            info = entries[0] if entries else None
        if not info:
            raise TrackError("Koi result nahi mila. Thoda different naam try karo.")
        if info.get("is_live"):
            raise TrackError("Live stream voice chat mein play nahi ho sakta.")
        duration = info.get("duration")
        if duration and duration > self.max_duration_seconds:
            raise TrackError(
                f"Ye track bahut lamba hai ({format_duration(duration)}). "
                f"Limit {format_duration(self.max_duration_seconds)} hai."
            )
        return info

    @staticmethod
    def _to_track(info: dict, requested_by: str, kind: str) -> Track:
        duration = info.get("duration")
        if kind == "video":
            stream_url, audio_url = split_formats(info)
        else:
            stream_url, audio_url = str(info.get("url") or ""), ""
        if not stream_url:
            raise TrackError("Stream nahi mila. Dusra naam try karo.")
        return Track(
            video_id=str(info.get("id") or ""),
            title=str(info.get("title") or "Unknown title")[:200],
            uploader=str(info.get("uploader") or info.get("channel") or "Unknown")[:100],
            duration=int(duration) if duration else None,
            webpage_url=str(info.get("webpage_url") or ""),
            stream_url=stream_url,
            audio_url=audio_url,
            http_headers=dict(info.get("http_headers") or {}),
            requested_by=requested_by,
            kind=kind,
            thumbnail=str(
                info.get("thumbnail")
                or ((info.get("thumbnails") or [{}])[-1].get("url") or "")
            ),
        )

    def resolve(self, query_or_id: str, requested_by: str = "", kind: str = "audio") -> Track:
        fmt = (
            "bestvideo[height<=720]+bestaudio/best[height<=720]/best"
            if kind == "video"
            else "bestaudio/best"
        )
        info = self._extract(self._target(query_or_id), self._opts(fmt))
        return self._to_track(info, requested_by, kind)

    def download_mp3(self, query_or_id: str, workdir: Path, requested_by: str = "") -> tuple[Track, Path]:
        """Download as MP3 (192 kbps) into workdir. Caller cleans up."""
        track = self.resolve(query_or_id, requested_by, kind="audio")
        opts = self._opts(
            "bestaudio/best",
            skip_download=False,
            outtmpl=str(workdir / "%(id)s.%(ext)s"),
            max_filesize=MAX_DOWNLOAD_BYTES,
            postprocessors=[
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "192",
                }
            ],
        )
        try:
            with YoutubeDL(opts) as ydl:
                ydl.download([track.webpage_url or self._target(query_or_id)])
        except DownloadError as exc:
            raise TrackError(self._friendly(exc)) from exc
        mp3 = workdir / f"{track.video_id}.mp3"
        if not mp3.is_file():
            candidates = sorted(workdir.glob("*.mp3"))
            if not candidates:
                raise TrackError("Download ke baad MP3 file nahi bani. Dobara try karo.")
            mp3 = candidates[0]
        if mp3.stat().st_size > MAX_DOWNLOAD_BYTES:
            raise TrackError("File Telegram ki limit se badi hai. Chhota gaana try karo.")
        return track, mp3

    def search_many(self, query: str, limit: int = 5) -> list[Track]:
        opts = self._opts(extract_flat="in_playlist")
        try:
            with YoutubeDL(opts) as ydl:
                info = ydl.extract_info(f"ytsearch{limit}:{query}", download=False)
        except DownloadError as exc:
            raise TrackError(self._friendly(exc)) from exc
        tracks: list[Track] = []
        for entry in (info or {}).get("entries") or []:
            if not entry or not VIDEO_ID_RE.match(str(entry.get("id") or "")):
                continue
            duration = entry.get("duration")
            tracks.append(
                Track(
                    video_id=str(entry["id"]),
                    title=str(entry.get("title") or "Unknown title")[:200],
                    uploader=str(entry.get("uploader") or entry.get("channel") or "YouTube")[:100],
                    duration=int(duration) if duration else None,
                    webpage_url=f"https://www.youtube.com/watch?v={entry['id']}",
                    thumbnail=str(
                        entry.get("thumbnail")
                        or ((entry.get("thumbnails") or [{}])[-1].get("url") or "")
                    ),
                )
            )
        if not tracks:
            raise TrackError("Koi result nahi mila.")
        return tracks

    def trending(self, limit: int = 5) -> list[Track]:
        return self.search_many("trending songs india latest", limit)

    def suggestion(self, last: Track, exclude_ids: set[str]) -> Track | None:
        """Autoplay suggestion: a similar song to the one that just ended."""
        query = f"{last.uploader} {last.title} similar songs"
        opts = self._opts(extract_flat="in_playlist")
        try:
            with YoutubeDL(opts) as ydl:
                info = ydl.extract_info(f"ytsearch10:{query}", download=False)
        except DownloadError:
            return None
        entry = pick_suggestion(
            (info or {}).get("entries") or [],
            exclude_ids,
            max_duration_seconds=self.max_duration_seconds,
        )
        if not entry:
            return None
        duration = entry.get("duration")
        return Track(
            video_id=str(entry.get("id")),
            title=str(entry.get("title") or "Suggested song")[:200],
            uploader=str(entry.get("uploader") or entry.get("channel") or "YouTube")[:100],
            duration=int(duration) if duration else None,
            webpage_url=f"https://www.youtube.com/watch?v={entry.get('id')}",
            requested_by="Autoplay",
            kind=last.kind,
        )

    @staticmethod
    def _friendly(exc: Exception) -> str:
        text = str(exc).lower()
        if "sign in to confirm" in text or "not a bot" in text:
            return (
                "YouTube ne server ko temporarily block kiya hai. Kuch der baad "
                "try karo, ya README ka cookies wala step follow karo."
            )
        if "private video" in text or "video unavailable" in text:
            return "Ye video private ya unavailable hai."
        if "age-restricted" in text or "confirm your age" in text:
            return "Ye video age-restricted hai."
        return "Song search/download fail ho gaya. Dobara try karo ya dusra naam likho."
