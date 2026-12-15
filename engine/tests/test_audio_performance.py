"""Speed of the audio library on a realistic scene (90 s, 10 sources, simple spatializer).

There is no timeline module yet, so this test mixes the scene by hand with the same steps the
timeline will use: normalize, set the level, place in space, add the room, duck the beds, master,
and render the scene's loop with the scene's master gain.
"""

from __future__ import annotations

import time

import numpy as np
from scipy.signal import butter, sosfilt

from immerscore.audio import ducking, loops, master, rooms, spatial
from immerscore.audio.io import SR, db_to_gain, pad_to

SCENE_S = 90.0
TAIL_S = 1.5
BUDGET_S = 12.0  # "a few seconds" on a laptop; generous so a slow CI machine does not fail


def _band_noise(rng: np.random.Generator, seconds: float, low: float, high: float, channels: int) -> np.ndarray:
    noise = rng.standard_normal((int(seconds * SR), channels))
    return sosfilt(butter(2, [low, high], btype="bandpass", fs=SR, output="sos"), noise, axis=0).astype(np.float32)


def _line(rng: np.random.Generator, seconds: float) -> np.ndarray:
    t = np.arange(int(seconds * SR)) / SR
    envelope = 0.5 * (1 - np.cos(2 * np.pi * 4.5 * t))
    return (_band_noise(rng, seconds, 250, 3500, 1)[:, 0] * envelope)[:, None].astype(np.float32)


def _add(bus: np.ndarray, audio: np.ndarray, start_s: float) -> None:
    start = int(start_s * SR)
    end = min(bus.shape[0], start + audio.shape[0])
    bus[start:end] += audio[: end - start]


def _mix_scene(spatializer: spatial.Spatializer) -> tuple[np.ndarray, np.ndarray, master.MasterReport]:
    rng = np.random.default_rng(7)
    frames = int((SCENE_S + TAIL_S) * SR)
    buses = {name: np.zeros((frames, 2), dtype=np.float32) for name in ("dialogue", "sfx", "ambience", "music")}

    # 1 and 2: beds generated 30 s long, extended over the whole scene.
    rain = master.normalize_asset(_band_noise(rng, 30.0, 60, 6000, 2), "ambience")
    buses["ambience"] += loops.extend_continuous(rain, SCENE_S + TAIL_S) * np.float32(db_to_gain(-20))
    t = np.arange(int(30 * SR)) / SR
    drone = np.stack([np.sin(2 * np.pi * 110 * t), np.sin(2 * np.pi * 110.3 * t)], axis=1).astype(np.float32)
    drone = master.normalize_asset(drone, "music")
    buses["music"] += loops.extend_continuous(drone, SCENE_S + TAIL_S) * np.float32(db_to_gain(-26))

    # 3: a looped SFX (the river) on the left, far, outdoors in the rain.
    river = loops.extend_continuous(master.normalize_asset(_band_noise(rng, 20.0, 80, 3000, 1), "sfx", True), SCENE_S)
    where = spatial.Trajectory.static(spatial.named_position("left-far"))
    placed = spatial.place(river * np.float32(db_to_gain(-12)), where, spatializer)
    _add(buses["sfx"], rooms.apply_room(placed, "outdoor-rain", spatial.reverb_send_db(12.0)), 0.0)

    # 4: a moving SFX (a cart passing from left to right).
    cart = master.normalize_asset(_band_noise(rng, 6.0, 100, 4000, 1), "sfx")
    moving = spatial.Trajectory.moving(spatial.named_position("left-mid"), spatial.named_position("right-mid"), 6.0)
    _add(
        buses["sfx"],
        rooms.apply_room(
            spatial.place(cart * np.float32(db_to_gain(-12)), moving, spatializer),
            "outdoor-rain",
            spatial.reverb_send_db(3.0),
        ),
        30.0,
    )

    # 5: a short one-shot SFX behind, occluded.
    knock = master.normalize_asset(_band_noise(rng, 0.4, 200, 5000, 1), "sfx")
    behind = spatial.Trajectory.static(spatial.named_position("back-right-near"))
    _add(buses["sfx"], rooms.apply_room(spatial.place(knock, behind, spatializer), "room", occluded=True), 45.0)

    # 6 to 10: two narrator lines in the head, three character lines in front.
    cursor = 1.0
    for index in range(5):
        line = master.normalize_asset(_line(rng, 8.0 + index), "line")
        if index < 2:
            audio = spatial.render_head(line)
        else:
            front = spatial.Trajectory.static(spatial.named_position("front-mid"))
            audio = rooms.apply_room(
                spatial.place(line, front, spatializer), "outdoor-rain", spatial.reverb_send_db(3.0)
            )
        _add(buses["dialogue"], audio, cursor)
        cursor += 8.0 + index + 0.35 + 6.0

    beds = ducking.duck(buses["ambience"], buses["dialogue"], ducking.AMBIENCE_DUCK_DB)
    beds += ducking.duck(buses["music"], buses["dialogue"], ducking.MUSIC_DUCK_DB)
    mixed, report = master.master(buses["dialogue"] + buses["sfx"] + beds)

    # The loop: continuous sources only, 23 s rendered, crossfaded to 20 s, with the scene's gain.
    continuous = pad_to(buses["ambience"] + buses["music"], frames)[-23 * SR :]
    loop, _ = master.master(loops.make_seamless_loop(continuous), fixed_gain_db=report.gain_db)
    return mixed, loop, report


def test_a_90_second_scene_with_10_sources_mixes_in_a_few_seconds():
    started = time.perf_counter()
    mixed, loop, report = _mix_scene(spatial.SimpleSpatializer())
    elapsed = time.perf_counter() - started
    print(f"mixed a {SCENE_S:.0f} s scene with 10 sources in {elapsed:.2f} s")
    assert elapsed < BUDGET_S, f"mixing took {elapsed:.1f} s"
    assert mixed.shape == (int((SCENE_S + TAIL_S) * SR), 2)
    assert abs(report.lufs_after + 16.0) <= 0.5 and report.true_peak_dbtp <= -1.0
    assert loop.shape == (20 * SR, 2)
