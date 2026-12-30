"""Recording at several saved locations, one after the other, with simulated devices."""

import json
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pyris.engine.twophoton.engine import TwoPhotonEngine
from pyris.engine.twophoton.finder import deeper
from pyris.engine.twophoton.tour import present_settings, settings_for
from pyris.engine.twophoton.binfile import read_ini
from test_twophoton_engine import e_folder, light, make


@pytest.fixture
def engine(tmp_path):
    e = TwoPhotonEngine(make(tmp_path, speed=20))
    e.wait_ready()
    yield e
    e.shutdown()


def place(e, x, y, z, **record):
    """A saved location with what is recorded there; the stage does not go to it."""
    at = {**e.position(), "x": x, "y": y, "z_fine": z}
    return e.map.add(at, record={"on": True, **present_settings(e, at), **record})


def metas(e):
    return sorted((json.loads(p.read_text(encoding="utf-8")) for p in e_folder(e).glob("*_acq.json")), key=lambda m: m["stack_id"])


def until(e, done, seconds=20):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, e.log
        e.poll()
        time.sleep(0.005)


def test_each_location_with_its_own_settings_and_files(engine):
    e = engine
    light(e)
    until(e, lambda: e.links["power"].state.get("percent") == 15)
    a = place(e, 40, -30, 150, duration_s=0.3, power=[10.0, 10.0])
    b = place(e, -40, 30, 180, kind="z", start_um=170.0, stop_um=190.0, step_um=10.0, frames=10, power=[12.0, 18.0], gains=[[40.0, 60.0], [50.0, 50.0]])
    c = place(e, 0, 0, 150, kind="depths", start_um=140.0, stop_um=150.0, step_um=10.0, depth_duration_s=0.1)
    until(e, lambda: e.links["detector"].state["gain"] == [50.0, 50.0])
    e.tour.start([a, b, c], notes="tour")
    assert e.tour.total == 3 and e.busy_with
    for refused in (lambda: e.start_recording(), lambda: e.start_live(), lambda: e.go_to(a.at), lambda: e.tour.start([a])):
        with pytest.raises(RuntimeError):
            refused()
    e.wait_idle(60)
    assert e.tour.error == "" and e.tour.number == 3 and [r[1] for r in e.log if r[1] != "INFO"] == []
    m = metas(e)
    assert [x["stack_id"] for x in m] == [m[0]["stack_id"] + k for k in range(3)]  # its own for each
    assert e.tour.saved.keys() == {"L1", "L2", "L3"} and all(len(v) == 1 for v in e.tour.saved.values())
    assert [x["location"]["name"] for x in m] == ["L1", "L2", "L3"] and [x["location"]["number"] for x in m] == [1, 2, 3]
    assert {x["location"]["first_stack_id"] for x in m} == {m[0]["stack_id"]}
    assert [x["acquisition"] for x in m] == ["time", "z", "time_z"] and [x["frames_per_channel"] for x in m] == [60, 30, 40]
    assert [round(x["at_start"]["power"]["percent"]) for x in m] == [10, 12, 15]
    for x, p in zip(m, (a, b, c)):
        at = x["at_start"]["stage"]["position"]
        assert abs(at["x"] - p.at["x"]) < 1 and abs(at["y"] - p.at["y"]) < 1
        assert x["location"]["record"]["kind"] == p.record["kind"]
    assert [s["z_um"] for s in m[1]["segments"]] == [170, 180, 190]
    assert [round(s["power_percent"], 1) for s in m[1]["segments"]][::2] == [12, 18] and m[1]["segments"][-1]["gain_percent"][0] == 60
    ini = read_ini(next(e_folder(e).glob(f"*T{m[1]['stack_id']}_ch525.ini")))
    text = next(e_folder(e).glob(f"*T{m[1]['stack_id']}_ch525.ini")).read_text(encoding="latin-1")
    for line in ('location="L2"', 'location_number="2 of 3"', 'location_x_um="-40"', 'location_z_um="180"', 'laser_power_percent="12"',
                 'z_start_um="170"', 'z_stop_um="190"', 'pmt_gain_percent="40"', 'stage_z_coarse_um="0"', f'location_first_stack_id="{m[0]["stack_id"]}"'):
        assert "pyris." + line in text, line
    assert ini
    # power and gains are those of before again, and the scan settings of the Acquire page did not change
    until(e, lambda: e.links["power"].state["percent"] == 15 and e.links["detector"].state["gain"] == [50.0, 50.0])
    assert e.cfg["acquisition"]["type"] == "time" and e.start_recording()["frames"] == 100
    e.wait_idle(30)
    assert metas(e)[-1]["location"] is None and "location" not in next(e_folder(e).glob(f"*T{metas(e)[-1]['stack_id']}_ch525.ini")).read_text(encoding="latin-1")


