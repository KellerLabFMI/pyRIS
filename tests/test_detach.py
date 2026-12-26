"""Parts of the window in windows of their own: out and back, kept in the profile, snapping."""

import os
import sys
import time

import pytest

from pyris.gui.snapping import snap


# ------------------------------------------------------------------ geometry
def test_a_moved_window_snaps_beside_and_in_line_with_a_close_one():
    other = (100, 100, 500, 400)
    assert snap((508, 107, 908, 507), [other], 12) == (498, 100, 898, 500)  # to its right, tops in line
    assert snap((95, 409, 495, 700), [other], 12) == (100, 398, 500, 689)  # below
    assert snap((-307, 100, 93, 400), [other], 12) == (-298, 100, 102, 400)  # to its left
    assert snap((520, 130, 920, 530), [other], 12) == (520, 130, 920, 530)  # too far away
    assert snap((508, 700, 908, 900), [other], 12) == (508, 700, 908, 900)  # beside its edge, but far below it
    assert snap((8, 300, 408, 1035), [], 12) == (8, 300, 408, 1035)  # the edges of the screen do not count


def test_only_the_dragged_edges_of_a_resized_window_snap():
    other = (500, 100, 900, 400)
    assert snap((90, 95, 492, 392), [other], 12, "r") == (90, 95, 502, 392)
    assert snap((90, 95, 492, 392), [other], 12, "rb") == (90, 95, 502, 400)
    assert snap((907, 95, 1300, 392), [other], 12, "l") == (898, 95, 1300, 392)
    assert snap((90, 95, 492, 392), [other], 12, "") == (90, 95, 492, 392)


def test_a_window_of_a_missing_monitor_comes_to_one_that_is_there():
    from PySide6.QtCore import QRect

    from pyris.gui.detach import on_screen
    screen = QRect(0, 0, 1920, 1040)
    assert on_screen(QRect(200, 200, 800, 600), [screen]) == QRect(200, 200, 800, 600)
    assert on_screen(QRect(1700, 200, 800, 600), [screen]) == QRect(1700, 200, 800, 600)  # partly out, as it was put
    moved = on_screen(QRect(2500, 100, 800, 600), [screen])
    assert screen.contains(moved) and moved.size() == QRect(0, 0, 800, 600).size()
    assert screen.contains(on_screen(QRect(-3000, -900, 2500, 1400), [screen]))


def test_windows_open_on_their_own_monitor_or_together_on_another():
    from PySide6.QtCore import QRect

    from pyris.gui.detach import new_places

    def there(name, x, y, w=1920, h=1080):
        return name, QRect(x, y, w, h), QRect(x, y, w, h - 40)

    def saved(name, *place):
        return dict(zip(("x", "y", "width", "height"), place)) | {"monitor": {"name": name, "x": 1920, "y": 0}}
    a, b = there("Dell A", 0, 0), there("Dell B", 1920, 0)
    main = {"x": 100, "y": 100, "width": 900, "height": 700, "monitor": {"name": "Dell A", "x": 0, "y": 0}}
    pair = [saved("Dell B", 2020, 100, 800, 600), saved("Dell B", 2818, 100, 800, 600)]
    as_saved = [QRect(100, 100, 900, 700), QRect(2020, 100, 800, 600), QRect(2818, 100, 800, 600)]
    assert new_places([main, *pair], [a, b]) == as_saved
    left = new_places([main, *pair], [a, there("Dell B", -1920, 0)])  # it is on the other side now
    assert left == [as_saved[0], QRect(-1820, 100, 800, 600), QRect(-1022, 100, 800, 600)]
    assert new_places(pair, [there("Dell B", 0, 0), b]) == as_saved[1:]  # two of the same kind
    # it is missing: its windows stay side by side, and the main window stays where it is
    assert new_places([main, *pair], [a]) == [as_saved[0], QRect(322, 100, 800, 600), QRect(1120, 100, 800, 600)]
    # remote desktop gives no names: the place counts
    pair = [saved("", 2020, 100, 800, 600), saved("", 2818, 100, 800, 600)]
    assert new_places(pair, [there("", 0, 0), there("", 1920, 0)]) == as_saved[1:]
    assert new_places(pair, [there("", 0, 0)]) == [QRect(322, 100, 800, 600), QRect(1120, 100, 800, 600)]
    for x in pair:
        del x["monitor"]
    assert new_places(pair, [a, b]) == as_saved[1:]
    assert new_places(pair, []) == as_saved[1:]


