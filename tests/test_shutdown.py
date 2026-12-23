"""Closing the program: the checklist of each engine, and the panel that shows it."""

import os
import subprocess
import sys
import textwrap
import threading
import time
import types

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pyris.engine.config import REPO_ROOT
from pyris.engine.engine import Engine
from pyris.engine.shutdown import DONE, FAILED, UNUSED, WAITING, Checklist, NotUsed, files_told
from pyris.engine.twophoton.engine import TwoPhotonEngine
from test_rig_options import config
from test_twophoton_engine import light, make
from test_units_cameras import four  # noqa: F401


def fail(text):
    def f(*a, **k):
        raise RuntimeError(text)
    return f


def states(c):
    return {i.name: i.state for i in c.items}


def text(c, name):
    return next(i.text for i in c.items if i.name == name)


# ------------------------------------------------------------------ the checklist
def test_every_step_is_done_also_after_one_that_failed():
    c, seen = Checklist(), []

    def nothing(item):
        raise NotUsed("not there")

    def first(item):
        seen.append(states(c))
        return "off"
    c.work(("A", first), ("B", fail("no answer")), ("C", nothing), ("D", lambda item: None))
    assert states(c) == {"A": DONE, "B": FAILED, "C": UNUSED, "D": DONE}
    assert [i.text for i in c.items] == ["off", "no answer", "not there", ""]
    assert seen[0]["D"] == WAITING  # all steps are seen from the start
    assert [i.name for i in c.failed] == ["B"]


def test_a_recording_that_is_only_shorter_is_no_failure():
    assert "350001" in files_told({"files": ["350001"], "problems": ["ch525: 20 of 300 frames saved"]}, [])
    with pytest.raises(RuntimeError, match="3 frames missing"):
        files_told({"files": ["350001"], "problems": ["ch525: 20 of 300 frames saved", "camera 0: 3 frames missing"]}, [])
    with pytest.raises(RuntimeError, match="did not answer"):
        files_told({"problems": []}, ["Camera 0 did not answer Stop."])


# ------------------------------------------------------------------ widefield
@pytest.fixture
def widefield(tmp_path):
    engines = []

    def start(**simulation):
        cfg = config(tmp_path)
        cfg["simulation"].update(simulation)
        cfg["storage"]["online_compression"] = simulation.get("compress", False)
        engines.append(Engine(cfg))
        engines[-1].wait_ready()
        return engines[-1]
    yield start
    for e in engines:
        e.shutdown()


def ended(e):
    return not any(p.is_alive() for p in [*e.cam_proc.values(), e.board_proc])


def test_closing_in_the_middle_of_a_recording(widefield, tmp_path):
    e = widefield(compress=True)
    e.start_recording(duration_s=60)
    end = time.time() + 20
    while not all(p.get("written", 0) > 3 for p in e.cam_progress):
        assert time.time() < end
        e.poll()
        time.sleep(0.02)
    c = e.shutdown()
    assert set(states(c).values()) == {DONE}, [(i.name, i.text) for i in c.items]
    assert e.last_result["files"][0] in text(c, "Recording") and "frames saved" in text(c, "Recording")
    assert ended(e) and not any(p.is_alive() for p in e.compressors)
    assert len(list(tmp_path.rglob("*.h5"))) == 2 and len(list(tmp_path.rglob("*_acq.json"))) == 1
    assert e.shutdown().items == []  # a second time there is nothing to do


def test_what_was_never_connected_is_no_failure(widefield):
    e = widefield(not_connected=["camera 1", "board"])
    s = states(e.shutdown())
    assert not [k for k, v in s.items() if v == FAILED]
    assert s["Lights, shutters and board"] == UNUSED and [v for k, v in s.items() if k.startswith("Camera")] == [DONE, UNUSED]
    assert ended(e)


