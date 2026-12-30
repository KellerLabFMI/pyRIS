"""Every panel, plot, image and table on every page of every window can go into a window of its own. A new page that forgets it fails here."""

import copy
import shutil
import time

import pytest

from pyris import rigs
from pyris.engine import config, helpers, newrig
from pyris.engine.config import load_config

MADE = "rig9-miniscope"  # no setup of the lab: made here as in the start window

# one setup for each kind of program, with as many pages as possible
KINDS = ("rig1-wf-optostim", "rig4-2p", "rig8-fiber", "rig4-2p-aux", "rig4-ephys", "rig2-wf-1c eeg", "behaviour-camera", "rig1-wf-optostim photometry",
         "rig4-2p-aux vr", "rig4-2p-aux vrcontrol", MADE)


@pytest.fixture
def app(tmp_path, monkeypatch):
    from PySide6 import QtWidgets

    from labstyle import apply_plot_style, apply_style
    # copies of the setups, so that the last settings beside the real ones stay as they are
    folder = tmp_path / "rigs"
    shutil.copytree(config.REPO_ROOT / config.OWN_SETUPS / "rigs", folder, ignore=shutil.ignore_patterns("session.yaml", "profiles", "this_computer.yaml"))
    monkeypatch.setattr(rigs, "RIG_FOLDER", folder)
    cfg = newrig.empty("miniscope")
    for kind, device in (("camera", "miniscope-v4-bno"), ("board", "no-board"), ("commutator", "open-ephys-commutator")):
        newrig.choose(cfg, kind, device)
    newrig.write(folder / MADE / "rig.yaml", cfg)
    monkeypatch.setattr(helpers, "recording", lambda: False)  # another test, or a program on this computer
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    apply_plot_style()

    def until(done, seconds=60):
        end = time.monotonic() + seconds
        while not done():
            assert time.monotonic() < end, "took too long"
            app.processEvents()
            app.sendPostedEvents(None, 52)  # DeferredDelete: there is no event loop here
            time.sleep(0.003)

    def settle(seconds=0.1):
        end = time.monotonic() + seconds
        until(lambda: time.monotonic() > end)
    app.until, app.settle = until, settle
    return app


def place(tmp_path, cfg):
    cfg.update(save_folder=str(tmp_path / "raw"), records_folder=str(tmp_path / "records"), test_stack_id_folder=str(tmp_path / "ids"),
               lost_frames_folder=str(tmp_path / "lost"), optics_file=str(tmp_path / "optics.yaml"), min_free_disk_gb=0, _simulate=True)
    return cfg


@pytest.fixture
def start(app, tmp_path):
    opened = []

    def go(name):
        rig = rigs.rigs()[name]
        cfg = place(tmp_path, copy.deepcopy(load_config(rig.path)))
        if rig.engine == "auxrec":
            cfg["simulation"]["first_s"] = 1000  # no recording in between
        w = rigs.load_class(rig.engine, window=True)(rigs.load_class(rig.engine)(cfg))
        w.resize(1700, 1000)
        w.show()
        opened.append(w)
        app.until(lambda: w.engine.state != "starting")
        app.settle()
        return w
    yield go
    for w in opened:
        w._may_close = True
        w.close()
    app.processEvents()


def left_out(window) -> list[str]:
    """What is on the screen and looks like a panel, but is in no part smaller than the page. A page that is only one of them goes as a whole."""
    import pyqtgraph as pg
    from PySide6 import QtWidgets

    from labstyle import Panel
    from pyris.gui.detach import part_name
    from pyris.gui.image_panel import ImagePanel
    from pyris.gui.lut_strip import LutStrip
    from pyris.gui.quests.page import QuestsPage
    from pyris.gui.startup_panel import StartupPanel
    kinds = Panel, ImagePanel, pg.GraphicsView, QtWidgets.QTableView, QtWidgets.QTreeView, QtWidgets.QPlainTextEdit
    whole = kinds + (QuestsPage, StartupPanel)  # its pictures belong to the question in the middle; seen only while devices start
    pages, out = window.detach.page_parts, []
    for w in window.findChildren(QtWidgets.QWidget):
        if not isinstance(w, kinds) or not w.isVisible() or isinstance(w, LutStrip):
            continue
        around = w
        while around is not None and not hasattr(around, "part_key") and not isinstance(around, (QuestsPage, StartupPanel)):
            around = around.parentWidget()
        if around is None or around in pages and not isinstance(around, whole) and not (len(around.children()) == 2 and w.parent() is around):
            out.append(f"{type(w).__name__} {part_name(w) if isinstance(w, Panel) else ''} in {type(w.parent()).__name__}")
    return out


def test_every_kind_of_program_is_tried_here(app):
    assert {rigs.rigs()[name].engine for name in KINDS} == set(rigs.ENGINES)


