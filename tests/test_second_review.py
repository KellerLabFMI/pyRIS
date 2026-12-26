"""Regression tests for the faults found in the review of 2026-12-23, of both kinds of setup."""

import copy
import json
import multiprocessing
import os
import sys
import time
import types

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pyris.engine import savefile
from pyris.engine.config import check_save_folder, save_overrides, save_session
from pyris.engine.playback import Region, find_recordings
from pyris.engine.twophoton.scan import snap_roi
from pyris.engine.twophoton.settings import TWOPHOTON
from pyris.engine.twophoton.stage import StageMap
from test_acquire_layout import window  # noqa: F401
from test_twophoton_power import ready
from test_twophoton_tour import engine, light, place, until  # noqa: F401


# ---------------------------------------------------------------- files
def busy_for(monkeypatch, times):
    """As on Windows while another program has the file open."""
    real, left = os.replace, [times]

    def replace(a, b):
        if left[0]:
            left[0] -= 1
            raise PermissionError(13, "in use", str(b))
        real(a, b)
    monkeypatch.setattr(savefile.os, "replace", replace)


def test_a_file_in_use_for_a_moment_is_written_all_the_same(tmp_path, monkeypatch):
    m = StageMap(tmp_path / "stage.yaml")
    m.save()
    busy_for(monkeypatch, 3)
    m.add({"x": 1.0, "y": 2.0, "z_fine": 3.0, "z_coarse": 0.0, "rotation": 0.0}, "here")
    assert [p.name for p in StageMap.load(tmp_path / "stage.yaml").locations] == ["here"]
    busy_for(monkeypatch, 1000)
    before = (tmp_path / "stage.yaml").read_bytes()
    with pytest.raises(PermissionError):
        savefile.write_text(tmp_path / "stage.yaml", "new")
    assert (tmp_path / "stage.yaml").read_bytes() == before


def test_settings_are_replaced_as_a_whole(tmp_path, monkeypatch):
    cfg = {"_path": str(tmp_path / "rig.yaml"), "save_folder": "a", "session_info": {"mouse_id": "M1"}}
    save_session(cfg)
    save_overrides(cfg, {"display": {"x": 1}})
    files = {p: p.read_bytes() for p in tmp_path.glob("*.yaml")}
    assert {p.name for p in files} == {"session.yaml", "settings.yaml"} == {p.name for p in tmp_path.iterdir()}
    monkeypatch.setattr(savefile.os, "replace", lambda *a: (_ for _ in ()).throw(OSError("the program ends here")))
    for write in (lambda: save_session({**cfg, "save_folder": "b"}), lambda: save_overrides(cfg, {"display": {"x": 2}})):
        with pytest.raises(OSError):
            write()
    assert files == {p: p.read_bytes() for p in files}


@pytest.mark.parametrize("folder", ("", "  "))
def test_no_save_folder_is_refused(folder):
    with pytest.raises(ValueError, match="save folder"):  # it would be the folder of the program
        check_save_folder({"save_folder": folder})


def test_a_file_that_is_deleted_while_the_folder_is_listed(tmp_path, monkeypatch):
    for name in ("S1_ch525.bin", "S2_ch525.bin"):
        (tmp_path / name).write_bytes(b"")
    real = os.scandir

    class Gone:
        def __init__(self, e):
            self.name = e.name

        def stat(self):
            raise FileNotFoundError(self.name)
    monkeypatch.setattr("pyris.engine.playback.os.scandir", lambda f: [Gone(e) if e.name.startswith("S1") else e for e in real(f)])
    assert [r["base"] for r in find_recordings(tmp_path)] == ["S2"]


# ---------------------------------------------------------------- images
@pytest.mark.parametrize("region", (Region("R", "rect", 10, 5, width=20, height=10), Region("R", "circle", 10, 5, radius=30),
                                    Region.polygon("R", [(0, 0), (20, 0), (20, 10), (0, 10)])))
def test_only_images_with_a_time_stamp_lose_its_pixels(region):
    assert region.mask(40, 40, 0)[2][0, :20].all()
    assert not region.mask(40, 40, 14)[2][0, :14].any() and region.mask(40, 40, 14)[2][0, 14:20].all()


def test_the_region_holds_all_that_was_drawn():
    scan = {**copy.deepcopy(TWOPHOTON)["scan"], "roi_step": 2, "min_pixels": 64, "min_lines": 64}
    x, y, w, h = snap_roi((101, 101, 100, 100), scan)
    assert (x, y) == (100, 100) and x + w >= 201 and y + h >= 201 and w % 2 == h % 2 == 0
    assert snap_roi((x, y, w, h), scan) == (x, y, w, h)
    assert sum(snap_roi((700.5, 0, 100, 64), scan)[::2]) == scan["pixels"]


