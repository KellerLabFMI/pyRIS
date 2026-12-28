"""Regression tests for the faults that the review of all code of 2026-12-27 found in the windows."""

import copy
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6 import QtCore, QtTest, QtWidgets
from test_acquire_layout import window  # noqa: F401
from test_behaviour_window import make as make_behaviour  # noqa: F401
from test_brain_window import window as with_map  # noqa: F401
from test_ephys import make  # noqa: F401
from test_ephys_window import make as make_ephys  # noqa: F401
from test_fiber_window import window as fiber  # noqa: F401
from test_fret_frap_windows import start  # noqa: F401
from test_human import NAMES, page, scan  # noqa: F401
from test_human import opened as opened_file
from test_units_cameras import four  # noqa: F401


def pump(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QtWidgets.QApplication.processEvents()
        time.sleep(0.003)


# ---------------------------------------------------------------- Stop
def test_stop_holds_a_record_that_waits_for_the_end_of_live(window):  # noqa: F811
    window.starter.record = lambda *a: False
    begun = []
    window.engine.start_recording = lambda *a, **k: begun.append(1)
    window._live()
    window.pump(0.5)
    window._record(asked=True)
    assert window._record_pending
    while window.engine.state != "idle":
        window.pump(0.01)
    window.pump(0.1)  # Live has ended, the recording has not begun
    window.stop_btn.click()
    window.pump(0.6)
    assert not begun and window._record_pending is None


def test_a_record_during_live_still_begins(window):  # noqa: F811
    begun = []
    window._record = lambda **k: begun.append(k)
    window._record_pending = {"asked": True, "stack": None}
    window.pump(1.0)
    assert begun == [{"asked": True, "stack": None}]


def test_stop_holds_a_live_view_that_begins_again_with_another_region(window):  # noqa: F811
    e = window.engine

    def until(state):
        end = time.monotonic() + 20
        while e.state != state:
            assert time.monotonic() < end, e.state
            window.pump(0.01)
    window._live()
    until("live")
    window._full_frame()
    window._stop()
    until("idle")
    window.pump(0.6)
    assert e.state == "idle"
    window._live()
    until("live")
    window._full_frame()
    until("idle")
    until("live")  # without Stop it goes on


def test_stop_in_the_overview_holds_what_waits(four):  # noqa: F811
    w, _ = four
    begun = []
    for x in w.wins.values():
        x._record_pending = {"asked": True}
        x._record = lambda **k: begun.append(1)
    w._stop()
    pump(0.6)
    assert not begun and all(x._record_pending is None for x in w.wins.values())


def test_stop_holds_the_scan_and_forgets_the_accepted_protocol(fiber):  # noqa: F811
    w = fiber
    begun = []
    w._after_live, w._live_after_scan, w._accepted = lambda: begun.append(1), True, True
    w._stop()
    w.pump(0.2)
    assert not begun and w._after_live is None and not w._live_after_scan and not w._accepted


# ---------------------------------------------------------------- settings
def test_settings_that_nobody_touched_stay_as_they_are(tmp_path):
    from pyris.gui.settings_page import LIVE, SettingsPage, _Field
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    a = {"fine": 1.23456, "far": 500.0, "way": "other", "words": "x"}
    cfg = {"a": a, "hardware": {}, "rig": {}, "_path": str(tmp_path / "rig.yaml")}
    fields = [_Field(("a", "fine"), "Fine", "float", decimals=2), _Field(("a", "far"), "Far", "float", hi=100), _Field(("a", "words"), "Words"),
              _Field(("a", "way"), "Way", "choice", [("one", "One"), ("two", "Two")])]
    w = SettingsPage(SimpleNamespace(cfg=cfg, state="idle"), sections=[("Things", ("a",), LIVE, fields)])
    assert w.fields["Things"][3].widget.currentIndex() == -1 and "other" in w.fields["Things"][3].widget.placeholderText()
    w.fields["Things"][2].widget.setText("y")
    w.apply()
    assert cfg["a"] == {"fine": 1.23456, "far": 500.0, "way": "other", "words": "y"}, w.msg.text()
    w.fields["Things"][0].widget.setValue(2.5)
    w.fields["Things"][3].widget.setCurrentIndex(0)
    w.apply()
    assert cfg["a"] == {"fine": 2.5, "far": 500.0, "way": "one", "words": "y"}
    w.deleteLater()


def test_the_word_in_the_file_names_can_be_typed(make_behaviour):  # noqa: F811
    w = make_behaviour()
    w.word_edit.setText("ey")
    pump(0.5)
    assert w.word_edit.text() == "ey"
    w.word_edit.setText("eyeR")
    w._ending_changed()
    pump(0.2)
    assert w.cfg["save"]["ending"] == "eyeR" == w.word_edit.text()


def test_a_trigger_channel_is_followed_or_asked_for(make_ephys):  # noqa: F811
    w = make_ephys(started_by="here")
    p = w.pages.widget(2)
    box = p.boxes["vm"] if "vm" in p.boxes else next(b for k, b in p.boxes.items() if k != "trigger")
    row = next(r for r in range(p.table.rowCount()) if p.table.item(r, 0).text() == box.currentText())
    p.table.item(row, 0).setText("Another name")
    assert box.currentText() == "Another name"
    p.table.removeRow(row)
    p._names()
    assert box.currentIndex() == -1
    p.apply()
    assert "not in the table any more" in p.msg.text() and "_pending" not in w.cfg


def test_the_usual_channels_keep_what_was_chosen_by_its_name(make_ephys):  # noqa: F811
    from pyris.engine.ephys.settings import ELECTRODES
    w = make_ephys(ELECTRODES, started_by="here")
    p, box = w.pages.widget(2), w.pages.widget(2).boxes["trigger"]
    names = [p.table.item(r, 0).text() for r in range(p.table.rowCount())]
    box.setCurrentText(names[1])
    new = [{"name": n, "input": f"ai{k}", "units": "mV"} for k, n in enumerate(reversed(names))]  # as many, in another order
    w.engine.about["channels"] = new
    p._usual()
    assert box.currentText() == names[1] and p.table.rowCount() == len(names)
    p.table.item(0, 0).setText("Another name")  # the signals work again
    assert "Another name" in [box.itemText(k) for k in range(box.count())]


def test_a_second_spectrum_with_the_same_file_name_keeps_the_first(tmp_path):
    from pyris.gui.optics_tab import OpticsTab
    folder, new = tmp_path / "spectra", tmp_path / "new" / "dye.csv"
    folder.mkdir()
    new.parent.mkdir()
    (folder / "dye.csv").write_text("first")
    new.write_text("second")
    tab = SimpleNamespace(optics={"imported_spectra": [{"name": "First", "file": "config/spectra/dye.csv"}]})
    assert OpticsTab._place_for(tab, folder, new, "Second").name == "dye_2.csv"
    assert OpticsTab._place_for(tab, folder, new, "First").name == "dye.csv"  # a better one for the same dye
    new.write_text("first")
    assert OpticsTab._place_for(tab, folder, new, "Second").name == "dye.csv"


def test_a_measured_dichroic_gets_an_edge_again(window):  # noqa: F811
    t = window.optics
    t.scope["components"].append({"name": "Mine", "type": "dichroic", "measured": [[500, 0.1], [600, 0.9]], "t_max": 1.0, "od": 6.0})
    t._fill_table()
    r = t.table.rowCount() - 1
    t.table.item(r, 3).setText("0.8")
    c = t.scope["components"][-1]
    assert c["t_max"] == 0.8 and len(c["measured"]) == 2 and "edge" not in c
    t.table.cellWidget(r, 1).setCurrentText("dichroic")
    c = t.scope["components"][-1]
    assert c["type"] == "dichroic" and c["edge"] == 500.0 and "measured" not in c


def test_a_target_keeps_a_name_of_its_own(window):  # noqa: F811
    from pyris.engine.opto import OptoTarget, StimEvent
    o = window.opto
    o.plan.targets[:] = [OptoTarget("A", x=10, y=10), OptoTarget("B", x=50, y=50)]
    o.plan.events[:] = [StimEvent(start_s=0.0, targets=["B"])]
    o.refresh()
    for wrong in ("A", ""):
        o.tt.item(1, 0).setText(wrong)
        assert [t.name for t in o.plan.targets] == ["A", "B"] and o.plan.events[0].targets == ["B"]
    o.tt.item(1, 0).setText("C")
    assert o.plan.targets[1].name == "C" and o.plan.events[0].targets == ["C"]


def test_a_power_that_is_no_number_is_refused():
    from pyris.engine.fiber.protocol import Condition, Protocol, check_protocol
    p = Protocol(name="p", conditions=[Condition(1, "Left", float("nan"))])
    assert any("power must be above 0" in x.text for x in check_protocol(p, {1: "Left"}, 10.0))


# ---------------------------------------------------------------- words and lists
def test_the_log_stays_where_the_user_reads():
    from pyris.gui.log_panel import LogPanel
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    engine = SimpleNamespace(log=[("12:00:00", "info", f"line {k}") for k in range(300)])
    p = LogPanel(engine)
    p.resize(300, 200)
    p.show()
    p.refresh()
    bar = p.view.verticalScrollBar()
    assert bar.value() == bar.maximum() > 0
    bar.setValue(10)
    engine.log.append(("12:00:01", "info", "news"))
    p.refresh()
    assert bar.value() == 10
    bar.setValue(bar.maximum())
    engine.log.append(("12:00:02", "info", "more"))
    p.refresh()
    assert bar.value() == bar.maximum()
    p.deleteLater()


def test_a_dialog_left_with_escape_ends_its_work(tmp_path):
    from pyris.gui.nwb_check import CheckWindow
    from pyris.gui.report_window import ReportWindow
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    w = CheckWindow(None, {"nwb": True}, tmp_path / "none.nwb")
    w.show()
    stopped = []
    w.check = SimpleNamespace(done=False, stop=lambda: stopped.append(1), look=lambda: [], compared=[], total=1)
    w.timer.start()
    QtTest.QTest.keyClick(w, QtCore.Qt.Key.Key_Escape)
    assert stopped and not w.timer.isActive()
    w._may_delete("")  # after an earlier check
    w.start()  # the file cannot be read
    assert "cannot be read" in w.status.text() and not w.delete.isEnabled()
    w.deleteLater()
    r = ReportWindow(messages=["x"])
    r.show()
    assert r.timer.isActive()
    timer = r.timer
    QtTest.QTest.keyClick(r, QtCore.Qt.Key.Key_Escape)
    assert not timer.isActive()


def test_brain_areas_left_with_escape_look_at_nothing_any_more(with_map):  # noqa: F811
    w = with_map[0] if isinstance(with_map, tuple) else with_map
    w._show_brain()
    b = w.brain_window
    assert b.isVisible() and b.timer.isActive()
    QtTest.QTest.keyClick(b, QtCore.Qt.Key.Key_Escape)
    assert not b.isVisible() and not b.timer.isActive()
    w._show_brain()
    assert b.isVisible() and b.timer.isActive()


# ---------------------------------------------------------------- recordings of people
def test_the_brain_is_read_again_if_it_was_left_while_it_was_read(scan, page):  # noqa: F811
    opened_file(page, scan / "sub-01_task-tap_bold.nii.gz")
    page.human_brain_btn.click()
    w = page.brain_window
    w._stop()
    assert w.mesh is None
    page.human_brain_btn.click()
    page.until(lambda: w.mesh is not None)


def test_the_map_of_the_eeg_outside_its_time(scan, page):  # noqa: F811
    opened_file(page, scan / "sub-01_task-tap_eeg.vhdr")
    page.eeg_btn.click()
    w = page.eeg_window
    page.until(lambda: w._band is not None and w._shown_time is not None)
    w._map_at = 1.0
    w.page = SimpleNamespace(now=lambda: w.eeg.offset_s - 30.0)
    w._draw_map()
    said = w.map.words.text()
    band = w._band
    w.worker.ask = lambda *a: None
    w._loaded(w.eeg, w.slow, w.rate, set())
    w.page = page
    assert "no samples" in said and band is not None and w._band is None


def test_following_body_parts_can_be_stopped(scan, page):  # noqa: F811
    opened_file(page, scan / "sub-01_task-tap_bold.nii.gz")
    page.files.more_btn.click()
    w = page.together_window
    begun = threading.Event()

    def call(wait):
        begun.set()
        while True:
            wait()
            time.sleep(0.01)
    w.worker.ask("follow", "Following the body parts", call)
    page.until(lambda: begun.is_set() and w.status.busy())
    w.working.stopped.emit()
    pump(0.5)
    assert w.status.text() == "Stopped." and not w.status.busy()


# ---------------------------------------------------------------- traces, scripts
def test_signals_of_other_sources_begin_anew():
    from pyris.gui import ephys_traces
    cls = next(c for c in vars(ephys_traces).values() if isinstance(c, type) and "_use" in vars(c) and "_wanted" in vars(c))
    closed = []
    nothing = SimpleNamespace(set_groups=lambda *a: None, choose=lambda *a: None, clear=lambda: None, setCurrentIndex=lambda *a: None, findData=lambda *a: 0,
                              addItem=lambda *a: None)
    fake = SimpleNamespace(readers=[SimpleNamespace(close=lambda: closed.append(1))], data={(0, 1): "of another source"}, scales={(0, 1): (0, 1)}, waits=None,
                           channel=nothing, other=nothing, images={}, state={"other": ""}, _wanted=list, _use_filters=lambda: None)
    cls._use(fake, [])
    assert closed and not fake.data and not fake.scales


def test_a_script_is_not_tried_without_samples():
    from pyris.gui.triggers import script_window
    cls = next(c for c in vars(script_window).values() if isinstance(c, type) and "_show_tried" in vars(c))
    said = []
    fake = SimpleNamespace(_trying=False, names=("Lick",), recorded=["Lick"], edit=SimpleNamespace(toPlainText=lambda: "def trigger(Lick):\n    return Lick[-1] > 1\n"),
                           fields=SimpleNamespace(stim=SimpleNamespace(reads=lambda s: True), t={"source": "aux"}), last=SimpleNamespace(value=lambda: 10.0),
                           _latest=lambda uses, s: (0, np.empty((0, len(uses)))), tried=SimpleNamespace(set=lambda *a: said.append(a)), try_btn=None)
    cls.try_it(fake)
    assert not fake._trying and "No samples yet" in said[0][1]


# ---------------------------------------------------------------- two-photon
def test_the_background_of_another_channel_does_not_stay(monkeypatch):
    from pyris.gui.twophoton import frap_window
    cls = next(c for c in vars(frap_window).values() if isinstance(c, type) and "_zero_of" in vars(c))
    monkeypatch.setattr(frap_window.fret, "of_recording", lambda rec: ("GCaMP", "tdTomato", SimpleNamespace(zero=(120.0, 80.0))))
    chosen, value = [0], [0.0]
    zero = SimpleNamespace(setValue=lambda v: value.__setitem__(0, v), value=lambda: value[0])
    fake = SimpleNamespace(rec=SimpleNamespace(movies=[SimpleNamespace(suffix=s) for s in ("GCaMP", "other")]), channel=SimpleNamespace(currentData=lambda: chosen[0]),
                           zero=zero, zero_known=False, _again=lambda: None)
    cls._zero_of(fake)
    assert value == [120.0] and fake.zero_known
    chosen[0] = 1
    cls._zero_of(fake)
    assert value == [0] and not fake.zero_known
    value[0] = 33.0  # by hand
    cls._zero_of(fake)
    assert value == [33.0]


def test_the_box_for_no_animal_holds_for_one_measurement(start):  # noqa: F811
    w, e, wait = start()[:3]
    p = w.sample_power
    p.power.start = lambda note: setattr(p.power, "busy", "Measuring")
    p.there.setChecked(True)
    p._measure()
    assert not p.there.isChecked()
    p.power.busy = ""
    w.stop_btn.setEnabled(True)
    w._tick()
    assert w.stop_btn.isEnabled()  # also while nothing runs, as in the other windows: it switches the lasers for stimulation off


def test_the_files_of_a_3d_view_stay_while_they_are_saved(tmp_path):
    from pyris.engine.twophoton.reconstruct import Reconstruction
    job, go = Reconstruction(), threading.Event()
    job._folder = folder = tmp_path / "3d"
    folder.mkdir()
    (folder / "images.npz").write_text("x")
    saving = threading.Thread(target=go.wait, daemon=True)
    saving.start()
    job.close(saving)
    time.sleep(0.3)
    assert (folder / "images.npz").exists() and job.folder is None
    go.set()
    end = time.monotonic() + 10
    while folder.exists():
        assert time.monotonic() < end
        time.sleep(0.05)


def test_an_image_that_fails_does_not_end_the_headset(monkeypatch):
    from pyris.gui.quests import vr as part
    cls = next(c for c in vars(part).values() if isinstance(c, type) and "_bring" in vars(c))
    monkeypatch.setattr(part.vr, "can_show", lambda q: True)
    monkeypatch.setattr(part.vr, "can_be_solid", lambda q: False)
    monkeypatch.setattr(part.vr, "piece", lambda *a: [][1])
    off = SimpleNamespace(isChecked=lambda: False)
    fake = SimpleNamespace(page=SimpleNamespace(board=SimpleNamespace(switches=SimpleNamespace(sharp=off, flat=off, short_z=off))), rebuild=off, _made=[], _making=False,
                           _play=None, _how=(), _piece=None, _error="", _words=(), _solid=None, _rebuilt=None, _key="")
    play = SimpleNamespace(q=None)
    cls._bring(fake, play)
    end = time.monotonic() + 5
    while not fake._made:
        assert time.monotonic() < end
        time.sleep(0.01)
    cls._bring(fake, play)
    assert not fake._making and "cannot be shown" in fake._error


# ---------------------------------------------------------------- numbers
def test_numbers_have_to_be_finite():
    from pyris.gui.twophoton.tour_panel import TourPanel
    from pyris.gui.vr.window import Conditions
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    for wrong in ("nan", "inf", "1 to inf"):
        with pytest.raises(ValueError, match="enter a number"):
            TourPanel._numbers(wrong, 2, "Pulses")
    settings = {"conditions": [{"direction_deg": 0, "volts": 1.0}]}
    before = copy.deepcopy(settings)
    t = Conditions(settings, ("direction_deg", "volts"))
    for wrong in ("nan", "inf"):
        t.item(0, 1).setText(wrong)
        assert settings == before and t.item(0, 1).text() == "1"
    t.deleteLater()