@pytest.mark.parametrize("name", KINDS)
def test_everything_on_every_page_can_be_detached(app, start, name):
    from PySide6 import QtWidgets
    w = start(name)
    getattr(w, "elsewhere", {}).clear()  # as if the devices of all pages were on this computer
    for page in w.PAGES:
        w.page_list.lock(page, "")
    for i, page in enumerate(w.PAGES):
        w.show_page(page)
        app.settle()
        if page == "VR" and getattr(getattr(w, "vr", None), "page", None) is not None:
            app.until(lambda: w.vr.page.parts[0].name or w.vr.page.parts[0].words.text())
        here = w.detach.page_parts[i]
        bars = [b for b in here.findChildren(QtWidgets.QTabBar) if b.isVisible()]
        for bar, k in [(None, 0), *((b, k) for b in bars for k in range(b.count()))]:
            if bar is not None and bar.isVisible():
                bar.setCurrentIndex(k)
                app.settle(0.05)
            w.detach.find()  # as a right click does
            assert not left_out(w), (page, bar and bar.tabText(k))


def out_and_back(app, detach, part):
    """Into its own window, which is made larger and closed again."""
    around = part.parentWidget()
    before = part.geometry()
    detach.take_out(part)
    app.settle(0.05)
    assert detach.is_out(part) and part.isVisible() and part.window() is not around.window()
    part.window().resize(part.window().width() + 300, part.window().height() + 100)
    app.settle(0.05)
    part.window().close()
    app.settle()
    assert not detach.is_out(part) and part.parentWidget() is around
    assert part.geometry() == before, part.part_key


def test_panels_of_the_vr_page_come_back_with_their_setup(app, start):
    w = start("rig1-wf-optostim")  # the auxiliary computer has a page of its own, see below
    w.show_page("VR")
    app.until(lambda: w.vr.page is not None and w.vr.page.parts[0].name)
    page = w.vr.page

    def other(k):
        app.until(lambda: all(x.engine.state != "starting" for x in w.guests))
        page.screen.setCurrentIndex(k)
        page._changed()
        app.settle()
        assert page.screen.currentIndex() == k
    app.settle()
    if len(page.parts[0].windows) > 1:  # the four flat displays: the test begins with the dome
        other(1 - page.screen.currentIndex())
    display = page.parts[0].windows[0]
    app.until(display.seen_panel.isVisible)
    app.until(lambda: display.engine.state != "starting")
    app.settle()
    out_and_back(app, w.detach, display.seen_panel)
    w.detach.take_out(display.seen_panel)
    key, own = display.seen_panel.part_key, display.seen_panel.window()
    own.setGeometry(150, 160, 500, 400)
    app.settle()

    first = page.screen.currentIndex()
    other(1 - first)  # the flat displays have panels of their own
    w.detach.find()
    assert page.parts[0].whole is not display and key not in w.detach.keys and not w.detach.out
    tiles = [x for k, x in w.detach.keys.items() if "Setup" in k and x.isVisible()]
    for tile in tiles:
        out_and_back(app, w.detach, tile)
    other(first)
    app.until(lambda: page.parts[0].name)
    app.settle()
    seen = page.parts[0].windows[0].seen_panel
    assert seen is not display.seen_panel and w.detach.is_out(seen) and seen.isVisible()
    assert (seen.window().geometry().x(), seen.window().width()) == (150, 500)
    w.detach.store()
    assert [x["part"] for x in w.cfg["display"]["windows"] if x["part"] != "main"] == [key]


def test_panels_of_the_vr_page_of_the_auxiliary_computer_come_back(app, start):
    w = start("rig4-2p-aux")
    w.show_page("VR")
    v = w.vr
    app.until(lambda: v.ball is not None and v.display is not None)
    app.until(lambda: all(x.engine.state != "starting" for x in w.guests))
    app.settle()
    w.detach.find()
    out_and_back(app, w.detach, v.signals_panel)
    seen = v.display.seen_panel
    out_and_back(app, w.detach, seen)


def test_the_panels_of_a_3d_window_go_out_and_come_back_when_it_is_closed(app, start):
    from pyris.gui.detach import join
    from pyris.gui.twophoton.hologram_window import HologramWindow
    from pyris.gui.twophoton.stack_window import StackWindow
    w = start("rig4-2p")
    w.show_page("Playback")
    for name, kind, least in (("Spine3D", StackWindow, 5), ("Hologram", HologramWindow, 4)):
        window = kind(w.playback)
        join(w.playback, name, window)
        window.show()
        app.settle()
        parts = [x for k, x in w.detach.keys.items() if k.startswith(name) and x.isVisible()]
        assert len(parts) >= least and window.view.parentWidget() in parts
        for part in parts:
            out_and_back(app, w.detach, part)
        view = window.view.parentWidget()
        w.detach.take_out(view)
        window.hide()  # as when it is closed
        app.settle()
        assert not w.detach.out and not view.isVisible()
        w.detach.restore()  # as another recording is opened
        assert not w.detach.out
        window.show()
        app.settle()
        assert w.detach.is_out(view) and view.isVisible() and view.window() is not window
        window.hide()
        app.settle()


