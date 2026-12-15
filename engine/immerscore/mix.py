"""Mix: scenes, loops and talk clips of both variants (PRD 13.1 step 4, 13.5 and 13.6).

The mixer reads the chosen take of every asset (lock first, see `generate.chosen_take`), places it with
the timeline (audio/timeline.py) and renders it with the audio library: normalization, gain, distance,
spatializer, room and occlusion, buses, ducking, master. It writes no file: the encode, eval and export
stages take the arrays it returns.

Usage (the render command):

    from immerscore.mix import Mixer, mix_story
    mixer = Mixer.from_root(story, plan, lock, root)          # spatializer from engines.yaml
    scene = mixer.mix_scene("intro", "rich")                  # SceneMix
    scene.audio, scene.master, scene.captions, scene.duration
    loop = mixer.mix_loop(scene)                              # LoopMix, rich scenes followed by a choice or talk
    clips = mixer.mix_clips("bastien", "rich", scene)         # {ref: ClipMix}, voice only

    result = mix_story(story, plan, lock, root)               # everything, both variants: StoryMix
    result.scenes[("intro", "rich")], result.loops["lock"], result.clips[("rich", "bastien:reply:r_order")]
    result.report()                                           # the "mix" part of render-report.json

`mix_story` keeps every array in memory (about 25 MB per minute of stereo audio, plus the dialogue
stem). A caller that encodes as it goes can use the `Mixer` methods one node at a time instead.

Rich variant, per scene (PRD 13.5):

1. Each asset is normalized by kind (`audio/master.normalize_asset`): lines and SING at -20 LUFS,
   ambiences, music and looped SFX at -20 LUFS, short one-shot SFX at -6 dBFS peak, longer ones at
   -20 LUFS short-term maximum. Spoken takes are first trimmed of leading and trailing silence
   (30 ms kept).
2. Each source gets its `gain_db` (cue or line `vol`, else the default of its type or the cast `vol`).
3. Positioned sources (characters, SFX, SING) are mono: distance gain and air absorption, the
   spatializer of engines.yaml (`simple` or `hrtf`), then their room with a reverb send that grows with
   distance (`audio/spatial.reverb_send_db`), and occlusion. The narrator and `spatial: head` voices
   are centred and dry. Ambiences and music stay stereo.
4. Buses: `dialogue` (lines), `sfx` (SFX and SING), `ambience`, `music`. Ambience is ducked by 4 dB and
   music by 6 dB while the dialogue bus is active. The sfx bus is not ducked. Sum, master
   (`audio/master.master`: -16 LUFS, -1 dBTP), then a 50 ms fade-out ends the segment.

Plain variant: the plain voice reads every line (prefixes are in the planned assets), PAUSE is kept,
no cue, no position, no room, no loop, the same master chain and target.

Loops (PRD 13.5.5, rich only): the continuous sources still playing at the end of the scene, without
speech or one-shot cues, at their final position and level. They are rendered 23 s long (after 2 s of
pre-roll so filters and reverbs are already running), crossfaded to a seamless 20 s, and mastered with
the scene's gain (`fixed_gain_db`). The master sees 2 s of the loop on each side of it and the middle
is kept, so its filters and limiter see the loop as it plays: wrapped around.

Talk clips and reprompts (PRD 13.5.7): only the voice. Rich: the character's voice at its position
(where the preceding scene left it) and room; a `spatial: head` voice stays centred and dry. Plain:
the plain voice with its prefix. Each clip is normalized to the loudness of the dialogue stem of the
preceding scene after mastering (`SceneMix.dialogue_lufs`: dialogue bus loudness plus the loudness
change of the scene's master chain, `chain_change_db`), then true-peak limited at -1.0 dBTP. The
preceding scene of a choice or talk node is its single predecessor scene (`preceding_scene`).
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from time import perf_counter
from typing import Any

import numpy as np

from .audio import ducking, loops, master, rooms, spatial
from .audio.io import SR, as_frames, db_to_gain, fade_out, seconds_to_frames, to_mono, to_stereo, trim_silence
from .audio.timeline import BUSES, DEFAULT_POSITION, Source, Timeline, TimelineError, build_timeline, in_head
from .cache import AssetCache
from .generate import chosen_take
from .lock import Lock
from .plan import VARIANTS, Plan, PlannedAsset
from .score import graph
from .score.model import NARRATOR, Choice, Scene, Story, Talk
from .score.units import Position

SEGMENT_FADE_S = 0.05  # every segment and clip ends with this fade-out
CUT_FADE_S = 0.05  # a one-shot cut to its `dur`
TRIM_KEEP_MS = 30.0  # silence kept around a trimmed spoken take
TRIM_THRESHOLD_DB = -60.0
LOOP_PREROLL_S = 2.0
LOOP_RENDER_S = loops.LOOP_S + loops.CROSSFADE_S  # 23 s
LOOP_WRAP_S = 2.0  # the loop master sees this much of the loop on each side of it
PEAK_CONTEXT_FRAMES = 64

Progress = Callable[[str], None]


class MixError(RuntimeError):
    """The mix cannot run: an asset was not planned or has no take in the cache. The message says why."""


# Results --------------------------------------------------------------------------------------------------------


@dataclass
class EndState:
    """What a scene leaves behind: the beds still playing and where its characters stand."""

    time: float  # the scene's length (tail included)
    continuous: list[Source]  # continuous sources still playing at the end (not stopped, not replaced)
    positions: dict[str, Position]  # cast name -> position at the end, for characters a MOVE moved


@dataclass
class SceneMix:
    """One scene in one variant.

    `audio` is the mastered stereo segment (float32, 48 kHz, (frames, 2)). `stems` holds the buses
    before the master gain (the `dialogue` bus always; others with `Mixer(keep_stems=...)`); the beds
    are stored after ducking. `dialogue_lufs` is the loudness of the dialogue stem after mastering:
    dialogue bus loudness plus `chain_change_db(master)`, the master gain minus what the compressor and
    limiter took away (-inf when the scene has no spoken line). It is the target of the talk clips that
    follow the scene. `dialogue_bus_lufs` is the dialogue bus before the master.
    """

    node: str
    variant: str
    audio: np.ndarray
    master: master.MasterReport
    stems: dict[str, np.ndarray]
    captions: list[dict[str, Any]]
    duration: float
    dialogue_lufs: float
    dialogue_bus_lufs: float
    timeline: Timeline
    end_state: EndState
    seconds: float = 0.0  # compute time

    def report(self) -> dict[str, Any]:
        return {
            "node": self.node,
            "variant": self.variant,
            "duration": round(self.duration, 3),
            "master": self.master.to_dict(),
            "dialogue_lufs": _rounded(self.dialogue_lufs),
            "dialogue_bus_lufs": _rounded(self.dialogue_bus_lufs),
            "sources": len(self.timeline.sources),
            "seconds": round(self.seconds, 3),
        }


@dataclass
class LoopMix:
    """The seamless 20 s loop of a rich scene followed by a choice or a talk node."""

    node: str
    audio: np.ndarray
    master: master.MasterReport
    duration: float
    seam_db: float  # audio/loops.loop_seam_score: about 0 is seamless, 3 dB or more is a warning
    sources: list[str] = field(default_factory=list)  # refs of the continuous sources it holds
    seconds: float = 0.0

    def report(self) -> dict[str, Any]:
        return {
            "node": self.node,
            "duration": round(self.duration, 3),
            "master": self.master.to_dict(),
            "seam_db": round(self.seam_db, 2),
            "sources": self.sources,
            "seconds": round(self.seconds, 3),
        }


@dataclass
class ClipMix:
    """A talk clip or a reprompt: the voice only, stereo, at the loudness of the preceding scene's dialogue."""

    node: str
    ref: str
    variant: str
    audio: np.ndarray
    duration: float
    lufs: float
    target_lufs: float
    true_peak_dbtp: float
    who: str | None
    text: str | None  # as written, without the plain prefix
    key: str = ""

    def report(self) -> dict[str, Any]:
        return {
            "ref": self.ref,
            "variant": self.variant,
            "key": self.key,
            "duration": round(self.duration, 3),
            "lufs": _rounded(self.lufs),
            "target_lufs": _rounded(self.target_lufs),
            "true_peak_dbtp": _rounded(self.true_peak_dbtp),
        }


