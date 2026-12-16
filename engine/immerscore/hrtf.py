"""The HRTF file of the `hrtf` spatializer: which dataset, how it is downloaded and checked (PRD 13.5.2).

`immerscore doctor --fetch-assets` downloads one SOFA file into `.cache/immerscore/hrtf/`, which git
ignores (the repository never holds the file), checks that it opens with h5py and has what
`audio.spatial.HrtfSpatializer` reads, and prints the line to put in engines.yaml. The spatializer
stays `simple` until the owner sets `spatial.mode: hrtf` (PRD 21, Q4).

Dataset: SADIE II (University of York), version 2-2 on Zenodo, subject D1 (Neumann KU 100 dummy head),
48 kHz, 256-tap impulse responses. Subject D2 is the KEMAR head: an earlier version of this file
downloaded D2 and labeled it KU100 (docs/spikes/s2-desk-research.md, section 2c; PRD 21, Q62). Of the
three candidates of the PRD, it has the most permissive license (Apache 2.0, which allows publishing
audio rendered with it, commercial use included); HUTUBS is CC BY 4.0 (credit required) and the terms of
the MIT KEMAR SOFA files are less clear. It is also measured at 48 kHz, the rate of the engine, so
nothing is resampled. See docs/third-party.md.

Not verified from the build machine: its network blocked zenodo.org and www.york.ac.uk, so the URL, the
name of the file inside the archive and the license come from web search and third-party notices and
were not checked against the live pages, and `SHA256` is not pinned yet. A third party that pins the
same archive reports the SHA-256 in `docs/setup.md`, section 1. The download prints the SHA-256 it
got; once the owner has checked the file and the license page, the hash goes into `SHA256` and every
later download is verified. The archive member is found by name, else by "48K" in its name.
"""

from __future__ import annotations

import hashlib
import io
import tempfile
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import paths

DATASET = "SADIE II, D1 (Neumann KU 100), 48 kHz"
LICENSE = "Apache-2.0"
HOMEPAGE = "https://www.york.ac.uk/sadie-project/database.html"
URL = "https://zenodo.org/records/12092466/files/D1_HRIR_SOFA.zip?download=1"
FILE = "D1_48K_24bit_256tap_FIR_SOFA.sofa"  # the file kept from the archive
SHA256: str | None = None  # of the download at URL; None until the owner pins it (see the docstring)
MAX_BYTES = 300 * 1024 * 1024
TIMEOUT_S = 60.0
HDF5_SIGNATURE = b"\x89HDF\r\n\x1a\n"

Fetch = Callable[[str], bytes]
Say = Callable[[str], None]


class HrtfError(RuntimeError):
    """The SOFA file cannot be downloaded or is not usable. The message says why."""


@dataclass
class SofaInfo:
    path: Path
    measurements: int
    taps: int
    sample_rate: float
    convention: str


def hrtf_dir(root: Path) -> Path:
    return paths.cache_dir(root) / "hrtf"


def default_path(root: Path) -> Path:
    """Where `--fetch-assets` puts the SOFA file."""
    return hrtf_dir(root) / FILE


def engines_yaml_value(root: Path, path: Path) -> str:
    """The `spatial.sofa` value for a file: relative to the repository root when it is inside it."""
    try:
        return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return str(path)


def check_sofa(path: Path) -> SofaInfo:
    """Open a SOFA file with h5py and check the fields the HRTF spatializer reads. Raises HrtfError."""
    import h5py
    import numpy as np

    try:
        with h5py.File(path, "r") as sofa:
            missing = [name for name in ("Data.IR", "SourcePosition", "Data.SamplingRate") if name not in sofa]
            if missing:
                raise HrtfError(f"{path.name} has no {', '.join(missing)}: not a SOFA file of impulse responses")
            shape = sofa["Data.IR"].shape
            positions = sofa["SourcePosition"].shape
            rate = float(np.asarray(sofa["Data.SamplingRate"]).ravel()[0])
            convention = sofa.attrs.get("SOFAConventions", b"")
    except OSError as exc:
        raise HrtfError(f"{path.name} does not open with h5py: {exc}") from exc
    if len(shape) != 3 or shape[1] != 2 or shape[0] < 1 or shape[2] < 1:
        raise HrtfError(f"{path.name}: Data.IR must have the shape (measurements, 2 ears, taps), not {shape}")
    if len(positions) != 2 or positions[1] != 3 or positions[0] not in (1, shape[0]):
        raise HrtfError(f"{path.name}: SourcePosition must have 3 columns and one row per measurement, not {positions}")
    if not rate > 0:
        raise HrtfError(f"{path.name}: Data.SamplingRate must be above 0")
    if isinstance(convention, bytes):
        convention = convention.decode("utf-8", "replace")
    return SofaInfo(Path(path), int(shape[0]), int(shape[2]), rate, str(convention) or "unknown")


def check_usable(path: Path) -> SofaInfo:
    """`check_sofa`, then build the spatializer once, so a file that loads but cannot render is caught."""
    info = check_sofa(path)
    from .audio.spatial import HrtfSpatializer

    try:
        HrtfSpatializer(path)
    except (ValueError, KeyError, OSError) as exc:
        raise HrtfError(f"{path.name}: the HRTF spatializer cannot use it: {exc}") from exc
    return info


def download(url: str) -> bytes:
    """GET a URL with the standard library (it honours the usual proxy variables). Raises OSError."""
    with urllib.request.urlopen(url, timeout=TIMEOUT_S) as response:  # noqa: S310 (fixed https URL)
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise OSError(f"the download is larger than {MAX_BYTES // (1024 * 1024)} MB")
    return data


