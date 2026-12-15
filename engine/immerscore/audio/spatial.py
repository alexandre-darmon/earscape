"""Source positions, trajectories, spatializers and distance (PRD 11.6, 13.5.2 and 13.5.3).

Conventions of the partition (PRD 11.6): azimuth `az` in degrees, 0 in front, positive to the
listener's right, +/-180 behind; elevation `el` in degrees, positive above; distance `dist` in metres,
at least 0.5. SOFA files count azimuth the other way (positive to the left): `sofa_to_az` and
`az_to_sofa` are the only place where that is converted.

A spatializer turns a mono source and its trajectory into stereo. Distance (gain, air absorption,
reverb send) is applied separately by `apply_distance` and `reverb_send_db`, so both spatializers
share it. `place` does both.
"""

from __future__ import annotations

import math
import warnings
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import numpy as np
from scipy.signal import butter, fftconvolve

from ..score.units import DIRECTIONS, DISTANCES, MIN_DISTANCE, Position, parse_position
from .io import FLUSH_BELOW, SR, as_frames, db_to_gain, guard_denormals, iir_filter, resample

__all__ = [
    "DIRECTIONS",
    "DISTANCES",
    "HrtfSpatializer",
    "Move",
    "Position",
    "SimpleSpatializer",
    "Spatializer",
    "Trajectory",
    "air_absorption_hz",
    "apply_distance",
    "az_to_sofa",
    "distance_gain_db",
    "itd_seconds",
    "make_position",
    "named_position",
    "place",
    "render_head",
    "reverb_send_db",
    "shortest_arc",
    "sofa_to_az",
    "spatializer_from_config",
    "wrap_az",
]

HOP_S = 0.02  # control rate of moving sources (PRD 13.5.2: 20 ms hops)

# Simple spatializer. Woodworth's model of the interaural time difference for a head of radius
# 8.75 cm gives 0.66 ms at 90 degrees.
HEAD_RADIUS_M = 0.0875
SPEED_OF_SOUND = 343.0
PAN_WIDTH = 0.6  # about 10 dB between the ears at 90 degrees; 1.0 would mute the far ear
HEAD_SHADOW_HZ = 1800.0

# Distance (PRD 13.5.3).
DISTANCE_GAIN_FLOOR_DB = -15.0
AIR_NEAR_HZ, AIR_FAR_HZ = 18_000.0, 5_000.0
REVERB_SEND_FAR_DB = 9.0
NEAR_M, FAR_M = 1.0, 12.0


# --- Positions and the SOFA azimuth convention --------------------------------------------------


def wrap_az(az):
    """Azimuth in degrees wrapped to [-180, 180). Works on numbers and arrays."""
    wrapped = (np.asarray(az, dtype=np.float64) + 180.0) % 360.0 - 180.0
    return float(wrapped) if wrapped.ndim == 0 else wrapped


def sofa_to_az(sofa_az):
    """SOFA azimuth (counter-clockwise, positive to the left, often 0 to 360) to partition azimuth."""
    return wrap_az(-np.asarray(sofa_az, dtype=np.float64))


def az_to_sofa(az):
    """Partition azimuth (positive to the right) to SOFA azimuth (positive to the left, 0 to 360)."""
    value = (-np.asarray(az, dtype=np.float64)) % 360.0
    return float(value) if value.ndim == 0 else value


def named_position(name: str) -> Position:
    """A named position such as `left-far` or `back-right-near` (PRD 11.6)."""
    position = parse_position(name)
    if position is None:
        raise ValueError(f"unknown position '{name}' (use <direction>-<distance>, for example left-mid)")
    return position