@dataclass
class StoryMix:
    """Every mixed scene, loop and clip of a story."""

    scenes: dict[tuple[str, str], SceneMix] = field(default_factory=dict)  # (node, variant)
    loops: dict[str, LoopMix] = field(default_factory=dict)  # scene id -> rich loop
    clips: dict[tuple[str, str], ClipMix] = field(default_factory=dict)  # (variant, ref)
    seconds: float = 0.0
    mixer: Mixer | None = field(default=None, repr=False)  # renders one source alone (left and right eval)

    def report(self) -> dict[str, Any]:
        """JSON-ready summary for render-report.json: levels, lengths and compute times."""
        return {
            "scenes": [scene.report() for scene in self.scenes.values()],
            "loops": [loop.report() for loop in self.loops.values()],
            "clips": [clip.report() for clip in self.clips.values()],
            "seconds": round(self.seconds, 3),
        }


def _rounded(value: float) -> float | None:
    return round(value, 3) if math.isfinite(value) else None


# Story structure ------------------------------------------------------------------------------------------------


def preceding_scene(story: Story, node_id: str) -> str | None:
    """The single scene that leads to a choice or talk node (the validator requires exactly one), or None."""
    sources = list(dict.fromkeys(edge.source for edge in graph.edges(story) if edge.target == node_id))
    if len(sources) == 1 and isinstance(story.nodes.get(sources[0]), Scene):
        return sources[0]
    return None


