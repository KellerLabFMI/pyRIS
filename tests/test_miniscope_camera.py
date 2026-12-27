"""The driver of the miniscope against an imitated Miniscope DAQ, and how it is spoken to. No real one was tried."""

import copy
import csv
import queue
import time

import numpy as np
import pytest

from pyris import drivers
from pyris.drivers.camera.miniscope import MiniscopeCamera, _Lost
from pyris.engine.config import complete, defaults
from pyris.engine.framevalues import ValuesFile, read
from pyris.engine.miniscope import orientation, protocol

W = H = 608


def unpack(words):
    """What the DAQ makes of the three words of a packet, as its firmware does: the length is in the second byte, unless the lowest bit of the address is set."""
    b = [v for w in words for v in (w & 0xFF, w >> 8)]
    return [b[0] & 0xFE, *b[1:]] if b[0] & 1 else [b[0], *b[2:1 + b[1]]]


class Daq:
    """A Miniscope DAQ with a V4. Packets take effect after the next frame, as in the real one."""

    def __init__(self, width=W, height=H):
        self.width, self.height = width, height
        self.there, self.answers, self.refuses = True, True, False
        self.frame, self.jump, self.speed, self.trigger = 65530, 0, 0.02, 0  # the number goes round soon
        self.quaternion = (1.0, 0.0, 0.0, 0.0)
        self.words, self.waiting, self.got = {}, [], []
        self.recording, self.edges = None, []  # numbers of the frames at whose end the Sync Output changed
        self.led = 0  # of 255, as sent: 255 is dark
        self.opened = 0
        self.unreadable, self.numbers_stand = 0, False

    # what cv2.VideoCapture has
    def grab(self):
        time.sleep(self.speed)
        if not self.there or not self.answers:
            return False
        self.frame += 1 + self.jump
        self.jump = 0
        if self.recording:
            self.edges.append(self.frame & 0xFFFF)
        self.got += self.waiting
        for p in self.waiting:
            if p[:2] == [0x20, 0x01]:
                self.led = p[2]
        self.waiting = []
        return True

    def retrieve(self):
        if self.unreadable:
            self.unreadable -= 1
            return False, None
        raw = np.zeros((1, 2 * self.width * self.height), np.uint8)
        raw[0, ::2], raw[0, 1::2] = 255 - self.led, 77  # brightness, colour
        return True, raw

    def set(self, name, value):
        if not self.there or self.refuses:
            return False
        if name == protocol.RECORDING:
            self.recording = value
            return True
        self.words[name] = int(value)
        if name == protocol.WORDS[2]:
            self.waiting.append(unpack([self.words[n] for n in protocol.WORDS]))
        return True

    def get(self, name):
        if name == protocol.FRAME_NUMBER:
            if self.numbers_stand:
                return 7.0
            return float(self.frame & 0xFFFF)
        if name == protocol.TRIGGER:
            return float(self.trigger)
        return float(round(self.quaternion[protocol.QUATERNION.index(name)] * 16384) & 0xFFFF)

    def release(self):
        self.opened -= 1


class Camera(MiniscopeCamera):
    def _capture(self):
        self._props = {n: n for n in {*protocol.WORDS, *protocol.QUATERNION}}
        if not self.daq.there:
            raise _Lost("no Miniscope DAQ is found on USB")
        self.daq.opened += 1
        return self.daq


@pytest.fixture
def cam(monkeypatch):
    monkeypatch.setattr("pyris.drivers.camera.miniscope.AGAIN_S", (0.05,))
    monkeypatch.setattr("pyris.drivers.camera.miniscope.RATE_WAIT_S", 0.0)
    monkeypatch.setattr("pyris.drivers.camera.miniscope.BROKEN_S", 0.1)
    cfg = complete(copy.deepcopy(defaults("miniscope")))
    drivers.apply(cfg, "miniscope-v4-bno")
    c = Camera(cfg, 0)
    c.daq = Daq()
    yield c
    c.close()


def started(cam, percent=50.0, fps=30):
    cam.open()
    cam.adjust({"led_percent": percent})
    cam.configure([0, 0, W, H], 1, 1 / fps, "internal", fps)
    cam.start()


def frames(cam, n):
    out, end = [], time.monotonic() + 30
    while len(out) < n:
        assert time.monotonic() < end, "the frames do not come"
        got = cam.read(0.2)
        if got is not None:
            out.append((*got, dict(cam.values)))
    return out