def test_rounds_and_stop(engine):
    e = engine
    light(e)
    a, b = place(e, 20, 0, 150, duration_s=0.2), place(e, -20, 0, 150, duration_s=0.2)
    e.tour.start([a, b], rounds=2)
    e.wait_idle(60)
    assert [(m["location"]["name"], m["location"]["round"]) for m in metas(e)] == [("L1", 1), ("L2", 1), ("L1", 2), ("L2", 2)]
    # while it records: the files of this place stay valid, and it does not go on
    a.record["duration_s"] = 20.0
    e.tour.start([a, b])
    until(e, lambda: e.state == "recording" and e.progress.get("written", 1) > 0)
    time.sleep(0.3)
    e.stop()
    e.wait_idle(30)
    assert e.tour.error == "Stopped." and e.tour.number == 0 and len(metas(e)) == 5
    # on the way: nothing is recorded
    e.links["stage"].driver.cfg["simulation"]["speed"] = 0.2
    e.tour.start([place(e, 400, 400, 150), a])
    assert e.busy_with.startswith("Moving to")
    time.sleep(0.2)
    e.stop()
    e.wait_idle(30)
    assert e.tour.error == "Stopped." and len(metas(e)) == 5
    at = e.position()["x"]
    time.sleep(0.3)
    assert e.position()["x"] == pytest.approx(at, abs=1)  # it stands


def test_what_cannot_be_done_is_refused_before_the_first_place(engine):
    e = engine
    light(e)
    good = place(e, 0, 0, 150, duration_s=0.2)
    e.links["stage"].driver.d["axes"]["z_fine"]["max"] = 10000.0
    for bad, words in ((dict(kind="z", start_um=None, stop_um=None), ""), (dict(kind="z", start_um=100.0, stop_um=90000.0, step_um=100.0), ""),
                       (dict(power=[150.0, 150.0]), "power"), (dict(gains=[[200.0, 200.0], None]), "gain"),
                       (dict(kind="z", start_um=140.0, stop_um=160.0, gains=[[20.0, 30.0], None]), "other PMT")):
        p = place(e, 10, 10, 150, **bad)
        with pytest.raises((ValueError, RuntimeError), match=f"{p.name}.*{words}"):
            e.tour.start([good, p])
            raise AssertionError(bad)
        e.map.remove(1)
    p = place(e, 10, 10, 150)
    p.at["rotation"] = 20.0
    with pytest.raises(ValueError, match="rotation"):
        e.tour.start([good, p])
    e.cfg["power"].update(mw_at_full={930: 200}, max_power_mw=50)  # refused, not made less
    p.at["rotation"] = 0.0
    p.record.update(kind="z", start_um=140.0, stop_um=160.0, power=[20.0, 30.0])
    with pytest.raises(ValueError, match="50 mW"):
        e.tour.start([good, p])
    with pytest.raises(ValueError, match="ticked"):
        e.tour.start([])
    assert not e.busy_with and metas(e) == [] and e.state == "idle"


def test_settings_of_a_place():
    cfg = {"acquisition": {"type": "time", "duration_s": 1}, "zseries": {"power_on": True, "gain_on": True, "go_back": True}, "x": 1}
    r = {"kind": "depths", "duration_s": 5.0, "start_um": 1.0, "stop_um": 9.0, "step_um": 2.0, "frames": 3, "repeats": 2, "interval_s": 4.0,
         "depth_duration_s": 7.0, "power": [5.0, 5.0], "gains": [[1.0, 1.0], [2.0, 2.0]]}
    out = settings_for(cfg, r)
    assert out["acquisition"]["type"] == "time_z" and out["zseries"]["order"] == "depths"
    assert not out["zseries"]["power_on"] and not out["zseries"]["gain_on"] and cfg["zseries"]["power_on"]
    out = settings_for(cfg, {**r, "kind": "z", "power": [5.0, 6.0], "gains": [[1.0, 2.0], [2.0, 2.0]]})
    assert out["zseries"]["power_percent"] == [5, 6] and out["zseries"]["gain_percent"] == [[1, 2], [2, 2]]
    assert deeper(r, 10)["start_um"] == 11 and deeper({}, 10) == {} and deeper({**r, "start_um": None}, 1)["start_um"] is None