def followed_by_input(story: Story, scene_id: str) -> bool:
    """True when a transition of the scene leads to a choice or a talk node: the scene gets a loop."""
    scene = story.nodes.get(scene_id)
    if not isinstance(scene, Scene):
        return False
    return any(isinstance(story.nodes.get(transition.to), Choice | Talk) for transition in scene.transitions)


def clip_refs(story: Story, node_id: str) -> list[tuple[str, str, str]]:
    """(ref, who, text) of every clip of a choice (its reprompt) or a talk node (replies, fillers, idle)."""
    node = story.nodes.get(node_id)
    if isinstance(node, Choice):
        if node.reprompt is None:
            return []
        return [(f"{node.id}:reprompt", node.reprompt.who or NARRATOR, node.reprompt.text)]
    if isinstance(node, Talk):
        found = [(f"{node.id}:reply:{reply_id}", node.character, clip.text) for reply_id, clip in node.replies.items()]
        for name in ("thinking", "not_understood", "idle"):
            clip = getattr(node, name)
            if clip is not None:
                found.append((f"{node.id}:{name}", node.character, clip.text))
        return found
    return []


def nodes_to_mix(story: Story, nodes: Iterable[str] | None = None) -> list[str]:
    """The nodes to mix for `render --only`, in story order: the nodes asked for, plus the preceding scene
    of each choice or talk node (its clips are normalized to that scene's dialogue). Plan the same nodes.
    """
    if nodes is None:
        return list(story.nodes)
    wanted = set(nodes)
    for node_id in list(wanted):
        if isinstance(story.nodes.get(node_id), Choice | Talk):
            before = preceding_scene(story, node_id)
            if before:
                wanted.add(before)
    return [node_id for node_id in story.nodes if node_id in wanted]


# Takes ----------------------------------------------------------------------------------------------------------


