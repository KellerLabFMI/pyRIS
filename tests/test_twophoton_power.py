"""Laser power at the sample: the measurement in steps, its log, and what follows from it. With simulated devices."""

import csv
import json
import os
import time
from datetime import datetime, timedelta

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pyris.engine.twophoton.devices import check_power, mw_at
from pyris.engine.twophoton.engine import TwoPhotonEngine
from pyris.engine.twophoton.powerlog import PowerLog, deviation
from test_twophoton_engine import details, e_folder, light, make


@pytest.fixture
def engine(tmp_path):
    e = TwoPhotonEngine(make(tmp_path, speed=20))
    e.wait_ready()
    yield e
    e.shutdown()


def until(e, done, seconds=20):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, (e.log, e.sample_power.busy, e.sample_power.error)
        e.poll()
        time.sleep(0.005)


def ready(e, **settings):
    light(e)
    e.cfg["power_meter"].update(settings)
    until(e, lambda: e.links["imaging_laser"].state.get("shutter") and e.links["power"].state["percent"] == 15 and all(e.links["detector"].state["on"]))


def test_with_a_meter(engine):
    e, m = engine, engine.sample_power
    ready(e, step_percent=20)
    m.connect()
    until(e, lambda: m.connected)
    assert e.power_mw(10) is None and m.missing_today() == "never at 930 nm"
    m.start("before the mice")
    for refused in (lambda: e.set_power(5), lambda: e.set_pmt(0, True), lambda: e.set_wavelength(900), e.start_live, e.start_recording, m.start):
        with pytest.raises(RuntimeError):
            refused()
    until(e, lambda: m.points)
    assert e.state == "live" and e.links["detector"].state["on"] == [False, False]
    until(e, lambda: not m.busy)
    assert m.error == "" and e.state == "idle"
    r = m.result
    assert [p["percent"] for p in r["points"]] == [0, 20, 40, 60, 80, 100]
    for p in r["points"]:  # 180 mW, 0.2 % of it at the minimum; the light of the room is not in it
        assert p["mw"] == pytest.approx(180 * (0.002 + 0.998 * p["percent"] / 100), rel=0.02, abs=0.05)
    assert r["usable"] and r["wavelength_nm"] == 930 and r["note"] == "before the mice" and r["room_mw"] == pytest.approx(0.05, abs=0.01)
    until(e, lambda: e.links["detector"].state["on"] == [True, True] and e.links["power"].state["percent"] == 15)
    assert e.power_mw(20) == r["points"][1]["mw"] and m.missing_today() == ""
    with pytest.raises(ValueError, match="mW"):  # 75 mW are allowed on an animal
        e.set_power(50)
    rows = list(csv.DictReader(open(m.log.folder / "laser_power_log.csv", encoding="utf-8-sig")))
    assert len(rows) == 6 and rows[-1]["percent"] == "100.0" and rows[0]["measured"][:10] == time.strftime("%Y-%m-%d")
    assert m.log.folder.name == "simulated"
    e.start_recording()
    e.wait_idle(30)
    d = details(e)
    assert d["laser_power_measured"]["id"] == r["id"] and d["laser_power_measured"]["today"]
    assert d["at_start"]["power_mw"] == pytest.approx(27.3, rel=0.03)
    ini = next(e_folder(e).glob("*ch525.ini")).read_text(encoding="latin-1")
    assert f'laser_power_measured="{r["measured"]}"' in ini and 'laser_power_mw="2' in ini
    # it is read again at the next start, and the measurement can be taken out
    assert PowerLog(m.log.folder, m.log.rig).curves() == e.cfg["_power_curves"]
    m.set_usable(r["id"], False, "sensor moved")
    assert e.power_mw(20) is None and m.missing_today()


