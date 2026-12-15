"""The `library` engine: sound effects and music from a local folder of CC0 sounds (PRD 13.4.2).

Setup: a folder named by `library.path` in engines.yaml (relative to the repository root) holds the
sound files and an `index.csv` with one line per file and these columns, header included:

    file,keywords,license,source
    rain/heavy-rain.wav,"pluie; pluie forte; rain; toit",CC0-1.0,https://freesound.org/s/123456/

- `file`: path of the sound inside the library folder (any format soundfile reads).
- `keywords`: words or short phrases, separated by `;` or `,` (quote the cell when it holds commas).
- `license`: SPDX id or short text. It goes into the lock and the manifest of every asset that uses the file.
- `source`: where the sound comes from (a URL, "own recording"...). It goes into the lock.

The engine is never installed with sound files: the folder lives outside the repository or in an
ignored folder, because the repository never holds audio.

Matching (simple on purpose, so the owner can predict it):

1. The text matched is the English prompt (`prompt_en`, from `en=` or the translation) when there is
   one, else the description in the story language. When the English prompt matches nothing, the
   description is tried too.
2. Both the text and the keywords are normalized: lowercase, accents removed, punctuation becomes a
   space, and a final "s" or "x" is dropped from words longer than 3 letters ("vagues" = "vague").
3. A keyword matches when every one of its words is in the text. Its weight is its number of words,
   so the phrase "pluie forte" counts 2 and "pluie" counts 1.
4. The score of a file is the sum of the weights of its matching keywords. The best file has the
   highest score; a tie goes to the file with the larger share of its keywords matched (the more
   specific one), then to the first file name in alphabetical order. The choice is deterministic: the
   same index and the same text always give the same file, whatever the seed.
5. Nothing matches (score 0): the generation fails with a message that names the cue text, so the
   render falls back to the next engine of engines.yaml.

Length: a continuous source (ambience, music, looped SFX) is looped seamlessly or cut to the
requested length (`audio/loops.py`). A one-shot SFX keeps its natural length, cut with a 50 ms fade
when the cue asks for a shorter `dur`.

The model id is a hash of `index.csv`, so editing the index changes the asset keys of the cues planned
on this engine and they are chosen again. Replacing a sound file under the same name needs a new
index line or a deleted cache folder.
"""

from __future__ import annotations

import csv
import hashlib
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .base import EngineError, Request

INDEX_FILE = "index.csv"
COLUMNS = ("file", "keywords", "license", "source")
KINDS = ("sfx", "music")
CUT_FADE_S = 0.05
_KEYWORD_SEPARATORS = re.compile(r"[;,]")
_NOT_A_LETTER = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True)
class LibrarySound:
    """One line of index.csv."""

    file: str  # path inside the library folder, with forward slashes
    keywords: tuple[tuple[str, ...], ...]  # normalized words of each keyword
    license: str
    source: str
    line: int  # line in index.csv


@dataclass(frozen=True)
class Match:
    sound: LibrarySound
    score: int
    share: float  # share of the sound's keywords that matched
    text: str  # the text that was matched