def test_the_table(tmp_path):
    from PySide6 import QtWidgets

    from pyris.engine.twophoton.stage import StageMap
    from pyris.gui.twophoton.window import TwoPhotonWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    e = TwoPhotonEngine(make(tmp_path, speed=20))
    w = TwoPhotonWindow(e)
    told = []
    w.tour.problem = told.append
    w.show()

    def wait(done, seconds=30):
        end = time.monotonic() + seconds
        while not done():
            assert time.monotonic() < end, e.log
            app.processEvents()
            time.sleep(0.005)
    try:
        wait(lambda: e.state == "idle")
        light(e)
        e.session = {"subject_id": "M1"}
        wait(lambda: e.links["power"].state.get("percent") == 15 and all(e.links["detector"].state["on"]))
        assert not w.tour.isVisible() and w.strip.isVisible()
        w.acq.across.click()
        assert w.tour.isVisible() and not w.strip.isVisible() and not w.tour.ready
        w.locations.save.click()
        e.links["stage"].do(lambda d: d.move_to({"x": 30.0, "y": 10.0}))
        wait(lambda: abs(e.position()["x"] - 30) < 0.1)
        w.locations.save.click()
        t = w.tour.table
        assert t.rowCount() == 2 and w.rec_btn.text() == "Record 2 locations"
        col = {t.horizontalHeaderItem(c).text(): c for c in range(t.columnCount())}
        a, b = e.map.locations
        t.item(0, col["Time (s)"]).setText("0,3")
        t.item(0, col["Laser (%)"]).setText("11")
        box = t.cellWidget(1, col["Recording"])
        box.setCurrentIndex(box.findData("z"))
        box.activated.emit(box.currentIndex())
        assert not w.tour.ready and t.item(1, col["State"]).text()  # no z start and stop yet: said in its line
        asked = []
        w.tour._ask = lambda p, words: asked.append(words) or answer

        def to(**at):
            e.links["stage"].do(lambda d: d.move_to(at))
            wait(lambda: all(abs(e.position()[a] - v) < 0.01 for a, v in at.items()))
        start, stop = (t.cellWidget(1, col[k]) for k in ("z start", "z stop"))
        assert start.text() == "Set" and not t.cellWidget(0, col["z start"]).isEnabled()  # a time series has none
        to(x=30.0, y=10.0, z_fine=150.0)
        start.click()
        assert not asked and start.text() == "150.0" and b.record["start_um"] == 150
        to(x=a.at["x"], y=a.at["y"], z_fine=170.0)  # at the other location
        answer = ""
        stop.click()
        assert "different ROI" in asked[0] and "at L1, 32 µm away from L2" in asked[0] and b.record["stop_um"] is None
        answer = "go"
        stop.click()
        wait(lambda: e._way is None and abs(e.position()["x"] - 30) < 0.1)
        assert b.record["stop_um"] is None
        to(x=0.0)
        to(z_fine=170.0)
        answer = "set"
        stop.click()
        assert b.record["stop_um"] == 170 and stop.text() == "170.0" and len(asked) == 3
        to(x=30.0)
        for name, text in (("Step", "10"), ("Frames", "8"), ("Laser (%)", "12 to 20"), ("PMT 1 (%)", "40-")):
            t.item(1, col[name]).setText(text)
        assert len(told) == 1 and "PMT 1" in told[0] and b.record["gains"][0] == [50.0, 50.0]  # stays as it was
        assert a.record["duration_s"] == 0.3 and a.record["power"] == [11.0, 11.0]
        assert (b.record["start_um"], b.record["stop_um"], b.record["frames"], b.record["power"]) == (150, 170, 8, [12, 20])
        assert t.item(1, col["Laser (%)"]).text() == "12 to 20" and w.tour.ready
        assert StageMap.load(e.map.path).locations[1].record == b.record  # kept for the next start
        w._tick()
        w.rec_btn.click()
        wait(lambda: e.tour.busy)
        wait(lambda: not w.rec_btn.isEnabled() and w.stop_btn.isEnabled() and not t.isEnabled() and not w.locations.delete.isEnabled())
        wait(lambda: not e.tour.busy)
        wait(lambda: t.item(1, col["State"]).text() == e.tour.saved["L2"][0])
        wait(lambda: "2 of 2" in w.tour.words.text())  # refreshed five times a second
        assert not told[1:]
        assert [m["location"]["name"] for m in metas(e)] == ["L1", "L2"]
        # the settings of one for all: its z range moves with the depth
        a.at["z_fine"] += 25
        t.selectRow(1)
        w.tour.same.click()
        by = a.at["z_fine"] - b.at["z_fine"]
        assert a.record["kind"] == "z" and a.record["start_um"] == 150 + by and a.record["gains"] is not b.record["gains"]
        t.cellWidget(0, 0).click()
        assert w.rec_btn.text() == "Record 1 location"
        w.acq.across.click()
        assert w.rec_btn.text() == "Record" and w.strip.isVisible()
    finally:
        if e.tour.busy or e.state != "idle":  # else closing asks
            e.stop()
            e.wait_idle(20)
        w.close()
        if e.process.is_alive():
            e.shutdown()


