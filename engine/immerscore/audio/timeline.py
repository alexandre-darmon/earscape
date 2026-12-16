"""Timeline of a scene (PRD 11.7): where and when every source plays, for one variant.

The timeline is the plan of the mix. It reads the partition and the length of each chosen take, and
says for every source: when it starts, how long it plays, its gain, its bus, its trajectory, its
room, occlusion and fades, and the asset key it plays. `immerscore.mix` then renders it to audio.

Usage (the mixer does this; tests can pass their own `lookup`):

    from immerscore.audio.timeline import build_timeline
    timeline = build_timeline(story, scene, "rich", lookup)   # lookup.key(variant, ref), lookup.seconds(variant, ref)
    for source in timeline.sources: ...                       # Source objects, in partition order
    timeline.end                                              # scene length in seconds, tail included
    timeline.captions                                         # [{t, d, who, text}] per spoken line
    timeline.continuous_at_end()                              # beds still playing when the scene ends

Cursor rules (PRD 11.7), in partition order:

- A spoken line starts at the cursor. The cursor then moves to the end of the line plus `line_gap`.
  Lines therefore never overlap.
- `PAUSE` adds its duration to the cursor (both variants).
- A cue starts at cursor + `at`, clamped at 0, and does not move the cursor. With `wait`, the cursor
  moves to max(cursor, end of the cue). The end of a one-shot is the end of its played take; the end of
  a MUSIC (or looped SFX) with `wait` is its start plus `dur`, else plus the length of its take.
- AMBIENCE and MUSIC have one active source each. A new one fades in over its `fade` (default 2 s)
  while the previous one fades out over the same time (equal-power crossfade).
- Continuous sources (AMBIENCE, MUSIC, SFX with `loop`) play until a `STOP` (fade-out over the STOP's
  `fade`, default 2 s, from cursor + `at`), until replaced, or until the end of the scene, tail
  included. The mixer loops a shorter asset seamlessly (audio/loops.py).
- One-shot SFX play their chosen take, cut to `dur` when the take is longer (the mixer adds a 50 ms
  fade at the cut). SING is a positioned one-shot of `dur`, default 8 s. A `STOP` on a one-shot that
  still plays fades it out.
- `MOVE` moves a cue id or a cast member from where it is to `to=` (or `pos=`, `az=`, `el=`, `dist=`)
  over `dur` (default 2 s) from cursor + `at`. With `from=`, the move starts there. A moved character
  keeps the new position for its later lines in the scene (and for the talk clips that follow it).
- SFX with `from=` and `to=` moves during `dur` (else during its take).
- The scene ends at max(cursor, end of the last one-shot cue) + a 1.5 s tail. Continuous sources play
  through the tail. When the scene's only transition is `-> END`, they fade out over the tail.

Plain variant (PRD 13.6): only spoken lines and `PAUSE`, every line centred and dry (like the
narrator), no cue, no position, no room, no volume change.

Levels (PRD 13.5.1, 11.5): `gain_db` is the cue's `vol`, else the default of its type (AMBIENCE -20 dB,
MUSIC -26 dB, SFX -12 dB, SING -14 dB). For a spoken line it is the line's `vol`, else the cast
member's `vol`, else 0 dB. Rooms: line or cue `room` > cast `room` > the story's `defaults.room`.
Narrator and any cast member with `spatial: head` are in the listener's head: no trajectory, no room.

Times are seconds from the start of the scene, except trajectories, whose times count from the start
of their source (what `audio/spatial.py` expects).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from ..score.model import END, NARRATOR, CastMember, Cue, Scene, SpokenLine, Story
from ..score.units import Position
from .spatial import Move, Trajectory, make_position, named_position

TAIL_S = 1.5
MIN_FADE_S = 0.05  # a stop or a crossfade never cuts faster than this, so it never clicks
DEFAULT_BED_FADE_S = 2.0  # AMBIENCE and MUSIC fade in (PRD 11.5)
DEFAULT_STOP_FADE_S = 2.0
DEFAULT_MOVE_S = 2.0
SING_SECONDS = 8.0
DEFAULT_POSITION = "front-mid"
DEFAULT_GAIN_DB = {"AMBIENCE": -20.0, "MUSIC": -26.0, "SFX": -12.0, "SING": -14.0}
BUSES = ("dialogue", "sfx", "ambience", "music")
BUS_OF_KIND = {"line": "dialogue", "sfx": "sfx", "sing": "sfx", "ambience": "ambience", "music": "music"}
KIND_OF_CUE = {"AMBIENCE": "ambience", "MUSIC": "music", "SFX": "sfx", "SING": "sing"}
POSITION_PARAMS = ("pos", "az", "el", "dist")


class TimelineError(RuntimeError):
    """The scene cannot be placed (an asset is missing, a cast name is unknown)."""


class AssetLookup(Protocol):
    """What the timeline needs to know about the chosen takes. The mixer implements it.

    `ref` uses the asset refs of plan.py: `<node>:<n>` for spoken lines, `<node>:cue:<n>` for cues.
    `seconds` is the length of the chosen take as the mix plays it (spoken takes already trimmed).
    """

    def key(self, variant: str, ref: str) -> str: ...

    def seconds(self, variant: str, ref: str) -> float: ...


@dataclass
class Source:
    """One sound placed in a scene.

    `length` is how long the source plays from `start`, fades included: for a one-shot, its take (cut
    to `dur`, shortened by a STOP); for a continuous source, until its fade-out ends or the scene ends.
    `fade_out_at` (scene time) and `fade_out` describe a fade-out from a STOP, a replacement or the
    END fade; the mixer adds no other fade except at a `dur` cut. `trajectory` is None for sources
    that are not positioned: the narrator and `spatial: head` voices (`head` is True), beds (AMBIENCE
    and MUSIC, stereo) and every line of the plain variant.
    """

    ref: str
    key: str
    kind: str  # line, ambience, music, sfx, sing
    bus: str  # dialogue, sfx, ambience, music
    start: float
    length: float
    gain_db: float = 0.0
    fade_in: float = 0.0
    fade_out_at: float | None = None
    fade_out: float = 0.0
    continuous: bool = False
    head: bool = False
    trajectory: Trajectory | None = None
    room: str = "none"
    occluded: bool = False
    cue_type: str | None = None  # AMBIENCE, MUSIC, SFX or SING; None for a spoken line
    cue_id: str | None = None
    who: str | None = None  # speaker or singer
    text: str | None = None  # spoken line as written (no plain prefix); cue description
    line: int = 0  # line in story.score.md
    take_seconds: float = 0.0  # length of the chosen take (before any cut)
    stopped: bool = False  # ended by a STOP or a replacement: not playing when the scene ends
    follows: str | None = None  # cast name whose scene trajectory this line follows (MOVE updates it)

    @property
    def end(self) -> float:
        return self.start + self.length

    @property
    def positioned(self) -> bool:
        return self.trajectory is not None

    @property
    def is_loop(self) -> bool:
        """A looped SFX: normalized like an ambience (decisions, 2026-12-15)."""
        return self.continuous and self.kind == "sfx"

    def to_dict(self) -> dict[str, Any]:
        """A JSON-ready summary for reports and the review page."""
        data: dict[str, Any] = {
            "ref": self.ref,
            "key": self.key,
            "kind": self.kind,
            "bus": self.bus,
            "start": round(self.start, 3),
            "end": round(self.end, 3),
            "gain_db": round(self.gain_db, 2),
            "fade_in": round(self.fade_in, 3),
            "fade_out_at": round(self.fade_out_at, 3) if self.fade_out_at is not None else None,
            "fade_out": round(self.fade_out, 3),
            "continuous": self.continuous,
            "head": self.head,
            "room": self.room,
            "occluded": self.occluded,
            "cue_type": self.cue_type,
            "cue_id": self.cue_id,
            "who": self.who,
            "line": self.line,
        }
        if self.trajectory is not None:
            first = self.trajectory.position_at(0.0)
            last = self.trajectory.position_at(self.length)
            data["position"] = {"az": round(first.az, 1), "el": round(first.el, 1), "dist": round(first.dist, 2)}
            data["position_end"] = {"az": round(last.az, 1), "el": round(last.el, 1), "dist": round(last.dist, 2)}
        return data


@dataclass
class Timeline:
    """Every source of one scene and variant, with the scene's length and captions."""

    node: str
    variant: str
    sources: list[Source] = field(default_factory=list)
    pauses: list[tuple[float, float]] = field(default_factory=list)  # (start, end) of each PAUSE
    captions: list[dict[str, Any]] = field(default_factory=list)  # {t, d, who, text} per spoken line
    cursor: float = 0.0  # cursor after the last item
    content_end: float = 0.0  # max(cursor, end of the last one-shot cue)
    end: float = 0.0  # content_end + tail: the length of the scene's audio
    end_fade: bool = False  # the only transition is END: continuous sources fade out over the tail
    characters: dict[str, Trajectory] = field(default_factory=dict)  # cast name -> trajectory in scene time

    def lines(self) -> list[Source]:
        return [source for source in self.sources if source.kind == "line"]

    def cues(self) -> list[Source]:
        return [source for source in self.sources if source.kind != "line"]

    def by_ref(self, ref: str) -> Source | None:
        for source in self.sources:
            if source.ref == ref:
                return source
        return None

    def continuous_at_end(self) -> list[Source]:
        """Continuous sources that still play when the scene ends: what the scene's loop is made of.

        A source that starts after the end (an `at` past the tail) is never heard, so it is left out.
        """
        return [
            source for source in self.sources if source.continuous and not source.stopped and source.start < self.end
        ]

    def position_at_end(self, name: str) -> Position | None:
        """Where a cast member stands at the end of the scene, if a MOVE moved it; else None."""
        trajectory = self.characters.get(name)
        return trajectory.position_at(self.end) if trajectory is not None and trajectory.moves else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "node": self.node,
            "variant": self.variant,
            "end": round(self.end, 3),
            "content_end": round(self.content_end, 3),
            "end_fade": self.end_fade,
            "pauses": [[round(a, 3), round(b, 3)] for a, b in self.pauses],
            "sources": [source.to_dict() for source in self.sources],
        }