# ---------------------------------------------------------------- two-photon: light
def test_light_during_a_series_of_locations(engine):  # noqa: F811
    e = engine
    light(e)
    until(e, lambda: e.links["power"].state.get("percent") == 15)
    a, b = place(e, 300, 0, 150, duration_s=0.3, power=[10.0, 10.0]), place(e, -300, 0, 150, duration_s=0.3, power=[12.0, 12.0])
    slow, real = [0.4], e.links["power"].driver.set_percent

    def set_percent(p):
        if p == 15:
            time.sleep(slow[0])  # a rotation stage takes its time
        real(p)
    e.links["power"].driver.set_percent = set_percent
    e.tour.start([a, b])
    for refused in (lambda: e.set_power(5), lambda: e.set_gain(0, 5), lambda: e.set_wavelength(900)):
        with pytest.raises(RuntimeError, match="Moving to"):
            refused()
    until(e, lambda: e.state == "recording")
    with pytest.raises(RuntimeError):
        e.set_wavelength(900)
    until(e, lambda: e.tour.ending)
    with pytest.raises(RuntimeError, match="back"):  # the values of before are not there yet
        e.start_recording()
    e.wait_idle(60)
    assert e.tour.error == "" and e.links["power"].driver.percent == 15
    e.set_power(16)


def test_the_limit_holds_for_the_power_that_is_set_already(engine):  # noqa: F811
    e = engine
    light(e)
    until(e, lambda: e.links["power"].state.get("percent") == 15)
    e.cfg["power"].update(mw_at_full={930: 1000.0}, max_power_mw=75)  # 150 mW at the 15 % that are set
    for start in (e.start_live, e.start_recording):
        with pytest.raises(ValueError, match="75 mW"):
            start()
    assert e.state == "idle"
    e.set_power(5)
    until(e, lambda: e.links["power"].state["percent"] == 5)
    e.start_live()
    e.stop()
    e.wait_idle(20)


def test_the_first_step_of_the_power_is_small_while_nothing_is_known(engine):  # noqa: F811
    e, m = engine, engine.sample_power
    ready(e, from_percent=50, step_percent=25, sensor_max_mw=100)
    assert any("20 %" in p for p in m.problems())
    with pytest.raises(ValueError, match="20 %"):
        m.start()
    e.cfg["power_meter"].update(from_percent=0, step_percent=20)
    assert m.problems() == []
    e.cfg["power_meter"].update(from_percent=20, step_percent=60)
    m.connect()
    until(e, lambda: m.connected)
    m.start()
    until(e, lambda: not m.busy)  # 80 % would be 144 mW, which one step already says
    assert e.links["power"].driver.percent == 15 and "at least two steps" in m.error and "Ended before 80 %" in m.error
    assert [p["percent"] for p in m.points] == [20]
    e.cfg["_power_curves"] = {930.0: [[0, 0], [100, 180]]}
    e.cfg["power_meter"].update(from_percent=50, step_percent=25)
    assert m.problems() == []


# ---------------------------------------------------------------- windows
def test_unexpected_errors_are_shown_in_the_window(window, monkeypatch):  # noqa: F811
    import threading

    from pyris.gui.base_window import tell_unexpected_errors
    printed = []
    monkeypatch.setattr(sys, "excepthook", lambda *a: printed.append(a[1]))
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    tell_unexpected_errors()

    def wrong():
        raise ZeroDivisionError("a slip")
    for _ in range(3):
        try:
            wrong()
        except ZeroDivisionError:
            sys.excepthook(*sys.exc_info())
    t = threading.Thread(target=wrong)
    t.start()
    t.join()
    window.pump()
    assert len(printed) == 4
    told = [text for _t, level, text in window.engine.log if "a slip" in text]
    assert len(told) == 1 and "test_second_review.py" in told[0]  # not again and again
    assert "a slip" in window.problem_text() and not window.problems.isHidden()


def test_record_from_live(window):  # noqa: F811
    w = window
    w.engine.session = {"mouse_id": "M1"}
    w.duration.setValue(1.0)
    w.exp.setValue(50)  # ms. Two simulated cameras at 100 full frames per second need more than the 2 cores of GitHub's computer
    w.pump()
    w.live_btn.click()
    end = time.time() + 20
    while w.engine.state != "live":
        assert time.time() < end
        w.pump(0.05)
    w.pump(0.5)
    assert w.rec_btn.isEnabled() and not w.live_btn.isEnabled()
    w.rec_btn.click()
    while w.engine.state != "recording":
        assert time.time() < end, w.engine.log
        w.pump(0.05)
    while w.engine.state != "idle":
        assert time.time() < end + 30
        w.pump(0.05)
    assert len(w.engine.recordings) == 1