def make_position(
    pos: str | Position | None = None,
    az: float | None = None,
    el: float | None = None,
    dist: float | None = None,
    default: str = "front-mid",
) -> Position:
    """Resolve the position parameters of a cue or a line: `az`, `el` and `dist` override `pos` (PRD 11.5).

    Without `pos`, the base is `default` (the cast position, else `front-mid`). Distances under 0.5 m
    are raised to 0.5 m and elevation is kept between -90 and 90 degrees.
    """
    if isinstance(pos, Position):
        base = pos
    else:
        base = named_position(pos or default)
    if az is None and el is None and dist is None:
        return Position(wrap_az(base.az), base.el, max(MIN_DISTANCE, base.dist), base.name)
    return Position(
        az=wrap_az(base.az if az is None else az),
        el=float(np.clip(base.el if el is None else el, -90.0, 90.0)),
        dist=max(MIN_DISTANCE, float(base.dist if dist is None else dist)),
    )


def shortest_arc(from_az: float, to_az: float) -> float:
    """Signed azimuth change in degrees along the shortest arc.

    When both ways are equally long (for example left to right), the source passes in front.
    """
    delta = (to_az - from_az) % 360.0
    if delta > 180.0:
        delta -= 360.0
    elif delta == 180.0 and wrap_az(from_az) > 0.0:
        delta = -180.0
    return delta


# --- Trajectories ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Move:
    """A move to `to`, starting `start` seconds after the source starts and lasting `duration` seconds."""

    to: Position
    start: float
    duration: float