def until(done, seconds=30):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "took too long"
        time.sleep(0.005)


# ---------------------------------------------------------------------------- how it is spoken to
def test_packets_arrive_as_they_were_meant():
    for packet in ([0xC0, 0x22, 0x02], [0xFE, 0x00], [0x20, 0x05, 0x00, 0xCC, 0x00, 0xE1], [0xEE, 0x08, 0x7F, 0x02]):
        assert unpack(protocol.words(packet)) == packet
    for wrong in ([0xC0], [0xC1, 1], [0xC0, 256], [0xC0, -1], [0xC0] * 7):
        with pytest.raises(ValueError):
            protocol.words(wrong)
    assert protocol.fill([0x20, "high", "low"], 0x1234) == [0x20, 0x12, 0x34]
    assert protocol.fill([0xB8, 5, "high", "low", "second_high", "second_low"], [750, 1250, 1720]) == [0xB8, 5, 0x02, 0xEE, 0x04, 0xE2]
    assert protocol.fill([0xB8, 11, "third_high", "third_low"], [750, 1250, 1720]) == [0xB8, 11, 0x06, 0xB8]
    for template, wrong in (([0x20, "value"], 256), ([0x20, "high"], 0x10000), ([0x20, "low"], -1), ([0x20, "low"], [1, 0x10000])):
        with pytest.raises(ValueError):
            protocol.fill(template, wrong)


def test_a_loss_is_told_once_and_a_number_read_too_late_is_none():
    count = protocol.LossCounter(before=[65530, 65531, 65532])
    assert [count.add(n & 0xFFFF) for n in range(65533, 65545)] == [0] * 12  # past 65535
    late = protocol.LossCounter(before=[1, 2, 3])
    assert sum(late.add(n) for n in (4, 6, 6, 7, 9, 9, 10, 11)) == 0  # already the number of the next one
    lost = protocol.LossCounter(before=[1, 2, 3])
    assert [lost.add(n) for n in (4, 5, 8, 9, 10, 11, 12)] == [0, 0, 0, 0, 2, 0, 0]


def test_every_model_has_what_the_driver_sends():
    found = [d for d in drivers.devices("camera").values() if d.driver == "miniscope"]
    assert {d.id for d in found} == {"miniscope-v3", "miniscope-v4", "miniscope-v4-bno", "miniscope-v4-two-leds", "miniscope-lfov", "miniscope-lfov-full"}
    for d in found:
        cfg = complete(copy.deepcopy(defaults("miniscope")))
        drivers.apply(cfg, d.id)
        c = MiniscopeCamera(cfg, 0)
        for packets in (*(c._light(v) for v in (0, 33.3, 100)), *(c._gain(g) for g in c.scope["gains"]), *(c._rate(r) for r in c.scope["rates"]),
                        *(c._focus(v) for v in (-127, 0, 127) if c.scope["focus_most"]), c.scope["init"]):
            assert packets and all(unpack(protocol.words(p)) == list(p) for p in packets)
        dark, full = c._light(0)[0][1:], c._light(100)[0][1:]
        assert (dark, full) == ([0, 0], [0x0F, 0xF0]) if d.id == "miniscope-v3" else (dark[-1], full[-1]) == (255, 0)  # turned round, but for the V3
        assert ([0x50, 0x3D, 0x0C] in c.scope["init"]) == c.scope["head_orientation"]  # its sensor is only asked if it was switched on
        assert c._focus(5) == [] or c.scope["focus_most"] == 127
        assert not d.automatic and d.engines == ["miniscope"]  # never opened while another camera is looked for


# ---------------------------------------------------------------------------- the driver
def test_images_values_and_order_of_the_first_commands(cam):
    started(cam)
    got = frames(cam, 5)
    image, _, values = got[0]
    assert image.shape == (H, W) and image.dtype == np.uint16 and len(np.unique(image)) == 1 and image[0, 0] in (127, 128)
    assert [n for _, n, _ in got] == [1, 2, 3, 4, 5]
    assert values["led_percent"] == 50 and values["qw"] == 1 and values["sound"] == 1 and values["time_s"] == 0
    assert [v["daq_frame"] for _, _, v in got] == [(got[0][2]["daq_frame"] + k) & 0xFFFF for k in range(5)]
    sent = cam.daq.got
    assert sent[:4] == 2 * [list(p) for p in protocol.SLOW_LINK]  # nothing else gets through before
    assert sent[4:4 + len(cam.scope["init"])] == [list(p) for p in cam.scope["init"]]
    assert cam.daq.recording == 1


