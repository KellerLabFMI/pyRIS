"""Regression tests for the faults found in the review of all code of 2026-12-27."""

import copy
import csv
import json
import os
import queue
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from pyris.engine import alone, compression, journal, ledswitch, nwb, nwbmovie, recorder, workers
from pyris.engine.calibration import calibrate, grid_points
from pyris.engine.config import load_config
from pyris.engine.lostframes import LostFrames
from pyris.engine.notes import Notes
from pyris.engine.opto import LOG_HEADER, write_log
from pyris.engine.playback import find_recordings
from pyris.engine.widfile import WidReader, WidWriter
from test_flim import scene, unit_of
from test_recording_first import FakeCamera
from test_widefield_engine import make, poll, said, with_laser  # noqa: F401


def movie(path, frames=5):
    w = WidWriter(path)
    for i in range(frames):
        w.write(np.full((8, 8), i, np.uint16))
    w.close()
    return path


# ---------------------------------------------------------------- recording
def test_a_camera_that_does_not_start_leaves_no_file_open(tmp_path, monkeypatch):
    class Dead(FakeCamera):
        def start(self):
            raise RuntimeError("no answer")
    made = []
    monkeypatch.setattr(recorder.Recorder, "__init__", lambda self, *a, _i=recorder.Recorder.__init__, **k: (made.append(self), _i(self, *a, **k))[1])
    monkeypatch.setattr("pyris.drivers.connect", lambda *a, **k: (Dead(3), {"model": "fake"}, ""))
    cmd, status, preview = queue.Queue(), queue.Queue(), workers.Preview(None, 64, create=True)
    part = {"index": 0, "lost_file": str(tmp_path / "lost.txt"),
            "outputs": [{"wid": str(tmp_path / "a.wid"), "wii": str(tmp_path / "a.wii"), "frames_csv": str(tmp_path / "a.csv")}]}
    cmd.put(("start", {"roi": [0, 0, 8, 8], "binning": 1, "exposure_s": 0.01, "mode": "external", "fps": 100,
                       "record": {"part": part, "frames_per_file": 3, "n_frames": 3, "frames_per_channel": 3}}))
    cmd.put(("quit",))
    workers.camera_worker({}, 0, cmd, status, preview.name, 64)
    preview.close(unlink=True)
    got = {kind: d for _, kind, d in status.queue}
    assert "no answer" in got["error"] and "no answer" in got["record_done"]["error"] and got["record_done"]["written"] == 0 and "armed" not in got
    r, = made
    assert not r._writer.is_alive() and not r._finisher.is_alive() and not (tmp_path / "lost.txt").exists()


def test_the_file_of_lost_frames_never_ends_a_recording(tmp_path):
    lost = LostFrames(tmp_path / "lost.txt")

    def full():
        raise OSError(28, "No space left on device")
    lost._f.close()
    lost._f = SimpleNamespace(close=full)
    lost.delete()
    assert not (tmp_path / "lost.txt").exists()


def test_a_process_that_recorded_alone_ends_although_its_note_is_open_elsewhere(monkeypatch):
    a = alone.Alone("Camera")

    def held(missing_ok):
        raise PermissionError(13, "in use")
    a._file = SimpleNamespace(unlink=held)
    a.end()


# ---------------------------------------------------------------- calibration
def test_a_calibration_that_was_stopped_does_not_take_the_place_of_the_one_before(make):  # noqa: F811
    e = make(with_laser)
    e.set_target_mode(True)
    e.calibration = before = object()
    e.run_calibration(n=8, half_range_v=2.0)
    poll(e, lambda: e.cam_progress[int(e.cfg["calibration"]["camera"])].get("received", 0) >= 10)
    e.stop()
    e.wait_idle(60)
    assert e.calibration is before and not os.path.exists(e.cfg["calibration"]["file"]) and not e.laser.emission
    assert said(e, "it was stopped. The calibration before it stays")