@dataclass(frozen=True)
class Trajectory:
    """Where a source is over time: a starting position, then zero or more moves.

    Times are in seconds from the first sample of the source. During a move, azimuth follows the
    shortest arc, elevation and distance change linearly. A move that starts while another one is
    running starts from where the source is at that moment.
    """

    origin: Position
    moves: tuple[Move, ...] = ()

    @classmethod
    def static(cls, position: Position) -> Trajectory:
        return cls(position)

    @classmethod
    def moving(cls, start: Position, end: Position, duration: float, at: float = 0.0) -> Trajectory:
        """From `start` to `end` over `duration` seconds, beginning `at` seconds after the source starts."""
        return cls(start, (Move(end, float(at), float(duration)),))

    def then(self, to: Position, start: float, duration: float) -> Trajectory:
        """The same trajectory with one more move (a MOVE cue)."""
        moves = sorted((*self.moves, Move(to, float(start), float(duration))), key=lambda move: move.start)
        return Trajectory(self.origin, tuple(moves))

    @property
    def is_static(self) -> bool:
        return all(_same_place(move.to, self.origin) for move in self.moves)

    def at(self, times) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Azimuth, elevation and distance at each time (seconds), as arrays."""
        t = np.atleast_1d(np.asarray(times, dtype=np.float64))
        az = np.full(t.shape, self.origin.az)
        el = np.full(t.shape, self.origin.el)
        dist = np.full(t.shape, self.origin.dist)
        for index, move in enumerate(self.moves):
            begin = Trajectory(self.origin, self.moves[:index]).position_at(move.start)
            active = t >= move.start
            if move.duration > 0:
                frac = np.clip((t - move.start) / move.duration, 0.0, 1.0)
            else:
                frac = active.astype(np.float64)
            delta = shortest_arc(begin.az, move.to.az)
            az = np.where(active, begin.az + frac * delta, az)
            el = np.where(active, begin.el + frac * (move.to.el - begin.el), el)
            dist = np.where(active, begin.dist + frac * (move.to.dist - begin.dist), dist)
        return wrap_az(az), el, dist

    def position_at(self, time: float) -> Position:
        az, el, dist = self.at([time])
        return Position(float(az[0]), float(el[0]), float(dist[0]))

    def mean_distance(self, seconds: float) -> float:
        """Average distance over the first `seconds`, for a reverb send that does not change over time."""
        if self.is_static:
            return self.origin.dist
        _, _, dist = self.at(np.linspace(0.0, max(seconds, 0.0), 64))
        return float(dist.mean())


def _same_place(a: Position, b: Position) -> bool:
    return abs(shortest_arc(a.az, b.az)) < 1e-9 and abs(a.el - b.el) < 1e-9 and abs(a.dist - b.dist) < 1e-9


def _sample_times(frames: int) -> np.ndarray:
    return np.arange(frames, dtype=np.float64) / SR


# --- Spatializers -------------------------------------------------------------------------------


class Spatializer(Protocol):
    """Turns a mono source (frames, 1) and its trajectory into stereo (frames, 2) of the same length."""

    name: str

    def render(self, mono: np.ndarray, trajectory: Trajectory) -> np.ndarray: ...


def _mono_samples(mono: np.ndarray) -> np.ndarray:
    data = as_frames(mono)
    if data.shape[1] != 1:
        raise ValueError(f"a spatializer takes a mono source (frames, 1), got {data.shape}")
    return data[:, 0].astype(np.float64)


def _fractional_delay(signal: np.ndarray, delay_samples) -> np.ndarray:
    """Delay by a (possibly time-varying) number of samples with linear interpolation."""
    index = np.arange(signal.shape[0], dtype=np.float64)
    return np.interp(index - delay_samples, index, signal, left=0.0, right=0.0)


def itd_seconds(az, el=0.0):
    """Interaural time difference (Woodworth's model): 0 in front, 0.66 ms at 90 degrees, folded at the back."""
    side = np.sin(np.radians(az)) * np.cos(np.radians(el))
    lateral = np.abs(np.arcsin(np.clip(side, -1.0, 1.0)))
    return _scalar_or_array(HEAD_RADIUS_M / SPEED_OF_SOUND * (lateral + np.sin(lateral)))


class SimpleSpatializer:
    """Panning without an HRTF file (PRD 13.5.2): the fallback and the CI mode.

    The lateral angle asin(sin(az) * cos(el)) folds back positions onto the sides and keeps their
    sign, so `back-right` is heard on the right. From it: constant-power panning, an interaural time
    difference up to 0.66 ms (fractional delay on the far ear) and a head shadow (the far ear is
    blended with a low-passed copy). Every control value is computed per sample, so moving sources
    change smoothly.
    """

    name = "simple"

    def render(self, mono: np.ndarray, trajectory: Trajectory) -> np.ndarray:
        x = _mono_samples(mono)
        frames = x.shape[0]
        if frames == 0:
            return np.zeros((0, 2), dtype=np.float32)
        if trajectory.is_static:
            az, el = np.array([trajectory.origin.az]), np.array([trajectory.origin.el])
        else:
            az, el, _ = trajectory.at(_sample_times(frames))
        side = np.sin(np.radians(az)) * np.cos(np.radians(el))  # -1 full left, +1 full right
        itd = itd_seconds(az, el) * SR  # in samples
        angle = (1.0 + PAN_WIDTH * side) * np.pi / 4.0
        shadowed = iir_filter(butter(2, HEAD_SHADOW_HZ, btype="lowpass", fs=SR, output="sos"), x)[:, 0]
        ears = []
        for far, gain in ((np.maximum(side, 0.0), np.cos(angle)), (np.maximum(-side, 0.0), np.sin(angle))):
            ear = (1.0 - far) * x + far * shadowed
            delay = itd * (far > 0)
            if np.any(delay > 0):
                ear = _fractional_delay(ear, np.broadcast_to(delay, (frames,)))
            ears.append(ear * gain)
        return np.stack(ears, axis=1).astype(np.float32)


class HrtfSpatializer:
    """Binaural rendering with head-related impulse responses from a SOFA file (PRD 13.5.2).

    The file is read with h5py: `Data.IR` (measurements, 2 ears, taps), `SourcePosition` and
    `Data.SamplingRate`. Responses are resampled to 48 kHz and scaled so a source in front keeps its
    power. A static source is one convolution. A moving source is cut into 20 ms hops with 40 ms
    raised-cosine windows that sum to one; each hop is convolved with the response nearest to its
    direction and the results are overlap-added, so consecutive responses crossfade without clicks.
    """

    name = "hrtf"

    def __init__(self, sofa_path: str | Path):
        import h5py

        self.path = Path(sofa_path)
        with h5py.File(self.path, "r") as sofa:
            irs = np.asarray(sofa["Data.IR"], dtype=np.float64)
            positions = np.asarray(sofa["SourcePosition"], dtype=np.float64)
            rate = float(np.asarray(sofa["Data.SamplingRate"]).ravel()[0])
            position_type = _attribute(sofa["SourcePosition"], "Type", "spherical")
            receivers = np.asarray(sofa["ReceiverPosition"], dtype=np.float64) if "ReceiverPosition" in sofa else None
        if irs.ndim != 3 or irs.shape[1] != 2:
            raise ValueError(f"{self.path}: Data.IR must have shape (measurements, 2, taps), got {irs.shape}")
        positions = np.broadcast_to(positions.reshape(-1, 3), (irs.shape[0], 3)).copy()
        if position_type.lower().startswith("cartesian"):
            positions = _cartesian_to_spherical(positions)
        if receivers is not None and _left_ear_index(receivers) == 1:
            irs = irs[:, ::-1, :]  # SOFA puts the left ear at positive y: make index 0 the left ear
        irs = _resample_irs(irs, rate)
        self.az = sofa_to_az(positions[:, 0])
        self.el = positions[:, 1]
        self.directions = _unit_vectors(self.az, self.el)
        front = self.nearest(np.array([0.0]), np.array([0.0]))[0]
        energy = float(np.sum(irs[front] ** 2))
        if energy <= 0:
            raise ValueError(f"{self.path}: the response in front of the listener is silent")
        self.irs = irs / math.sqrt(energy)  # (measurements, 2, taps)

    def nearest(self, az: np.ndarray, el: np.ndarray) -> np.ndarray:
        """Index of the measured direction nearest to each (az, el), by the largest dot product."""
        return np.argmax(_unit_vectors(az, el) @ self.directions.T, axis=1)

    def render(self, mono: np.ndarray, trajectory: Trajectory) -> np.ndarray:
        x = _mono_samples(mono)
        frames = x.shape[0]
        if frames == 0:
            return np.zeros((0, 2), dtype=np.float32)
        if trajectory.is_static:
            index = self.nearest(np.array([trajectory.origin.az]), np.array([trajectory.origin.el]))[0]
            out = fftconvolve(x[:, None], self.irs[index].T, axes=0)[:frames]
            return out.astype(np.float32)
        return self._render_moving(x, trajectory)

    def _render_moving(self, x: np.ndarray, trajectory: Trajectory) -> np.ndarray:
        frames = x.shape[0]
        hop = int(round(HOP_S * SR))
        count = (hop + frames - 1) // hop + 1  # windows needed to cover every sample twice
        padded = np.zeros((count + 1) * hop)
        padded[hop : hop + frames] = x
        window = 0.5 - 0.5 * np.cos(2.0 * np.pi * np.arange(2 * hop) / (2 * hop))  # periodic: sums to 1
        az, el, _ = trajectory.at(np.arange(count) * hop / SR)  # window f is centred on sample f * hop
        chosen = self.nearest(az, el)
        taps = self.irs.shape[2]
        out = np.zeros(((count + 1) * hop + taps, 2))
        batch = 256
        for first in range(0, count, batch):
            last = min(count, first + batch)
            starts = np.arange(first, last) * hop
            segments = np.stack([padded[s : s + 2 * hop] for s in starts]) * window
            responses = np.transpose(self.irs[chosen[first:last]], (0, 2, 1))  # (n, taps, 2)
            convolved = fftconvolve(segments[:, :, None], responses, axes=1)  # (n, 2 * hop + taps - 1, 2)
            length = convolved.shape[1]
            for offset, block in zip(starts, convolved, strict=True):
                out[offset : offset + length] += block
        return out[hop : hop + frames].astype(np.float32)


def _attribute(dataset, name: str, default: str) -> str:
    value = dataset.attrs.get(name, default)
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    if isinstance(value, np.ndarray):
        value = value.ravel()[0]
        return value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value)
    return str(value)