def test_the_sync_output_begins_with_the_first_image(cam):
    """So that the frames can be counted in a trace of an auxiliary recorder."""
    started(cam)
    got = frames(cam, 6)
    assert cam.daq.edges[:6] == [v["daq_frame"] for _, _, v in got]
    cam.stop()
    until(lambda: cam.daq.recording == 0)
    cam.daq.edges = []
    cam.start()
    got = frames(cam, 6)
    assert cam.daq.edges[:6] == [v["daq_frame"] for _, _, v in got]


def test_the_light_is_off_unless_images_are_wanted(cam):
    cam.open()
    cam.adjust({"led_percent": 80})
    time.sleep(0.2)
    assert cam.daq.led == 255  # before the first Live
    cam.configure([0, 0, W, H], 1, 0.03, "internal", 30)
    cam.start()
    frames(cam, 2)
    assert cam.daq.led == 51
    cam.stop()
    until(lambda: cam.daq.led == 255 and cam.daq.recording == 0)
    cam.start()
    frames(cam, 2)
    cam.close()
    assert cam.daq.led == 255 and cam.daq.opened == 0


def test_light_gain_and_focus_change_while_it_records(cam):
    started(cam, 10)
    frames(cam, 2)
    cam.adjust({"led_percent": 100, "gain": "High", "focus": -127})
    until(lambda: cam.daq.led == 0)
    until(lambda: [0xEE, 0x08, 0, 0x02] in cam.daq.got and [0x20, 0x05, 0x00, 0xCC, 0, 36] in cam.daq.got)
    last = frames(cam, 40)[-1]
    assert last[0].max() == 255 and last[2]["led_percent"] == 100 and last[2]["gain"] == "High"
    with pytest.raises(ValueError):
        cam.adjust({"gain": "Highest"})
    with pytest.raises(ValueError):
        cam.adjust({"led_percent": 101})
    assert cam.settings["led_percent"] == 100 and cam.settings["gain"] == "High"


def other(cam, model):
    """The same camera as another model."""
    drivers.apply(cam.cfg, model)
    c = Camera(cam.cfg, 0)
    c.daq = Daq(c.sensor_width, c.sensor_height)
    return c


def test_both_leds_go_on_and_off_together(cam):
    c = other(cam, "miniscope-v4-two-leds")
    try:
        c.open()
        c.adjust({"led_percent": 100, "led2_percent": 60})
        until(lambda: [0x20, 0x04, 0x03] in c.daq.got)
        before = c.daq.got[:c.daq.got.index([0x20, 0x04, 0x03])]
        assert all(p in before for p in ([0x20, 1, 255], [0x20, 2, 255], [0x58, 0, 255], [0x58, 1, 255]))  # dark when they are switched on
        assert not [p for p in c.daq.got if p[:2] == [0x20, 2] and p[2] != 255]
        c.configure([0, 0, W, H], 1, 0.03, "internal", 30)
        c.start()
        values = frames(c, 2)[-1][2]
        assert values["led_percent"] == 100 and values["led2_percent"] == 60
        assert [0x20, 1, 0] in c.daq.got and [0x20, 2, 102] in c.daq.got and [0x58, 1, 102] in c.daq.got
        c.stop()
        for led in ([0x20, 1], [0x20, 2], [0x58, 0], [0x58, 1]):
            until(lambda: [p for p in c.daq.got if p[:2] == led][-1][2] == 255)
    finally:
        c.close()


@pytest.mark.parametrize("model, fps", [("miniscope-v3", 60), ("miniscope-lfov", 22), ("miniscope-lfov-full", 10)])
def test_the_other_models_give_images_of_their_size(cam, model, fps):
    c = other(cam, model)
    try:
        c.open()
        c.adjust({"led_percent": 50})
        c.configure([0, 0, c.sensor_width, c.sensor_height], 1, 1 / fps, "internal", fps)
        c.start()
        image, _, values = frames(c, 2)[-1]
        assert image.shape == (c.sensor_height, c.sensor_width) and ("qw" in values) == c.scope["head_orientation"] and "led2_percent" not in values
        first = 4 + len(c.scope["init"])
        assert c.daq.got[:4] == 2 * [list(p) for p in (protocol.SLOW_LINK if model == "miniscope-v3" else protocol.FAST_LINK)]
        assert c.daq.got[4:first] == [list(p) for p in c.scope["init"]]
    finally:
        c.close()


