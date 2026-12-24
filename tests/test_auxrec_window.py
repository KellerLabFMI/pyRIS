"""The window of the auxiliary recorder, with simulated devices."""

import copy
import time

import pytest

from pyris.engine.auxrec.engine import AuxRecEngine
from pyris.engine.auxrec.settings import AUXREC


@pytest.fixture
def window(tmp_path):
    from PySide6 import QtWidgets

    from pyris.gui.auxrec.window import AuxRecWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    cfg = copy.deepcopy(AUXREC)
    cfg.update(save_folder=str(tmp_path / "data"), test_stack_id_folder=str(tmp_path / "ids"), min_free_disk_gb=0,
               _path=str(tmp_path / "rig.yaml"))
    cfg["simulation"].update(first_s=1.5, high_s=6.0, period_s=12.0, speed=4.0)
    w = AuxRecWindow(AuxRecEngine(cfg))
    w.show()

    def until(done, seconds=15):
        end = time.monotonic() + seconds
        while not done():
            assert time.monotonic() < end, "took too long"
            app.processEvents()
            time.sleep(0.003)
    w.until = until
    yield w
    w._may_close = True
    w.close()
    w.deleteLater()
    app.processEvents()


def test_it_listens_by_itself_and_says_whether_it_saves(window):
    w = window
    w.until(lambda: w.state_shown() == ("idle", "Listening, not saving"))
    assert not w.listen_btn.isEnabled() and w.stop_btn.isEnabled()
    w.until(lambda: w.state_shown() == ("active", "Recording") and w.rec_name.text() == "S1-T1" and w.rec_name.ids() == [1])
    before = w.engine.saved_s
    w.until(lambda: w.engine.saved_s > before)
    w.until(lambda: w.table.rowCount() == 1)
    assert w.table.text(0, "name") == "S1-T1" and w.table.text(0, "duration") == "00:08.0" and w.table.text(0, "status") == "Saved"
    assert w.problem_text() == ""


def test_stop_asks_first_and_a_problem_stays_on_screen(window, monkeypatch):
    from PySide6 import QtWidgets
    w = window
    w.until(lambda: w.engine.state == "recording")
    answer = ["Go on recording"]
    monkeypatch.setattr(QtWidgets.QMessageBox, "exec", lambda box: 0)
    monkeypatch.setattr(QtWidgets.QMessageBox, "clickedButton",
                        lambda box: next(b for b in box.buttons() if b.text() == answer[0]))
    w._stop()
    assert w.engine.state == "recording"
    answer[0] = "End recording"
    w._stop()
    w.until(lambda: w.engine.recordings and w.state_shown()[1] == "Not listening")
    w.until(lambda: "before the signal went low" in w.problem_text())


def test_channels_are_kept_for_the_next_start(window, tmp_path):
    from pyris.engine.config import load_config
    from pyris.gui.auxrec.window import PAGES
    (tmp_path / "rig.yaml").write_text("rig: {engine: auxrec}\n")
    w = window
    page = w.pages.widget(PAGES.index("Channels"))
    page._add()
    page.apply()
    assert "no name" in page.msg.text()
    page.table.item(2, 0).setText("Lick")
    page.table.item(2, 1).setText("ai5")
    page.trigger.setCurrentText("Lick")
    page.apply()
    assert "Restart" in page.msg.text()
    w.pre_s.setValue(2.5)
    w.engine.save_settings()  # as when the window is closed: must not bring the old trigger back
    cfg = load_config(tmp_path / "rig.yaml")
    assert [c["name"] for c in cfg["channels"]] == ["shutter", "Running", "Lick"] and cfg["trigger"]["channel"] == "Lick"
    assert cfg["recorder"] == {"pre_s": 2.5, "post_s": 1.0}
    assert len(w.cfg["channels"]) == 2  # the running program keeps what it opened


def test_the_trigger_channel_is_called_start_trigger_in_and_keeps_its_name_in_the_file(window):
    w = window
    w.until(lambda: w.trigger_state.text().endswith((": high", ": low")))
    assert w.trigger_state.text().startswith("pyRIS start trigger in: ")
    assert w.cfg["trigger"]["channel"] == "shutter"  # the lab's analysis looks for it


def test_signals_go_on_in_a_window_of_their_own(window):
    w = window
    w.until(lambda: w.engine.state != "idle" and w.lines[0][1].xData is not None)
    signals = w.graphs
    while not hasattr(signals, "part_key"):
        signals = signals.parentWidget()

    def drawn():
        before = w.lines[0][1].yData
        w.until(lambda: w.lines[0][1].yData is not before)
    for part in (w.record_page, signals):
        w.detach.take_out(part)
        w.nav.setCurrentRow(1)  # another page is open in the main window
        assert part.isVisible() and part.window() is not w
        drawn()
        w.detach.put_back(part)
        assert not part.isVisible() and part.window() is w
    w.detach.take_out(w.record_page)
    called = []
    w.detach.to_front = called.append
    w.nav.setCurrentRow(0)
    assert called == [w.record_page]


def test_the_line_under_the_save_folder_says_if_it_cannot_be_used(window, tmp_path):
    w = window
    w.until(lambda: "GB free" in w.folder_free.text())
    (tmp_path / "file").write_text("x")
    w.folder_edit.setText(str(tmp_path / "file" / "in it"))
    w._folder_changed()
    w.until(lambda: "cannot be" in w.folder_free.text())
    w.folder_edit.setText("")
    w._folder_changed()
    w.until(lambda: w.folder_free.text() == "Enter a save folder.")
