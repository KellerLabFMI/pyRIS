"""The widefield engine: what it does when a recording does not go as planned, and that the files hold the images they should."""

import copy
import csv
import json
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from pyris.engine.calibration import GalvoCalibration, fit_map
from pyris.engine.config import load_config
from pyris.engine.engine import Engine
from pyris.engine.opto import OptoTarget, StimEvent
from pyris.engine.widfile import WidReader, decode_pco_timestamp, read_wii


@pytest.fixture
def make(tmp_path):
    engines = []

    def start(change=lambda cfg: None):
        cfg = load_config(str(tmp_path / "none.yaml"))
        cfg.update(min_free_disk_gb=0, **{k: str(tmp_path / k) for k in ("save_folder", "test_stack_id_folder", "lost_frames_folder", "records_folder")})
        cfg["calibration"]["file"] = str(tmp_path / "calibration.yaml")
        cfg["acquisition"].update(roi=[896, 960, 256, 128], exposure_ms=5.0)
        cfg["storage"].update(online_compression=False, save_details=True, limit_file=True)
        change(cfg)
        e = Engine(cfg)
        engines.append(e)
        e.wait_ready()
        return e
    yield start
    for e in engines:
        e.shutdown()


def poll(e, until, seconds=30):
    end = time.monotonic() + seconds
    while not until():
        assert time.monotonic() < end, e.log[-8:]
        e.poll()
        time.sleep(0.01)


def said(e, words, level=None):
    return [text for _, lv, text in e.log if words in text and level in (None, lv)]


def numbers(path):
    """The image number that the camera wrote into each frame of a file."""
    r = WidReader(path)
    return [decode_pco_timestamp(r.frame(i))["counter"] for i in range(len(r))]


# ------------------------------------------------------------------ what is in the files
def short_files(cfg):
    cfg["storage"]["max_file_min"] = 1 / 60


def test_each_image_is_in_the_file_of_its_channel_and_in_its_place(make):
    def one_camera(cfg):
        short_files(cfg)
        cfg["acquisition"].update(channel_mode="multiplexed", mode="minimal_crosstalk")
    e = make(one_camera)
    got = e.start_recording(duration_s=2.5)
    chans, job = [dict(c) for c in e.channels], e.job
    result = e.wait_idle(60)
    assert result["problems"] == [] and len(chans) == 2 and len({c["camera"] for c in chans}) == 1
    parts = [p["names"] for p in job["parts"]]
    assert len(parts) == got["files"] == 3
    for k, c in enumerate(chans):
        every = [n for names in parts for n in numbers(names[f"wid{c['channel']}"])]
        assert every == list(range(k + 1, 2 * got["frames"] + 1, 2)), c["suffix"]  # the camera's images in turn
    lit = [WidReader(parts[0][f"wid{c['channel']}"]).frame(3)[2:].mean() for c in chans]
    assert min(lit) > 110  # its LED was on: without light there are only the 100 counts of the camera


def test_the_details_beside_the_images_agree_with_them(make):
    e = make(short_files)
    got = e.start_recording(duration_s=2.5, notes="a note")
    job = e.job
    e.wait_idle(60)
    fps, first, stacks = job["schedule"].fps, 0, [p["stack"] for p in job["parts"]]
    assert stacks == list(range(got["stack"], got["stack"] + 3))
    for i, part in enumerate(job["parts"]):
        meta = json.loads(part["names"]["json"].read_text(encoding="utf-8"))
        frames = len(WidReader(part["names"]["wid0"]))
        assert (meta["stack_id"], meta["frames_per_channel"], meta["notes"]) == (stacks[i], frames, "a note")
        rec = meta["recording"]
        began = time.mktime(time.strptime(meta["started"], "%Y-%m-%d %H:%M:%S"))
        assert began == pytest.approx(job["t_start"] + first / fps, abs=1.01)
        assert (rec["file"], rec["of"], rec["first_stack_id"], rec["first_frame"]) == (i + 1, 3, stacks[0], first)
        assert rec["start_s"] == pytest.approx(first / fps, rel=1e-3) and meta["duration_s"] == pytest.approx(frames / fps)
        wii = read_wii(part["names"]["wii0"])
        assert (int(wii["Frames_saved"]), int(wii["Frames_planned"]), int(wii["StackID"])) == (frames, frames, stacks[i])
        assert wii["File_of_recording"] == f"{i + 1} of 3" and int(wii["First_frame_in_recording"]) == first
        assert (int(wii["ROI_x0"]), int(wii["ROI_sensor_width"]), int(wii["Frame_line_length"])) == (896, 256, 256)
        assert float(wii["FrameRate"]) == pytest.approx(fps, rel=1e-4)
        first += frames
    assert first == got["frames"]


