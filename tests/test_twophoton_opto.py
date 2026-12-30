"""Opto stimulation of the two-photon setups: the pulses, how the scanner's board plays them, and a recording with them."""

import copy
import csv
import json
import os
import sys
import time
import types

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_twophoton_engine import about, details, e_folder, light, make  # noqa: E402

from pyris import rigs  # noqa: E402
from pyris.engine.config import load_config, on_aux, plays_opto  # noqa: E402
from pyris.engine.opto import OptoPlan, OptoTarget, StimEvent, make_sequence  # noqa: E402
from pyris.engine.playback import Region  # noqa: E402
from pyris.engine.twophoton.binfile import BinReader  # noqa: E402
from pyris.engine.twophoton.engine import TwoPhotonEngine  # noqa: E402
from pyris.engine.calibration import GalvoCalibration  # noqa: E402
from pyris.engine.twophoton.head import nominal_calibration, simulated_head  # noqa: E402
from pyris.engine.twophoton.opto import make_pulses, turn_round, write_stim  # noqa: E402
from pyris.engine.twophoton.scan import make_plan  # noqa: E402
from pyris.engine.twophoton.settings import TWOPHOTON  # noqa: E402

RATE = 24000.0


@pytest.fixture
def cfg():
    return copy.deepcopy(TWOPHOTON)


def event(start=1.0, targets=(), **more):
    return StimEvent(start, list(targets), **{"pulse_ms": 15.0, "freq_hz": 20.0, "n_pulses": 20, "power_mw": 20.0, **more})


def test_pulses_are_counted_in_lines(cfg):
    p, errors, warnings = make_pulses(OptoPlan(events=[event(5), event(1, repeats=2, repeat_interval_s=2)]), cfg, RATE, 10)
    assert not errors and not warnings and len(p.on) == 60
    assert p.on[:3].tolist() == [24000, 25200, 26400] and p.on[20] == 72000 and p.on[40] == 120000
    assert set((p.off - p.on).tolist()) == {360} and p.lines == p.off[-1]
    assert p.event[[0, 20, 40]].tolist() == [0, 0, 1] and p.repeat[20] == 1 and p.pulse[39] == 19
    gate = p.gate(0, p.lines + 10)
    assert gate.sum() == 60 * 360 and not gate[23999] and gate[24000] and gate[24359] and not gate[24360]
    assert np.array_equal(p.gate(25000, 26000), gate[25000:26000])


def test_light_in_the_turn_round(cfg):
    start, length = turn_round(cfg, RATE)
    line, image, first = 1e6 / RATE, 750 * 4 / 200, 2512 / 200
    assert start == pytest.approx(first + image + 1) and start + length == pytest.approx(line + first - 1)  # up to the next image
    p = make_pulses(OptoPlan(events=[event()]), cfg, RATE)[0]
    assert p.mean_mw == pytest.approx(20 * length / line)
    cfg["digitizer"]["samples_per_pixel"] = 11  # the image takes the whole line
    assert "no time is left" in make_pulses(OptoPlan(events=[event()]), cfg, RATE)[1][0]
    cfg["acquisition"]["opto_turn_round"] = False
    p, errors, warnings = make_pulses(OptoPlan(events=[event()]), cfg, RATE)
    assert p.turn_us is None and p.mean_mw == 20 and not errors and "stripes" in warnings[0]


@pytest.mark.parametrize("events, words", [
    ([event(power_mw=51)], "outside 0 to 50"), ([event(freq_hz=0)], "larger than 0"), ([event(n_pulses=0)], "larger than 0"),
    ([event(-1)], "before the recording"), ([event(pulse_ms=0.01)], "at least"), ([event(pulse_ms=50)], "do not fit"),
    ([event(repeats=2, repeat_interval_s=0.5)], "repeated every"), ([event(1), event(1.5)], "overlap"),
    ([event(9.5)], "after the recording"), ([event(1), event(4, power_mw=5)], "one power"), ([event(targets=["T1"])], "no scan head")])
def test_what_cannot_be_played_is_refused(cfg, events, words):
    p, errors, _ = make_pulses(OptoPlan(events=events), cfg, RATE, 10)
    assert p is None and len(errors) == 1 and words in errors[0]