def _left_ear_index(receivers: np.ndarray) -> int:
    """Which receiver is the left ear: SOFA uses y positive to the left."""
    points = receivers.reshape(receivers.shape[0], -1)
    if points.shape[0] != 2 or points.shape[1] < 2:
        return 0
    return 0 if points[0, 1] >= points[1, 1] else 1


def _cartesian_to_spherical(points: np.ndarray) -> np.ndarray:
    """SOFA cartesian (x front, y left, z up) to SOFA spherical (azimuth, elevation in degrees, radius)."""
    x, y, z = points[:, 0], points[:, 1], points[:, 2]
    azimuth = np.degrees(np.arctan2(y, x))
    elevation = np.degrees(np.arctan2(z, np.hypot(x, y)))
    return np.stack([azimuth, elevation, np.sqrt(x * x + y * y + z * z)], axis=1)


def _unit_vectors(az, el) -> np.ndarray:
    """Directions in the partition convention as unit vectors (front, right, up)."""
    az_r, el_r = np.radians(np.asarray(az, dtype=np.float64)), np.radians(np.asarray(el, dtype=np.float64))
    return np.stack([np.cos(el_r) * np.cos(az_r), np.cos(el_r) * np.sin(az_r), np.sin(el_r)], axis=-1)


def _resample_irs(irs: np.ndarray, rate: float) -> np.ndarray:
    """Resample every response (measurements, 2, taps) to 48 kHz along the taps."""
    if int(round(rate)) == SR:
        return irs
    flat = irs.reshape(-1, irs.shape[2]).T  # (taps, measurements * 2): resample along frames
    resampled = resample(flat, int(round(rate)), SR).astype(np.float64)
    return resampled.T.reshape(irs.shape[0], 2, -1)


