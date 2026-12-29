"""A wave plate that is turned in steps: its marks, how they are found with the power meter, and when they do not hold any more."""

import os
import re
import types

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_twophoton_engine import details, e_folder, make
from test_twophoton_faults import Port
from test_twophoton_power import until

from pyris import drivers
from pyris.drivers.power.simulated import SimulatedSteps
from pyris.engine.twophoton.engine import TwoPhotonEngine
from pyris.engine.twophoton.plate import BEGINS_AT, find, share

LEAST, MOST = SimulatedSteps.LEAST, SimulatedSteps.MOST


def by_steps(tmp_path, **simulation):
    tmp_path.mkdir(exist_ok=True)
    cfg = make(tmp_path, speed=20, **simulation)
    cfg["hardware"]["power"] = "waveplate-by-steps"
    return cfg


@pytest.fixture
def cfg(tmp_path):
    return by_steps(tmp_path)


@pytest.fixture
def engine(cfg):
    e = TwoPhotonEngine(cfg)
    e.wait_ready()
    yield e
    e.shutdown()


def steps(e):
    return e.links["power"].state["steps"]


def turned(e, n):
    at = steps(e)["count"]
    e.turn_plate(n)
    until(e, lambda: steps(e)["count"] == at + n and steps(e)["still"])


class Controller(Port):
    """Speaks as the real one is thought to."""

    def __init__(self, at=0):
        self.at = at
        super().__init__(self.reply)

    def reply(self, text):
        order, n = text[2], text[3:].rstrip("R")
        assert text.startswith("/1") and not (order in "PD" and int(n) < 1)
        if order in "PDAz":
            self.at = {"P": self.at + int(n), "D": self.at - int(n)}.get(order, int(n)) if order in "PD" else int(n)
        return "/0`" + (str(self.at) if text == "/1?8" else "") + "\x03\r\n"


def connect(cfg, monkeypatch, port):
    import serial
    monkeypatch.setattr(serial, "Serial", port)
    cfg["power"]["com_port"] = "COM4"
    return drivers.connect({**cfg, "_simulate": False}, "power")[0]


@pytest.mark.usefixtures("first_checks_done")
def test_what_is_sent_to_the_controller(cfg, monkeypatch):
    port = Controller()
    p = connect(cfg, monkeypatch, port)
    assert port.sent == ["/1?8", f"/1z{BEGINS_AT}R", "/1?8"] and "percent" not in p.status()  # it did not turn
    p.turn(100)
    p.turn(-40)
    assert [s for s in port.sent if s[2] in "PD"] == ["/1P100R", "/1D40R"] and p.status()["steps"]["count"] == BEGINS_AT + 60
    sent = len(port.sent)
    for n in (0, 10001, -10001):
        with pytest.raises(ValueError, match="1 to 10000 are allowed"):
            p.turn(n)
    with pytest.raises(ValueError, match="not known"):
        p.set_percent(5)
    assert len(port.sent) == sent
    p.mark(False)
    with pytest.raises(ValueError, match="counts apart"):
        p.mark(True)
    p.turn(1000)
    p.mark(True)
    assert port.sent[-1] == f"/1A{BEGINS_AT + 60}R" and p.status()["percent"] == 0
    p.set_percent(50)
    assert port.sent[-1] == f"/1A{BEGINS_AT + 560}R"
    with pytest.raises(RuntimeError, match="Mark again"):
        p.turn(10)
    p.close()
    assert port.sent[-1] == f"/1A{BEGINS_AT + 60}R"

    again = connect(cfg, monkeypatch, port)  # the controller stayed on
    assert again.status()["percent"] == 0
    again.close()
    for at in (0, BEGINS_AT, BEGINS_AT + 90):  # its power was off, and the LabVIEW program began anew then; turned by hand
        p = connect(cfg, monkeypatch, other := Controller(at))
        assert "percent" not in p.status() and "do not hold" in p.lost and not [s for s in other.sent if s[2] in "PDA"]
        p.close()
        assert not [s for s in other.sent if s[2] in "PDA"]  # nobody knows where it is dark
        assert other.at == (at or BEGINS_AT)  # the lab's tables hold for these counts
        assert not p.file.exists()
        port.at = BEGINS_AT + 60
        p.file.write_text(f"least_light: {BEGINS_AT + 60}\nmost_light: {BEGINS_AT + 1060}\nlast: {BEGINS_AT + 60}\n", encoding="utf-8")


@pytest.mark.usefixtures("first_checks_done")
def test_a_counter_that_does_not_follow_cannot_be_marked(cfg, monkeypatch):
    port = Controller(5000)
    p = connect(cfg, monkeypatch, port)
    p.turn(500)
    port.at = 5250  # motor and counter have other units
    with pytest.raises(RuntimeError, match="does not count what it is told to turn"):
        p.mark(True)
    port.at = 80
    with pytest.raises(ValueError, match="ends at 0"):
        p.turn(-80)
    p.ready = False
    p._counts = lambda: 80
    with pytest.raises(RuntimeError, match="still turning"):
        p.turn(10)