# ------------------------------------------------------------------ a file that is not good enough
def test_too_many_lost_images_end_the_recording_with_the_file(make):
    def losing(cfg):
        short_files(cfg)
        cfg["simulation"]["lose_frames"] = [5, 6, 7]
    e = make(losing)
    e.cfg["storage"]["max_lost_percent"] = 1.0
    e.start_recording(duration_s=20)
    result = e.wait_idle(40)
    assert any("Recording stopped after" in p and "lost 3 frames" in p for p in result["problems"]), result["problems"]
    assert result["cameras"]["camera0"]["received"] < result["frames_planned"] and said(e, "Recording stopped after", "ERROR")


def test_few_lost_images_do_not(make):
    def losing(cfg):
        short_files(cfg)
        cfg["simulation"]["lose_frames"] = [5]
        cfg["storage"]["max_lost_percent"] = 50.0
    e = make(losing)
    e.start_recording(duration_s=2.5)
    job = e.job
    result = e.wait_idle(40)
    assert len(result["files"]) == 3 and not said(e, "Recording stopped after")
    seen = [n for p in job["parts"] for n in numbers(p["names"]["wid0"])]
    assert 5 not in seen and seen == sorted(seen) and list(result["lost_in"]) == [result["files"][0]]  # told for the file that lost it


def test_details_that_cannot_be_saved_do_not_end_the_recording(make):
    e = make(short_files)
    e.start_recording(duration_s=3)
    job = e.job
    job["parts"][0]["names"]["json"].mkdir()  # its details cannot be written
    result = e.wait_idle(40)
    assert any("details could not be saved" in p for p in result["problems"]) and said(e, "the recording goes on", "WARN") and not said(e, "Recording stopped after")
    assert result["cameras"]["camera0"]["received"] == result["frames_planned"]
    first, *others = [bool(p["saved"]) for p in job["parts"]]
    assert not first and len(others) >= 2 and all(others)
    assert e.state == "idle" and e.start_recording(duration_s=0.5) and e.wait_idle(40)["problems"] == []


def test_files_that_are_finished_can_be_looked_at_while_it_records(make):
    e = make(short_files)
    e.READING_MAX_WAITING = float("inf")  # a slow disk would hold it as long as it is slow; that has a test of its own
    e.start_recording(duration_s=120)  # until it is stopped below, also on a slow computer
    assert e.finished_files() == [] and e._playback_waits()  # none is complete yet
    poll(e, lambda: len(e.finished_files()) >= 2)
    newest, first = e.finished_files()[-2:]
    assert [first["base"], newest["base"]] == [p["names"]["base"] for p in e.job["parts"][:2]]
    assert set(first["channels"]) == {c["suffix"] for c in e.channels} and Path(first["meta"]).exists()
    assert all(Path(f).exists() for f in first["channels"].values())
    poll(e, lambda: not e._playback_waits())
    e.cam_progress[0]["time"] -= 5  # a camera that says nothing any more: nobody may use its disk
    assert e._playback_waits()
    e.stop()
    assert e._playback_waits()
    e.wait_idle(40)
    assert e.finished_files() == [] and not e._playback_waits()


# ------------------------------------------------------------------ a next file that came too late (cameras as in recorder.py: "part_kept")
def running(parts, units, **more):
    return {"kind": "record", "cams": [0], "failed": set(), "parts": parts, "units": units, "per_file": 10, "n_frames": 30, "n_files": 3,
            "numbers": [p["stack"] for p in parts], "wanted": 1.0, "led": None, **more}