def test_typed_readings_back_and_enough(engine):
    e, m = engine, engine.sample_power
    ready(e, from_percent=5, step_percent=5)
    m.start()
    for want, mw in ((5, 9.0), (10, 81.0)):
        until(e, lambda: m.waits_for == want)
        assert e.links["power"].driver.percent == want
        m.enter(mw)
    until(e, lambda: m.waits_for == 15)
    m.back()  # 81 was a slip
    until(e, lambda: m.waits_for == 10)
    m.enter(18.0)
    until(e, lambda: m.waits_for == 15)
    m.enter(27.0)
    until(e, lambda: m.waits_for == 20)
    m.finish()
    until(e, lambda: not m.busy)
    assert m.error == "" and [(p["percent"], p["mw"]) for p in m.result["points"]] == [(5, 9), (10, 18), (15, 27)]
    assert m.result["source"] == "typed" and e.power_mw(100) == pytest.approx(180)  # above the last step: the same share
    with pytest.raises(RuntimeError):
        m.enter(1)


@pytest.mark.parametrize("entered, reported", ((100, 500), (500, 100)))  # the second: another sensor is connected
def test_it_ends_before_the_sensor_gets_too_much(engine, entered, reported):
    e, m = engine, engine.sample_power
    ready(e, step_percent=10, sensor_max_mw=entered)
    m.connect()
    until(e, lambda: m.connected)
    m.meter.driver.max_mw = reported
    m.start()
    highest = 0.0
    while m.busy:
        e.poll()
        highest = max(highest, e.links["power"].driver.percent)
        time.sleep(0.002)
    assert m.points[-1]["percent"] == 50 and highest == 50 and "sensor takes" in m.result["ended"]


def test_a_sensor_that_does_not_measure_at_the_wavelength(engine):
    """It would show too little, and the animal would get more light than the measurement says."""
    e, m = engine, engine.sample_power
    ready(e)
    laser = e.links["imaging_laser"].state
    assert m.sensor_nm() is None and m.problems() == []  # below 1100 nm nothing more is asked
    laser["wavelength_nm"] = 1300.0
    assert m.problems() == ["Enter which wavelengths the sensor measures: many end at 1100 nm, and the laser is at 1300 nm."]
    e.cfg["power_meter"]["sensor_nm"] = [400.0, 1100.0]
    with pytest.raises(ValueError, match="measures 400 to 1100 nm, not the 1300 nm of the laser"):
        m.start()
    m.connect()  # the meter knows better
    until(e, lambda: m.connected)
    laser["wavelength_nm"] = 1300.0
    assert m.sensor_nm() == (190, 20000) and m.problems() == []
    m.meter.driver.nm_range = (400.0, 1100.0)
    assert "not the 1300 nm" in m.problems()[0]


def test_stop_and_what_is_refused(engine):
    e, m = engine, engine.sample_power
    with pytest.raises(ValueError, match="shutter"):
        m.start()
    ready(e, sensor_max_mw=None)
    with pytest.raises(ValueError, match="sensor"):
        m.start()
    e.cfg["power_meter"]["sensor_max_mw"] = 500
    m.start()
    until(e, lambda: m.waits_for is not None)
    e.stop()
    until(e, lambda: not m.busy and e.state == "idle")
    assert m.error == "Stopped." and m.log.entries == [] and e.cfg["_power_curves"] == {}
    until(e, lambda: e.links["detector"].state["on"] == [True, True] and e.links["power"].state["percent"] == 15)
    # no light: kept, but not used
    m.start()
    for k in range(3):
        until(e, lambda: m.waits_for == 5 * k)
        m.enter(0.001)
    until(e, lambda: m.waits_for == 15)
    m.finish()
    until(e, lambda: not m.busy)
    assert len(m.log.entries) == 1 and not m.result["usable"] and e.power_mw(10) is None


def test_the_scan_fails_during_it(engine):
    e, m = engine, engine.sample_power
    ready(e)
    m.start()
    until(e, lambda: m.waits_for is not None)
    e.process.terminate()
    until(e, lambda: not m.busy, 30)
    assert m.error and m.log.entries == [] and e.links["power"].driver.percent in (0, 15)