def test_the_least_and_the_most_light_in_readings():
    rng = np.random.default_rng(1)
    for dark, span, step in ((270000, 105000, 5000), (1210, 1800, 100), (700, 450, 90), (50, 3000, 250)):
        x = np.arange(0, 2.8 * span, step)
        y = 1 + 150 * np.array([share(c, dark, dark + span) for c in x]) * (1 + 0.01 * rng.standard_normal(len(x)))
        a, b, _ = find(x, y, step)
        assert abs(abs(b - a) - span) < 0.04 * span and share(a, dark, dark + span) < 0.01 and share(b, dark, dark + span) > 0.99
        assert find(x[: len(x) // 3], y[: len(x) // 3], step) is None
    assert find(np.arange(0, 3000, 100), 0.05 + 0.01 * rng.standard_normal(30), 100) is None  # only the light of the room
    assert find(np.arange(0, 3000, 100), np.linspace(1, 100, 30), 100) is None


def test_the_measurement_finds_the_marks(engine, cfg):
    e, m = engine, engine.sample_power
    e.set_laser_shutter(True)
    until(e, lambda: e.links["imaging_laser"].state.get("shutter"))
    assert e.percent is None and m.looks_first and "Connect the power meter" in " ".join(m.problems())
    with pytest.raises(RuntimeError, match="not known"):
        e.set_power(5)
    m.connect()
    until(e, lambda: m.connected)
    e.cfg["power_meter"]["step_percent"] = 25.0
    m.start()
    until(e, lambda: not m.busy, 90)
    assert not m.error, m.error
    marks = e.links["power"].driver.marks
    assert abs(marks[1] - marks[0]) == pytest.approx(MOST - LEAST, rel=0.04) and share(marks[0], LEAST, MOST) < 0.005
    assert [p["percent"] for p in m.result["points"]] == [0, 25, 50, 75, 100] and m.result["off_line"] < 0.03
    until(e, lambda: e.percent == 0 and e.state == "idle")
    assert e.power_mw(50) == pytest.approx(90, rel=0.05)
    e.set_power(10)
    until(e, lambda: e.percent == 10)
    e.forget_plate()
    until(e, lambda: e.percent is None)
    assert not e.links["power"].driver.file.exists()


@pytest.mark.parametrize("top, step, why", [(60, 5000, "more than the 60 mW"), (500, 58000, "does not go up and down|not right")])
def test_it_goes_back_if_they_are_not_found(engine, top, step, why):
    e, m = engine, engine.sample_power
    e.set_laser_shutter(True)
    m.connect()
    until(e, lambda: m.connected and e.links["imaging_laser"].state.get("shutter"))
    for _ in range(4):
        turned(e, 10000)
    at = steps(e)["count"]
    e.cfg["power_meter"]["sensor_max_mw"], e.cfg["power"]["step_counts"], e.links["power"].driver.d["max_step_counts"] = top, step, 100000
    m.start()
    until(e, lambda: not m.busy, 90)
    assert re.search(why, m.error), m.error
    until(e, lambda: steps(e)["count"] == at and steps(e)["still"] and e.state == "idle")
    assert e.percent is None and m.result is None


def test_a_recording_says_that_the_power_is_not_known(engine):
    e = engine
    e.cfg["zseries"]["power_on"] = True
    turned(e, 300)
    e.start_recording()
    e.turn_plate(100)
    with pytest.raises(RuntimeError, match="cannot be changed during a recording"):
        e.mark_plate(True)
    until(e, lambda: e.state == "idle")
    d = details(e)
    assert "percent" not in d["at_start"]["power"] and d["changes"][0]["text"] == "Wave plate turned by +100 counts"
    inis = [f.read_text(encoding="latin-1") for f in e_folder(e).glob("*.ini")]
    assert inis and all(re.search(r"laser_power_percent.*not known", t) for t in inis)
    assert e.light_state()["percent"] is None


def test_a_laser_that_is_run_by_hand_needs_its_wavelength_first(tmp_path):
    cfg = by_steps(tmp_path / "a")
    drivers.apply(cfg, "laser-by-hand")
    cfg["hardware"]["imaging_laser"] = "laser-by-hand"
    e = TwoPhotonEngine(cfg)
    try:
        e.wait_ready()
        e.sample_power.connect()
        until(e, lambda: e.sample_power.connected)
        assert "Enter the wavelength" in " ".join(e.sample_power.problems())
        e.set_wavelength(920)
        until(e, lambda: e.wavelength_nm == 920 and not e.sample_power.problems())
    finally:
        e.shutdown()


def test_limits_that_need_the_power_give_no_light(engine):
    engine.cfg["power"]["max_pulse_nj"] = 2.0
    with pytest.raises(ValueError, match="Until then there is no light"):
        engine.start_live()


def test_the_panel(cfg):
    pytest.importorskip("PySide6")
    from PySide6 import QtWidgets

    from pyris.gui.twophoton.window import TwoPhotonWindow
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    e = TwoPhotonEngine(cfg)
    e.wait_ready()
    w = TwoPhotonWindow(e)
    p = w.laser
    try:
        until(e, lambda: steps(e)["still"])
        p.update_state()
        assert not p.power.isEnabled() and "not known" in p.power_words.text() and not p.unmarked.isHidden() and p.again.isHidden()
        p.step.setValue(400)
        at = steps(e)["count"]
        p.turn_on.click()
        until(e, lambda: steps(e)["count"] == at + 400 and steps(e)["still"])
        p.least.click()
        until(e, lambda: steps(e)["dark"] == at + 400)
        p.update_state()
        assert p.least.text() == f"Least at {at + 400}"
        p.turn_on.click()
        until(e, lambda: steps(e)["count"] == at + 800 and steps(e)["still"])
        p.most.click()
        until(e, lambda: e.percent == 0)
        p.update_state()
        assert p.power.isEnabled() and p.unmarked.isHidden() and not p.again.isHidden()
        p.again.click()
        until(e, lambda: e.percent is None)
        for page in ("optics", "devices"):
            getattr(getattr(w, page, types.SimpleNamespace()), "update_state", lambda: None)()
    finally:
        assert w.close()
