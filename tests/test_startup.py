"""The start of the program: the check of each engine, and the panel that shows it."""

import os
import threading
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pyris.engine.engine import Engine
from pyris.engine.shutdown import DONE, FAILED, UNUSED, Checklist
from pyris.engine.twophoton.engine import TwoPhotonEngine
from test_rig_options import config
from test_shutdown import fail, states, text
from test_twophoton_engine import make
from test_units_cameras import four  # noqa: F401

BOARD = "Lights, shutters and board"


# ------------------------------------------------------------------ widefield
@pytest.fixture
def widefield(tmp_path):
    engines = []

    def start(change=lambda cfg: None, **simulation):
        cfg = config(tmp_path)
        cfg["simulation"].update(simulation)
        change(cfg)
        engines.append(Engine(cfg))
        return engines[-1]
    yield start
    for e in engines:
        e.shutdown()


def test_all_is_there_and_off(widefield):
    e = widefield(lambda cfg: cfg["leds"][0].update(driver="dc22", current_percent=80))
    c = e.startup()
    assert set(states(c).values()) == {DONE}, [(i.name, i.text) for i in c.items]
    assert list(states(c))[:4] == ["Line assignments", BOARD, "LED drivers", "Opto laser"] and len(c.items) == 6
    assert "TTL mode" in text(c, "LED drivers") and "(80 %)" in text(c, "LED drivers")
    assert not any(e.board_static["leds"]) and not e.board_static["laser"] and not any(e.board_static["shutters"].values())
    assert e.state == "idle"


def test_what_is_left_on_is_switched_off(widefield):
    e = widefield()
    e.wait_ready()
    e.board_cmd.put(("static", {"leds": [True, False]}))
    e.laser.set_emission(True)
    end = time.time() + 5
    while not any(e.board_static.get("leds", [])):
        assert time.time() < end
        e.poll()
    c = e.startup()
    assert not c.failed and not any(e.board_static["leds"]) and not e.laser.emission


def test_what_is_missing_is_told_and_the_rest_is_checked(widefield):
    e = widefield(lambda cfg: cfg["leds"][0].update(driver="dc22", current_percent=80), not_connected=["camera 1", "board"])
    c = e.startup()
    assert [i.name.split(" (")[0] for i in c.failed] == [BOARD, "LED drivers", "Camera 1"]
    assert "Check that LEDs and laser are off" in text(c, BOARD) and "board is not connected" in text(c, "LED drivers")
    assert states(c)["Opto laser"] == DONE and [s for n, s in states(c).items() if n.startswith("Camera 0")] == [DONE]


def test_a_laser_and_a_board_that_do_not_confirm(widefield, monkeypatch):
    e = widefield()
    e.wait_ready()
    monkeypatch.setattr(e, "ANSWER_S", 0.5)
    e.laser.set_emission = fail("no answer from COM7")
    monkeypatch.setattr(e.board_cmd, "put", lambda what: None)  # it never hears of it
    c = e.startup()
    monkeypatch.undo()
    assert {i.name for i in c.failed} == {BOARD, "Opto laser"} and "COM7" in text(c, "Opto laser")
    assert "did not confirm" in text(c, BOARD)


def test_a_laser_of_the_auxiliary_computer_is_no_fault(widefield):
    c = widefield(lambda cfg: cfg["hardware"].update(opto_from="aux")).startup()
    assert "Opto laser" not in states(c) and not c.failed  # only the Stim page speaks of it


def test_closing_ends_the_check(widefield):
    """Also while it waits for a device that never answers."""
    e = widefield()
    e.wait_ready()
    e.cam_info[1] = None
    c = Checklist()
    t = threading.Thread(target=e.startup, args=(c, lambda: None))
    t.start()
    time.sleep(0.5)
    begin = time.monotonic()
    e._end_startup()
    t.join(5)
    assert not t.is_alive() and time.monotonic() - begin < 2
    assert not [i for i in c.items if i.state not in (DONE, UNUSED)]


# ------------------------------------------------------------------ two-photon
@pytest.fixture
def twophoton(tmp_path):
    engines = []

    def start(change=lambda cfg: None, **simulation):
        cfg = make(tmp_path, **simulation)
        change(cfg)
        engines.append(TwoPhotonEngine(cfg))
        return engines[-1]
    yield start
    for e in engines:
        e.shutdown()


