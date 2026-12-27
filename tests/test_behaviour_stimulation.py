"""The stimulation beside the behaviour camera: pulses at digital inputs, which are copies of the lines that the Main computer drives."""

import copy
import csv
import json
import sys
import time
import types

import numpy as np
import pytest

from pyris.engine.behaviour.engine import BehaviourEngine
from pyris.engine.behaviour.settings import BEHAVIOUR, check, pulse_inputs
from pyris.engine.behaviour.stimulation import Pulses
from pyris.engine.stim.rows import rows_of_files

INPUTS = [{"name": "Opto 473 nm", "line": "port0/line2"}, {"name": 'TMS, "left"', "line": " port0/line3 "}, {"name": "not used", "line": ""}]
NAMES = ["Opto 473 nm", 'TMS, "left"']


def until(done, seconds=20, why="took too long"):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, why
        time.sleep(0.005)


@pytest.fixture
def make(tmp_path):
    made = []

    def make(listen=True, inputs=INPUTS, **simulation):
        cfg = copy.deepcopy(BEHAVIOUR)
        cfg.update(save_folder=str(tmp_path / "data"), test_stack_id_folder=str(tmp_path / "ids"), min_free_disk_gb=0, _path=str(tmp_path / "rig.yaml"))
        cfg["save"]["format"] = "eye"
        cfg["tracking"]["on"] = False
        cfg["training"]["labels_folder"] = str(tmp_path / "labels")
        cfg["stimulation"]["inputs"] = copy.deepcopy(inputs)
        cfg["simulation"].update(simulation)
        (tmp_path / "data").mkdir(exist_ok=True)
        e = BehaviourEngine(cfg)
        made.append(e)
        e.wait_ready()
        if listen:
            e.listen()
        return e
    yield make
    for e in made:
        e.shutdown()


def test_changes_at_the_inputs_become_pulses():
    p = Pulses(NAMES)
    assert p.changed(10.0, [(False, False)]) == [] and p.changed(10.5, [(True, False)]) == []
    assert p.changed(10.7, [(False, True)]) == [(0, 10.5, 10.7)] and p.high == {1: 10.7}
    assert p.changed(10.8, [(True, True), (False, True)]) == [(0, 10.8, 10.8)]  # shorter than the time between two looks: seen all the same
    opto, tms = p.rows(11.0, 0.25)
    assert (opto.name, opto.nm, tms.name, tms.nm) == ("Opto 473 nm", 473, 'TMS, "left"', None)
    assert np.allclose((opto.on, opto.off), [[-0.2], [-0.2]]) and np.allclose((tms.on, tms.off), [[-0.3], [0.0]])  # that one still lasts
    assert len(p.rows(11.0, 1)[0].on) == 2
    p.restart()
    assert not p.over and not p.high and [len(r.on) for r in p.rows(12.0, 100)] == [0, 0]


def test_which_inputs_are_used():
    cfg = copy.deepcopy(BEHAVIOUR)
    assert pulse_inputs(cfg) == [] and [i["name"] for i in pulse_inputs(cfg, simulated=True)] == ["Opto 473 nm"]  # to see it in a simulated setup
    cfg["stimulation"]["inputs"] = INPUTS
    assert pulse_inputs(cfg) == pulse_inputs(cfg, simulated=True) == [{"name": n, "line": f"port0/line{k}"} for n, k in zip(NAMES, (2, 3))]
    cfg["stimulation"]["inputs"] = [{"name": "", "line": "port0/line2"}]
    assert pulse_inputs(cfg)[0]["name"] == "port0/line2"
    check(cfg)
    for other, why in (({"name": "TMS", "line": "Port0/line2"}, "entered twice"), ({"name": "PORT0/line2", "line": "port0/line3"}, "have the name")):
        cfg["stimulation"]["inputs"] = [{"name": "", "line": "port0/line2"}, other]
        with pytest.raises(ValueError, match=why):
            check(cfg)


def told(number, rise, **more):
    return {"file": number, "rise": rise, "unix_ns": 0, "seen": True, "follows": False, "by_hand": True, "started": __import__("datetime").datetime.now(), **more}


