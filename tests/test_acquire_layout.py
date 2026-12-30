"""The settings of the Acquire page are all in view, without scrolling, on a 1080p screen."""

import os
import time
import types

import pytest


@pytest.fixture
def window(tmp_path, monkeypatch):
    # an almost full disk gives a message of several lines: the layout must not depend on the computer that runs the test
    monkeypatch.setattr("shutil.disk_usage", lambda folder: types.SimpleNamespace(total=8e12, used=4e12, free=4e12))
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets

    from labstyle import apply_plot_style, apply_style
    from pyris.engine.config import load_config
    from pyris.engine.engine import Engine
    from pyris.gui.main_window import MainWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    apply_plot_style()
    cfg = load_config(str(tmp_path / "none.yaml"))
    cfg["save_folder"] = str(tmp_path)
    cfg["test_stack_id_folder"] = str(tmp_path / "ids")
    cfg["lost_frames_folder"] = str(tmp_path / "lost")
    cfg["records_folder"] = str(tmp_path / "records")
    cfg["min_free_disk_gb"] = 0
    cfg["_path"] = str(tmp_path / "widefield.yaml")
    cfg["calibration"]["file"] = str(tmp_path / "cal.yaml")
    cfg["optics_file"] = str(tmp_path / "optics.yaml")
    w = MainWindow(Engine(cfg))
    w.resize(1920, 1010)  # a maximised window on 1920 x 1080, less title and task bar
    w.show()

    def pump(s=0.3):
        t = time.time()
        while time.time() - t < s or w.engine.state == "starting":
            app.processEvents()
            time.sleep(0.003)
    w.pump = pump
    pump()
    yield w
    w.close()
    pump(0)


def test_all_settings_are_in_view_in_every_mode(window):
    w = window
    w.split_folders.setChecked(True)
    for mode in ("minimal_crosstalk", "simultaneous", "sequential"):
        for channels in ("separate", "single", "multiplexed"):
            w.mode.setCurrentIndex(w.mode.findData(mode))
            w.ch_mode.setCurrentIndex(w.ch_mode.findData(channels))
            w.pump()
            column = w.left_scroll
            assert column.verticalScrollBar().maximum() == 0, (mode, channels)
            assert column.widget().minimumSizeHint().width() <= column.viewport().width(), (mode, channels)


def test_a_refused_schedule_is_told_in_full(window):
    w = window
    w.enforce_fps.click()
    w.fps.setValue(5000)
    w._update_timing()
    w.pump()
    assert not w.rec_btn.isEnabled()
    assert w.left_scroll.verticalScrollBar().maximum() == 0
    from pyris.gui.theme import ElidedLabel
    shown = [x for x in w.timing_status.findChildren(ElidedLabel) if x.isVisible() and x.text() in w._sched.errors]
    assert shown and all(x.wordWrap() for x in shown)


def test_a_long_text_ends_in_an_ellipsis_with_the_whole_text_as_tooltip(window):
    from PySide6 import QtWidgets

    from pyris.gui.theme import ElidedLabel
    lab = ElidedLabel("a long text that does not fit in here")
    lab.resize(60, 20)
    lab.show()
    assert QtWidgets.QLabel.text(lab).endswith("…")
    assert lab.toolTip() == lab.text() == "a long text that does not fit in here"
    lab.resize(600, 20)
    assert QtWidgets.QLabel.text(lab) == lab.text() and lab.toolTip() == ""
    lab.close()


def test_page_list_shows_icons_and_can_show_names(window):
    from pyris.engine import profiles
    from pyris.gui.page_list import in_order, page_title
    PAGES = window.PAGES
    titles = [page_title(p) for p in in_order(PAGES)]
    assert titles[:7] == ["Imaging", "Electrophysiology", "Auxiliary recorder", "Sensory stimuli", "Stimulation", "Behaviour", "Training"]
    w = window
    w.elsewhere.clear()  # as if the devices of all pages were on this computer
    for page in w.PAGES:
        w.page_list.lock(page, "")
    items = [w.page_list.item(p) for p in w.page_list.order()]
    assert len(items) == len(PAGES) and not any(i.icon().isNull() for i in items)
    assert [i.text() for i in items] == [""] * len(PAGES) and [i.toolTip() for i in items] == titles
    narrow, before = w.page_list.width(), profiles.comparable(profiles.snapshot(w.cfg))
    w.page_list.button.click()
    w.pump()
    assert [i.text() for i in items] == titles and w.page_list.width() > 2 * narrow
    assert w.cfg["display"]["page_names"] is True
    assert profiles.comparable(profiles.snapshot(w.cfg)) == before
    w.show_page("Behaviour")
    w.page_list.button.click()
    assert w.pages.currentIndex() == 3 and w.cfg["display"]["page_names"] is False