def test_another_rate_than_the_one_set_is_told_once(cam, monkeypatch):
    monkeypatch.setattr("pyris.drivers.camera.miniscope.RATE_AFTER_S", 0.3)
    cam.daq.speed = 0.06  # at most 17 images/s
    started(cam, fps=30)
    frames(cam, 14)
    said = cam.news()
    assert len(said) == 1 and "not the 30 that are set" in said[0]


def test_lost_frames_leave_a_gap_in_the_numbers(cam):
    started(cam)
    frames(cam, 3)
    cam.daq.jump = 4
    numbers = [n for _, n, _ in frames(cam, 15)]
    assert numbers[-1] - numbers[0] == 14 + 4


def test_a_cable_that_comes_loose_does_not_end_the_recording(cam):
    started(cam, 40)
    frames(cam, 3)
    cam.daq.there = False
    until(lambda: any("nothing any more" in n for n in cam._news))
    cam.daq.got, cam.daq.led, cam.daq.words = [], 200, {}  # as after power on
    cam.daq.there = True
    until(lambda: any("connected again" in n for n in cam._news))
    while not cam.frames.empty():
        before = cam.frames.get()[1]
    first = frames(cam, 1)[0]
    assert cam.daq.led == 153 and cam.daq.got[:2] == [list(p) for p in protocol.SLOW_LINK]
    assert first[1] > 6 and first[2]["time_s"] > 0.1  # the gap was counted from the time
    assert len(cam.news()) == 2 and not cam.news()


def test_an_image_that_cannot_be_read_is_a_lost_one_and_no_broken_cable(cam):
    started(cam)
    before = frames(cam, 5)[-1][1]
    cam.daq.unreadable = 1
    until(lambda: not cam.daq.unreadable)
    got = [n for _, n, _ in frames(cam, 12)]
    assert got[-1] == before + 13 and not cam.news()  # one is missing, nothing was opened anew
    cam.daq.unreadable = 10 ** 6
    until(lambda: any("can be read" in n for n in cam._news))


def test_a_frame_number_that_stands_still_is_told_once(cam):
    cam.daq.numbers_stand = True
    started(cam)
    values = frames(cam, 30)[-1][2]
    assert values["sound"] == 0  # the orientation may be an old one too
    assert len([n for n in cam.news() if "stands still" in n]) == 1


def test_a_sensor_that_says_nothing_is_told_once(cam, monkeypatch):
    monkeypatch.setattr("pyris.drivers.camera.miniscope.SILENT_S", 0.2)
    cam.daq.quaternion = (0.0, 0.0, 0.0, 0.0)
    started(cam)
    frames(cam, 40)
    assert len([n for n in cam.news() if "No orientation" in n]) == 1


def test_a_daq_at_usb_2_is_said(cam, monkeypatch):
    import sys
    import types
    seen = [types.SimpleNamespace(vid=protocol.VENDOR, pid=protocol.PRODUCT_USB2, path="", index=0)]
    monkeypatch.setitem(sys.modules, "cv2_enumerate_cameras", types.SimpleNamespace(enumerate_cameras=lambda api: seen))
    monkeypatch.setitem(sys.modules, "cv2", types.SimpleNamespace(CAP_V4L2=200, CAP_MSMF=1400, CAP_DSHOW=700))
    with pytest.raises(_Lost, match="USB 2"):
        cam._find()


def test_what_is_missing_is_said(cam):
    cam.daq.there = False
    with pytest.raises(RuntimeError, match="no Miniscope DAQ"):
        cam.open()


def test_a_daq_without_a_miniscope_is_said(cam):
    cam.daq.answers = False
    with pytest.raises(RuntimeError, match="is the miniscope at its cable"):
        cam.open()


def test_a_light_that_cannot_be_switched_off_is_said(cam):
    started(cam)
    frames(cam, 2)
    cam.daq.there = False
    cam.stop()
    assert any("could not be switched off" in n for n in cam.news())