def test_spots_on_a_line_are_no_calibration():
    volts = grid_points((0, 0), 2, 5)
    spots = [[{"sx": 180 * x + 1000, "sy": 175 * y + 1000, "snr": 50 if y == 0 else 1} for x, y in volts]]
    with pytest.raises(ValueError, match="on one line"):
        calibrate(volts, spots)


def test_a_third_camera_can_be_calibrated():
    volts = grid_points((0, 0), 2, 4)
    spots = [{"sx": 180 * x + 1000, "sy": 175 * y + 1000, "snr": 50} for x, y in volts]
    cal = calibrate(volts, [spots, spots, spots], camera=2)
    assert cal.cam_b_to_a is None and cal.pixel_to_volts(1000, 1000) == pytest.approx((0, 0), abs=1e-6)


# ---------------------------------------------------------------- outputs switched by hand
def test_what_the_board_refuses_does_not_come_with_the_next_command():
    from pyris.drivers.board.simulated import SimulatedBoard
    cfg = load_config("does-not-exist.yaml")
    board = SimulatedBoard(cfg)
    board.open()
    try:
        before = copy.deepcopy(board.static)
        for wrong in ({"laser": True, "leds": {0: True}, "galvo": (99.0, 0.0)}, {"laser": True, "galvo": (float("nan"), 0.0)},
                      {"leds": [True, True], "tests": {"no such line": True}}, {"laser": True, "power_v": "much"}):
            with pytest.raises(ValueError):
                board.set_static(**wrong)
            assert board.static == before
        name = next(iter(board.lines.shutters), None)
        with pytest.raises(ValueError, match="No shutter"):
            board.set_shutters({**({name: True} if name else {}), "no such shutter": True})
        assert board.static == before
        board.set_static(leds={1: False})
        assert not board.static["laser"] and not any(board.static["leds"])
    finally:
        board.close()


def test_the_laser_stays_off_for_a_place_that_the_mirrors_cannot_reach(make):  # noqa: F811
    e = make(with_laser)
    e.calibration = SimpleNamespace(pixel_to_volts=lambda x, y: (99.0, 0.0), summary=lambda: "")
    with pytest.raises(ValueError, match="outside the galvo limits"):
        e.aim_pixel(1, 1, laser=True, power_mw=1.0)
    assert not e.laser.emission


def test_the_end_of_the_led_process_is_heard(monkeypatch):
    host, told = ledswitch.LedSwitchHost.__new__(ledswitch.LedSwitchHost), []
    host.tell, host.busy, host.commands, host.status = lambda text, level: told.append((level, text)), True, queue.Queue(), queue.Queue()
    host.status.put(("error", "Messages about the LEDs of the Main: no network"))
    host.process = SimpleNamespace(is_alive=lambda: True)
    host.poll()
    assert host.busy and told.pop()[0] == "ERROR"  # they are still on
    host.process = SimpleNamespace(is_alive=lambda: False, join=lambda s: host.status.put(("failed", "could not be switched off")))
    host.close()
    assert told == [("ERROR", "could not be switched off")] and host.process is None
    # said and ended between two looks
    told.clear()
    host.process = SimpleNamespace(is_alive=lambda: host.status.put(("failed", "could not be switched off")))
    host.poll()
    assert told[0] == ("ERROR", "could not be switched off") and "has ended" in told[1][1]


def test_names_with_a_comma_stay_in_their_column(tmp_path):
    name, target = 'left, then "right"', "V1, medial"
    write_log(SimpleNamespace(log=[(10, 20, name, 1, 0, target, 1.0, 2.0, 0.1, 0.2, 3.0), (30, 40, "event 2", 0, 0, "A", 1.0, 2.0, 0.1, 0.2, 3.0)]),
              tmp_path / "a_stim.csv", 1000.0)
    text = (tmp_path / "a_stim.csv").read_text(encoding="utf-8").splitlines()
    assert text[2].startswith("30,40,0.030000,0.040000,event 2,0,0,A,1.00")  # as always
    rows = list(csv.reader(text))
    assert all(len(r) == len(LOG_HEADER.split(",")) for r in rows) and rows[1][4] == name and rows[1][7] == target


