"""The picture of the virtual reality turned and flipped, on another screen, and the replica of what the animal sees."""

import copy
import math
import multiprocessing as mp
import time

import numpy as np
import pytest

from pyris.engine.vr import replica
from pyris.engine.vr.engine import VREngine
from pyris.engine.vr.settings import VR, check, sees, turned
from pyris.engine.vr.stimuli import screen_picture
from test_vr import painter, until  # noqa: F401
from test_vr_flat import PLACE

GRATING = {"scene": 2, "grating": (math.radians(45), 15.0, 0.4, 1.0)}
AS_ARRAY = {"left": lambda a: np.rot90(a), "right": lambda a: np.rot90(a, -1), "across": np.fliplr, "over": np.flipud}


def settings(shape="ring", **screen):
    cfg = copy.deepcopy(VR)
    cfg["screen"].update(shape=shape, flat=dict(PLACE), **screen)
    return cfg


def draw(painter, cfg, size, view=0, looks=(1.0, -1.0, 1.0), **what):  # noqa: F811
    return painter.copy({**screen_picture(cfg), **what, "view": view, "looks": looks}, size).astype(float)


# ------------------------------------------------------------------ turned and flipped
@pytest.mark.parametrize("shape", ["ring", "flat"])
@pytest.mark.parametrize("buttons", [["left"], ["right"], ["across"], ["over"], ["right", "across"], ["across", "right"], ["over", "left", "left", "across"]])
def test_each_button_turns_the_picture_as_it_is_now(painter, shape, buttons):  # noqa: F811
    cfg = settings(shape)
    size = (400, 400) if shape == "ring" else (800, 400)
    want = draw(painter, cfg, size, **GRATING)
    displays = [want] if shape == "ring" else [want[:, :400], want[:, 400:]]  # each display by itself: left stays left
    for how in buttons:
        cfg["screen"].update(turned(cfg["screen"], how))
        displays = [AS_ARRAY[how](d) for d in displays]
    check(cfg)
    ours, want = draw(painter, cfg, size, **GRATING), np.hstack(displays)
    assert (np.abs(ours - want) > 60).mean() < 0.01  # only at edges, which are smoothed at other places
    assert np.corrcoef(ours.ravel(), want.ravel())[0, 1] > 0.99


def test_buttons_that_undo_each_other():
    screen = {"rotate_deg": 90, "mirrored": True}
    for pair in (("left", "right"), ("across", "across"), ("over", "over")):
        now = dict(screen)
        for how in pair:
            now = turned(now, how)
        assert now == screen
    cfg = settings(rotate_deg=45)
    with pytest.raises(ValueError):
        check(cfg)


@pytest.mark.parametrize("deg, mirrored", [(0, True), (180, False), (180, True)])
def test_no_line_where_flipped_displays_meet(painter, deg, mirrored):  # noqa: F811
    picture = draw(painter, settings("flat", rotate_deg=deg, mirrored=mirrored), (1600, 480), scene=2, grating=(0.0, 15.0, 0.0, 1.0))
    for a, b in ((799, 798), (800, 801)):
        assert np.abs(picture[:, a] - picture[:, b]).max() < 25


# ------------------------------------------------------------------ what the animal sees
@pytest.mark.parametrize("shape, at", [("ring", (0, 0)), ("ring", (60, 20)), ("ring", (-100, -15)), ("flat", (35, 5)), ("flat", (-20, -10))])
@pytest.mark.parametrize("deg", [0, 90])
def test_the_replica_shows_a_patch_in_its_direction(painter, shape, at, deg):  # noqa: F811
    cfg = settings(shape, background=0, rotate_deg=deg, turn_deg=20.0 if shape == "ring" else 0.0)  # however the picture is turned
    side, low, high = replica.LOOKS[shape]
    w, h = 1200, 400
    spot = {"scene": 3, "grating": (0.0, 0.0, math.pi / 2, 1.0), "patch_at": (*map(math.radians, at), 0.1)}
    y, x = np.nonzero(draw(painter, cfg, (w, h), 1, tuple(map(math.radians, (side, low, high))), **spot) > 128)
    assert ((x.min() + x.max() + 1) / 2 / w * 2 - 1) * side == pytest.approx(at[0], abs=1.2)
    assert high - (y.min() + y.max() + 1) / 2 / h * (high - low) == pytest.approx(at[1], abs=1.2)


def test_it_is_known_if_enough_was_measured():
    assert sees(settings("ring")) and sees(settings("flat"))
    cfg = settings("flat")
    cfg["hardware"]["vr_screen"], cfg["screen"]["flat"]["angle_deg"], cfg["stimulus"] = "displays", None, "stripes"
    assert not sees(cfg)


