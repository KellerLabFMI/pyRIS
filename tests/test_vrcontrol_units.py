"""Several VR controllers on one computer: each in a process of its own, and none can disturb another one."""

import copy
import json
import os
import shutil
import subprocess
import sys
import time
import types

import numpy as np
import pytest

from pyris import rigs
from pyris.engine.config import load_config, shipped
from pyris.engine.savefile import read_bytes
from pyris.engine.vrcontrol import process, status
from pyris.engine.vrcontrol.calibration import FORWARD, measure
from pyris.engine.vrcontrol.process import CRASHED, VRControlProcess
from pyris.engine.vrcontrol.settings import VRCONTROL
from test_vrcontrol import recording, until

RIG = "rig1-wf-1c-4x vrcontrol"


@pytest.fixture
def make(tmp_path):
    made = []

    def engine(name="A", **changes):
        cfg = copy.deepcopy(VRCONTROL)
        cfg["vr_controller_file"] = str(tmp_path / name / "vr.json")
        cfg["ball"]["calibration_file"] = str(tmp_path / name / "ball.yaml")
        for section, values in changes.items():
            cfg[section].update(values)
        made.append(VRControlProcess(cfg))
        return made[-1]
    yield engine
    for e in made:
        e.shutdown()
        assert not e.process.is_alive()


def told(folder) -> dict:
    """What the recorder of this setup gets."""
    return status.read(status.file_for(folder / "vr.json", True))


def test_feedback_settings_and_calibration_through_the_process(make, tmp_path):
    e = make()
    e.wait_ready()
    assert e.state == "idle" and e.ball.simulated and "Simulated ball is connected." in [x[2] for x in e.log]
    e.start()
    assert e.mode == "feedback" and e.state == "live"  # at once, not with the next message
    until(lambda: np.abs(e.latest(5)[1][:, 0]).max(initial=0) > 0.1)
    t = e.latest(5)[0]
    assert len(t) > 5 and (np.diff(t) > 0).all() and -0.5 < t[-1] <= 0
    e.cfg["perturbation"].update(on=True, mean_interval_s=0.1, range_s=0.0, numbers=[2])  # as the window does it
    until(lambda: e.perturbations > 1)
    assert "2" in told(tmp_path / "A")["VR_controller.PSvalues"]
    e.start_calibration()
    until(lambda: abs(e.turned.forward) > 300, 20)
    e.stop()
    assert e.mode == ""
    made = e.calibrate([measure(FORWARD, e.turned, 1, 60.0, e.ball.LARGEST)], [], 19.0)
    assert e.calibration == made and (tmp_path / "A" / "ball_simulated.yaml").is_file()


def test_errors_are_those_of_the_engine(make, tmp_path):
    e = make()
    e.wait_ready()
    with pytest.raises(ValueError, match="Choose the recording"):
        e.start_playback()
    e.cfg["feedback"]["speed_gain"] = 99
    with pytest.raises(ValueError, match="speed gain"):
        e.start()
    assert e.state == "idle"


def test_playback_through_the_process(make, tmp_path):
    path, _ = recording(tmp_path, rate=4000.0)
    e = make(simulation={"trigger_after_s": 0.3})
    e.wait_ready()
    e.start_playback(path)
    assert e.mode == "armed"
    until(lambda: e.mode == "feedback")
    assert e.progress[0] == pytest.approx(e.progress[1])


def test_a_crash_or_a_stop_of_one_leaves_the_other_alone(make, tmp_path):
    a, b = make("A"), make("B")
    for e in (a, b):
        e.wait_ready()
        e.start()
    a.process.kill()
    until(lambda: a.ended)
    assert a.state == "idle" and a.device_error == CRASHED and ("ERROR", CRASHED) == a.log[-1][1:]
    a.stop()
    with pytest.raises(RuntimeError, match="stands still"):
        a.start()
    n = b._at
    until(lambda: b._at > n + 20)
    assert b.mode == "feedback" and told(tmp_path / "B")["VR_controller.pyris_mode"] == "feedback"
    a.connect()  # starts it again
    a.wait_ready()
    a.start()
    assert a.mode == b.mode == "feedback"
    b.stop()
    assert a.mode == "feedback" and b.mode == ""


