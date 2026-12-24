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
    from pyris.gui.main_window import PAGES
    w = window
    items = [w.nav.item(i) for i in range(w.nav.count())]
    assert len(items) == len(PAGES) and not any(i.icon().isNull() for i in items)
    assert [i.text() for i in items] == [""] * len(PAGES) and [i.toolTip() for i in items] == list(PAGES)
    narrow, before = w.page_list.width(), profiles.comparable(profiles.snapshot(w.cfg))
    w.page_list.button.click()
    w.pump()
    assert [i.text() for i in items] == list(PAGES) and w.page_list.width() > 2 * narrow
    assert w.cfg["display"]["page_names"] is True
    assert profiles.comparable(profiles.snapshot(w.cfg)) == before
    w.nav.setCurrentRow(3)
    w.page_list.button.click()
    assert w.pages.currentIndex() == 3 and w.cfg["display"]["page_names"] is False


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
    strip, column = p.hist_view.geometry(), [b.geometry() for b in (p.color_btn, p.full_btn, p.auto)]
    assert strip.height() < 0.2 * p.glw.height()
    assert all(g.left() > strip.right() for g in column)
    assert len({(g.left(), g.width()) for g in column}) == 1  # one column
    assert column[0].top() == strip.top() and column[-1].bottom() == strip.bottom()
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
    assert p.hist.getHistogramRange()[1] < 30000  # zoomed to the chosen limits
    p.auto.click()
    assert 190 < p._levels[0] < 250 and 850 < p._levels[1] < 910
    p.full_btn.click()
    assert p._levels == (0.0, MAX_COUNTS) and not p.auto.isChecked()


def test_gamma_handle_bends_the_curve_and_the_colours_follow(window):
    import numpy as np
    from PySide6 import QtCore, QtTest
    w = window
    p = w.panels[0]
    ramp = np.linspace(0, 65535, 256 * 256).reshape(256, 256).astype(np.uint16)
    p.set_color("grey")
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
    assert p.hist.getLookupTable(ramp)[2048][1] == p.hist.gradient.getLookupTable(1024)[
        int(np.rint((2048 / 4095) ** g * 1023))][1]
    p.full_btn.click()
    assert p.curve.gamma == g  # only the double click straightens it
    p.curve.changed.emit(1.0)
    assert shown() == straight


def test_dff_images_have_their_own_limits(window):
    import numpy as np
    p = window.panels[0]
    counts = np.full((64, 64), 1000, np.uint16)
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