def test_several_setups_in_one_window(app, tmp_path, monkeypatch):
    from pyris.engine import users
    from pyris.gui import units_window
    monkeypatch.setattr(units_window, "load_config", lambda path, load=units_window.load_config: place(tmp_path, load(path)))
    monkeypatch.setattr(users, "folder", lambda path: tmp_path / "users")

    def window():
        w = units_window.UnitsWindow(rigs.rigs()["rig1-wf-1c-4x"], True, "")
        w.place.open()
        w.show()
        app.until(lambda: all(x.engine.state != "starting" for x in w.wins.values()))
        app.settle()
        return w

    def close(w):
        for x in [*w.wins.values(), *w.guests]:
            x._may_close = True
        w.close()
        app.settle()
    w = window()
    try:
        assert not left_out(w)
        w.showNormal()
        w.resize(1700, 1000)  # with more room than the setups need, they share it
        app.settle()
        for name in ("A", "D"):
            out_and_back(app, w.detach, w.tiles[name])
        w.detach.take_out(w.tiles["B"])
        w.tabs.setCurrentIndex(2)
        app.settle()
        assert w.tiles["B"].isVisible()  # and goes on while the page of a setup is open
        out_and_back(app, w.wins["B"].detach, w.wins["B"].panels[0])
        w.wins["B"].show_page("VR")
        app.until(lambda: w.vr_page is not None and w.vr_page.parts[0].name)
        whole = w.vr_page.parts[0].whole
        app.until(lambda: all(x.engine.state != "starting" for x in w.guests))
        whole.tabs.setCurrentIndex(0)
        app.settle()
        out_and_back(app, w.detach, whole.tiles["C"])
    finally:
        close(w)
    w = window()
    try:
        assert w.detach.is_out(w.tiles["B"]) and not w.detach.is_out(w.tiles["A"])
    finally:
        close(w)


def test_test_outputs_go_off_when_nobody_sees_them_any_more(app, start):
    w = start("rig1-wf-optostim")
    calls, tests = [], w.devices.tests
    tests.all_off = lambda: calls.append(1)
    w.show_page("Channels")
    w.added_pages["Channels"].tabs.setCurrentIndex(1)
    w.detach.take_out(tests)
    app.settle()
    w.show_page("Recordings")
    app.settle()
    assert not calls and tests.isVisible()
    tests.window().close()
    app.settle()
    assert calls
    w.show_page("Channels")
    app.settle()
    calls.clear()
    w.detach.take_out(tests)
    w.detach.put_back(tests)
    app.settle()
    assert not calls and tests.isVisible()  # it was seen all the time


def test_the_panel_shows_what_is_on_while_its_own_page_is_open(app, start):
    w = start("rig1-wf-2c")
    w.show_page("Channels")
    row = w.devices.tests.rows["led:0"]
    app.until(row.button.isEnabled)
    row.button.click()
    app.until(lambda: row.on and row.button.text() == "Switch off" and w.devices.tests.off.isEnabled())
    w.show_page("Recordings")
    app.until(lambda: not any(o["on"] for o in w.engine.outputs()))


def test_the_menu_of_a_log_offers_it_too(app, start):
    from PySide6 import QtGui, QtWidgets
    w = start("behaviour-camera")
    w.show_page("Devices")
    app.settle()
    view = w.log.view.viewport()
    at = view.rect().center()
    QtWidgets.QApplication.sendEvent(view, QtGui.QContextMenuEvent(QtGui.QContextMenuEvent.Reason.Mouse, at, view.mapToGlobal(at)))
    menu = QtWidgets.QApplication.activePopupWidget()
    words = [a.text() for a in menu.actions()]
    assert words[0] == "Detach Log" and any("Copy" in x for x in words)
    menu.actions()[0].trigger()
    menu.close()
    app.settle()
    assert w.detach.is_out(w.log) and w.log.isVisible()


def test_train_models_and_the_data_viewer(app, tmp_path, monkeypatch):
    from pyris.engine import users
    from pyris.engine.quests.desk import Desk
    from pyris.engine.quests.training import Training
    from pyris.engine.viewer import Viewer
    from pyris.gui.quests.window import TrainWindow
    from pyris.gui.viewer_window import ViewerWindow
    monkeypatch.setattr(users, "LOCAL", tmp_path / "users")

    def train():
        w = TrainWindow("Anna", Desk(tmp_path / "quests", start=tmp_path / "none", networks_here=tmp_path / "copies", kept=tmp_path / "answers"),
                        Training(tmp_path / "quests", kept=tmp_path / "kept"))
        w.open_place()
        w.show()
        app.settle()
        return w
    w = train()
    w.tabs.setCurrentIndex(1)
    app.settle()
    assert not left_out(w) and len([x for x in w.detach.keys.values() if x.isVisible()]) >= 6
    for part in [x for x in w.detach.keys.values() if x.isVisible()]:
        out_and_back(app, w.detach, part)
    w.detach.take_out(w.training.games["cells"])
    w.close()
    w = train()
    assert w.detach.is_out(w.training.games["cells"])
    w.close()

    w = ViewerWindow("Anna", Viewer("Anna", tmp_path / "viewer"))
    w.resize(1700, 1000)
    w.show()
    app.settle()
    assert not left_out(w)
    out_and_back(app, w.detach, w.playback)  # the whole page
    w.close()