def in_head(member: CastMember) -> bool:
    """The narrator and cast members with `spatial: head` are heard in the head: centred, dry (PRD 12, D7)."""
    return member.spatial == "head" or member.name == NARRATOR


def shift(trajectory: Trajectory, offset: float) -> Trajectory:
    """The same path seen from a source that starts `offset` seconds later (times count from that start).

    When every move has ended by then, the result is a static position, so the spatializer can take
    its faster path.
    """
    if all(move.start + move.duration <= offset for move in trajectory.moves):
        return Trajectory.static(trajectory.position_at(offset))
    moves = tuple(Move(move.to, move.start - offset, move.duration) for move in trajectory.moves)
    return Trajectory(trajectory.origin, moves)


def build_timeline(story: Story, scene: Scene, variant: str, lookup: AssetLookup) -> Timeline:
    """Place every source of `scene` for `variant` ("plain" or "rich"). See the module docstring."""
    if variant not in ("plain", "rich"):
        raise TimelineError(f"unknown variant '{variant}' (use plain or rich)")
    builder = _Builder(story, scene, variant, lookup)
    for item in scene.items:
        if isinstance(item, SpokenLine):
            builder.spoken(item)
        elif isinstance(item, Cue):
            builder.cue(item)
    return builder.finish()


class _Builder:
    def __init__(self, story: Story, scene: Scene, variant: str, lookup: AssetLookup):
        self.story = story
        self.scene = scene
        self.variant = variant
        self.lookup = lookup
        self.rich = variant == "rich"
        self.timeline = Timeline(scene.id, variant)
        self.cursor = 0.0
        self.active: dict[str, Source | None] = {"AMBIENCE": None, "MUSIC": None}
        self.by_id: dict[str, Source] = {}

    # Assets and cast -------------------------------------------------------------------------------------------

    def take(self, ref: str) -> tuple[str, float]:
        try:
            return self.lookup.key(self.variant, ref), float(self.lookup.seconds(self.variant, ref))
        except KeyError as exc:
            raise TimelineError(f"{ref}: no planned asset for the {self.variant} variant") from exc

    def member(self, name: str, line: int) -> CastMember:
        member = self.story.cast.get(name)
        if member is None:
            raise TimelineError(f"story.score.md:{line}: '{name}' is not in cast.yaml")
        return member

    def character(self, name: str) -> Trajectory:
        """A cast member's trajectory in scene time: its cast position, then the MOVEs of this scene."""
        if name not in self.timeline.characters:
            member = self.story.cast.get(name)
            origin = member.pos if member is not None and member.pos is not None else named_position(DEFAULT_POSITION)
            self.timeline.characters[name] = Trajectory.static(origin)
        return self.timeline.characters[name]

    def room(self, params: dict[str, Any], member: CastMember | None) -> str:
        if params.get("room"):
            return params["room"]
        if member is not None and member.room:
            return member.room
        return self.story.front.room or "none"

    @staticmethod
    def occluded(params: dict[str, Any], member: CastMember | None) -> bool:
        if "occluded" in params:
            return bool(params["occluded"])
        return bool(member.occluded) if member is not None else False

    # Spoken lines ----------------------------------------------------------------------------------------------

    def spoken(self, line: SpokenLine) -> None:
        ref = f"{self.scene.id}:{line.index}"
        key, seconds = self.take(ref)
        start = self.cursor
        source = Source(
            ref=ref,
            key=key,
            kind="line",
            bus="dialogue",
            start=start,
            length=seconds,
            who=line.who,
            text=line.text,
            line=line.line,
            take_seconds=seconds,
        )
        if self.rich:
            member = self.member(line.who, line.line)
            source.gain_db = float(line.params["vol"]) if "vol" in line.params else float(member.vol or 0.0)
            if in_head(member):
                source.head = True
            else:
                self.place_line(source, line, member)
        else:
            source.head = True  # plain: one voice, centred and dry, no volume change
        self.timeline.sources.append(source)
        self.timeline.captions.append({"t": start, "d": seconds, "who": line.who, "text": line.text})
        self.cursor = start + seconds + self.story.front.line_gap

    def place_line(self, source: Source, line: SpokenLine, member: CastMember) -> None:
        params = line.params
        if any(name in params for name in POSITION_PARAMS):
            base = params.get("pos") or self.character(line.who).position_at(source.start)
            source.trajectory = Trajectory.static(
                make_position(base, params.get("az"), params.get("el"), params.get("dist"))
            )
        else:
            source.trajectory = shift(self.character(line.who), source.start)
            source.follows = line.who
        source.room = self.room(params, member)
        source.occluded = self.occluded(params, member)

    # Cues ------------------------------------------------------------------------------------------------------

    def cue(self, cue: Cue) -> None:
        if cue.type == "PAUSE":
            seconds = float(cue.params.get("dur") or 0.0)
            self.timeline.pauses.append((self.cursor, self.cursor + seconds))
            self.cursor += seconds
            return
        if not self.rich:
            return  # plain: no cues
        at = max(0.0, self.cursor + float(cue.params.get("at") or 0.0))
        if cue.type in ("AMBIENCE", "MUSIC"):
            self.bed(cue, at)
        elif cue.type == "SFX":
            self.sfx(cue, at)
        elif cue.type == "SING":
            self.sing(cue, at)
        elif cue.type == "MOVE":
            self.move(cue, at)
        elif cue.type == "STOP":
            self.stop(cue, at)

    def new_cue_source(self, cue: Cue, start: float) -> Source:
        ref = f"{self.scene.id}:cue:{cue.index}"
        key, seconds = self.take(ref)
        kind = KIND_OF_CUE[cue.type]
        params = cue.params
        return Source(
            ref=ref,
            key=key,
            kind=kind,
            bus=BUS_OF_KIND[kind],
            start=start,
            length=seconds,
            gain_db=float(params["vol"]) if "vol" in params else DEFAULT_GAIN_DB[cue.type],
            fade_in=float(params.get("fade") or 0.0),
            cue_type=cue.type,
            cue_id=cue.id,
            who=cue.who,
            text=cue.description,
            line=cue.line,
            take_seconds=seconds,
        )

    def add_cue(self, source: Source) -> None:
        self.timeline.sources.append(source)
        if source.cue_id:
            self.by_id[source.cue_id] = source

    def wait_until(self, end: float) -> None:
        self.cursor = max(self.cursor, end)

    def bed(self, cue: Cue, start: float) -> None:
        source = self.new_cue_source(cue, start)
        source.continuous = True
        source.fade_in = float(cue.params["fade"]) if "fade" in cue.params else DEFAULT_BED_FADE_S
        previous = self.active[cue.type]
        if previous is not None and not previous.stopped:
            self.fade_out(previous, start, max(source.fade_in, MIN_FADE_S))
        self.active[cue.type] = source
        self.add_cue(source)
        if cue.params.get("wait"):
            self.wait_until(start + float(cue.params.get("dur") or source.take_seconds))

    def sfx(self, cue: Cue, start: float) -> None:
        source = self.new_cue_source(cue, start)
        params = cue.params
        dur = params.get("dur")
        if params.get("loop"):
            source.continuous = True
            span = float(dur) if dur else source.take_seconds
        else:
            source.length = min(source.take_seconds, float(dur)) if dur else source.take_seconds
            span = source.length
        base = make_position(params.get("pos"), params.get("az"), params.get("el"), params.get("dist"))
        if "from" in params or "to" in params:
            begin = params.get("from") or base
            finish = params.get("to") or base
            source.trajectory = Trajectory.moving(begin, finish, span)
        else:
            source.trajectory = Trajectory.static(base)
        source.room = self.room(params, None)
        source.occluded = self.occluded(params, None)
        self.add_cue(source)
        if params.get("wait"):
            self.wait_until(start + span)

    def sing(self, cue: Cue, start: float) -> None:
        source = self.new_cue_source(cue, start)
        params = cue.params
        member = self.member(cue.who or "", cue.line)
        source.length = min(source.take_seconds, float(params.get("dur") or SING_SECONDS))
        if in_head(member):
            source.head = True
        else:
            base = params.get("pos") or self.character(member.name).position_at(start)
            position = make_position(base, params.get("az"), params.get("el"), params.get("dist"))
            source.trajectory = Trajectory.static(position)
            source.room = self.room(params, member)
            source.occluded = self.occluded(params, member)
        self.add_cue(source)
        if params.get("wait"):
            self.wait_until(source.end)

    def move(self, cue: Cue, start: float) -> None:
        target = cue.target or ""
        params = cue.params
        duration = float(params["dur"]) if params.get("dur") else DEFAULT_MOVE_S
        if target in self.story.cast:
            if in_head(self.story.cast[target]):
                return  # a voice in the listener's head has no position to move
            trajectory = self.character(target)
            self.timeline.characters[target] = self.moved(trajectory, start, duration, params)
            # Lines of this character that still play during or after the move follow it.
            for source in self.timeline.sources:
                if source.follows == target and source.end > start:
                    source.trajectory = shift(self.timeline.characters[target], source.start)
            return
        source = self.by_id.get(target)
        if source is None or source.trajectory is None:
            return  # unknown id or a source without position: the validator reports the first
        relative = start - source.start
        source.trajectory = self.moved(source.trajectory, relative, duration, params)

    @staticmethod
    def moved(trajectory: Trajectory, start: float, duration: float, params: dict[str, Any]) -> Trajectory:
        """`trajectory` with one more move from `start` (from `from=` when given) to the MOVE's destination."""
        if params.get("from") is not None:
            trajectory = trajectory.then(params["from"], start, 0.0)
        here = trajectory.position_at(start)
        base = params.get("to") or params.get("pos") or here
        destination = make_position(base, params.get("az"), params.get("el"), params.get("dist"))
        return trajectory.then(destination, start, duration)

    def stop(self, cue: Cue, at: float) -> None:
        target = cue.target or ""
        fade = max(float(cue.params["fade"]) if "fade" in cue.params else DEFAULT_STOP_FADE_S, MIN_FADE_S)
        source = self.active.get(target) if target in self.active else self.by_id.get(target)
        if source is None or source.stopped:
            return
        if not source.continuous and at >= source.end:
            return  # the one-shot already ended
        self.fade_out(source, at, fade)

    @staticmethod
    def fade_out(source: Source, at: float, fade: float) -> None:
        """Fade a source out from scene time `at` over `fade` seconds. It counts as stopped."""
        source.fade_out_at = max(at, source.start)
        source.fade_out = fade
        source.stopped = True
        if not source.continuous:
            source.length = min(source.length, source.fade_out_at + fade - source.start)

    # End of the scene ------------------------------------------------------------------------------------------

    def finish(self) -> Timeline:
        timeline = self.timeline
        one_shots = [source.end for source in timeline.sources if not source.continuous and source.kind != "line"]
        timeline.cursor = self.cursor
        timeline.content_end = max([self.cursor, *one_shots])
        timeline.end = timeline.content_end + TAIL_S
        transitions = self.scene.transitions
        timeline.end_fade = len(transitions) == 1 and transitions[0].to == END
        for source in timeline.sources:
            if not source.continuous:
                continue
            if source.fade_out_at is not None and source.fade_out_at >= timeline.end:
                # A STOP or a replacement timed after the scene's audio ends does not happen in this scene:
                # the source plays to the end, so it belongs to the loop and gets the END fade.
                source.fade_out_at, source.fade_out, source.stopped = None, 0.0, False
            if source.fade_out_at is None and timeline.end_fade:
                source.fade_out_at = max(timeline.content_end, source.start)
                source.fade_out = TAIL_S
            stop = timeline.end
            if source.fade_out_at is not None:
                stop = min(stop, source.fade_out_at + source.fade_out)
            source.length = max(0.0, stop - source.start)
        for previous, current in zip(timeline.lines(), timeline.lines()[1:], strict=False):
            if current.start < previous.end - 1e-9:
                raise TimelineError(f"{current.ref}: spoken lines overlap (internal error)")
        return timeline