def test_sequence_at_given_times():
    pulse = {"pulse_ms": 5, "freq_hz": 10, "n_pulses": 3, "power_mw": 1}
    assert [(e.start_s, e.targets) for e in make_sequence([], 0, 1, times=[5, 12.5, 40], **pulse)] == [(5, []), (12.5, []), (40, [])]
    assert [e.start_s for e in make_sequence([], 2, 3, 3, **pulse)] == [2, 5, 8]
    assert [(e.start_s, e.targets) for e in make_sequence(["A", "B"], 0, 1, times=[1, 2, 7], **pulse)] == \
        [(1, ["A"]), (2, ["B"]), (7, ["A"])]


@pytest.mark.parametrize("rig", ["rig2-2p", "rig4-2p"])
def test_opto_laser_of_the_setups_lights_the_whole_field(rig):
    c = load_config(rigs.RIG_FOLDER / rig / "rig.yaml")
    assert c["hardware"]["opto"] and c["hardware"]["opto_scan_head"] is False
    assert on_aux(c) and not plays_opto(c) and not c["scanner"]["opto_line"]
    assert not make_pulses(OptoPlan(events=[event()]), c, RATE)[1]
    assert "no scan head" in make_pulses(OptoPlan(events=[event(targets=["T1"])]), c, RATE)[1][0]


def test_scan_head_aims_at_targets(cfg):
    cfg["hardware"]["opto_scan_head"] = True
    circle = OptoTarget("A", "circle", 300, 200, radius=20, fill="spiral", spacing_px=15, aspect=0.5)
    x, y = np.array(circle.points()).T
    assert ((x - 300) ** 2 + ((y - 200) / 0.5) ** 2).max() <= 20.01 ** 2 and len(x) > 5  # round where pixels are twice as high
    plan = OptoPlan(targets=[circle, OptoTarget("B", "point", 750, 0)], events=[event(1, ["B"]), event(4, ["A"])])
    assert "not calibrated" in make_pulses(plan, cfg, RATE)[1][0]
    p, errors, _ = make_pulses(plan, cfg, RATE, 10, nominal_calibration(cfg))
    assert not errors and p.spots[0][0] == "B" and p.spots[0][3:] == pytest.approx((2, -2))
    assert {s[0] for s in p.spots[20:]} == {"A"} and p.mean_mw < 20
    settle = round(cfg["galvo"]["settle_us"] * 1e-6 * RATE)
    assert p.galvo_t[0] == p.on[0] - settle and (p.on[21:40] - p.off[20:39]).min() >= settle  # dark while it moves


def test_pulses_of_one_file(cfg, tmp_path):
    p = make_pulses(OptoPlan(events=[event(0.99, n_pulses=2, freq_hz=50)]), cfg, RATE)[0]  # lines 23760 and 24240
    scan = make_plan(cfg)
    assert scan.roi[3] == 400
    assert write_stim(tmp_path / "a.csv", p, scan, 0, 60) == 1 and write_stim(tmp_path / "b.csv", p, scan, 60, 60) == 1
    row = next(csv.DictReader(open(tmp_path / "b.csv", encoding="utf-8")))
    assert (row["on_s"], row["on_frame"], row["on_line"], row["off_line"], row["pulse"]) == ("0.010000", "0", "240", "200", "2")
    assert row["off_frame"] == "1"