# ---------------------------------------------------------------------- drift, and a stimulation of its own for each place
def spots(*targets, start=0.05):
    from dataclasses import asdict

    from pyris.engine.opto import OptoTarget, StimEvent
    return {"name": "uncaging", "targets": [asdict(OptoTarget(n, "point", x, y)) for n, x, y in targets],
            "events": [asdict(StimEvent(start, [n for n, _, _ in targets[:1]], pulse_ms=4, freq_hz=20, n_pulses=2, power_mw=10))]}


def drifting(e, monkeypatch, by):
    """The tissue moves after the first round: here the stage finds another place at its numbers."""
    from pyris.engine.twophoton import drift
    look = drift.look

    def moved(job, home, frames):
        away = {a: home[a] + by.get(a, 0.0) for a in ("x", "y", "z_fine")}
        job._to(away)
        out = look(job, away, frames)
        job._to(home)
        out.at = {a: home[a] for a in out.at}
        return out
    monkeypatch.setattr(drift, "look", moved)


def lit(e):
    e.cfg["acquisition"]["roi"] = None  # the full field: more to recognise
    light(e)
    until(e, lambda: e.links["power"].state.get("percent") == 15 and e.links["detector"].state["gain"] == [50.0, 50.0])


def known(e):
    e.map.set_calibration([[-2.0, 0.0], [0.0, -1 / 0.75]], 0.0)


def test_the_stage_follows_the_tissue(engine, monkeypatch):
    e, by = engine, {"x": 3.0, "y": -2.0, "z_fine": 2.5}
    lit(e)
    a = place(e, 100, 50, 150, duration_s=0.2)
    at = dict(a.at)
    with pytest.raises(ValueError, match="Calibrate"):
        e.tour.start([a], rounds=2, follow=True)
    known(e)
    with pytest.raises(ValueError, match="two rounds"):
        e.tour.start([a], follow=True)
    drifting(e, monkeypatch, by)
    e.tour.start([a], rounds=3, follow=True)
    e.wait_idle(120)
    assert e.tour.error == "" and a.at == at  # the saved location stays
    seen = [m["location"] for m in metas(e)]
    assert len(seen) == 3 and seen[0]["drift"]["moved_um"] == {"x": 0.0, "y": 0.0, "z_fine": 0.0}
    for m in seen[1:]:
        assert m["drift"]["recognised"]
        assert m["drift"]["moved_um"]["x"] == pytest.approx(3, abs=0.5) and m["drift"]["moved_um"]["y"] == pytest.approx(-2, abs=0.6)
        assert m["drift"]["moved_um"]["z_fine"] == pytest.approx(2.5, abs=1.0) and m["at"]["x"] == pytest.approx(103, abs=0.5)
    assert e.state == "idle" and not e.job


def test_it_follows_no_farther_than_allowed(engine, monkeypatch):
    e = engine
    lit(e)
    known(e)
    a = place(e, 100, 50, 150, duration_s=0.2)
    e.cfg["drift"]["most_um"] = 5.0
    drifting(e, monkeypatch, {"x": 9.0})
    e.tour.start([a], rounds=2, follow=True)
    e.wait_idle(120)
    assert "more than the allowed 5 µm" in e.tour.error and len(metas(e)) == 1 and e.state == "idle"
    assert e.position()["x"] == pytest.approx(100, abs=0.5)


def test_stop_while_it_looks(engine):
    e = engine
    lit(e)
    known(e)
    a = place(e, 100, 50, 150, duration_s=0.2)
    e.cfg["drift"]["frames"] = 200
    e.tour.start([a], rounds=2, follow=True)
    until(e, lambda: e.state == "live")
    e.stop()
    e.wait_idle(30)
    assert e.tour.error == "Stopped." and not metas(e)


