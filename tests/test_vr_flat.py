"""The virtual reality on two flat displays that meet in a V, and four of them on one computer."""

import copy
import math
import os
import sys
import time
import types
from types import SimpleNamespace

import numpy as np
import pytest

from pyris import rigs
from pyris.engine.config import load_config
from pyris.engine.vr.engine import VREngine
from pyris.engine.vr.inputs import Inputs
from pyris.engine.vr.settings import VR, check, flat_of
from pyris.engine.vr.stimuli import Position, Sequence, screen_picture, stripes_picture, tunnel_picture
from test_vr import Task, ni, painter, sequence, until  # noqa: F401

RIG = "rig1-wf-1c-4x-aux vr"
PLACE = {"width_cm": 50.0, "height_cm": 30.0, "angle_deg": 90.0, "distance_cm": 25.0, "eye_height_cm": 12.0, "gap_cm": 2.0}
SIZE = (1600, 480)


def settings(real=False, **place):
    cfg = copy.deepcopy(VR)
    cfg["screen"].update(shape="flat", flat={**PLACE, **place})
    if real:
        cfg["hardware"]["vr_screen"] = "displays"
    return cfg


def draw(painter, cfg, **what):  # noqa: F811
    target = painter.context.simple_framebuffer(SIZE, components=3)
    painter.draw(target, {**screen_picture(cfg), **what})
    return np.frombuffer(target.read(components=3, alignment=1), np.uint8).reshape(*SIZE[::-1], 3)[::-1, :, 0].astype(float)


def pixel(right_deg, up_deg, place):
    """(column, row) where the straight line from the eye meets a display. Worked out from the corners of the display, not as the shader does it."""
    h, v = math.radians(right_deg), math.radians(up_deg)
    ray = np.array([math.cos(v) * math.sin(h), math.cos(v) * math.cos(h), math.sin(v)])
    side = 1 if right_deg > 0 else -1
    half = math.radians(place["angle_deg"]) / 2
    along = np.array([side * math.sin(half), -math.cos(half), 0.0])
    corner = np.array([0.0, place["distance_cm"], -place["eye_height_cm"]]) + along * place["gap_cm"] / 2
    s, u, w = np.linalg.solve(np.array([ray, -along, [0, 0, -1.0]]).T, corner)
    assert s > 0 and 0 < u < place["width_cm"] and 0 < w < place["height_cm"]
    return SIZE[0] / 2 * (1 + side * u / place["width_cm"]), SIZE[1] * (1 - w / place["height_cm"])


@pytest.mark.parametrize("place", [{}, {"angle_deg": 120.0, "distance_cm": 18.0, "gap_cm": 0.0}, {"angle_deg": 180.0}])
@pytest.mark.parametrize("at", [(35, 5), (-35, 5), (50, -8), (-20, 12)])
def test_a_patch_is_where_the_eye_expects_it(painter, place, at):  # noqa: F811
    cfg = settings(**place)
    cfg["screen"]["background"] = 0
    spot = {"scene": 3, "grating": (0.0, 0.0, math.pi / 2, 1.0), "patch_at": (*map(math.radians, at), 0.1)}  # white and small
    y, x = np.nonzero(draw(painter, cfg, **spot) > 128)
    want = pixel(*at, {**PLACE, **place})
    assert (x.min() + x.max() + 1) / 2 == pytest.approx(want[0], abs=6) and (y.min() + y.max() + 1) / 2 == pytest.approx(want[1], abs=4)


