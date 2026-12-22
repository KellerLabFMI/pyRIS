"""The settings of the Acquire page are all in view, without scrolling, on a 1080p screen."""

import os
import time

import pytest


@pytest.fixture
def window(tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6 import QtWidgets

    from labstyle import apply_plot_style, apply_style
    from wfacq.engine.config import load_config
    from wfacq.engine.engine import Engine
    from wfacq.gui.main_window import MainWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    apply_plot_style()
    cfg = load_config(str(tmp_path / "none.yaml"))
    cfg["save_folder"] = str(tmp_path)
    cfg["stack_id_file"] = str(tmp_path / "id.txt")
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
    for mode in ("minimal_crosstalk", "simultaneous"):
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
    from wfacq.gui.theme import ElidedLabel
    shown = [x for x in w.timing_status.findChildren(ElidedLabel) if x.isVisible() and x.text() in w._sched.errors]
    assert shown and all(x.wordWrap() for x in shown)


def test_a_long_text_ends_in_an_ellipsis_with_the_whole_text_as_tooltip(window):
    from PyQt6 import QtWidgets

    from wfacq.gui.theme import ElidedLabel
    lab = ElidedLabel("a long text that does not fit in here")
    lab.resize(60, 20)
    lab.show()
    assert QtWidgets.QLabel.text(lab).endswith("…")
    assert lab.toolTip() == lab.text() == "a long text that does not fit in here"
    lab.resize(600, 20)
    assert QtWidgets.QLabel.text(lab) == lab.text() and lab.toolTip() == ""
    lab.close()


def test_page_list_shows_icons_and_can_show_names(window):
    from wfacq.engine import profiles
    from wfacq.gui.main_window import PAGES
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