def test_the_usual_order_is_that_of_the_modules_and_locked_ones_are_at_the_bottom(window):
    from PySide6 import QtCore, QtTest

    from pyris.gui.page_list import in_order
    w, left = window, QtCore.Qt.MouseButton.LeftButton
    w.elsewhere.clear()  # as if the devices of all pages were on this computer
    for page in w.PAGES:
        w.page_list.lock(page, "")
        w.page_list.hide_page(page, False, "elsewhere")
    usual = ["Acquire", "Ephys", "Record", "VR", "Stim", "Behaviour", "Training", "Playback", "Recordings", "Calibration", "Optics", "Quests",
             "Channels", "Devices", "Settings"]
    assert w.page_list.order() == usual == in_order(w.PAGES)
    w.show_page("Playback")
    w.page_list.lock("Stim", "It is on Aux")
    w.page_list.lock("Ephys", "Nobody has it")
    assert w.page_list.order() == [*(p for p in usual[:-3] if p not in ("Ephys", "Stim")), "Ephys", "Stim", "Channels", "Devices", "Settings"]
    assert w.pages.currentWidget() is w.playback and w.page_list.page_of(w.nav.currentItem()) == "Playback"  # it stays open
    w.page_list.item("Calibration").setHidden(True)
    w.page_list.lock("Stim", "")
    w.page_list.lock("Ephys", "")
    assert w.page_list.order() == usual and w.page_list.item("Calibration").isHidden()
    for page in usual:
        if page == "Calibration":
            continue
        QtTest.QTest.mouseClick(w.nav.viewport(), left, pos=w.nav.visualItemRect(w.page_list.item(page)).center())
        assert w.PAGES[w.pages.currentIndex()] == page


def test_pages_can_be_dragged_among_those_that_can_be_opened_and_the_profile_keeps_it(window):
    from PySide6 import QtCore, QtTest

    from pyris.engine import profiles
    from pyris.gui.page_list import PageList, in_order
    w, usual, left = window, in_order(window.PAGES), QtCore.Qt.MouseButton.LeftButton
    w.elsewhere.clear()  # as if the devices of all pages were on this computer
    for page in w.PAGES:
        w.page_list.lock(page, "It is on Aux" if page in ("Stim", "VR") else "")
        w.page_list.hide_page(page, False, "elsewhere")

    def drag(page, to):
        port, (start, end) = w.nav.viewport(), (w.nav.visualItemRect(w.page_list.item(p)).center() for p in (page, to))
        QtTest.QTest.mousePress(port, left, pos=start)
        for k in range(1, 9):
            QtTest.QTest.mouseMove(port, start + (end - start) * k / 8)
        w.pump(0.05)
        QtTest.QTest.mouseRelease(port, left, pos=end)
        w.pump(0.05)
    border = ["Channels", "Devices", "Settings"]
    free = [p for p in usual if p not in ("Stim", "VR", *border)]
    before = profiles.comparable(profiles.snapshot(w.cfg))
    drag("Playback", "Ephys")
    now = ["Acquire", "Playback", "Ephys", *(p for p in free if p not in ("Acquire", "Playback", "Ephys"))]
    assert w.page_list.order() == [*now, "VR", "Stim", *border]
    assert w.pages.currentWidget() is w.playback and w.nav.currentRow() == 1  # pressing the mouse opened it, and it stays open
    assert profiles.comparable(profiles.snapshot(w.cfg)) != before  # so the profile says that it can be updated
    drag("Acquire", "Stim")  # not below those that cannot be opened
    assert w.page_list.order() == [*now[1:], "Acquire", "VR", "Stim", *border]
    drag("VR", "Stim")  # these change places only among themselves
    assert w.page_list.order()[-5:] == ["Stim", "VR", *border] and w.page_list.order()[0] == "Playback"
    kept = list(w.cfg["display"]["page_order"])
    again = PageList(w.PAGES, w.PAGE_ICONS, True, kept)  # at the next start
    assert again.order() == kept and sorted(kept) == sorted(usual)
    for page in ("Stim", "VR"):
        w.page_list.lock(page, "")
        again.lock(page, "It is on Aux")
    assert w.page_list.order() == kept and again.order() == [p for p in kept if p not in ("Stim", "VR", *border)] + ["Stim", "VR", *border]
    w.page_list.usual_order()
    assert w.page_list.order() == usual and w.cfg["display"]["page_order"] == []
    w.page_list.item("Ephys").setHidden(True)
    w.page_list.move("Record", -1)  # over the hidden one as well
    assert w.page_list.order()[:3] == ["Record", "Acquire", "Ephys"]