def test_each_recording_gets_its_pulses_and_they_are_read_like_those_of_other_programs(make, tmp_path):
    e, folder = make(listen=False), tmp_path / "data"
    hear = e._from_camera
    now = {"fps": 30, "lost": 0, "high": False, "by_hand": True, "images": 9, "bytes": 0, "waiting": 0, "late": 0.0}
    hear("live", 100.0)
    for t, states in ((100.5, [(False, False)]), (101, [(True, False)]), (102, [(False, False)]), (109.9, [(True, False)])):
        hear("pulses", (t, states))
    hear("began", told(1, 110.0, folder=str(folder), base="a", save=e.cfg["save"]))
    hear("pulses", (110.2, [(False, False)]))
    hear("pulses", (111.0, [(True, False), (False, False)]))
    hear("pulses", (111.4, [(False, True)]))
    hear("now", {**now, "t": 111.5})
    done = (folder / "a_eye_stim.csv").read_text().splitlines()
    assert done == ["module,signal,on_s,off_s,shape", "Opto 473 nm,trigger,-0.1000,0.2000,ttl", "Opto 473 nm,trigger,1.0000,1.0000,ttl"]  # written at once
    for t, states in ((111.6, [(False, False)]), (112.0, [(False, True)]), (113.5, [(True, True)]), (113.6, [(False, False)])):
        hear("pulses", (t, states))
    hear("began", told(2, 113.55, folder=str(folder), base="b", save=e.cfg["save"]))
    ended = {"images": 9, "saved": 9, "lost": 0, "unsaved": 0, "size": (744, 480), "first_t": 110.0, "last_t": 113.0, "problems": []}
    hear("fell", 1)
    hear("ended", {"file": 1, "fall": 113.0, **ended})
    until(lambda: len(e.recordings) == 1)
    opto, tms = rows_of_files([folder], "a_eye")
    assert [r.name for r in (opto, tms)] == NAMES and opto.nm == 473 and opto.forms == tms.forms == ()
    assert opto.on.tolist() == [-0.1, 1.0] and opto.off.tolist() == [0.2, 1.0]
    assert np.allclose(tms.on, [1.4, 2.0]) and np.allclose(tms.off, [1.6, 3.0])  # the last one ends with the recording
    about = json.loads((folder / "a_eye.json").read_text())
    assert about["stimulation"]["pulses"] == dict(zip(NAMES, (2, 2))) and about["problems"] == []
    hear("fell", 2)
    hear("ended", {"file": 2, "fall": 114.0, **ended})
    until(lambda: len(e.recordings) == 2)
    assert [(r.name, np.round(r.on, 3).tolist(), np.round(r.off, 3).tolist()) for r in rows_of_files([folder], "b_eye")] == \
        [(NAMES[0], [-0.05], [0.05]), (NAMES[1], [-1.55], [0.05])]


def test_the_pulses_of_a_simulated_setup(make, tmp_path):
    e = make(first_s=0.8, high_s=2.5, period_s=60.0)
    assert e.stimulation_state()[1].startswith(("Stimulation: not watched", "Opto"))
    until(lambda: e.stimulation_state() == ("active", "Opto 473 nm: on"))
    until(lambda: e.recordings)
    assert not e.recordings[0]["problems"] and any("Opto 473 nm" in text and "Simulated pulses" in text for _, _, text in e.log)
    row = rows_of_files([tmp_path / "data"], "S1-T1_eye")[0]
    assert row.name == "Opto 473 nm" and 4 <= len(row.on) <= 6 and np.median(np.diff(row.on)) == pytest.approx(0.4, abs=0.1)
    shown = e.stimulation(20)
    assert [r.name for r in shown] == NAMES and len(shown[0].on) >= len(row.on) and shown[0].on.max() < 0
    e.stop()
    until(lambda: not e.listening)
    assert e.stimulation_state() == ("idle", "Stimulation: not watched")


def test_inputs_that_cannot_be_read_do_not_touch_the_recording(make, tmp_path):
    e = make(first_s=0.8, high_s=1.0, period_s=60.0)
    until(lambda: e.state == "recording")
    e._from_camera("pulses_lost", "cable out")
    assert e.stimulation_state() == ("error", "Stimulation is not seen: cable out")
    until(lambda: e.recordings)
    r = e.recordings[0]
    assert r["problems"] == ["pulses of the stimulation are missing: cable out"] and r["images"] >= 28 and r["base"] == "S1-T1"


