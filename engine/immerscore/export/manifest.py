"""The story manifest `dist/<story id>/manifest.json` (PRD 13.7), the contract read by the web player.

Usage (the render command):

    from immerscore.export.manifest import AudioIndex, build_manifest, write_manifest
    index = AudioIndex()                                   # or AudioIndex.from_manifest(old) for --only
    index.segments[("intro", "rich")] = {"src": "intro.rich.3f9a1c.m4a", "duration": 52.08}
    index.loops["intro"] = {...}; index.clips[("bastien:reply:r_order", "rich")] = {...}
    index.captions[("intro", "rich")] = [{"t": 0.0, "d": 4.2, "who": "NARRATOR", "text": "..."}]
    manifest = build_manifest(story, index, licenses, rendered_at="2026-12-20T10:00:00Z")
    write_manifest(manifest, dist / "manifest.json")      # validated first; ManifestError lists the problems

The structure comes from the partition (every node, option, intent, reply and rule) and the audio
from the index. `variants` lists the variants for which every scene and every clip has audio, so the
player never meets a missing file. Rules of the contract (`spec/manifest.schema.json`):

- `cast` holds the display names, for captions.
- A scene gets `loop` (rich only) when a transition leads to a choice or a talk node.
- A choice or talk node gets `bed`: the loop of its single preceding scene.
- A reprompt says who speaks it (NARRATOR when the partition does not say) and when (`after`, seconds).
- An intent with `requires` and no `else` gets `else: "off_topic"`; without `requires`, `else` is null.
- `licenses` has one entry per asset heard in the manifest, from the lock: source `generated:<engine>`,
  `file:<path in the story folder>` or `library:<file>`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .. import paths
from ..plan import VARIANTS
from ..score.model import NARRATOR, Choice, Scene, StateChange, Story, Talk

MANIFEST_SCHEMA = "earscape.manifest/1"
MANIFEST_FILE = "manifest.json"
SCHEMA_FILE = Path("spec") / "manifest.schema.json"


class ManifestError(RuntimeError):
    """The manifest does not validate against the schema, or the schema is missing."""


@dataclass
class AudioIndex:
    """Audio references `{src, duration}` and captions, by place. Keys:

    - segments: (scene id, variant)
    - loops: scene id (rich only)
    - clips: (clip ref, variant), refs `<node>:reply:<id>`, `<node>:thinking`, `<node>:not_understood`,
      `<node>:idle`, `<node>:reprompt`
    - captions: (scene id, variant)
    """

    segments: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)
    loops: dict[str, dict[str, Any]] = field(default_factory=dict)
    clips: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)
    captions: dict[tuple[str, str], list[dict[str, Any]]] = field(default_factory=dict)

    @classmethod
    def from_manifest(cls, manifest: dict[str, Any]) -> AudioIndex:
        """The audio of an existing manifest, so `render --only` keeps the files of the other nodes."""
        index = cls()
        for node_id, node in (manifest.get("nodes") or {}).items():
            if not isinstance(node, dict):
                continue
            kind = node.get("type")
            if kind == "scene":
                for variant, ref in (node.get("audio") or {}).items():
                    index.segments[(node_id, variant)] = ref
                loop = (node.get("loop") or {}).get("rich")
                if loop:
                    index.loops[node_id] = loop
                for variant, captions in (node.get("captions") or {}).items():
                    index.captions[(node_id, variant)] = captions
            elif kind == "choice" and isinstance(node.get("reprompt"), dict):
                index._clip_audio(f"{node_id}:reprompt", node["reprompt"])
            elif kind == "talk":
                for reply_id, clip in (node.get("replies") or {}).items():
                    index._clip_audio(f"{node_id}:reply:{reply_id}", clip)
                for name in ("thinking", "not_understood", "idle"):
                    if isinstance(node.get(name), dict):
                        index._clip_audio(f"{node_id}:{name}", node[name])
        return index

    def _clip_audio(self, ref: str, clip: dict[str, Any]) -> None:
        for variant, audio in (clip.get("audio") or {}).items():
            self.clips[(ref, variant)] = audio

    def update(self, other: AudioIndex) -> None:
        """Overlay the entries of `other` (the nodes this render produced)."""
        self.segments.update(other.segments)
        self.loops.update(other.loops)
        self.clips.update(other.clips)
        self.captions.update(other.captions)


def clip_places(story: Story) -> list[str]:
    """Refs of every clip of the story: reprompts, replies, thinking, not_understood and idle."""
    refs: list[str] = []
    for node in story.nodes.values():
        if isinstance(node, Choice) and node.reprompt is not None:
            refs.append(f"{node.id}:reprompt")
        elif isinstance(node, Talk):
            refs += [f"{node.id}:reply:{reply_id}" for reply_id in node.replies]
            refs += [f"{node.id}:{name}" for name in ("thinking", "not_understood", "idle") if getattr(node, name)]
    return refs


def complete_variants(story: Story, index: AudioIndex) -> list[str]:
    """Variants for which every scene and every clip of the story has audio."""
    scenes = [node.id for node in story.nodes.values() if isinstance(node, Scene)]
    clips = clip_places(story)
    return [
        variant
        for variant in VARIANTS
        if all((scene, variant) in index.segments for scene in scenes)
        and all((ref, variant) in index.clips for ref in clips)
    ]


def _unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys(values))


def _net_changes(changes: list[StateChange]) -> tuple[list[str], list[str]]:
    """A scene's @set and @unset lines as `set` and `unset` lists, each flag in one list only.

    `check` applies the lines in file order, so the last line that names a flag wins. The player applies
    `set`, then `unset`: with each flag in one list, the order no longer matters and both agree.
    """
    last: dict[str, str] = {}
    for change in changes:
        for flag in change.flags:
            last[flag] = change.op
    return [flag for flag, op in last.items() if op == "set"], [flag for flag, op in last.items() if op == "unset"]


def _preceding_scene(story: Story, node_id: str) -> str | None:
    from ..mix import preceding_scene

    return preceding_scene(story, node_id)


def _followed_by_input(story: Story, scene_id: str) -> bool:
    from ..mix import followed_by_input

    return followed_by_input(story, scene_id)


def build_manifest(
    story: Story,
    index: AudioIndex,
    licenses: list[dict[str, Any]],
    rendered_at: str,
    variants: list[str] | None = None,
) -> dict[str, Any]:
    """The manifest of a story. `variants` defaults to the complete variants of the index."""
    chosen = complete_variants(story, index) if variants is None else [v for v in VARIANTS if v in variants]

    def audio(found: dict[Any, dict[str, Any]], key: Any) -> dict[str, Any]:
        """{variant: {src, duration}} for the chosen variants that have an entry."""
        return {variant: dict(found[(key, variant)]) for variant in chosen if (key, variant) in found}

    def bed(node_id: str) -> dict[str, Any] | None:
        scene = _preceding_scene(story, node_id)
        if "rich" not in chosen or scene is None or scene not in index.loops:
            return None
        return {"rich": dict(index.loops[scene])}

    nodes: dict[str, Any] = {}
    for node in story.nodes.values():
        if isinstance(node, Scene):
            entry: dict[str, Any] = {"type": "scene", "audio": audio(index.segments, node.id)}
            if "rich" in chosen and _followed_by_input(story, node.id) and node.id in index.loops:
                entry["loop"] = {"rich": dict(index.loops[node.id])}
            entry["captions"] = {
                variant: list(index.captions.get((node.id, variant), []))
                for variant in chosen
                if (node.id, variant) in index.segments
            }
            entry["set"], entry["unset"] = _net_changes(node.changes)
            entry["next"] = [{"to": item.to, "if": item.if_} for item in node.transitions]
            nodes[node.id] = entry
        elif isinstance(node, Choice):
            entry = {"type": "choice", "prompt": node.prompt}
            loop = bed(node.id)
            if loop:
                entry["bed"] = loop
            reprompt = node.reprompt
            entry["reprompt"] = (
                None
                if reprompt is None
                else {
                    "after": reprompt.after,
                    "who": reprompt.who or NARRATOR,
                    "text": reprompt.text,
                    "audio": audio(index.clips, f"{node.id}:reprompt"),
                }
            )
            entry["options"] = [
                {
                    "label": option.label,
                    "to": option.to,
                    "set": _unique(option.set),
                    "unset": _unique(option.unset),
                    "if": option.if_,
                }
                for option in node.options
            ]
            nodes[node.id] = entry
        elif isinstance(node, Talk):
            nodes[node.id] = _talk_entry(node, lambda ref: audio(index.clips, ref), bed(node.id))
    return {
        "schema": MANIFEST_SCHEMA,
        "story": {
            "id": story.front.id,
            "title": story.front.title,
            "lang": story.front.lang,
            "version": story.front.version,
            "rendered_at": rendered_at,
        },
        "start": story.front.start,
        "flags": _unique(list(story.front.flags)),
        "variants": chosen,
        "cast": {name: {"display": member.display or name} for name, member in story.cast.items()},
        "nodes": nodes,
        "licenses": sorted(licenses, key=lambda item: item["asset"]),
    }


def _talk_entry(talk: Talk, clip_audio: Any, bed: dict[str, Any] | None) -> dict[str, Any]:
    """A talk node with every field of the contract. `clip_audio(ref)` gives the audio of a clip."""

    def clip(ref: str, text: str) -> dict[str, Any]:
        return {"text": text, "audio": clip_audio(ref)}

    entry: dict[str, Any] = {
        "type": "talk",
        "character": talk.character,
        "goal": talk.goal,
        "hidden_need": talk.hidden_need,
        "max_turns": talk.max_turns,
    }
    if bed:
        entry["bed"] = bed
    entry["intents"] = [
        {
            "id": intent.id,
            "description": intent.description,
            "examples": list(intent.examples),
            "reply": intent.reply,
            "requires": intent.requires,
            "else": (intent.else_ or "off_topic") if intent.requires else None,
            "set": _unique(intent.set),
            "unset": _unique(intent.unset),
            "outcome": intent.outcome,
            "critical": bool(intent.critical),
        }
        for intent in talk.intents
    ]
    entry["replies"] = {
        reply_id: clip(f"{talk.id}:reply:{reply_id}", reply.text) for reply_id, reply in talk.replies.items()
    }
    entry["off_topic_reply"] = talk.off_topic_reply
    for name in ("thinking", "not_understood"):
        value = getattr(talk, name)
        entry[name] = clip(f"{talk.id}:{name}", value.text if value else "")
    idle = talk.idle
    entry["idle"] = (
        None if idle is None else {"text": idle.text, "after": idle.after, "audio": clip_audio(f"{talk.id}:idle")}
    )
    entry["end_rules"] = [{"if": rule.if_, "outcome": rule.outcome} for rule in talk.end_rules]
    entry["outcomes"] = dict(talk.outcomes)
    entry["tap_options"] = [{"label": item.label, "intent": item.intent, "if": item.if_} for item in talk.tap_options]
    entry["debrief"] = dict(talk.debrief)
    return entry


def licenses_from_lock(plan: Any, lock: Any, story_folder: Path | None, cache: Any = None) -> list[dict[str, Any]]:
    """One license entry per planned asset that has a lock entry (PRD 17.7)."""
    entries = []
    for asset in plan.assets.values():
        entry = lock.entry(asset.key)
        if not entry:
            continue
        engine = entry.get("engine") or asset.engine
        if engine == "file":
            source = f"file:{_relative_file(asset, story_folder)}"
        elif engine == "library":
            source = f"library:{_library_file(asset, entry, cache)}"
        else:
            source = f"generated:{engine}"
        entries.append(
            {
                "asset": asset.key,
                "kind": entry.get("kind") or asset.kind,
                "source": source,
                "license": entry.get("license") or asset.license or "unknown",
            }
        )
    return entries


def _relative_file(asset: Any, story_folder: Path | None) -> str:
    path = Path(str(asset.request.params.get("file") or asset.request.reference or ""))
    if story_folder is not None:
        try:
            return path.resolve().relative_to(Path(story_folder).resolve()).as_posix()
        except ValueError:
            pass
    return path.name or "unknown"


def _library_file(asset: Any, entry: dict[str, Any], cache: Any) -> str:
    """The library file a take came from, as the library engine records it in meta.json."""
    if cache is not None:
        meta = cache.read_meta(asset.kind, asset.key)
        info = meta.get("takes", {}).get(str(entry.get("take"))) or {}
        for name in ("file", "source_file", "library_file"):
            if info.get(name):
                return str(info[name])
    return "unknown"


# Schema -----------------------------------------------------------------------------------------------------


def schema_path(root: Path | None = None) -> Path:
    """`spec/manifest.schema.json` of the checkout that holds this package, else of the story's root."""
    for base in (paths.package_root(), root):
        if base is not None and (Path(base) / SCHEMA_FILE).is_file():
            return Path(base) / SCHEMA_FILE
    raise ManifestError(f"{SCHEMA_FILE.as_posix()} not found: the manifest cannot be validated")