class Board:
    """nidaqmx that keeps what was asked for. A digital task takes at most `room` samples before others are played."""

    def __init__(self, monkeypatch):
        self.log, self.levels, self.played, self.room, self.fail = [], {}, [], 10 ** 9, False
        board = self

        class Any:
            def __init__(self, name=""):
                self.__dict__["name"] = name

            def __getattr__(self, k):
                return Any(k)

            def __setattr__(self, k, v):
                board.log.append((k, v))

            def __call__(self, *a, **k):
                board.log.append((self.name, a, k))
                return Any(self.name)

        class Task:
            def __init__(self):
                self.line, self.clocked = None, False
                self.do_channels = types.SimpleNamespace(add_do_chan=lambda n: setattr(self, "line", n))
                self.ao_channels, self.co_channels, self.triggers = Any("ao"), Any("co"), Any("triggers")
                self.timing = types.SimpleNamespace(cfg_samp_clk_timing=self._clock, cfg_implicit_timing=Any("implicit"))
                self.out_stream = types.SimpleNamespace(space_avail=board.room)

            def _clock(self, rate, **k):
                self.clocked = True
                board.log.append(("clock", self.line, k))

            def __enter__(self):
                return self

            def __exit__(self, *a): ...

            def write(self, data, auto_start=False):
                if self.line and self.clocked:
                    board.played.append(np.asarray(data))
                elif self.line:
                    board.levels[self.line] = data
                    board.log.append(("level", self.line, data))

            def is_task_done(self):
                if board.fail:
                    raise RuntimeError("underflow")

            def start(self): ...

            def close(self):
                board.log.append(("closed", self.line))
        ni = types.ModuleType("nidaqmx")
        ni.Task = Task
        ni.system = types.ModuleType("nidaqmx.system")
        ni.system.Device = lambda name: types.SimpleNamespace(product_type="PXIe-6341")
        ni.constants = types.ModuleType("nidaqmx.constants")
        ni.constants.AcquisitionType, ni.constants.RegenerationMode = Any("mode"), Any("regeneration")
        for name, m in (("nidaqmx", ni), ("nidaqmx.system", ni.system), ("nidaqmx.constants", ni.constants)):
            monkeypatch.setitem(sys.modules, name, m)


def scanner(cfg, **more):
    from pyris.drivers.scanner.ni_resonant import NiResonant
    cfg["scanner"].update(shutter_line="port0/line16", line_clock_in="/Dev2/PFI1", shutter_open_ms=0, **more)
    s = NiResonant(cfg)
    s.open()
    return s


@pytest.mark.parametrize("turn", [True, False])
def test_board_plays_the_pulses_on_the_line_clock(cfg, monkeypatch, turn):
    from pyris.engine.twophoton.scan import make_plan
    board, scan = Board(monkeypatch), make_plan(cfg)
    cfg["acquisition"]["opto_turn_round"] = turn
    pulses = make_pulses(OptoPlan(events=[event(1), event(30)]), cfg, RATE)[0]
    s = scanner(cfg)
    with pytest.raises(RuntimeError, match="opto_line"):
        s.start(scan, pulses)
    s.close()
    s = scanner(cfg, opto_line="port0/line1")
    assert board.levels["Dev2/port0/line1"] is False  # dark from the start
    if turn:
        with pytest.raises(RuntimeError, match="opto_counters"):
            s.start(scan, pulses)
        cfg["scanner"]["opto_counters"] = ["ctr0", "ctr1"]
    s.start(scan, pulses)
    end = time.time() + 5
    while sum(len(x) for x in board.played) < (pulses.lines + 1) * (1 + turn) and time.time() < end:
        time.sleep(0.01)
    out = np.concatenate(board.played)
    clock = next(e for e in board.log if e[0] == "clock" and e[1] == "Dev2/port0/line1")[2]
    assert clock["source"] == ("/Dev2/Ctr1InternalOutput" if turn else "/Dev2/PFI1") and clock["samps_per_chan"] == len(out)
    lines = out[::2] if turn else out
    assert np.array_equal(lines, pulses.gate(0, pulses.lines + 1)) and not lines[-1] and (not turn or not out[1::2].any())
    assert not s.problem and len(board.played) > 1
    board.log.clear()
    s.stop()
    assert ("closed", "Dev2/port0/line1") in board.log and board.levels["Dev2/port0/line1"] is False
    assert board.levels["Dev2/port0/line16"] is False


def test_board_that_cannot_go_on_goes_dark(cfg, monkeypatch):
    from pyris.engine.twophoton.scan import make_plan
    board = Board(monkeypatch)
    cfg["scanner"]["opto_counters"] = ["ctr0", "ctr1"]
    s = scanner(cfg, opto_line="port0/line1")
    board.room, board.fail = 0, True
    board.levels.clear()
    s.start(make_plan(cfg), make_pulses(OptoPlan(events=[event(60)]), cfg, RATE)[0])
    end = time.time() + 5
    while not s.problem and time.time() < end:
        time.sleep(0.01)
    assert "underflow" in s.problem
    s.stop()
    assert board.levels["Dev2/port0/line1"] is False
    cfg["hardware"]["opto_scan_head"] = True
    plan = OptoPlan(targets=[OptoTarget("A", "point", 10, 10)], events=[event(1, ["A"])])
    with pytest.raises(RuntimeError, match="not entered in the rig file: galvo.device"):
        s.start(make_plan(cfg), make_pulses(plan, cfg, RATE, None, nominal_calibration(cfg))[0])


