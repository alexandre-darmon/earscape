"""Small value parsers shared by the partition, the cast file and (later) the mixer.

Formats come from PRD 11.5 and 11.6: durations `4s` or `500ms`, gains `-20dB`, offsets `+0.4s`,
named positions such as `left-far`, and room presets. Each parser returns None on invalid input,
so callers can report the error with the right line number.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_DURATION = re.compile(r"^(\d+(?:\.\d+)?)(s|ms)$")
_OFFSET = re.compile(r"^([+-]?)(\d+(?:\.\d+)?)(s|ms)$")
_GAIN = re.compile(r"^([+-]?\d+(?:\.\d+)?)\s*dB$")
_NUMBER = re.compile(r"^[+-]?\d+(?:\.\d+)?$")

# PRD 11.6: azimuth positive to the listener's right, elevation positive above.
DIRECTIONS: dict[str, tuple[float, float]] = {
    "front": (0.0, 0.0),
    "front-right": (45.0, 0.0),
    "right": (90.0, 0.0),
    "back-right": (135.0, 0.0),
    "back": (180.0, 0.0),
    "back-left": (-135.0, 0.0),
    "left": (-90.0, 0.0),
    "front-left": (-45.0, 0.0),
    "above": (0.0, 60.0),
    "below": (0.0, -45.0),
}
DISTANCES: dict[str, float] = {"near": 1.0, "mid": 3.0, "far": 12.0}

# PRD 13.5.4.
ROOMS: tuple[str, ...] = ("none", "room", "hall", "outdoor", "outdoor-rain", "cave")

MIN_DISTANCE = 0.5


@dataclass(frozen=True)
class Position:
    """A source position: azimuth and elevation in degrees, distance in metres."""

    az: float
    el: float
    dist: float
    name: str | None = None


def parse_duration(text: object) -> float | None:
    """`4s`, `0.5s` or `500ms` to seconds. Negative values and bare numbers are invalid."""
    if not isinstance(text, str):
        return None
    match = _DURATION.match(text.strip())
    if not match:
        return None
    value = float(match.group(1))
    return value / 1000.0 if match.group(2) == "ms" else value


def parse_offset(text: object) -> float | None:
    """`+0.4s`, `-0.5s`, `0s` or `-200ms` to signed seconds."""
    if not isinstance(text, str):
        return None
    match = _OFFSET.match(text.strip())
    if not match:
        return None
    value = float(match.group(2))
    if match.group(3) == "ms":
        value /= 1000.0
    return -value if match.group(1) == "-" else value


def parse_gain(text: object) -> float | None:
    """`-20dB` or `+3dB` to decibels."""
    if not isinstance(text, str):
        return None
    match = _GAIN.match(text.strip())
    return float(match.group(1)) if match else None


def parse_number(text: object) -> float | None:
    """A plain decimal number, as used by `az`, `el` and `dist`."""
    if isinstance(text, bool):
        return None
    if isinstance(text, int | float):
        return float(text)
    if not isinstance(text, str) or not _NUMBER.match(text.strip()):
        return None
    return float(text)


def parse_position(text: object) -> Position | None:
    """A named position `<direction>-<distance>`, for example `back-right-near`."""
    if not isinstance(text, str):
        return None
    name = text.strip()
    direction, sep, distance = name.rpartition("-")
    if not sep or direction not in DIRECTIONS or distance not in DISTANCES:
        return None
    az, el = DIRECTIONS[direction]
    return Position(az=az, el=el, dist=DISTANCES[distance], name=name)


def parse_distance(text: object) -> float | None:
    """Distance in metres, at least 0.5. Accepts `3` or `3m`."""
    if isinstance(text, str) and text.strip().endswith("m"):
        text = text.strip()[:-1]
    value = parse_number(text)
    if value is None or value < MIN_DISTANCE:
        return None
    return value


def parse_azimuth(text: object) -> float | None:
    """Azimuth in degrees, from -180 to 180."""
    value = parse_number(text)
    return value if value is not None and -180.0 <= value <= 180.0 else None


def parse_elevation(text: object) -> float | None:
    """Elevation in degrees, from -90 to 90."""
    value = parse_number(text)
    return value if value is not None and -90.0 <= value <= 90.0 else None


def format_seconds(seconds: float) -> str:
    """Seconds as `m:ss`, for stats."""
    total = int(round(seconds))
    return f"{total // 60}:{total % 60:02d}"
