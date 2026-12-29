"""`doctor --fetch-assets` and the SOFA check (PRD 13.5.2). Downloads are replaced by a function: no network."""

from __future__ import annotations

import hashlib
import io
import re
import shutil
import zipfile
from pathlib import Path

import h5py
import numpy as np
import pytest

from immerscore import doctor, hrtf
from immerscore.cli import main

from .conftest import REPO
from .test_audio_spatial import write_sofa


@pytest.fixture(autouse=True)
def unpinned(monkeypatch):
    """The fake SOFA archives of these tests are not the real download: they run as if no hash were pinned."""
    monkeypatch.setattr(hrtf, "SHA256", None)


@pytest.fixture
def root(tmp_path):
    shutil.copy(REPO / "engines.yaml", tmp_path / "engines.yaml")
    return tmp_path


@pytest.fixture
def sofa_bytes(tmp_path_factory) -> bytes:
    return write_sofa(tmp_path_factory.mktemp("sofa") / "test.sofa").read_bytes()


def zipped(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def test_dataset_is_pinned_to_one_url_with_a_permissive_license():
    assert hrtf.URL.startswith("https://zenodo.org/records/12092466/") and hrtf.LICENSE == "Apache-2.0"
    assert "D1" in hrtf.URL and hrtf.FILE.startswith("D1_") and "KU 100" in hrtf.DATASET
    assert hrtf.FILE.endswith(".sofa") and "48K" in hrtf.FILE


def test_the_real_download_is_pinned(root, sofa_bytes):
    source = Path(hrtf.__file__).read_text(encoding="utf-8")  # the pinned value, not the autouse fixture's None
    pinned = re.search(r'^SHA256: str \| None = "([0-9a-f]+)"', source, re.M).group(1)
    assert pinned is not None and len(pinned) == 64 and pinned == pinned.lower()
    hrtf.SHA256 = pinned
    with pytest.raises(hrtf.HrtfError, match="SHA-256 mismatch"):
        hrtf.fetch_assets(root, fetch=lambda url: sofa_bytes, say=lambda line: None)
    assert not (root / ".cache" / "immerscore" / "hrtf" / hrtf.FILE).exists()


def test_fetch_extracts_checks_and_prints_the_engines_yaml_line(root, sofa_bytes):
    archive = zipped(
        {"D1/readme.txt": b"x", f"D1/{hrtf.FILE}": sofa_bytes, "D1/D1_44K_16bit_256tap_FIR_SOFA.sofa": b"x"}
    )
    said: list[str] = []
    asked: list[str] = []

    def fetch(url):
        asked.append(url)
        return archive

    path = hrtf.fetch_assets(root, fetch=fetch, say=said.append)
    assert path == root / ".cache" / "immerscore" / "hrtf" / hrtf.FILE and path.read_bytes() == sofa_bytes
    assert asked == [hrtf.URL]
    assert any(f"SHA-256 of the download: {hashlib.sha256(archive).hexdigest()}" in line for line in said)
    assert any("wrote .cache/immerscore/hrtf/" in line and "96 directions" in line for line in said)
    assert not list(path.parent.glob("*.part"))
    # A second run keeps the usable file and downloads nothing.
    assert hrtf.fetch_assets(root, fetch=lambda url: pytest.fail("downloaded again"), say=said.append) == path


def test_a_pinned_hash_is_verified(root, sofa_bytes):
    with pytest.raises(hrtf.HrtfError, match="SHA-256 mismatch"):
        hrtf.fetch_assets(root, sha256="0" * 64, fetch=lambda url: sofa_bytes, say=lambda line: None)
    assert not (root / ".cache" / "immerscore" / "hrtf").exists() or not list(
        (root / ".cache" / "immerscore" / "hrtf").iterdir()
    )
    digest = hashlib.sha256(sofa_bytes).hexdigest()
    path = hrtf.fetch_assets(root, sha256=digest, fetch=lambda url: sofa_bytes, say=lambda line: None)
    assert path.name == hrtf.FILE  # a bare SOFA download is kept under the expected name


def test_member_choice_and_bad_downloads(sofa_bytes):
    assert hrtf.sofa_from_download(zipped({"a/x_48K_y.sofa": sofa_bytes, "a/b.sofa": b"1"}))[0] == "x_48K_y.sofa"
    assert hrtf.sofa_from_download(zipped({"../../evil.sofa": sofa_bytes}))[0] == "evil.sofa"
    with pytest.raises(hrtf.HrtfError, match="neither a SOFA file nor a ZIP"):
        hrtf.sofa_from_download(b"<html>blocked</html>")
    with pytest.raises(hrtf.HrtfError, match="no .sofa file"):
        hrtf.sofa_from_download(zipped({"readme.txt": b"x"}))


def test_an_unusable_file_is_not_kept(root, tmp_path):
    bad = tmp_path / "bad.sofa"
    with h5py.File(bad, "w") as sofa:
        sofa["Data.IR"] = np.zeros((4, 3, 8))
        sofa["SourcePosition"] = np.zeros((4, 3))
        sofa["Data.SamplingRate"] = np.array([48000.0])
    with pytest.raises(hrtf.HrtfError, match="shape"):
        hrtf.fetch_assets(root, fetch=lambda url: bad.read_bytes(), say=lambda line: None)
    assert not list((root / ".cache" / "immerscore" / "hrtf").glob("*"))
    missing = tmp_path / "missing.sofa"
    with h5py.File(missing, "w") as sofa:
        sofa["Data.IR"] = np.zeros((4, 2, 8))
    with pytest.raises(hrtf.HrtfError, match="no SourcePosition, Data.SamplingRate"):
        hrtf.check_sofa(missing)
    with pytest.raises(hrtf.HrtfError, match="does not open with h5py"):
        hrtf.check_sofa(tmp_path / "nothing.sofa")


def test_download_failure_says_what_to_do(root):
    def refuse(url):
        raise OSError("Tunnel connection failed: 403 Forbidden")

    with pytest.raises(hrtf.HrtfError, match="download failed: Tunnel connection failed.*put the .sofa file in"):
        hrtf.fetch_assets(root, fetch=refuse, say=lambda line: None)


def test_doctor_fetch_assets_command(root, sofa_bytes, monkeypatch, capsys):
    monkeypatch.setattr(hrtf, "download", lambda url: sofa_bytes)
    monkeypatch.chdir(root)
    assert main(["doctor", "--fetch-assets"]) == 0
    out = capsys.readouterr().out
    assert f"spatial: {{ mode: hrtf, sofa: .cache/immerscore/hrtf/{hrtf.FILE} }}" in out
    assert "Apache-2.0" in out
    monkeypatch.setattr(hrtf, "download", lambda url: (_ for _ in ()).throw(OSError("offline")))
    shutil.rmtree(root / ".cache")
    assert main(["doctor", "--fetch-assets"]) == 1
    assert "download failed: offline" in capsys.readouterr().out


def test_doctor_reports_the_sofa_file(root, sofa_bytes):
    def sofa_item(config):
        return (
            next(item for item in doctor.run(root) if item.name == "SOFA file")
            if config is None
            else doctor._sofa(root, config)
        )

    # The repository's engines.yaml uses hrtf: without the file, doctor says how to get it.
    item = sofa_item(None)
    assert item.status == "MISSING" and "--fetch-assets" in item.detail
    yaml_file = root / "engines.yaml"
    yaml_file.write_text(re.sub(r"(?m)^spatial: .*$", "spatial: { mode: simple, sofa: null }", yaml_file.read_text()))
    item = sofa_item(None)
    assert item.status == "INFO" and "not downloaded" in item.detail and "'simple' spatializer" in item.detail
    hrtf.fetch_assets(root, fetch=lambda url: sofa_bytes, say=lambda line: None)
    item = sofa_item(None)
    assert item.status == "INFO" and "downloaded but not used" in item.detail and "mode: hrtf" in item.detail
    value = f".cache/immerscore/hrtf/{hrtf.FILE}"
    item = sofa_item({"spatial": {"mode": "hrtf", "sofa": value}})
    assert item.status == "OK" and "96 directions" in item.detail and "used by the hrtf spatializer" in item.detail
    item = sofa_item({"spatial": {"mode": "hrtf", "sofa": "nope.sofa"}})
    assert item.status == "MISSING" and "--fetch-assets" in item.detail
    assert sofa_item({"spatial": {"mode": "simple", "sofa": 3}}).status == "WARN"
