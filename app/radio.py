from __future__ import annotations

"""Radio / mood stations: curated search queries queued as a set.

A station is not a live radio stream — it searches YouTube for the
mood and queues a shuffled batch, so every song is a normal track
(skip/voteskip/effects all keep working).
"""

# name -> (label, YouTube search query)
STATIONS: dict[str, tuple[str, str]] = {
    "bollywood": ("🎬 Bollywood Hits", "latest bollywood hits songs"),
    "punjabi": ("🕺 Punjabi Beats", "latest punjabi songs hits"),
    "romantic": ("💖 Romantic", "romantic hindi songs arijit singh"),
    "sad": ("💔 Sad / Dard Bhare", "sad hindi songs heart touching"),
    "lofi": ("📻 Lo-fi Chill", "hindi lofi chill songs"),
    "party": ("🎉 Party / Dance", "bollywood party dance songs"),
    "workout": ("💪 Workout / Gym", "workout motivation songs hindi english"),
    "retro": ("📼 Retro Golden", "old hindi songs kishore kumar lata"),
    "bhajan": ("🛕 Bhajan / Devotional", "bhajan devotional songs morning"),
    "anime": ("🌸 Anime Openings", "anime opening songs best"),
    "focus": ("📚 Study / Focus", "study focus instrumental music"),
}

ALIASES = {
    "hindi": "bollywood",
    "love": "romantic",
    "dance": "party",
    "gym": "workout",
    "old": "retro",
    "golden": "retro",
    "devotional": "bhajan",
    "study": "focus",
    "chill": "lofi",
}

STATION_TRACKS = 10


def get_station(name: str) -> tuple[str, str, str] | None:
    """Return (canonical name, label, query) or None if unknown."""
    key = name.strip().lower().replace("_", "").replace(" ", "")
    key = ALIASES.get(key, key)
    station = STATIONS.get(key)
    if station is None:
        return None
    return key, station[0], station[1]
