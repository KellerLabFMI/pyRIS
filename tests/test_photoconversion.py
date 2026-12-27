"""Violet light at fixed times and at events (engine/stim/photoconversion.py, engine/auxrec/stim.py), on simulated devices."""

import csv

import numpy as np
import pytest
from test_stim import Still, aux, equip, until  # noqa: F401  aux is a fixture

from pyris.engine.auxrec.pulse_out import PulseOut
from pyris.engine.config import REPO_ROOT, load_config
from pyris.engine.stim.control import Play
from pyris.engine.stim.events import Events
from pyris.engine.stim.modules import MODULES
from pyris.engine.stim.photoconversion import MISMATCH, RUNNING, VISUAL
from pyris.engine.stim.rows import source_nm

M = MODULES["photoconversion"]
RATE = 1000.0
MIRRORS = {"trigger": "Dev2/port0/line7", "galvo_x": "Dev2/ao0", "galvo_y": "Dev2/ao1"}


def config(tmp_path=None, rig="rig4-2p-aux"):
    cfg = load_config(str(REPO_ROOT / "rigs" / rig / "rig.yaml"))
    if tmp_path is not None:
        cfg.update(_simulate=True, _path=str(tmp_path / "rig.yaml"))
    return cfg


def test_fixed_times_and_two_places():
    s = {**M.defaults(), "number": 3, "x1_v": -1.0, "x2_v": 2.0, "sides_hz": 50.0, "pulse_ms": 25.0, "start_delay_s": 1.0}
    assert not M.problems(s, MIRRORS, 1e4)
    e = M.edges(s, 1e4)
    assert e["trigger"][0].tolist() == [10000, 60000, 110000] and e["trigger"][1].tolist() == [10250, 60250, 110250]
    on, off = e["galvo_x"]
    assert on[:4].tolist() == [9980, 10100, 10200, 59980] and off[:4].tolist() == [10100, 10200, 10250, 60100]
    x = PulseOut.volts(Play("photoconversion", "galvo_x", "Dev2/ao0", on, off, M.forms(s, 1e4)["galvo_x"]), 120000)
    assert [x[k] for k in (9979, 9980, 10099, 10100, 10199, 10200, 10249, 10250, 59980, 60100)] == [0, -1, -1, 2, 2, -1, -1, 0, -1, 2]


@pytest.mark.parametrize("change, lines, word", [
    ({"gap_s": 1.0}, {}, "light is off"), ({"when": RUNNING}, {}, "cm for one volt"), ({}, {"galvo_x": "Dev2/ao0"}, "Both mirrors"),
    ({}, {"galvo_x": "Dev2/ao0", "galvo_y": "Dev2/port0/line1"}, "analog outputs"), ({"x1_v": 6.0}, MIRRORS, "5 V at most"),
    ({"start_delay_s": 0.0}, MIRRORS, "start later"), ({"when": "noon"}, {}, "no noon")])
def test_what_is_refused(change, lines, word):
    assert word in " ".join(M.problems({**M.defaults(), **change}, lines, 1e4))


def test_only_where_a_setup_names_it(tmp_path):
    for rig, there in (("rig4-2p-aux", True), ("rig4-2p", True), ("rig2-wf-1c", True), ("rig1-wf-optostim", True), ("rig1-wf-2c", False), ("rig2-2p", False)):
        assert ("photoconversion" in config(rig=rig)["stim_lines"]) is there, rig
    assert source_nm({}, "photoconversion") == 405


# ------------------------------------------------------------------ events
def inputs(cfg, speed, event=None, channel=""):
    """All inputs; speed in V/s of a position that wraps around."""
    names = [c["name"] for c in cfg["channels"]]
    v = np.zeros((len(speed), len(names)))
    v[:, names.index("Running")] = (np.cumsum(speed) / RATE + 3 + 10) % 20 - 10
    if channel:
        v[:, names.index(channel)] = event
    return v


