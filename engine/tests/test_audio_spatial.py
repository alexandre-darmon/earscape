"""Positions, trajectories, spatializers and distance (PRD 11.6, 13.5.2 and 13.5.3).

The left/right test of PRD 13.5.2 runs with the simple spatializer and with the HRTF spatializer on a
tiny SOFA file written here. That file follows the SOFA convention (azimuth counter-clockwise,
positive to the left; receiver 0 is the left ear), so the test also checks the conversion.
"""

from __future__ import annotations

import math
from pathlib import Path

import h5py
import numpy as np
import pytest

from immerscore.audio import spatial as sp
from immerscore.audio.io import SR

SIDES = {
    "front-left": "left",
    "left": "left",
    "back-left": "left",
    "front-right": "right",
    "right": "right",
    "back-right": "right",
}
DISTANCES = ["near", "mid", "far"]
SOFA_RATE = 44_100
SOFA_TAPS = 64


def write_sofa(path: Path, swap_receivers: bool = False) -> Path:
    """A synthetic SOFA file: one impulse per ear and direction.

    Directions every 15 degrees of SOFA azimuth (counter-clockwise, positive to the left) at four
    elevations. The ear on the source's side gets the higher level and the other ear a delay, as a
    head would do. With `swap_receivers`, the right ear is stored first and ReceiverPosition says so.
    """
    positions = np.array([[az, el, 1.2] for el in (-45.0, 0.0, 30.0, 60.0) for az in np.arange(0.0, 360.0, 15.0)])
    irs = np.zeros((positions.shape[0], 2, SOFA_TAPS))
    for index, (az, el, _) in enumerate(positions):
        toward_left = math.sin(math.radians(az)) * math.cos(math.radians(el))  # SOFA: positive az is left
        irs[index, 0, 2 + round(max(0.0, -toward_left) * 28)] = 0.5 * (1 + 0.8 * toward_left)  # left ear
        irs[index, 1, 2 + round(max(0.0, toward_left) * 28)] = 0.5 * (1 - 0.8 * toward_left)  # right ear
    receivers = np.array([[0.0, 0.09, 0.0], [0.0, -0.09, 0.0]])  # SOFA: y positive is the left ear
    if swap_receivers:
        irs, receivers = irs[:, ::-1, :], receivers[::-1]
    with h5py.File(path, "w") as sofa:
        sofa.attrs["Conventions"] = "SOFA"
        sofa.attrs["SOFAConventions"] = "SimpleFreeFieldHRIR"
        sofa["Data.IR"] = irs
        source = sofa.create_dataset("SourcePosition", data=positions)
        source.attrs["Type"] = "spherical"
        source.attrs["Units"] = "degree, degree, metre"
        sofa["Data.SamplingRate"] = np.array([float(SOFA_RATE)])
        sofa["ReceiverPosition"] = receivers
    return path


@pytest.fixture(scope="module")
def sofa_path(tmp_path_factory) -> Path:
    return write_sofa(tmp_path_factory.mktemp("sofa") / "tiny.sofa")


@pytest.fixture(scope="module", params=["simple", "hrtf"])
def spatializer(request, sofa_path):
    return sp.SimpleSpatializer() if request.param == "simple" else sp.HrtfSpatializer(sofa_path)


def _noise(seconds: float = 0.5, seed: int = 0) -> np.ndarray:
    return (np.random.default_rng(seed).standard_normal((int(seconds * SR), 1)) * 0.1).astype(np.float32)


def _sine(seconds: float, freq: float = 440.0, amplitude: float = 0.5) -> np.ndarray:
    t = np.arange(int(seconds * SR)) / SR
    return (amplitude * np.sin(2 * np.pi * freq * t))[:, None].astype(np.float32)


def _left_minus_right_db(stereo: np.ndarray) -> float:
    left, right = float(np.sum(stereo[:, 0] ** 2)), float(np.sum(stereo[:, 1] ** 2))
    return 10 * math.log10(left / right)


# --- Azimuth convention -------------------------------------------------------------------------


