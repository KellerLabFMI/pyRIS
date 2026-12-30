"""The virtual reality: position, sequence of gratings, the shader beside pictures of the present programs, engine and window."""

import copy
import json
import math
import os
import signal
import subprocess
import sys
import time
import types
from pathlib import Path

import numpy as np
import pytest

from pyris.engine.vr.device import Painter
from pyris.engine.vr.engine import VREngine
from pyris.engine.vr.settings import CALIBRATION, VR, check, volts_of
from pyris.engine.vr.stimuli import GREY, Position, Sequence, ring_picture, tunnel_picture

P = VR["position"]


# ------------------------------------------------------------------ position
def test_position_goes_on_where_the_voltage_jumps():
    way = np.arange(0, 70, 0.7)
    for sign in (1, -1):
        p = Position()
        got = [p(float((sign * w + 10) % 20 - 10), P) for w in way]
        assert got == pytest.approx(list(sign * way * 0.4))


def test_the_first_voltage_is_the_start():
    p = Position()
    assert p(7.3, P) == 0 and p(8.3, P) == pytest.approx(0.4)


def test_slow_running_is_not_lost_and_noise_does_not_move():
    p = Position()
    for i in range(1001):
        slow = p(i * 0.004, P)  # less than the dead band from picture to picture
    assert slow == pytest.approx(4.0 * 0.4, abs=0.05 * 0.4)
    p, rng = Position(), np.random.default_rng(1)
    p(0.0, P)
    assert {p(float(v), P) for v in rng.uniform(-0.04, 0.04, 1000)} == {0.0}


def test_noise_of_the_input_is_measured_over_the_last_seconds():
    p = Position()
    p.spread(0.0, 3.0)
    assert p.spread(1.0, 1.0) == 2.0 and p.spread(5.5, 1.1) == pytest.approx(0.1)


# ------------------------------------------------------------------ sequence
def sequence(kind="gratings", **changes):
    return Sequence(kind, {**copy.deepcopy(VR[kind]), **changes}, np.random.default_rng(3))


def test_durations_and_marker():
    s, begun = sequence(), []
    for t in np.arange(0, 3000, 1 / 60):
        if s(t):
            begun.append((t, s.on, s.index, s.volts(2)))
    assert not begun[0][1] and [b[1] for b in begun[:4]] == [False, True, False, True]
    gaps = np.diff([b[0] for b in begun])
    assert 3 <= gaps[::2].min() and gaps[::2].max() < 6.02 and 4 <= gaps[1::2].min() and gaps[1::2].max() < 8.02
    for _, on, i, volts in begun:
        assert volts == ([VR["gratings"]["conditions"][i]["volts"]] * 2 if on else [0.0, 0.0])
    assert {i for _, on, i, _ in begun if on} == set(range(8)) and s.shown == sum(b[1] for b in begun)


def test_blocks_show_each_condition_once():
    s, seen = sequence("patches"), []
    for t in np.arange(0, 400, 0.05):
        if s(t) and s.on:
            seen.append(s.index)
    assert len(seen) > 40 and all(sorted(seen[i:i + 4]) == [0, 1, 2, 3] for i in range(0, len(seen) - 3, 4))


def test_the_grating_moves_from_its_start_and_the_gap_is_grey():
    s = sequence(gap_s=[1.0, 1.0], stimulus_s=[5.0, 5.0], temporal_frequency_hz=0.5)
    s(10.0)
    assert s.picture(10.5) == {"scene": GREY, "blank": 157 / 255}
    s(11.0)
    assert s.picture(11.0)["grating"][2] == 0 and s.picture(11.5)["grating"][2] == pytest.approx(math.pi / 2)


def test_the_next_grating_stands_before_it_moves():
    s = sequence(gap_s=[1.0, 1.0], standing_between=True)
    s(0.0)
    waiting = s.picture(0.9)
    s(1.0)
    assert waiting["grating"] == s.picture(1.0)["grating"]


def test_a_condition_wins_over_the_common_value():
    s = sequence("patches", conditions=[{"direction_deg": 90, "volts": [1, 2], "right_deg": 30.0}], gap_s=[0.0, 0.0])
    s(0.0)
    s(0.1)
    assert s.volts(2) == [1.0, 2.0] and s.picture(0.1)["patch_at"] == pytest.approx((math.radians(30), 0, 1))