def render_head(mono: np.ndarray) -> np.ndarray:
    """A source in the listener's head (`spatial: head`, the narrator): centred, dry, not spatialized.

    Both channels get the constant-power centre gain (-3 dB), so the narrator and a character in
    front at the same level sound equally loud.
    """
    x = _mono_samples(mono)
    return np.repeat((x * math.sqrt(0.5))[:, None], 2, axis=1).astype(np.float32)


def spatializer_from_config(
    config: dict | None, root: str | Path, on_warning: Callable[[str], None] | None = None
) -> Spatializer:
    """The spatializer chosen by `spatial.mode` in engines.yaml (`simple` or `hrtf`).

    `spatial.sofa` is relative to the repository root. When the mode is `hrtf` and the file is missing,
    the simple spatializer is used and a warning is given (to `on_warning`, else `warnings.warn`).
    """
    spatial = (config or {}).get("spatial") or {}
    mode = str(spatial.get("mode") or "simple").strip().lower()
    if mode == "simple":
        return SimpleSpatializer()
    if mode != "hrtf":
        raise ValueError(f"engines.yaml: spatial.mode must be 'simple' or 'hrtf', not '{mode}'")
    sofa = spatial.get("sofa")
    path = Path(sofa) if sofa else None
    if path is not None and not path.is_absolute():
        path = Path(root) / path
    if path is None or not path.is_file():
        where = f"'{path}'" if path is not None else "(spatial.sofa is not set)"
        message = (
            f"spatial.mode is hrtf but the SOFA file {where} is missing: using the simple spatializer. "
            "Run 'immerscore doctor --fetch-assets' to download it."
        )
        if on_warning is not None:
            on_warning(message)
        else:
            warnings.warn(message, stacklevel=2)
        return SimpleSpatializer()
    return HrtfSpatializer(path)


# --- Distance (PRD 13.5.3) ----------------------------------------------------------------------


def _log_fraction(dist) -> np.ndarray:
    """Where a distance sits between 1 m (0.0) and 12 m (1.0) on a log scale, clamped."""
    d = np.clip(np.asarray(dist, dtype=np.float64), NEAR_M, FAR_M)
    return np.log(d / NEAR_M) / math.log(FAR_M / NEAR_M)