def part(unit, stack, started=True):
    return {"index": unit, "unit": unit, "stack": stack, "names": {"base": f"S{stack}"}, "frames": 10, "started": started}


@pytest.fixture
def quiet(make, monkeypatch):
    """An engine whose cameras are not told anything."""
    e = make()
    e.told = []
    monkeypatch.setattr(e, "cam_cmd", [SimpleNamespace(put=lambda x, c=c: e.told.append((c, x))) for c in range(e.n_cams)])
    monkeypatch.setattr(e, "_part_specs", lambda job, p: {c: {"outputs": [p["stack"]]} for c in job["cams"]})
    monkeypatch.setattr(e, "_tell_numbers", lambda *a: None)
    yield e
    monkeypatch.undo()


def test_a_next_file_that_came_too_late_is_taken_back(quiet):
    job = running([part(0, 7), part(1, 8, started=False)], 2)
    quiet._part_kept(job, 0, {"unit": 1})
    assert [p["stack"] for p in job["parts"]] == [7] and job["parts"][0]["frames"] == 20
    assert job["numbers"] == [7, 7] and (job["units"], job["n_files"]) == (2, 2) and said(quiet, "Stack ID 8 was taken")
    assert quiet.told == [(0, ("part", {"index": 0, "unit": 1, "goes_on": True, "outputs": [7]}))]


def test_a_file_that_one_of_two_cameras_has_begun_stays(quiet):
    job = running([part(0, 7), part(1, 8, started=False)], 2, cams=[0, 1])
    quiet._part_kept(job, 0, {"unit": 1})
    assert [p["stack"] for p in job["parts"]] == [7, 8] and job["parts"][0]["frames"] == 10 and quiet.told == []


def test_the_last_file_gets_only_what_is_left(quiet):
    job = running([part(0, 7)], 1, n_frames=14, n_files=2)
    quiet._part_kept(job, 0, {"unit": 1})
    assert job["parts"][0]["frames"] == 14 and job["n_files"] == 1


# ------------------------------------------------------------------ what the result says about the exposures
def test_what_went_wrong_with_the_exposures_is_told(make):
    e = make()
    sched = e.plan()
    period = sched.cycle_s / len(sched.cameras)
    job = {"results": {0: {"exposure_log": {"placed_without_log": 2}}, 1: {"error": "gone"}}, "schedule": sched, "board_done": {
        "error": "underflow", "exposures": {0: {"n_missed": 6, "triggers": 100, "missed": [(k, 0) for k in range(6)], "unseen": 3, "extra": 4,
                                                "unexpected": 5, "period_s": period * 1.03}, 1: {"n_missed": 0, "period_s": period * 1.01}}}}
    problems, exposures = e._run_problems(job)
    text = "\n".join(problems)
    for words in ("camera 1: gone", "board: underflow", "camera 0: 2 frames placed in arrival order", "6 of 100 triggers started no exposure (cycle 0 slot 0",
                  "cycle 4 slot 0…)", "did not see 3 exposures", "4 pulses", f"{1 / (period * 1.03):.2f} frames per second instead of {1 / period:.2f}",
                  "5 exposures without a trigger"):
        assert words in text, words
    assert len(problems) == 8 and set(exposures) == {0, 1}  # camera 1 was within 2 %
    assert e._run_problems({"results": {0: {}}, "schedule": sched, "ended": "why"}) == (["why"], {})


# ------------------------------------------------------------------ refused before anything is switched on
def test_wiring_that_cannot_work_is_told(make):
    e = make()
    assert e._line_problems() == []
    real = copy.deepcopy(e.cfg)
    real["hardware"]["camera"] = "pco-edge-42"
    for serials, wrong in (((0, 0), True), ((5, 5), True), ((5, 0), True), ((5, 6), False)):
        for c, s in zip(real["cameras"], serials):
            c["serial"] = s
        e.cfg, kept = real, e.cfg
        assert any("not each has a serial number of its own" in p for p in e._line_problems()) == wrong, serials
        e.cfg = kept
    e.cfg["board"]["camera_trigger_lines"][1] = ""
    assert e._line_problems() == ["Camera 1 has no trigger line (Settings, Cameras)."]
    with pytest.raises(RuntimeError, match="Camera 1 .*no trigger line"):
        e.start_recording(duration_s=0.5)
    assert e.state == "idle" and e.job is None and not list(Path(e.cfg["save_folder"]).glob("*"))