# ---------------------------------------------------------------- copies of the raw data
def test_a_raw_movie_is_never_written_over(tmp_path, capsys):
    raw = movie(tmp_path / "S1-T1_ch525.wid")
    compression.compress_wid(raw)
    raw.write_bytes(was := raw.read_bytes() + b"more")
    assert compression.main(["--to-wid", str(tmp_path)]) == 1 and "stays as it is" in capsys.readouterr().out
    assert raw.read_bytes() == was and len(list(tmp_path.iterdir())) == 2
    raw.unlink()
    assert compression.main(["--to-wid", str(tmp_path)]) == 0 and len(WidReader(raw)) == 5


@pytest.mark.parametrize("ended", [True, False])
def test_the_raw_movie_is_deleted_only_when_the_recorder_has_closed_it(tmp_path, monkeypatch, ended):
    monkeypatch.setattr(compression, "SILENT_S", 0.3)
    raw, says = movie(tmp_path / "a.wid"), queue.Queue()
    if ended:
        (tmp_path / "a.wid.done").touch()
    compression.online_worker(str(raw), str(raw) + ".done", "gzip", 1, True, says)
    _, _, d = says.get_nowait()
    assert d["ok"] and raw.exists() != ended and ("raw deleted" in d["message"]) == ended


def test_a_recorder_that_comes_back_during_the_check_keeps_its_movie(tmp_path, monkeypatch):
    """The copy has ended because nothing came for long. If the recorder writes on and ends after the check has read the movie, the copy lacks these images."""
    monkeypatch.setattr(compression, "SILENT_S", 0.3)
    raw, says, check = movie(tmp_path / "a.wid"), queue.Queue(), compression.verify

    def late(*what):
        ok = check(*what)
        raw.write_bytes(raw.read_bytes() * 2)
        (tmp_path / "a.wid.done").touch()
        return ok
    monkeypatch.setattr(compression, "verify", late)
    compression.online_worker(str(raw), str(raw) + ".done", "gzip", 1, True, says)
    assert raw.exists() and "raw kept" in says.get_nowait()[2]["message"]


def test_the_copy_does_not_wait_for_ever_for_a_movie_that_never_began(tmp_path, monkeypatch):
    monkeypatch.setattr(compression, "SILENT_S", 0.3)
    monkeypatch.setattr(compression, "_left_alone", lambda: True)
    with pytest.raises(ValueError, match="has ended"):
        compression.compress_wid(tmp_path / "a.wid", follow_done_file=tmp_path / "a.wid.done")


def test_a_movie_that_another_computer_records_is_left_alone(tmp_path, monkeypatch):
    path = tmp_path / "S1-T5_ch525.nwb"
    w = nwbmovie.NwbWriter(path, "ch525", (8, 8), 10, 50.0)
    w.write(np.ones((8, 8), np.uint16))
    assert not nwbmovie.written_elsewhere(path)
    monkeypatch.setattr(nwbmovie.socket, "gethostname", lambda: "Other-PC")
    assert nwbmovie.written_elsewhere(path)
    request = tmp_path / "S1-T5.json"
    request.write_text(json.dumps({"number": 5, "base": "S1-T5", "folders": [str(tmp_path)], "since": 1.0, "notes": ""}))
    with pytest.raises(RuntimeError, match="still records"):
        nwb.make(request)
    w.write(np.ones((8, 8), np.uint16))  # it still can
    w.close()
    assert nwbmovie.beside(path).exists()
    os.utime(path, (time.time() - 2 * 86400,) * 2)
    assert not nwbmovie.written_elsewhere(path)  # that computer does not come back


