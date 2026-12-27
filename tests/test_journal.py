"""The log file, and what is shown on the command line with and without --debug."""

import os
import subprocess
import sys
import threading
import time

import numpy as np
import pytest

from pyris.engine import journal, words
from pyris.engine.journal import commands


@commands(but=("asked",))
class Rig:
    cfg: dict = {}

    def set_power(self, percent):
        if percent > 100:
            raise ValueError("more than 100 %")

    def set_pmt(self, k, on):
        self.set_power(1)

    def new_thing(self, image):
        return 3

    def asked(self):
        self.set_power(2)


@pytest.fixture
def log(tmp_path, capsys):
    """start(debug) begins; read() ends it and gives (lines of the file, lines of the command line)."""
    class Log:
        def start(self, debug=False):
            self.path = journal.start(debug, tmp_path)

        def read(self):
            journal.stop()
            return self.path.read_text(encoding="utf-8").splitlines(), capsys.readouterr().out.splitlines()
    yield Log()
    journal.stop()


def has(lines, text):
    return sum(text in line for line in lines)


@pytest.mark.parametrize("debug", [False, True])
def test_commands_in_the_file_and_on_the_command_line(log, debug):
    log.start(debug)
    rig = Rig()
    rig.set_pmt(0, True)
    rig.new_thing(np.zeros((400, 750)))
    rig.asked()
    with pytest.raises(ValueError):
        rig.set_power(120)
    journal.message(rig, "Saved S1", "INFO")
    file, shown = log.read()
    assert has(file, "COMMAND  set_pmt(0, True)") == 1 and has(file, "DONE     set_pmt") == 1
    assert has(file, "new_thing(<400 x 750 float64>)") == 1 and has(file, "new_thing: 3") == 1
    assert not has(file, "asked") and has(file, "COMMAND  set_power") == 1  # not from inside another method
    assert has(file, "REFUSED  set_power: more than 100 %") == 1
    assert has(file, "INFO     Saved S1") == 1
    if debug:
        assert shown == file
    else:
        assert has(shown, "PMT 1: on") == 1 and has(shown, "Laser power: 120 %: refused. more than 100 %") == 1
        assert has(shown, "Engine: new thing") == 1 and has(shown, "Saved S1") == 1
        assert not has(shown, "COMMAND") and not has(file, "PMT 1: on")


def test_a_slider_leaves_its_first_and_its_last_value(log):
    log.start()
    for p in range(100):
        Rig().set_power(p)
    file, _ = log.read()
    seen = [line for line in file if "COMMAND" in line]
    assert "set_power(0)" in seen[0] and "set_power(99)  (98 before it left out)" in seen[-1] and len(seen) < 10


def test_a_command_line_that_stands_still_holds_up_nobody(log, monkeypatch):
    go_on = threading.Event()
    monkeypatch.setattr(journal, "_on_command_line", lambda text: go_on.wait(20))
    log.start(True)
    began = time.perf_counter()
    for i in range(12000):
        journal.write("INFO", f"line {i}")
    assert time.perf_counter() - began < 5
    go_on.set()


def test_without_a_file_the_program_goes_on(tmp_path, capsys):
    (tmp_path / "taken").write_text("")
    assert journal.start(False, tmp_path / "taken") is None
    Rig().set_power(3)
    journal.stop()
    assert "There is no log file" in capsys.readouterr().out


def test_old_files_are_deleted_and_others_stay(tmp_path):
    old, other = tmp_path / "pyris_20200101_120000_7.log", tmp_path / "notes.log"
    for p in (old, other):
        p.write_text("x")
        os.utime(p, (0, 0))
    journal.start(False, tmp_path)
    journal.stop()
    assert not old.exists() and other.exists()


def test_a_long_log_goes_on_in_another_file(tmp_path, monkeypatch):
    monkeypatch.setattr(journal, "FILE_MB", 0.0001)
    journal.start(False, tmp_path)
    for i in range(20):
        journal.write("INFO", f"line {i} " + "x" * 50)
        time.sleep(0.002)
    journal.stop()
    files = list(tmp_path.iterdir())
    assert len(files) > 1 and all(journal._NAME.fullmatch(p.name) for p in files)
    assert all(any(f"line {i} " in p.read_text(encoding="utf-8") for p in files) for i in range(20))


def test_devices(log):
    class Driver:
        limit = 5

        def set_gain(self, k, percent):
            return "set"

        def status(self):
            return {}

    log.start()
    d = journal.device("PMTs", Driver())
    d.limit = 6
    assert d.set_gain(0, 40.0) == "set" and d.status() == {} and d.limit == 6
    file, shown = log.read()
    assert has(file, "DEVICE   PMTs: set_gain(0, 40)") == 1 and not has(file, "status")
    assert not has(shown, "set_gain")