# ------------------------------------------------------------------ the windows
def _app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets

    from labstyle import apply_plot_style, apply_style
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    apply_plot_style()
    return app


def _pump(app, seconds=0.2):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        app.sendPostedEvents(None, 52)  # DeferredDelete: there is no event loop here
        time.sleep(0.003)


@pytest.fixture
def start(tmp_path):
    """start(profile) opens the window of the setup, like main.py."""
    app, opened = _app(), []

    def go(profile="", two_photon=False, as_program=False):
        from pyris.engine import profiles
        from pyris.engine.config import load_config
        path = tmp_path / "none.yaml"
        if two_photon and not path.exists():
            path.write_text("rig: {engine: twophoton}\n", encoding="utf-8")
        cfg = profiles.load(profile, path) if profile else load_config(str(path))
        cfg.update(save_folder=str(tmp_path / "rec"), test_stack_id_folder=str(tmp_path / "ids"), lost_frames_folder=str(tmp_path / "lost"), records_folder=str(tmp_path / "records"), min_free_disk_gb=0,
                   _path=str(path), _simulate=True, optics_file=str(tmp_path / "optics.yaml"))
        if two_photon:
            from pyris.engine.twophoton.engine import TwoPhotonEngine as Engine
            from pyris.gui.twophoton.window import TwoPhotonWindow as Window
        else:
            from pyris.engine.engine import Engine
            from pyris.gui.main_window import MainWindow as Window
            cfg["calibration"]["file"] = str(tmp_path / "cal.yaml")
        w = Window(Engine(cfg))
        if as_program:
            w.detach.open_main()
        elif not cfg["display"]["windows"]:
            w.resize(1700, 1000)
        w.show()
        w.pump = lambda s=0.2: _pump(app, s)
        w.pump()
        opened.append(w)
        return w
    yield go
    for w in opened:
        if w in w.open_windows:
            w._may_close = True
            w.close()
        w.deleteLater()  # PySide6 keeps a window that was only closed, and each one more makes the next slower to open
    _pump(app, 0.05)


def _slot(w, part):
    """The layout or the splitter that holds a part, and its number there."""
    from pyris.gui.borders import Borders
    from pyris.gui.detach import Detacher
    if isinstance(part.parentWidget(), Borders):
        return part.parentWidget(), part.parentWidget().indexOf(part)
    lay = Detacher._row_of(part.parentWidget().layout(), part)
    return lay, lay.indexOf(part)


def test_every_part_goes_out_and_comes_back_to_its_place(start):
    w = start()
    w.stim.make()
    w.detach.find()
    parts = [p for p in w.detach.keys.values() if p.isVisibleTo(p.part_page)]
    assert len(parts) > 12 and w.devices.tests not in parts and w.stim.list_panel in parts
    for part in parts:
        before, limits = _slot(w, part), (part.minimumSize(), part.maximumSize())
        w.detach.take_out(part)
        assert w.detach.is_out(part), part.part_key
        win = part.window()
        assert win is not w and win.isVisible() and part.isVisible() and win.windowTitle()
        win.close()  # like Put back
        assert not w.detach.out and part.window() is w
        assert _slot(w, part) == before and (part.minimumSize(), part.maximumSize()) == limits, part.part_key


def test_detached_image_is_live_on_every_page_and_says_what_the_program_does(start):
    w = start()
    a, b = w.panels
    w.detach.take_out(a)
    w.detach.take_out(b)
    w.nav.setCurrentRow(w.PAGES.index("Recordings"))
    w._live()
    until = time.time() + 20
    while a._frame is None or b._frame is None:
        assert time.time() < until
        w.pump(0.05)
    w.pump(0.4)
    assert a.isVisible() and a.window().dot._label.text() == "Live, not saving"
    first = a._frame
    w.pump(0.6)
    assert a._frame is not first
    w._problem("Something is wrong")
    w.pump(0.4)
    assert a.window().problem.text() == "Something is wrong" and a.window().problem.isVisible()
    win = a.window()
    w.engine.stop()
    w.ch_mode.setCurrentIndex(w.ch_mode.findData("single"))  # a channel that is not used takes its window along
    w.ch_cam.setCurrentIndex(w.ch_cam.findData(1))
    assert not win.isVisible() and b.window().isVisible()
    w.ch_mode.setCurrentIndex(w.ch_mode.findData("separate"))
    assert win.isVisible()


