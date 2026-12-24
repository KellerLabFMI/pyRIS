"""The eye tracker: what it measures, the files, and one recording per opening of the shutter. With simulated devices."""

import copy
import csv
import json
import time

import numpy as np
import pytest

from pyris.drivers.eye_camera.simulated import SimulatedEyeCamera
from pyris.engine.eyetracker import offline
from pyris.engine.eyetracker.engine import EyeTrackerEngine
from pyris.engine.eyetracker.eyefile import EyeWriter, read_eye
from pyris.engine.eyetracker.settings import EYETRACKER, check
from pyris.engine.eyetracker.tracker import Pad, PadTracker, Pupil, PupilTracker

PAD = [10, 170, 76, 64]


def spot(x, y, d, size=(240, 320), eye=40, pupil=160, noise=4, ratio=1.0, seed=0):
    """An evenly bright ellipse of width d and height d * ratio, with soft edges."""
    yy, xx = np.mgrid[:size[0], :size[1]]
    r = np.hypot(xx - x, (yy - y) / ratio)
    image = eye + (pupil - eye) * np.clip(d / 2 - r + 0.5, 0, 1)
    return np.clip(image + np.random.default_rng(seed).normal(0, noise, size), 0, 255).round().astype(np.uint8)


# ---------------------------------------------------------------------- what is measured
@pytest.mark.parametrize("d", [16, 40, 90, 130])
def test_position_and_diameter_of_a_bright_pupil(d):
    p = PupilTracker().find(spot(150.3, 118.6, d))
    assert p.found and abs(p.x - 150.3) < 0.3 and abs(p.y - 118.6) < 0.3 and abs(p.diameter - d) < 0.7


def test_an_oval_pupil_has_two_axes():
    p = PupilTracker().find(spot(150, 120, 48, ratio=2 / 3))
    assert abs(p.long_axis - 48) < 1.5 and abs(p.short_axis - 32) < 1.5


def soft(image, times):
    """Out of focus: the edges become wider with each time."""
    v = image.astype(float)
    for _ in range(times):
        v = (v + sum(np.roll(v, n, axis) for n in (1, -1) for axis in (0, 1))) / 5
    return v


@pytest.mark.parametrize("blur", [1, 50])
def test_fur_that_is_brighter_than_the_pupil(blur):
    """As in recordings of a mouse: bright fur at the side, the pupil an ellipse and not quite in focus."""
    image = soft(spot(165, 137, 78, size=(325, 366), eye=45, pupil=126, ratio=0.8), blur)
    fur = np.random.default_rng(3).uniform(60, 255, (33, 7)).repeat(10, 0).repeat(10, 1)[:325]
    image[:, 296:] = fur[:, :70]
    p = PupilTracker(min_diameter=12, max_diameter=150).find(image.round().astype(np.uint8))
    assert p.found and abs(p.x - 165) < 0.5 and abs(p.y - 137) < 0.5
    assert abs(p.diameter - 78 * 0.8 ** 0.5) < 1.5 and abs(p.short_axis / p.long_axis - 0.8) < 0.03


def test_no_pupil_is_said_and_not_guessed():
    dark = spot(150, 120, 40, pupil=40)
    black = spot(150, 120, 40, eye=100, pupil=30)
    small = spot(150, 120, 6, pupil=250)  # reflection of a lamp
    for image in (dark, black, small):
        p = PupilTracker(min_diameter=12).find(image)
        assert not p.found and p.x != p.x


def test_the_pupil_is_only_looked_for_in_its_region_and_given_in_the_whole_image():
    image = np.maximum(spot(80, 60, 40), spot(230, 170, 40))
    p = PupilTracker(region=(170, 110, 130, 120)).find(image)
    assert abs(p.x - 230) < 0.3 and abs(p.y - 170) < 0.3


