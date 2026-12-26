"""Whatever makes the user wait shows that the program works: the loading symbol or a progress bar."""

import os
import re
import threading
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6 import QtCore, QtWidgets

from pyris.gui import theme
from pyris.gui.opening import Opening

GUI = Path(theme.__file__).parent


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def until(app, ready, seconds=30):
    end = time.monotonic() + seconds
    while not ready():
        assert time.monotonic() < end
        app.processEvents()
        time.sleep(0.005)


def test_a_state_dot_that_is_busy_turns(app):
    dot = theme.StateDot("busy", "Starting")
    dot.show()
    assert dot.busy() and not dot._dot.isVisible() and dot._spinner._timer.isActive() and dot._label.text() == "Starting"
    dot.set_status("ok", "Connected")
    assert not dot.busy() and dot._dot.isVisible() and not dot._spinner._timer.isActive()
    assert theme.StateDot("idle", "Idle")._spinner is None


def test_a_line_takes_the_state_busy(app):
    line = theme.Status("busy", "Reading")
    assert line.busy() and line.text() == "Reading"
    line.set("ok", "Read")
    assert not line.busy()


def test_the_window_before_the_setup_is_open(app):
    ready, turned = threading.Event(), []
    o = Opening("rig1-wf-2c", steps=2)
    o.status._spinner._timer.timeout.connect(lambda: turned.append(1))
    QtCore.QTimer.singleShot(300, ready.set)
    o.wait(ready.is_set)
    assert ready.is_set() and turned and o.isVisible()
    for i, words in enumerate(("Starting the devices", "Making the window"), 1):
        o.step(words)
        assert (o.bar.value(), o.status.text()) == (i, words) and o.bar.value() < o.bar.maximum()
    o.end()
    until(app, lambda: not o.isVisible())


def test_each_setup_of_one_computer_is_a_step(app, monkeypatch):
    from pyris import rigs
    from pyris.gui import units_window
    opened, steps = [], []
    monkeypatch.setattr(units_window.UnitsWindow, "_open_or_plain", lambda self, name, profile: opened.append(name))
    known = rigs.rigs()["rig1-wf-1c-4x"]
    w = units_window.UnitsWindow(known, True, "", steps.append)
    w.timer.stop()
    assert opened == list(known.units) and steps == [f"Setup {name}" for name in known.units]


def test_the_data_viewer_says_that_it_looks_on_other_computers(app, monkeypatch):
    from pyris.gui import playback_page
    go = threading.Event()
    monkeypatch.setattr(playback_page, "find_recordings", lambda *a, **k: go.wait(30) and [])
    e = playback_page._Elsewhere()
    assert not e.looking()
    e.look(["far"])
    assert e.looking()
    go.set()
    until(app, lambda: not e.looking())
    assert e.take() == []


def test_waiting_is_never_shown_as_a_still_dot():
    """Starting, connecting and the like are "busy": a dot that stands still looks like a program that hangs."""
    still = re.compile(r'"(idle|active)", (f?"(Starting|Connecting|Opening|Reading|Looking|Loading|Saving|Measuring|Calibrating)\b)')
    found = []
    for p in GUI.rglob("*.py"):
        lines = p.read_text(encoding="utf-8").splitlines()
        found += [f"{p.relative_to(GUI)}:{i + 1}: {line.strip()}" for i, line in enumerate(lines)
                  if still.search(line) and "busy=" not in "".join(lines[i:i + 2])]
    assert not found, "\n".join(found)