def test_board_closes_the_shutter_before_the_beam_stands_still(cfg, monkeypatch):
    from pyris.drivers.scanner import ni_resonant
    from pyris.engine.twophoton.scan import make_plan
    board, waits = Board(monkeypatch), []
    s = scanner(cfg, opto_line="port0/line1")
    s.s.update(shutter_open_ms=20, resonant_start_ms=500)
    monkeypatch.setattr(ni_resonant.time, "sleep", lambda t: waits.append(t) or board.log.append(("wait", t)))
    s.start(make_plan(cfg))
    assert waits[-1] == 0.5 and not s.problem  # it swings fully before anybody opens the shutter
    s.set_shutter(True)
    board.fail = True
    assert "galvo stopped" in s.problem
    board.log.clear()
    s.stop()
    kinds = [e for e in board.log if e[0] in ("level", "wait", "closed", "add_ao_voltage_chan")]
    assert kinds[:3] == [("level", "Dev2/port0/line16", False), ("wait", 0.02), ("closed", None)] and kinds[3][0] == "add_ao_voltage_chan"
    # a shutter that cannot be closed must not keep the galvo and the opto laser from being switched off
    board.log.clear()
    board.levels["Dev2/port0/line1"] = True

    def broken(_on):
        raise RuntimeError("no such line")
    monkeypatch.setattr(s, "set_shutter", broken)
    with pytest.raises(RuntimeError, match="no such line"):
        s.close()
    assert board.levels["Dev2/port0/line1"] is False and any(e[0] == "add_ao_voltage_chan" for e in board.log) and not s.connected


def test_resonant_scanner_stays_on_until_the_end(cfg, monkeypatch):
    """The animal must not hear when a scan starts."""
    from pyris.drivers.scanner.ni_resonant import NiResonant
    from pyris.engine.twophoton.scan import make_plan
    Board(monkeypatch)
    volts, write = [], NiResonant._volts
    monkeypatch.setattr(NiResonant, "_volts", lambda self, names, values: volts.append(dict(zip(names, values))) or write(self, names, values))
    s = scanner(cfg)
    assert volts[-1] == {"resonant_amplitude": 0.0}
    volts.clear()
    for _ in range(2):
        s.start(make_plan(cfg))
        s.stop()
    assert [v["resonant_amplitude"] for v in volts if "resonant_amplitude" in v] == [4.5]  # once, not at every start and stop
    s.close()
    assert volts[-1] == {"resonant_amplitude": 0.0}


@pytest.fixture
def engine(tmp_path):
    e = TwoPhotonEngine(make(tmp_path))
    e.wait_ready()
    yield e
    e.shutdown()


def test_recording_with_pulses(engine):
    e = engine
    light(e)
    e.cfg["acquisition"].update(duration_s=1.0, opto_turn_round=False)  # so that the pulses are seen in the images
    e.cfg["storage"]["max_file_min"] = 0.5 / 60
    e.opto_plan.events = [StimEvent(0.2, [], pulse_ms=2, freq_hz=50, n_pulses=20, power_mw=20)]
    e.start_recording()
    lit = False
    while e.state == "recording":
        e.poll()
        lit |= bool(e.links["laser"].state["emission"]) and e.links["laser"].state["power_mw"] == 20
        time.sleep(0.01)
    assert lit and e.last_result["problems"] == [] and len(e.last_result["files"]) == 2
    end = time.time() + 3
    while e.links["laser"].state["emission"] and time.time() < end:
        time.sleep(0.02)
    assert not e.links["laser"].state["emission"]
    pulses = 0
    for path in e_folder(e).glob("*_acq.json"):
        m = json.loads(path.read_text(encoding="utf-8"))
        rows = list(csv.DictReader(open(about(e) / f"{m['base']}_stim.csv", encoding="utf-8")))
        assert len(rows) == m["opto"]["pulses_in_this_file"] and m["opto"]["wavelength_nm"] == 637
        assert OptoPlan.load(about(e) / f"{m['base']}_opto.yaml").events == e.opto_plan.events
        pulses += len(rows)
        movie = BinReader(m["files"]["ch610"])
        level = np.concatenate([movie.frame(i).mean(axis=1) for i in range(movie.total)])  # of every line
        planned = np.zeros(len(level), bool)
        for r in rows:
            a, b = (int(r[f"{k}_frame"]) * 80 + int(r[f"{k}_line"]) for k in ("on", "off"))
            planned[a:b] = True
        assert planned.any() and np.array_equal(level > 500, planned)  # exactly the lines of the table are bright
    assert pulses == 20


