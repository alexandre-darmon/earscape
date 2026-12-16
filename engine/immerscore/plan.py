"""Plan: every asset a render needs, with its key (PRD 13.1 step 2, 13.3 and 13.6).

Use it like this (the render command, the timeline and the manifest build on it):

    from immerscore.plan import plan_story
    plan = plan_story(story, root, registry, variants=("plain", "rich"))
    asset = plan.asset("plain", "intro:1")       # the asset heard at a place of a variant
    for asset in plan.assets.values(): ...       # every asset, in story order, keyed by asset key

Places (`ref`) use the brief format: spoken line `<node>:<n>` (n = 1-based index of the spoken line in
its scene), cue `<node>:cue:<n>`, talk clips `<node>:reply:<reply_id>`, `<node>:thinking`,
`<node>:not_understood`, `<node>:idle`, choice reprompt `<node>:reprompt`. Loops are mixed from cue
assets and are not planned here.

What is planned:

- Spoken lines of scenes, for each requested variant. Rich: the speaker's cast voice, engine and
  style (cast style and line direction joined with "; "). Plain: the plain voice
  (`variants.plain.voice`, default NARRATOR) reads every line; character lines start with the
  speaker's `plain_prefix` (default "{display} : "), never the plain voice's own lines nor narration.
  The plain reading keeps the line direction in its style. A narration line is therefore the same
  request in both variants: one asset, used by both.
- Talk clips (every reply, `thinking`, `not_understood`, `idle`) and choice reprompts, for both
  variants, with the same rules (the talk's character speaks the clips; the reprompt's `who`).
- Cues of the rich variant: AMBIENCE, MUSIC, SFX and SING (not PAUSE, MOVE or STOP, which the
  timeline applies). Continuous sources (AMBIENCE, MUSIC, SFX with `loop`) are requested at `dur`
  (at most 60 s) or else 30 s, so a cue restated identically in another scene has the same key.
  A one-shot SFX lasts `dur`, or else its natural length, cut at 10 s. SING lasts `dur`, or 8 s.

Engine of an asset: forced engine (`--engine fake`) > cue `engine=` > the cast member's engine (spoken
lines) > the first available engine of `engines.yaml` for the kind. A cue with `file=` uses the file
engine. `fallbacks` lists the engines to try, in order, when a generation fails: the engines after it
in the kind's list. The forced engine has no fallback. The `file` engine is never chosen from the list
for a cue without `file=` (in `sing: [soulx, file, fake]` it stands for recorded files).

Asset key (13.3): the first 16 hex characters of the SHA-256 of the canonical JSON (sorted keys,
compact) of: kind, engine id and version, model id, text or prompt, English prompt, voice id or
reference file hash (also the file hash of `file=`), style, duration and seed. The voice of a SING cue
is the singer's cast name (or the hash of its reference recording). A looped SFX also has `"loop":
true`, so it never shares an asset with a one-shot of the same length. Position, room, volume and
timing are applied at mix time and are not in the key.

English prompts (13.4.3): `prompt_en` is part of the key, so it is settled here, at plan time, and only
for cues whose planned engine needs one (`needs_prompt_en`, true for sound, music and singing models;
false for fake, file and library). In order: the cue's `en=`; else the `prompt_en` the lock already
holds for the same description and translation model (`translated_from`, `translated_by`), so keys
stay stable from one render to the next; else the `translate` engine of engines.yaml (Ollama) translates
the description, and generate.py stores the result in the lock entry. When translation is not set up or
Ollama does not answer, the plan warns and the cue keeps no English prompt: that engine then refuses
it and the render falls back to the next engine of the list (reported). The translation model is
unloaded at the end of the plan, so only one model is in memory during generation.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .engines.base import Engine, EngineError, EngineRegistry, Request
from .score.model import NARRATOR, CastMember, Choice, Clip, Cue, Scene, SpokenLine, Story, Talk

VARIANTS = ("plain", "rich")
ASSET_KINDS = ("line", "ambience", "music", "sfx", "sing")
ENGINE_KIND = {"line": "tts", "ambience": "sfx", "music": "music", "sfx": "sfx", "sing": "sing"}
CUE_KIND = {"AMBIENCE": "ambience", "MUSIC": "music", "SFX": "sfx", "SING": "sing"}
DEFAULT_PLAIN_PREFIX = "{display} : "
CONTINUOUS_SECONDS = 30.0  # default length of a continuous source (decisions, 2026-12-15)
MAX_CONTINUOUS_SECONDS = 60.0
MAX_ONE_SHOT_SECONDS = 10.0
SING_SECONDS = 8.0
KEY_LENGTH = 16
KEY_PATTERN = re.compile(r"^[0-9a-f]{16}$")
SOUND_KINDS = ("sfx", "music", "sing")  # engine kinds whose models take English prompts by default
MIN_FREE_RAM = 0.20  # owner rule (PRD 17.3), also checked around the translation model

# Translations made in this process: (translation model, description) -> English prompt. A render plans
# more than once (--only, --prune, the manifest), and the lock is written only after generation.
_TRANSLATED: dict[tuple[str, str], str] = {}


class PlanError(RuntimeError):
    """The story cannot be planned. The message has one line per problem."""


@dataclass(frozen=True)
class Use:
    """One place where an asset is heard."""

    variant: str  # "plain" or "rich"
    node: str
    ref: str  # see the module docstring
    line: int  # line in story.score.md
    who: str | None = None  # speaker or singer as written in the partition
    text: str | None = None  # line text as written, without the plain prefix (captions)


@dataclass
class PlannedAsset:
    """One asset to generate (or to find in the cache)."""

    key: str
    kind: str  # line, ambience, music, sfx, sing
    engine: str  # planned engine id
    engine_version: str
    model: str | None
    license: str  # license of the planned engine, or of the file for `file=` (assets/LICENSES.md)
    source: str  # "generated", "file" or "library"
    request: Request
    key_fields: dict[str, Any]  # exactly what the key hashes
    ref: str  # first place, written in the lock
    uses: list[Use] = field(default_factory=list)
    fallbacks: list[str] = field(default_factory=list)
    seed: int | None = None  # the cue's seed=, used for take 1 (take n uses seed + n - 1)
    max_seconds: float | None = None  # one-shot SFX without dur: longer audio is cut here
    who: str | None = None  # cast name whose voice speaks or sings it
    line: int = 0  # line in story.score.md of the first place
    translation: dict[str, str] | None = None  # {"from": description, "by": "ollama:<model>"} when translated

    @property
    def engine_kind(self) -> str:
        return ENGINE_KIND[self.kind]

    @property
    def variants(self) -> list[str]:
        return [variant for variant in VARIANTS if any(use.variant == variant for use in self.uses)]

    @property
    def refs(self) -> list[str]:
        return list(dict.fromkeys(use.ref for use in self.uses))

    @property
    def text(self) -> str | None:
        """What is said (spoken lines), prefix included: the script of the CER eval."""
        return self.request.text


@dataclass
class Plan:
    story_id: str
    lang: str
    proper_nouns: list[str]
    variants: tuple[str, ...]
    forced: str | None = None
    assets: dict[str, PlannedAsset] = field(default_factory=dict)  # key -> asset, story order
    places: dict[tuple[str, str], str] = field(default_factory=dict)  # (variant, ref) -> key
    warnings: list[str] = field(default_factory=list)

    def asset(self, variant: str, ref: str) -> PlannedAsset | None:
        """The asset heard at `ref` in `variant`, or None."""
        key = self.places.get((variant, ref))
        return self.assets.get(key) if key else None

    def keys(self) -> set[str]:
        return set(self.assets)

    def lines(self) -> list[PlannedAsset]:
        return [asset for asset in self.assets.values() if asset.kind == "line"]


def asset_key(fields: dict[str, Any]) -> str:
    """First 16 hex characters of the SHA-256 of the canonical JSON of the key fields."""
    canonical = json.dumps(fields, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:KEY_LENGTH]


def key_fields(
    kind: str,
    engine: Engine,
    *,
    text: str | None = None,
    prompt: str | None = None,
    prompt_en: str | None = None,
    voice: str | None = None,
    reference: str | None = None,
    style: str | None = None,
    duration: float | None = None,
    seed: int | None = None,
    lang: str | None = None,
) -> dict[str, Any]:
    """Everything that changes the generated audio (13.3). `reference` is a file hash, never a path.

    The story language is added only for engines that send it to their model (`uses_lang`), so the keys
    of the other engines, and the lock entries that hold them, stay the same.
    """
    fields = {
        "kind": kind,
        "engine": engine.id,
        "engine_version": str(engine.version),
        "model": getattr(engine, "model", None),
        "text": text,
        "prompt": prompt,
        "prompt_en": prompt_en,
        "voice": voice,
        "reference": reference,
        "style": style,
        "duration": round(float(duration), 3) if duration is not None else None,
        "seed": seed,
    }
    if lang and getattr(engine, "uses_lang", False):
        fields["lang"] = lang
    return fields


def file_hash(path: Path) -> str:
    """SHA-256 of a file's content."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def join_style(*parts: str | None) -> str | None:
    """Cast style and line direction, joined with "; "."""
    kept = [part.strip() for part in parts if part and part.strip()]
    return "; ".join(kept) or None