def test_a_page_that_the_kept_order_does_not_know_stands_after_its_usual_neighbour():
    from pyris.gui.page_list import in_order
    pages = ("Acquire", "Ephys", "Stim", "Playback", "Settings")
    assert in_order(pages) == list(pages)
    assert in_order(pages, wanted=["Settings", "Playback", "Old", "Acquire", "Playback"]) == ["Playback", "Acquire", "Ephys", "Stim", "Settings"]


def test_contrast_strip_lies_under_the_image_and_its_handles_can_be_dragged(window):
    import numpy as np
    from PySide6 import QtCore, QtTest

    from pyris.engine.widfile import MAX_COUNTS
    w = window
    p = w.panels[0]
    frame = np.random.default_rng(0).integers(200, 900, (256, 256)).astype(np.uint16)
    p.show_frame(frame, (0, 0, 2048, 2048), 8)
    w.pump()
    assert p.hist_view.geometry().top() >= p.glw.geometry().bottom()
    strip, column = p.hist_view.geometry(), [
        g for g in (p.color_btn.geometry(), p.full_btn.geometry().united(p.zoom_btn.geometry()), p.auto.geometry())]
    assert strip.height() < 0.2 * p.glw.height()
    assert all(g.left() > strip.right() for g in column)
    assert len({(g.left(), g.width()) for g in column}) == 1  # one column
    assert column[0].top() == strip.top() and column[-1].bottom() == strip.bottom()
    # at the start: Auto contrast and the whole axis
    assert p.auto.isChecked() and not p.zoom_btn.isChecked() and p.levels()[1] < 1000
    assert p.hist.getHistogramRange()[1] > MAX_COUNTS
    p.full_btn.click()
    assert p._levels == (0.0, MAX_COUNTS)

    def at(counts):
        scene = p.hist.vb.mapViewToScene(QtCore.QPointF(counts, p.hist.vb.viewRect().center().y()))
        return p.hist_view.mapFromScene(scene)
    port, left = p.hist_view.viewport(), QtCore.Qt.MouseButton.LeftButton
    start, end = at(MAX_COUNTS), at(20000)
    QtTest.QTest.mouseMove(port, start)
    QtTest.QTest.mousePress(port, left, pos=start)
    for k in range(1, 11):
        QtTest.QTest.mouseMove(port, start + (end - start) * k / 10)
        w.pump(0.03)
    QtTest.QTest.mouseRelease(port, left, pos=end)
    w.pump()
    lo, hi = p._levels
    assert lo == 0 and abs(hi - 20000) < 800
    assert p.hist.getHistogramRange()[1] > MAX_COUNTS  # still the whole range
    p.zoom_btn.click()
    assert 20000 < p.hist.getHistogramRange()[1] < 30000  # around the chosen limits
    p.zoom_btn.click()
    assert p.hist.getHistogramRange()[1] > MAX_COUNTS
    p.auto.click()
    assert 190 < p._levels[0] < 250 and 850 < p._levels[1] < 910
    p.full_btn.click()
    assert p._levels == (0.0, MAX_COUNTS) and not p.auto.isChecked()


def noisy(rng, top):
    import numpy as np
    return rng.normal(top / 2, top / 8, (256, 256)).clip(0, 65535).astype(np.uint16)


def test_image_follows_auto_contrast_and_the_drawn_limits_only_large_changes(window):
    import numpy as np
    w, rng = window, np.random.default_rng(1)
    p, roi = w.panels[0], (0, 0, 2048, 2048)

    def show(frame):
        """No more frames after it, as in a paused playback: it still gets there."""
        p.show_frame(frame, roi, 8)
        seen = []
        for _ in range(300):
            seen.append((p.levels()[1], p.hist.getLevels()[1]))
            assert tuple(p.img.getLevels()) == p.levels()
            w.pump(0.02)
            if not p._settle.isActive():
                break
        return np.array(seen).T, np.percentile(frame[::4, ::4], 99.8)
    p.show_frame(noisy(rng, 10000), roi, 8)
    drawn, axis = p.hist.getLevels(), p.hist.getHistogramRange()
    assert drawn == p.levels()
    (image, _), goal = show(noisy(rng, 14000))  # less than 8 % of the axis
    assert abs(image[-1] - goal) < 0.05 * goal and p.hist.getLevels() == drawn
    (image, plot), goal = show(noisy(rng, 30000))
    assert abs(image[-1] - goal) < 0.05 * goal and abs(plot[-1] - goal) < 0.05 * goal
    assert np.all(np.diff(image) >= 0) and np.diff(image).max() < 0.5 * goal  # no jump
    assert p.hist.getHistogramRange() == axis
    p.zoom_btn.click()  # 8 % of the shorter axis is less
    drawn = p.hist.getLevels()
    assert drawn == p.levels()
    show(noisy(rng, 35000))
    assert p.hist.getLevels()[1] > drawn[1] + 1000