def test_a_laser_and_a_board_that_do_not_confirm_are_told_and_the_rest_is_done(widefield):
    e = widefield()
    e.laser.set_emission = fail("no answer from COM7")
    e.board_proc.terminate()
    e.board_proc.join(5)
    c = e.shutdown()
    s = states(c)
    assert {k for k, v in s.items() if v == FAILED} == {"Lights, shutters and board", "Opto laser"}
    assert "LEDs and laser are off" in text(c, "Lights, shutters and board") and "COM7" in text(c, "Opto laser")
    assert ended(e) and any("COM7" in t for _, level, t in e.log if level == "ERROR")


def test_a_camera_process_that_hangs_is_ended_and_told(widefield, monkeypatch):
    e = widefield()
    monkeypatch.setattr(e, "CLOSING_S", 1)
    e.cam_cmd[1] = types.SimpleNamespace(put=lambda what: None)  # it never hears that it should end
    c = e.shutdown()
    assert [i.name.split(" (")[0] for i in c.failed] == ["Camera 1"] and "was ended" in c.failed[0].text
    assert ended(e)


def test_the_obis_has_to_say_that_it_is_off():
    from pyris.drivers.laser.obis import ObisLaser
    for answer, good in ((b"OFF", True), (b"ON", False), (b"", False)):
        sent, closed = [], []

        def line():
            return b"OK" if not sent[-1].endswith("?") else answer
        laser = ObisLaser({"laser": {"max_power_mw": 10}})
        laser.port = types.SimpleNamespace(write=lambda d: sent.append(d.decode().strip()), readline=line,
                                           reset_input_buffer=lambda: None, close=lambda: closed.append(1))
        laser.connected = True
        if good:
            laser.close()
        else:
            with pytest.raises(RuntimeError, match="emission"):
                laser.close()
        assert "SOUR:AM:STAT OFF" in sent and closed and not laser.connected


# ------------------------------------------------------------------ two-photon
@pytest.fixture
def twophoton(tmp_path):
    e = TwoPhotonEngine(make(tmp_path))
    e.wait_ready()
    yield e
    e.shutdown()


def test_two_photon_everything_off_in_the_middle_of_a_recording(twophoton):
    e = twophoton
    light(e)
    e.cfg["acquisition"]["duration_s"] = 60
    e.start_recording()
    end = time.time() + 20
    while e.progress.get("saved", 0) < 20:
        assert time.time() < end
        e.poll()
        time.sleep(0.02)
    c = e.shutdown()
    assert set(states(c).values()) == {DONE}, [(i.name, i.text) for i in c.items]
    from pyris.engine.twophoton.devices import WORLD
    world = dict(zip(WORLD, e.world))
    assert not any(world[k] for k in ("power", "on0", "on1", "shutter", "beam"))
    assert e.last_result["files"][0] in text(c, "Recording") and not e.process.is_alive()


def test_two_photon_devices_that_do_not_answer(twophoton):
    e = twophoton
    e.links["power"].driver.set_percent = fail("no answer from COM4")
    e.links["detector"]._let_go("cable pulled")  # as when it was lost during the experiment
    e.process.terminate()
    e.process.join(5)
    c = e.shutdown()
    assert {i.name for i in c.failed} == {"Laser power", "PMTs", "Scanner and digitizer"}
    assert "COM4" in text(c, "Laser power") and "cable pulled" in text(c, "PMTs")
    assert "closed and the galvo parked without it" in text(c, "Scanner and digitizer")


# ------------------------------------------------------------------ the panel
class Slow:
    """An engine that ends when it is allowed to."""

    def __init__(self, error=""):
        self.go, self.error = threading.Event(), error

    def shutdown(self, c):
        c.work(("Board", lambda item: self.go.wait(20) and "Closed"), ("Laser", fail(self.error) if self.error else lambda item: "Off"))


class Window:
    def __new__(cls, engine):
        from PySide6 import QtWidgets
        w = QtWidgets.QWidget()
        w.engine, w.ended, w.begin_end = engine, False, lambda: Checklist("rig")
        return w