@pytest.mark.parametrize("prefix", ["S1-T", "Mouse-"])
def test_a_combined_file_is_no_movie_whatever_the_prefix(tmp_path, prefix):
    import h5py
    movie(tmp_path / f"{prefix}7_ch525.wid")
    with h5py.File(tmp_path / f"{prefix}7.h5", "w") as f:
        f.create_group("general/pyris/originals")
    compression.compress_wid(movie(tmp_path / "test-8.wid"))  # another program's name for its only movie
    (tmp_path / "test-8.wid").unlink()
    found = {r["base"]: sorted(r["channels"].values()) for r in find_recordings(tmp_path)}
    assert [p.rsplit(os.sep)[-1] for p in map(str, found[f"{prefix}7"])] == [f"{prefix}7_ch525.wid"]
    assert [p for ps in found.values() for p in map(str, ps) if p.endswith("test-8.h5")]


# ---------------------------------------------------------------- notes, log
def test_notes_wait_without_work_for_a_number_that_is_not_known_yet(own_notes, monkeypatch):
    notes = Notes("auxiliary", rests=lambda: True)  # something is recorded: what has ended before waits
    rounds, work = [], notes._work
    monkeypatch.setattr(notes, "_work", lambda: (rounds.append(1), work())[1])
    look = SimpleNamespace(done=threading.Event(), number=None)
    cfg = {"_path": "rigs/rig9-wf/rig.yaml"}
    notes.sign_out(cfg, 11, "S1-T11", [], [], True)
    notes.sign_in(cfg, look, "", True)
    time.sleep(0.6)
    assert len(rounds) < 10
    notes.rests = lambda: False
    look.number = 12
    look.done.set()
    end = time.monotonic() + 20
    while notes.waiting:
        assert time.monotonic() < end
        time.sleep(0.01)


def test_the_log_goes_on_when_no_other_file_can_be_made(tmp_path, monkeypatch):
    f = journal._File(tmp_path)
    monkeypatch.setattr(journal, "FILE_MB", 0)
    monkeypatch.setattr(f, "start", os.path.join("no such folder", "a"))
    with pytest.raises(OSError):
        f.write("one\n")
    monkeypatch.setattr(journal, "FILE_MB", 20)
    f.write("two\n")
    f.close()
    assert f.path.read_text(encoding="utf-8") == "one\ntwo\n"


# ---------------------------------------------------------------- lifetimes
def test_photons_do_not_pile_up_when_the_images_of_them_have_failed(tmp_path):
    from pyris.engine.twophoton.flim.worker import Show
    cfg, plan = scene(tmp_path)
    told = []
    job = {"plan": plan, "line_offset": 0, "show": {"shift_us": 0.0, "sine": False, "regions": [], "seconds": None, "layer": 0}}
    unit = {**unit_of(cfg), "sync_hz": 80e6}
    show = Show(job, [unit], [[0]], cfg["digitizer"], {**cfg["lifetime"], "calibration": {}}, lambda kind, data: told.append((kind, data)))
    show.offer((0, "no records"))
    show.join(10)
    assert not show.is_alive() and told[0][0] == "show_failed"
    for _ in range(100):
        show.offer((0, np.zeros(1000, np.uint32)))
    assert not show.todo
    show.finish()


def test_a_photon_timing_unit_whose_process_dies_while_it_opens_is_told():
    from pyris.engine.twophoton.flim.control import Flim
    unit, said = Flim.__new__(Flim), []
    unit.process, unit.status, unit.state, unit.run = SimpleNamespace(is_alive=lambda: False), queue.Queue(), None, None
    unit._problem = lambda job, words: said.append(words)
    unit.poll()
    unit.poll()
    assert "error" in unit.state and len(said) == 1


# ---------------------------------------------------------------- devices
def until(ready, seconds=30.0):
    end = time.monotonic() + seconds
    while not ready():
        assert time.monotonic() < end
        time.sleep(0.005)