def test_dragging_a_limit_switches_auto_contrast_off_while_frames_come(window):
    import numpy as np
    from PySide6 import QtCore, QtTest
    w, rng = window, np.random.default_rng(2)
    p, roi = w.panels[0], (0, 0, 2048, 2048)
    p.show_frame(noisy(rng, 40000), roi, 8)
    w.pump()
    drawn = p.hist.getLevels()
    assert p.hist.region.brush.style() == QtCore.Qt.BrushStyle.NoBrush
    port, left = p.hist_view.viewport(), QtCore.Qt.MouseButton.LeftButton

    def at(counts):
        return p.hist_view.mapFromScene(p.hist.vb.mapViewToScene(QtCore.QPointF(counts, 0.5)))
    start, end = at(drawn[1]), at(50000)
    QtTest.QTest.mouseMove(port, start)
    lower = p.levels()[0]  # if the first move begins the drag already
    QtTest.QTest.mousePress(port, left, pos=start)
    for k in range(1, 11):
        QtTest.QTest.mouseMove(port, start + (end - start) * k / 10)
        if p.auto.isChecked():
            lower = p.levels()[0]  # of the image when the drag began
        p.show_frame(noisy(rng, 10000), roi, 8)
        w.pump(0.03)
    QtTest.QTest.mouseRelease(port, left, pos=end)
    for _ in range(5):
        p.show_frame(noisy(rng, 10000), roi, 8)
        w.pump(0.03)
    assert not p.auto.isChecked() and abs(p.levels()[1] - 50000) < 1500
    assert abs(p.levels()[0] - lower) < 1500 and p.hist.getLevels() == p.levels() == tuple(p.img.getLevels())