def test_what_it_cannot_do_is_refused(cam):
    for roi, binning, mode, fps in (([0, 0, 304, 608], 1, "internal", 30), ([0, 0, W, H], 2, "internal", 30), ([0, 0, W, H], 1, "external", 30),
                                    ([0, 0, W, H], 1, "internal", 17)):
        with pytest.raises((RuntimeError, ValueError)):
            cam.configure(roi, binning, 0.03, mode, fps)


def test_a_reader_that_is_late_loses_frames_by_number_and_holds_nothing_up(cam):
    cam.frames = queue.Queue(maxsize=3)
    started(cam)
    until(lambda: cam.frames.full())
    time.sleep(0.2)
    numbers = [n for _, n, _ in frames(cam, 8)]
    assert numbers[:3] == [1, 2, 3] and numbers[3] > 4


# ---------------------------------------------------------------------------- orientation, table of values
def test_angles_there_and_back():
    for h, p, r in ((0, 0, 0), (90, 10, -20), (350, -45, 170), (180, 80, 5)):
        np.testing.assert_allclose(orientation.angles(orientation.from_angles(h, p, r))[0], (h, p, r), atol=1e-6)
    assert np.isnan(orientation.angles([(np.nan,) * 4])).all() and np.isnan(orientation.angles([(0, 0, 0, 0)])).all()


def test_the_tilt_of_the_sensor_is_taken_out():
    """The sensor sits tilted on the head. Held level at any heading, the angles of the head come out, with the heading from there."""
    tilt = orientation.from_angles(0, 25, -10)
    def sensor(*head):
        return orientation._times(orientation.from_angles(*head), tilt)
    held = sensor(70, 0, 0)
    np.testing.assert_allclose(orientation.angles(orientation.level([held], held))[0], 0, atol=1e-6)
    for turn, pitch, roll in ((30, 0, 0), (0, 20, 0), (0, 0, 15), (40, -20, 10)):
        got = orientation.angles(orientation.level([sensor(70 + turn, pitch, roll)], held))[0]
        np.testing.assert_allclose((got - (turn, pitch, roll) + 180) % 360, 180, atol=1e-6)


def test_pitch_is_positive_when_the_nose_goes_up():
    """By turning the nose itself, not by the way back of the same formula. x to the front, z up."""
    nose = orientation._turned(orientation.from_angles(0, 20, 0), (1, 0, 0))
    assert nose[2] == pytest.approx(np.sin(np.radians(20)))
    right = orientation._turned(orientation.from_angles(0, 0, 15), (0, -1, 0))
    assert right[2] == pytest.approx(-np.sin(np.radians(15)))
    left = orientation._turned(orientation.from_angles(30, 0, 0), (1, 0, 0))
    assert left[1] > 0


@pytest.mark.parametrize("built_in", [0, 90, 180, 217])
def test_nose_down_says_what_is_pitch_and_what_is_roll(built_in):
    """However the sensor was built in, and whichever program's axes it has."""
    tilt = orientation._times(orientation.from_angles(built_in, 0, 0), orientation.from_angles(0, 12, -8))

    def sensor(*head):
        return tuple(orientation._times(orientation.from_angles(*head), tilt))
    held = sensor(70, 0, 0)
    nose = orientation.nose(held, sensor(100, -35, 0))  # turned a little on the way
    for held_now in (held, sensor(-120, 0, 0)):  # a new level pose of the same mounting keeps the nose
        for turn, pitch, roll in ((0, 20, 0), (0, 0, 15), (40, -20, 10)):
            start = 70 if held_now is held else -120
            got = orientation.angles(orientation.level([sensor(start + turn, pitch, roll)], held_now, nose))[0]
            np.testing.assert_allclose((got - (turn, pitch, roll) + 180) % 360, 180, atol=1e-6)
    with pytest.raises(ValueError, match="tilted"):
        orientation.nose(held, sensor(90, -5, 0))


def test_heading_without_jumps():
    np.testing.assert_allclose(orientation.unwrapped([350, 359, np.nan, 5, 15]), [350, 359, np.nan, 365, 375])


def test_table_of_values(tmp_path):
    f = ValuesFile(tmp_path / "new" / "a_miniscope.csv")
    assert not f.add(0, {"counter": 1, "values": {"time_s": 0.0, "gain": "Low"}}) and not f.add(1, {"counter": 2, "values": {"time_s": 0.05, "gain": "High"}}) and not f.close()
    with open(tmp_path / "new" / "a_miniscope.csv", newline="") as file:
        assert len(list(csv.reader(file))) == 3
    got = read(tmp_path / "new" / "a_miniscope.csv")
    assert list(got["time_s"]) == [0, 0.05] and list(got["gain"]) == ["Low", "High"]