def test_a_device_that_opens_but_does_not_answer_is_closed_again():
    from pyris.engine.twophoton.link import Link
    closed = []

    def read(driver):
        raise OSError("no answer")
    link = Link("Stage", lambda: SimpleNamespace(label="stage", close=lambda: closed.append(1)), read, 0.01)
    until(lambda: link.answered)
    assert closed == [1] and not link.connected and link.error == "no answer"
    link.close()


def test_a_broken_file_of_the_second_look_is_made_anew(tmp_path):
    from pyris.engine.twophoton import secondlook
    (tmp_path / "again.npz").write_bytes(b"PK\x03\x04 cut off")
    again = secondlook.Again(None, None, None, None, tmp_path / "again.npz")
    again.known[1, 2, 3] = 0.5
    again.save()
    assert secondlook.Again(None, None, None, None, tmp_path / "again.npz").known == {(1, 2, 3): 0.5}
    assert [p.name for p in tmp_path.iterdir()] == ["again.npz"]


def test_lights_that_take_long_to_go_on_are_not_switched_off_at_once(tmp_path, monkeypatch):
    from pyris.engine.photometry.engine import PhotometryEngine
    from test_photometry import config
    e = PhotometryEngine(config(tmp_path))
    try:
        e.wait_ready()
        e.listen()
        seen, on = [], e.lights.on
        monkeypatch.setattr(e.lights, "check", lambda: None)
        feed = e._demux.feed
        monkeypatch.setattr(e._demux, "feed", lambda block: feed(np.zeros_like(block)))  # their first pulses are still on the way
        monkeypatch.setattr(e.lights, "on", lambda: (until(lambda: e._at > (e.DARK_S + 1) * e.rate + began), on())[1])
        monkeypatch.setattr(e, "_dark", lambda why: seen.append(why) if why else None)
        began = e._at
        e.lights_on()
        at = e._at
        until(lambda: e._at > at + e.rate / 2)
        assert not seen
    finally:
        monkeypatch.undo()
        e.shutdown()


def test_a_scan_of_the_fibers_leaves_the_background_out(tmp_path):
    from pyris.engine.config import REPO_ROOT
    from pyris.engine.fiber.engine import FiberEngine
    from pyris.engine.fiber.simulation import CENTRES
    from pyris.engine.fiber.traces import Roi
    cfg = load_config(REPO_ROOT / "rigs" / "rig8-fiber" / "rig.yaml")
    cfg.update(_simulate=True, _path=str(tmp_path / "rig.yaml"), **{k: str(tmp_path / k) for k in ("save_folder", "records_folder", "lost_frames_folder", "test_stack_id_folder")})
    cfg["fiber"]["scan"].update(points=14, half_width_v=0.7)
    e = FiberEngine(cfg)
    try:
        e.wait_ready()
        e.set_fibers([Roi("dark", 440, 660, 15, number=1, is_background=True), *(Roi(f"f{i}", *CENTRES[i], 20, number=i + 2) for i in (0, 2, 3, 5))])
        e.run_fiber_scan()
        until(lambda: (e.poll(), e.state == "idle")[1], 60)
        assert [f["name"] for f in e.scan_result["fibers"] if f["found"]] == ["f0", "f2", "f3", "f5"]
    finally:
        e.shutdown()


# ---------------------------------------------------------------- electrophysiology, behaviour
def test_simulated_boards_still_get_the_start_signal_after_another_start_of_the_core(tmp_path):
    from pyris.engine.ephys.engine import EphysEngine
    from test_ephys import settings
    main = SimpleNamespace(runs=False)
    cfg = settings(save_folder=str(tmp_path / "data"), test_stack_id_folder=str(tmp_path / "ids"), min_free_disk_gb=0, _path=str(tmp_path / "rig.yaml"))
    e = EphysEngine(cfg, main=lambda: main)
    try:
        e.wait_ready()
        with e._changing:
            e._end_core()
            time.sleep(0.1)
            e._start_core()
        e.wait_ready()
        assert e.device_error == ""
        assert [t for t in threading.enumerate() if getattr(t, "_target", None) == e._follow_host]
    finally:
        e.shutdown()


