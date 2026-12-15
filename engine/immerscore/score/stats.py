"""Story statistics of PRD 11.11 (info level) and duration estimates.

Durations are estimates for the author, not render timings: 2.5 words per second for speech, plus
line gaps, pauses and cues that make the cursor wait (timing model of PRD 11.7).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .model import CUE_TYPES, Choice, Cue, Scene, SpokenLine, Story, Talk
from .units import format_seconds

WORDS_PER_SECOND = 2.5
# Estimated length of a cue without `dur`. SING and MOVE use their PRD defaults; SFX has a "natural length".
ESTIMATED_CUE_SECONDS = {"SFX": 3.0, "SING": 8.0, "MUSIC": 10.0, "MOVE": 2.0, "AMBIENCE": 0.0, "STOP": 0.0}
_WORD = re.compile(r"\w", re.UNICODE)


def count_words(text: str) -> int:
    """Words that contain at least one letter or digit."""
    return sum(1 for token in text.split() if _WORD.search(token))


def speech_seconds(text: str) -> float:
    return count_words(text) / WORDS_PER_SECOND


def cue_seconds(cue: Cue) -> float:
    """Estimated length of a cue: its `dur` when given, else a default per type."""
    if "dur" in cue.params:
        return float(cue.params["dur"])
    return ESTIMATED_CUE_SECONDS.get(cue.type, 0.0)


def is_one_shot(cue: Cue) -> bool:
    """One-shot cues ring out at the end of a scene. Continuous ones (AMBIENCE, MUSIC, looped SFX) do not."""
    return cue.type == "SING" or (cue.type == "SFX" and not cue.params.get("loop"))


def scene_seconds(scene: Scene, line_gap: float) -> float:
    """Estimated scene length with the cursor model of PRD 11.7 (without the 1.5 s tail)."""
    cursor = 0.0
    last_one_shot = 0.0
    for item in scene.items:
        if isinstance(item, SpokenLine):
            cursor += speech_seconds(item.text) + line_gap
        elif item.type == "PAUSE":
            cursor += float(item.params.get("dur", 0.0))
        else:
            start = max(0.0, cursor + float(item.params.get("at", 0.0)))
            end = start + cue_seconds(item)
            if item.params.get("wait"):
                cursor = max(cursor, end)
            if is_one_shot(item):
                last_one_shot = max(last_one_shot, end)
    return max(cursor, last_one_shot)


@dataclass
class Stats:
    nodes: dict[str, int] = field(default_factory=dict)
    lines: int = 0
    talk_clips: int = 0
    words: int = 0
    cues: dict[str, int] = field(default_factory=dict)
    paths: int = 0
    paths_capped: bool = False
    shortest: float | None = None
    longest: float | None = None
    scene_seconds: dict[str, float] = field(default_factory=dict)

    def messages(self) -> list[str]:
        """The info lines printed by `immerscore check`."""
        total = sum(self.nodes.values())
        by_type = ", ".join(f"{count} {kind}" for kind, count in self.nodes.items())
        cues = ", ".join(f"{kind} {count}" for kind, count in self.cues.items() if count) or "none"
        paths = f"at least {self.paths} distinct paths from start to END (counting stopped at its limit)"
        lines = [
            f"{total} nodes ({by_type})",
            f"{self.lines} spoken lines in scenes, {self.talk_clips} talk clips and reprompts, {self.words} words",
            f"cues: {cues}",
            paths if self.paths_capped else f"{self.paths} distinct paths from start to END",
        ]
        if self.shortest is not None and self.longest is not None:
            counted = " over the paths counted" if self.paths_capped else ""
            lines.append(
                f"estimated duration{counted}: shortest path {format_seconds(self.shortest)}, "
                f"longest path {format_seconds(self.longest)} (2.5 words per second, pauses and waiting cues)"
            )
        return lines

    def to_dict(self) -> dict[str, Any]:
        return {
            "nodes": self.nodes,
            "lines": self.lines,
            "talk_clips": self.talk_clips,
            "words": self.words,
            "cues": self.cues,
            "paths": self.paths,
            "paths_capped": self.paths_capped,
            "shortest_seconds": None if self.shortest is None else round(self.shortest, 1),
            "longest_seconds": None if self.longest is None else round(self.longest, 1),
            "scene_seconds": {key: round(value, 1) for key, value in self.scene_seconds.items()},
        }


def talk_clip_texts(node: Choice | Talk) -> list[str]:
    """Every spoken text of a choice (its reprompt) or a talk node (replies and fillers)."""
    if isinstance(node, Choice):
        return [node.reprompt.text] if node.reprompt else []
    clips = list(node.replies.values()) + [node.thinking, node.not_understood, node.idle]
    return [clip.text for clip in clips if clip is not None]


def static_stats(story: Story) -> Stats:
    """Counts that do not need the reachable states."""
    stats = Stats(nodes={"scene": 0, "choice": 0, "talk": 0}, cues={kind: 0 for kind in CUE_TYPES})
    for node in story.nodes.values():
        stats.nodes[node.type] += 1
        if isinstance(node, Scene):
            stats.scene_seconds[node.id] = scene_seconds(node, story.front.line_gap)
            for item in node.items:
                if isinstance(item, SpokenLine):
                    stats.lines += 1
                    stats.words += count_words(item.text)
                else:
                    stats.cues[item.type] += 1
        else:
            texts = talk_clip_texts(node)
            stats.talk_clips += len(texts)
            stats.words += sum(count_words(text) for text in texts)
    return stats