class _Takes:
    """Chosen takes of the planned assets, read once, trimmed (speech) and normalized (PRD 13.5.1)."""

    def __init__(self, plan: Plan, lock: Lock, cache: AssetCache):
        self.plan = plan
        self.lock = lock
        self.cache = cache
        self._raw: dict[str, np.ndarray] = {}
        self._normalized: dict[tuple[str, bool], np.ndarray] = {}

    def asset(self, variant: str, ref: str) -> PlannedAsset:
        asset = self.plan.asset(variant, ref)
        if asset is None:
            raise KeyError(ref)
        return asset

    # AssetLookup for the timeline
    def key(self, variant: str, ref: str) -> str:
        return self.asset(variant, ref).key

    def seconds(self, variant: str, ref: str) -> float:
        return self.raw(self.asset(variant, ref)).shape[0] / SR

    def raw(self, asset: PlannedAsset) -> np.ndarray:
        """The chosen take as the mix plays it: spoken takes trimmed of leading and trailing silence."""
        if asset.key not in self._raw:
            take = chosen_take(asset, self.lock, self.cache)
            if take is None:
                raise MixError(
                    f"{asset.ref}: asset {asset.key} has no take in the cache; generate it first "
                    "(immerscore render, or generate_assets)"
                )
            audio = as_frames(self.cache.read_take(asset.kind, asset.key, take))
            if asset.kind == "line":
                trimmed = trim_silence(audio, TRIM_THRESHOLD_DB, TRIM_KEEP_MS)
                audio = trimmed if trimmed.shape[0] else audio
            self._raw[asset.key] = audio
        return self._raw[asset.key]

    def normalized(self, key: str, is_loop: bool = False) -> np.ndarray:
        cache_key = (key, is_loop)
        if cache_key not in self._normalized:
            asset = self.plan.assets.get(key)
            if asset is None:
                raise MixError(f"asset {key} is not in the plan")
            self._normalized[cache_key] = master.normalize_asset(self.raw(asset), asset.kind, is_loop)
        return self._normalized[cache_key]

    def clear(self) -> None:
        self._raw.clear()
        self._normalized.clear()


# Mixer ----------------------------------------------------------------------------------------------------------