def test_a_camera_that_answers_too_late_can_be_used_all_the_same(tmp_path, monkeypatch):
    from pyris.engine.behaviour.engine import BehaviourEngine
    from test_behaviour import settings
    monkeypatch.setattr(BehaviourEngine, "OPEN_S", 0.01)
    cfg = settings()
    cfg.update(save_folder=str(tmp_path / "data"), test_stack_id_folder=str(tmp_path / "ids"), min_free_disk_gb=0, _path=str(tmp_path / "rig.yaml"))
    e = BehaviourEngine(cfg)
    try:
        e._opener.join()
        assert e.device_error and not e.ready
        until(lambda: e.ready and not e.starting and e.tracking_status != "loading", 60)
        assert e.device_error == ""
        e.listen()
        until(lambda: e.latest() is not None)
    finally:
        e.shutdown()


def test_a_video_that_cannot_be_opened_is_an_error_of_the_disk(tmp_path, monkeypatch):
    video = pytest.importorskip("pyris.engine.behaviour.video")
    av = video.library()
    w = video.AviWriter(tmp_path / "a.avi", tmp_path / "a.csv")

    def broken(*a, **k):
        raise av.FFmpegError(1, "no")
    monkeypatch.setattr(w, "_av", SimpleNamespace(open=broken, FFmpegError=av.FFmpegError))
    with pytest.raises(OSError):
        w.write(np.zeros((8, 8), np.uint8), 0.0, 0.0, 0)
    w.close()


# ---------------------------------------------------------------- stimulation
@pytest.mark.parametrize("rate", [1000.0, 2048.0, 30000.0, 1e6])
def test_the_mirrors_have_a_voltage_for_each_of_their_moves(rate):
    from pyris.engine.stim.control import StimControl
    from pyris.engine.stim.modules import MODULES
    m, key = MODULES["photoconversion"], "photoconversion"
    s = {**m.defaults(), "number": 3, "sides_hz": 50.0, "pulse_ms": 20.04, "start_delay_s": 1.0}
    control = SimpleNamespace(modules=MODULES, lines=lambda k: {"trigger": "Dev1/port0/line1", "galvo_x": "Dev1/ao0", "galvo_y": "Dev1/ao1"}, settings=lambda k: s,
                              rate=lambda: rate, edges=lambda k: m.edges(s, rate), waits=lambda k: False)
    plays = [p for p in StimControl.plays(control, [key]) if p.signal != "trigger"]
    edges, forms = StimControl.shapes(control, key)
    assert len(plays) == 2 and all(len(p.on) == len(p.forms) for p in plays) and len(edges["galvo_x"][0]) == len(forms["galvo_x"])


@pytest.mark.parametrize("rate, gap", [(2048.0, 0.1), (1000.0, 0.1), (30000.0, 0.0333)])
def test_fixed_times_are_all_given_whatever_the_rate_is(rate, gap):
    from pyris.engine.triggers.settings import RECORDING, complete
    from pyris.engine.triggers.watch import Watch
    found = []
    w = Watch(complete({"starts": RECORDING, "after_s": 1.0, "gap_s": gap, "most": 50}), {}, ["a"], rate, threading.RLock(), lambda i, s: found.append(i))
    for k in range(200):
        w.feed(np.zeros((round(rate / 20), 1)), k * round(rate / 20), 0)
    assert len(found) == 50 and not w.left_out
    assert np.abs(np.array(found) / rate - 1 - gap * np.arange(50)).max() < 1 / rate


