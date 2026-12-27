"""The lines about the speed of the program in the log file (engine/pace.py)."""

import re
import time
from types import SimpleNamespace

import pytest

from pyris.engine import journal, pace


@pytest.fixture
def lines(tmp_path):
    """start() begins the log, a second call ends it and gives its TIME lines."""
    state = {}

    def go():
        if "path" not in state:
            state["path"] = journal.start(False, tmp_path)
            return None
        journal.stop()
        lines.whole = state["path"].read_text(encoding="utf-8")
        return [line.split("TIME", 1)[1].strip() for line in state["path"].read_text(encoding="utf-8").splitlines() if "  TIME " in line]
    lines = go
    yield go
    journal.stop()


def test_steps_of_the_start_also_those_before_there_is_a_log_file(lines):
    steps = pace.Steps()
    time.sleep(0.02)
    steps("Qt loaded")
    lines()
    time.sleep(0.05)
    steps("choice of the user", own=False)
    steps("window drawn")
    steps.end()
    got = lines()
    assert [x.split(",")[0] for x in got[:3]] == ["Start: Qt loaded", "Start: choice of the user", "Start: window drawn"]
    own, user = map(int, re.fullmatch(r"Start: (\d+) ms in all, and (\d+) ms for: choice of the user", got[3]).groups())
    assert 20 <= own < user + 20 and user >= 50


def test_a_window_says_how_well_it_keeps_up(lines, monkeypatch):
    now = [0.0]  # a clock of its own: a busy computer stands still at other moments, too
    wait = lambda s: now.__setitem__(0, now[0] + s)  # noqa: E731
    monkeypatch.setattr(pace, "time", SimpleNamespace(perf_counter=lambda: now[0]))
    monkeypatch.setattr(pace, "STILL_S", 0.1)
    doing = ["live"]
    p = pace.Pace("Window rig1", lambda: (doing[0], 3 if doing[0] == "recording" else 0, "rate 40.0 Hz"))
    p.tick(lambda: wait(0.2))  # there is no log yet
    lines()
    for _ in range(5):
        p.tick(lambda: wait(0.002))
    wait(0.15)
    p.tick(lambda: None)
    doing[0] = "recording"
    for _ in range(3):
        p.tick(lambda: None)
    doing[0] = "idle"
    p.tick(lambda: None)
    got = lines()
    assert len(got) == 3 and got[0].startswith("Window rig1: stood still for 1")
    assert got[1].startswith("Window rig1: live for 0 s, 6 updates of ") and "0 frames waited" in got[1]
    assert got[2].startswith("Window rig1: recording for 0 s, 3 updates of ") and "at most 3 frames waited to be written, rate 40.0 Hz" in got[2]


def test_an_error_in_the_update_is_not_hidden(lines):
    lines()
    with pytest.raises(ZeroDivisionError):
        pace.Pace("Window", lambda: ("idle", 0, "")).tick(lambda: 1 / 0)


def test_memory_of_the_program():
    assert 5 < pace.memory_mb() < 5000


@pytest.mark.parametrize("rig", ["rig1-wf-2c", "rig2-2p", "rig4-2p-aux vrcontrol", "rig4-2p-aux vr", "rig4-2p-aux", "rig1-wf-optostim photometry", "rig4-ephys", "rig2-wf-1c eeg"])
def test_every_kind_of_window_has_the_line(rig, lines, monkeypatch, tmp_path):
    from PySide6 import QtWidgets
    from pyris import rigs
    from pyris.engine.config import load_config
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    known = rigs.rigs()[rig]
    cfg = load_config(known.path)
    cfg.update(_simulate=True, _path=str(tmp_path / "rig.yaml"), save_folder=str(tmp_path / "data"), records_folder=str(tmp_path / "records"),
               test_stack_id_folder=str(tmp_path / "ids"), lost_frames_folder=str(tmp_path / "lost"), min_free_disk_gb=0)
    monkeypatch.setattr(pace, "IDLE_S", 0.3)
    monkeypatch.setattr(pace, "EVERY_S", 0.3)
    lines()
    engine = rigs.load_class(known.engine)(cfg)
    w = rigs.load_class(known.engine, window=True)(engine)
    try:
        end = time.monotonic() + 20
        while time.monotonic() < end and (w.pace._doing or "starting") == "starting":
            app.processEvents()
        for _ in range(30):
            app.processEvents()
            time.sleep(0.02)
    finally:
        for x in w.windows:  # its page ePhys has an engine of its own
            x.timer.stop()
            x.ended = True
            x.engine.shutdown()
        w.close()
    got = lines()
    assert "current_stack_id" not in lines.whole  # asked for four times a second by the auxiliary recorder
    assert any(re.match(r"Window .*: (idle|live|recording) for \d+ s, \d+ updates of \d+ ms", x) and "memory" in x for x in got)
