"""One device that fails does not end what the others record, and does not leave a light on."""

import json
import os
import signal
import time
from pathlib import Path

import numpy as np
import pytest

from pyris import rigs
from pyris.engine.config import load_config
from pyris.engine.engine import Engine
from pyris.engine.playback import open_movie
from pyris.engine.widfile import WidReader, read_wii

SIZE = [0, 0, 256, 256]


@pytest.fixture
def make(tmp_path, monkeypatch):
    engines = []

    def start(**simulation):
        cfg = load_config(rigs.RIG_FOLDER / "rig1-wf-2c" / "rig.yaml")
        cfg.update(_simulate=True, save_folder=str(tmp_path / "raw"), records_folder=str(tmp_path / "records"), min_free_disk_gb=0.1,
                   lost_frames_folder=str(tmp_path / "lost"), test_stack_id_folder=str(tmp_path / "ids"))
        for c in cfg["cameras"]:
            c.pop("save_folder", None)
        cfg["acquisition"].update(roi=SIZE, binning=1, fps=20.0)
        cfg["simulation"].update(simulation)
        cfg["storage"].update(online_compression=False, save_details=True)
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


def errors(e):
    return [text for _, level, text in e.log if level == "ERROR"]


def test_a_camera_that_fails_does_not_end_the_other(make):
    e = make(fails_at={1: 15})
    got = e.start_recording(duration_s=3)
    result = e.wait_idle(40)
    good, bad = (c["suffix"] for c in e.cfg["cameras"][:2])
    assert result["channels"][good]["written"] == got["frames"] and result["channels"][good]["gaps"] == 0
    assert 0 < result["channels"][bad]["written"] < 15
    assert any("goes on with camera 0" in t for t in errors(e)) and any("connection is lost" in p for p in result["problems"])
    k = {ch["suffix"]: ch["channel"] for ch in e.channels}
    assert len(WidReader(got["names"][f"wid{k[good]}"])) == got["frames"]
    assert len(WidReader(got["names"][f"wid{k[bad]}"])) == result["channels"][bad]["written"]


def test_the_only_camera_that_fails_ends_the_recording(make):
    e = make(fails_at={0: 15})
    e.unsaved = {e.cfg["cameras"][1]["suffix"]}
    t = time.monotonic()
    e.start_recording(duration_s=60)
    result = e.wait_idle(40)
    assert time.monotonic() - t < 40 and any("frames saved" in p for p in result["problems"])


def test_the_process_of_a_camera_dies(make):
    e = make()
    got = e.start_recording(duration_s=3)
    poll(e, lambda: e.cam_progress[1].get("received", 0) > 5)
    os.kill(e.cam_proc[1].pid, getattr(signal, "SIGKILL", signal.SIGTERM))
    result = e.wait_idle(40)
    good = e.cfg["cameras"][0]["suffix"]
    assert result["channels"][good]["written"] == got["frames"]
    wid = next(p for p in Path(e.cfg["save_folder"]).rglob("*.wid") if good not in p.name)
    there = result["channels"][wid.stem.split("_")[1]]["written"]
    assert 5 <= there == len(WidReader(wid)) < got["frames"]  # what it had saved is told, and has its settings
    of_the_other = read_wii(next(p for p in wid.parent.rglob("*.wii") if good in p.name))
    mine = read_wii(wid.with_suffix(".wii"))
    assert mine["Frames_saved"] == str(there) and mine.keys() == of_the_other.keys() - {"Frames_missing_camera_counter"} and {k for k in mine if mine[k] != of_the_other[k]} <= {
        "Channel", "LED", "Multiplexed_with", "Camera_index", "Frames_saved", "Exposure_ms", "LED_lit_ms", "Trigger_offset_ms", "Camera", "Emission_filter_nm", "Illumination_nm"}
    e.connect_devices()  # starts it again
    e.wait_ready()
    assert e.cam_info[1] and e.cam_proc[1].is_alive()
    again = e.start_recording(duration_s=1)
    result = e.wait_idle(40)
    assert all(c["written"] == again["frames"] for c in result["channels"].values()) and not result["problems"], result