def test_a_thread_of_its_own_reads_them(tmp_path):
    from pyris.engine.behaviour.camera import Recorder

    class Broken:
        label = "broken"
        stopped = 0

        def start(self):
            self.left = [[(False,)], [(True,)], []]

        def read(self):
            if not self.left:
                raise RuntimeError("cable out")
            return self.left.pop(0)

        def stop(self):
            Broken.stopped += 1

    class Camera:
        n, stamp, clock = 0, None, None

        def start(self):
            pass
        stop = start

        def read(self):
            self.n += 1
            time.sleep(0.005)
            return np.zeros((4, 8), np.uint8), self.n, time.perf_counter()

    signal = types.SimpleNamespace(timed=False, start=lambda: None, read=lambda: True)
    for pulse_in, first in ((Broken, ("pulses_from", "broken")), (lambda: 1 / 0, ("pulses_lost", "division by zero"))):
        messages, camera = [], Camera()
        r = Recorder(camera, signal, messages.append, pulse_in=pulse_in)
        r.listen(tmp_path, {**BEHAVIOUR["save"], "images": "all", "format": "eye"})
        until(lambda: camera.n > 20 and any(m[0] == "pulses_lost" for m in messages))
        assert r.listening
        r.stop()
        r.join()
        about = [m for m in messages if m[0].startswith("pulses")]
        assert about[0] == first and about[-1][0] == "pulses_lost" and not any(m[0] == "error" for m in messages)
        assert next(m[1] for m in messages if m[0] == "ended")["images"] >= 20
        if pulse_in is Broken:
            assert [m[1][1] for m in about[1:3]] == [[(False,)], [(True,)]] and about[3] == ("pulses_lost", "cable out") and Broken.stopped == 1
        for f in tmp_path.glob("behaviour_*"):
            f.unlink()


# ------------------------------------------------------------------ the board
class Board:
    """nidaqmx with one board. at: the present states of its lines."""

    def __init__(self, monkeypatch, detects=True):
        self.at, self.waiting, self.open, self.detects = {"Dev1/port0/line2": False, "Dev1/port0/line3": True}, [], [], detects
        board = self

        class DaqError(Exception):
            pass

        class Task:
            def __init__(self):
                self.lines, self.started, self.detecting = [], False, False
                self.di_channels = types.SimpleNamespace(add_di_chan=self.add)
                self.timing = types.SimpleNamespace(cfg_change_detection_timing=self.detect)
                self.in_stream = types.SimpleNamespace(input_buf_size=0)
                board.open.append(self)

            def add(self, lines, line_grouping):
                assert line_grouping == "per line"
                self.lines = lines.split(", ")
                if unknown := [x for x in self.lines if x not in board.at]:
                    raise DaqError(f"no {unknown[0]}")

            def detect(self, rising, falling, mode, size):
                assert rising == falling == ", ".join(self.lines) and mode == "continuous" and size > 1000
                if not board.detects:
                    raise DaqError("not possible with this board")
                self.detecting = True

            def start(self):
                assert not self.detecting or self.in_stream.input_buf_size > 1000
                self.started = True

            def stop(self):
                self.started = False

            def read(self, n=None):
                if n is None:
                    assert not self.detecting
                    got = [board.at[x] for x in self.lines]
                    return got if len(got) > 1 else got[0]
                assert n == "all" and self.detecting and self.started
                got, board.waiting = [[s[x] for s in board.waiting] for x in self.lines], []
                return got if len(got) > 1 else got[0]

            def close(self):
                board.open.remove(self)
        mods = {n: types.ModuleType(n) for n in ("nidaqmx", "nidaqmx.system", "nidaqmx.constants", "nidaqmx.errors")}
        mods["nidaqmx"].Task, mods["nidaqmx.errors"].DaqError = Task, DaqError
        mods["nidaqmx.system"].Device = lambda name: types.SimpleNamespace(product_type={"Dev1": "PCIe-6321"}[name])
        c = mods["nidaqmx.constants"]
        c.LineGrouping, c.AcquisitionType, c.READ_ALL_AVAILABLE = types.SimpleNamespace(CHAN_PER_LINE="per line"), types.SimpleNamespace(CONTINUOUS="continuous"), "all"
        for n, m in mods.items():
            monkeypatch.setitem(sys.modules, n, m)
            if "." in n:
                setattr(mods["nidaqmx"], n.split(".")[1], m)

    def set(self, **lines):
        self.at = {**self.at, **{f"Dev1/port0/{k}": v for k, v in lines.items()}}
        self.waiting.append(dict(self.at))


@pytest.mark.parametrize("n", [1, 2])
def test_the_board_misses_no_pulse(monkeypatch, n):
    from pyris.drivers.pulse_in.ni import NiPulseIn
    board, cfg = Board(monkeypatch), copy.deepcopy(BEHAVIOUR)
    cfg["stimulation"]["inputs"] = INPUTS[:n]
    d = NiPulseIn(cfg)
    assert d.open() == "NI PCIe-6321 (Dev1/port0/line2" + ", Dev1/port0/line3" * (n - 1) + ")" and not board.open
    d.start()
    assert len(board.open) == 1 and d.read() == [(False, True)[:n]] and d.read() == []
    for high in (True, False, True):  # all between two looks
        board.set(line2=high)
    assert d.read() == [(high, True)[:n] for high in (True, False, True)] and d.read() == []
    d.close()
    assert not board.open