def plain_prefix(member: CastMember) -> str:
    """The words said before a character's line in the plain variant, for example "Bastien : "."""
    template = member.plain_prefix if member.plain_prefix is not None else DEFAULT_PLAIN_PREFIX
    prefix = template.replace("{display}", member.display or member.name).replace("{name}", member.name)
    # cast.yaml values are read without their trailing spaces: keep one space before the line.
    return prefix + " " if prefix and not prefix[-1].isspace() else prefix


def read_asset_licenses(folder: Path) -> dict[str, str]:
    """File -> license, from the table of `assets/LICENSES.md` (columns File, Source, License)."""
    path = folder / "assets" / "LICENSES.md"
    if not path.is_file():
        return {}
    licenses: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        cells = [cell.strip().strip("`") for cell in line.strip().strip("|").split("|")]
        if len(cells) < 3 or not cells[0] or cells[0].lower() == "file" or set(cells[0]) <= set("-: "):
            continue
        licenses[cells[0]] = cells[2]
    return licenses


def plan_story(
    story: Story,
    root: Path | None,
    registry: EngineRegistry,
    variants: tuple[str, ...] | list[str] = VARIANTS,
    nodes: set[str] | list[str] | None = None,
) -> Plan:
    """Plan every asset of the requested variants (and nodes, for `render --only`). Raises PlanError."""
    unknown = [variant for variant in variants if variant not in VARIANTS]
    if unknown:
        raise PlanError(f"unknown variant '{unknown[0]}' (use plain or rich)")
    planner = _Planner(story, registry, tuple(variant for variant in VARIANTS if variant in variants))
    wanted = set(nodes) if nodes else None
    if wanted:
        missing = sorted(wanted - set(story.nodes))
        if missing:
            raise PlanError(f"unknown node '{missing[0]}'")
    try:
        for node in story.nodes.values():
            if wanted is not None and node.id not in wanted:
                continue
            if isinstance(node, Scene):
                planner.scene(node)
            elif isinstance(node, Choice):
                planner.choice(node)
            elif isinstance(node, Talk):
                planner.talk(node)
    finally:
        planner.translator.finish()
    if planner.problems:
        raise PlanError("\n".join(dict.fromkeys(planner.problems)))
    return planner.plan