def validate_manifest(manifest: dict[str, Any], root: Path | None = None) -> None:
    """Validate against the schema. Raises ManifestError listing every problem (at most 20)."""
    from jsonschema import Draft202012Validator

    schema = json.loads(schema_path(root).read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)
    errors = [leaf for error in validator.iter_errors(manifest) for leaf in _leaf_errors(error)]
    errors.sort(key=lambda error: [str(part) for part in error.absolute_path])
    if errors:
        lines = [
            f"{'/'.join(str(part) for part in error.absolute_path) or '(root)'}: {error.message}" for error in errors
        ]
        more = f"\n  and {len(lines) - 20} more" if len(lines) > 20 else ""
        raise ManifestError(
            "the manifest does not validate against spec/manifest.schema.json:\n  " + "\n  ".join(lines[:20]) + more
        )


def _leaf_errors(error: Any) -> list[Any]:
    """The precise errors behind a `oneOf` failure (a node that is neither a scene, a choice nor a talk).

    The branch whose errors sit deepest in the manifest is the one that matched the node's type, so its
    errors are the ones worth showing (a duration of 0, not "is not valid under any of the schemas").
    """
    if not error.context:
        return [error]
    branches: dict[Any, list[Any]] = {}
    for sub in error.context:
        branches.setdefault(sub.schema_path[0] if sub.schema_path else 0, []).append(sub)
    best = max(branches.values(), key=lambda subs: min(len(sub.absolute_path) for sub in subs))
    return [leaf for sub in best for leaf in _leaf_errors(sub)]


def write_manifest(manifest: dict[str, Any], path: Path, root: Path | None = None) -> Path:
    """Validate, then write the manifest. Nothing is written when it does not validate."""
    from ..cache import write_text

    validate_manifest(manifest, root)
    write_text(Path(path), json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    return Path(path)


def read_manifest(path: Path) -> dict[str, Any] | None:
    """An existing manifest, or None when it is missing or not readable."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("schema") == MANIFEST_SCHEMA else None


def referenced_files(manifest: dict[str, Any]) -> set[str]:
    """Every `src` of the manifest's audio references."""
    found: set[str] = set()

    def visit(value: Any) -> None:
        if isinstance(value, dict):
            if isinstance(value.get("src"), str) and "duration" in value:
                found.add(value["src"])
            for item in value.values():
                visit(item)
        elif isinstance(value, list):
            for item in value:
                visit(item)

    visit(manifest)
    return found