def test_pulses_only_in_a_time_series_and_test_event(engine):
    e = engine
    light(e)
    e.opto_plan.events = [event(0.1, n_pulses=2)]
    assert e.plan()[1].pulses is not None and not e.plan()[1].errors
    e.cfg["acquisition"]["type"] = "z"
    e.cfg["zseries"].update(start_um=0.0, stop_um=10.0)
    assert "needs a time series" in e.plan()[1].errors[0]
    e.cfg["acquisition"].update(type="time", duration_s=0.15)
    with pytest.raises(ValueError, match="after the recording"):
        e.start_recording()
    e.start_live(OptoPlan(events=[event(0.1, power_mw=3)]))
    end = time.time() + 5
    while not e.links["laser"].state["emission"] and time.time() < end:
        e.poll()
        time.sleep(0.01)
    assert e.links["laser"].state["power_mw"] == 3 and e.state == "live"
    e.stop()
    e.wait_idle(10)
    end = time.time() + 3
    while e.links["laser"].state["emission"] and time.time() < end:
        time.sleep(0.02)
    assert not e.links["laser"].state["emission"] and not list(about(e).glob("*_stim.csv"))


def test_scan_head_is_calibrated_with_marks_and_then_hits(tmp_path):
    cfg = make(tmp_path)
    cfg["hardware"]["opto_scan_head"] = True
    cfg["scan"].update(resonance_hz=12000)
    cfg["galvo"].update(mark_average=8, mark_ms=200.0, grid=4)
    e = TwoPhotonEngine(cfg)

    def run(start, *args):
        start(*args)
        end = time.time() + 60
        while (e.head.busy or e.head._then_check or e.state != "idle") and time.time() < end:
            e.poll()
            time.sleep(0.005)
        return e.head.result
    try:
        e.wait_ready()
        aimed = OptoPlan(targets=[OptoTarget("A", "point", 300, 200)], events=[event(1, ["A"])])
        assert "not calibrated" in e.opto_pulses(e.plan()[0], aimed)[1][0]
        with pytest.raises(RuntimeError, match="not calibrated"):
            e.head.check()
        assert run(e.head.calibrate) is None and "were seen" in e.head.error and e.calibration is None  # no light, no image
        light(e)
        time.sleep(0.5)
        r = run(e.head.calibrate)
        assert not e.head.error and r["what"] == "checked" and r["marks"] == 5  # the check follows by itself
        assert r["max_um"] < 1.5
        assert not (e_folder(e)).exists() or not list(e_folder(e).glob("*.bin"))
        # without the calibration the head points elsewhere, with it at the ROI
        wanted = np.array([[200.0, 120.0], [520.0, 300.0]])
        off = np.hypot(*((simulated_head(cfg, nominal_calibration(cfg).pixels_to_volts(wanted)) - wanted) * (0.5, 0.75)).T)
        assert off.min() > 5
        r = run(e.head.check, wanted)
        assert np.allclose([p for p, _ in r["places"]], wanted) and r["max_um"] < 1.5
        volts = e.opto_pulses(e.plan()[0], aimed)[0].spots[0][3:5]
        assert np.allclose(simulated_head(cfg, volts)[0], (300, 200), atol=2)
        # kept for the next start, but not for another scan
        file = tmp_path / "rig2-2p" / "opto_calibration_simulated.yaml"
        assert GalvoCalibration.load(file).pixel_to_volts(300, 200) == pytest.approx(volts, abs=1e-3)
        cfg["scanner"]["resonant_amplitude_v"] = 3.0
        assert "Calibrate it again" in e.opto_pulses(e.plan()[0], aimed)[1][0]
        cfg["galvo"]["half_range_v"] = 11
        with pytest.raises(ValueError, match="galvo.limit_v"):
            e.head.calibrate()
        cfg["galvo"]["half_range_v"] = 1.8
        e.head.calibrate()
        e.head.cancel()
        assert run(lambda: None) is None and e.head.error == "Stopped." and e.calibration is not None
    finally:
        e.shutdown()


