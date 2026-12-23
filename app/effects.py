from __future__ import annotations

"""Audio effect presets + speed, as ffmpeg filter strings.

PyTgCalls passes ``ffmpeg_parameters`` to both ffmpeg and ffprobe.
Its syntax splits parameters into ``--base`` / ``--audio`` / ``--video``
sections, each with ``---start`` (before ``-i``), ``---mid`` (after
``-i``, before the output options) and ``---end`` parts.  Audio filters
therefore go in ``--audio ---mid -af <filter>`` so the video stream is
untouched; ffprobe does not know ``-af`` but PyTgCalls strips flags the
target binary does not support, so the probe still works.

Presets are original filter chains built from stock ffmpeg filters.
"""

# name -> (label, ffmpeg -af filter chain or None for plain playback)
PRESETS: dict[str, tuple[str, str | None]] = {
    "off": ("Normal (koi effect nahi)", None),
    "bass": (
        "🔊 Bass Boost",
        "bass=g=10:f=110:w=0.6,alimiter=limit=0.9",
    ),
    "nightcore": (
        "🌙 Nightcore (pitch + speed up)",
        # Normalise to 48 kHz first so the pitch factor is exact
        # whatever sample rate YouTube served.
        "aresample=48000,asetrate=48000*1.25,aresample=48000",
    ),
    "slowed": (
        "🐌 Slowed (pitch + speed down)",
        "aresample=48000,asetrate=48000*0.85,aresample=48000",
    ),
    "lofi": (
        "📻 Lo-fi (purana radio jaisa)",
        "lowpass=f=3800,highpass=f=120,"
        "acompressor=threshold=-18dB:ratio=3,alimiter=limit=0.9",
    ),
    "8d": (
        "🎧 8D Audio (awaaz ghoomti hui)",
        "apulsator=hz=0.125:amount=0.85",
    ),
}

ALIASES = {
    "normal": "off",
    "none": "off",
    "disable": "off",
    "bassboost": "bass",
    "night": "nightcore",
    "slow": "slowed",
    "lo-fi": "lofi",
    "8daudio": "8d",
}

MIN_SPEED = 0.5
MAX_SPEED = 2.0


def normalize_effect(name: str) -> str | None:
    """Canonical preset name for user input, or None if unknown."""
    key = name.strip().lower().replace("_", "").replace(" ", "")
    key = ALIASES.get(key, key)
    return key if key in PRESETS else None


def effect_label(name: str) -> str:
    return PRESETS.get(name, PRESETS["off"])[0]


def parse_speed(text: str) -> float | None:
    """Parse "1.25", "1.25x" or "off"/"normal" (=1.0); None if invalid."""
    raw = text.strip().lower()
    if raw in ("off", "normal", "reset", "1", "1.0", "1x"):
        return 1.0
    if raw.endswith("x"):
        raw = raw[:-1]
    try:
        speed = float(raw)
    except ValueError:
        return None
    if not MIN_SPEED <= speed <= MAX_SPEED:
        return None
    return round(speed, 2)


def _atempo(speed: float) -> str:
    # atempo accepts 0.5-100 in modern ffmpeg; our range is 0.5-2.0.
    return f"atempo={speed:g}"


def build_ffmpeg_parameters(
    seek_seconds: int = 0, effect: str = "off", speed: float = 1.0
) -> str | None:
    """Compose the PyTgCalls ``ffmpeg_parameters`` string.

    Seek is an input option (``-ss`` before ``-i``, applies to audio
    and video).  Effect/speed are audio-only output filters.
    Returns None when plain playback needs no parameters at all.
    """
    parts: list[str] = []
    if seek_seconds:
        parts.append(f"-ss {int(seek_seconds)}")
    filters: list[str] = []
    preset_filter = PRESETS.get(effect, PRESETS["off"])[1]
    if preset_filter:
        filters.append(preset_filter)
    if speed and abs(speed - 1.0) > 1e-9:
        filters.append(_atempo(speed))
    if filters:
        parts.append(f"--audio ---mid -af {','.join(filters)}")
    return " ".join(parts) if parts else None