class Mixer:
    """Mixes the scenes, loops and clips of one planned story. Takes are read once and kept in memory."""

    def __init__(
        self,
        story: Story,
        plan: Plan,
        lock: Lock,
        cache: AssetCache,
        spatializer: spatial.Spatializer | None = None,
        keep_stems: Iterable[str] = ("dialogue",),
    ):
        self.story = story
        self.plan = plan
        self.spatializer = spatializer or spatial.SimpleSpatializer()
        self.keep_stems = tuple(keep_stems)
        unknown = [name for name in self.keep_stems if name not in BUSES]
        if unknown:
            raise ValueError(f"unknown stem '{unknown[0]}' (use {', '.join(BUSES)})")
        self.takes = _Takes(plan, lock, cache)

    @classmethod
    def from_root(
        cls,
        story: Story,
        plan: Plan,
        lock: Lock,
        root: Path,
        on_warning: Callable[[str], None] | None = None,
        **options: Any,
    ) -> Mixer:
        """A mixer with the cache of `root` and the spatializer of its engines.yaml (`spatial.mode`)."""
        from .engines.base import load_config

        chosen = spatial.spatializer_from_config(load_config(Path(root)), root, on_warning)
        return cls(story, plan, lock, AssetCache(Path(root)), chosen, **options)

    # Scenes ---------------------------------------------------------------------------------------------------

    def scene(self, node_id: str) -> Scene:
        node = self.story.nodes.get(node_id)
        if not isinstance(node, Scene):
            raise MixError(f"'{node_id}' is not a scene")
        return node

    def timeline(self, node_id: str, variant: str) -> Timeline:
        """Where every source of a scene plays (audio/timeline.py). Raises MixError."""
        try:
            return build_timeline(self.story, self.scene(node_id), variant, self.takes)
        except TimelineError as exc:
            raise MixError(str(exc)) from exc

    def mix_scene(self, node_id: str, variant: str) -> SceneMix:
        """Mix and master one scene in one variant. See the module docstring."""
        started = perf_counter()
        timeline = self.timeline(node_id, variant)
        frames = seconds_to_frames(timeline.end)
        buses = {name: np.zeros((frames, 2), dtype=np.float32) for name in BUSES}
        for source in timeline.sources:
            if source.length > 0:
                _add(buses[source.bus], self.render_source(source), seconds_to_frames(source.start))
        if variant == "rich":
            buses["ambience"] = ducking.duck(buses["ambience"], buses["dialogue"], ducking.AMBIENCE_DUCK_DB)
            buses["music"] = ducking.duck(buses["music"], buses["dialogue"], ducking.MUSIC_DUCK_DB)
        mixed = buses["dialogue"] + buses["sfx"] + buses["ambience"] + buses["music"]
        audio, report = master.master(mixed)
        audio = fade_out(audio, SEGMENT_FADE_S)
        dialogue_bus_lufs = master.integrated_lufs(buses["dialogue"])
        dialogue_lufs = dialogue_bus_lufs + chain_change_db(report)
        positions = {name: timeline.position_at_end(name) for name in timeline.characters}
        end_state = EndState(
            time=timeline.end,
            continuous=timeline.continuous_at_end(),
            positions={name: position for name, position in positions.items() if position is not None},
        )
        captions = [
            {"t": round(item["t"], 3), "d": round(item["d"], 3), "who": item["who"], "text": item["text"]}
            for item in timeline.captions
        ]
        return SceneMix(
            node=node_id,
            variant=variant,
            audio=audio,
            master=report,
            stems={name: buses[name] for name in self.keep_stems},
            captions=captions,
            duration=frames / SR,
            dialogue_lufs=dialogue_lufs,
            dialogue_bus_lufs=dialogue_bus_lufs,
            timeline=timeline,
            end_state=end_state,
            seconds=perf_counter() - started,
        )

    def render_source(self, source: Source) -> np.ndarray:
        """Stereo audio of one placed source, from its start: what it adds to its bus (room tail included).

        Normalized asset, cut or looped to the source's length, fades, gain, then placement: centred
        and dry in the head, stereo for beds, else distance, spatializer, room and occlusion. Evals can
        use it to measure one source alone (for example the left/right check of positioned cues).
        """
        asset = self.takes.normalized(source.key, source.is_loop)
        frames = seconds_to_frames(source.length)
        if source.continuous:
            audio = loops.extend_continuous(asset, frames / SR)
        else:
            audio = np.ascontiguousarray(asset[:frames])
            if frames < asset.shape[0]:
                audio = fade_out(audio, CUT_FADE_S)
        audio = audio * _envelope(source, audio.shape[0])[:, None] * np.float32(db_to_gain(source.gain_db))
        if source.head:
            return spatial.render_head(to_mono(audio))
        if source.trajectory is None:
            return to_stereo(audio)
        placed = spatial.place(to_mono(audio), source.trajectory, self.spatializer)
        send_db = spatial.reverb_send_db(source.trajectory.mean_distance(source.length))
        return rooms.apply_room(placed, source.room, send_db, source.occluded)

    # Loops ----------------------------------------------------------------------------------------------------

    def mix_loop(self, scene: SceneMix) -> LoopMix:
        """The seamless 20 s loop of a rich scene: its continuous sources as they are at the end of the scene."""
        if scene.variant != "rich":
            raise MixError("the plain variant has no loop (PRD 13.5.5)")
        started = perf_counter()
        total = LOOP_PREROLL_S + LOOP_RENDER_S
        frames = seconds_to_frames(total)
        bus = np.zeros((frames, 2), dtype=np.float32)
        refs = []
        for source in scene.end_state.continuous:
            trajectory = source.trajectory
            if trajectory is not None:
                where = trajectory.position_at(scene.end_state.time - source.start)
                trajectory = spatial.Trajectory.static(where)
            steady = dataclasses.replace(
                source, start=0.0, length=total, fade_in=0.0, fade_out_at=None, fade_out=0.0, trajectory=trajectory
            )
            _add(bus, self.render_source(steady), 0)
            refs.append(source.ref)
        render = bus[seconds_to_frames(LOOP_PREROLL_S) :]
        seamless = loops.make_seamless_loop(render, loops.LOOP_S, loops.CROSSFADE_S)
        audio, report = _master_loop(seamless, scene.master.gain_db)
        return LoopMix(
            node=scene.node,
            audio=audio,
            master=report,
            duration=audio.shape[0] / SR,
            seam_db=loops.loop_seam_score(audio),
            sources=refs,
            seconds=perf_counter() - started,
        )

    # Talk clips and reprompts ---------------------------------------------------------------------------------

    def mix_clips(self, node_id: str, variant: str, preceding: SceneMix) -> dict[str, ClipMix]:
        """Every clip of a choice (its reprompt) or a talk node (replies, thinking, not_understood, idle)."""
        return {
            ref: self.mix_clip(node_id, ref, variant, preceding, who, text)
            for ref, who, text in clip_refs(self.story, node_id)
        }

    def mix_clip(
        self,
        node_id: str,
        ref: str,
        variant: str,
        preceding: SceneMix,
        who: str | None = None,
        text: str | None = None,
    ) -> ClipMix:
        """One clip, voice only, at the loudness of `preceding`'s dialogue stem after mastering, -1 dBTP max."""
        if preceding.variant != variant:
            raise MixError(f"{ref}: the preceding scene was mixed for {preceding.variant}, not {variant}")
        try:
            asset = self.takes.asset(variant, ref)
        except KeyError:
            raise MixError(f"{ref}: no planned asset for the {variant} variant") from None
        if who is None or text is None:
            use = next((item for item in asset.uses if item.variant == variant and item.ref == ref), None)
            who = who or (use.who if use else asset.who)
            text = text or (use.text if use else asset.text)
        voice = self.takes.normalized(asset.key)
        member = self.story.cast.get(who or "")
        if variant == "plain" or member is None or in_head(member):
            stereo = spatial.render_head(to_mono(voice))
        else:
            where = (
                preceding.end_state.positions.get(member.name) or member.pos or spatial.named_position(DEFAULT_POSITION)
            )
            trajectory = spatial.Trajectory.static(where)
            placed = spatial.place(to_mono(voice), trajectory, self.spatializer)
            room = member.room or self.story.front.room or "none"
            stereo = rooms.apply_room(placed, room, spatial.reverb_send_db(where.dist), member.occluded)
        target = preceding.dialogue_lufs
        if not math.isfinite(target):
            target = master.ASSET_LUFS + preceding.master.gain_db  # a scene without dialogue: lines would sit here
        audio = master.normalize_lufs(stereo, target)
        audio, _ = master.limit(audio)
        audio = fade_out(audio, SEGMENT_FADE_S)
        return ClipMix(
            node=node_id,
            ref=ref,
            variant=variant,
            audio=audio,
            duration=audio.shape[0] / SR,
            lufs=master.integrated_lufs(audio),
            target_lufs=target,
            true_peak_dbtp=master.true_peak_dbtp(audio),
            who=who,
            text=text,
            key=asset.key,
        )