def test_line_on_the_auxiliary_board(tmp_path):
    """pyRIS records without the opto laser, never opens it, and does not show the page Stim, which is on the other computer."""
    from PySide6 import QtWidgets

    from pyris.gui.twophoton.window import TwoPhotonWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    cfg = make(tmp_path)
    cfg["hardware"]["opto_from"] = "aux"
    e = TwoPhotonEngine(cfg)
    w = TwoPhotonWindow(e)
    try:
        w.show()
        e.wait_ready()
        assert "laser" not in e.links and e.opto_on_aux and not e.has_opto and cfg["laser"]["wavelength_nm"] == 637
        assert w.page_list.item("Stim").isHidden()  # the other computer has it
        w.show_page("Stim")
        for _ in range(20):
            app.processEvents()
            time.sleep(0.02)
        w._tick()
        w.stim.select("opto")
        app.processEvents()
        view = w.stim.views["opto"]
        assert w.opto is None and "on Aux: control it there" in view.elsewhere.text() and not view.controls.isVisible()
        w.show_page("Acquire")
        app.processEvents()
        assert w.laser.opto is None  # nor does the laser panel have controls
        e.opto_plan.events = [event(0.1, n_pulses=1)]
        assert e.plan()[1].pulses is None
        assert "auxiliary computer" in e.opto_pulses(e.plan()[0], e.opto_plan)[1][0]
        light(e)
        e.session = {"subject_id": "M1"}
        e.start_recording()
        end = time.time() + 20
        while (e.last_result is None or e.state != "idle") and time.time() < end:
            app.processEvents()
            time.sleep(0.01)
        meta = json.loads(next((tmp_path / "data").rglob("*_acq.json")).read_text(encoding="utf-8"))
        assert meta["opto_from"] == "aux" and meta["opto"] is None
    finally:
        w.close()
        e.shutdown()


def test_where_the_line_is():
    c = {"hardware": {"opto": True}}
    assert plays_opto(c) and not on_aux(c)
    c["hardware"]["opto_from"] = "aux"
    assert on_aux(c) and not plays_opto(c)
    c["hardware"]["opto"] = False
    assert not on_aux(c) and not plays_opto(c)
    c["hardware"]["opto_from"] = "Dev2"
    with pytest.raises(ValueError, match="opto_from"):
        on_aux(c)