def test_shorter_than_an_image_and_a_second_start_are_refused(make):
    e = make()
    with pytest.raises(ValueError, match="shorter than one frame"):
        e.start_recording(duration_s=0.001)
    e.start_recording(duration_s=30)
    with pytest.raises(RuntimeError):
        e.start_recording(duration_s=1)
    e.stop()
    e.wait_idle(30)


# ------------------------------------------------------------------ lights, shutters, laser

def with_shutters(cfg):
    cfg["shutters"] = [{"name": "Lamp", "line": "port0/line20", "mode": "auto", "covers": ["led:0"]},
                       {"name": "Hand", "line": "port0/line21", "mode": "manual", "covers": ["led:1"]}]


def test_what_the_light_path_shows(make):
    e = make()
    idle = e.light_state()
    assert {x["status"] for x in idle["leds"]} == {"off"} and idle["laser"]["status"] == "off" and set(idle["cameras"].values()) == {"idle"}
    e.set_static(leds={1: True})
    poll(e, lambda: (e.board_static or {}).get("leds", [0, 0])[1])
    assert [x["status"] for x in e.light_state()["leds"]] == ["off", "on"]
    e.set_static(leds={1: False})
    e.unsaved = {e.cfg["cameras"][1]["suffix"]}
    e.start_recording(duration_s=30)
    now = e.light_state()
    assert now["cameras"] == {0: "recording", 1: "live"} and all(x["status"] in ("pulsed", "on") for x in now["leds"])
    e.stop()
    e.wait_idle(30)
    e.start_live()
    assert set(e.light_state()["cameras"].values()) == {"live"}
    e.stop()


def test_shutters_by_hand_and_by_themselves(make):
    e = make(with_shutters)
    assert not any(s["open"] for s in e.shutters().values()) and all(x["blocked"] for x in e.light_state()["leds"])
    with pytest.raises(ValueError, match="No shutter called"):
        e.set_shutter("Door", True)
    with pytest.raises(ValueError, match="automatic"):
        e.set_shutter("Lamp", True)
    e.set_shutter("Hand", True)
    poll(e, lambda: e.shutters()["Hand"]["open"])
    assert [x["blocked"] for x in e.light_state()["leds"]] == [True, False]
    e.start_live()
    assert e.shutters()["Lamp"]["open"]
    e.stop()
    assert not e.shutters()["Lamp"]["open"] and e.shutters()["Hand"]["open"]  # it stays as the user set it
    e.make_safe(keep_shutters=False)
    poll(e, lambda: not e.shutters()["Hand"]["open"])


def test_reading_waits_while_images_pile_up(make):
    """Playback and compression leave the disk alone for a while as soon as images wait to be written."""
    e = make(short_files)
    e.READING_MAX_WAITING = 1000  # on a slow computer images do pile up here, and the pause of 10 s is longer than the recording
    e.start_recording(duration_s=3)
    poll(e, lambda: e.finished_files() and not e._playback_waits())
    assert not e._disk_hold.value
    few = {"received": 1, "written": 1, "peak": e.READING_MAX_WAITING}
    e._handle("cam0", "progress", few)
    assert not e._playback_waits() and not e._disk_hold.value
    e._handle("cam0", "progress", {**few, "peak": e.READING_MAX_WAITING + 1})
    assert e._playback_waits() and 8 < e._disk_hold.value - time.time() <= 10
    assert e.wait_idle(30)["problems"] == []


