"""Motor, counts and travel of the stage, found while the user moves it by hand (engine/twophoton/stagevalues.py, gui/twophoton/stage_values.py)."""

from pathlib import Path

import pytest
import yaml
from test_twophoton_engine import make, until

from pyris.engine.twophoton.engine import TwoPhotonEngine
from pyris.engine.twophoton.stagevalues import scale, steps_of


@pytest.fixture
def engine(tmp_path):
    cfg = make(tmp_path)
    cfg["stage"]["shared_line"] = True  # as in the rig files
    for x in cfg["stage"]["axes"].values():
        x.update(motor=None, counts=None, steps=None, invert=False, min=None, max=None)
    e = TwoPhotonEngine(cfg)
    e.wait_ready()
    until(e, lambda: e.position())
    yield e
    e.shutdown()


def by_hand(e, **to):
    e.links["stage"].do(lambda d: d._move(to)).result(timeout=5)
    until(e, lambda: all(e.position()[a] == v for a, v in to.items()))


def read(e, do, *args, **kw):
    do(*args, **kw)
    e.stage_values.join(20)
    return e.stage_values.error


def test_counts_are_worked_out():
    start, away = {1: 0, 2: 50}, {1: -25600, 2: 52}
    f = scale("x", [start, away, {1: 256, 2: 50}], 1000, True)
    assert f.motor == 1 and f.invert and f.counts == pytest.approx(25.728) and f.error == pytest.approx(0.01, abs=1e-3)
    assert not scale("z_fine", [start, away], 1000, True).invert and scale("z_fine", [away, start], 1000, False).invert  # up is to smaller numbers
    with pytest.raises(ValueError, match="More than one motor"):
        scale("x", [start, {1: 25600, 2: 5000}], 1000, False)
    with pytest.raises(ValueError, match="farther"):
        scale("x", [start, {1: 90, 2: 50}], 1000, False)
    with pytest.raises(ValueError, match="not back"):
        scale("x", [start, away, away], 1000, False)
    with pytest.raises(ValueError, match="how far"):
        scale("x", [start, away], 0, False)


def test_a_controller_that_always_counts_the_same(engine, monkeypatch):
    """The travel is measured with the same scale with which the driver later moves, not with that of a ruler."""
    v = engine.stage_values
    monkeypatch.setattr(type(engine.links["stage"].driver), "COUNTS", 10)
    at = [0]
    monkeypatch.setattr(v, "_counts", lambda: {1: (at[0], None)})
    assert not read(engine, v.begin, "x", "counts", hands_off=True)
    at[0] = 10200
    assert "always counts 10. Was the stage moved by 1200 µm?" in read(engine, v.read, 1200, hands_off=True)
    assert not read(engine, v.read, 1000, hands_off=True) and v.found.counts == 10


def test_steps_for_each_count():
    zero = ({1: 0, 5: 0}, {1: 0, 5: 0})
    assert steps_of(1, zero, ({1: 2000, 5: 0}, {1: 25600, 5: 0})) == 12.8
    assert steps_of(1, zero, ({1: 2000, 5: 0}, {1: -25600, 5: 0})) == -12.8  # they run against each other
    assert steps_of(1, ({1: 0}, {1: None}), ({1: 1000}, {1: None})) is None  # it does not tell its steps
    with pytest.raises(ValueError, match="knob"):
        steps_of(1, zero, ({1: 1000, 5: 0}, {1: 0, 5: 0}))
    with pytest.raises(ValueError, match="Motor 5 .* counts nothing"):
        steps_of(None, zero, ({1: 0, 5: 1}, {1: 0, 5: 5000}))