def test_mw_from_the_curves():
    power = {"mw_at_full": {800: 400}, "max_power_mw": 50}
    curves = {930.0: [[0, 0.4], [10, 20.0], [20, 38.0]], 1040.0: [[5, 5.0], [10, 10.0]]}
    assert mw_at(power, 10, 930, curves) == 20 and mw_at(power, 15, 933, {930.0: curves[930.0]} ) is not None
    assert mw_at({}, 40, 931, curves) == pytest.approx(76 + (40 - 76) / 110) and mw_at({}, 10, 1060, curves) is None
    assert mw_at({}, 10, 1044, curves) == 10 and mw_at({}, 10, 925.5, curves) == 20 and mw_at({}, 2.5, 1040, curves) == 2.5
    assert mw_at(power, 10, 800, curves) == 40 and mw_at({}, 10, 930) is None
    check_power(power, 20, 930, curves)
    for percent, nm in ((30, 930), (13, 800), (13, 0)):  # not known at 0 nm: the most of all
        with pytest.raises(ValueError, match="50 mW"):
            check_power(power, percent, nm, curves)
    line = [{"percent": p, "mw": 2 * p + 1} for p in range(0, 50, 10)]
    assert deviation(line) < 1e-9 and deviation(line[:2]) is None
    line[2]["mw"] += 20
    assert deviation(line) > 0.1


def test_the_newest_of_each_wavelength(tmp_path):
    log = PowerLog(tmp_path, "rig")
    now = datetime.now()

    def add(days, nm, mw, usable=True):
        return log.add({"measured": (now - timedelta(days=days)).isoformat(sep=" ", timespec="seconds"), "rig": "rig", "wavelength_nm": nm,
                        "points": [{"percent": 10, "mw": mw}], "usable": usable, "why_not": "", "source": "typed", "meter": "", "note": ""})
    add(3, 930, 1)
    add(2, 1040, 2)
    b = add(1, 931, 3)
    assert add(1, 931, 9)["id"] != b["id"]
    add(0, 930, 4, usable=False)
    (tmp_path / "x.json").write_text("{")
    (tmp_path / "other.json").write_text(json.dumps({"measured": "2020-01-01 00:00:00", "rig": "other", "points": [1]}))
    log.read()
    assert len(log.entries) == 5 and log.unreadable == ["x.json"]
    assert log.curves().keys() == {931, 1040} and log.last(930)["wavelength_nm"] == 931 and log.last(700) is None
    assert log.for_recording(930)["today"] is False


def test_page(tmp_path):
    from PySide6 import QtWidgets

    from pyris.gui.twophoton.window import TwoPhotonWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    e = TwoPhotonEngine(make(tmp_path, speed=20))
    w = TwoPhotonWindow(e)
    w.show()
    p, m = w.sample_power, e.sample_power

    def wait(done, seconds=20):
        end = time.monotonic() + seconds
        while not done():
            assert time.monotonic() < end, (e.log, m.busy, m.error)
            app.processEvents()
            time.sleep(0.005)
    try:
        wait(lambda: e.state == "idle")
        light(e)
        wait(lambda: w.power_note.isVisible())  # on the Acquire page: not measured today
        w._live()
        wait(lambda: e.state == "live")
        w.show_page("Laser power")
        p.step.setValue(20)
        wait(lambda: not m.problems())
        wait(lambda: not p.go.isEnabled() and "tick the box" in p.state.text())  # the sensor has to be there
        p.there.setChecked(True)
        wait(p.go.isEnabled)
        p.go.click()  # live view is stopped first
        for percent, mw in ((0, 0.2), (20, 36.0), (40, 72.4)):
            wait(lambda: m.waits_for == percent and p.reading.isEnabled() and f"{percent} %" in p.ask.text())
            assert p.typing.isVisible() and not p.laser.isEnabled() and w.stop_btn.isEnabled() and not w.rec_btn.isEnabled()
            p.reading.setValue(mw)
            p.next.click()
        wait(lambda: m.waits_for == 60 and p.enough.isEnabled())
        p.enough.click()
        wait(lambda: not m.busy and p.table.rowCount() == 1)
        assert p.values.rowCount() == 3 and p.values.item(1, 1).text() == "36.00 mW" and p.table.item(0, 3).text() == "72.4 mW at 40 %"
        assert p.table.item(0, 0).text()[:10] == time.strftime("%Y-%m-%d") and not p.there.isChecked()
        w.nav.setCurrentRow(0)
        wait(lambda: not w.power_note.isVisible() and "mW at the sample" in w.laser.power_words.text())
        w.show_page("Laser power")
        p.meter_btn.click()
        wait(lambda: m.connected and p.meter_btn.text() == "Disconnect meter" and "mW" in p.meter_state.text())
        p.meter_btn.click()
        assert m.meter is None
    finally:
        if m.busy or e.state != "idle":
            e.stop()
            e.wait_idle(20)
        w.close()
        if e.process.is_alive():
            e.shutdown()