def test_words_belong_to_commands():
    from pyris.engine.auxrec.engine import AuxRecEngine
    from pyris.engine.behaviour.engine import BehaviourEngine
    from pyris.engine.engine import Engine
    from pyris.engine.ephys.drive import Drive
    from pyris.engine.ephys.engine import EphysEngine
    from pyris.engine.events.control import BehaviourEvents
    from pyris.engine.manipulator import Manipulator
    from pyris.engine.auxrec.stim import AuxStim
    from pyris.engine.fiber.engine import FiberEngine
    from pyris.engine.photometry.engine import PhotometryEngine
    from pyris.engine.playback import Player
    from pyris.engine.stim.control import ImagingStim
    from pyris.engine.twophoton import finder, head, mouse, pixelsize, powerlog, psf, stage, stagejob, stagevalues, tour
    from pyris.engine.twophoton.engine import TwoPhotonEngine
    from pyris.engine.vrcontrol.engine import VRControlEngine
    owners = {"": (Engine, FiberEngine, TwoPhotonEngine, AuxRecEngine, VRControlEngine, PhotometryEngine, EphysEngine, BehaviourEngine),
              "finder": (finder.Finder,), "pixel_size": (pixelsize.PixelSize,), "stage_values": (stagevalues.StageValues,), "psf": (psf.PsfMeasurement,),
              "tour": (tour.Tour,), "sample_power": (powerlog.PowerMeasurement,), "head": (head.HeadCalibration,),
              "map": (stage.StageMap,), "mouse": (mouse.MousePlaces,), "job": (stagejob.StageJob,), "playback": (Player,),
              "stim": (AuxStim, ImagingStim), "events": (BehaviourEvents,), "manipulator": (Manipulator,), "tetrodes": (Drive,)}
    for title in words.WORDS:
        owner, _, method = title.rpartition(".")
        assert any(hasattr(c, method) for c in owners[owner]), title
    assert words.in_words("set_shutter", ("LED", False), names=("name", "is_open")) == "Shutter LED: closed"
    assert words.in_words("set_gain", (0, 40.0), names=("k", "percent")) == "PMT 1: gain 40 %"
    assert words.in_words("set_gain", ("Vm", 5.0), names=("channel", "gain")) == "Amplifier: gain of Vm is 5"


def test_what_is_pressed_and_typed(log):
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtCore, QtTest, QtWidgets

    from labstyle import Panel
    from pyris.gui.actions import Actions
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    log.start(True)
    actions = Actions(app)
    window = QtWidgets.QWidget()
    window.setWindowTitle("pyRIS test")
    panel, form = Panel("Timing"), QtWidgets.QFormLayout()
    panel.body.addLayout(form)
    button, tick, box, line, combo = (QtWidgets.QPushButton("&Live"), QtWidgets.QCheckBox("Auto"), QtWidgets.QDoubleSpinBox(),
                                      QtWidgets.QLineEdit(), QtWidgets.QComboBox())
    combo.addItems(["one", "two"])
    button.clicked.connect(lambda: Rig().set_power(7))
    for name, w in (("", button), ("", tick), ("Exposure", box), ("Mouse", line), ("Mode", combo)):
        form.addRow(name, w)
    QtWidgets.QVBoxLayout(window).addWidget(panel)
    actions.watch(window)
    actions.watch(window)  # connected only once
    window.show()
    try:
        QtTest.QTest.mouseClick(button, QtCore.Qt.MouseButton.LeftButton)
        tick.click()
        box.setValue(5)  # by the program: not written
        QtTest.QTest.keyClicks(line, "M7")
        combo.activated.emit(0)
    finally:
        app.focusChanged.disconnect(actions._focus)
        window.close()
        window.deleteLater()
        actions.deleteLater()
    file, _ = log.read()
    at = "ACTION   pyRIS test > Timing > "
    pressed, done = (next(i for i, x in enumerate(file) if t in x) for t in (at + "Live: pressed", "COMMAND  set_power(7)"))
    assert pressed < done and has(file, "Live: pressed") == 1
    assert has(file, at + "Auto: pressed -> on") == 1 and has(file, at + "Mouse: = 'M7'") == 1 and has(file, at + "Mode: = one") == 1
    assert not has(file, "Exposure")


# ------------------------------------------------------------------ a program that did not close
def test_a_crash_is_told_at_the_next_start(tmp_path, monkeypatch):
    monkeypatch.setattr(journal, "crashes", [])  # else a later test that starts the program is asked about this crash, and waits for ever
    crash = ("import faulthandler, pathlib, sys\nfrom pyris.engine import journal\n"
             "journal.start(folder=pathlib.Path(sys.argv[1]))\nfaulthandler._sigsegv()")
    subprocess.run([sys.executable, "-c", crash, str(tmp_path)], capture_output=True, timeout=60)
    assert len(list(tmp_path.glob("*.running"))) == 1
    (tmp_path / journal.AFTER).write_text("Switched off after the end of the program: PMTs\n", encoding="utf-8")
    text = journal._ended_without_a_word(tmp_path)
    assert len(text) == 2 and "ended without closing" in text[0] and "PMTs" in text[1]
    trace, = tmp_path.glob("*.crash")
    assert trace.name in text[0] and "most recent call first" in trace.read_text(encoding="utf-8")
    assert not journal._ended_without_a_word(tmp_path)  # once
    assert journal._NAME.fullmatch(trace.name)  # deleted with the old logs


def test_a_program_that_closes_leaves_no_trace(tmp_path):
    good = ("import pathlib, sys\nfrom pyris.engine import journal\nfolder = pathlib.Path(sys.argv[1])\njournal.start(folder=folder)\n"
            "assert len(list(folder.glob('*.running'))) == 1\nassert not journal._ended_without_a_word(folder)  # it still runs\njournal.stop()")
    subprocess.run([sys.executable, "-c", good, str(tmp_path)], check=True, capture_output=True, timeout=60)
    assert [p.suffix for p in tmp_path.iterdir()] == [".log"]