def chain_change_db(report: master.MasterReport) -> float:
    """How much the master chain changed the loudness of a segment: lufs_after - lufs_before.

    It is the master gain minus what the compressor and the limiter took away (about 1 dB on speech),
    so the dialogue bus loudness plus this value is the loudness of the dialogue as it is heard in the
    mastered segment. A silent segment falls back to the master gain.
    """
    if math.isfinite(report.lufs_before) and math.isfinite(report.lufs_after):
        return report.lufs_after - report.lufs_before
    return report.gain_db


def _master_loop(loop: np.ndarray, gain_db: float) -> tuple[np.ndarray, master.MasterReport]:
    """Master a seamless loop with a fixed gain, as it plays: wrapped around.

    The chain gets the last 2 s of the loop, the loop, then its first 2 s, and the middle part is kept.
    So the high-pass, the compressor and the limiter's look-ahead see the end of the loop before its
    start, exactly as during playback, and the loop point stays seamless.
    """
    length = loop.shape[0]
    wrap = min(seconds_to_frames(LOOP_WRAP_S), length)
    wrapped = np.concatenate([loop[length - wrap :], loop, loop[:wrap]])
    mastered, report = master.master(wrapped, fixed_gain_db=gain_db)
    middle = np.ascontiguousarray(mastered[wrap : wrap + length])
    edge = min(PEAK_CONTEXT_FRAMES, length)
    around = np.concatenate([middle[length - edge :], middle, middle[:edge]])  # the loop point counts
    report = dataclasses.replace(
        report,
        lufs_before=master.integrated_lufs(loop),
        lufs_after=master.integrated_lufs(middle),
        true_peak_dbtp=master.true_peak_dbtp(around),
    )
    return middle, report