def test_what_is_wrong_in_the_filter_table_stays_on_screen(window):  # noqa: F811
    from labstyle import StatusDot
    from pyris.gui.theme import Status
    o = window.optics
    window.nav.setCurrentRow(window.PAGES.index("Optics"))
    window.pump()

    def words():
        return [s.text() if hasattr(s, "text") else "" for s in o.report.findChildren(Status)] + [
            x.text() for x in o.report.findChildren(StatusDot) if hasattr(x, "text")]
    names = [c["name"] for c in o.scope["components"]]
    o.table.item(1, 0).setText(names[0])
    window.pump()
    assert [c["name"] for c in o.scope["components"]] == names  # two of one name would be the same filter in every light path
    assert any("another filter" in t for t in words()), words()
    o.table.item(0, 3).setText("much")
    assert any("row 1" in t for t in words()), words()


def test_no_nan_and_no_wrong_file_in_the_stimulation_plan(window, tmp_path, monkeypatch):  # noqa: F811
    from PySide6 import QtWidgets
    o = window.opto
    o.add_target("point", 100, 100)
    o._add_event()
    col = [o.et.horizontalHeaderItem(c).text() for c in range(o.et.columnCount())].index("power_mw")
    before = o.plan.events[0].power_mw
    o.et.item(0, col).setText("nan")
    assert o.plan.events[0].power_mw == before
    file = tmp_path / "other.yaml"
    file.write_text(json.dumps({"targets": [{"no": 1}]}), encoding="utf-8")
    monkeypatch.setattr(QtWidgets.QFileDialog, "getOpenFileName", lambda *a, **k: (str(file), ""))
    o._load()
    assert len(o.plan.targets) == 1 and len(o.plan.events) == 1


def test_a_session_that_cannot_be_kept_is_told(window, monkeypatch):  # noqa: F811
    s = window.session
    monkeypatch.setattr(window.engine, "save_settings", lambda: (_ for _ in ()).throw(OSError("disk full")))
    window.cfg["display"]["session_details"] = True
    window.mouse.id.setText("M-7")
    s.project.setText("a project")
    window.cfg["storage"]["save_details"] = True
    s.save()
    assert window.engine.session["mouse_id"] == "M-7" and window.engine.session["project"] == "a project" and "disk full" in s.current.text()
    monkeypatch.undo()


def test_nan_power_is_refused():
    from pyris.engine.opto import OptoPlan, OptoTarget, StimEvent, expand
    from test_review_fixes import CFG, _cal
    plan = OptoPlan(targets=[OptoTarget("A", "point", 1024, 1024)], events=[StimEvent(0.2, ["A"], power_mw=float("nan"))])
    assert expand(plan, _cal(), 1e5, CFG["galvo"], CFG["laser"], duration_s=1)[1]
    assert np.isnan(plan.events[0].power_mw)


def test_the_text_of_the_calibration_dialog_is_short_and_the_rest_can_be_read():
    from PySide6 import QtWidgets

    from labstyle import apply_style
    from pyris.gui.twophoton.opto_page import CalibrationDialog
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    d = CalibrationDialog(copy.deepcopy(TWOPHOTON))
    d.show()
    app.processEvents()
    assert d.about.height() >= d.about.heightForWidth(d.about.width()) >= 2 * d.about.fontMetrics().height() - 2
    assert "Not on tissue" in d.about.toolTip()
    d.close()


def _put_and_end(q):
    from pyris.engine.workers import _empty
    for _ in range(3000):
        q.put(np.zeros(64))
    _empty([None, q])


def test_the_board_process_ends_with_triggers_that_nobody_read():
    """It waited for the simulated camera, for 5 s when the program closed."""
    ctx = multiprocessing.get_context("spawn")
    q = ctx.Queue()
    p = ctx.Process(target=_put_and_end, args=(q,), daemon=True)
    p.start()
    p.join(30)
    ended = p.exitcode
    if p.is_alive():
        p.terminate()
    assert ended == 0


@pytest.mark.parametrize("kind", ["widefield", "two-photon"])
def test_looking_at_the_optics_makes_no_file(tmp_path, kind):
    from PySide6 import QtWidgets

    from pyris.engine.config import load_config
    from pyris.gui.optics_tab import OpticsTab
    from pyris.gui.twophoton.optics_page import OpticsPage
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    cfg = load_config("rigs/rig2-wf-1c/rig.yaml" if kind == "widefield" else "rigs/rig2-2p/rig.yaml")
    file = tmp_path / "optics.yaml"
    cfg.update(optics_file=str(file), _profile=None)
    engine = types.SimpleNamespace(cfg=cfg, has_opto=False, channels=cfg.get("detectors", []), shutters=dict)
    t = (OpticsTab if kind == "widefield" else OpticsPage)(engine)
    app.processEvents()
    assert not file.exists()
    t._copy_scope()
    assert file.exists() and "copy" in file.read_text(encoding="utf-8")