def test_settings_that_cannot_be_used():
    check(copy.deepcopy(VR))
    for section, key, value, words in (("screen", "outer_radius", 0.2, "outer radius"), ("tunnel", "period", 0, "stripe"),
                                       ("gratings", "stimulus_s", [3.0, 2.0], "longest"), ("gratings", "conditions", [], "no condition"),
                                       ("patches", "conditions", [{"direction_deg": 0, "volts": 7}], "voltage"),
                                       ("gratings", "conditions", [{"direction_deg": 0, "radius": 7}], "radius is not known"),
                                       ("position", "units_per_volt", float("nan"), "per volt")):
        cfg = copy.deepcopy(VR)
        cfg["marker"]["lines"] = ["Dev1/ao0"]
        cfg[section][key] = value
        with pytest.raises(ValueError, match=words):
            check(cfg)
    assert volts_of({"volts": 2}, 3) == [2.0] * 3


# ------------------------------------------------------------------ the shader
@pytest.fixture(scope="module")
def painter():
    # GitHub draws it on Linux, without a graphics card: there nothing may be left out without a word
    missing = pytest.fail if os.environ.get("GITHUB_ACTIONS") and sys.platform == "linux" else pytest.skip
    try:
        import moderngl
    except ImportError:
        missing("moderngl is not installed (extra vr-screen)")
    for how in ({}, {"backend": "egl"}):
        try:
            context = moderngl.create_standalone_context(require=330, **how)
            break
        except Exception as error:
            why = error
    else:
        missing(f"no OpenGL 3.3 on this computer: {why}")
    return Painter(context)


def draw(painter, size=(1024, 768), channel=0, **what):
    target = painter.context.simple_framebuffer(size, components=3)
    painter.draw(target, {**ring_picture({**VR["screen"], **what.pop("screen", {})}), **what})
    return np.frombuffer(target.read(components=3, alignment=1), np.uint8).reshape(*size[::-1], 3)[::-1, :, channel].astype(float)


def grating(direction, frequency):
    return math.radians(direction), frequency, 0.0, 1.0


@pytest.mark.parametrize("name, what, alike", [
    ("tunnel", tunnel_picture(VR["tunnel"], 7.3), 0.99),
    # their texture of 256 steps is half a step off, which shifts these stripes a little
    ("grating_0", {"scene": 2, "grating": grating(0, 15.0)}, 0.985),
    ("grating_45", {"scene": 2, "grating": grating(45, 15.0)}, 0.93),
    ("patch", {"scene": 3, "grating": grating(45, 2.0), "patch_at": (math.radians(60), math.radians(20), 1.0)}, 0.985)])
def test_pictures_are_those_of_the_present_programs(painter, name, what, alike):
    """data/vr_present_programs.npz: made with the Panda3D programs (revision 627), at a quarter of 1024 x 768. Drawn again on 2026-12-24 with
    Panda3D 1.10.16: Infinite_VR at 7.3, movgrating_VR (15 periods, 0 and 45 degrees), VR_APC/localGratings_VR (60 and 20 degrees, size 1)."""
    theirs = np.load(Path(__file__).parent / "data" / "vr_present_programs.npz")[name].astype(float)
    ours = draw(painter, **what).reshape(192, 4, 256, 4).mean((1, 3))
    there = (theirs > 0) | (ours > 0)
    assert np.corrcoef(ours[there], theirs[there])[0, 1] > alike
    assert np.corrcoef(ours[:, ::-1][there], theirs[there])[0, 1] < alike - 0.02  # left and right are not exchanged


def test_the_ring_can_be_moved(painter):
    grey = {"scene": 0, "blank": 1.0, "background": 1.0}
    y, x = np.nonzero(draw(painter, **grey, screen={"centre_x": 0.25, "centre_y": -0.125}))
    assert (x.min() + x.max() + 1) / 2 == pytest.approx(512 + 96, abs=1) and (y.min() + y.max() + 1) / 2 > 384


def test_the_calibration_image_shows_the_directions(painter):
    """Its lines are where the ring has these directions: ahead at the bottom, to the right at the right, and the height of the eye in the middle of the ring."""
    image = draw(painter, scene=10)
    middle, half = 0.5 * (0.245 + 0.98) * 384, 384

    def around(deg, radius):  # ahead is at the bottom, right at the right
        a = math.radians(deg - 90) - (math.radians(15) - math.asin(0.25))  # the middle of a tile is half a degree off, as on the model of the ring
        return image[int(half - radius * math.sin(a)), int(512 + radius * math.cos(a))]
    assert all(around(d, middle) > 200 for d in (*range(0, 360, 30), 175, 178, 182, 185))  # the eye's height, all around, also where the ends of the picture meet
    assert all(around(d, middle + 20) > 200 for d in (0, 90, 180, 270))
    assert all(around(d + 7, middle + 20) < 100 for d in (0, 90, 180, 270))
    assert all(around(d, 0.245 * 384 + 2) > 200 and around(d, 0.98 * 384 - 2) > 200 for d in range(3, 360, 15))  # both edges
    assert image[384, 512] == image[5, 5] == 0
    moved = draw(painter, scene=10, screen={"mirrored": True})
    assert np.abs(moved[:, ::-1] - image).mean() < 1