def _envelope(source: Source, frames: int) -> np.ndarray:
    """Gain per frame for the fade-in and the fade-out of a source (equal-power curves).

    Sine in and cosine out keep the total power constant when one bed replaces another.
    """
    envelope = np.ones(frames, dtype=np.float64)
    fade_in = seconds_to_frames(source.fade_in)
    if fade_in > 0:
        n = min(fade_in, frames)
        envelope[:n] = np.sin(0.5 * np.pi * (np.arange(n) + 0.5) / fade_in)
    if source.fade_out_at is not None:
        begin = seconds_to_frames(source.fade_out_at - source.start)
        length = max(1, seconds_to_frames(source.fade_out))
        position = (np.arange(frames) - begin + 0.5) / length
        envelope *= np.cos(0.5 * np.pi * np.clip(position, 0.0, 1.0))
    return envelope.astype(np.float32)


def _add(bus: np.ndarray, audio: np.ndarray, start: int) -> None:
    """Add stereo audio into a bus from frame `start`; what falls after the bus end is cut."""
    if start >= bus.shape[0]:
        return
    end = min(bus.shape[0], start + audio.shape[0])
    bus[start:end] += audio[: end - start]


# Whole story ----------------------------------------------------------------------------------------------------


def mix_story(
    story: Story,
    plan: Plan,
    lock: Lock,
    root: Path | None = None,
    *,
    cache: AssetCache | None = None,
    spatializer: spatial.Spatializer | None = None,
    variants: Iterable[str] | None = None,
    nodes: Iterable[str] | None = None,
    keep_stems: Iterable[str] = ("dialogue",),
    progress: Progress | None = None,
) -> StoryMix:
    """Mix every scene of the requested variants, the rich loops and every talk clip and reprompt.

    `root` is the repository root: the cache and the spatializer of engines.yaml come from it, unless
    `cache` or `spatializer` is given. `variants` defaults to the plan's variants. `nodes` (for
    `render --only`) is extended with `nodes_to_mix`. Raises MixError.
    """
    started = perf_counter()
    if cache is None:
        if root is None:
            raise MixError("mix_story needs the repository root or a cache")
        cache = AssetCache(Path(root))
    if spatializer is None and root is not None:
        from .engines.base import load_config

        spatializer = spatial.spatializer_from_config(load_config(Path(root)), root, progress)
    mixer = Mixer(story, plan, lock, cache, spatializer, keep_stems)
    chosen = [variant for variant in VARIANTS if variant in (variants or plan.variants)]
    selected = nodes_to_mix(story, nodes)
    result = StoryMix(mixer=mixer)
    for variant in chosen:
        for node_id in selected:
            if not isinstance(story.nodes[node_id], Scene):
                continue
            scene = mixer.mix_scene(node_id, variant)
            result.scenes[(node_id, variant)] = scene
            _say(progress, f"mix: {node_id} ({variant}) {scene.duration:.1f} s of audio in {scene.seconds:.2f} s")
            if variant == "rich" and followed_by_input(story, node_id):
                loop = mixer.mix_loop(scene)
                result.loops[node_id] = loop
                _say(progress, f"mix: {node_id} loop (rich) in {loop.seconds:.2f} s, seam {loop.seam_db:.1f} dB")
        for node_id in selected:
            if not isinstance(story.nodes[node_id], Choice | Talk):
                continue
            before = preceding_scene(story, node_id)
            if before is None or (before, variant) not in result.scenes:
                raise MixError(f"{node_id}: its clips need the mix of its single preceding scene")
            for ref, clip in mixer.mix_clips(node_id, variant, result.scenes[(before, variant)]).items():
                result.clips[(variant, ref)] = clip
    result.seconds = perf_counter() - started
    _say(
        progress,
        f"mix: {len(result.scenes)} segments, {len(result.loops)} loops, {len(result.clips)} clips "
        f"in {result.seconds:.1f} s",
    )
    return result


def _say(progress: Progress | None, message: str) -> None:
    if progress is not None:
        progress(message)


__all__ = [
    "ClipMix",
    "EndState",
    "LoopMix",
    "MixError",
    "Mixer",
    "SceneMix",
    "StoryMix",
    "clip_refs",
    "followed_by_input",
    "mix_story",
    "nodes_to_mix",
    "preceding_scene",
]