class _Planner:
    def __init__(self, story: Story, registry: EngineRegistry, variants: tuple[str, ...]):
        self.story = story
        self.registry = registry
        self.forced = registry.forced
        self.folder = Path(story.folder) if story.folder else None
        self.plan = Plan(
            story_id=story.front.id,
            lang=story.front.lang or "fr",
            proper_nouns=list(story.front.proper_nouns),
            variants=variants,
            forced=registry.forced,
        )
        self.problems: list[str] = []
        self._engines: dict[tuple[str, str], Engine] = {}
        self._selected: dict[str, Engine] = {}
        self._hashes: dict[Path, str] = {}
        self._licenses: dict[str, str] | None = None
        self.translator = _Translator(story, registry, self.folder, self.plan.warnings)

    # Nodes ----------------------------------------------------------------------------------------------------

    def scene(self, scene: Scene) -> None:
        for item in scene.items:
            if isinstance(item, SpokenLine):
                for variant in self.plan.variants:
                    ref = f"{scene.id}:{item.index}"
                    self.spoken(variant, scene.id, ref, item.who, item.text, item.direction, item.line, item.narration)
            elif isinstance(item, Cue) and item.type in CUE_KIND and "rich" in self.plan.variants:
                self.cue(scene.id, item)

    def choice(self, choice: Choice) -> None:
        clip = choice.reprompt
        if clip is None:
            return
        for variant in self.plan.variants:
            self.spoken(
                variant, choice.id, f"{choice.id}:reprompt", clip.who or NARRATOR, clip.text, clip.style, clip.line
            )

    def talk(self, talk: Talk) -> None:
        clips: list[tuple[str, Clip | None]] = [(f"{talk.id}:reply:{rid}", clip) for rid, clip in talk.replies.items()]
        clips += [
            (f"{talk.id}:thinking", talk.thinking),
            (f"{talk.id}:not_understood", talk.not_understood),
            (f"{talk.id}:idle", talk.idle),
        ]
        for ref, clip in clips:
            if clip is None:
                continue
            for variant in self.plan.variants:
                self.spoken(variant, talk.id, ref, talk.character, clip.text, clip.style, clip.line)

    # Spoken lines ---------------------------------------------------------------------------------------------

    def spoken(
        self,
        variant: str,
        node: str,
        ref: str,
        who: str,
        text: str,
        direction: str | None,
        line: int,
        narration: bool = False,
    ) -> None:
        speaker = self.member(who, ref)
        if speaker is None:
            return
        spoken_text = text
        member = speaker
        if variant == "plain":
            reader = self.story.front.plain_voice or NARRATOR
            member = self.member(reader, ref, "variants.plain.voice")
            if member is None:
                return
            if not narration and who not in (reader, NARRATOR):
                spoken_text = plain_prefix(speaker) + text
        engine = self.engine_for_line(member, ref)
        if engine is None:
            return
        reference_path = (
            self.asset_path(member.reference, f"cast {member.name}: reference") if member.reference else None
        )
        if member.reference and reference_path is None:
            return
        style = join_style(member.style, direction)
        request = Request(
            kind="tts",
            text=spoken_text,
            voice=member.voice,
            reference=str(reference_path) if reference_path else None,
            style=style,
            lang=self.plan.lang,
        )
        fields = key_fields(
            "line",
            engine,
            text=spoken_text,
            voice=member.voice,
            reference=self.hash(reference_path) if reference_path else None,
            style=style,
            lang=self.plan.lang,
        )
        use = Use(variant, node, ref, line, who, text)
        self.add("line", engine, request, fields, use, who=member.name)

    def member(self, name: str, ref: str, where: str | None = None) -> CastMember | None:
        member = self.story.cast.get(name)
        if member is None:
            self.problems.append(f"{ref}: '{name}' ({where or 'speaker'}) is not in cast.yaml")
        return member

    def engine_for_line(self, member: CastMember, ref: str) -> Engine | None:
        engine = self.create(self.forced or member.engine, "tts")
        if not self.forced and member.voice == "TODO" and not member.reference and engine.id != "fake":
            self.problems.append(
                f"cast {member.name}: voice is still TODO; choose one with immerscore cast "
                f"(or render with --engine fake for placeholder audio)"
            )
            return None
        return engine

    # Cues -----------------------------------------------------------------------------------------------------

    def cue(self, node: str, cue: Cue) -> None:
        kind = CUE_KIND[cue.type]
        engine_kind = ENGINE_KIND[kind]
        ref = f"{node}:cue:{cue.index}"
        params: dict[str, Any] = {"cue": cue.type}
        dur = cue.params.get("dur")
        max_seconds = None
        continuous = cue.type in ("AMBIENCE", "MUSIC") or (cue.type == "SFX" and bool(cue.params.get("loop")))
        if continuous:
            params["loop"] = True
            duration: float | None = min(float(dur), MAX_CONTINUOUS_SECONDS) if dur else CONTINUOUS_SECONDS
        elif cue.type == "SING":
            duration = float(dur) if dur else SING_SECONDS
        else:
            duration = float(dur) if dur else None
            max_seconds = None if dur else MAX_ONE_SHOT_SECONDS
        prompt = cue.description
        reference_path: Path | None = None
        singer: CastMember | None = None
        if cue.type == "SING" and cue.who:
            prompt = cue.description[len(cue.who) :].strip()
            params["who"] = cue.who
            singer = self.member(cue.who, ref, "SING")
            if singer is None:
                return
            if singer.reference:
                reference_path = self.asset_path(singer.reference, f"cast {singer.name}: reference")
                if reference_path is None:
                    return
        file_path: Path | None = None
        if cue.params.get("file") and not self.forced:
            file_path = self.asset_path(cue.params["file"], f"{ref}: file=")
            if file_path is None:
                return
            params["file"] = str(file_path)
            engine = self.create("file", engine_kind)
        elif cue.params.get("engine") or self.forced:
            engine = self.create(self.forced or cue.params["engine"], engine_kind)
        else:
            engine = self.first_available(engine_kind, ref)
            if engine is None:
                return
        prompt_en = cue.params.get("en")
        translation: dict[str, str] | None = None
        if not prompt_en and prompt and needs_english(engine, engine_kind):
            prompt_en, translation = self.translator.english(prompt, ref)
        seed = cue.params.get("seed")
        request = Request(
            kind=engine_kind,
            prompt=prompt or None,
            prompt_en=prompt_en,
            reference=str(reference_path) if reference_path else None,
            duration=duration,
            lang=self.plan.lang,
            params=params,
        )
        hashed = file_path or reference_path
        fields = key_fields(
            kind,
            engine,
            prompt=prompt or None,
            prompt_en=prompt_en,
            # The singer is the voice of a SING cue: the same tune hummed by two characters is two assets.
            voice=singer.name if singer is not None and not reference_path else None,
            reference=self.hash(hashed) if hashed else None,
            duration=duration,
            seed=seed,
        )
        if cue.type == "SFX" and continuous:
            # A looped SFX asks the engine for a continuous sound, a one-shot of the same length for an event.
            fields["loop"] = True
        use = Use("rich", node, ref, cue.line, cue.who, cue.description)
        license_text = self.file_license(cue.params["file"], ref) if file_path else None
        self.add(
            kind,
            engine,
            request,
            fields,
            use,
            seed=seed,
            max_seconds=max_seconds,
            who=cue.who,
            license_text=license_text,
            translation=translation,
        )

    def first_available(self, engine_kind: str, ref: str) -> Engine | None:
        """The first available engine of the kind's list. `file` is skipped: it only serves cues with file=."""
        if engine_kind not in self._selected:
            reasons: list[str] = []
            try:
                candidates = self.registry.candidates(engine_kind)
            except EngineError as exc:
                self.problems.append(f"{ref}: {exc}")
                return None
            for engine in candidates:
                if engine.id == "file":
                    continue
                ok, reason = engine.available()
                if ok:
                    self._selected[engine_kind] = engine
                    break
                reasons.append(f"{engine.id}: {reason}")
            else:
                listed = "; ".join(reasons) or "none configured"
                self.problems.append(f"{ref}: no available engine for {engine_kind} ({listed})")
                return None
        return self._selected[engine_kind]

    # Shared ---------------------------------------------------------------------------------------------------

    def add(
        self,
        kind: str,
        engine: Engine,
        request: Request,
        fields: dict[str, Any],
        use: Use,
        *,
        seed: int | None = None,
        max_seconds: float | None = None,
        who: str | None = None,
        license_text: str | None = None,
        translation: dict[str, str] | None = None,
    ) -> None:
        key = asset_key(fields)
        asset = self.plan.assets.get(key)
        if asset is None:
            asset = PlannedAsset(
                key=key,
                kind=kind,
                engine=engine.id,
                engine_version=str(engine.version),
                model=getattr(engine, "model", None),
                license=license_text or engine.license,
                source=engine.id if engine.id in ("file", "library") else "generated",
                request=request,
                key_fields=fields,
                ref=use.ref,
                fallbacks=self.fallbacks(engine.id, ENGINE_KIND[kind], file_cue="file" in request.params),
                seed=seed,
                max_seconds=max_seconds,
                who=who,
                line=use.line,
                translation=translation,
            )
            self.plan.assets[key] = asset
        asset.uses.append(use)
        self.plan.places[(use.variant, use.ref)] = key

    def fallbacks(self, engine_id: str, engine_kind: str, file_cue: bool = False) -> list[str]:
        """Engines to try when a generation fails: those after it in the kind's list of engines.yaml.

        A cue with `file=` has none: the owner chose that file, so a file that cannot be read stops the
        render. A cast member on `file` falls back to the kind's engines (PRD 21 Q13).
        """
        if self.forced or file_cue:
            return []
        try:
            order = self.registry.order(engine_kind)
        except EngineError:
            return []
        after = order[order.index(engine_id) + 1 :] if engine_id in order else order
        return [item for item in after if item not in (engine_id, "file")]

    def create(self, engine_id: str, engine_kind: str) -> Engine:
        cache_key = (engine_id, engine_kind)
        if cache_key not in self._engines:
            self._engines[cache_key] = self.registry.create(engine_id, engine_kind)
        return self._engines[cache_key]

    def asset_path(self, name: str, where: str) -> Path | None:
        """The absolute path of a file in the story's assets/ folder, or None with a problem."""
        if self.folder is None:
            self.problems.append(f"{where}: the story folder is unknown, cannot find assets/{name}")
            return None
        path = (self.folder / "assets" / name).resolve()
        if not path.is_file():
            self.problems.append(f"{where}: file not found: assets/{name}")
            return None
        return path

    def hash(self, path: Path) -> str:
        if path not in self._hashes:
            self._hashes[path] = file_hash(path)
        return self._hashes[path]

    def file_license(self, name: str, ref: str) -> str:
        if self._licenses is None:
            self._licenses = read_asset_licenses(self.folder) if self.folder else {}
        license_text = self._licenses.get(name)
        if license_text:
            return license_text
        self.plan.warnings.append(f"{ref}: assets/{name} has no line in assets/LICENSES.md (license unknown)")
        return "unknown"