def test_who_does_not_keep_up_is_really_let_go():
    from pyris.engine.triggers import link
    giver = link.Giver(0, hub=link.Hub()) if hasattr(link, "Hub") else link.Giver(0)
    ended = []
    slow = SimpleNamespace(over=False, waiting=1e9, wants=False, end=lambda: (time.sleep(0.05), ended.append(slow.over)))
    giver._clients.append(slow)
    giver.give(np.zeros((10, 1)), 0, None)
    until(lambda: ended)
    assert ended == [False] and giver._clients == []  # not over before end(), which does nothing then
    giver.close()


def test_a_controller_that_hangs_is_waited_for_once_when_it_is_closed():
    from pyris.engine.vrcontrol.process import VRControlProcess
    e, asked = VRControlProcess.__new__(VRControlProcess), []
    e._last, e._no_answer = None, ""

    def ask(name):
        asked.append(name)
        raise RuntimeError("does not answer")
    e._ask = ask
    for name in ("Outputs", "Sensor", "Board"):
        with pytest.raises(RuntimeError, match="does not answer"):
            e._came_out(name)
    assert asked == ["shutdown"]


def test_a_button_of_the_headset_that_fails_does_not_end_the_stimuli():
    from pyris.engine.person.show import Show

    class Screen:
        by_itself = True

        def do(self, what):
            raise RuntimeError("no cable")

        def address(self):
            return {"page": 1}
    show = Show({}, queue.Queue(), queue.Queue(), [0.0] * 3)
    show.devices, show.errors, show.plan = {"person_screen": Screen()}, {"person_sound": "none there"}, "running"
    assert show._command("do", "cable")
    told = [show.events.get_nowait() for _ in range(show.events.qsize())]
    assert told == [("opened", {}, {"person_sound": "none there"}, {"page": 1}), ("log", "no cable", "ERROR")] and show.plan == "running"


def test_a_window_that_was_closed_does_not_keep_the_next_recording_from_being_told(monkeypatch):
    from pyris.engine import helpers
    called, own = [], lambda: called.append(1)
    monkeypatch.setattr(helpers, "_here", {1: time.monotonic() - 100})
    helpers.when_one_begins(own)
    who = object()
    try:
        helpers.tell(who, True)
        helpers.tell(who, True)
        assert called == [1]
    finally:
        helpers.no_longer(own)
        helpers.tell(who, False)


# ---------------------------------------------------------------- the second look
def test_the_laser_does_not_emit_if_a_recording_cannot_be_prepared(make, monkeypatch):  # noqa: F811
    from pyris.engine.opto import OptoTarget, StimEvent
    from test_widefield_engine import straight
    e = make(with_laser)
    e.calibration, order = straight(), []
    monkeypatch.setattr(e, "_laser_on", lambda power: order.append("laser"))

    def fails(job, part):
        order.append("files")
        raise OSError("no such folder")
    monkeypatch.setattr(e, "_part_specs", fails)
    e.opto_plan.targets = [OptoTarget("A", "point", 1124, 924)]
    e.opto_plan.events = [StimEvent(0.2, ["A"], pulse_ms=20, freq_hz=5, n_pulses=1, power_mw=3)]
    with pytest.raises(OSError, match="no such folder"):
        e.start_recording(duration_s=0.5)
    assert order == ["files"] and e.job is None and e.state == "idle"


def test_spikes_that_give_no_units_are_followed_by_the_next_ones(monkeypatch):
    from pyris.engine.ephys import sorting
    real, calls = sorting.fit, []

    def fit(*a):
        calls.append(1)
        if len(calls) == 1:
            raise np.linalg.LinAlgError("Singular matrix")
        return real(*a)
    monkeypatch.setattr(sorting, "fit", fit)
    s, rng = sorting.Sorter(learn=40), np.random.default_rng(1)
    for want in (1, 2):
        for k in range(40):
            s.add(rng.normal(size=(2, 20)) - 5, k)
        end = time.monotonic() + 20
        while s._fitting and s.model is None:
            assert time.monotonic() < end
            time.sleep(0.01)
        assert len(calls) == want
    assert s.model is not None