def test_a_table_that_cannot_be_written_is_told_once(tmp_path):
    (tmp_path / "file").write_text("")
    f = ValuesFile(tmp_path / "file" / "a.csv")
    said = [f.add(k, {"counter": k, "values": {"x": k}}) for k in range(5)] + [f.close()]
    assert sum(bool(s) for s in said) == 1


# ------------------------------------------------------------------ a camera that records along
def test_an_arena_camera_records_along_without_a_wire(tmp_path):
    """The miniscope program says when the first image of each file came. The camera beside it begins and ends with that."""
    for library in ("av", "onnxruntime"):
        pytest.importorskip(library, reason="uv sync --extra behaviour")
    import copy

    from pyris.engine.behaviour.engine import BehaviourEngine
    from pyris.engine.behaviour.settings import BEHAVIOUR
    from pyris.engine.config import complete, defaults
    from pyris.engine.ephys.host import Host
    from pyris.engine.miniscope.engine import MiniscopeEngine
    cfg = complete(copy.deepcopy(defaults("miniscope")))
    cfg.update(_path=str(tmp_path / "rig.yaml"), _simulate=True, save_folder=str(tmp_path / "data"), records_folder=str(tmp_path / "records"))
    cfg["rig"] = {"engine": "miniscope", "title": "x"}
    cfg["storage"]["min_free_gb"] = 0
    e = MiniscopeEngine(cfg)
    b = copy.deepcopy(BEHAVIOUR)
    b.update(save_folder=str(tmp_path / "data"), min_free_disk_gb=0, _path=str(tmp_path / "rig.yaml"))
    b["hardware"].update(trigger_in="miniscope-start-signal", pulse_in="none")
    b["tracking"]["method"] = "arena"
    b["training"]["labels_folder"] = str(tmp_path / "labels")
    camera = BehaviourEngine(b, Host(e, "imaging"))
    try:
        e.wait_ready()
        camera.wait_ready()
        camera.listen()

        def until(done, seconds=30):
            end = time.monotonic() + seconds
            while not done():
                assert time.monotonic() < end, "took too long"
                e.poll()
                time.sleep(0.01)
        until(lambda: camera.now["fps"] > 10)
        assert not camera.recordings and camera._current is None
        e.start_recording(duration_s=3)
        until(lambda: e.state != "recording" and camera.recordings)
        assert not camera.signal_lost
        r = camera.recordings[0]
        (up, high), (down, low) = e._edges
        assert high and not low and down - up == pytest.approx(3.0, abs=0.3)
        assert r["seconds"] == pytest.approx(down - up, abs=0.01) and r["images"] == pytest.approx(30 * (down - up), abs=3)
        assert r["base"] == e.last_result["files"][0]
        assert [p for p in r["problems"]] == []
    finally:
        camera.shutdown()
        e.shutdown()


def test_the_camera_needs_the_miniscope_program(tmp_path):
    from pyris.drivers import connect
    with pytest.raises(Exception, match="page of its program"):
        connect({"hardware": {"trigger_in": "miniscope-start-signal"}}, "trigger_in")


def test_each_file_has_a_start_signal_of_its_own():
    from collections import deque

    from pyris.engine.miniscope.engine import MiniscopeEngine
    e = MiniscopeEngine.__new__(MiniscopeEngine)
    e._edges, e._armed, e._file, e._last_image, e._polled, e._poses = [], 100.0, -1, 0.0, 0.0, deque()

    class P:
        fps = 20.0
    e.job = {"kind": "record", "per_file": 10, "params": P}
    e._image_came(3, 99.0)  # of the run before
    assert e._edges == []
    for k in (0, 1, 2, 8, 9, 12, 13):  # 10 and 11 were lost
        e._image_came(k, 101 + k / 20)
    assert e._edges == [(101.0, True), (pytest.approx(101.59), False), (101.6, True)]
    e._polled = 200.0
    assert e.start_signal(1) == (e._edges[1:], 3, pytest.approx(101.65 + 0.025))  # nothing is known about the time after the last image
