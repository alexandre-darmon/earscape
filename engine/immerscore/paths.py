"""Where things live on disk.

The repository root is the first ancestor of a story folder that holds `engines.yaml`. The cache is
`<root>/.cache/immerscore/` and outputs go to `<root>/dist/<story id>/`, so commands give the same
result from any working directory.
"""

from __future__ import annotations

from pathlib import Path

ENGINES_FILE = "engines.yaml"


def find_root(start: Path | None = None) -> Path | None:
    """The first folder, from `start` upwards, that contains engines.yaml."""
    current = (start or Path.cwd()).resolve()
    for folder in (current, *current.parents):
        if (folder / ENGINES_FILE).is_file():
            return folder
    return None


def package_root() -> Path | None:
    """The repository that holds this package, when it runs from a checkout."""
    return find_root(Path(__file__).resolve().parent)


def cache_dir(root: Path) -> Path:
    return root / ".cache" / "immerscore"