@pytest.mark.parametrize("head", [False, True])
def test_the_page(tmp_path, head):
    from PySide6 import QtWidgets

    from labstyle import apply_plot_style, apply_style
    from pyris.gui.opto_tab import E_COLS, SequenceDialog
    from pyris.gui.twophoton.window import TwoPhotonWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    apply_plot_style()
    cfg = make(tmp_path)
    cfg["hardware"]["opto_scan_head"] = head
    e = TwoPhotonEngine(cfg)
    e.calibration = nominal_calibration(cfg) if head else None
    w = TwoPhotonWindow(e)

    def until(done, seconds=15):
        end = time.time() + seconds
        while not done() and time.time() < end:
            app.processEvents()
            time.sleep(0.01)
        assert done(), w.problem_text()
    try:
        w.show()
        e.session = {"subject_id": "M1"}
        until(lambda: e.state == "idle")
        light(e)
        o = w.opto
        w.show_page("Stim")
        assert o.target_panel.isVisible() == head and o.et.isColumnHidden(E_COLS.index("targets")) != head
        w.acq.duration.setValue(1.0)
        e.set_regions([Region("R1", "circle", 250, 130, radius=8, aspect=0.5),
                       Region.polygon("R2", [(280, 150), (300, 150), (300, 160), (280, 160)])])
        o.from_rois.click()
        if head:
            assert [t.name for t in o.plan.targets] == ["R1", "R2"]
            t = o.plan.targets[1]
            assert (t.x, t.y) == pytest.approx((290, 155)) and np.pi * t.radius ** 2 * t.aspect == pytest.approx(200, rel=1e-3)
            o.tt.selectRow(0)
        o._add_event()
        assert "after the recording" in o.result.text() and w._plan.errors
        for k, v in (("start_s", "0.2"), ("pulse_ms", "10"), ("freq_hz", "10"), ("n_pulses", "3"), ("power_mw", "2")):
            o.et.item(0, E_COLS.index(k)).setText(v)
        assert o.result.text().startswith("OK: 1 events") and not w._plan.errors
        assert o.plan.events[0].targets == (["R1"] if head else [])
        # both channels on top of each other, each with its own colour and contrast
        o.live_btn.click()
        until(lambda: all(len(s) > 2 for s in o._stacks))
        until(lambda: all(p._frame is not None for p in o.images))
        a, b = o.images
        assert a.img.scene() is b.img.scene() and (a.color, b.color) == ("green", "red") and b.levels() != a.levels()
        o.freeze.setChecked(True)
        o._redraw()
        assert all(np.array_equal(p._frame, np.maximum.reduce([f for _, f in s])) for p, s in zip(o.images, o._stacks))
        o.channel.setCurrentIndex(1)
        assert a.img.isVisible() and not b.img.isVisible() and a.color == "grey"
        until(lambda: w.rec_btn.isEnabled())
        w.rec_btn.click()
        until(lambda: e.last_result is not None and e.state == "idle")
        assert e.last_result["problems"] == []
        m = details(e)
        assert m["opto"]["scan_head"] == head and m["opto"]["only_in_turn_round"] and m["opto"]["pulses"] >= 3
        rows = list(csv.DictReader(open(about(e) / f"{m['base']}_stim.csv", encoding="utf-8")))
        assert ({r["target"] for r in rows} == {"R1"}) if head else "target" not in rows[0]
        until(lambda: o.try_btn.isEnabled())
        o.try_btn.click()
        until(lambda: e.state == "live" and e.links["laser"].state["emission"])
        until(lambda: w.stop_btn.isEnabled())
        w.stop_btn.click()
        until(lambda: e.state == "idle" and not e.links["laser"].state["emission"])
        d = SequenceDialog(["R1"] if head else None, o)
        d.at.setText("1, x")
        assert not d.ok.isEnabled()
        d.at.setText("5; 1.5 3")
        assert d.ok.isEnabled() and d.values()["times"] == [1.5, 3, 5] and not d.start.isEnabled()
        w.nav.setCurrentRow(0)
        w.acq.types["z"].click()
        assert any("needs a time series" in x for x in w._plan.errors)
    finally:
        w.close()
        app.processEvents()


def test_pulses_fit_the_shutter_of_the_laser(cfg):
    cfg["laser"].update(switched_by="shutter")
    wrong = lambda **more: make_pulses(OptoPlan(events=[event(**more)]), cfg, RATE, 10)[1]  # noqa: E731
    assert "measure and enter" in wrong()[0]
    cfg["laser"].update(shutter_open_ms=12, shutter_close_ms=20)
    assert not wrong()
    assert "shortest one of this laser" in wrong(pulse_ms=8)[0] and "do not fit" in wrong(pulse_ms=35)[0]


def test_a_scan_waits_until_the_opto_laser_can_give_light():
    """Some lasers need seconds from the command to the light (OBIS): the first pulses would be dark."""
    from types import SimpleNamespace as Has

    from pyris.engine.twophoton.engine import TwoPhotonEngine
    did = []
    laser = Has(START_S=10.0, set_power=lambda mw: did.append(mw), set_emission=did.append, wait_for_light=lambda lead: did.append(("wait", lead)))
    link = Has(driver=laser, do=lambda f, quiet: Has(result=lambda timeout: f(laser)))
    engine = Has(links={"laser": link}, _check_first_use=lambda p: None)
    TwoPhotonEngine._arm_opto(engine, Has(patterns=(), power_mw=5.0, on=np.array([800, 1600]), line_rate_hz=8000.0))
    assert did == [5.0, True, ("wait", 0.1)]