def sofa_from_download(data: bytes, wanted: str = FILE) -> tuple[str, bytes]:
    """(file name, bytes) of the SOFA file in a download: the file itself, or a member of a ZIP archive.

    In an archive, the member named `wanted` is used, else one whose name contains "48K", else the
    first `.sofa` member. Only the base name is kept, so a member path can never leave the folder.
    """
    if data.startswith(HDF5_SIGNATURE):
        return wanted, data
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise HrtfError("the download is neither a SOFA file nor a ZIP archive") from exc
    with archive:
        members = [item for item in archive.infolist() if item.filename.lower().endswith(".sofa") and not item.is_dir()]
        if not members:
            raise HrtfError("the archive holds no .sofa file")

        def base(item: zipfile.ZipInfo) -> str:
            return item.filename.replace("\\", "/").rsplit("/", 1)[-1]

        chosen = (
            next((item for item in members if base(item) == wanted), None)
            or next((item for item in members if "48k" in base(item).lower()), None)
            or sorted(members, key=lambda item: item.filename)[0]
        )
        if chosen.file_size > MAX_BYTES:
            raise HrtfError(f"{base(chosen)} is larger than {MAX_BYTES // (1024 * 1024)} MB")
        return base(chosen), archive.read(chosen)


def fetch_assets(
    root: Path,
    *,
    url: str = URL,
    sha256: str | None = SHA256,
    fetch: Fetch | None = None,
    say: Say = print,
    force: bool = False,
) -> Path:
    """Download, check and keep the SOFA file under .cache/immerscore/hrtf/. Returns its path. Raises HrtfError.

    A usable file already there is kept (nothing is downloaded). A download whose SHA-256 differs from
    the pinned one is refused. The file is written next to its final name, checked, then renamed, so a
    broken download never replaces a good file.
    """
    folder = hrtf_dir(root)
    existing = sorted(folder.glob("*.sofa")) if folder.is_dir() else []
    if existing and not force:
        try:
            check_usable(existing[0])
            say(f"fetch-assets: {engines_yaml_value(root, existing[0])} is already here and usable")
            return existing[0]
        except HrtfError as exc:
            say(f"fetch-assets: {existing[0].name} is not usable ({exc}), downloading it again")
    say(f"fetch-assets: downloading {DATASET} ({LICENSE}) from {url}")
    try:
        data = (fetch or download)(url)
    except OSError as exc:
        raise HrtfError(
            f"download failed: {exc}. Check the network (the host must be reachable), or download the file by "
            f"hand from {HOMEPAGE} and put the .sofa file in {folder}"
        ) from exc
    digest = hashlib.sha256(data).hexdigest()
    if sha256 and digest != sha256.lower():
        raise HrtfError(f"SHA-256 mismatch: expected {sha256}, got {digest}. The file was not kept")
    if not sha256:
        say(
            f"fetch-assets: SHA-256 of the download: {digest}. It is not pinned yet: after checking the license "
            f"at {HOMEPAGE}, record it as SHA256 in engine/immerscore/hrtf.py"
        )
    name, content = sofa_from_download(data)
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=folder, suffix=".sofa.part", delete=False) as handle:
        handle.write(content)
        partial = Path(handle.name)
    try:
        info = check_usable(partial)
    except HrtfError:
        partial.unlink(missing_ok=True)
        raise
    target = folder / name
    partial.replace(target)
    say(
        f"fetch-assets: wrote {engines_yaml_value(root, target)}: {info.measurements} directions, "
        f"{info.taps} taps at {info.sample_rate:g} Hz ({info.convention})"
    )
    return target


def find_sofa(root: Path | None, config: dict) -> tuple[str, Path | None, str]:
    """For doctor: (status, path, detail) of the SOFA file named in engines.yaml or downloaded in .cache/."""
    spatial = config.get("spatial") if isinstance(config.get("spatial"), dict) else {}
    mode = str(spatial.get("mode") or "simple")
    sofa = spatial.get("sofa")
    if sofa and not isinstance(sofa, str):
        return "WARN", None, f"spatial.sofa in engines.yaml must be a path (found {sofa!r})"
    if sofa:
        path = Path(sofa) if Path(sofa).is_absolute() or root is None else Path(root) / sofa
        if not path.is_file():
            hint = "run immerscore doctor --fetch-assets" if mode == "hrtf" else "the simple spatializer is used"
            return "MISSING", None, f"{sofa} not found ({hint})"
        try:
            info = check_sofa(path)
        except HrtfError as exc:
            return "WARN", path, str(exc)
        used = "used by the hrtf spatializer" if mode == "hrtf" else f"present; spatial.mode is {mode}"
        return "OK", path, f"{sofa}: {info.measurements} directions at {info.sample_rate:g} Hz, {used}"
    downloaded = sorted(hrtf_dir(root).glob("*.sofa")) if root is not None and hrtf_dir(root).is_dir() else []
    if downloaded:
        value = engines_yaml_value(root, downloaded[0]) if root is not None else str(downloaded[0])
        return (
            "INFO",
            downloaded[0],
            (
                f"{value} is downloaded but not used: set spatial: {{ mode: hrtf, sofa: {value} }} in engines.yaml "
                f"to use it (the '{mode}' spatializer is used)"
            ),
        )
    return (
        "INFO",
        None,
        (f"not downloaded (immerscore doctor --fetch-assets); the '{mode}' spatializer is used, it needs no file"),
    )