def words(text: str) -> list[str]:
    """Normalized words: lowercase, no accents, no punctuation, simple plural folding."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    plain = plain.replace("œ", "oe").replace("æ", "ae")
    result = []
    for word in _NOT_A_LETTER.split(plain):
        if not word:
            continue
        if len(word) > 3 and word[-1] in "sx":
            word = word[:-1]
        result.append(word)
    return result


def parse_keywords(cell: str) -> tuple[tuple[str, ...], ...]:
    """Keywords of an index cell, each as its normalized words. Empty keywords are dropped."""
    keywords = []
    for part in _KEYWORD_SEPARATORS.split(cell):
        normalized = tuple(words(part))
        if normalized and normalized not in keywords:
            keywords.append(normalized)
    return tuple(keywords)


def score(sound: LibrarySound, text_words: set[str]) -> tuple[int, float]:
    """Sum of the word counts of the keywords whose words are all in the text, and the share matched."""
    matched = [keyword for keyword in sound.keywords if all(word in text_words for word in keyword)]
    total = sum(len(keyword) for keyword in matched)
    return total, (len(matched) / len(sound.keywords) if sound.keywords else 0.0)


def best_match(sounds: list[LibrarySound], text: str) -> Match | None:
    """The best sound for a text (see the module docstring), or None when no keyword matches."""
    text_words = set(words(text))
    best: tuple[tuple[int, float, str], Match] | None = None
    for sound in sounds:
        points, share = score(sound, text_words)
        if points <= 0:
            continue
        rank = (-points, -share, sound.file)
        if best is None or rank < best[0]:
            best = (rank, Match(sound, points, share, text))
    return best[1] if best else None


def read_index(folder: Path) -> tuple[list[LibrarySound], str]:
    """The sounds of `index.csv` and the SHA-256 of the file. Raises EngineError on the first problem."""
    path = folder / INDEX_FILE
    if not path.is_file():
        raise EngineError(f"library index not found: {path} (columns: {', '.join(COLUMNS)})")
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise EngineError(f"{path} is not UTF-8 text") from exc
    rows = list(csv.reader(text.splitlines()))
    if not rows:
        raise EngineError(f"{path} is empty: its first line must be {','.join(COLUMNS)}")
    header = [cell.strip().lower() for cell in rows[0]]
    missing = [name for name in COLUMNS if name not in header]
    if missing:
        raise EngineError(f"{path}: line 1 must name the columns {', '.join(COLUMNS)} (missing: {', '.join(missing)})")
    column = {name: header.index(name) for name in COLUMNS}
    resolved_folder = folder.resolve()
    sounds: list[LibrarySound] = []
    seen: set[str] = set()
    for number, row in enumerate(rows[1:], start=2):
        if not any(cell.strip() for cell in row) or row[0].lstrip().startswith("#"):
            continue
        cells = {name: (row[index].strip() if index < len(row) else "") for name, index in column.items()}
        empty = [name for name in COLUMNS if not cells[name]]
        if empty:
            raise EngineError(f"{path}:{number}: empty {', '.join(empty)}")
        name = cells["file"].replace("\\", "/")
        file_path = (folder / name).resolve()
        if Path(name).is_absolute() or not file_path.is_relative_to(resolved_folder):
            raise EngineError(f"{path}:{number}: '{name}' must be a path inside the library folder")
        if not file_path.is_file():
            raise EngineError(f"{path}:{number}: file not found: {name}")
        if name in seen:
            raise EngineError(f"{path}:{number}: '{name}' is listed twice")
        keywords = parse_keywords(cells["keywords"])
        if not keywords:
            raise EngineError(f"{path}:{number}: no keyword")
        seen.add(name)
        sounds.append(LibrarySound(name, keywords, cells["license"], cells["source"], number))
    if not sounds:
        raise EngineError(f"{path} lists no sound")
    return sounds, hashlib.sha256(raw).hexdigest()


class LibraryEngine:
    id = "library"
    version = "1"
    license = "per file, see the library index.csv"
    loads_model = False  # files only: no RAM guard
    needs_prompt_en = False  # keywords can be in any language; the English prompt is tried first

    def __init__(self, kind: str = "sfx", options: Mapping[str, Any] | None = None):
        if kind not in KINDS:
            raise EngineError(f"the library engine serves {' and '.join(KINDS)}, not '{kind}'")
        self.kind = kind
        options = dict(options or {})
        setting = options.get("path")
        if not setting:
            raise EngineError("library.path is not set in engines.yaml (a folder of CC0 sounds with an index.csv)")
        folder = Path(str(setting)).expanduser()
        root = options.get("root")
        if not folder.is_absolute() and root is not None:
            folder = Path(root) / folder
        if not folder.is_dir():
            raise EngineError(f"library folder not found: {folder} (library.path in engines.yaml)")
        self.folder = folder
        self.sounds, digest = read_index(folder)
        self.model = f"index-{digest[:12]}"  # part of the asset key: editing the index chooses again

    def available(self) -> tuple[bool, str]:
        return True, f"{len(self.sounds)} sounds in {self.folder}"

    def load(self) -> None:
        return None

    def unload(self) -> None:
        return None

    def match(self, request: Request) -> Match:
        """The sound chosen for a request. Raises EngineError when no keyword matches."""
        texts = [text.strip() for text in (request.prompt_en, request.prompt) if text and text.strip()]
        for text in dict.fromkeys(texts):
            found = best_match(self.sounds, text)
            if found is not None:
                return found
        shown = " / ".join(f'"{text}"' for text in dict.fromkeys(texts)) or "(no description)"
        raise EngineError(
            f"no sound of the library matches {shown}: add a line to {self.folder / INDEX_FILE} "
            "with one of its words as a keyword"
        )

    def take_details(self, request: Request) -> dict[str, str]:
        """What generate.py records for a take: the file, its license and its source (lock and manifest)."""
        sound = self.match(request).sound
        return {"file": sound.file, "license": sound.license, "source": sound.source}

    def generate(self, request: Request, seed: int) -> Any:
        """Read the chosen file at 48 kHz, then loop or cut it to the requested length. The seed is not used."""
        import numpy as np

        from ..audio.io import read_audio, seconds_to_frames
        from ..audio.loops import extend_continuous

        sound = self.match(request).sound
        try:
            audio = read_audio(self.folder / sound.file)
        except RuntimeError as exc:  # soundfile.LibsndfileError is a RuntimeError
            raise EngineError(f"cannot read {sound.file}: {exc}") from exc
        if audio.shape[0] == 0:
            raise EngineError(f"{sound.file} holds no audio")
        if not request.duration or request.duration <= 0:
            return audio
        if request.params.get("loop"):
            return extend_continuous(audio, float(request.duration))
        frames = seconds_to_frames(float(request.duration))
        if audio.shape[0] <= frames:
            return audio
        cut = np.ascontiguousarray(audio[:frames])
        fade = min(frames, seconds_to_frames(CUT_FADE_S))
        if fade:
            cut[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)[:, None]
        return cut