def test_counts_travel_and_zero_while_locked(engine):
    e, j = engine, engine.stage_values
    with pytest.raises(RuntimeError, match="hands off the control box"):
        j.begin("z_fine", "counts")
    with pytest.raises(RuntimeError, match="First measure the counts"):
        j.begin("z_fine", "travel")
    assert not read(e, j.begin, "z_fine", "counts", hands_off=True) and j.wanted == "away"
    by_hand(e, z_fine=-350.0)
    with pytest.raises(RuntimeError, match="hands off the control box"):  # each reading anew
        j.read(500)
    assert not read(e, j.read, 500, hands_off=True) and j.wanted == "back"
    assert "not back" in read(e, j.read, hands_off=True) and j.wanted == "back"
    by_hand(e, z_fine=150.0)
    assert not read(e, j.read, hands_off=True) and not j.wanted
    assert (j.found.motor, j.found.counts, j.found.steps, j.found.invert, j.found.error) == (3, 10, 25.6, True, 0)
    j.use()
    j.begin("z_fine", "travel")
    by_hand(e, z_fine=1000.0)
    assert not read(e, j.read, hands_off=True)
    by_hand(e, z_fine=-2000.0)
    assert not read(e, j.read, hands_off=True)
    j.use()
    saved = yaml.safe_load(Path(e.cfg["_path"]).with_name("settings.yaml").read_text(encoding="utf-8"))
    assert saved["stage"]["axes"]["z_fine"] == {"motor": 3, "counts": 10.0, "steps": 25.6, "invert": True, "min": -2000.0, "max": 1000.0}
    assert e.cfg["stage"]["axes"]["z_fine"]["motor"] is None and e.stage_locked and saved["stage"]["shared_line"] is True  # nothing changes now

    # the same motor for another axis
    assert not read(e, j.begin, "z_coarse", "counts", hands_off=True)
    by_hand(e, z_fine=-1000.0)
    assert not read(e, j.read, 1000, hands_off=True)
    by_hand(e, z_fine=-2000.0)
    assert not read(e, j.read, hands_off=True)
    with pytest.raises(RuntimeError, match="Motor 3 is entered for z fine"):
        j.use()

    assert not read(e, j.begin, "x", "zero", hands_off=True) and not read(e, j.read, hands_off=True) and j.zero == "same"
    assert not read(e, j.begin, "x", "zero", hands_off=True)
    by_hand(e, x=100.0)
    assert not read(e, j.read, hands_off=True) and j.zero == "moved"


def test_a_measurement_near_what_is_entered_confirms_it(engine):
    e, j = engine, engine.stage_values
    x = e.cfg["stage"]["axes"]["x"]
    x.update(motor=1, counts=2.0, steps=25.6, min=-5.0, max=5.0)

    def measured(by):
        assert not read(e, j.begin, "x", "counts", hands_off=True)
        by_hand(e, x=1000.0)
        assert not read(e, j.read, by, hands_off=True)
        by_hand(e, x=0.0)
        assert not read(e, j.read, hands_off=True)
        return j.found
    f = measured(1030)  # a caliper is not exact
    assert f.confirms and (f.counts, f.steps) == (2.0, 25.6)
    j.use()
    now = e.cfg["_pending"]["stage"]["axes"]["x"]
    assert (now["counts"], now["steps"], now["min"], now["max"]) == (2.0, 25.6, -5.0, 5.0)  # and the travel stays
    assert not measured(1100).confirms
    now["steps"] = 25.0  # the right counts, but other steps for each of them
    assert not measured(1000).confirms


def test_new_counts_take_out_the_old_travel(engine):
    e, j = engine, engine.stage_values
    e.cfg["stage"]["axes"]["x"].update(motor=1, counts=10.0, min=-5.0, max=5.0)
    assert not read(e, j.begin, "x", "counts", hands_off=True)
    by_hand(e, x=1000.0)
    assert not read(e, j.read, 1000, hands_off=True)
    by_hand(e, x=0.0)
    assert not read(e, j.read, hands_off=True)
    j.use()
    assert e.cfg["_pending"]["stage"]["axes"]["x"] == {"motor": 1, "counts": 2.0, "steps": 25.6, "invert": False, "min": None, "max": None}


def test_moving_stage_is_not_read(engine, monkeypatch):
    e, j = engine, engine.stage_values
    answers = ({1: (90 * i, 90 * i)} for i in range(9))
    monkeypatch.setattr(j, "_counts", lambda: next(answers))
    assert "did not agree" in read(e, j.begin, "x", "counts", hands_off=True) and j.wanted == "start"


def test_a_motor_at_its_very_end_tells_no_position(engine, monkeypatch):
    e, j = engine, engine.stage_values
    e.cfg["stage"]["axes"]["x"].update(motor=1, counts=2.0, steps=25.6)
    now = {}
    monkeypatch.setattr(j, "_counts", lambda: dict(now))
    j.begin("x", "travel")
    now.update({3: (-50, -50)})  # motor 1 answers UL or LL there
    assert "move it back a little" in read(e, j.read, hands_off=True) and j.wanted == "one end"
    now[1] = (1000, 12800)
    assert not read(e, j.read, hands_off=True) and j.wanted == "other end"
    del now[1]
    assert "move it back a little" in read(e, j.read, hands_off=True) and j.wanted == "other end"
    now[1] = (-1000, -12800)
    assert not read(e, j.read, hands_off=True) and (j.found.low, j.found.high) == (-500, 500)