def test_two_photon_dark_and_the_stage_is_left_alone(twophoton):
    from pyris.engine.twophoton.devices import WORLD
    e = twophoton()
    e.wait_ready()
    e.set_laser_shutter(True)
    e.set_pmt(0, True)
    stage, sent = e.links["stage"], []
    stage.do = lambda *a, **k: sent.append(a)
    c = e.startup()
    del stage.do
    assert set(states(c).values()) == {DONE}, [(i.name, i.text) for i in c.items]
    assert list(states(c)) == ["Scanner", "Imaging laser", "Laser power", "PMTs", "Opto laser", "Digitizer", "Stage"]
    world = dict(zip(WORLD, e.world))
    assert not any(world[k] for k in ("power", "on0", "on1", "shutter", "beam")) and sent == []


def test_two_photon_what_does_not_answer(twophoton):
    e = twophoton(not_connected=["stage", "digitizer"])
    e.wait_ready()
    e.links["imaging_laser"].driver.set_shutter = fail("The laser's shutter did not close.")
    c = e.startup()
    del e.links["imaging_laser"].driver.set_shutter
    assert {i.name for i in c.failed} == {"Stage", "Digitizer", "Imaging laser"}
    assert "did not close" in text(c, "Imaging laser")


def test_two_photon_laser_on_the_auxiliary_board(twophoton):
    c = twophoton(lambda cfg: cfg["hardware"].update(opto_from="aux")).startup()
    assert "Opto laser" not in states(c) and not c.failed  # only the Stim page speaks of it


# ------------------------------------------------------------------ the panel
@pytest.fixture
def app():
    from PySide6 import QtWidgets

    from labstyle import apply_style
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    return app


def until(app, ready, seconds=30):
    end = time.monotonic() + seconds
    while not ready():
        assert time.monotonic() < end
        app.processEvents()
        time.sleep(0.01)


@pytest.mark.parametrize("missing", [[], ["camera 1"]])
def test_the_panel_closes_itself_only_if_all_is_green(app, tmp_path, missing):
    from PySide6 import QtCore

    from pyris.gui.main_window import MainWindow
    from pyris.gui.startup_panel import StartupPanel, start_up
    cfg = config(tmp_path)
    cfg["_path"] = str(tmp_path / "rig.yaml")
    cfg["simulation"]["not_connected"] = missing
    w = MainWindow(Engine(cfg))
    w.show()
    p = start_up([w])
    modal = QtCore.Qt.WindowModality
    assert p.isVisible() and p.windowModality() == modal.WindowModal and p.button.text() == "Stop checking"
    until(app, lambda: p.done)
    begin = time.monotonic()
    if missing:
        until(app, lambda: time.monotonic() - begin > 2.5)
        assert p.isVisible() and p.windowModality() == modal.NonModal and "1 step failed" in p.head.text()
        assert "Connect all on the Devices page" in p.head.text()
    else:
        until(app, lambda: p not in StartupPanel.open_panels, 5)
        assert time.monotonic() - begin > 1.8 and w.startup_panel is None and w.isVisible()
    w.close()  # takes a panel that is still open with it
    assert p not in StartupPanel.open_panels and not w.isVisible()


def test_the_user_can_go_on_without_it(app, tmp_path):
    from pyris.gui.main_window import MainWindow
    from pyris.gui.startup_panel import StartupPanel, start_up
    cfg = config(tmp_path)
    cfg["_path"] = str(tmp_path / "rig.yaml")
    w = MainWindow(Engine(cfg))
    w.show()
    p = start_up([w])
    threads = p.threads
    p.button.click()
    assert p not in StartupPanel.open_panels and w.startup_panel is None
    until(app, lambda: not any(t.is_alive() for t in threads), 5)
    until(app, lambda: w.engine.state == "idle")
    assert any("stopped before its end" in t for _, _, t in w.engine.log)
    w.close()


def test_four_setups_in_one_panel(app, four):  # noqa: F811
    from pyris.gui.startup_panel import StartupPanel, start_up
    w, _ = four
    p = start_up(w.wins.values(), w)
    until(app, lambda: p.done, 60)
    assert len(p.lists) == 4 and not any(rows.checklist.failed for rows in p.lists)
    w.close()
    assert p not in StartupPanel.open_panels