def test_full_screen_and_back(start):
    w = start()
    w.detach.take_out(w.panels[0])
    win = w.panels[0].window()
    win.full.click()
    w.pump(0.1)
    assert win.isFullScreen() and win.full.accessibleName() == "Leave full screen"
    win.set_full(False)
    w.pump(0.1)
    assert not win.isFullScreen() and win.full.accessibleName() == "Full screen"


def test_right_click_offers_to_detach(start):
    from PySide6 import QtCore, QtGui, QtTest, QtWidgets
    w = start()
    app = QtWidgets.QApplication.instance()

    def words():
        w.pump(0.4)  # pyqtgraph waits for a double click
        menu = app.activePopupWidget()
        assert menu is not None
        texts = [a.text() for a in menu.actions()]
        menu.close()
        w.pump(0.05)
        return texts
    group = w.mode.parentWidget()
    while not hasattr(group, "part_key"):
        group = group.parentWidget()
    at = QtCore.QPoint(5, group.height() - 3)
    app.sendEvent(group, QtGui.QContextMenuEvent(QtGui.QContextMenuEvent.Reason.Mouse, at, group.mapToGlobal(at)))
    assert words() == ["Detach Imaging timing", "Detach page Imaging"]
    right = QtCore.Qt.MouseButton.RightButton
    QtTest.QTest.mouseClick(w.traces.viewport(), right, pos=QtCore.QPoint(300, 60))
    assert words() == ["Detach Traces", "Detach page Imaging"]
    p = w.panels[0]
    QtTest.QTest.mouseClick(p.glw.viewport(), right, pos=QtCore.QPoint(200, 200))
    texts = words()
    assert texts[0].startswith("Detach ch525") and "View All" in texts
    w.detach.switch(p)
    QtTest.QTest.mouseClick(p.glw.viewport(), right, pos=QtCore.QPoint(200, 200))
    assert words()[0].startswith("Put ch525")


def _click_page(w, name, button):
    from PySide6 import QtCore, QtGui, QtTest, QtWidgets
    at = w.nav.visualItemRect(w.nav.item(w.PAGES.index(name))).center()
    QtTest.QTest.mouseClick(w.nav.viewport(), button, pos=at)
    if button == QtCore.Qt.MouseButton.RightButton:
        QtWidgets.QApplication.sendEvent(w.nav.viewport(), QtGui.QContextMenuEvent(
            QtGui.QContextMenuEvent.Reason.Mouse, at, w.nav.viewport().mapToGlobal(at)))
    w.pump(0.1)


@pytest.mark.parametrize("two_photon", [False, True])
def test_every_page_goes_into_its_own_window_from_the_list(start, two_photon):
    from PySide6 import QtCore, QtWidgets

    from pyris.gui.page_list import page_title
    w = start(two_photon=two_photon)
    w.elsewhere.clear()  # as if the devices of all pages were on this computer
    for page in w.PAGES:
        w.page_list.lock(page, "")
    names = [n for i, n in enumerate(w.PAGES) if not w.nav.item(i).isHidden()]
    pages = {n: w.pages.widget(w.PAGES.index(n)) for n in names}
    for name in names:
        _click_page(w, name, QtCore.Qt.MouseButton.RightButton)
        menu = QtWidgets.QApplication.activePopupWidget()
        assert menu.actions()[0].text() == f"Detach page {page_title(name)}"
        assert w.nav.currentRow() == 0  # a right click opens no page
        menu.actions()[0].trigger()
        menu.close()
        w.pump(0.1)
        page = pages[name]
        assert page.window() is not w and page.window().isVisible() and page.isVisible(), name
        assert page.window().windowTitle().startswith(page_title(name))
        assert w.pages.count() == len(w.PAGES) and w.pages.indexOf(page) < 0
    for name in names:  # the list goes on working: it shows the note and brings the window to the front
        _click_page(w, name, QtCore.Qt.MouseButton.LeftButton)
        assert w.pages.currentIndex() == w.PAGES.index(name) and w.pages.currentWidget().isVisible()
    w.nav.setCurrentRow(0)
    for name in names:
        pages[name].window().close()
        w.pump(0.05)
        assert w.pages.indexOf(pages[name]) == w.PAGES.index(name) and pages[name].window() is w, name
        assert pages[name].isVisible() == (name == "Acquire")
    assert not w.detach.out and w.pages.count() == len(w.PAGES)