# ------------------------------------------------------------------ engine and window
def until(condition, seconds=20, meanwhile=lambda: None):
    t = time.monotonic()
    while not condition():
        assert time.monotonic() - t < seconds, "took too long"
        meanwhile()
        time.sleep(0.01)


@pytest.fixture
def engine():
    cfg = copy.deepcopy(VR)
    cfg["marker"]["lines"] = ["Dev1/ao0"]
    cfg["gratings"].update(gap_s=[0.05, 0.05], stimulus_s=[0.1, 0.1])
    e = VREngine(cfg)
    e.wait_ready()
    yield e
    e.shutdown()


def test_engine_shows_and_stops(engine):
    e = engine
    assert e.state == "idle" and set(e.labels) == {"vr_screen", "vr_position", "vr_marker"}
    e.start()
    until(lambda: e.numbers()["units"] > 0.5)
    assert e.state == "live" and 40 < e.numbers()["rate_hz"] < 80
    e.cfg["stimulus"] = "gratings"
    e.start()
    until(lambda: e.numbers()["shown"] >= 3)
    until(lambda: any(level == "SHOWN" and "Grating 3" in text for _, level, text in e.log))
    e.stop()
    until(lambda: not e.numbers()["showing"])
    assert e.state == "idle"
    items = e.shutdown().items
    assert [i.state for i in items] == ["done"] and not e.process.is_alive()
    assert not any(level == "ERROR" for _, level, _ in e.log)


def test_the_calibration_image_leaves_the_stimulus_chosen(engine):
    e = engine
    e.cfg["stimulus"] = "gratings"
    e.calibrate()
    until(lambda: e.numbers()["showing"])
    e.turn("across")  # at once, also while it is shown
    assert e.state == "live" and e.showing == CALIBRATION and e.cfg["stimulus"] == "gratings"
    time.sleep(0.3)
    assert e.numbers()["shown"] == 0 and not any(level in ("SHOWN", "WARN", "ERROR") for _, level, _ in e.log)
    e.start()
    until(lambda: e.numbers()["shown"] >= 1)
    e.calibrate()
    e.stop()
    until(lambda: not e.numbers()["showing"])
    e.cfg["stimulus"] = CALIBRATION
    with pytest.raises(ValueError):
        check(e.cfg)
    e.cfg["stimulus"] = "gratings"


def test_unusable_settings_are_not_shown(engine):
    engine.cfg["tunnel"]["period"] = 0
    with pytest.raises(ValueError):
        engine.start()
    assert engine.state == "idle"


PROGRAM = """
import json, sys, time
from pyris.engine.vr.engine import VREngine
if __name__ == "__main__":
    e = VREngine(json.loads(sys.argv[1]))
    while e.starting:
        time.sleep(0.01)
    if not e.device_error:
        e.start()
    print(e.process.pid, e.device_error, flush=True)
    time.sleep(60)
"""


@pytest.mark.parametrize("screen", [True, False])
def test_the_picture_ends_when_the_program_with_the_window_is_killed(screen):
    """Otherwise it stays on the screens, and the next pyRIS gets neither them nor the board. Without a screen the process waits for a command."""
    cfg = copy.deepcopy(VR)
    if not screen:
        cfg["hardware"]["vr_screen"] = "no such screen"
    program = subprocess.Popen([sys.executable, "-c", PROGRAM, json.dumps(cfg)], stdout=subprocess.PIPE, text=True)
    pid, problem = program.stdout.readline().strip().partition(" ")[::2]
    assert bool(problem) != screen
    program.kill()
    program.wait()
    try:
        program.communicate(timeout=20)  # its output is open as long as one of its processes lives
    except subprocess.TimeoutExpired:
        os.kill(int(pid), signal.SIGTERM)
        raise


def test_a_process_that_is_gone_is_told(engine):
    engine.start()
    engine.process.terminate()
    until(lambda: engine.ended)
    assert engine.state == "idle" and any(level == "ERROR" and "Restart the program" in text for _, level, text in engine.log)
    with pytest.raises(RuntimeError, match="has ended"):
        engine.start()
    assert engine.shutdown().failed