def test_the_outputs_go_on_while_the_program_with_the_window_is_busy(make):
    """Each setup is opened with this engine, also one that is alone on its computer."""
    assert rigs.load_class("vrcontrol") is VRControlProcess
    e = make()
    e.wait_ready()
    e.start()
    until(lambda: len(e.latest(5)[0]) > 5)
    began = time.perf_counter()
    while (busy := time.perf_counter() - began) < 0.6:
        sum(range(30_000_000))  # nothing else runs in this process meanwhile
    ended = time.perf_counter()
    until(lambda: e.latest(5)[0][-1] > -0.1)
    t = e.latest(ended - began + 1)[0]
    assert busy >= 0.6 and np.diff(t).max() < 0.3


def test_without_the_window_the_process_ends_with_outputs_at_0(tmp_path):
    file = tmp_path / "vr.json"
    program = tmp_path / "program.py"  # it starts feedback and is gone without a word
    program.write_text(f"""
import copy, os, time
from pyris.engine.vrcontrol.process import VRControlProcess
from pyris.engine.vrcontrol.settings import VRCONTROL
if __name__ == "__main__":
    cfg = copy.deepcopy(VRCONTROL)
    cfg["vr_controller_file"], cfg["ball"]["calibration_file"] = {str(file)!r}, {str(tmp_path / "ball.yaml")!r}
    e = VRControlProcess(cfg)
    e.wait_ready()
    e.start()
    time.sleep(1.5)
    os._exit(0)
""", encoding="utf-8")
    subprocess.run([sys.executable, str(program)], check=True, timeout=60)
    file = status.file_for(file, True)
    until(lambda: not json.loads(read_bytes(file))["running"])  # written after the outputs were set to 0 V; it may just be written anew


def test_closing_tells_each_step(make):
    e = make()
    e.wait_ready()
    e.start()
    items = e.shutdown().items
    assert [i.name for i in items] == ["Outputs", "Settings for the recorder", "Sensor", "Board", "Process"]
    assert {i.state for i in items} == {"done"} and "0 V" in items[0].text
    until(lambda: e.ended)
    assert not e.device_error  # it was told to end


# ---------------------------------------------------------------------------- the setup
def test_the_four_share_nothing():
    cfgs = {n: load_config(p) for n, p in rigs.rigs()[RIG].units.items()}
    assert list(cfgs) == ["A", "B", "C", "D"] and rigs.unit_problems(cfgs) == []
    assert not rigs.rigs()[RIG].ready
    boards = [{str(x).strip("/").split("/")[0] for x in (*c["outputs"].values(), c["ball"]["input"]) if x} for c in cfgs.values()]
    assert boards == [{"Dev1", "Dev2"}, {"Dev3", "Dev4"}, {"Dev5", "Dev6"}, {"Dev7", "Dev8"}]
    # the encoder's board is the one of the same widefield setup
    wide = {n: load_config(p) for n, p in rigs.rigs()["rig1-wf-1c-4x"].units.items()}
    assert all(cfgs[n]["ball"]["input"].startswith(wide[n]["board"]["device"] + "/") for n in cfgs)
    cfgs["C"]["outputs"]["running"] = "dev2/ao3"  # another line, but the same board
    cfgs["D"]["vr_controller_file"] = cfgs["B"]["vr_controller_file"]
    got = rigs.unit_problems(cfgs)
    assert len(got) == 2 and "A and C have the same board" in got[0] and got[1].startswith("B and D have the same file")
    cfgs["C"]["_simulate"] = True
    assert len(rigs.unit_problems(cfgs)) == 1