def test_the_simulated_eye_is_followed_through_blinks():
    cfg = copy.deepcopy(EYETRACKER)
    cfg["simulation"]["laser_always"] = True
    camera, pupils, pads = SimulatedEyeCamera(cfg), PupilTracker(), PadTracker(PAD)
    camera.open()
    errors = []
    for n in range(0, 300):
        image = camera.draw(n, True)
        if n == 0:
            pads.set_reference(image)
        p = pupils.find(image)
        pads.find(image)
        if p.found:
            truth = camera.truth(n)
            errors.append((p.x - truth["x"], p.y - truth["y"], p.diameter - truth["diameter"]))
    assert len(errors) > 280
    assert np.abs(np.median(errors, axis=0)).max() < 0.2 and np.std(errors, axis=0).max() < 0.5


def test_the_whisker_pad_is_followed():
    rng = np.random.default_rng(1)
    from numpy.lib.stride_tricks import sliding_window_view
    skin = sliding_window_view(rng.uniform(0, 255, (264, 344)), (5, 5)).mean((2, 3)).round().astype(np.uint8)
    pads = PadTracker(PAD)
    pads.set_reference(skin[10:250, 10:330])
    zero = pads.find(skin[10:250, 10:330])
    moved = pads.find(skin[7:247, 14:334])  # 4 px to the left, 3 px down
    assert abs(moved.x - zero.x + 4) < 0.1 and abs(moved.y - zero.y - 3) < 0.1
    assert zero.motion != zero.motion or zero.motion == 0
    assert moved.motion > 1


# ---------------------------------------------------------------------- files
def test_eye_file_has_the_format_of_the_labview_program(tmp_path):
    image = np.arange(12, dtype=np.uint8).reshape(3, 4)
    w = EyeWriter(tmp_path / "a.eye")
    w.write(image, 1.5, 1001.5, Pupil(12.0, 11.0, 8.0, 8.0, 8.0, 200.0, 1.0), Pad(30.0, 40.0, 1.0, 0.0), origin=(10, 10))
    w.write(image + 1, 34.5, 1034.5, Pupil(), Pad())
    w.close()
    raw = (tmp_path / "a.eye").read_bytes()
    assert len(raw) == 2 * (72 + 12)
    assert np.frombuffer(raw[:72], "<f8").tolist() == [1.5, 1001.5, 30, 40, 4, 3, 2, 1, 4]
    assert list(raw[72:84]) == list(range(12))  # along x first
    meta, images = read_eye(tmp_path / "a.eye")
    assert meta[1].tolist() == [34.5, 1034.5, -1, -1, 4, 3, -1, -1, -1] and (images[1] == image + 1).all()
    with pytest.raises(FileExistsError):
        EyeWriter(tmp_path / "a.eye")


def test_settings_that_cannot_be_used():
    for section, key, value in (("tracker", "min_diameter", 200), ("save", "images", "none"), ("regions", "pad", [0, 0, 3, 3])):
        cfg = copy.deepcopy(EYETRACKER)
        cfg[section][key] = value
        with pytest.raises(ValueError):
            check(cfg)


# ---------------------------------------------------------------------- engine
@pytest.fixture
def make(tmp_path):
    made = []

    def make(first_s=0.4, high_s=1.0, period_s=2.5, regions=None, save=None, **simulation):
        cfg = copy.deepcopy(EYETRACKER)
        cfg.update(save_folder=str(tmp_path / "data"), test_stack_id_folder=str(tmp_path / "ids"), min_free_disk_gb=0,
                   _path=str(tmp_path / "rig.yaml"))
        cfg["simulation"].update(first_s=first_s, high_s=high_s, period_s=period_s, **simulation)
        cfg["regions"].update(regions or {})
        cfg["save"].update(save or {})
        e = EyeTrackerEngine(cfg)
        made.append(e)
        e.wait_ready()
        return e
    yield make
    for e in made:
        e.shutdown()


def until(done, seconds=15):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "took too long"
        time.sleep(0.005)