def found(cfg, when, v, block=50, **change):
    e = Events({**M.defaults(), "when": when, "cm_per_v": 10.0, **change}, cfg, RATE)
    return [i + k for i in range(0, len(v), block) for k in e.feed(v[i:i + block]).tolist()]


def spans(n, *parts):
    out = np.zeros(n)
    for a, b, value in parts:
        out[a:b] = value
    return out


@pytest.mark.parametrize("block", [1, 7, 50, 3000])
def test_running_onset(block):
    cfg = config()
    # onset at 4 s; at 9 s again after only 0.5 s of rest: none; at 14 s too slow; 20 s backwards counts as well
    v = inputs(cfg, spans(24000, (4000, 8500, 1.0), (9000, 11000, 1.0), (14000, 15000, 0.1), (20000, 21000, -1.0)))
    at = found(cfg, RUNNING, v, block)
    assert len(at) == 2 and 4000 < at[0] < 4030 and 20000 < at[1] < 20030


def test_a_mouse_that_runs_when_listening_starts_is_no_onset():
    cfg = config()
    assert not found(cfg, RUNNING, inputs(cfg, spans(5000, (0, 5000, 1.0))))


def test_a_running_signal_that_is_a_speed():
    cfg = config()
    cfg["events"]["running"]["gives"] = "speed"
    v = np.zeros((6000, len(cfg["channels"])))
    v[3000:, [c["name"] for c in cfg["channels"]].index("Running")] = 0.5  # 5 cm/s
    at = found(cfg, RUNNING, v)
    assert len(at) == 1 and 3000 < at[0] < 3040


def test_mismatch_only_while_the_mouse_runs():
    cfg = config()
    halts = spans(12000, (2000, 3000, 1.0), (6000, 7000, 1.0), (8000, 8002, 1.0), (9000, 10000, 2.0))  # at rest, running, a glitch, another perturbation
    at = found(cfg, MISMATCH, inputs(cfg, spans(12000, (4000, 12000, 1.0)), halts, "Perturbation"))
    assert at == [6004]


def test_visual_onset_only_at_rest():
    cfg = config()
    cfg["events"]["visual"]["channel"] = "GratingID"
    gratings = spans(12000, (0, 1000, 1.0), (2000, 3000, 0.5), (6000, 7000, 1.0))  # there from the start, at rest, running
    assert found(cfg, VISUAL, inputs(cfg, spans(12000, (4000, 12000, 1.0)), gratings, "GratingID")) == [2004]


# ------------------------------------------------------------------ light at events
@pytest.fixture
def still(tmp_path):
    e = equip(Still(config(tmp_path)))
    yield e
    e.stim.close()


def ready(e, **change):
    s = e.stim
    s.use("photoconversion", True)
    s.change("photoconversion", **{"when": RUNNING, "cm_per_v": 10.0, "start_delay_s": 0.0, **change})
    s.feed(np.zeros(50, bool), RATE, np.zeros((50, len(e.cfg["channels"]))))
    s.arm("photoconversion")
    return s


def play(e, high, v):
    for i in range(0, len(v), 50):
        e.stim.feed(high[i:i + 50] > 0, RATE, v[i:i + 50])


