"""Quests never costs a recording anything: Record is announced before it is prepared, the game pauses, and its process is gone at once."""

import os
import sys
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtWidgets

from labstyle import apply_style
from pyris import rigs
from pyris.engine import helpers
from pyris.engine.config import load_config

sys.path.append(str(Path(__file__).parents[1] / "tools" / "quests"))
import beside_recordings


def test_somebody_plays_while_a_recording_begins(tmp_path):
    """In a real window with simulated devices, in a program of its own. New images were being made when Record was pressed."""
    beside_recordings.prepare(tmp_path / "quests", tmp_path / "movies", frames=2500)
    r = beside_recordings.once("rig8-fiber", "with", 2.0, tmp_path / "quests", False)
    assert r["saved"] == r["planned"] == 100 and not r["missing"] and not r["problems"], r
    assert r["ended_s"] < r["begins_s"] + 1, (r["ended_s"], r["begins_s"])  # here it is before the first signal; a busy computer may take longer


@pytest.fixture(params=("rig1-wf-2c", "rig4-2p"))
def window(request, tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    known = rigs.rigs()[request.param]
    cfg = load_config(known.path)
    cfg.update(_simulate=True, save_folder=str(tmp_path / "rec"), records_folder=str(tmp_path / "records"), min_free_disk_gb=0,
               test_stack_id_folder=str(tmp_path / "ids"), lost_frames_folder=str(tmp_path / "lost"))
    w = rigs.load_class(known.engine, window=True)(rigs.load_class(known.engine)(cfg))
    w.timer.stop()  # the tests call it
    end = time.monotonic() + 60
    while w.engine.state != "idle":
        assert time.monotonic() < end, w.engine.state
        w._timed_tick()
        app.processEvents()
        time.sleep(0.01)
    w._timed_tick()
    yield w
    w._may_close = True
    w.close()
    w.deleteLater()
    app.processEvents()


def test_record_says_so_before_anything_is_prepared(window, monkeypatch):
    said = []

    def start(*_, **__):
        said.append(helpers.recording())
        raise RuntimeError("nothing is recorded here")
    monkeypatch.setattr(window.engine, "start_recording", start)
    assert not helpers.recording()
    window._record(asked=True)
    assert said == [True]
    window._timed_tick()
    assert not helpers.recording()  # it did not begin
    if hasattr(window.engine, "tour"):  # between two locations the next recording is about to begin
        monkeypatch.setattr(window.engine.tour, "busy", "Moving to b")
        assert window._needs_the_cores()
        monkeypatch.setattr(window.engine.tour, "busy", "")
        assert not window._needs_the_cores()
