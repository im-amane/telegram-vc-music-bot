from __future__ import annotations

"""Personal playlists, favourites and listening rankings.

Storage is in-memory by default (free-tier disks are ephemeral, so a
restart/redeploy resets saved lists).  Set ``LIBRARY_FILE`` to a JSON
path to persist playlists/favourites across restarts on hosts that
keep the file.  Rankings always live in memory only.

Only track metadata (video id/title/uploader/duration) is stored —
stream URLs expire, so playback re-resolves by video id as usual.
"""

import json
import logging
import os
import tempfile
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .youtube import Track

log = logging.getLogger(__name__)

MAX_PLAYLISTS_PER_USER = 10
MAX_TRACKS_PER_LIST = 50
MAX_NAME_LENGTH = 40


class LibraryError(Exception):
    """User-friendly library failure."""


@dataclass(frozen=True)
class SavedTrack:
    video_id: str
    title: str
    uploader: str = ""
    duration: int | None = None

    @classmethod
    def from_track(cls, track: Track) -> "SavedTrack":
        return cls(
            video_id=track.video_id,
            title=track.title,
            uploader=track.uploader,
            duration=track.duration,
        )

    @property
    def key(self) -> str:
        return self.video_id or self.title.strip().lower()

    def to_track(self, requested_by: str = "", requested_by_id: int = 0) -> Track:
        return Track(
            video_id=self.video_id,
            title=self.title,
            uploader=self.uploader or "Unknown",
            duration=self.duration,
            webpage_url=(
                f"https://www.youtube.com/watch?v={self.video_id}"
                if self.video_id
                else ""
            ),
            requested_by=requested_by,
            requested_by_id=requested_by_id,
        )


@dataclass
class Playlist:
    name: str
    tracks: list[SavedTrack] = field(default_factory=list)


def _clean_name(name: str) -> str:
    cleaned = " ".join(name.strip().split())
    if not cleaned:
        raise LibraryError("Playlist ka naam bhi likho.")
    if len(cleaned) > MAX_NAME_LENGTH:
        raise LibraryError(f"Naam bahut lamba hai (max {MAX_NAME_LENGTH} akshar).")
    return cleaned


def _dedupe(tracks: list[SavedTrack]) -> list[SavedTrack]:
    seen: set[str] = set()
    unique: list[SavedTrack] = []
    for track in tracks:
        if track.key in seen:
            continue
        seen.add(track.key)
        unique.append(track)
    return unique