def test_the_tunnel_is_the_same_on_both_sides_and_moves_outwards(painter):  # noqa: F811
    cfg = settings()
    a, b = (draw(painter, cfg, **tunnel_picture(VR["tunnel"], units)) for units in (0.0, 0.3))
    assert (np.abs(a - a[:, ::-1]) > 5).mean() < 0.01  # the edges of floor and ceiling are smoothed at places that are not mirrored
    # what is on the right display moves further to the right, away from where the displays meet
    row = SIZE[1] // 2
    line, later = a[row, SIZE[0] // 2:], b[row, SIZE[0] // 2:]
    shift = [np.corrcoef(line[200:500], later[200 + s:500 + s])[0, 1] for s in range(-40, 41)]
    assert np.argmax(shift) - 40 > 0


def test_no_grey_line_where_the_displays_meet(painter):  # noqa: F811
    cfg = settings(gap_cm=8.0)
    picture = draw(painter, cfg, scene=2, grating=(0.0, 15.0, 0.0, 1.0))
    middle = SIZE[0] // 2
    for a, b in ((middle - 1, middle - 2), (middle, middle + 1)):
        assert np.abs(picture[:, a] - picture[:, b]).max() < 25


def test_nothing_is_shown_before_the_place_is_entered():
    cfg = settings(real=True, angle_deg=None, gap_cm=None)
    with pytest.raises(ValueError, match="the angle between the displays, the gap where they meet"):
        check(cfg)
    screen_picture(cfg)  # the grey can be drawn
    cfg["hardware"]["vr_screen"] = "simulated"
    assert flat_of(cfg)["angle_deg"] == VR["simulation"]["flat"]["angle_deg"]
    with pytest.raises(ValueError, match="The distance to the edge"):
        check(settings(distance_cm=0))


# ------------------------------------------------------------------ on the glass, as the present program of rig1-wf-1c-4x
def wave(half, right, up):
    """Of a grating with so many stripes over a display, to the right and up: (contrast, phase in stripes)."""
    h, w = half.shape
    y, x = np.mgrid[0:h, 0:w]
    v = 2 * ((half / 255 - 0.5) * np.exp(-2j * np.pi * (right * (x + 0.5) / w + up * (1 - (y + 0.5) / h)))).mean()
    return abs(v), np.angle(v) / 2 / np.pi


def turned(a, b):
    """b after a, in stripes, -0.5 to 0.5."""
    return (b - a + 0.5) % 1 - 0.5


def test_stripes_are_those_of_the_present_program(painter):  # noqa: F811
    """Measured on the pictures of its own code (GratingWindow.py, revision 608): 4 stripes over a display, phase 0.25 on the left one and -0.25 on
    the right one, 0.1396 stripes outwards for one volt, full contrast."""
    cfg = settings(width_cm=21.6)
    cfg["stimulus"] = "stripes"
    pictures = [draw(painter, cfg, **stripes_picture(VR["stripes"], volts * VR["stripes"]["cm_per_volt"])) for volts in (0, 1)]
    assert np.ptp(pictures[1], axis=0).max() <= 1  # upright, without a floor or a ceiling
    for side, start, way in ((slice(0, 800), 0.25, 0.1396), (slice(800, None), -0.25, -0.1396)):
        (contrast, before), (_, after) = (wave(p[:, side], 4, 0) for p in pictures)
        assert contrast > 0.95 / 2 and before == pytest.approx(start, abs=0.005) and turned(before, after) == pytest.approx(way, abs=0.002)


@pytest.mark.parametrize("deg", range(0, 360, 45))
def test_gratings_on_the_displays_move_as_in_the_present_program(painter, deg):  # noqa: F811
    """Also measured there: 4 stripes over the width and over the height, 3.73 Hz, 0 degrees moves down, 90 to the left. The voltages are its own."""
    cfg = settings(width_cm=21.6, gap_cm=0.08 * 21.6)
    cfg["stimulus"] = "screen_gratings"
    c = next(c for c in VR["screen_gratings"]["conditions"] if c["direction_deg"] == deg)
    assert c["volts"] == {0: 3.5, 45: 4, 90: 4.5, 135: 5, 180: 1.5, 225: 2, 270: 2.5, 315: 3}[deg]
    seq = sequence("screen_gratings", conditions=[c], gap_s=[0.0, 0.0])
    seq(0.0), seq(0.0)
    assert seq.on
    a, b = (draw(painter, cfg, **seq.picture(t)) for t in (0.0, 0.05))
    k = 4 * math.sin(math.radians(deg)), 4 * math.cos(math.radians(deg))
    phases = []
    for side in (slice(0, 800), slice(800, None)):
        (contrast, before), (_, after) = wave(a[:, side], *k), wave(b[:, side], *k)
        assert contrast > 0.44 and turned(before, after) == pytest.approx(3.73 * 0.05, abs=0.01)  # against the direction (sin, cos): 0 is down
        phases.append(before)
    # it goes on behind the gap: from the left to the right display 1.08 widths, as measured there
    theirs = {0: 0.0, 45: 0.061, 90: 0.329, 135: 0.061, 180: 0.0, 225: -0.061, 270: -0.329, 315: -0.061}[deg]
    assert abs(turned(turned(*phases), theirs)) < 0.02


def test_what_has_to_be_measured_depends_on_the_stimulus():
    nothing = dict.fromkeys(PLACE)
    cfg = settings(real=True, **{**nothing, "width_cm": 21.6})
    cfg["stimulus"] = "stripes"
    check(cfg)
    assert screen_picture(cfg)["display"][0] == 21.6
    cfg["stimulus"] = "screen_gratings"
    with pytest.raises(ValueError, match="yet: the gap where they meet. "):
        check(cfg)
    cfg["screen"]["flat"]["gap_cm"] = 0.5
    check(cfg)
    cfg["screen_gratings"]["same_over_height"] = False
    with pytest.raises(ValueError, match="yet: the height of a display. "):
        check(cfg)
    cfg["screen"]["shape"] = "ring"
    with pytest.raises(ValueError, match="flat displays only"):
        check(cfg)


def test_small_changes_are_dropped_or_kept():
    p = load_config(next(iter(rigs.rigs()[RIG].units.values())))["position"]
    assert p["keep_small_changes"] is False and VR["position"]["keep_small_changes"] is True
    ways = {}
    for keep in (False, True):
        position = Position()
        for volts in [0.012 * n for n in range(101)] + [1.2 + 0.014 * n for n in range(1, 11)]:
            way = position(volts, {**p, "keep_small_changes": keep, "units_per_volt": 1.0})
        ways[keep] = way
    assert ways[False] == pytest.approx(0.14) and ways[True] == pytest.approx(1.34, abs=0.014)


def test_a_common_sequence_depends_on_the_clock_only():
    """Two setups with pictures at different times and rates, one of which begins later, have the same grating with the same phase."""
    def begins(start, end, every, seed=7):
        q = Sequence("screen_gratings", VR["screen_gratings"], common=(seed, 100.0))
        return [(q.since, q.on, q.index, q.shown) for t in np.arange(start, end, every) if q(t)]
    first, later = begins(100.0, 700.0, 0.01), begins(400.0, 700.0, 0.05)
    assert later == first[-len(later):] and 40 < len(later) < len(first)
    assert begins(100.0, 700.0, 0.01, seed=8) != first


# ------------------------------------------------------------------ inputs of several setups on one board
@pytest.fixture
def board(monkeypatch):
    """Inputs whose process runs as a thread here, with a stand-in for the board. Two tasks on one board are refused, as by the driver."""
    import threading

    from pyris import drivers
    from pyris.engine.vr import inputs
    from pyris.engine.vr.device import PositionInput
    state = SimpleNamespace(error="", open=[], volts={"Dev1/ai0": 1.0, "Dev1/ai1": 2.0, "Dev2/ai0": 3.0}, threads=[])

    class Board(PositionInput):
        def open(self):
            if state.error:
                raise RuntimeError(state.error)
            name = self.lines[0][0].split("/")[0]
            assert name not in [b.name for b in state.open]
            self.name = name
            state.open.append(self)
            return f"NI board ({name})"

        def read_all(self):
            if state.error:
                raise RuntimeError(state.error)
            return [state.volts[line] for line, _ in self.lines]

        def close(self):
            state.open.remove(self)

    def connect(cfg, kind, lines):
        d = Board(cfg, lines)
        return d, d.open(), ""

    class Thread(threading.Thread):
        def __init__(self, target, args, name, daemon):
            super().__init__(target=target, args=args, name=name, daemon=daemon)
            state.threads.append(self)
    monkeypatch.setattr(drivers, "connect", connect)
    monkeypatch.setattr(inputs, "AGAIN_S", 0.05)
    state.inputs = Inputs()
    state.inputs._ctx = SimpleNamespace(Queue=state.inputs._ctx.Queue, Process=Thread)
    yield state
    state.inputs.close()
    assert not state.open


def of_line(line, real=True):
    cfg = settings()
    cfg["position"]["input"] = line
    if real:
        cfg["hardware"]["vr_position"] = "ni"
    return cfg


def test_inputs_of_one_board_are_read_together(board):
    a, b, c = (board.inputs.add(of_line(line)) for line in ("Dev1/ai0", "Dev1/ai1", "Dev2/ai0"))
    assert a.open() == "NI board (Dev1) (Dev1/ai0)" and b.open() and c.open()
    until(lambda: len(board.open) == 2)
    assert (a.read(), b.read(), c.read()) == (1.0, 2.0, 3.0)
    board.volts["Dev1/ai1"] = 5.0
    until(lambda: b.read() == 5.0)
    assert board.inputs.add(of_line("/dev1/AI0")).slot == a.slot  # the page of a setup was opened again
    assert board.inputs.add(of_line("Dev1/ai0", real=False)) is None and board.inputs.add(of_line("")) is None


def test_a_board_that_fails_is_told_and_opened_again(board):
    a = board.inputs.add(of_line("Dev1/ai0"))
    a.open()
    board.error = "unplugged"

    def failed():
        try:
            a.read()
        except RuntimeError as error:
            return "Dev1/ai0: unplugged" in str(error)
    until(failed)  # never an old value
    with pytest.raises(RuntimeError, match="unplugged"):
        a.open()
    board.error = ""
    until(lambda: not failed() and a.read() == 1.0)


def test_the_process_that_reads_is_started_again():
    inputs = Inputs()
    a = inputs.add(of_line("Dev1/ai0"))  # there is no board here
    try:
        with pytest.raises(RuntimeError) as error:
            a.open()
        assert "does not answer" not in str(error.value)
        first = inputs.process
        first.kill()
        until(lambda: inputs.process is not first and inputs.process.is_alive())
        second = inputs.process
    finally:
        inputs.close()
    assert not second.is_alive()


def test_the_ni_driver_reads_four_inputs_in_one_task(ni, monkeypatch):  # noqa: F811
    from pyris.drivers.vr_position.ni import NiPosition
    monkeypatch.setattr(Task, "read", lambda self: [1.0, 2.0])
    d = NiPosition(of_line("Dev1/ai0"), lines=[("Dev1/ai0", "RSE"), ("Dev1/ai1", "RSE")])
    assert d.open() == "NI PCIe-6321" and d.read_all() == [1.0, 2.0]
    d.close()
    assert len(Task.made) == 1 and [line for line, _ in Task.made[0].lines] == ["Dev1/ai0", "Dev1/ai1"] and Task.made[0].closed


# ------------------------------------------------------------------ the driver, with a stand-in for GLFW
@pytest.fixture
def screens(monkeypatch):
    """A PC with three screens: (x, y, width, height, Hz)."""
    known = [(0, 0, 1920, 1200, 60), (1920, 0, 1280, 720, 75), (3200, 0, 1280, 720, 75)]
    glfw = types.ModuleType("glfw")
    glfw.init = lambda: True
    glfw.get_monitors = lambda: list(range(len(known)))
    glfw.get_monitor_name = lambda m: f"Display {m + 1}"
    glfw.get_monitor_pos = lambda m: known[m][:2]
    glfw.get_video_mode = lambda m: SimpleNamespace(size=SimpleNamespace(width=known[m][2], height=known[m][3]), refresh_rate=known[m][4])
    monkeypatch.setitem(sys.modules, "glfw", glfw)
    return known


def displays(left, right):
    from pyris.drivers.vr_screen.displays import Displays
    cfg = settings(real=True)
    cfg["screen"].update(left_monitor=left, right_monitor=right)
    d, d.opened = Displays(cfg), []
    d._window = lambda size, mode, words, monitor=None, at=(0, 0): d.opened.append((size, monitor, at)) or 75.0
    return d


def test_one_picture_over_both_displays(screens):
    d = displays(2, 3)
    assert "2560 x 720 together at 75.0 Hz" in d.open() and d.opened == [((2560, 720), None, (1920, 0))]
    d = displays(2, None)  # joined by the graphics card
    d.open()
    assert d.opened == [((1280, 720), 1, (1920, 0))]


@pytest.mark.parametrize("left, right, words", [(None, None, "not entered"), (2, 2, "same screen"), (1, 2, "differ"), (3, 2, "to the right of"),
                                                (2, 7, "no screen 7")])
def test_displays_that_cannot_be_used_together(screens, left, right, words):
    with pytest.raises(RuntimeError, match=words):
        displays(left, right).open()


# ------------------------------------------------------------------ the four setups
def test_the_four_share_nothing():
    cfgs = {n: load_config(p) for n, p in rigs.rigs()[RIG].units.items()}
    assert list(cfgs) == ["A", "B", "C", "D"] and rigs.unit_problems(cfgs) == [] and not rigs.rigs()[RIG].ready
    assert all(c["screen"]["shape"] == "flat" and c["screen"]["flat"]["angle_deg"] is None for c in cfgs.values())
    cfgs["A"]["screen"].update(left_monitor=2, right_monitor=3)
    cfgs["B"]["screen"].update(left_monitor=3, right_monitor=4)
    cfgs["C"]["position"]["input"], cfgs["D"]["position"]["input"] = "Dev9/ai0", "/dev9/ai0"
    assert [p.split(" (")[0] for p in rigs.unit_problems(cfgs)] == ["C and D have the same input for the position", "A and B have the same screen"]


def test_one_window_for_the_four(tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtCore, QtWidgets

    from labstyle import apply_plot_style, apply_style
    from pyris.gui import units_window
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    apply_plot_style()
    load = units_window.load_config

    def own(path):
        return {**load(path), "_path": str(tmp_path / path.parent.name / "rig.yaml")}
    monkeypatch.setattr(units_window, "load_config", own)
    monkeypatch.setattr(units_window.profiles, "last_used", lambda path: "")
    monkeypatch.setattr(units_window.profiles, "remember", lambda *a: None)
    monkeypatch.setattr(QtWidgets.QMessageBox, "question", lambda *a: QtWidgets.QMessageBox.StandardButton.Yes)
    w = units_window.window_class("vr")(rigs.rigs()[RIG], True)
    w.show()

    def wait(done):
        until(done, 60, lambda: (app.processEvents(), time.sleep(0.002)))
    try:
        assert all(isinstance(x.engine, VREngine) and x.flat for x in w.wins.values())
        wait(lambda: all(x.rec_btn.isEnabled() for x in w.wins.values()))
        w.tiles["D"].box.setChecked(False)
        w.wins["A"].place["angle_deg"].setValue(110)
        w._tick()
        w.buttons["rec_btn"].click()
        assert [x.engine.showing for x in w.wins.values()] == ["stripes", "stripes", "stripes", ""]
        wait(lambda: all(w.wins[n].engine.numbers()["units"] > 0.2 for n in "ABC"))
        w.wins["B"].engine.process.kill()
        wait(lambda: w.wins["B"].engine.ended)
        before = w.wins["C"].engine.numbers()["pictures"]
        wait(lambda: w.wins["C"].engine.numbers()["pictures"] > before + 10)
        assert w.wins["A"].cfg["screen"]["flat"]["angle_deg"] == 110 and w.wins["C"].cfg["screen"]["flat"]["angle_deg"] is None
        assert w.ask_before_closing()[1].startswith("Setup A, C: running")
        w._tick()
        w.buttons["stop_btn"].click()
        assert not any(x.engine.showing for x in w.wins.values())
        # the same gratings in all, also in one that is started later
        a, c, d = (w.wins[n] for n in "ACD")
        for x in (a, c, d):
            x.kind.setCurrentIndex(x.kind.findData("screen_gratings"))
        c.screen_gratings.settings.update(stimulus_s=[0.3, 0.5], gap_s=[0.1, 0.2])  # as its form does
        w._tick()
        assert not w.own.isChecked() and a.cfg["screen_gratings"] == d.cfg["screen_gratings"] == c.cfg["screen_gratings"]
        assert d.screen_gratings.settings is d.cfg["screen_gratings"] and d.forms.currentWidget() is d.screen_gratings

        def shown(x):
            return [line[2].split(": ", 1)[1] for line in x.engine.log if line[1] == "SHOWN"]
        a.engine.start(), c.engine.start()
        wait(lambda: a.engine.numbers()["shown"] > 3)
        d.engine.start()
        wait(lambda: len(shown(d)) > 6)
        n = min(len(shown(a)), len(shown(c)))
        assert shown(a)[:n] == shown(c)[:n]
        assert " | ".join(shown(d)[1:5]) in " | ".join(shown(a))
        # changed while the others show the old ones
        d.cfg["screen_gratings"]["blank"] = 100
        with pytest.raises(RuntimeError, match="Setup A, C: showing with the settings from before"):
            d.engine.start()
        w.own.setChecked(True)
        d.engine.start()
        d.cfg["screen_gratings"]["blank"] = 90
        w._tick()
        assert a.cfg["screen_gratings"]["blank"] == 100 and d.cfg["own_gratings"] and w._sequence("D", "screen_gratings") is None
        w.own.setChecked(False)
        assert d.cfg["screen_gratings"]["blank"] == 100 and not a.cfg["own_gratings"]
        a.kind.setCurrentIndex(a.kind.findData("stripes"))
        assert not a.slow.isHidden() and not a.slow.isChecked() and c.slow.isHidden()
        a.slow.click()
        assert a.cfg["position"]["keep_small_changes"] and not c.cfg["position"]["keep_small_changes"]
    finally:
        w._closing = False
        w.close()
        w.deleteLater()
        app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    assert not any(x.engine.process.is_alive() for x in w.wins.values())