def test_page_and_a_part_of_it_in_two_windows_come_back_with_the_profile(start):
    w = start()
    image, acquire, session = w.panels[0], w.pages.widget(0), w.session
    w.detach.take_out(image)
    w.detach.take_out(acquire)
    w.detach.take_out(session)
    assert len({x.window() for x in (image, acquire, session, w)}) == 4 and image.isVisible()
    assert w._store_profile("Anna")
    w.detach.put_back(image)  # into the page, which is outside
    assert image.window() is acquire.window() and image.isVisible()
    w.detach.all_back()
    assert image.window() is acquire.window() is w
    w._may_close = True
    w.close()
    w = start("Anna")
    w.pump()
    image, acquire, session = w.panels[0], w.panels[1].part_page, w.session
    assert len({x.window() for x in (image, acquire, session, w)}) == 4
    assert all(x.isVisible() for x in (image, acquire, session)) and not w._profile_changed()


def test_light_tests_go_off_when_their_window_closes(start):
    w = start()
    calls = []
    w.devices.tests.all_off = lambda: calls.append(1)
    w.detach.take_out(w.devices)
    w.nav.setCurrentRow(w.PAGES.index("Recordings"))
    w.nav.setCurrentRow(w.PAGES.index("Devices"))
    w.nav.setCurrentRow(0)
    assert not calls and w.devices.isVisible()  # still on the screen
    w.devices.window().close()
    assert len(calls) == 1
    w.nav.setCurrentRow(w.PAGES.index("Devices"))
    w.detach.take_out(w.devices)
    w.detach.put_back(w.devices)
    assert len(calls) == 1  # the page is open here
    w.nav.setCurrentRow(0)
    assert len(calls) == 2


def test_profile_keeps_the_windows_and_opens_them_again(start):
    from PySide6.QtCore import QRect
    w = start()
    assert w._store_profile("Anna")
    w.setGeometry(40, 60, 1400, 900)
    group = w.mode.parentWidget()
    while not hasattr(group, "part_key"):
        group = group.parentWidget()
    for part in (w.panels[0], w.panels[1], group):
        w.detach.take_out(part)
    w.panels[0].window().setGeometry(100, 120, 500, 400)
    w.panels[1].window().setGeometry(600, 120, 450, 400)
    w.pump()
    assert w._profile_changed()
    assert w._store_profile("Anna") and not w._profile_changed()
    places = [p.window().geometry() for p in w.panels]
    main = w.geometry()  # read back: from one screen to another of a different scale Qt can be a few px off
    assert places[0] == QRect(100, 120, 500, 400)
    assert all("monitor" in x for x in w.cfg["display"]["windows"])
    w._store_profile("Bert")  # another user, with nothing taken out
    w.detach.all_back()
    w._store_profile("Bert")
    w.detach.take_out(w.traces.parentWidget())  # with the stimulation below them
    outside = w.traces.window()
    w._may_close = True
    w.close()
    w.pump()
    assert not outside.isVisible()  # it goes with the main window

    w = start("Anna")
    w.pump()
    assert [p.window().geometry() for p in w.panels] == places and len(w.detach.out) == 3
    assert w.geometry() == main
    assert not w._profile_changed()  # opening it is no change
    w.panels[0].window().move(300, 300)
    w.pump()
    assert w._profile_changed()
    w._may_close = True
    w.close()
    w = start("Bert")
    assert not w.detach.out and not w._profile_changed()