def test_sofa_azimuth_conversion():
    assert sp.sofa_to_az(90.0) == -90.0  # SOFA 90 is the listener's left
    assert sp.sofa_to_az(270.0) == 90.0
    assert sp.sofa_to_az(0.0) == 0.0
    assert sp.sofa_to_az(45.0) == -45.0
    assert sp.sofa_to_az(-90.0) == 90.0  # some files use -180..180
    assert abs(sp.sofa_to_az(180.0)) == 180.0
    assert sp.az_to_sofa(-90.0) == 90.0
    assert sp.az_to_sofa(90.0) == 270.0
    assert sp.az_to_sofa(0.0) == 0.0
    azimuths = np.arange(-180.0, 180.0, 7.5)
    np.testing.assert_allclose(sp.sofa_to_az(sp.az_to_sofa(azimuths)), azimuths)


def test_hrtf_lookup_uses_the_converted_azimuth(sofa_path):
    hrtf = sp.HrtfSpatializer(sofa_path)
    index = hrtf.nearest(np.array([-90.0]), np.array([0.0]))[0]  # partition: left
    with h5py.File(sofa_path) as sofa:
        assert tuple(sofa["SourcePosition"][index][:2]) == (90.0, 0.0)  # SOFA: left
    assert hrtf.irs.shape[2] == round(SOFA_TAPS * SR / SOFA_RATE)  # resampled to 48 kHz
    front = hrtf.nearest(np.array([0.0]), np.array([0.0]))[0]
    assert float(np.sum(hrtf.irs[front] ** 2)) == pytest.approx(1.0)  # a source in front keeps its power


def test_receiver_order_follows_receiver_position(tmp_path):
    hrtf = sp.HrtfSpatializer(write_sofa(tmp_path / "swapped.sofa", swap_receivers=True))
    out = hrtf.render(_noise(), sp.Trajectory.static(sp.named_position("left-mid")))
    assert _left_minus_right_db(out) > 3.0


# --- Positions and trajectories -----------------------------------------------------------------


def test_named_and_numeric_positions():
    left_far = sp.named_position("left-far")
    assert (left_far.az, left_far.el, left_far.dist) == (-90.0, 0.0, 12.0)
    assert sp.named_position("above-near").el == 60.0
    assert sp.named_position("back-right-near").az == 135.0
    with pytest.raises(ValueError):
        sp.named_position("left")
    assert sp.make_position().az == 0.0 and sp.make_position().dist == 3.0  # front-mid
    numeric = sp.make_position("left-far", az=30.0, dist=0.2)
    assert (numeric.az, numeric.el, numeric.dist) == (30.0, 0.0, 0.5)  # numeric overrides, dist >= 0.5
    assert sp.make_position(az=270.0).az == -90.0


def test_trajectory_takes_the_shortest_arc():
    behind = sp.Trajectory.moving(sp.named_position("back-left-mid"), sp.named_position("back-right-mid"), 2.0)
    az, _, _ = behind.at([0.0, 1.0, 2.0])
    assert az[0] == -135.0 and abs(az[1]) == 180.0 and az[2] == 135.0  # passes behind, not in front
    across = sp.Trajectory.moving(sp.named_position("left-near"), sp.named_position("right-far"), 2.0, at=1.0)
    az, el, dist = across.at([0.0, 1.0, 2.0, 3.0, 9.0])
    np.testing.assert_allclose(az, [-90.0, -90.0, 0.0, 90.0, 90.0])  # a tie passes in front
    np.testing.assert_allclose(dist, [1.0, 1.0, 6.5, 12.0, 12.0])  # linear
    np.testing.assert_allclose(el, 0.0)
    rising = sp.Trajectory.moving(sp.make_position(az=0.0, el=0.0), sp.make_position(az=0.0, el=60.0), 1.0)
    assert rising.at([0.5])[1][0] == pytest.approx(30.0)


def test_trajectory_moves_chain():
    path = sp.Trajectory.static(sp.named_position("left-mid")).then(sp.named_position("front-mid"), 1.0, 1.0)
    path = path.then(sp.named_position("right-mid"), 3.0, 0.0)  # a jump
    az, _, _ = path.at([0.5, 1.5, 2.5, 3.0, 4.0])
    np.testing.assert_allclose(az, [-90.0, -45.0, 0.0, 90.0, 90.0])
    assert not path.is_static
    assert sp.Trajectory.static(sp.named_position("left-mid")).is_static
    same = sp.Trajectory.moving(sp.named_position("left-mid"), sp.named_position("left-mid"), 1.0)
    assert same.is_static