def test_each_place_has_its_own_uncaging(tmp_path, monkeypatch):
    cfg = make(tmp_path, speed=20)
    cfg["hardware"]["opto_scan_head"] = True
    e = TwoPhotonEngine(cfg)
    try:
        from pyris.engine.opto import OptoPlan
        from pyris.engine.twophoton.head import nominal_calibration
        e.wait_ready()
        lit(e)
        known(e)
        e.calibration = nominal_calibration(e.cfg)
        a, b = place(e, 100, 50, 150, duration_s=0.3), place(e, -60, 0, 150, duration_s=0.3)
        a.record["opto"] = {"plan": spots(("S1", 300, 150)), "rounds": [2, 2]}
        e.opto_plan = OptoPlan.from_dict(spots(("page", 200, 200)))
        drifting(e, monkeypatch, {"x": 0.3})  # less than is worth a move: the laser is aimed at where the spine is now
        e.tour.start([a, b], rounds=3, follow=True)
        e.wait_idle(180)
        assert e.tour.error == "", e.log
        got = [(m["location"]["name"], m["location"]["round"], (m["opto"] or {}).get("pulses", 0)) for m in metas(e)]
        assert got == [("L1", 1, 0), ("L2", 1, 0), ("L1", 2, 2), ("L2", 2, 0), ("L1", 3, 0), ("L2", 3, 0)]
        from test_twophoton_engine import about
        m = next(m for m in metas(e) if m["opto"])
        target, = OptoPlan.load(about(e) / f"{m['base']}_opto.yaml").targets
        assert target.x - 300 == pytest.approx(m["location"]["drift"]["left_px"][0], abs=0.01) and abs(target.x - 300) > 0.2
        # a target that the head cannot reach is refused before the first place
        a.record["opto"]["plan"] = spots(("S1", 30000, 150))
        with pytest.raises(ValueError, match="L1"):
            e.tour.start([a, b], rounds=3)
        # a place that is not recognised gets no light
        a.record["opto"] = {"plan": spots(("S1", 300, 150)), "rounds": [1, 3]}
        n = len(metas(e))
        drifting(e, monkeypatch, {"x": -800.0, "y": -900.0})  # not (900, 700): what the simulated sample has there looks a little like this place
        e.tour.start([a], rounds=2, follow=True)
        e.wait_idle(120)
        assert "cannot be aimed" in e.tour.error and len(metas(e)) == n + 1
    finally:
        e.shutdown()


def test_panel_with_pulses_and_drift(tmp_path):
    from pyris.engine.opto import OptoPlan
    from pyris.engine.twophoton.stage import StageMap
    from pyris.gui.twophoton.window import TwoPhotonWindow
    from PySide6 import QtWidgets
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    cfg = make(tmp_path, speed=20)
    cfg["hardware"]["opto_scan_head"] = cfg["drift"]["offered"] = True
    e = TwoPhotonEngine(cfg)
    w = TwoPhotonWindow(e)
    told = []
    w.tour.problem = told.append
    w.show()
    try:
        until(e, lambda: e.state == "idle")
        lit(e)
        a, b = place(e, 0, 0, 0, duration_s=0.3), place(e, 40, 0, 0, duration_s=0.3)
        w.acq.across.click()
        w.tour.fill()
        t, p = w.tour.table, w.tour
        assert p.follow.isVisible() and p.pulses.isVisible()
        col = {t.horizontalHeaderItem(c).text(): c for c in range(t.columnCount())}["Pulses"]
        t.selectRow(0)
        p.pulses.click()
        assert "no events" in told.pop() and "opto" not in a.record
        e.opto_plan = OptoPlan.from_dict(spots(("S1", 300, 150)))
        p.rounds.setValue(3)
        p.pulses.click()
        assert a.record["opto"]["rounds"] == [2, 2] and t.item(0, col).text() == "2" and "opto" not in b.record
        t.item(0, col).setText("2 to 3")
        assert a.record["opto"]["rounds"] == [2, 3] and t.item(0, col).text() == "2 to 3"
        t.item(0, col).setText("3 to 2")
        assert told.pop() and a.record["opto"]["rounds"] == [2, 3]
        p.rounds.setValue(1)
        assert any("round 2" in x for x in p._errors["L1"])
        p.same.click()  # targets stay with their location
        assert "opto" not in b.record
        p.take.click()
        assert a.record["opto"]["rounds"] == [2, 3]
        assert "opto" in StageMap.load(e.map.path).locations[0].record
        t.item(0, col).setText("")
        assert "opto" not in a.record and t.item(0, col).text() == ""
    finally:
        w.close()
        if e.process.is_alive():
            e.shutdown()


def test_the_present_setups_have_neither(tmp_path):
    from pyris.engine.config import load_config
    from pyris import rigs
    for rig in ("rig2-2p", "rig4-2p"):
        cfg = load_config(rigs.RIG_FOLDER / rig / "rig.yaml")
        assert cfg["drift"]["offered"] is False and cfg["hardware"]["opto_scan_head"] is False
