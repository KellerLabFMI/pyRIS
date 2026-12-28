"""The windows of the Data viewer for recordings of people: the EEG window, the files shown together, and the thread that calculates for them."""

import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6 import QtCore, QtWidgets
from test_human import LATE, NAMES, ON, RATE, opened, page, scan, write_pose  # noqa: F401: some are fixtures

from pyris.engine.human import eeg, pose, together
from pyris.gui.human.work import Worker


# ------------------------------------------------------------------ the thread
def answers(w, n=1):
    got, end = [], time.monotonic() + 10
    while len(got) < n:
        assert time.monotonic() < end
        got += w.take()
        time.sleep(0.005)
    return got


@pytest.fixture
def worker():
    w = Worker(lambda: w.recording)
    w.recording = False
    yield w
    w.close()


def test_nothing_is_calculated_while_something_is_recorded(worker):
    worker.recording = True
    worker.ask("a", "words", lambda wait: 1)
    time.sleep(0.4)
    assert worker.take() == [] and worker.doing == "words"
    worker.recording = False
    assert answers(worker) == [("a", 1, "")] and worker.doing == ""
    # and what is under way holds too
    at, go = threading.Event(), threading.Event()

    def long(wait):
        at.set()
        go.wait(10)
        wait()
        return 2
    worker.ask("a", "words", long)
    assert at.wait(10)
    worker.recording = True
    go.set()
    time.sleep(0.3)
    assert worker.take() == []
    worker.recording = False
    assert answers(worker) == [("a", 2, "")]


def test_only_the_newest_wish_counts_and_errors_are_told(worker):
    at, go, done = threading.Event(), threading.Event(), []

    def old(wait):
        at.set()
        go.wait(10)
        wait()
        done.append("old")

    def fails(error):
        def call(wait):
            raise error
        return call
    worker.ask("a", "old", old)
    assert at.wait(10)
    worker.ask("a", "new", lambda wait: "new")
    worker.ask("b", "bad", fails(ValueError("not that")))
    worker.ask("c", "worse", fails(KeyError("x")))
    worker.ask("d", "no words", fails(MemoryError()))
    go.set()
    assert answers(worker, 4) == [("a", "new", ""), ("b", None, "not that"), ("c", None, "KeyError 'x'"), ("d", None, "MemoryError")] and not done
    at.clear(), go.clear()
    worker.ask("a", "old", old)
    assert at.wait(10)
    worker.ask("c", "waits", lambda wait: done.append("waited"))
    worker.stop()
    go.set()
    worker.ask("b", "next", lambda wait: 5)
    assert answers(worker) == [("b", 5, "")] and not done


# ------------------------------------------------------------------ the EEG
def eeg_window(page, scan):  # noqa: F811
    opened(page, scan / "sub-01_task-tap_eeg.vhdr")
    page.eeg_btn.click()
    w = page.eeg_window
    page.until(lambda: w._band is not None and w._shown_time is not None and not w.worker.doing)
    return w


def test_the_spectrum_and_the_bands_of_the_eeg(scan, page):  # noqa: F811
    w = eeg_window(page, scan)
    assert w.bad == {"O1"} and w.status._said[0] == "warning" and any(w.list.item(k).text() == "O1, looks bad" for k in range(w.list.count()))
    w.list.clearSelection()
    w.list.item(NAMES.index("O1")).setSelected(True)

    def strongest():
        lines = w.spectrum.getPlotItem().listDataItems()
        return lines and float(lines[0].xData[lines[0].yData.argmax()])
    page.until(lambda: strongest() == pytest.approx(10, abs=0.6))
    assert w.over_time.getPlotItem().vb.viewRange()[1] == pytest.approx([0, 45], abs=0.5)
    # the ready bands and an own one
    before = w._band
    w.band.setCurrentIndex(w.band.findText("Beta", QtCore.Qt.MatchFlag.MatchStartsWith))
    page.until(lambda: w._band is not before)
    assert (w.low.value(), w.high.value()) == eeg.BANDS["Beta"] and w._band.mean(0).max() < 0.5 * before.mean(0).max()
    w.low.setValue(9)
    assert w.band.currentText() == "Own"
    w.high.setValue(11)
    page.until(lambda: w._band.mean(0).max() > 0.5 * before.mean(0).max())
    # a band that cannot be is told, and the one before stays
    band = w._band
    w.low.setValue(40)
    page.until(lambda: w.status._said[0] == "error")
    assert w._band is band


def test_the_map_of_the_time_in_view(scan, page):  # noqa: F811
    w = eeg_window(page, scan)
    assert "the whole recording" in w.map.words.text()
    page._go_time(60.0)
    page.until(lambda: "2 s around 60.0 s" in w.map.words.text())
    assert w.cursor.value() == pytest.approx(page.now())
    w.what.setCurrentIndex(w.what.findData("voltage"))
    assert "Voltage at 60.00 s" in w.map.words.text()
    k = round((page.now() - w.eeg.offset_s) * RATE)
    x = w.eeg.data()[:, w.map_channels]
    most = np.abs(x[k] - x[k - 125:k + 125].mean(0)).max()
    assert f"most {most:.3g} µV" in w.map.words.text()
    # a click on the power over time goes there
    vb = w.over_time.getPlotItem().vb
    at = vb.mapViewToScene(QtCore.QPointF(100.0, 20.0))
    w._clicked(SimpleNamespace(button=lambda: QtCore.Qt.MouseButton.LeftButton, scenePos=lambda: at))
    assert page.now() == pytest.approx(100.0, abs=0.6)
    page.until(lambda: "Voltage at 100" in w.map.words.text() or "Voltage at 99" in w.map.words.text())
    w.map.set_electrodes({"Cz": (0, 0, 90)})
    assert "fewer than 4 electrodes" in w.map.words.text() and not w.map.view.isVisibleTo(w.map)
    w.close()
    assert not w.timer.isActive()