@pytest.mark.parametrize("error", ["", "no answer. " * 40])
def test_the_panel_closes_itself_only_if_all_is_green(error, monkeypatch):
    from PySide6 import QtCore, QtWidgets

    from labstyle import apply_style
    from pyris.gui.shutdown_panel import ShutdownPanel, shut_down
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    e, seen = Slow(error), []

    def look():  # while the engine works
        p = next(iter(ShutdownPanel.open_panels - before))
        p.close()  # not yet
        seen.append((p.isVisible(), p.button.isEnabled(), [i.state for i in p.lists[0].checklist.items]))
        e.go.set()
    before = set(ShutdownPanel.open_panels)
    QtCore.QTimer.singleShot(300, look)
    w = Window(e)
    w.show()
    p = shut_down([w])
    assert seen == [(True, False, ["running", "waiting"])] and w.ended and w.isHidden() and p.isVisible()
    start = time.monotonic()
    while p in ShutdownPanel.open_panels and time.monotonic() - start < 3.5:
        app.processEvents()
        time.sleep(0.01)
    took = time.monotonic() - start
    if error:
        assert p.isVisible() and p.button.isEnabled() and "1 step failed" in p.head.text()
        words = p.lists[0].rows[1][1]
        assert words.text() == error and words.height() >= words.heightForWidth(words.width())  # not cut off
        p.close()
        assert p not in ShutdownPanel.open_panels
    else:
        assert 1.8 < took < 3


def test_the_program_ends_after_its_panel(tmp_path):
    """The whole program in a process of its own: closed during Live, all green, 2 s later it has ended."""
    code = f"""
        import sys, time
        from PySide6 import QtCore, QtWidgets
        sys.path.insert(0, {str(REPO_ROOT / 'tests')!r})
        from pathlib import Path
        from labstyle import apply_style
        from test_rig_options import config
        from pyris.engine.engine import Engine
        from pyris.gui.main_window import MainWindow
        from pyris.gui.shutdown_panel import ShutdownPanel
        if __name__ == "__main__":
            app = QtWidgets.QApplication([])
            apply_style(app)
            cfg = config(Path({str(tmp_path)!r}))
            cfg["_path"] = {str(tmp_path / 'rig.yaml')!r}
            w = MainWindow(Engine(cfg))
            w.show()
            at = {{}}
            def go():
                if w.engine.state == "idle":
                    w.engine.start_live()
                elif w.engine.state == "live" and not w.ending:
                    w.close()
                    at["closed"] = time.monotonic()
                    p, = ShutdownPanel.open_panels
                    print([(i.name, i.state, i.text) for i in p.lists[0].checklist.items], w.isVisible())
            t = QtCore.QTimer(timeout=go)
            t.start(200)
            app.exec()
            print("ended after", round(time.monotonic() - at["closed"], 1))
    """
    file = tmp_path / "program.py"
    file.write_text(textwrap.dedent(code), encoding="utf-8")
    r = subprocess.run([sys.executable, str(file)], capture_output=True, text=True, timeout=90, cwd=REPO_ROOT)
    assert r.returncode == 0 and "'failed'" not in r.stdout and "('Settings', 'done'" in r.stdout, r.stdout + r.stderr
    assert 1.8 <= float(r.stdout.split("ended after ")[1]) < 4, r.stdout
    assert (tmp_path / "session.yaml").exists()


def test_four_setups_end_together_in_one_panel(four):  # noqa: F811
    from pyris.gui.shutdown_panel import ShutdownPanel
    w, _ = four
    w.wins["B"].engine.board_proc.terminate()
    w.wins["B"].engine.board_proc.join(5)
    before = set(ShutdownPanel.open_panels)
    w.close()
    p, = set(ShutdownPanel.open_panels) - before
    assert [len(rows.checklist.failed) for rows in p.lists] == [0, 1, 0, 0] and "1 step failed" in p.head.text()
    assert w.isHidden() and all(ended(x.engine) for x in w.wins.values())