def test_the_thorlabs_driver_with_a_library_that_answers(tmp_path, monkeypatch):
    """What it sends and how it reads the answers; it was not tried with a real meter."""
    from pyris.drivers.power_meter import thorlabs

    class Library:
        def __init__(self):
            self.wavelengths = 0
            self.told, self.names, self.watts = [], [b"USB0::0x1313::0x8078::P0012345::INSTR"], 0.0123

        def __getattr__(self, name):
            def call(*a):
                self.told.append(name)
                if name == "TLPM_findRsrc":
                    a[1]._obj.value = len(self.names)
                elif name == "TLPM_getRsrcName":
                    a[2].value = self.names[a[1].value]
                elif name == "TLPM_init":
                    a[3]._obj.value = 7
                elif name == "TLPM_getSensorInfo":
                    a[1].value, a[2].value = b"S175C", b"42"
                elif name == "TLPM_getPowerRange":
                    a[2]._obj.value = 2.0
                elif name == "TLPM_getWavelength":
                    a[2]._obj.value = {1: 300.0, 2: 10600.0}[a[1].value]
                    return self.wavelengths
                elif name == "TLPM_measPower":
                    a[1]._obj.value = self.watts
                elif name == "TLPM_setWavelength":
                    if a[1].value > 2000:
                        return -1
                elif name == "TLPM_errorMessage":
                    a[2].value = b"out of range"
                return 0
            self.__dict__[name] = call
            return call
    cfg = make(tmp_path)
    cfg["power_meter"]["library"] = str(tmp_path / "TLPM_64.dll")
    with pytest.raises(RuntimeError, match="Optical Power Monitor"):
        thorlabs.ThorlabsMeter(cfg).open()
    (tmp_path / "TLPM_64.dll").touch()
    lib = Library()
    monkeypatch.setattr(thorlabs.ctypes, "CDLL", lambda file: lib)
    d = thorlabs.ThorlabsMeter(cfg)
    d.open()
    assert d.label == "P0012345, sensor S175C 42" and d.status() == {"mw": pytest.approx(12.3), "max_mw": 2000, "nm_range": (300, 10600)}
    d.set_wavelength(930)
    with pytest.raises(RuntimeError, match="out of range"):
        d.set_wavelength(5000)
    lib.watts = 9.9e37
    with pytest.raises(RuntimeError, match="above its range"):
        d.read_mw()
    d.close()
    assert lib.told[-1] == "TLPM_close"
    lib.wavelengths, d = -1, thorlabs.ThorlabsMeter(cfg)
    d.open()  # one that does not tell the range of its sensor can be used all the same
    assert d.nm_range is None
    d.close()
    lib.names = [*lib.names, b"USB0::0x1313::0x8078::P0099::INSTR"]
    with pytest.raises(RuntimeError, match="serial"):
        thorlabs.ThorlabsMeter(cfg).open()
    cfg["power_meter"]["serial"] = "P0099"
    d = thorlabs.ThorlabsMeter(cfg)
    d.open()
    assert d.label.startswith("P0099")