def test_the_nwb_file_of_a_camera_process_that_dies_is_closed(make):
    e = make()
    e.cfg["storage"]["record_nwb"] = True
    got = e.start_recording(duration_s=3)
    poll(e, lambda: e.cam_progress[1].get("received", 0) > 5)
    os.kill(e.cam_proc[1].pid, getattr(signal, "SIGKILL", signal.SIGTERM))
    result = e.wait_idle(40)
    good, bad = (c["suffix"] for c in e.cfg["cameras"][:2])
    raw = {p.stem.split("_")[1]: p for p in Path(e.cfg["save_folder"]).rglob("S*-T*.nwb")}
    assert set(raw) == {good, bad} and not list(Path(e.cfg["save_folder"]).rglob("*.places"))
    assert open_movie(raw[good]).n == got["frames"] == result["channels"][good]["written"]
    assert 0 < open_movie(raw[bad]).n == result["channels"][bad]["written"] < got["frames"]


def test_files_after_a_camera_failed_name_only_the_other(make, monkeypatch, tmp_path):
    e = make(fails_at={1: 30})
    monkeypatch.setattr("pyris.engine.engine.file_minutes", lambda cfg: 1 / 60)  # one second each
    got = e.start_recording(duration_s=4)
    result = e.wait_idle(60)
    assert len(result["files"]) == 4, result
    good, bad = (c["suffix"] for c in e.cfg["cameras"][:2])
    assert result["channels"][good]["written"] == got["frames"]
    records = sorted(tmp_path.rglob("*_acq.json"))
    said = [json.loads(p.read_text(encoding="utf-8")) for p in records]
    assert [sorted(s["files"]) for s in said] == [sorted([good, bad])] + [[good]] * 3  # 40 images per file, the camera fails at the 30th
    assert said[-1]["channels_not_recorded"] == [bad]


def test_the_board_is_opened_again_and_everything_is_off(make):
    e = make()
    e.set_static(leds=[1.0] * len(e.cfg["leds"]))
    poll(e, lambda: any((e.board_static or {}).get("leds", ())))
    os.kill(e.board_proc.pid, getattr(signal, "SIGKILL", signal.SIGTERM))
    e.board_proc.join(10)
    poll(e, lambda: e._board_again == 1 and e.board_ok)
    assert not np.any(list(e.static_state)[:3]), list(e.static_state)
    assert any("opened again" in t for t in errors(e))
    got = e.start_recording(duration_s=1)
    result = e.wait_idle(40)
    assert all(c["written"] == got["frames"] for c in result["channels"].values())


@pytest.mark.skipif(not hasattr(signal, "SIGSTOP"), reason="a process cannot be made to hang here")
@pytest.mark.parametrize("kind", ["recording", "live"])
def test_a_board_that_hangs_is_ended_and_everything_is_off(make, monkeypatch, kind):
    monkeypatch.setattr(Engine, "BOARD_SILENT_S", 2.0)
    e = make()
    e.start_recording(duration_s=30) if kind == "recording" else e.start_live()
    poll(e, lambda: all(p.get("received", 0) > 5 for p in e.cam_progress[:2]))
    hung = e.board_proc
    os.kill(hung.pid, signal.SIGSTOP)
    if kind == "live":
        e.stop()
    poll(e, lambda: not hung.is_alive() and e.board_ok and e.state == "idle", 40)
    assert any("has not answered" in t for t in errors(e)) and not np.any(list(e.static_state)[:3])
    got = e.start_recording(duration_s=1)
    assert all(c["written"] == got["frames"] for c in e.wait_idle(40)["channels"].values())


def test_a_board_that_dies_each_time_is_left_alone(make):
    e = make()
    for k in range(e.BOARD_AGAIN + 1):
        poll(e, lambda: e.board_ok)
        os.kill(e.board_proc.pid, getattr(signal, "SIGKILL", signal.SIGTERM))
        e.board_proc.join(10)
        poll(e, lambda: not e.board_ok)
    assert not e.board_proc.is_alive() and "restart the program" in errors(e)[-1]
    with pytest.raises(RuntimeError, match="board is not connected"):
        e.start_recording(duration_s=1)