def test_the_live_view_can_be_switched_off_while_it_records(make):
    e = make()
    e.start_recording(duration_s=60)

    def shown(seconds=1.0):
        n, end = 0, time.monotonic() + seconds
        while time.monotonic() < end:
            e.poll()
            n += e.latest_frame(0) is not None
            time.sleep(0.005)
        return n
    # frames that waited for a slow disk pause the live view for HOLD_S (workers.py), so the first images may take longer than that
    for _ in range(3):
        poll(e, lambda: e.latest_frame(0) is not None, 20)
    e.set_live_during_recording(False)
    shown(0.5)  # until the camera has heard it
    assert shown() == 0
    e.set_live_during_recording(True)
    e.limit_live(1)
    shown(0.5)
    poll(e, lambda: e.latest_frame(0) is not None, 20)
    assert shown(2.5) <= 4
    e.stop()
    result = e.wait_idle(30)
    assert result["cameras"]["camera0"]["lost"] == 0


# ------------------------------------------------------------------ galvo calibration
def with_laser(cfg):
    cfg["hardware"]["opto"] = True
    cfg["acquisition"]["roi"] = None
    cfg["acquisition"]["binning"] = 2


def test_the_calibration_finds_where_the_mirrors_point(make):
    e = make(with_laser)
    with pytest.raises(RuntimeError, match="No galvo calibration"):
        e.aim_pixel(1000, 1000)
    with pytest.raises(ValueError, match="outside the galvo limits"):
        e.run_calibration(half_range_v=100)
    assert e.state == "idle" and not e.laser.emission
    e.set_target_mode(True)
    e.run_calibration(n=4, half_range_v=2.0)
    assert e.state == "calibrating" and e.laser.emission and set(e.light_state()["cameras"].values()) == {"calibrating"}
    e.wait_idle(60)
    assert not e.laser.emission
    cal, true = e.calibration, np.asarray(e.cfg["simulation"]["true_volts_to_px"])
    for v in ((0.0, 0.0), (1.5, -1.0), (-1.0, 1.8)):  # where the simulated mirrors really point, with their distortion
        at = (*(true @ [*v, 1.0] + [0.6 * v[0] ** 2, 0]),)
        assert cal.pixel_to_volts(*at) == pytest.approx(v, abs=0.02)
    assert GalvoCalibration.load(e.cfg["calibration"]["file"]).to_dict() == cal.to_dict()
    aimed = e.aim_pixel(1100, 900)
    poll(e, lambda: e.board_static.get("galvo") == pytest.approx(aimed))
    assert not e.laser.emission and not e.board_static.get("laser")


def test_a_calibration_without_a_target_changes_nothing(make):
    e = make(with_laser)
    e.cfg["calibration"]["min_snr"] = 1e9
    e.calibration = before = object()
    e.run_calibration(n=3, half_range_v=1.0)
    e.wait_idle(60)
    assert e.calibration is before and e.last_result["calibration"] is None and said(e, "Calibration failed", "ERROR")
    assert e.state == "idle" and not Path(e.cfg["calibration"]["file"]).exists() and not e.laser.emission
    e.calibration = None


def test_a_snapshot_keeps_the_grey_values(make):
    e = make()
    image = np.arange(12 * 7, dtype=np.uint16).reshape(12, 7) * 700
    [name] = e.save_snapshot({"ch525": image})
    from PySide6 import QtGui
    got = QtGui.QImage(str(Path(e.cfg["records_folder"]) / "snapshots" / name)).convertToFormat(QtGui.QImage.Format.Format_Grayscale16)
    assert (got.width(), got.height()) == (7, 12)
    assert all(np.array_equal(np.frombuffer(got.constScanLine(y), np.uint16)[:7], image[y]) for y in range(12))


def straight():
    """1 V moves the light by 200 pixels."""
    volts = np.array([[x, y] for x in (-1, 0, 1) for y in (-1, 0, 1)], float)
    px = volts * 200 + 1024
    return GalvoCalibration(volts_to_px=fit_map(volts, px, "affine"), px_to_volts=fit_map(px, volts, "affine"))