def test_gamma_handle_bends_the_curve_and_the_colours_follow(window):
    import numpy as np
    from PySide6 import QtCore, QtTest
    w = window
    p = w.panels[0]
    ramp = np.linspace(0, 65535, 256 * 256).reshape(256, 256).astype(np.uint16)
    p.set_color("grey")
    p.full_range()
    p.show_frame(ramp, (0, 0, 2048, 2048), 8)
    w.pump()

    def shown():
        p.img.render()
        q = p.img.qimage.convertToFormat(p.img.qimage.Format.Format_RGB32)
        return q.pixelColor(q.width() // 2, q.height() // 2).green()  # half of the white level
    straight = shown()
    port, left = p.hist_view.viewport(), QtCore.Qt.MouseButton.LeftButton
    start = p.hist_view.mapFromScene(p.curve.mapToScene(p.curve.handle()))
    levels = p._levels
    QtTest.QTest.mouseMove(port, start)
    w.pump(0.05)
    QtTest.QTest.mousePress(port, left, pos=start)
    for k in range(1, 11):
        QtTest.QTest.mouseMove(port, start - QtCore.QPoint(0, k))
        w.pump(0.03)
    QtTest.QTest.mouseRelease(port, left, pos=start - QtCore.QPoint(0, 10))
    w.pump()
    g = p.curve.gamma
    assert 0.2 < g < 0.8 and p._levels == levels  # black and white stay
    assert shown() > straight + 20
    assert p.hist.getLookupTable(ramp)[2048][1] == p.hist.cmap.getLookupTable(0, 1, 1024)[
        int(np.rint((2048 / 4095) ** g * 1023))][1]
    p.full_btn.click()
    assert p.curve.gamma == g  # only the double click straightens it
    p.curve.changed.emit(1.0)
    assert shown() == straight


def test_image_has_all_colours_and_the_bar_only_a_few_stops(window):
    import numpy as np
    import pyqtgraph as pg
    from pyris.gui import theme
    p = window.panels[0]
    for name in ("magma", "grey", "#33cc66"):
        p.set_color(name)
        whole = pg.GradientEditorItem()
        whole.setColorMap(theme.colormap(name))  # a stop for every colour
        lut = p.hist.getLookupTable(np.zeros((4, 4), np.uint16))
        for table, levels in ((whole.getLookupTable(256), 1), (p.hist.gradient.getLookupTable(256), 4)):
            assert np.abs(lut[:, :3].astype(int) - table[:, :3]).max() <= levels
        assert len(p.hist.gradient.ticks) <= 17
        p.show_frame(np.zeros((64, 64), np.uint16), (0, 0, 64, 64), 1)
        p.img.render()
        assert p.img.qimage.format() == p.img.qimage.Format.Format_Indexed8  # the quick way to draw it


def test_an_own_colour_is_typed_as_a_hex_code_in_the_list_of_colours(window):
    from PySide6 import QtCore
    from PySide6.QtTest import QTest
    w = window
    p, other = w.panels
    before, menu, edit = other.color, p.color_btn.menu(), p.hex_edit

    def enter(code):
        menu.popup(QtCore.QPoint(0, 0))
        assert not edit.property("state")
        w.pump(0.05)
        shown = edit.text()
        edit.clear()
        QTest.keyClicks(edit, code)
        QTest.keyClick(edit, QtCore.Qt.Key.Key_Return)
        open_still = menu.isVisible()
        assert (edit.property("state") == "error") == open_still
        menu.close()
        return shown, open_still
    assert enter("#FF8800") == ("", False)  # nothing in it for a colour of the list; closed after Enter
    assert p.color == "#ff8800" and other.color == before
    assert w.cfg["display"]["channel_colors"][p.channel] == "#ff8800"  # kept
    assert tuple(p.hist.gradient.colorMap().map(1.0)[:3]) == (255, 136, 0)
    assert enter("0af") == ("#ff8800", False) and p.color == "#00aaff"  # short, and without #
    assert enter("#12") == ("#00aaff", True) and p.color == "#00aaff"  # not a whole code: the list stays open
    assert enter("")[1] and enter("")[1]  # the mark of the last time is gone when the list opens
    assert enter("#12zz34") == ("#00aaff", True) and p.color == "#00aaff"  # letters that do not belong in it are not taken


def test_dff_images_have_their_own_limits(window):
    import numpy as np
    p = window.panels[0]
    counts = np.full((64, 64), 1000, np.uint16)
    p.full_range()
    p.show_frame(counts, (0, 0, 64, 64), 1)
    p._set_levels(500.0, 2000.0)
    p.show_frame(np.ones((64, 64), np.float32), (0, 0, 64, 64), 1)
    assert p._levels == (0.9, 1.1) and p.full_btn.text() == "0.9 to 1.1"
    p.auto.click()
    p.show_frame(counts, (0, 0, 64, 64), 1)
    assert p._levels == (500.0, 2000.0) and not p.auto.isChecked() and p.full_btn.text() == "Full range"


def test_playback_starts_with_the_dff_traces(window):
    page = window.playback
    assert page.show_kind.currentText() == "ΔF/F" and page.show_kind.currentData() == ("dff",)


def test_the_compressed_copy_is_only_mentioned_when_it_is_on(window):
    """It is switched on in Settings."""
    w = window
    st = w.cfg["storage"]
    assert not st["online_compression"] and w.compression_note.isHidden()
    st["online_compression"] = True
    w._storage_settings_changed()
    assert not w.compression_note.isHidden() and "Compressed copy" in w.compression_note.text()
    w._params()  # the Acquire page does not change it
    assert st["online_compression"]
    st["online_compression"] = False
    w._storage_settings_changed()
    assert w.compression_note.isHidden()


def test_light_has_the_colour_of_its_wavelength(window):
    from PySide6 import QtWidgets

    from pyris.engine.optics import wavelength_color
    w = window
    w.cfg["leds"][0]["center_nm"], w.cfg["leds"][1]["center_nm"] = 595, 0
    w._update_timing()

    def colors():
        return {i.brush().color().name().upper() for i in w.diag.getPlotItem().items if isinstance(i, QtWidgets.QGraphicsRectItem)}
    from pyris.gui import theme
    assert colors() == {wavelength_color(595), theme.current().text2.upper()}  # not known: grey
    w.cfg["leds"][1]["center_nm"] = 470
    w.show_page("Optics")
    w.pump()
    explorer = w.optics.explorer
    for key in ("led:0", "dye:GCaMP6s / 6f (Ca-bound)"):
        explorer.show_key(key)
    shown = {name: color for name, _, color in explorer._visible}
    assert shown["GCaMP6s / 6f (Ca-bound) em"] == wavelength_color(515) and shown["GCaMP6s / 6f (Ca-bound) ex"] == wavelength_color(497)
    assert shown["LED 470 at the sample"] == wavelength_color(595)  # as set above, not as it is called