def test_an_output_on_another_board_than_the_trigger_is_refused(monkeypatch):
    from pyris.drivers.analog_out.ni import NiOutputs
    nidaqmx = types.ModuleType("nidaqmx")
    nidaqmx.constants = types.ModuleType("nidaqmx.constants")
    nidaqmx.constants.AcquisitionType = nidaqmx.constants.Edge = None
    monkeypatch.setitem(sys.modules, "nidaqmx", nidaqmx)
    monkeypatch.setitem(sys.modules, "nidaqmx.constants", nidaqmx.constants)
    cfg = load_config(rigs.rigs()[RIG].units["B"])
    cfg["outputs"]["running_playback"] = "Dev4/ao1"
    with pytest.raises(RuntimeError, match="Dev4/ao1 is not on the board of the playback's trigger"):
        NiOutputs(cfg).arm(np.zeros((3, 10)), 1000.0)


# ---------------------------------------------------------------------------- the window
@pytest.fixture
def four(tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtCore, QtWidgets

    from labstyle import apply_plot_style, apply_style
    from pyris.gui.units_window import window_class
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    apply_plot_style()
    folder = tmp_path / RIG
    shutil.copytree(shipped(rigs.rigs()[RIG].path).parent, folder, ignore=shutil.ignore_patterns("session.yaml", "settings.yaml", "profiles"))
    for n in "ABCD":
        file = folder / n / "rig.yaml"
        file.write_text(file.read_text(encoding="utf-8").replace("data/", f"{tmp_path.as_posix()}/data/"), encoding="utf-8")
    w = window_class("vrcontrol")(rigs.read(folder / "rig.yaml"), simulate=True)
    w.show()

    def wait(done, timeout_s=30):
        end = time.time() + timeout_s
        while not done():
            assert time.time() < end
            app.processEvents()
            time.sleep(0.003)
    w.until = wait
    wait(lambda: all(x.rec_btn.isEnabled() for x in w.wins.values()))
    yield w
    w._closing = False
    for x in w.wins.values():
        x.engine.stop()
    wait(lambda: not any(modes(w)))
    w.close()
    assert not any(x.engine.process.is_alive() for x in w.wins.values())
    w.deleteLater()
    app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def modes(w):
    return [x.engine.mode for x in w.wins.values()]


def test_together_or_one_by_one(four):
    w = four
    w.tiles["C"].box.setChecked(False)
    w.until(w.buttons["rec_btn"].isEnabled)
    w.buttons["rec_btn"].click()
    assert modes(w) == ["feedback", "feedback", "", "feedback"]
    w.until(lambda: "Feedback" in w.tabs.tabText(1) and w.tabs.tabText(3) == "Setup C")
    w.wins["C"].rec_btn.click()  # by itself, on its page
    w.wins["A"].speed.setValue(2.5)  # each has its own settings
    w.until(lambda: w.wins["A"].engine._sent["feedback"]["speed_gain"] == 2.5)
    assert w.wins["B"].cfg["feedback"]["speed_gain"] == 1.0
    w.wins["B"].engine.process.kill()
    w.until(lambda: w.tiles["B"].problem.isVisible())
    assert modes(w) == ["feedback", "", "feedback", "feedback"] and w.ask_before_closing()
    w.until(w.wins["B"].devices.connect_btn.isEnabled)
    w.wins["B"].devices.connect_btn.click()
    w.until(lambda: w.wins["B"].rec_btn.isEnabled())
    w.until(w.buttons["stop_btn"].isEnabled)
    w.buttons["stop_btn"].click()
    assert modes(w) == ["", "", "feedback", ""]  # C is not ticked


def test_the_timer_of_windows_is_short_while_the_process_runs(monkeypatch):
    seen = []

    class Server:
        def __init__(self, *_):
            seen.append("made")

        def serve(self):
            seen.append("serves")
            raise RuntimeError("it ends with an error")

    monkeypatch.setattr(process, "_Server", Server)
    monkeypatch.setattr(process, "_high_priority", lambda: None)
    monkeypatch.setattr(process, "_short_sleeps", seen.append)
    with pytest.raises(RuntimeError):
        process._run({}, None)
    assert seen == [True, "made", "serves", False]