def _scalar_or_array(value: np.ndarray):
    return float(value) if np.ndim(value) == 0 else value


def distance_gain_db(dist):
    """-10 * log10(d) dB for d >= 1 m, never below -15 dB; 0 dB closer than 1 m. A gentle law."""
    d = np.maximum(np.asarray(dist, dtype=np.float64), NEAR_M)
    return _scalar_or_array(np.maximum(DISTANCE_GAIN_FLOOR_DB, -10.0 * np.log10(d)))


def air_absorption_hz(dist):
    """Low-pass cutoff for air absorption: 18 kHz at 1 m to 5 kHz at 12 m, on a log scale."""
    fraction = _log_fraction(dist)
    return _scalar_or_array(AIR_NEAR_HZ * (AIR_FAR_HZ / AIR_NEAR_HZ) ** fraction)


def reverb_send_db(dist):
    """Reverb send relative to the room preset: +0 dB at 1 m to +9 dB at 12 m, on a log scale of distance."""
    return _scalar_or_array(REVERB_SEND_FAR_DB * _log_fraction(dist))


def _one_pole(cutoff_hz: float) -> float:
    """Coefficient of one stage of the air-absorption filter (two one-pole low-pass stages in series).

    Each stage is tuned higher than the cutoff so the pair is 3 dB down at `cutoff_hz` (12 dB/octave).
    """
    stage_hz = cutoff_hz / math.sqrt(math.sqrt(2.0) - 1.0)
    return 1.0 - math.exp(-2.0 * math.pi * stage_hz / SR)


def _air_lowpass(x: np.ndarray, cutoffs: np.ndarray, hop: int) -> np.ndarray:
    """Two one-pole low-pass stages whose cutoff can change every `hop` frames (one cutoff per hop).

    A one-pole filter's state is its last output, so a new cutoff continues exactly from where the
    signal is: changing it never makes a click.
    """
    from scipy.signal import lfilter

    signal = guard_denormals(x)
    for _stage in range(2):
        out = np.empty_like(signal)
        last = 0.0
        for block, start in enumerate(range(0, signal.shape[0], hop)):
            a = _one_pole(float(cutoffs[min(block, cutoffs.shape[0] - 1)]))
            segment = signal[start : start + hop]
            out[start : start + hop], _ = lfilter([a], [1.0, a - 1.0], segment, zi=[(1.0 - a) * last])
            last = out[start + segment.shape[0] - 1]
        signal = out
    signal[np.abs(signal) < FLUSH_BELOW] = 0.0
    return signal


def apply_distance(mono: np.ndarray, trajectory: Trajectory) -> np.ndarray:
    """Distance gain and air absorption for a mono source.

    A static source is filtered in one pass. A moving source gets its gain per sample and its
    air-absorption cutoff every 20 ms.
    """
    x = _mono_samples(mono)
    frames = x.shape[0]
    if frames == 0:
        return x[:, None].astype(np.float32)
    if trajectory.is_static:
        dist = trajectory.origin.dist
        filtered = _air_lowpass(x, np.array([air_absorption_hz(dist)]), frames)
        return (filtered * db_to_gain(distance_gain_db(dist)))[:, None].astype(np.float32)
    _, _, dist = trajectory.at(_sample_times(frames))
    hop = int(round(HOP_S * SR))
    centres = np.minimum(np.arange(0, frames, hop) + hop // 2, frames - 1)
    filtered = _air_lowpass(x, np.asarray(air_absorption_hz(dist[centres])), hop)
    return (filtered * db_to_gain(distance_gain_db(dist)))[:, None].astype(np.float32)


def place(mono: np.ndarray, trajectory: Trajectory, spatializer: Spatializer) -> np.ndarray:
    """Distance, then direction: a positioned mono source as stereo."""
    return spatializer.render(apply_distance(mono, trajectory), trajectory)