def test_the_stim_page_is_made_when_it_is_needed(start):
    """It costs time in each window. A part of it that is kept in its own window comes back without the page being opened."""
    w = start()
    w.pump()
    assert not w.stim.made and "Stim, Modules 1" not in w.detach.keys
    w.nav.setCurrentRow(w.PAGES.index("Stim"))
    assert w.stim.made and w.stim.list_panel.isVisible() and w.stim.shown == w.stim.keys[0]
    w.detach.take_out(w.stim.list_panel)
    assert w._store_profile("Anna")
    w._may_close = True
    w.close()
    w = start("Anna")
    w.pump()
    assert w.pages.currentWidget() is not w.stim and w.stim.list_panel.isVisible() and w.stim.list_panel.window() is not w
    assert not w._profile_changed()
    w.detach.all_back()
    w._may_close = True
    w.close()
    w = start()
    assert not w.stim.made
    w.detach.take_out(w.stim)  # the page, from the menu of the list of pages
    assert w.stim.made and w.stim.list_panel.isVisible()


def test_settings_and_optics_are_made_when_they_are_needed(start):
    """The same for these two: a window with four setups has each of them four times."""
    w = start()
    w.pump()
    w._channels_changed()
    assert w._store_profile("Anna")  # with the light path, although its page was never opened
    assert not w.optics_place.made and not w.settings_place.made
    w.show_page("Optics")
    w.pump()
    assert w.optics.isVisible() and w.optics.live_label.text() and w.optics.optics == w._optics_then
    assert not w.settings_place.made
    w._choose_device(("hardware", "camera"))
    assert w.settings.isVisible() and w.pages.currentWidget() is w.settings_place
    panel = next(p for key, p in w.detach.keys.items() if key.startswith("Optics, "))
    w.detach.take_out(panel)
    key = panel.part_key
    assert w._store_profile("Anna")
    w._may_close = True
    w.close()
    w = start("Anna")
    w.pump()
    assert w.pages.currentIndex() == 0 and w.detach.keys[key].isVisible() and w.detach.keys[key].window() is not w
    assert not w.settings_place.made and not w._profile_changed()


def test_a_light_path_is_kept_although_the_profile_was_deleted(start):
    """Optics was not opened yet: the program still has what it read at the start."""
    from pyris.engine import profiles
    w = start()
    w.optics.optics["sample"]["note"] = "mine"
    assert w._store_profile("Anna")
    w._may_close = True
    w.close()
    w = start("Anna")
    path = w.cfg["_path"]
    profiles.delete("Anna", path)
    assert not w.optics_place.made and w._store_profile("Anna")
    assert profiles.read("Anna", path)["optics"]["sample"]["note"] == "mine"


def test_old_profile_and_spoiled_places(start):
    w = start()
    w.cfg["display"]["windows"] = [{"part": "Acquire, Image 1", "x": "left"}, 7, {"part": "No such part", "x": 1, "y": 1, "width": 9, "height": 9}]
    w.detach._ready = False
    w.detach.restore()
    assert not w.detach.out
    w.detach.store()
    assert [x["part"] for x in w.cfg["display"]["windows"]] == ["main", "No such part"]  # kept: its page may not be there yet


def _close(w):
    w._may_close = True
    w.close()


def test_the_first_time_it_fills_the_screen_and_then_opens_as_the_profile_was_saved(start):
    from PySide6 import QtCore
    w = start()
    assert w._store_profile("Anna")  # as one that was made before: it has no place for the window
    _close(w)
    w = start("Anna", as_program=True)
    assert w.isMaximized() and not w._profile_changed()  # so closing asks nothing
    small = QtCore.QRect(60, 70, *(x - 1 for x in w.normalGeometry().size().toTuple()))
    w.showNormal()
    w.setGeometry(small)
    w.pump()
    assert w._profile_changed()
    _close(w)  # not saved: the next time as before
    w = start("Anna", as_program=True)
    assert w.isMaximized()
    w.showNormal()
    w.setGeometry(small)
    w.pump()
    small = w.geometry()  # it may need more room
    assert w._store_profile("Anna") and not w._profile_changed()
    _close(w)
    w = start("Anna", as_program=True)
    assert not w.isMaximized() and w.geometry() == small and not w._profile_changed()
    w.showMaximized()
    w.pump()
    assert w._store_profile("Anna")
    _close(w)
    w = start("Anna", as_program=True)
    assert w.isMaximized() and not w._profile_changed()