def test_a_board_that_notes_no_changes_is_read_by_the_program(monkeypatch):
    from pyris.drivers.pulse_in.ni import NiPulseIn
    board, cfg = Board(monkeypatch, detects=False), copy.deepcopy(BEHAVIOUR)
    cfg["stimulation"]["inputs"] = INPUTS
    d = NiPulseIn(cfg)
    assert "misses pulses shorter than" in d.open()
    d.start()
    assert d.read() == [(False, True)] and d.read() == []
    board.set(line2=True)
    assert d.read() == [(True, True)] and len(board.open) == 1
    d.close()
    cfg["stimulation"]["inputs"] = [{"name": "", "line": "port0/line9"}]
    with pytest.raises(Exception, match="no Dev1/port0/line9"):
        NiPulseIn(cfg).open()
    assert not board.open


# ------------------------------------------------------------------ the window
@pytest.fixture
def window(make, tmp_path):
    from PySide6 import QtWidgets

    from pyris.gui.behaviour.window import BehaviourWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    made = []

    def window(**options):
        w = BehaviourWindow(make(listen=False, first_s=0.5, high_s=2.0, period_s=60.0, **options))
        made.append(w)
        w.show()

        def until(done, seconds=20):
            end = time.monotonic() + seconds
            while not done():
                assert time.monotonic() < end, "took too long"
                app.processEvents()
                time.sleep(0.003)
        w.until = until
        return w
    yield window
    for w in made:
        w._may_close = True
        w.close()
        w.deleteLater()
    app.processEvents()


def test_the_pulses_are_drawn_below_the_plots(window):
    from pyris.engine.optics import wavelength_color
    w = window()
    w.until(lambda: w.stim_state.text() == "Opto 473 nm: on")
    w.until(lambda: w.table.rowCount() == 1)
    strip, plot = w.stim_strip, w.plots[-1][1]
    assert strip.isVisible() and [r.name for r in strip.rows] == NAMES  # also the one without a pulse so far: the plots do not jump
    curves = strip.getPlotItem().listDataItems()
    assert len(curves) == 2 and curves[0].opts["pen"].color().name().lower() == wavelength_color(473).lower() and len(curves[0].xData) > 4
    assert strip.getPlotItem().getViewBox().viewRange()[0] == pytest.approx(plot.getViewBox().viewRange()[0]) and plot.getViewBox().viewRange()[0][0] == -20
    ends = [[view.mapToGlobal(view.mapFromScene(box.sceneBoundingRect()).boundingRect().topLeft()).x(), box.width()]
            for view, box in ((w.graphs, plot.getViewBox()), (strip, strip.getPlotItem().getViewBox()))]
    assert ends[0] == pytest.approx(ends[1], abs=1)  # one below the other
    w.stim_btn.click()
    assert not strip.isVisible() and w.cfg["display"]["stim_trace"] is False
    w.stim_btn.click()
    assert strip.isVisible() and w.problem_text() == ""
    with open(w.engine.folder() / "S1-T1_eye_stim.csv", newline="") as f:
        assert {r["module"] for r in csv.DictReader(f)} == {NAMES[0]}


def test_without_an_input_the_button_leads_to_its_setting(window, monkeypatch):
    monkeypatch.setitem(BEHAVIOUR["hardware"], "pulse_in", "none")
    w = window(inputs=copy.deepcopy(BEHAVIOUR["stimulation"]["inputs"]))
    w.until(lambda: w.engine.listening)
    w.until(lambda: not w.stim_state.isVisibleTo(w))
    assert not w.stim_strip.isVisible() and w.engine.stimulation(20) == []
    w.stim_btn.click()
    assert w.pages.currentWidget().isAncestorOf(w.settings) and w.settings.nav.currentItem().text() == "Stimulation"
    line = next(f for f in w.settings.fields["Stimulation"] if f.path == ("stimulation", "inputs", 0, "line"))
    line.widget.setText("port0/line2")
    w.settings.apply()
    assert "Restart" in w.settings.msg.text() and w.cfg["_pending"]["stimulation"]["inputs"][0] == {"name": "Stimulation", "line": "port0/line2"}
