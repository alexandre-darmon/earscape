"""The `file` engine: a cue with `file=` plays a file from the story's `assets/` folder (PRD 13.4.2).

Any format that soundfile reads (WAV, FLAC, OGG, MP3, AIFF...) works. The file is resampled to 48 kHz
float32; a file with more than two channels keeps its first two. The plan gives the absolute path in
`Request.params["file"]` and puts the file's content hash in the asset key, so editing the file
regenerates the asset. The license of each file comes from `assets/LICENSES.md` (see `plan.py`).

Spoken lines have no file in the partition format, so the file engine refuses them (PRD 21 question).
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .base import AUDIO_KINDS, EngineError, Request
from .common import to_48k


class FileEngine:
    id = "file"
    version = "1"
    model = None
    license = "see assets/LICENSES.md"
    loads_model = False
    needs_prompt_en = False

    def __init__(self, kind: str = "sfx", options: Mapping[str, Any] | None = None):
        if kind not in AUDIO_KINDS:
            raise EngineError(f"the file engine reads audio files, it has no '{kind}' kind")
        self.kind = kind

    def available(self) -> tuple[bool, str]:
        return True, "reads files from the story's assets/ folder"

    def load(self) -> None:
        return None

    def unload(self) -> None:
        return None

    def generate(self, request: Request, seed: int) -> Any:
        """Read the file, keep at most two channels, resample to 48 kHz. The seed is not used."""
        import soundfile

        name = request.params.get("file")
        if not name:
            raise EngineError("the file engine needs a cue with file=<name in assets/> (spoken lines have no file)")
        path = Path(str(name))
        if not path.is_file():
            raise EngineError(f"file not found: {path}")
        try:
            audio, rate = soundfile.read(str(path), dtype="float32", always_2d=True)
        except RuntimeError as exc:  # soundfile.LibsndfileError is a RuntimeError
            raise EngineError(f"cannot read {path.name}: {exc}") from exc
        if audio.shape[0] == 0:
            raise EngineError(f"{path.name} holds no audio")
        return to_48k(audio[:, :2], int(rate))