def test_a_window_without_a_profile_keeps_its_place_for_each_user(tmp_path):
    from PySide6 import QtCore, QtWidgets

    from pyris.engine import users
    from pyris.gui.detach import OwnPlace
    app, made = _app(), []

    def opened(user, shown=True):
        w = QtWidgets.QWidget()
        made.append(w)
        w.resize(500, 300)
        w.place = OwnPlace(w, "Train models", user, tmp_path)
        if shown:
            w.place.open()
        w.show()
        _pump(app, 0.05)
        return w
    opened("Anna", shown=False).place.keep()  # not opened by the program: nothing is written
    assert not (tmp_path / "this_computer.json").exists()
    w = opened("Anna")
    assert w.isMaximized()
    w.showNormal()
    w.setGeometry(QtCore.QRect(80, 90, 420, 310))
    _pump(app, 0.05)
    w.place.keep()
    w = opened("Anna")
    assert not w.isMaximized() and w.geometry() == QtCore.QRect(80, 90, 420, 310)
    assert opened("Ben").isMaximized()
    data = users.last(tmp_path)
    data["windows"]["Anna"]["Train models"] = {"x": "left"}  # a hand edit gone wrong
    users.remember(tmp_path, data)
    assert opened("Anna").isMaximized()
    for w in made:  # as in the fixture start: not left to Python's search for unused objects
        w.deleteLater()
    _pump(app, 0.05)


def test_playback_goes_on_in_its_own_window(start):
    w = start()
    w.duration.setValue(0.5)
    w._record(asked=True)
    until = time.time() + 40
    while not (w.engine.last_result and w.engine.state == "idle"):
        assert time.time() < until
        w.pump(0.05)
    w.show_page("Playback")
    while not w.playback.panels or w.playback.panels[0]._frame is None:
        assert time.time() < until
        w.pump(0.05)
    image = w.playback.panels[0]
    w.detach.take_out(image)
    w.nav.setCurrentRow(0)
    assert w.playback.timer.isActive() and image.isVisible()
    w.detach.put_back(image)
    w.pump()
    assert not w.playback.timer.isActive()


def test_two_photon_overlay_goes_with_the_detached_image(start):
    w = start(two_photon=True)
    a, b = w.panels[:2]
    w.overlay_btn.setChecked(True)
    assert a.glw.window() is w and w.over_box.indexOf(a.glw) >= 0
    w.detach.take_out(a)
    assert a.glw.window() is a.window() is not w and b.img in a.vb.addedItems
    w.detach.put_back(a)
    assert w.over_box.indexOf(a.glw) >= 0
    w.overlay_btn.setChecked(False)
    assert a.glw.parentWidget() is a
    w.detach.find()
    for part in [p for p in w.detach.keys.values() if p.isVisibleTo(p.part_page)]:
        w.detach.take_out(part)
        assert w.detach.is_out(part), part.part_key
        w.detach.put_back(part)


@pytest.mark.skipif(sys.platform != "win32", reason="native messages of Windows")
def test_native_drag_snaps(start):
    from PySide6 import QtGui
    if QtGui.QGuiApplication.platformName() != "windows":
        pytest.skip("needs QT_QPA_PLATFORM=windows")
    import ctypes
    from ctypes import wintypes

    from pyris.gui import snapping as s
    w = start()
    w.setGeometry(50, 700, 700, 300)
    for p in w.panels:
        w.detach.take_out(p)
    a, b = (p.window() for p in w.panels)
    a.setGeometry(100, 100, 450, 420)
    b.setGeometry(700, 160, 450, 420)
    w.pump(0.5)
    ha, hb = int(a.winId()), int(b.winId())
    send = ctypes.WinDLL("user32").SendMessageW
    send.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    set_cursor = ctypes.WinDLL("user32").SetCursorPos
    left = s.window_rect(hb)
    grip = 60, 10
    set_cursor(left[0] + grip[0], left[1] + grip[1])
    send(hb, s.WM_ENTERSIZEMOVE, 0, 0)
    border = [y - x for x, y in zip(s.window_rect(hb), s.seen_rect(hb))]
    want = s.seen_rect(ha)
    x, y = want[2] - border[0] + 7, want[1] - border[1] - 6  # 7 px beside it, 6 px higher
    set_cursor(x + grip[0], y + grip[1])
    r = wintypes.RECT(x, y, x + left[2] - left[0], y + left[3] - left[1])
    assert send(hb, s.WM_MOVING, 9, ctypes.addressof(r)) == 1
    assert (r.left + border[0], r.top + border[1]) == (want[2] - s.OVERLAP, want[1])