def test_the_map_is_of_the_same_moment_beside_the_images(scan, page):  # noqa: F811
    """There the EEG began before the first volume, and its own time is another one."""
    opened(page, scan / "sub-01_task-tap_bold.nii.gz")
    page.eeg_btn.click()
    w = page.eeg_window
    page.until(lambda: w._band is not None and not w.worker.doing)
    w.what.setCurrentIndex(w.what.findData("voltage"))
    page._go_time(60.0)
    page.until(lambda: "Voltage at 60.00 s" in w.map.words.text())
    k = round((page.now() + LATE) * RATE)
    x = w.eeg.data()[:, w.map_channels]
    assert f"most {np.abs(x[k] - x[k - 125:k + 125].mean(0)).max():.3g} µV" in w.map.words.text()


def test_a_band_that_cannot_be_kept_is_told(scan, page, monkeypatch):  # noqa: F811
    w = eeg_window(page, scan)

    def full(*_):
        raise OSError("disk full")
    monkeypatch.setattr(together, "keep", full)
    w.put_btn.click()
    assert "could not be kept: disk full" in w.status._said[1]


# ------------------------------------------------------------------ files together
def shown(w, page):  # noqa: F811
    w.show_btn.click()
    page.until(lambda: not w.status.busy() and page.ephys.sources and page.ephys.sources is not w._then)


def test_the_eeg_is_put_to_the_images_in_each_way(scan, page):  # noqa: F811
    opened(page, scan / "sub-01_task-tap_bold.nii.gz")
    page.files.more_btn.click()
    w = page.together_window

    def offset():
        return page.ephys.sources[0].offset_s
    assert offset() == pytest.approx(-LATE, abs=0.01) and not w.moment.isVisibleTo(w) and w.marker.isVisibleTo(w)
    w.how.setCurrentIndex(w.how.findData("event"))
    w.marker.setCurrentIndex(w.marker.findText("S  1", QtCore.Qt.MatchFlag.MatchEndsWith))
    w.at.setValue(50.0)
    shown(w, page)
    assert offset() == pytest.approx(50.0 - LATE - ON[0], abs=0.01) and w.moment.isVisibleTo(w) and not w.own.parentWidget().isVisibleTo(w)
    w.how.setCurrentIndex(w.how.findData("hand"))
    assert not w.marker.isVisibleTo(w)
    w.own.setValue(2.0)
    page._go_time(12.0)
    w.now_btn.click()
    at = w.at.value()
    assert at == pytest.approx(page.now(), abs=1e-3) and at > 10
    shown(w, page)
    assert offset() == pytest.approx(at - 2.0, abs=0.01) and w.at.value() == pytest.approx(at)
    assert w.files[0]["scanner"] is False


def test_files_are_added_and_following_is_asked_for(scan, page, tmp_path, monkeypatch):  # noqa: F811
    opened(page, scan / "sub-01_task-tap_bold.nii.gz")
    page.files.more_btn.click()
    w = page.together_window
    write_pose(tmp_path / "walkDLC_net.csv")
    monkeypatch.setattr(QtWidgets.QFileDialog, "getOpenFileNames", lambda *a, **k: ([str(tmp_path / "walkDLC_net.csv")], ""))
    w.add_btn.click()
    page.until(lambda: len(w.files) == 2 and not w.status.busy())
    n = len(w.files)
    w.add([str(tmp_path / "walkDLC_net.csv")])  # it is there already
    page.until(lambda: not w.status.busy())
    assert len(w.files) == n and w.fps.isVisibleTo(w) and not w.follow_btn.isVisibleTo(w)
    # a video: the network is asked for once
    (tmp_path / "walk.mp4").write_bytes(b"no video")
    w.files.append({"path": str(tmp_path / "walk.mp4"), "how": "hand", "at_s": 0.0})
    w._list(2)
    assert w.follow_btn.isVisibleTo(w) and w.movie is w.files[2]
    (tmp_path / "net.onnx").write_bytes(b"net")
    asked, called = [], []

    def ask_open(*a, **k):
        asked.append(a[1])
        return str(tmp_path / "net.onnx"), ""
    monkeypatch.setattr(QtWidgets.QFileDialog, "getOpenFileName", ask_open)
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", lambda self, words, start, kinds: (start, ""))

    def follow(video, out, network, tell, wait):
        called.append((video, out, network))
        tell(0.5)
        raise ValueError("no person in it")
    monkeypatch.setattr(pose, "follow", follow)
    for _ in range(2):
        w.follow_btn.click()
        page.until(lambda: "no person in it" in w.status._said[1] and not w.worker.doing)
        w.status.set("idle", "")
    assert len(asked) == 1 and called == [(str(tmp_path / "walk.mp4"), str(tmp_path / f"walk{pose.MADE}.csv"), str(tmp_path / "net.onnx"))] * 2
    assert page.engine.cfg["human"]["network"] == str(tmp_path / "net.onnx") and [f["path"] for f in w.files][2] == str(tmp_path / "walk.mp4")

    def full(*_):
        raise OSError("disk full")
    monkeypatch.setattr(together, "keep", full)
    w.show_btn.click()
    assert "could not be kept: disk full" in w.status._said[1]


def test_the_window_closes_with_another_recording(scan, page):  # noqa: F811
    opened(page, scan / "sub-01_task-tap_bold.nii.gz")
    page.files.more_btn.click()
    page.human_brain_btn.click()
    files, brain = page.together_window, page.brain_window
    assert files.isVisible() and brain.isVisible()
    opened(page, scan / "sub-01_task-tap_eeg.vhdr")
    page.until(lambda: not files.isVisible() and not brain.isVisible())