def lines(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def test_one_file_per_opening_of_the_shutter(make, tmp_path):
    e = make(regions={"pad": PAD, "image": [60, 20, 200, 180]})
    e.listen()
    until(lambda: e.state == "recording")
    with pytest.raises(RuntimeError, match="during a recording"):
        e.set_region("pupil", [0, 0, 100, 100])
    until(lambda: len(e.recordings) == 2)
    assert e.shutdown().failed == []
    assert [r["base"] for r in e.recordings] == ["S1-T1", "S1-T2"] and not any(r["problems"] for r in e.recordings)
    assert sorted(p.name for p in (tmp_path / "data").iterdir()) == \
        [f"S1-T{n}{end}" for n in (1, 2) for end in (".eye", "_eye.csv", "_eye.json")]
    meta, images = read_eye(tmp_path / "data" / "S1-T1.eye")
    rows = lines(tmp_path / "data" / "S1-T1_eye.csv")
    about = json.loads((tmp_path / "data" / "S1-T1_eye.json").read_text())
    assert images.shape[1:] == (180, 200)
    assert len(images) == len(rows) == about["images"] == e.recordings[0]["images"]
    assert 28 <= len(images) <= 31  # 1 s at 30 images per second
    assert 0 <= meta[0, 0] < 60 and meta[-1, 0] < 1020 and (np.diff(meta[:, 1]) > 0).all()
    # the pupil: in the saved image in the .eye file, in the camera image in the .csv file
    assert float(rows[5]["pupil_x"]) == pytest.approx(meta[5, 6] + 60, abs=0.001)
    assert float(rows[5]["pupil_diameter"]) == pytest.approx(2 * meta[5, 8], abs=0.001)
    assert about["stack_id"] == 1 and about["images_with_pupil"] == len(rows) and about["images_lost"] == 0


def test_lost_images_are_counted_and_told(make, tmp_path):
    e = make(lose_frames=[25, 26])  # within the recording, which starts after 0.4 s
    e.listen()
    until(lambda: e.recordings)
    e.shutdown()
    assert "2 images were lost" in e.recordings[0]["problems"][0]
    assert any(level == "ERROR" and "2 images were lost" in text for _, level, text in e.log)
    numbers = [int(r["image"]) for r in lines(tmp_path / "data" / "S1-T1_eye.csv")]
    assert sorted(np.diff(numbers))[-2:] == [1, 3]


def test_only_values_with_an_image_now_and_then(make, tmp_path):
    e = make(save={"images": "check", "check_every_s": 0.5})
    e.listen()
    until(lambda: e.recordings)
    e.shutdown()
    rows = lines(tmp_path / "data" / "S1-T1_eye.csv")
    meta, images = read_eye(tmp_path / "data" / "S1-T1.eye")
    saved = [r for r in rows if r["saved_image"] == "1"]
    assert len(rows) >= 28 and len(images) == len(saved) == 2
    assert [float(r["ms"]) for r in saved] == pytest.approx(meta[:, 0], abs=0.001)


def test_an_older_file_is_never_overwritten(make, tmp_path):
    (tmp_path / "data").mkdir()
    old = tmp_path / "data" / "S1-T1_eye.csv"
    old.write_text("old")
    e = make()
    e.listen()
    until(lambda: e.recordings)
    e.shutdown()
    r = e.recordings[0]
    assert old.read_text() == "old" and r["base"].startswith("eye_") and "already" in r["problems"][0]
    assert (tmp_path / "data" / f"{r['base']}.eye").exists()


def test_stop_keeps_what_was_recorded(make, tmp_path):
    e = make(high_s=30, period_s=60)
    e.listen()
    until(lambda: (e.current() or (0, 0))[1] > 10)
    e.stop()
    until(lambda: e.recordings)
    assert e.state == "idle" and "before the signal went low" in e.recordings[0]["problems"][0]
    assert len(read_eye(tmp_path / "data" / "S1-T1.eye")[1]) == e.recordings[0]["images"] > 10


@pytest.mark.parametrize("part", ["camera", "trigger"])
def test_a_device_that_fails_ends_listening_and_is_told(make, monkeypatch, part):
    e = make(high_s=30, period_s=60)
    e.listen()
    until(lambda: (e.current() or (0, 0))[1] > 5)

    def fails(*_):
        raise RuntimeError("cable out")
    monkeypatch.setattr(getattr(e, part), "read", fails)
    until(lambda: e.recordings and not e.listening)
    assert any(level == "ERROR" and "cable out" in text for _, level, text in e.log)
    assert e.recordings[0]["images"] > 5


def test_images_are_saved_also_if_the_tracker_fails(make, monkeypatch, tmp_path):
    def fails(*_):
        raise ZeroDivisionError("tracker")
    monkeypatch.setattr(PupilTracker, "find", fails)
    e = make()
    e.listen()
    until(lambda: e.recordings)
    e.shutdown()
    assert len(read_eye(tmp_path / "data" / "S1-T1.eye")[1]) >= 28
    assert sum("cannot be followed" in text for _, _, text in e.log) == 1
    assert e.recordings[0]["found"] == 0


def test_without_a_stack_id_the_recording_is_kept_under_another_name(make, monkeypatch):
    e = make()
    monkeypatch.setattr(e.trigger, "leader", lambda: None)
    e.listen()
    until(lambda: e.recordings)
    assert e.recordings[0]["base"].startswith("eye_") and "no stack ID" in e.recordings[0]["problems"][0]


def test_a_signal_that_was_not_watched_for_a_moment_gives_no_second_number():
    from pyris.engine.auxrec.follower import Follower
    told = {"now": None}
    f = Follower(lambda: told["now"])
    f.restart()
    f.look_before()
    told["now"] = {"stack_ids": [5, 6, 7], "recording": "S1-T5", "written": "x"}
    first = f.rise(False, True)
    assert first.done.wait(10) and first.number == 5
    first.fell.set()
    f.may_have_missed("the computer was busy")
    second = f.rise(True, True)
    second.fell.set()
    assert second.done.wait(10) and second.number is None and "busy" in second.why


# ---------------------------------------------------------------------- recorded files, cameras
def test_recorded_files_are_measured_again(tmp_path, capsys):
    w = EyeWriter(tmp_path / "S1-T9.eye")
    for n in range(12):
        w.write(spot(150 + n, 120, 40, seed=n), 33.0 * n, 1000 + 33.0 * n, Pupil(), Pad())
    w.close()
    before = (tmp_path / "S1-T9.eye").read_bytes()
    offline.main([str(tmp_path / "S1-T9.eye")])
    rows = lines(tmp_path / "S1-T9_eye_tracked.csv")
    assert "12 images, pupil found in 12" in capsys.readouterr().out
    assert [float(r["pupil_x"]) for r in rows] == pytest.approx(np.arange(150, 162), abs=0.3)
    assert (tmp_path / "S1-T9.eye").read_bytes() == before


def test_the_real_camera_without_its_driver_is_an_error():
    from pyris.drivers.eye_camera.imaqdx import ImaqdxCamera
    cfg = copy.deepcopy(EYETRACKER)
    with pytest.raises(RuntimeError, match="No camera is named"):
        ImaqdxCamera(cfg).open()


def test_kinds_of_images_of_the_real_camera():
    from pyris.drivers.eye_camera.imaqdx import ImaqdxCamera
    c = ImaqdxCamera(copy.deepcopy(EYETRACKER))
    c.width, c.height = 4, 2
    gray = np.arange(8, dtype=np.uint8)
    pairs = np.stack([gray, np.full(8, 128, np.uint8)], axis=1)
    for name, data in (("Mono 8", gray), ("YUY2", pairs.ravel()), ("UYVY", pairs[:, ::-1].ravel())):
        c._format = name
        assert (c._gray(data) == gray.reshape(2, 4)).all()
    c._format = "Mono 16"
    with pytest.raises(RuntimeError, match="cannot be used"):
        c._gray(np.zeros(16, np.uint8))