# English prompts ---------------------------------------------------------------------------------------------


def needs_english(engine: Engine, engine_kind: str) -> bool:
    """True when an available engine wants an English prompt (sound, music and singing models by default)."""
    if not getattr(engine, "needs_prompt_en", engine_kind in SOUND_KINDS):
        return False
    return bool(engine.available()[0])


def free_ram_share() -> float:
    """Share of the system RAM that is free (tests replace it)."""
    import psutil

    memory = psutil.virtual_memory()
    return memory.available / memory.total if memory.total else 1.0


class _Translator:
    """English prompts for cue descriptions: the lock first, then the `translate` engine (see the docstring)."""

    def __init__(self, story: Story, registry: EngineRegistry, folder: Path | None, warnings: list[str]):
        self.story = story
        self.registry = registry
        self.folder = folder
        self.warnings = warnings
        self.engine: Any = None
        self.model_id: str | None = None
        self.unavailable: str | None = None
        self.used = False
        self.checked: bool | None = None  # result of available(), asked once
        self.cached: dict[str, str] | None = None
        self.missing: list[str] = []

    def english(self, text: str, ref: str) -> tuple[str | None, dict[str, str] | None]:
        """(English prompt, {"from", "by"}) for a description, or (None, None) when there is no translation.

        The lock and this process's translations are read before the engine is asked whether it runs, so
        a stopped Ollama never changes the key of a cue already translated.
        """
        if not self.setup():
            self.missing.append(ref)
            return None, None
        assert self.model_id is not None
        translation = {"from": text, "by": self.model_id}
        known = self.from_lock().get(text) or _TRANSLATED.get((self.model_id, text))
        if known:
            return known, translation
        if not self.ready():
            self.missing.append(ref)
            return None, None
        try:
            if not self.used:
                self.ram_guard("before using")
            # Marked before the request: Ollama may load the model even when the request then fails (a
            # timeout), and `finish()` must unload it before a sound model loads (one model at a time).
            self.used = True
            english = self.engine.translate(text, self.story.front.lang or "fr")
            self.ram_guard("after loading")
        except EngineError as exc:
            self.warnings.append(f"{ref}: translation failed ({exc}); add en= to the cue")
            return None, None
        _TRANSLATED[(self.model_id, text)] = english
        return english, translation

    def setup(self) -> bool:
        """Create the translate engine of engines.yaml once (no request is made). False when none is set."""
        if self.engine is not None:
            return True
        if self.unavailable is not None:
            return False
        try:
            order = self.registry.order("translate")
        except EngineError as exc:
            self.unavailable = str(exc)
            return False
        if not order:
            self.unavailable = "no translate engine in engines.yaml"
            return False
        self.engine = self.registry.create(order[0], "translate")
        self.model_id = f"{self.engine.id}:{getattr(self.engine, 'model', None)}"
        return True

    def ready(self) -> bool:
        """Whether the engine can translate now (asked once). False records the reason for the warning."""
        if self.checked is None:
            ok, reason = self.engine.available()
            if ok and not callable(getattr(self.engine, "translate", None)):
                ok, reason = False, f"engine '{self.engine.id}' cannot translate"
            self.checked = ok
            if not ok:
                self.unavailable = reason
        return self.checked

    def from_lock(self) -> dict[str, str]:
        """Description -> English prompt, from the lock entries made with the same translation model."""
        if self.cached is None:
            from .lock import Lock, LockError, lock_path

            self.cached = {}
            root = self.registry.root
            if root is not None and self.folder is not None and self.story.front.id:
                try:
                    lock = Lock.load(lock_path(root, self.folder, self.story.front.id, self.registry.forced))
                except LockError:
                    lock = None
                for entry in lock.assets.values() if lock is not None else []:
                    english, source = entry.get("prompt_en"), entry.get("translated_from")
                    if entry.get("translated_by") == self.model_id and english and isinstance(source, str):
                        self.cached.setdefault(source, str(english))
        return self.cached

    def ram_guard(self, stage: str) -> None:
        """Owner rule around the translation model: at least 20% of RAM free, else unload and stop."""
        share = free_ram_share()
        if share < MIN_FREE_RAM:
            self.finish()
            raise PlanError(
                f"RAM guard: only {share:.0%} of RAM is free {stage} the translation model ({self.model_id}); "
                f"the rule is at least {MIN_FREE_RAM:.0%}. Close other apps and run the command again."
            )

    def finish(self) -> None:
        """Unload the translation model and report the cues left without an English prompt."""
        if self.used and self.engine is not None:
            self.used = False
            try:
                self.engine.unload()
            except Exception as exc:  # noqa: BLE001 (unloading is best effort)
                self.warnings.append(f"translation engine '{self.engine.id}' failed to unload: {exc}")
        if self.missing:
            refs = ", ".join(self.missing[:5]) + (f" and {len(self.missing) - 5} more" if len(self.missing) > 5 else "")
            self.warnings.append(
                f"no English prompt for {len(self.missing)} cues ({refs}): translation is off "
                f"({self.unavailable}). Add en= to these cues; until then their engine refuses them and the "
                "render falls back to the next engine of engines.yaml"
            )
            self.missing = []


def clear_translations() -> None:
    """Forget the translations made in this process (tests)."""
    _TRANSLATED.clear()