def test_a_video_that_is_shorter_than_it_says_can_be_gone_back_in(tmp_path):
    from pyris.engine.human import pose
    m = pose.Movie.__new__(pose.Movie)
    images = [SimpleNamespace(time=k / 10, k=k) for k in range(20)]

    class File:
        def seek(self, at, stream):
            self.at = at

        def decode(self, stream):
            return iter(images[self.at:])
    m._file, m._stream, m._first, m._own, m._as = File(), SimpleNamespace(time_base=0.1), 0.0, 10.0, lambda frame, gray: frame.k
    m._frames, m._next, m._last = iter(images), 0, None
    assert m.image(3) == 3 and m.image(90) == 3  # nothing comes there: what was shown stays
    assert m.image(5) == 5 and m.image(6) == 6


def test_a_file_held_by_another_program_does_not_keep_the_others_from_the_server(tmp_path, monkeypatch):
    from pathlib import Path

    from pyris.engine.mousefolder import SUB, MouseFolders
    (tmp_path / "nas" / "annab" / "AB_261224_001").mkdir(parents=True)
    f = MouseFolders(tmp_path / "nas", tmp_path / "pc")
    here = f.local / "annab" / "AB_261224_001" / SUB
    here.mkdir(parents=True)
    for name in ("a.json", "b.json"):
        (here / name).write_text(name)
    held, read = True, Path.read_bytes

    def read_bytes(path):
        if held and path == here / "a.json":
            raise PermissionError("held")
        return read(path)
    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    there = tmp_path / "nas" / "annab" / "AB_261224_001" / SUB
    assert not f.send() and "a.json cannot be read" in f.error
    assert not (there / "a.json").exists() and (there / "b.json").read_text() == "b.json"
    held = False
    assert f.send() and not f.error and (there / "a.json").exists()


def test_the_board_of_the_auxiliary_recorder_stops_if_nobody_reads_it(tmp_path, monkeypatch):
    from pyris.engine.auxrec.engine import AuxRecEngine
    from test_auxrec import config
    e = AuxRecEngine(config(tmp_path))
    try:
        e.wait_ready()
        stopped, stop = [], e.device.stop
        monkeypatch.setattr(e.device, "stop", lambda: (stopped.append(1), stop())[1])

        def fails():
            raise RuntimeError("no memory")
        with monkeypatch.context() as m:
            m.setattr(e.stim, "listen", fails)
            with pytest.raises(RuntimeError, match="no memory"):
                e.listen()
        assert stopped and not e.listening
        e.listen()
        assert e.listening
    finally:
        e.shutdown()


def test_a_job_with_the_stage_names_the_error_that_ended_the_live_view(tmp_path):
    from pyris.engine.twophoton.stagejob import StageJob
    from pyris.engine.twophoton.engine import TwoPhotonEngine
    from test_twophoton_engine import make as two_photon
    from test_twophoton_engine import light, until
    e = TwoPhotonEngine(two_photon(tmp_path))
    try:
        e.wait_ready()
        for stop, words in ((lambda: e._handle("error", "the buffer of the FPGA card is full"), "the buffer of the FPGA card is full"), (e.stop, "Stopped.")):
            light(e)
            e.start_live()
            until(e, lambda: e.state == "live")
            job = StageJob(e)
            e.finder, before = job, e.finder  # Stop ends it
            job._start("looks", lambda job=job: job._grab(10 ** 6))
            time.sleep(0.2)
            stop()
            until(e, lambda job=job: not job.busy)
            e.finder = before
            assert job.error == words
            e.commands.put(("stop",))  # the process that scans, which had no error here
            e.wait_idle(20)
    finally:
        e.shutdown()