def test_numbers_go_through_the_memory():
    v = replica.Values(mp.get_context("spawn"))
    assert v.get() is None
    picture = {**screen_picture(settings("flat")), **GRATING, "tunnel": (6.0, 12.0, 5.0, 0.0), "position": 1.25}
    v.put(picture)
    got = v.get()
    assert set(got) == set(replica.NUMBERS)
    for name, value in picture.items():
        assert got[name] == pytest.approx(value)


# ------------------------------------------------------------------ its process
@pytest.fixture
def engine(monkeypatch):
    e = VREngine(settings())
    e.wait_ready()
    yield e
    e.shutdown()


def test_the_replica_rests_and_the_projector_does_not_need_it(engine):
    e = engine
    assert e.replica.process is None  # nobody has looked
    e.cfg["stimulus"] = "gratings"
    e.start()
    until(lambda: e.picture("animal") is not None or e.replica.problem)
    if e.replica.problem:
        pytest.skip(e.replica.problem)
    until(lambda: e.picture("animal").max() > 0)
    assert e.picture("animal").shape == replica.SIZES["ring"]["animal"][::-1] and e.picture().shape == replica.SIZES["ring"]["projector"][::-1]
    drawn = e.replica._memory.drawn
    time.sleep(replica.LOOKED_S + 0.3)
    before = drawn.value
    time.sleep(0.3)
    assert drawn.value == before  # nobody looks
    e.picture()
    until(lambda: drawn.value > before)
    e.replica.process.kill()
    until(lambda: e.replica.problem)
    shown = e.numbers()["pictures"]
    until(lambda: e.numbers()["pictures"] > shown + 30, 5)
    assert e.state == "live" and not e.ended


def test_the_picture_is_not_moved_while_a_stimulus_is_shown(engine):
    e = engine
    e.start()
    with pytest.raises(RuntimeError, match="Stop it before"):
        e.move_to({"monitor": 1})
    e.turn("right")  # this is possible
    assert e.cfg["screen"]["rotate_deg"] == 90
    e.stop()
    e.move_to({"monitor": 99})  # not there
    until(lambda: not e.starting)
    assert "vr_screen" in e.errors and e.cfg["screen"]["monitor"] == 0 and e.on_screens() == {"monitor": 99}
    e.move_to({"monitor": 0})
    until(lambda: not e.starting)
    assert e.labels["vr_screen"] == "Simulated projector" and not e.errors


def test_only_a_screen_that_is_tried_may_run_without_waiting():
    from pyris.drivers.vr_screen.projector import Projector
    p = Projector(settings())
    assert p._accept(59.9, 60, "screen 2") == 59.9 and p.waits
    with pytest.raises(RuntimeError, match="V-Sync"):
        p._accept(900.0, 60, "screen 2")
    p.strict = False
    assert p._accept(900.0, 75, "screen 2") == 75 and not p.waits
    assert p._accept(900.0, 0, "screen 2") == 60 and p.period_s == pytest.approx(1 / 60)


@pytest.mark.parametrize("shape", ["ring", "flat"])
def test_the_page(shape, monkeypatch, tmp_path):
    from PySide6 import QtWidgets
    from pyris.gui.vr.window import VRWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    cfg = settings(shape)
    cfg["_path"] = str(tmp_path / "rig.yaml")
    e = VREngine(cfg)
    e.wait_ready()
    w = VRWindow(e)
    try:
        w.show()
        panel = w.screen_panel
        own = w.screen().geometry().topLeft()
        monkeypatch.setattr(e, "screens", lambda: [{"name": "Desk", "width": 800, "height": 600, "hz": 60, "at": [own.x(), own.y()]},
                                                   {"name": "Projector", "width": 1024, "height": 768, "hz": 60, "at": [5000, 0]}])
        moved, said = [], []
        monkeypatch.setattr(e, "move_to", lambda numbers: moved.append(numbers))
        panel.flash = said.append
        w._tick()
        key = "left_monitor" if shape == "flat" else "monitor"
        c = panel.choice[key]
        assert [c.itemData(i) for i in range(c.count())] == [0, 1, 2] and "Projector" in c.itemText(2)
        c.setCurrentIndex(1)
        c.activated.emit(1)
        assert not moved and "would be covered" in said[0]
        w._tick()
        assert c.currentIndex() == 0  # it shows again what is true
        c.setCurrentIndex(2)
        c.activated.emit(2)
        assert moved[0][key] == 2
        for how in ("right", "across"):
            panel.turns[how].click()
        w._tick()
        assert cfg["screen"]["rotate_deg"] == 270 and cfg["screen"]["mirrored"] and "270°" in panel.words.text()
        e.start()
        w._tick()
        assert not c.isEnabled() and all(b.isEnabled() for b in panel.turns.values())
        until(lambda: w.picture._shape or e.replica.problem, meanwhile=w._tick)
        app.processEvents()
    finally:
        e.stop()
        w._may_close = True
        w.close()
        e.shutdown()