class Library:
    """Per-user playlists + favourites."""

    def __init__(self, path: str | None = None):
        self.path = Path(path) if path else None
        self._playlists: dict[int, dict[str, Playlist]] = {}
        self._favourites: dict[int, list[SavedTrack]] = {}
        if self.path:
            self._load()

    # -- playlists -----------------------------------------------------
    def save_playlist(self, user_id: int, name: str, tracks: list[Track]) -> int:
        """Save (or overwrite) a playlist from live tracks. Returns count."""
        cleaned = _clean_name(name)
        saved = _dedupe([SavedTrack.from_track(t) for t in tracks])
        if not saved:
            raise LibraryError("Save karne ke liye koi gaana nahi hai.")
        if len(saved) > MAX_TRACKS_PER_LIST:
            saved = saved[:MAX_TRACKS_PER_LIST]
        mine = self._playlists.setdefault(user_id, {})
        key = cleaned.lower()
        if key not in mine and len(mine) >= MAX_PLAYLISTS_PER_USER:
            raise LibraryError(
                f"Max {MAX_PLAYLISTS_PER_USER} playlists rakh sakte ho. "
                "Pehle ek delete karo: /playlist delete <naam>"
            )
        mine[key] = Playlist(name=cleaned, tracks=saved)
        self._persist()
        return len(saved)

    def add_to_playlist(self, user_id: int, name: str, track: Track) -> int:
        """Append one track, creating the playlist if needed."""
        cleaned = _clean_name(name)
        mine = self._playlists.setdefault(user_id, {})
        key = cleaned.lower()
        playlist = mine.get(key)
        if playlist is None:
            if len(mine) >= MAX_PLAYLISTS_PER_USER:
                raise LibraryError(
                    f"Max {MAX_PLAYLISTS_PER_USER} playlists rakh sakte ho."
                )
            playlist = mine[key] = Playlist(name=cleaned)
        saved = SavedTrack.from_track(track)
        if any(t.key == saved.key for t in playlist.tracks):
            raise LibraryError("Ye gaana is playlist mein pehle se hai.")
        if len(playlist.tracks) >= MAX_TRACKS_PER_LIST:
            raise LibraryError(f"Playlist full hai (max {MAX_TRACKS_PER_LIST} gaane).")
        playlist.tracks.append(saved)
        self._persist()
        return len(playlist.tracks)

    def get_playlist(self, user_id: int, name: str) -> Playlist | None:
        return self._playlists.get(user_id, {}).get(_clean_name(name).lower())

    def list_playlists(self, user_id: int) -> list[tuple[str, int]]:
        return [
            (p.name, len(p.tracks))
            for p in sorted(
                self._playlists.get(user_id, {}).values(),
                key=lambda p: p.name.lower(),
            )
        ]

    def delete_playlist(self, user_id: int, name: str) -> bool:
        mine = self._playlists.get(user_id, {})
        removed = mine.pop(_clean_name(name).lower(), None) is not None
        if removed:
            self._persist()
        return removed

    # -- favourites ----------------------------------------------------
    def add_favourite(self, user_id: int, track: Track) -> bool:
        """True if newly added, False if it was already a favourite."""
        favourites = self._favourites.setdefault(user_id, [])
        saved = SavedTrack.from_track(track)
        if any(t.key == saved.key for t in favourites):
            return False
        if len(favourites) >= MAX_TRACKS_PER_LIST:
            raise LibraryError(
                f"Favourites full hain (max {MAX_TRACKS_PER_LIST}). "
                "/fav remove <number> se kuch hatao."
            )
        favourites.append(saved)
        self._persist()
        return True

    def favourites(self, user_id: int) -> list[SavedTrack]:
        return list(self._favourites.get(user_id, []))

    def remove_favourite(self, user_id: int, position: int) -> SavedTrack | None:
        favourites = self._favourites.get(user_id, [])
        if position < 1 or position > len(favourites):
            return None
        removed = favourites.pop(position - 1)
        self._persist()
        return removed

    def clear_favourites(self, user_id: int) -> int:
        count = len(self._favourites.get(user_id, []))
        self._favourites[user_id] = []
        if count:
            self._persist()
        return count

    # -- optional JSON persistence --------------------------------------
    def _load(self) -> None:
        assert self.path is not None
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except Exception:  # noqa: BLE001 - corrupt file must not kill the bot
            log.exception("library file %s padh nahi paya, khaali se shuru", self.path)
            return
        try:
            for user_id, playlists in (data.get("playlists") or {}).items():
                self._playlists[int(user_id)] = {
                    key: Playlist(
                        name=str(p["name"]),
                        tracks=[SavedTrack(**t) for t in p.get("tracks") or []],
                    )
                    for key, p in playlists.items()
                }
            for user_id, tracks in (data.get("favourites") or {}).items():
                self._favourites[int(user_id)] = [SavedTrack(**t) for t in tracks]
        except Exception:  # noqa: BLE001
            log.exception("library file %s ka format galat hai, khaali se shuru", self.path)
            self._playlists, self._favourites = {}, {}

    def _persist(self) -> None:
        if not self.path:
            return
        data = {
            "playlists": {
                str(user_id): {
                    key: {"name": p.name, "tracks": [asdict(t) for t in p.tracks]}
                    for key, p in playlists.items()
                }
                for user_id, playlists in self._playlists.items()
            },
            "favourites": {
                str(user_id): [asdict(t) for t in tracks]
                for user_id, tracks in self._favourites.items()
            },
        }
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False)
            os.replace(tmp, self.path)
        except Exception:  # noqa: BLE001 - saving must never break playback
            log.exception("library file %s mein save nahi ho paya", self.path)


class Rankings:
    """Top listeners (by songs requested/played) and top tracks.

    A "listener" here is the user who requested a song that actually
    started playing — the bot cannot see who silently listened.
    In-memory only; resets when the bot restarts.
    """

    def __init__(self):
        self._users: Counter[int] = Counter()
        self._names: dict[int, str] = {}
        self._tracks: Counter[str] = Counter()
        self._track_titles: dict[str, str] = {}

    def record(self, track: Track) -> None:
        if track.requested_by_id:
            self._users[track.requested_by_id] += 1
            if track.requested_by:
                self._names[track.requested_by_id] = track.requested_by
        key = track.video_id or track.title.strip().lower()
        if key:
            self._tracks[key] += 1
            self._track_titles[key] = track.title

    def top_users(self, limit: int = 10) -> list[tuple[str, int]]:
        return [
            (self._names.get(user_id, "Listener"), count)
            for user_id, count in self._users.most_common(limit)
        ]

    def top_tracks(self, limit: int = 10) -> list[tuple[str, int]]:
        return [
            (self._track_titles.get(key, key), count)
            for key, count in self._tracks.most_common(limit)
        ]
