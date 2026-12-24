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
from pyris.engine.vr.settings import VR, check, flat_of
from pyris.engine.vr.stimuli import screen_picture, tunnel_picture
from test_vr import painter, until  # noqa: F401

RIG = "rig1-wf-1c-4x-vr"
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
    assert all(c["screen"]["shape"] == "flat" and set(c["screen"]["flat"].values()) == {None} for c in cfgs.values())
    cfgs["A"]["screen"].update(left_monitor=2, right_monitor=3)
    cfgs["B"]["screen"].update(left_monitor=3, right_monitor=4)
    cfgs["C"]["position"]["input"], cfgs["D"]["position"]["input"] = "Dev9/ai0", "/dev9/ai1"
    assert [p.split(" (")[0] for p in rigs.unit_problems(cfgs)] == ["C and D have the same board for the position", "A and B have the same screen"]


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
        assert [x.engine.showing for x in w.wins.values()] == ["tunnel", "tunnel", "tunnel", ""]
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
    finally:
        w._closing = False
        w.close()
        w.deleteLater()
        app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    assert not any(x.engine.process.is_alive() for x in w.wins.values())