# --- Left and right (PRD 13.5.2) ----------------------------------------------------------------


@pytest.mark.parametrize("distance", DISTANCES)
@pytest.mark.parametrize("direction", sorted(SIDES))
def test_left_right(spatializer, direction, distance):
    position = sp.named_position(f"{direction}-{distance}")
    out = sp.place(_noise(), sp.Trajectory.static(position), spatializer)
    assert out.shape == (int(0.5 * SR), 2) and out.dtype == np.float32
    difference = _left_minus_right_db(out)
    if SIDES[direction] == "left":
        assert difference > 3.0, f"{spatializer.name}: {direction}-{distance} is not on the left ({difference:.1f} dB)"
    else:
        assert difference < -3.0, (
            f"{spatializer.name}: {direction}-{distance} is not on the right ({difference:.1f} dB)"
        )


@pytest.mark.parametrize("direction", ["front", "back", "above", "below"])
def test_median_plane_is_balanced(spatializer, direction):
    out = spatializer.render(_noise(), sp.Trajectory.static(sp.named_position(f"{direction}-mid")))
    assert abs(_left_minus_right_db(out)) < 0.5


def test_simple_spatializer_delays_the_far_ear():
    impulse = np.zeros((SR // 10, 1), dtype=np.float32)
    impulse[100] = 1.0
    out = sp.SimpleSpatializer().render(impulse, sp.Trajectory.static(sp.named_position("right-near")))
    delay_ms = (np.argmax(np.abs(out[:, 0])) - np.argmax(np.abs(out[:, 1]))) / SR * 1000
    # 0.66 ms of interaural time difference, plus about 0.1 ms from the head-shadow filter.
    assert 0.6 <= delay_ms <= 0.85
    assert sp.itd_seconds(90.0) == pytest.approx(0.000656, abs=2e-6)
    assert sp.itd_seconds(-90.0) == sp.itd_seconds(90.0) and sp.itd_seconds(0.0) == 0.0
    assert sp.itd_seconds(135.0) == pytest.approx(sp.itd_seconds(45.0))  # back folds onto the side
    assert np.max(sp.itd_seconds(np.arange(-180.0, 180.0, 5.0))) <= 0.00066


# --- Moving sources -----------------------------------------------------------------------------

MOVES = [
    ("left-mid", "right-mid"),
    ("back-left-near", "back-right-far"),
    ("front-right-near", "left-far"),
]


@pytest.mark.parametrize(("start", "end"), MOVES)
def test_moving_source_does_not_click(spatializer, start, end):
    tone = _sine(3.0)
    moving = sp.place(
        tone, sp.Trajectory.moving(sp.named_position(start), sp.named_position(end), 2.0, at=0.5), spatializer
    )
    largest_static = max(
        np.abs(np.diff(sp.place(tone, sp.Trajectory.static(sp.named_position(name)), spatializer), axis=0)).max()
        for name in (start, end, "front-near")
    )
    # A click is a jump between two samples larger than the tone itself ever makes.
    assert np.abs(np.diff(moving, axis=0)).max() <= 1.05 * largest_static


def test_hrtf_crossfade_of_constant_direction_equals_one_convolution(sofa_path):
    hrtf = sp.HrtfSpatializer(sofa_path)
    source = _noise(1.0, seed=3)
    still = sp.Trajectory.static(sp.named_position("front-left-mid"))
    np.testing.assert_allclose(
        hrtf._render_moving(source[:, 0].astype(np.float64), still), hrtf.render(source, still), atol=1e-5
    )


# --- Head sources, distance and configuration ---------------------------------------------------


def test_head_sources_are_centred_and_dry():
    source = _noise()
    out = sp.render_head(source)
    np.testing.assert_allclose(out[:, 0], out[:, 1])
    np.testing.assert_allclose(out[:, 0], source[:, 0] * math.sqrt(0.5), rtol=1e-6)


def test_distance_laws():
    assert sp.distance_gain_db(0.5) == 0.0 and sp.distance_gain_db(1.0) == 0.0
    assert sp.distance_gain_db(10.0) == pytest.approx(-10.0)
    assert sp.distance_gain_db(12.0) == pytest.approx(-10.79, abs=0.01)
    assert sp.distance_gain_db(100.0) == -15.0
    assert sp.air_absorption_hz(1.0) == pytest.approx(18_000.0) and sp.air_absorption_hz(0.5) == pytest.approx(18_000.0)
    assert sp.air_absorption_hz(12.0) == pytest.approx(5_000.0) and sp.air_absorption_hz(40.0) == pytest.approx(5_000.0)
    assert sp.air_absorption_hz(math.sqrt(12.0)) == pytest.approx(math.sqrt(18_000.0 * 5_000.0))  # log scale
    assert sp.reverb_send_db(1.0) == 0.0 and sp.reverb_send_db(12.0) == pytest.approx(9.0)
    assert sp.reverb_send_db(math.sqrt(12.0)) == pytest.approx(4.5)
    np.testing.assert_allclose(sp.distance_gain_db(np.array([1.0, 10.0])), [0.0, -10.0])


def test_apply_distance_lowers_level_and_treble():
    tone = _sine(1.0, freq=200.0)
    near = sp.apply_distance(tone, sp.Trajectory.static(sp.named_position("front-near")))
    far = sp.apply_distance(tone, sp.Trajectory.static(sp.named_position("front-far")))
    level = 10 * math.log10(np.sum(far[SR // 10 :] ** 2) / np.sum(near[SR // 10 :] ** 2))
    assert level == pytest.approx(-10.79, abs=0.2)
    hiss = _noise(1.0)
    treble_near = sp.apply_distance(hiss, sp.Trajectory.static(sp.make_position(dist=1.0)))
    treble_far = sp.apply_distance(hiss, sp.Trajectory.static(sp.make_position(dist=1.0 * 12)))
    assert np.sum(treble_far**2) < np.sum(treble_near**2) * db(-10.79 - 1.0)


def db(value: float) -> float:
    return 10 ** (value / 10)


def test_apply_distance_for_a_moving_source_is_smooth():
    tone = _sine(3.0, freq=300.0)
    away = sp.apply_distance(
        tone, sp.Trajectory.moving(sp.named_position("front-near"), sp.named_position("front-far"), 2.0, at=0.5)
    )
    envelope = [np.abs(away[i : i + SR // 4]).max() for i in range(0, 3 * SR, SR // 4)]
    assert envelope[0] > envelope[-1] * 3  # about -10.8 dB at the end
    near = sp.apply_distance(tone, sp.Trajectory.static(sp.named_position("front-near")))
    assert np.abs(np.diff(away[:, 0])).max() <= np.abs(np.diff(near[:, 0])).max() * 1.01


def test_spatializer_from_config(tmp_path, sofa_path):
    assert isinstance(
        sp.spatializer_from_config({"spatial": {"mode": "simple", "sofa": None}}, tmp_path), sp.SimpleSpatializer
    )
    assert isinstance(sp.spatializer_from_config({}, tmp_path), sp.SimpleSpatializer)
    relative = {"spatial": {"mode": "hrtf", "sofa": sofa_path.name}}
    assert isinstance(sp.spatializer_from_config(relative, sofa_path.parent), sp.HrtfSpatializer)
    missing = {"spatial": {"mode": "hrtf", "sofa": ".cache/hrtf/missing.sofa"}}
    with pytest.warns(UserWarning, match="using the simple spatializer"):
        assert isinstance(sp.spatializer_from_config(missing, tmp_path), sp.SimpleSpatializer)
    messages: list[str] = []
    unset = {"spatial": {"mode": "hrtf", "sofa": None}}
    assert isinstance(sp.spatializer_from_config(unset, tmp_path, messages.append), sp.SimpleSpatializer)
    assert len(messages) == 1 and "\u2014" not in messages[0]
    with pytest.raises(ValueError, match="spatial.mode"):
        sp.spatializer_from_config({"spatial": {"mode": "ambisonic"}}, tmp_path)


def test_repository_engines_yaml_gives_a_spatializer():
    import yaml

    root = Path(__file__).resolve().parents[2]
    config = yaml.safe_load((root / "engines.yaml").read_text(encoding="utf-8"))
    assert sp.spatializer_from_config(config, root).name in ("simple", "hrtf")