def test_the_pulses_in_each_file_are_those_that_were_given_in_it(make):
    """With their times and image numbers counted from the first image of the file, in which the light of the laser is seen."""
    def change(cfg):
        with_laser(cfg)
        short_files(cfg)
        cfg["acquisition"].update(binning=4, exposure_ms=5.0, channel_mode="single", mode="simultaneous")
        cfg["laser"].update(power_control="analog", analog_line="ao2")
    e = make(change)
    e.calibration = straight()
    e.opto_plan.targets = [OptoTarget("A", "point", 1124, 924)]
    e.opto_plan.events = [StimEvent(at, ["A"], pulse_ms=60, freq_hz=5, n_pulses=1, power_mw=mw) for at, mw in ((0.4, 3), (1.25, 7), (1.6, 3))]
    e.start_recording(duration_s=2.0)
    job = e.job
    assert e.wait_idle(60)["problems"] == []
    found = []
    for part in job["parts"]:
        with open(part["names"]["stim"], newline="", encoding="utf-8") as f:
            found.append(list(csv.DictReader(f)))
    assert [[(float(r["on_s"]), float(r["off_s"]), float(r["power_mw"])) for r in rows] for rows in found] == [
        [(pytest.approx(0.4), pytest.approx(0.46), 3)], [(pytest.approx(0.25, abs=0.02), pytest.approx(0.31, abs=0.02), 7), (pytest.approx(0.6, abs=0.02), pytest.approx(0.66, abs=0.02), 3)]]
    start = job["parts"][1]["first"] * job["schedule"].cycle_s
    first = found[1][0]
    assert float(first["on_s"]) == pytest.approx(1.25 - start, abs=1e-6) and int(first["off_tick"]) - int(first["on_tick"]) == round(0.06 * job["schedule"].sample_rate_hz)
    assert (float(first["galvo_x_v"]), float(first["galvo_y_v"])) == (pytest.approx(0.5), pytest.approx(-0.5)) and float(first["x_px"]) == 1124
    frame = next(int(v) for k, v in first.items() if k.startswith("frame_"))
    assert frame == int(float(first["on_s"]) / job["schedule"].cycle_s)


def test_a_recording_that_does_not_fit_on_the_disk_is_not_started(make, monkeypatch):
    """The two cameras write to the same one: each would fit, both do not."""
    from collections import namedtuple

    from pyris.engine import files
    e = make(lambda cfg: cfg.update(min_free_disk_gb=1))
    sched, each = e.plan(), 2 * 256 * 128 + 4
    need = 2 * each * int(10 * sched.fps)
    free = SimpleNamespace(bytes=0)
    monkeypatch.setattr(files.shutil, "disk_usage", lambda folder: namedtuple("usage", "total used free")(1e13, 0, free.bytes))
    free.bytes = 1e9 + 0.9 * need
    with pytest.raises(RuntimeError, match="Not enough disk space.* 1 GB reserve"):
        e.start_recording(duration_s=10)
    assert e.state == "idle" and not list(Path(e.cfg["save_folder"]).rglob("*.wid"))
    free.bytes = 1e9 + 1.1 * need
    e.start_recording(duration_s=10)
    assert e.state == "recording"
    e.stop()
    e.wait_idle(30)


@pytest.mark.parametrize("control, set_to", [("usb", 7.0), ("analog", 0.0)])
def test_the_laser_gets_its_power_before_the_recording_and_is_dark_after_it(make, control, set_to):
    """With analog control the board gives the power with each pulse, and the one set over USB is not touched."""
    def change(cfg):
        with_laser(cfg)
        cfg["acquisition"].update(binning=4, exposure_ms=5.0, channel_mode="single", mode="simultaneous")
        cfg["laser"].update(power_control=control, analog_line="ao2")
    e = make(change)
    e.calibration = straight()
    e.start_recording(duration_s=0.2)
    assert not e.laser.emission  # no pulses are planned
    e.wait_idle(30)
    e.opto_plan.targets = [OptoTarget("A", "point", 1124, 924)]
    e.opto_plan.events = [StimEvent(0.2, ["A"], pulse_ms=20, freq_hz=5, n_pulses=2, power_mw=7)]
    e.start_recording(duration_s=1.0)
    assert e.laser.emission and e.laser.power_mw == set_to
    e.wait_idle(30)
    assert not e.laser.emission and e.last_result["problems"] == []