def test_missing_entries_are_an_error_not_a_simulated_device():
    cfg = copy.deepcopy(VR)
    cfg["hardware"].update(vr_screen="projector", vr_position="ni")
    e = VREngine(cfg)
    try:
        with pytest.raises(RuntimeError, match="screen.monitor"):
            e.wait_ready()
        assert "position.input" in e.errors["vr_position"] and "vr_screen" not in e.labels
        with pytest.raises(RuntimeError, match="projector"):
            e.start()
        e.connect()
        until(lambda: not e.starting)
        assert e.errors
    finally:
        assert not e.shutdown().failed


def test_window(engine, monkeypatch, tmp_path):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets

    from pyris.gui.vr.window import VRWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    engine.cfg["_path"] = str(tmp_path / "rig.yaml")
    w = VRWindow(engine)
    try:
        assert w.rec_btn.isEnabled() and not w.stop_btn.isEnabled()
        w.kind.setCurrentIndex(w.kind.findData("gratings"))
        w.gratings.sf.setValue(10)
        table = w.gratings.table
        table.item(0, 1).setText("nonsense")
        assert table.item(0, 1).text() == "3.5"
        table.item(0, 1).setText("2.5")
        table.setCurrentCell(0, 0)
        table.add()
        assert engine.cfg["gratings"]["conditions"][8] == {"direction_deg": 0, "volts": 2.5}
        w.ring["outer_radius"].setValue(0.1)  # smaller than the inner one
        assert w.ring["outer_radius"].value() == engine.cfg["screen"]["outer_radius"] == 0.98
        w.rec_btn.click()
        until(lambda: engine.numbers()["shown"] >= 2, meanwhile=app.processEvents)
        w._tick()
        assert w.state_shown() == ("active", "Gratings, not saving") and w.problem_text() == ""
        assert not w.screen_panel.calibrate.isEnabled()  # not in place of a stimulus, by mistake
        w.stop_btn.click()
        w._tick()
        assert not w.stop_btn.isEnabled()
        w.screen_panel.calibrate.click()
        w._tick()
        assert engine.showing == CALIBRATION and w.state_shown() == ("active", "Calibration image, not saving")
        assert w.rec_btn.text() == "Show" and w.screen_panel.calibrate.isChecked()
        w.screen_panel.calibrate.click()
        w._tick()
        assert engine.showing == "" and not w.screen_panel.calibrate.isChecked()
    finally:
        w.timer.stop()
        w.ended = w._may_close = True
        w.close()


# ------------------------------------------------------------------ the real drivers, with a stand-in for the maker's package
class Task:
    made: list = []

    def __init__(self):
        self.written, self.closed, self.lines = [], False, []
        self.ao_channels = types.SimpleNamespace(add_ao_voltage_chan=lambda line, **k: self.lines.append((line, k)))
        self.ai_channels = types.SimpleNamespace(add_ai_voltage_chan=lambda line, **k: self.lines.append((line, k)))
        Task.made.append(self)

    def start(self): pass
    def read(self): return 1.25
    def write(self, v): self.written.append(v)
    def close(self): self.closed = True


@pytest.fixture
def ni(monkeypatch):
    Task.made = []
    system = types.SimpleNamespace(Device=lambda name: types.SimpleNamespace(product_type="PCIe-6321"))
    constants = types.SimpleNamespace(TerminalConfiguration={"RSE": "rse"})
    package = types.SimpleNamespace(Task=Task, system=system, constants=constants)
    for name, module in (("nidaqmx", package), ("nidaqmx.system", system), ("nidaqmx.constants", constants)):
        monkeypatch.setitem(sys.modules, name, module)


def test_ni_drivers(ni):
    from pyris.drivers.vr_marker.ni import NiMarker
    from pyris.drivers.vr_position.ni import NiPosition
    cfg = copy.deepcopy(VR)
    cfg["position"]["input"], cfg["marker"]["lines"] = "Dev1/ai0", ["Dev1/ao0", "Dev2/ao3"]
    p = NiPosition(cfg)
    assert "Dev1/ai0" in p.open() and p.read() == 1.25
    p.close()
    m = NiMarker(cfg)
    m.open()
    m.write([1.5, 3])
    m.close()
    assert Task.made[0].lines[0][1]["terminal_config"] == "rse"
    assert [t.written for t in Task.made[1:]] == [[0.0, 1.5, 0.0], [0.0, 3.0, 0.0]] and all(t.closed for t in Task.made)