def read(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


BOUTS = spans(40000, *((t, t + 2000, 1.0) for t in range(3000, 40000, 5000)))  # onsets at 3, 8, 13 ... s


def test_light_at_every_onset_of_a_recording(still, tmp_path):
    s = ready(still, number=3)
    s.set_lines("photoconversion", "aux", **MIRRORS)
    s.arm("photoconversion")
    play(still, spans(40000, (5000, 36000, 1.0)), inputs(still.cfg, BOUTS))
    assert s.board.fired == [] and s.armed == {"photoconversion"}  # loaded again for the next recording
    run = s.runs[0]
    assert len(run.fired["photoconversion"]) == 3 and "as often as it may in this recording, 3 times" in str(still.said)
    s.file_saved(5050, tmp_path / "S1-T1", RATE)  # 50 samples were fed before
    light = [r for r in read(tmp_path / "S1-T1_estim.csv") if r["signal"] == "trigger"]
    for r, onset in zip(light, (3, 8, 13), strict=True):  # the recording began at 5 s: the onset at 8 s is at 3 s
        assert onset < float(r["event_s"]) < onset + 0.03 and 0 < float(r["on_s"]) - float(r["event_s"]) < 0.06
        assert float(r["off_s"]) - float(r["on_s"]) == pytest.approx(1.0)
    assert sum(r["signal"] == "galvo_x" for r in read(tmp_path / "S1-T1_estim.csv")) == 3 * 120


def test_time_between_and_first_stimulus(still):
    s = ready(still, gap_s=8.0, start_delay_s=5.0)
    play(still, spans(40000, (1000, 40000, 1.0)), inputs(still.cfg, BOUTS))
    fired = s.run.fired["photoconversion"]
    assert [round(event) for _, event in fired] == [7, 17, 27, 37]
    assert s.state("photoconversion") == ("active", "Waits for its trigger: came 4 of 50 times, 3 left out")
    s.abort()
    play(still, np.ones(10000), inputs(still.cfg, BOUTS[:10000]))
    assert len(fired) == 4 and not s.armed


def test_events_and_other_pulses_not_together(still):
    s = ready(still)
    s.use("opto", True)
    s.arm("opto")  # its line is an analog output, the laser of the photoconversion has a digital one
    assert s.board.on_call.keys() == {"photoconversion"} and [p.module for p in s.board.plays] == ["opto"]
    s.disarm("opto")
    s.set_lines("photoconversion", "aux", **MIRRORS)
    s.arm("photoconversion")
    with pytest.raises(ValueError, match="Photoconversion waits for a trigger and Opto for the start of the recording. The analog outputs"):
        s.arm("opto")
    assert s.armed == {"photoconversion"} and s.looks  # still waits
    s.change("photoconversion", when="times", start_delay_s=1.0)
    s.arm("photoconversion")
    s.arm("opto")


def test_an_input_that_is_not_known_is_refused(still):
    s = still.stim
    s.use("photoconversion", True)
    s.change("photoconversion", when=VISUAL, cm_per_v=10.0)
    assert "visual stimulus is not known" in " ".join(s.problems("photoconversion"))


def test_a_whole_recording(aux, tmp_path):  # noqa: F811
    e = aux(first_s=3.0, high_s=6.0)
    e.stim.use("photoconversion", True)
    e.stim.change("photoconversion", when=RUNNING, cm_per_v=10.0, start_delay_s=0.0, pulse_ms=200)
    e.stim.arm("photoconversion")
    until(lambda: list((tmp_path / "data").rglob("*_estim.csv")))
    got = [r for r in read(next((tmp_path / "data").rglob("*_estim.csv"))) if r["module"] == "photoconversion"]
    assert len(got) == 1 and 2.0 < float(got[0]["event_s"]) < 2.05  # the simulated mouse starts to run 5 s after the start of listening
    assert "when running" in next((tmp_path / "data").rglob("*.ach")).read_text(encoding="utf-8")


def test_the_page_shows_the_settings_that_count(still, qtbot=None):
    from PySide6 import QtWidgets

    from pyris.gui.stim_page import StimPage
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    still.job = None
    page = StimPage(still)
    page.show()
    page.select("photoconversion")
    view = page.views["photoconversion"]

    def shown():
        app.processEvents()
        return {k for k, w in view.form.items() if not w.isHidden()}
    assert shown() == {"when", "pulse_ms", "number", "start_delay_s", "gap_s"}
    view.boxes["when"].setCurrentIndex(view.boxes["when"].findData(RUNNING))
    view.boxes["when"].activated.emit(1)
    assert still.stim.settings("photoconversion")["when"] == RUNNING
    assert shown() >= {"cm_per_v", "rise_cm_s", "rest_cm_s"} and "above_cm_s" not in shown() and "x1_v" not in shown()
    still.stim.set_lines("photoconversion", "aux", **MIRRORS)
    page.refresh()
    assert {"x1_v", "y2_v", "sides_hz"} <= shown()
    page.close()
    page.deleteLater()


def test_the_board_plays_a_stimulus_with_every_call(monkeypatch):
    """nidaqmx with invented tasks: the digital lines wait for the analog ones, and nothing waits for the start trigger of the recording."""
    import types
    import unittest.mock as mock

    from pyris.drivers.pulse_out.ni import NiPulseOut
    pytest.importorskip("nidaqmx")
    b = NiPulseOut(config())
    did = []

    def task(name):
        t = mock.MagicMock()
        t.timing.samp_clk_rate = b.rate
        t.start.side_effect, t.stop.side_effect = (lambda: did.append(f"{name} on")), (lambda: did.append(f"{name} off"))
        return t
    b._ni = types.SimpleNamespace()
    digital, analog = task("digital"), task("analog")
    monkeypatch.setattr(b, "_digital", lambda lines: digital)
    monkeypatch.setattr(b, "_analog", lambda lines: analog)
    s = {**M.defaults(), "when": RUNNING, "cm_per_v": 1.0}
    edges, forms = M.one(s, b.rate)
    plays = [Play("photoconversion", k, MIRRORS[k], on, off, forms.get(k, ())) for k, (on, off) in edges.items()]
    b.load([], {"photoconversion": plays, "tms": [Play("tms", "trigger", "Dev2/port0/line1", np.array([0]), np.array([5]))]})
    assert not did
    assert digital.triggers.start_trigger.cfg_dig_edge_start_trig.call_args[0][0] == "/Dev2/ao/StartTrigger"
    analog.triggers.start_trigger.cfg_dig_edge_start_trig.assert_not_called()
    assert digital.write.call_args[0][0].any(axis=1).tolist() == [True, False]
    assert b.fire("photoconversion") and b.fire("photoconversion")
    assert did == ["digital on", "analog on", "digital off", "analog off", "digital on", "analog on"]
    did.clear()
    assert b.fire("tms")  # only the digital lines, on their own, with its pulses written first
    assert did == ["digital off", "digital on"] and digital.write.call_args[0][0].sum(axis=1).tolist() == [0, 5]
    digital.triggers.start_trigger.disable_start_trig.assert_called_once()
    digital.is_task_done.return_value = False
    assert not b.fire("photoconversion") and len(did) == 2  # it still plays


def test_the_calibration_of_the_ball_comes_from_the_vr_controller(still, tmp_path):
    from pyris.engine.vrcontrol import status
    s, name = still.stim, "VR_controller.pyris_running_cm_per_V"
    still.vr_file = tmp_path / "vr.json"
    s.change("photoconversion", when=RUNNING, cm_per_v=0.0)
    s.look_around(at_once=True)
    assert "calibrate the ball" in " ".join(s.problems("photoconversion"))
    status.write(still.vr_file, True, {name: "7.68"})
    ready(still, cm_per_v=0.0)  # arms
    assert s.settings("photoconversion")["cm_per_v"] == 7.68 and s._loaded[2]
    status.write(still.vr_file, True, {name: "3.84"})  # another gain: not for what is armed
    s.look_around(at_once=True)
    assert s.settings("photoconversion")["cm_per_v"] == 7.68
    s.disarm("photoconversion")
    s.look_around(at_once=True)
    assert s.settings("photoconversion")["cm_per_v"] == 3.84
    s.change("photoconversion", cm_per_v=10.0)  # what is entered here counts
    assert s.settings("photoconversion")["cm_per_v"] == 10.0


def test_other_channels_while_it_waits_for_events(still):
    s = ready(still)
    still.cfg["channels"] = list(reversed(still.cfg["channels"]))
    s.listen()
    assert "photoconversion" in s.armed and s._watches == {"photoconversion": None}  # it looks for its channel again
    still.cfg["channels"] = [c for c in still.cfg["channels"] if c["name"] != still.cfg["events"]["running"]["channel"]]
    s.listen()
    assert not s.armed