def test_an_answer_for_the_display_of_the_box_is_not_taken(engine, monkeypatch):
    """The box stays connected, and its display asks for the position too."""
    j = engine.stage_values
    good = {1: (100, 100), 3: (-50, -50)}
    answers = iter([good, {1: (-50, 100), 3: (-50, -50)}, {1: (100, 7000), 3: (-50, -50)}, good])
    monkeypatch.setattr(j, "_counts", lambda: next(answers))
    assert "did not agree" in read(engine, j.begin, "x", "counts", hands_off=True) and j.wanted == "start"
    answers = iter([good, {3: (-50, -50)}, good, good])
    assert not read(engine, j.begin, "x", "counts", hands_off=True) and j.course.readings == [{1: 100, 3: -50}]


def test_closed_controller_is_only_asked_for_its_counts(tmp_path, monkeypatch):
    import serial

    from pyris import drivers
    sent, open_ports = [], []

    class Port:
        def __init__(self, *_a, **_k):
            open_ports.append(self)

        def reset_input_buffer(self): ...

        def write(self, data):
            sent.append(data.decode())

        def read_until(self, _end):
            if sent[-1][2:4] == "?0":
                return {"1": b"/0-118R\r"}.get(sent[-1][1], b"")
            return {"1": b"/0-120R\r", "3": b"/077R\r", "4": b"/0a?R\r"}.get(sent[-1][1], b"")  # no motor 2 and 5, and a garbled answer

        def close(self):
            open_ports.remove(self)
    monkeypatch.setattr(serial, "Serial", Port)
    cfg = make(tmp_path)
    cfg["stage"].update(shared_line=True, com_port="COM9")
    cfg["hardware"]["stage"] = "mcm5000"
    assert drivers.named(cfg, "stage").counts_once(cfg) == {1: (-120, -118), 3: (77, None)}
    assert sorted(sent) == ["/1?0R\r", "/1?8R\r", "/2?8R\r", "/3?0R\r", "/3?8R\r", "/4?8R\r", "/5?8R\r"] and not open_ports  # only questions
    cfg["stage"]["com_port"] = ""
    with pytest.raises(RuntimeError, match="serial port"):
        drivers.named(cfg, "stage").counts_once(cfg)


def test_part_of_the_settings(engine):
    from PySide6 import QtWidgets

    from pyris.gui.twophoton.window import TwoPhotonWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    e, j = engine, engine.stage_values
    w = TwoPhotonWindow(e)
    try:
        w.resize(1920, 1080)
        w.show()
        w.settings.show_field(("stage", "axes", "z_fine", "motor"))
        w.show_page("Settings")
        p = w.stage_values[1]
        p.caret.click()
        p.update_state()
        app.processEvents()
        assert not p.starts["counts"].isEnabled() and p.sole.isVisible() and not p.go.isVisible()
        p.sole.click()
        p.starts["counts"].click()
        assert not p.sole.isChecked()  # for one reading
        j.join(20)
        by_hand(e, z_fine=-350.0)
        p.update_state()
        assert "up, away" in p.status.text() and p.by.isVisible() and not p.go.isEnabled()
        p.by.setValue(500)
        p.sole.click()
        p.go.click()
        j.join(20)
        by_hand(e, z_fine=150.0)
        p.sole.click()
        p.go.click()
        j.join(20)
        p.update_state()
        assert "motor 3, 10 counts and 25.6 steps per µm" in p.status.text() and p.use.isVisible() and not p.go.isVisible()
        p.use.click()
        fields = {f.path[-1]: f for f in w.settings.fields["Stage z"] if f.path[:3] == ("stage", "axes", "z_fine")}
        assert fields["motor"].value() == 3 and fields["invert"].value() is True and not p.use.isEnabled()
    finally:
        w.close()
        w.deleteLater()
        app.processEvents()


def test_the_tick_goes_out_also_after_a_quick_reading(engine, monkeypatch):
    from PySide6 import QtWidgets

    from pyris.gui.twophoton.stage_values import StageValuesPart
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    j = engine.stage_values
    start = j._start
    monkeypatch.setattr(j, "_start", lambda: (start(), j.join(20)))  # over before the window looks
    p = StageValuesPart(engine, ("x",), lambda: None)
    p.caret.click()
    p.sole.click()
    p.starts["counts"].click()
    assert j.wanted == "away" and not p.sole.isChecked() and not p.go.isEnabled()
    p.deleteLater()
    app.processEvents()
