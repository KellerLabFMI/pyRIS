"""Take the pictures of the program again, as it is now.

    uv run python tools/screenshots.py [output folder] [--parts name,name]

Run it after every visible change of the GUI. It uses the real window with simulated devices, in the
folder data/_screenshots (removed at the end): no device, no setting of this PC and no recording is touched.
All pictures go to data/screenshots, which is not in git; those that the README or a page in docs shows also to docs/screenshots.
Takes about 8 minutes; --parts makes only some of the pictures (see PARTS), in a folder of its own, so that two runs can
go side by side. QT_SCALE_FACTOR=2 gives pictures with twice as many pixels.
"""

import argparse
import dataclasses
import datetime
import getpass
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")

import numpy as np
import yaml
from PySide6 import QtCore, QtGui, QtWidgets

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "data" / "_screenshots"
SIZE = (1920, 1010)  # a maximised window on a 1080p screen
REGION = [420, 470, 1200, 1108]
LEFT, NO = QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.MouseButton.NoButton
EVENT = QtCore.QEvent.Type


def pump(seconds: float) -> None:
    end = time.time() + seconds
    while time.time() < end:
        QtWidgets.QApplication.processEvents()
        time.sleep(0.003)


def until(done, what: str, timeout_s: float = 60) -> None:
    end = time.time() + timeout_s
    while not done():
        if time.time() > end:
            raise TimeoutError(what)
        pump(0.05)


def copy_ephys_setups() -> None:
    """The page ephys opens copies of the ephys setups: the last settings beside the real ones stay as they are."""
    from pyris.engine.config import shipped
    from pyris.engine.ephys import host
    known = {}
    for name, rig in host.setups().items():
        path = WORK / "ephys_setups" / name / "rig.yaml"
        if rig.path != path:
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(shipped(rig.path), path)
        known[name] = dataclasses.replace(rig, path=path)
    host.setups = lambda: known


class Mouse:
    """Real mouse events on an image, in image pixels."""

    def __init__(self, panel):
        self.panel = panel

    def _send(self, kind, p, button, buttons):
        view = self.panel.glw.viewport()
        pos = self.panel.glw.mapFromScene(self.panel.vb.mapViewToScene(QtCore.QPointF(*p)))
        QtWidgets.QApplication.sendEvent(view, QtGui.QMouseEvent(
            kind, QtCore.QPointF(pos), QtCore.QPointF(view.mapToGlobal(pos)), button, buttons,
            QtCore.Qt.KeyboardModifier.NoModifier))
        pump(0.03)

    def move(self, p):
        self._send(EVENT.MouseMove, p, NO, NO)

    def click(self, p):
        self.move(p)
        self._send(EVENT.MouseButtonPress, p, LEFT, LEFT)
        self._send(EVENT.MouseButtonRelease, p, LEFT, NO)

    def double(self, p):
        self.click(p)
        self._send(EVENT.MouseButtonDblClick, p, LEFT, LEFT)
        self._send(EVENT.MouseButtonRelease, p, LEFT, NO)
        pump(0.6)

    def drag(self, a, b):
        self.move(a)
        self._send(EVENT.MouseButtonPress, a, LEFT, LEFT)
        for f in np.linspace(0.1, 1, 8):
            self._send(EVENT.MouseMove, (a[0] + f * (b[0] - a[0]), a[1] + f * (b[1] - a[1])), NO, LEFT)
        self._send(EVENT.MouseButtonRelease, b, LEFT, NO)
        pump(0.2)


class Program:
    """One start of the program, with its own folder and simulated devices."""

    def __init__(self, work: Path, shots: Path, change=lambda rig: None):
        from pyris.engine.config import load_config
        from pyris.engine.engine import Engine
        from pyris.gui.main_window import MainWindow
        self.work, self.shots = work, shots
        work.mkdir(parents=True)
        self.folder = work.relative_to(ROOT).as_posix()  # seen in the pictures, so without the path to it
        rig = yaml.safe_load((ROOT / "keller-lab-setups" / "rigs" / work.name / "rig.yaml").read_text(encoding="utf-8"))
        rig.update(save_folder=self.folder, test_stack_id_folder=f"{self.folder}/ids", records_folder=f"{self.folder}/records",
                   optics_file=f"{self.folder}/optics.yaml", min_free_disk_gb=1)
        rig.setdefault("calibration", {})["file"] = f"{self.folder}/calibration.yaml"
        rig["acquisition"]["roi"] = list(REGION)
        change(rig)
        (work / "rig.yaml").write_text(yaml.safe_dump(rig), encoding="utf-8")
        copy_ephys_setups()
        cfg = load_config(work / "rig.yaml")
        cfg["_simulate"] = True  # as with the box in the start dialog: no hardware is used
        self.cfg, self.engine = cfg, Engine(cfg)
        self.w = MainWindow(self.engine)
        self.w.resize(*SIZE)
        self.w.show()
        until(lambda: self.engine.state != "starting", "the devices")
        self.w.mouse.id.setText("M-0412")
        self.auto_contrast(self.w.panels + ([self.w.opto.image] if self.w.opto else []))
        self.w.nav.setFocus()
        pump(0.5)

    @staticmethod
    def auto_contrast(panels) -> None:
        for p in panels:
            if not p.auto.isChecked():
                p.auto.click()
        pump(0.3)

    def shot(self, name: str, widget=None) -> None:
        pump(0.4)
        if not (widget or self.w).grab().save(str(self.shots / f"{name}.png")):
            raise OSError(f"{name}.png was not written")
        print("  ", name, flush=True)

    def page(self, name: str, wait: float = 0.6) -> None:
        self.w.show_page(name)
        pump(wait)

    def idle(self) -> None:
        until(lambda: self.engine.state == "idle", "the end of the run", 120)
        pump(0.6)

    def live(self, seconds: float = 2.5) -> None:
        self.w.live_btn.click()
        until(lambda: self.engine.state == "live", "live view")
        pump(seconds)

    def stop_live(self) -> None:
        self.w._stop()
        self.idle()

    def record(self, duration_s: float, wait: float) -> None:
        self.w.duration.setValue(duration_s)
        self.w._update_timing()
        until(self.w.rec_btn.isEnabled, "the devices")  # it waits for the ephys, too
        self.w.rec_btn.click()
        until(lambda: self.engine.state == "recording", "the recording")
        pump(wait)

    def recorded(self) -> None:
        self.idle()
        until(lambda: all(g.engine.state == "live" for g in self.w.guests if hasattr(g, "connecting")), "the end of the recording of the electrodes")
        if self.engine.last_result["problems"]:
            raise RuntimeError(self.engine.last_result["problems"])

    def choose(self, box, data) -> None:
        box.setCurrentIndex(box.findData(data))
        pump(0.5)

    def close(self) -> None:
        self.cfg.pop("_profile", None)
        self.w.close()
        pump(0.3)


def acquire(p: Program) -> None:
    from pyris.gui import main_window
    w = p.w
    p.live(3)
    p.shot("acquire_live")
    w.page_list.button.click()
    pump(0.6)
    p.shot("page_list_names", w.page_list)
    w.page_list.button.click()
    p.stop_live()

    # the whole sensor, then a region drawn on it
    w._full_frame()
    p.live()
    p.shot("color_full")
    w.draw_btn.click()
    pump(0.3)
    roi = w.panels[0].draw_roi
    roi.setPos([1100, 624])
    roi.setSize([600, 800])
    w.draw_btn.click()
    pump(3)
    p.shot("color_roi_live")
    p.stop_live()
    w.duration.setValue(5)
    colors = {a.text(): a for a in w.panels[1].color_btn.menu().actions()}
    colors["Magenta"].trigger()
    p.record(5, 2.5)
    p.shot("color_rec")
    p.recorded()
    p.page("Playback", 2.5)
    w.playback._go(20)
    p.auto_contrast(w.playback.panels)
    p.shot("color_playback")
    p.page("Acquire")
    colors["Red"].trigger()
    p.cfg["acquisition"]["roi"] = list(REGION)
    w._update_timing()

    # recording, with the gamma handle pulled up, and the question before a stop
    for panel in w.panels:
        panel.set_gamma(0.6)
    p.record(12, 4)
    p.shot("acquire_rec")
    for panel in w.panels:
        panel.set_gamma(1.0)
    real = main_window.StopDialog.exec

    def look(dialog):
        dialog.show()
        p.shot("stop_dialog", dialog)
        dialog.hide()
        return QtWidgets.QDialog.DialogCode.Rejected
    main_window.StopDialog.exec = look
    w._stop()
    main_window.StopDialog.exec = real
    p.page("Playback")
    p.shot("playback_waiting")
    p.recorded()


def brain_areas(p: Program) -> None:
    """The map on the whole sensor. Without the outlines, which are not public."""
    w = p.w
    region, w.cfg["acquisition"]["roi"] = w.cfg["acquisition"]["roi"], None
    w._update_timing()
    p.live(2)
    w._show_brain()
    b = w.brain_window
    b.map_note.hide()
    until(lambda: b.shot is not None, "an image")
    b.sides.setCurrentIndex(b.sides.findData(False))
    b.mark_btn.click()
    b._put(1024 + 1620j, 1036 + 800j)
    b._show()
    pump(0.3)
    b.use.click()
    b.status.set("", "")
    if not b.image.auto.isChecked():
        b.image.auto.click()
    p.shot("brain_areas", b)
    p.stop_live()
    b.remove.click()
    b.close()
    w.cfg["acquisition"]["roi"] = region
    w._update_timing()


def playback(p: Program) -> None:
    page = p.w.playback
    until(lambda: page._rec is not None and page._rec.movies[0].n > 300, "the 12 s recording", 20)
    pump(1)
    p.auto_contrast(page.panels)
    a, b = (Mouse(panel) for panel in page.panels)

    def traces(step):
        until(lambda: all(t is not None and not t.missing(step) for t in
                          (p.engine.player.trace(k, r) for k in range(len(page.panels)) for r in page.regions)),
              "the traces")
        pump(0.5)
    page.shape_btns["rect"].click()
    a.drag((350, 350), (500, 450))
    a.drag((700, 700), (900, 850))
    page.shape_btns["circle"].click()
    b.drag((780, 420), (780, 500))
    b.drag((300, 800), (360, 800))
    page.shape_btns["circle"].click()
    traces(page._step)
    p.shot("playback_1percent")
    page.keep.setCurrentIndex(0)  # every frame
    traces(1)
    page._go(130)
    page._select(1)
    p.shot("playback")
    page.show_images.setCurrentIndex(page.show_images.findText("ΔF/F"))
    until(lambda: page.panels[0].kind == "dff" and page.player.median_progress() is None, "the median image")
    p.shot("playback_dff")
    page.show_images.setCurrentIndex(0)
    while page.regions:
        page._select(0)
        page._delete_region()
        pump(0.2)

    page.shape_btns["polygon"].click()
    corners = [(300, 250), (520, 220), (600, 420), (430, 380), (330, 520)]
    for c in corners[:4]:
        a.click(c)
    a.move((380, 480))
    p.shot("playback_polygon_drawing")
    a.double(corners[4])
    for c in ((700, 600), (1000, 640)):
        b.click(c)
    b.double((850, 900))
    page.shape_btns["rect"].click()
    a.drag((150, 800), (300, 950))
    page.shape_btns["rect"].click()
    traces(1)
    page._select(0)
    p.shot("playback_polygon")


def opto_pages(p: Program) -> None:
    w = p.w
    p.page("Stim")
    p.w.stim.select("opto")
    w.opto.live_btn.click()
    pump(3)
    w._start_placing("circle")
    w.opto.image.clicked.emit(900.0, 950.0)
    w._start_placing("point")
    w.opto.image.clicked.emit(1300.0, 800.0)
    w.opto.tt.selectRow(0)
    p.shot("opto")
    w.opto.live_btn.click()
    p.idle()
    p.engine.opto_plan.targets.clear()
    p.page("Calibration")
    p.engine.set_target_mode(True)
    p.engine.run_calibration()
    p.idle()
    p.engine.set_target_mode(False)
    p.shot("calibration")


def other_pages(p: Program) -> None:
    w = p.w
    p.page("Optics")
    for i, name in enumerate(("optics", "lightpath", "ray_diagram", "spectrum_explorer")):
        w.optics.show_view(i)
        p.shot(name)
    fpbase(p)
    p.page("Recordings")
    p.shot("recordings")

    p.page("Devices", 1.5)
    for key in ("led:0", "recording"):
        w.engine.set_output(key, True)
    until(lambda: {o["key"] for o in w.engine.outputs() if o["on"]} >= {"led:0", "recording"}, "the test outputs")
    pump(1.5)  # the device cards follow once a second
    p.shot("devices")
    w.devices.tests.all_off()
    pump(1)
    p.page("Settings")
    nav = w.settings.nav
    for i in range(nav.count()):
        nav.setCurrentRow(i)
        p.shot(f"settings_{i}_" + nav.item(i).text().lower().replace(",", "").replace(" ", "_"))
    nav.setCurrentRow(0)


def modes(p: Program) -> None:
    """Other timings, warnings and refusals on the Acquire page."""
    w = p.w
    p.page("Acquire")
    p.choose(w.mode, "sequential")
    p.record(6, 3)
    p.shot("acquire_sequential")
    p.recorded()
    p.choose(w.mode, "minimal_crosstalk")
    p.choose(w.ch_mode, "multiplexed")
    p.live()
    p.shot("acquire_multiplexed")
    p.stop_live()
    p.choose(w.ch_mode, "separate")

    # a rate that does not exist, and a problem that stays until acknowledged
    p.choose(w.mode, "simultaneous")
    p.live()
    p.stop_live()
    w.enforce_fps.setChecked(True)
    w.fps.setValue(4000)
    w._update_timing()
    p.shot("acquire_refused")
    w.enforce_exp.setChecked(True)
    w.exp.setValue(9)
    w._full_frame()
    w.duration.setValue(300)
    w._update_timing()
    p.live()
    p.shot("disk_speed")
    p.choose(w.mode, "minimal_crosstalk")
    p.stop_live()
    p.cfg["acquisition"]["roi"] = list(REGION)
    w._update_timing()
    p.live()
    w._problem("Example: 3 frames of ch610 were lost")
    p.shot("problem")
    w.problems.button.click()
    until(lambda: w.problems.report.report is not None, "the report")
    p.shot("report", w.problems.report)
    w.problems.report.close()
    w.problems.clear()
    w.request_btn.click()
    until(lambda: w.request_btn.window_.report is not None, "the request")
    p.shot("request", w.request_btn.window_)
    w.request_btn.window_.choice[1].click()
    until(lambda: w.request_btn.window_.report is not None, "the issue")
    p.shot("request_issue", w.request_btn.window_)
    w.request_btn.window_.close()

    # a folder of its own for each camera
    w.split_folders.click()
    (p.work / "camera 1").mkdir()
    w.cam_folders[1].setText(f"{p.folder}/camera 1")
    w.cam_folders[1].editingFinished.emit()
    w._disk_t = 0
    pump(1.5)
    p.shot("camera_folders")
    w.split_folders.click()
    p.stop_live()


def files_and_profiles(p: Program) -> None:
    """A recording split into files, and user profiles."""
    from pyris.engine import profiles
    from pyris.gui.profile_dialog import ProfileDialog
    w = p.w
    p.page("Acquire")
    p.cfg["storage"]["max_file_min"] = 0.1  # 6 s
    p.record(18, 9)
    p.shot("recording_in_files")
    p.page("Playback", 2)
    w.playback.table.selectRow(0)  # the first file, already finished
    pump(2)
    p.auto_contrast(w.playback.panels)
    p.shot("playback_while_recording")
    p.recorded()
    p.cfg["storage"]["max_file_min"] = 5.0
    p.page("Acquire")
    w._update_timing()
    w._store_profile("Bruno")
    rig_max = p.cfg["led_limits"]["max_rate_hz"]
    p.cfg["led_limits"]["max_rate_hz"] = 500  # differs from the rig, which the dialog says
    w._store_profile("Anna")
    w._store_profile("Anna/opto")
    dialog = ProfileDialog(p.cfg["_path"], "Anna/opto", w)
    dialog.show()
    p.shot("profile_choose", dialog)
    dialog.close()
    p.cfg["led_limits"]["max_rate_hz"] = rig_max
    w._store_profile("Anna")
    w.exp.setValue(6)
    w._update_timing()
    w._show_profile()
    p.shot("profile_button")
    if set(profiles.names(p.cfg["_path"])) != {"Anna", "Anna/opto", "Bruno"}:
        raise RuntimeError("the profiles did not go to the temporary folder")


def small_rig(p: Program) -> None:
    from dataclasses import replace

    from pyris import rigs
    from pyris.gui.profile_dialog import ProfileDialog
    known = {n: replace(r, missing="") for n, r in rigs.rigs().items()}  # as on a computer with the lab's private settings
    start = ProfileDialog(known["rig1-wf-2c"].path, rigs=[r for r in known.values() if not r.is_part], simulate=True)
    start._next()
    start.show()
    p.shot("start", start)
    start.close()
    p.w.duration.setValue(4)
    p.record(5, 3)
    p.shot("one_camera_no_opto")
    p.recorded()


def fpbase(p: Program) -> None:
    """The search on FPbase and an added protein. The only picture that needs the internet; left as it is without."""
    tab, folder = p.w.optics, ROOT / "config" / "spectra"
    before = set(folder.glob("*")) if folder.exists() else None
    tab.explorer._clear()
    tab.explorer.fpbase_wanted.emit("gcamp")
    d = tab._fpbase
    try:
        until(lambda: not d._busy, "FPbase", 40)
        if not d._hits:
            print("   fpbase: no picture,", d.status.text())
            return
        pump(0.4)
        d.grab().save(str(p.shots / "fpbase_search.png"))
        for name in ("GCaMP6f", "Alexa Fluor 594"):
            d.text.setText(name)
            d.add_btn.click()
            until(lambda: not d._busy, "the spectra", 40)
        tab.explorer.legend.set_shown("Alexa Fluor 594 (FPbase) ex", False)
        p.shot("fpbase_spectra")
    finally:
        d.close()
        for file in folder.glob("*") if folder.exists() else ():
            if file not in (before or ()):
                file.unlink()
        if before is None and folder.exists():
            folder.rmdir()
            if not any(folder.parent.iterdir()):
                folder.parent.rmdir()


def four_setups(shots: Path) -> None:
    """rig1-wf-1c-4x: several setups in one window."""
    from pyris import rigs
    from pyris.engine.config import shipped
    from pyris.gui.units_window import UnitsWindow
    name = "rig1-wf-1c-4x"
    folder = WORK / name
    source = rigs.rigs()[name]
    shared = yaml.safe_load(shipped(source.path).read_text(encoding="utf-8"))
    at = folder.relative_to(ROOT).as_posix()
    shared.update(test_stack_id_folder=f"{at}/ids", records_folder=f"{at}/records", min_free_disk_gb=1)
    shared["acquisition"].update(duration_s=6, binning=2)
    folder.mkdir()
    (folder / "rig.yaml").write_text(yaml.safe_dump(shared), encoding="utf-8")
    for unit, path in source.units.items():
        own = yaml.safe_load(shipped(path).read_text(encoding="utf-8"))
        own.update(save_folder=f"{at}/{unit}")
        (folder / unit).mkdir()
        (folder / unit / "rig.yaml").write_text(yaml.safe_dump(own), encoding="utf-8")
    w = UnitsWindow(rigs.read(folder / "rig.yaml"), simulate=True)

    def shot(picture):
        pump(0.4)
        if not w.grab().save(str(shots / f"{picture}.png")):
            raise OSError(f"{picture}.png was not written")
        print("  ", picture, flush=True)
    try:
        w.resize(*SIZE)
        w.show()
        until(lambda: all(x.engine.state == "idle" for x in w.wins.values()), "the devices")
        for i, x in enumerate(w.wins.values()):
            x.mouse.id.setText(f"M-04{12 + i}")
        w.auto.setChecked(True)
        w.tiles["C"].box.setChecked(False)
        w._record()
        pump(3.5)
        shot("four_setups")
        w.tabs.setCurrentIndex(1)
        pump(0.5)
        shot("four_setups_one")
        until(lambda: all(x.engine.state == "idle" for x in w.wins.values()), "the recordings")
        problems = [x.engine.last_result["problems"] for n, x in w.wins.items() if n != "C"]
        if any(problems):
            raise RuntimeError(problems)
        a = w.wins["A"]
        a.show_page("Playback")
        pump(1.0)
        page = a.playback
        mouse = Mouse(page.panels[0])
        page.shape_btns["rect"].click()
        mouse.drag((300, 330), (430, 430))
        page.shape_btns["circle"].click()
        mouse.drag((720, 620), (720, 680))
        page.shape_btns["circle"].click()
        page.keep.setCurrentIndex(0)  # every frame
        until(lambda: all(t is not None and not t.missing(1) for t in
                          (a.engine.player.trace(0, r) for r in page.regions)), "the traces")
        page._go(100)
        for p in page.panels:
            if not p.auto.isChecked():
                p.auto.click()
        shot("four_setups_playback")
        a.show_page("Optics")
        for i, name in enumerate(("optics", "lightpath")):
            a.optics.show_view(i)
            pump(0.5)
            shot(f"four_setups_{name}")
        a.show_page("Acquire")
        w.tabs.setCurrentIndex(0)
        w.tiles["C"].box.setChecked(True)
        a.cfg["acquisition"]["roi"] = [512, 512, 1024, 1024]
        a._update_timing()
        w._live()
        pump(1.0)
        w._copy_settings("A")
        until(lambda: all(t._shown is not None and t._shown.shape == (1024, 1024) for t in w.tiles.values()),
              "the whole sensor")
        for tile, at in zip(w.tiles.values(), ((512, 512), (640, 416), (320, 640), (704, 704))):
            tile.panel.draw_roi.setPos(at)
        pump(1.0)
        shot("four_setups_move")
        w._stop()
    finally:
        w.close()
        pump(0.3)


class TwoPhoton:
    """One start of a two-photon setup with simulated tissue. The mouse may lie a little differently at the next start."""

    MOUSE = "AB_261224_001"

    def __init__(self, shots: Path, tissue=(0, 0, 0, 0), change=lambda rig: None, name="rig2-2p"):
        from pyris.engine.config import load_config
        from pyris.engine.twophoton.engine import TwoPhotonEngine
        from pyris.gui.twophoton.window import TwoPhotonWindow
        self.shots, work = shots, WORK / name
        folder = work.relative_to(ROOT).as_posix()
        work.mkdir(exist_ok=True)
        rig = yaml.safe_load((ROOT / "keller-lab-setups" / "rigs" / "rig2-2p" / "rig.yaml").read_text(encoding="utf-8"))
        rig.update(save_folder=f"{folder}/data", test_stack_id_folder=f"{folder}/ids", records_folder=f"{folder}/records", min_free_disk_gb=1,
                   current_stack_id_file=f"{folder}/current.json", optics_file=f"{folder}/optics.yaml",
                   test_mouse_folder=f"{folder}/mice")
        rig.setdefault("simulation", {})["tissue_at"] = list(tissue)
        rig.setdefault("psf", {})["folder"] = f"{folder}/psf"
        rig.setdefault("power_meter", {})["folder"] = f"{folder}/power"
        rig["stage"]["shared_line"] = False  # as after it was allowed in the settings: many pictures need another place
        rig["simulation"]["stage_taken"] = True  # as after Take control
        rig["hardware"]["opto_from"] = "imaging"  # the pictures show what pyRIS can do; the setup itself has it on the auxiliary board
        change(rig)
        (work / "rig.yaml").write_text(yaml.safe_dump(rig), encoding="utf-8")
        cfg = load_config(work / "rig.yaml")
        cfg["_simulate"] = True
        self.engine = TwoPhotonEngine(cfg)
        self.w = w = TwoPhotonWindow(self.engine)
        w.resize(1920, 1080)
        w.show()
        until(lambda: self.engine.state == "idle", "the devices")
        (work / "mice" / "server" / "annab" / self.MOUSE).mkdir(parents=True, exist_ok=True)  # it has a folder: nothing is asked
        w.mouse.id.setText(self.MOUSE)
        w.mouse.enter()
        until(lambda: w.mouse._work is None and self.engine.mouse.mouse, "the folder of the mouse")
        w.laser.shutter.click()
        w.laser.power._box.setValue(15)
        w.laser.all_pmts.click()

    def go(self, **place) -> None:
        self.engine.go(place)
        until(lambda: all(abs(self.engine.position()[k] - v) < 0.2 for k, v in place.items()), "the stage")
        pump(0.5)

    def live(self, seconds: float) -> None:
        self.w._live()
        until(lambda: self.engine.state == "live", "live view")
        pump(seconds)

    def record(self, wait: float) -> None:
        self.w._record()
        until(lambda: self.engine.state == "recording", "the recording")
        pump(wait)

    def idle(self) -> None:
        until(lambda: self.engine.state == "idle", "the end of the run", 120)
        pump(0.5)
        if self.engine.last_result and self.engine.last_result["problems"]:
            raise RuntimeError(self.engine.last_result["problems"])

    def regions_on_cells(self, n: int) -> None:
        """Circles around the brightest cells of the first image."""
        image, (x0, y0, _w, _h) = self.w.panels[0].live
        size = 10  # pixels of a block
        rows, cols = image.shape[0] // size, image.shape[1] // size
        left = np.asarray(image[:rows * size, :cols * size], float).reshape(rows, size, cols, size).mean((1, 3))
        left[:3], left[-3:], left[:, :3], left[:, -3:] = 0, 0, 0, 0
        for _ in range(n):
            j, i = np.unravel_index(left.argmax(), left.shape)
            near = left[j - 2:j + 3, i - 2:i + 3] - left[j - 2:j + 3, i - 2:i + 3].min()
            dy, dx = (np.sum(near * step) / near.sum() for step in np.mgrid[-2:3, -2:3])
            x, y = x0 + (i + dx + 0.5) * size, y0 + (j + dy + 0.5) * size
            self.w.rois._drawn("circle", x, y, x + 18, y)
            left[max(j - 4, 0):j + 5, max(i - 6, 0):i + 7] = 0

    def page(self, name: str) -> None:
        self.w.show_page(name)
        if name == "Acquire":
            self.w.view_btns["Viewer"].setChecked(True)
        pump(0.6)

    def shot(self, name: str, widget=None) -> None:
        pump(0.4)
        if not (widget or self.w).grab().save(str(self.shots / f"{name}.png")):
            raise OSError(f"{name}.png was not written")
        print("  ", name, flush=True)

    def save_here(self) -> None:
        """With its image, which takes a moment."""
        self.w.locations._save()
        until(lambda: self.w.locations._then is None, "the image of this place")

    def close(self) -> None:
        self.engine.cfg.pop("_profile", None)
        self.w.close()
        pump(0.5)


def twophoton_images(shots: Path) -> None:
    """Live view in all its forms, piezo layers, and the pages that need no recording."""
    p = TwoPhoton(shots)
    try:
        w, e = p.w, p.engine
        p.go(z_fine=150.0)
        p.shot("twophoton_idle")
        p.live(2)
        p.regions_on_cells(4)
        pump(4)
        p.shot("twophoton_live")
        w.overlay_btn.click()
        pump(2)
        p.shot("twophoton_live_overlay")
        w.overlay_btn.click()
        w.save_boxes["ch610"].click()
        pump(1)
        p.shot("twophoton_live_one_not_recorded")
        w.save_boxes["ch610"].click()
        w.place.more.setChecked(True)
        pump(0.5)
        p.shot("twophoton_stage_panel", w.stage)
        w.place.more.setChecked(False)
        e.cfg["display"]["flip_x"] = True  # as with Apply in the settings, but kept nowhere
        w._update_flip()
        pump(1)
        p.shot("twophoton_live_flipped")
        e.cfg["display"]["flip_x"] = False
        w._update_flip()
        w.page_list.button.click()
        pump(0.6)
        p.shot("twophoton_page_list_names", w.page_list)
        w.page_list.button.click()
        pump(0.6)
        w._stop()
        p.idle()
        w.scan_box.layers.setValue(4)
        w.scan_box.amplitude.setValue(1.5)
        pump(0.5)
        p.live(4)
        w.rois.layer.setCurrentIndex(2)
        pump(3)
        p.shot("twophoton_layers")
        w._stop()
        p.idle()
        w.scan_box.layers.setValue(1)
        for name in w.system.names:
            w.show_settings(name)
            p.shot("twophoton_system_" + name.lower().replace(" ", "_"))
        w.view_btns["Viewer"].setChecked(True)
        p.page("Optics")
        for i, name in enumerate(("twophoton_optics", None, "twophoton_ray_diagram", "twophoton_spectrum_explorer")):
            if name:
                w.optics.show_view(i)
                p.shot(name)
        p.page("Recordings")
        p.shot("twophoton_recordings")
        p.page("Devices")
        pump(1)
        p.shot("twophoton_devices")
        p.page("Settings")
        nav = w.settings.nav
        for i in range(nav.count()):
            nav.setCurrentRow(i)
            p.shot(f"twophoton_settings_{i}_" + nav.item(i).text().lower().replace(",", "").replace(" ", "_"))
        if e.log and any(level == "ERROR" for _t, level, _x in e.log):
            raise RuntimeError(e.log)
    finally:
        p.close()


def hologram_cells(depths: int, shape: tuple, um: float, step: float) -> tuple:
    """Two made-up channels [depth, line, pixel]: pyramidal cells with their dendrites, and a few round ones between them."""
    rng = np.random.default_rng(4)
    size = np.array([depths * step, shape[0] * um, shape[1] * um])
    green, red = (np.zeros((depths, *shape), np.float32) for _ in range(2))

    def put(volume, at, radius, light, hollow=False):
        near = 3 * radius + 3
        first = np.maximum(0, ((at - near) / (step, um, um)).astype(int))
        last = np.minimum(volume.shape, ((at + near) / (step, um, um)).astype(int) + 1)
        if (last <= first).any():
            return
        z, y, x = np.ogrid[tuple(slice(a, b) for a, b in zip(first, last))]
        r = np.sqrt((((z + 0.5) * step - at[0]) / 1.4) ** 2 + ((y + 0.5) * um - at[1]) ** 2 + ((x + 0.5) * um - at[2]) ** 2)
        shape_ = np.exp(-((r - 0.75 * radius) / (0.35 * radius)) ** 2) if hollow else np.exp(-(r / radius) ** 4)
        part = volume[tuple(slice(a, b) for a, b in zip(first, last))]
        np.maximum(part, light * shape_, out=part)
    for _ in range(75):
        at = rng.uniform((0.45 * size[0], 10, 10), (size[0] - 6, size[1] - 10, size[2] - 10))
        light = rng.uniform(150, 500)
        put(green, at, 6.5, light, hollow=True)
        way, place = np.array([-1.0, rng.normal(0, 0.15), rng.normal(0, 0.15)]), at - (6, 0, 0)
        while place[0] > 0:  # the apical dendrite, up to the surface
            put(green, place, 1.2, 0.8 * light)
            way[1:] += rng.normal(0, 0.05, 2)
            place = place + way
        for angle in rng.uniform(0, 2 * np.pi, 4):
            place = at.copy()
            for _ in range(30):
                angle += rng.normal(0, 0.1)
                place = place + (rng.normal(0.1, 0.3), np.cos(angle), np.sin(angle))
                put(green, place, 0.9, 0.45 * light)
    for _ in range(22):
        put(red, rng.uniform((5, 10, 10), size - (5, 10, 10)), 5.5, rng.uniform(150, 500))
    return green, red


def hologram(shots: Path) -> None:
    """A made-up z series with two channels as a hologram."""
    from pyris.engine.twophoton.binfile import BinWriter, write_ini
    from pyris.gui.playback_page import PlaybackPage  # noqa: F401, loaded before the clock runs
    depths, frames, shape, um, step = 60, 10, (300, 400), 0.8, 2.0
    p, rng = TwoPhoton(shots), np.random.default_rng(6)
    try:
        folder = WORK / "rig2-2p" / "data"
        folder.mkdir(exist_ok=True)
        moves = rng.integers(-2, 3, (depths, 1, 2)) * (rng.random((depths, 1, 1)) < 0.3) + rng.normal(0, 1.5, (depths, frames, 2)).round().astype(int)  # the animal
        for suffix, volume in zip(("ch525", "ch610"), hologram_cells(depths, shape, um, step)):
            w = BinWriter(folder / f"S1-T7_{suffix}.bin", shape)
            for image, ways in zip(volume, moves):
                for way in ways:
                    w.write((np.roll(image, way, (0, 1)) + rng.normal(100, 60, shape)).astype(np.int16))
            w.close()
            write_ini(folder / f"S1-T7_{suffix}.ini", {
                "piezo.nbrlayers": 1, "pyris.framerate_per_layer_hz": 30.0, "pyris.flyback_lines": 0, "pyris.first_frame_in_recording": 0,
                "pyris.roi_x0": 0, "pyris.roi_y0": 0, "pyris.roi_width": shape[1], "pyris.roi_height": shape[0], "pyris.full_width": shape[1],
                "pyris.full_height": shape[0], "pyris.scan.acquisition": "z", "pyris.scan.z_order": "stacks", "pyris.scan.um_per_px": [um, um],
                "pyris.scan.z_depths_um": [100.0 + step * k for k in range(depths)], "pyris.scan.z_frames_per_depth": frames, "pyris.scan.z_stacks": 1})
        page = p.w.playback
        p.page("Playback")
        page.open(str(folder / "S1-T7_ch525.bin"))
        until(lambda: page._rec is not None and page._checked, "the check of the z series")
        page._go(400)
        pump(1)
        p.shot("hologram_button")
        page.hologram_btn.click()
        h = page.hologram_window
        until(lambda: h.view.loading.isVisible() and h._part() > 0.3, "the first progress")
        h.grab().save(str(shots / "hologram_loading.png"))
        until(lambda: h.view._image is not None and not h.jobs, "the hologram", 120)
        for name, way, by_depth, front in (("hologram", 0, False, 0), ("hologram_through", 1, False, 0), ("hologram_solid_cut", 2, False, 45),
                                           ("hologram_by_depth", 0, True, 0)):
            h.way.setCurrentIndex(way)
            h.by_depth.setChecked(by_depth)
            h.front._box.setValue(front)
            pump(1)
            p.shot(name, h)
        h._uncut()
        h.by_depth.setChecked(False)
        h.view.zoom = 2.5
        for name, k in (("hologram_as_recorded", 1), ("hologram_corrected", 0)):
            h.movement.setCurrentIndex(k)
            until(lambda: not h.jobs, "the other images", 120)
            pump(1)
            p.shot(name, h)
    finally:
        p.close()


def twophoton_locations(shots: Path) -> None:
    """A series of recordings at saved locations, each with its own settings."""
    p = TwoPhoton(shots)
    try:
        w, e = p.w, p.engine
        p.live(1)  # a place of a mouse is saved with its image
        for x, y, z in ((60, -40, 150), (-50, 45, 185), (0, 0, 150)):
            p.go(x=float(x), y=float(y), z_fine=float(z))
            p.save_here()
        w._stop()
        p.idle()
        w.acq.across.click()
        pump(0.3)
        t = w.tour.table
        for i in range(3):
            t.item(i, 3).setText("4")
        t.item(0, 10).setText("12")
        t.selectRow(1)
        t.cellWidget(1, 2).setCurrentIndex(1)
        w.tour._kind(1)
        real = QtWidgets.QMessageBox.exec

        def look(box):  # the stage is at another place than the one whose z start is set
            box.show()
            p.shot("twophoton_other_roi", box)
            box.hide()
            return 0
        QtWidgets.QMessageBox.exec = look
        w.tour._end_here(1, "start_um")
        QtWidgets.QMessageBox.exec = real
        e.map.locations[1].record.update(start_um=170.0, stop_um=200.0)
        w.tour._kept(1)
        for column, text in ((6, "10"), (7, "30"), (10, "15 to 22"), (11, "50 to 55")):
            t.item(1, column).setText(text)
        p.shot("twophoton_locations")
        w._record()
        until(lambda: e.tour.number == 1 and e.state == "recording", "the second location")
        pump(1.5)
        p.shot("twophoton_locations_recording")
        until(lambda: not e.tour.busy, "the end of the series")
        if e.tour.error:
            raise RuntimeError(e.tour.error)
        pump(1.2)
        p.shot("twophoton_locations_done")
    finally:
        p.close()


def twophoton_power(shots: Path) -> None:
    """The laser power at the sample: typed readings, then a (simulated) meter."""
    p = TwoPhoton(shots, change=lambda rig: rig["power_meter"].update(settle_s=0.15, readings=3))
    try:
        w, e = p.w, p.engine
        m, page = e.sample_power, w.sample_power
        p.page("Laser power")
        page.there.setChecked(True)
        pump(0.5)
        page.go.click()
        for k in range(6):
            until(lambda: m.waits_for == 5 * k, "the next step")
            pump(0.25)
            page.reading.setValue(9 * k + 0.3)
            if k < 5:
                page._enter()
        p.shot("twophoton_power_typing")
        w._stop()
        until(lambda: not m.busy and e.state == "idle" and page.meter_btn.isEnabled(), "the end")
        page.meter_btn.click()
        until(lambda: m.connected, "the meter")
        page.there.setChecked(True)
        page.note.setText("16x, before M-0412")
        pump(0.5)
        page.go.click()
        until(lambda: m.busy, "the start")
        until(lambda: not m.busy, "the measurement", 90)
        if m.error:
            raise RuntimeError(m.error)
        pump(1)
        p.shot("twophoton_power")
        page.meter_btn.click()
    finally:
        p.close()


def twophoton_psf(shots: Path) -> None:
    p = TwoPhoton(shots)
    try:
        w, e = p.w, p.engine
        page = w.psf
        p.page("PSF")
        page.bead.setValue(0.2)
        page.bead_name.setText("Test beads")
        page.objective.setText("16x 0.8 W")
        page.step.setValue(1.0)
        page.average.setValue(10)
        page.live.click()
        pump(2.5)
        p.shot("twophoton_psf_beads")
        page.measure.click()
        until(lambda: e.psf.busy or e.psf.error, "the start")
        until(lambda: not e.psf.busy, "the point spread function", 120)
        if e.psf.error:
            raise RuntimeError(e.psf.error)
        pump(1.5)
        p.shot("twophoton_psf")
    finally:
        p.close()


def twophoton_miniscope(shots: Path) -> None:
    """A setup that the lab does not have: the grid slide on the page Image distortion."""
    def change(rig):
        rig["hardware"].update(scanner="mini2p-mems-l", digitizer="ni-analog-pmts", stage="focus-lens", opto=False)
        rig["scan"].update(mirror_types=["mems"], pixels=256, lines=256, um_per_px=[1.7, 1.7], regions=False)
        rig.setdefault("digitizer", {})["input_rate_mhz"] = 3.5
        rig.setdefault("acquisition", {}).update(roi=None, layers=1)
    p = TwoPhoton(shots, change=change, name="rig9-miniscope")
    try:
        p.page("Image distortion")
        until(lambda: p.w.distortion_place.page is not None, "the page")
        page, grid = p.w.distortion_place.page, p.engine.distortion
        page.live.click()
        until(lambda: p.engine.state == "live" and page.take.isEnabled(), "the grid")
        pump(1)
        page.take.click()
        until(lambda: grid.number and not grid.busy and p.engine.state == "idle", "the crossings")
        page.keep.click()
        pump(1)
        p.shot("twophoton_distortion")
    finally:
        p.close()


def twophoton_scan_head(shots: Path) -> None:
    """If the opto laser gets a scan head: its calibration, targets on cells, and a sequence of them."""
    from pyris.engine.opto import make_sequence
    from pyris.gui.twophoton.opto_page import CalibrationDialog

    def change(rig):
        rig["hardware"]["opto_scan_head"] = True
        rig.setdefault("galvo", {}).update(mark_average=12, mark_ms=300.0)
    p = TwoPhoton(shots, change=change)
    try:
        w, e = p.w, p.engine
        p.go(z_fine=150.0)
        p.live(2)
        p.regions_on_cells(4)
        w._stop()
        p.idle()
        p.page("Stim")
        p.w.stim.select("opto")
        o = w.opto
        d = CalibrationDialog(e.cfg, w)
        d.show()
        p.shot("twophoton_scan_head_calibration", d)
        d.close()
        o._aim_job(e.head.calibrate)
        pump(1)
        until(lambda: not e.head.busy and not e.head._then_check and e.state == "idle", "the calibration", 90)
        o.from_rois.click()
        e.opto_plan.events = make_sequence([t.name for t in e.opto_plan.targets], 5.0, 5.0, repeats=2, order="random", seed=1, pulse_ms=50,
                                           freq_hz=5, n_pulses=5, power_mw=10)
        o.refresh()
        o.check()
        o.check_btn.click()
        pump(1)
        until(lambda: not e.head.busy and e.state == "idle", "the check of the aim")
        p.shot("twophoton_scan_head")
    finally:
        p.close()


def twophoton_fret(shots: Path) -> None:
    """The ratio of two channels, live, and the recovery of a bleached cell."""
    from pyris.engine.opto import OptoTarget
    from pyris.engine.twophoton import fret
    from pyris.engine.twophoton.head import nominal_calibration
    from pyris.gui.twophoton.frap_window import FrapDialog, event_of

    def change(sensor):
        def set_up(rig):
            rig["hardware"]["opto_scan_head"] = True
            rig["fret"], rig["frap"] = {"offered": True}, {"offered": True}
            rig["simulation"].update({"fret": 0.4, "leak": 0.15, "zero": [120.0, 35.0]} if sensor else {"bleach_per_mj": 1.0, "recovery_s": 3.0, "scan_head": [0, 1, 0, 0]})
        return set_up
    p = TwoPhoton(shots, change=change(True))
    try:
        w, e = p.w, p.engine
        p.go(z_fine=150.0)
        p.live(2)
        p.regions_on_cells(4)
        w.fret_btn.click()
        e.fret.measure("zero")
        until(lambda: not e.fret.busy, "the zero")
        for key, value in (("leak", 0.15), ("back", 0.0)):
            e.cfg["fret"][key] = {**fret.as_measured(value, *e.fret.now()), "donor": 0, "acceptor": 1}
        pump(12)
        p.shot("twophoton_fret", w.fret)
        w.fret.close()
    finally:
        p.close()
    p = TwoPhoton(shots, change=change(False))
    try:
        w, e = p.w, p.engine
        e.calibration = nominal_calibration(e.cfg)
        p.go(z_fine=150.0)
        p.live(2)
        p.regions_on_cells(3)
        w._stop()
        p.idle()
        cell, regions = e.regions[0], list(e.regions)
        w.opto.plan.targets = [OptoTarget("Cell", "circle", float(cell.x), float(cell.y), radius=6, fill="spiral", spacing_px=3, aspect=float(cell.aspect))]
        e.cfg["frap"].update(before_s=5.0, after_s=20.0, pulse_ms=50.0, passes=3, power_mw=15.0)
        d = FrapDialog(e.cfg, ["Cell"], w)
        d.show()
        p.shot("twophoton_frap_dialog", d)
        d.close()
        event = event_of(e.cfg["frap"], ["Cell"], float(e.cfg["galvo"]["settle_us"]))
        w.opto.plan.events = [event]
        w.opto.refresh()
        w._frap_planned(event.end_s() + 20)
        p.record(1)
        p.idle()
        p.page("Playback")
        view = w.playback
        until(lambda: view._rec is not None and view.frap_btn.isVisible(), "the recording", 20)
        x0, y0 = view._rec.movies[0].sensor_region()[:2]
        view.regions = [dataclasses.replace(r, x=r.x - x0, y=r.y - y0, corners=()) for r in regions]
        view._regions_changed()
        view.frap_btn.click()
        f = view.frap_window
        f.reference.setCurrentIndex(2)
        until(lambda: f.fits, "the fit", 60)
        p.shot("twophoton_frap", f)
        f.close()
    finally:
        p.close()


def twophoton_one_beam(shots: Path) -> None:
    """Two galvos with a Pockels cell on their board: two lasers in turn, and stimulation with the imaging beam."""
    from pyris.engine.opto import OptoTarget, StimEvent

    def set_up(rig):
        rig.setdefault("rig", {})["made_in_pyris"] = True
        rig["hardware"].update(scanner="ni-galvos", digitizer="ni-analog-pmts", power="conoptics-pockels", laser="imaging-beam", opto=True)
        rig.setdefault("scan", {}).update(mirrors="galvo_galvo", mirror_types=["resonant_galvo", "galvo_galvo"], pixels=256, lines=256, flyback_lines=10, pixel_us=1.0, turn_us=100.0)
        rig.setdefault("scanner", {}).update(galvo_x="ao0", galvo_y="ao1", piezo="")
        rig.setdefault("power", {}).update(timed=True, analog_line=f"{rig['scanner'].get('device', 'Dev1')}/ao3", mw_at_full={930: 100.0})
        rig["second_laser"] = {"present": True, "nm": 1040, "mw_at_full": 60.0, "analog_line": rig["power"]["analog_line"][:-1] + "2"}
        rig.setdefault("laser", {}).update(beam="imaging", power_control="analog", max_power_mw=50.0)
        rig["simulation"].update(fret=0.4, donor=1.0, direct=0.1)
    p = TwoPhoton(shots, change=set_up)
    try:
        w, e = p.w, p.engine
        p.go(z_fine=150.0)
        w.laser.turns.click()
        e.set_second_power(15)
        p.live(2)
        p.shot("twophoton_two_lasers", w.laser)
        p.regions_on_cells(3)
        w.laser.turns.click()
        w._stop()
        p.idle()
        w.opto.plan.targets = [OptoTarget(f"Spine {k + 1}", "point", float(r.x), float(r.y)) for k, r in enumerate(e.regions)]
        w.opto.plan.events = [StimEvent(1.0, ["Spine 1"], pulse_ms=2, freq_hz=10, n_pulses=10, power_mw=20), StimEvent(3.0, ["Spine 1", "Spine 2", "Spine 3"], pulse_ms=2, freq_hz=5, n_pulses=5, power_mw=20)]
        w.opto.refresh()
        p.page("Stim")
        pump(1)
        p.shot("twophoton_imaging_beam_stimulation")
    finally:
        p.close()


def twophoton_holograms(shots: Path) -> None:
    """A light modulator in the path of the opto laser: all targets of an event at the same time."""
    from pyris.engine.calibration import calibrate, grid_points
    from pyris.engine.opto import OptoTarget, StimEvent
    from pyris.engine.twophoton import head, slm

    def set_up(rig):
        rig.setdefault("rig", {})["made_in_pyris"] = True
        rig["hardware"].update(slm="meadowlark-slm-1024", laser="uncaging-laser", opto=True)
        rig.setdefault("laser", {}).update(name="Stimulation laser", power_control="analog", analog_line="ao2", mw_at_full=300.0, max_power_mw=200.0, wavelength_nm=1040)
        rig["slm"] = {"focal_mm": 9.0}
    p = TwoPhoton(shots, change=set_up)
    try:
        w, e = p.w, p.engine
        um = grid_points((0.0, 0.0), 100.0, 5)
        marks = [{"x": x, "y": y, "sx": x, "sy": y, "snr": 99.0, "amp": 1.0} for x, y in slm.simulated_field(e.cfg, um).tolist()]
        fit = calibrate(um, [marks], 0, "poly2", 1.0)
        fit.made_with = head.geometry(e.cfg)
        e.set_calibration(fit)
        p.go(z_fine=150.0)
        p.live(2)
        p.regions_on_cells(8)
        w._stop()
        p.idle()
        optics, plan = slm.Optics.of(e.cfg), w.opto.plan
        at = [(float(r.x), float(r.y)) for r in e.regions]
        near = [xy for xy, place in zip(at, fit.pixels_to_volts(at)) if not slm.problem_at(e.cfg, optics, place)]
        plan.targets = [OptoTarget(f"Cell {k + 1}", "point", *xy) for k, xy in enumerate(near[:6])]
        names = [t.name for t in plan.targets]
        plan.events = [StimEvent(1.0, names[:3], pulse_ms=10, freq_hz=20, n_pulses=10, power_mw=5), StimEvent(3.0, names[3:], pulse_ms=10, freq_hz=20, n_pulses=10, power_mw=5),
                       StimEvent(6.0, names, pulse_ms=10, freq_hz=20, n_pulses=10, power_mw=5)]
        w.opto.refresh()
        p.page("Stim")
        pump(1)
        p.shot("twophoton_holograms")
    finally:
        p.close()


def _training(w, shots: Path) -> None:
    """The page Training while a mouse learns to lick for one of two gratings. The lines are examples."""
    from pyris.engine.licks.settings import KIND
    cfg = w.engine.cfg
    until(lambda: w.engine.state == "live", "the end of the recording", 20)
    w.engine.use_channels([*cfg["channels"], {"name": "Lick", "input": "ai15"}], cfg["trigger"])
    w._channels_changed(None)
    s, valves = cfg["lick_training"], cfg["valves"]
    s["licks"]["a"].update(channel="Lick", counts="above", threshold_v=2.0)
    s.update(starts="time", pause_s=[0.5, 1.5], kinds=[{**KIND, "name": "Grating 90", "a": "water_a"}, {**KIND, "name": "Grating 0", "a": "puff"}])
    for output, line, ms in (("water_a", "Dev1/ctr0", 40.0), ("puff", "Dev1/ctr1", 100.0)):
        valves[output]["line"], s["outputs"][output]["ms"] = line, ms
    w.training.refresh()
    w.show_page("Training")
    pump(0.3)
    until(w.training.start_btn.isEnabled, "the start button")
    w.training.start_btn.click()
    until(lambda: w.engine.training.run.trials > 11, "the trials", 60)
    w.grab().save(str(shots / "auxrec_training.png"))
    w.training.stop_btn.click()


def auxrec(shots: Path) -> None:
    """rig4-2p-aux: the auxiliary recorder during its third recording."""
    from pyris.engine.auxrec.engine import AuxRecEngine
    from pyris.engine.config import load_config
    from pyris.gui.auxrec.window import AuxRecWindow
    cfg = load_config(ROOT / "rigs" / "rig4-2p-aux" / "rig.yaml")
    cfg["rig"]["training"] = True  # rig 4 itself does not show this page
    # not "aux": Windows reserves that name
    cfg.update(_simulate=True, save_folder=str(WORK / "auxrec"), test_stack_id_folder=str(WORK / "aux_ids"))
    cfg["simulation"].update(first_s=2, high_s=5, period_s=8)
    w = AuxRecWindow(AuxRecEngine(cfg))
    w._auto = False  # its first recording begins when the page ephys listens too
    w.show()
    try:
        until(lambda: w.engine.state == "idle" and all(g.engine.state == "live" for g in w.guests if hasattr(g, "connecting")), "the boards", 90)
        w._listen()
        until(lambda: len(w.engine.recordings) == 2 and w.engine.state == "recording" and w.engine.saved_s > 3, "the recordings")
        w.folder_edit.setText("D:/RawData")  # shown only
        pump(0.3)
        w.grab().save(str(shots / "auxrec_record.png"))
        w.show_page("Channels")
        pump(0.5)
        w.grab().save(str(shots / "auxrec_channels.png"))
        w.show_page("Behaviour")
        pump(3)
        w.grab().save(str(shots / "aux_cameras.png"))
        w.show_page("VR")
        until(lambda: w.vr.display is not None and w.vr.ball is not None and w.vr.ball.rec_btn.isEnabled() and w.vr.display.rec_btn.isEnabled() and w.vr.feedback_btn.isEnabled(), "the virtual reality", 60)
        w.vr.feedback_btn.click()
        pump(6)
        w.grab().save(str(shots / "aux_vr.png"))
        w.vr.stop_btn.click()
        _training(w, shots)
    finally:
        w._may_close = True
        for k, one in enumerate((w, *w.guests)):
            one.cfg["_path"] = str(WORK / f"rig{k}.yaml")  # no setting of this PC is touched
        w.close()
        w.deleteLater()


def ephys(shots: Path) -> None:
    """rig4-ephys: a protocol during a recording, with the closed loop on."""
    from pyris.engine.config import load_config
    from pyris.engine.ephys.engine import EphysEngine
    from pyris.gui.ephys.window import EphysWindow
    from pyris.gui.stim_timing import Requirements
    cfg = load_config(ROOT / "rigs" / "rig4-ephys" / "rig.yaml")
    cfg.update(_simulate=True, save_folder=str(WORK / "ephys"), records_folder=str(WORK / "ephys_records"),
               test_stack_id_folder=str(WORK / "ephys_ids"), _path=str(WORK / "rig4-ephys" / "rig.yaml"))
    cfg["simulation"].update(first_s=4, high_s=30, period_s=40)
    cfg["protocol"].update(sweeps=6, increment=60.0, start="recording", start_after_s=0.0)
    w = EphysWindow(EphysEngine(cfg))
    w.show()
    try:
        until(lambda: w.engine.listening, "the board")
        pump(0.3)
        w.engine.stim.set_step("patch", 10.0)
        w.rules.on_btn.click()
        w.answers.tabs.setCurrentIndex(1)
        w.source.run.button.click()
        until(lambda: w.engine.state == "recording", "the recording")
        until(lambda: len((w.engine.last_protocol() or {"sweeps": ()})["sweeps"]) == 6, "the protocol")
        w.parts.setCurrentIndex(w.part_names.index("Closed loop"))
        w.signals.over_btn.click()
        pump(0.5)
        w.grab().save(str(shots / "ephys_loop.png"))
        w.parts.setCurrentIndex(0)
        pump(0.3)
        w.grab().save(str(shots / "ephys_cell.png"))
        w.engine.manipulator.take()
        w.show_page("Stim")
        pump(0.5)
        w.grab().save(str(shots / "ephys_stim.png"))
        for box, name in ((Requirements(w.engine.stim, "patch", 10.0, True, w), "ephys_timing"), (w.rules.what_it_needs(1.0), "ephys_loop_needs")):
            box.show()
            pump(0.2)
            box.grab().save(str(shots / f"{name}.png"))
            box.close()
    finally:
        w._may_close = True
        w.close()
        w.deleteLater()


def manipulator(shots: Path) -> None:
    """The panel of the micromanipulator: left to the hand control, on the way to a depth, and in the brain."""
    from pyris.engine.config import load_config
    from pyris.engine.manipulator import Manipulator
    from pyris.gui.manipulator_panel import ManipulatorPanel
    made = []
    box = QtWidgets.QWidget()
    lay = QtWidgets.QHBoxLayout(box)
    try:
        for state in ("by hand", "on the way", "in the brain"):
            cfg = load_config(ROOT / "rigs" / "xdaq-lfp" / "rig.yaml")
            cfg["_simulate"] = True
            m = Manipulator(cfg)
            made.append(m)
            m.wait_ready()
            lay.addWidget(ManipulatorPanel(m, print))
            if state != "by hand":
                m.take()
                m.set_surface()
                m.go_to_depth(40, 50)
                until(lambda: not m.busy, "the depth")
        made[1].go_to_depth(350, 30)
        until(lambda: made[1].depth > 60, "the way")
        box.show()
        pump(0.3)
        for p in box.findChildren(ManipulatorPanel):
            p.update_state()
        pump(0.1)
        box.grab().save(str(shots / "manipulator.png"))
    finally:
        for m in made:
            m.close()
        box.close()
        box.deleteLater()


def ephys_electrodes(shots: Path) -> None:
    """rig2-wf-1c, part eeg: the electrodes during a recording, their impedances, and the devices."""
    from pyris.engine.config import load_config
    from pyris.engine.ephys.engine import EphysEngine
    from pyris.gui.ephys.window import EphysWindow
    cfg = load_config(ROOT / "rigs" / "rig2-wf-1c" / "eeg" / "rig.yaml")
    cfg.update(_simulate=True, save_folder=str(WORK / "eeg"), records_folder=str(WORK / "eeg_records"),
               test_stack_id_folder=str(WORK / "eeg_ids"), _path=str(WORK / "eeg_rig" / "rig.yaml"))
    cfg["simulation"].update(first_s=4, high_s=30, period_s=40)
    (WORK / "eeg_rig").mkdir(parents=True, exist_ok=True)
    w = EphysWindow(EphysEngine(cfg))
    w.show()
    try:
        until(lambda: w.engine.listening and w.source.measure_btn.isEnabled(), "the electrodes")
        until(w.stop_btn.isEnabled, "the button Stop")
        w.stop_btn.click()
        w.show_page("Devices")
        sync = next(r for r in w.devices.tests.rows.values() if r.has_line)
        until(sync.button.isEnabled, "the end of listening")
        sync.button.click()
        until(lambda: sync.on, "the output")
        w.grab().save(str(shots / "ephys_devices.png"))
        w.show_page("Ephys")
        w.listen_btn.click()
        until(lambda: w.engine.listening and w.source.measure_btn.isEnabled(), "the electrodes")
        w.source.measure_btn.click()
        until(lambda: w.engine.impedances and w.engine.state == "recording", "the recording")
        pump(5.5)
        w.grab().save(str(shots / "ephys_electrodes.png"))
        w.parts.setCurrentIndex(w.part_names.index("Impedances"))
        w.source.limit.setValue(400)
        pump(0.3)
        w.grab().save(str(shots / "ephys_impedances.png"))
    finally:
        w._may_close = True
        w.close()
        w.deleteLater()


def ephys_page(shots: Path) -> None:
    """The page ephys of the widefield program, with names in the list of pages, while both record."""
    p = Program(WORK / "rig2-wf-1c", shots, lambda rig: rig.update(ephys={"rig2-wf-1c": "imaging", "rig4-ephys": "aux", "xdaq-lfp": "imaging"}))
    guest = p.w.guests[0]
    try:
        p.w.page_list.show_names(True)
        until(lambda: all(g.engine.listening for g in p.w.guests), "the electrodes")
        p.w.duration.setValue(12)
        p.w._record(asked=True)
        until(lambda: guest.engine.state == "recording", "the recording")
        p.page("Ephys", 5.5)
        p.shot("ephys_page")
        p.idle()
        until(lambda: all(g.engine.state == "live" for g in p.w.guests), "the end of the recording of the electrodes")
    finally:
        p.close()


def playback_ephys(shots: Path) -> None:
    """Playback of made-up images with a made-up cell of the ephys program: its potential over the image trace, and the injected current over the potential."""
    from pyris.engine.ephys.oefile import StreamWriter
    from pyris.engine.playback import Region
    from pyris.engine.widfile import WidWriter
    rng, rate, fps, seconds = np.random.default_rng(3), 20000, 20, 30
    p = Program(WORK / "rig2-wf-1c", shots)
    page, folder = p.w.playback, WORK / "rig2-wf-1c"
    try:
        t = np.arange(seconds * rate) / rate
        current = np.where((t > 5) & (t < 25) & (t % 5 < 1.5), 60.0 * (1 + t // 5), 0.0)
        vm = -68 + 0.06 * current + 1.5 * np.convolve(rng.normal(size=len(t)), np.ones(400) / 20, "same") / 4
        spikes, at = [], 0
        while at < len(t):
            at += int(rate / max(0.05, current[at] / 25) * rng.uniform(0.7, 1.3)) if current[at] else 400
            if at < len(t) and current[at] > 60:
                spikes.append(at)
        shape = 95 * np.exp(-np.arange(60) / 9.0) - 12 * np.exp(-np.arange(60) / 40.0)
        for k in spikes:
            vm[k:k + 60] += shape[:len(vm) - k]
        channels = [{"name": "Vm", "units": "mV", "per_bit": 0.01}, {"name": "Im", "units": "pA", "per_bit": 0.05}]
        w = StreamWriter(folder / "S1-T7", "patch", rate, channels, 0, "made up", "patch", rise=0)
        w.write(np.stack([vm / 0.01, (current + rng.normal(0, 3, len(t))) / 0.05], axis=1).round().astype(np.int16))
        w.close(len(t))
        activity, kernel = np.zeros(seconds * fps), np.exp(-np.arange(2 * fps) / (0.5 * fps))
        for k in spikes:
            n = k * fps // rate
            activity[n:n + len(kernel)] += kernel[:len(activity) - n]
        y, x = np.mgrid[:200, :200]
        spot, light = np.exp(-((x - 90) ** 2 + (y - 105) ** 2) / 900.0), 3000 + 1500 * np.exp(-((x - 100) ** 2 + (y - 100) ** 2) / 9000.0)
        movie = WidWriter(folder / "S1-T7_ch525.wid")
        for a in activity:
            movie.write((light * (1 + 0.012 * a * spot) + rng.normal(0, 40, light.shape)).astype(np.uint16))
        movie.close()
        (folder / "S1-T7_ch525.wii").write_text(f"FrameRate = {fps}\n")
        p.page("Playback", 2)
        until(lambda: page._rec is not None, "the made-up recording")
        page.keep.setCurrentIndex(0)
        page.regions[:] = [Region("R1", "circle", 90, 105, radius=22), Region("R2", "circle", 160, 40, radius=18)]
        page._regions_changed()
        e = page.ephys
        for button in (e.over_btn, e.back_btn):
            if not button.isChecked():
                button.click()
        e.other.setCurrentIndex(e.other.findText("Im"))
        e._chosen("other", "Im")
        page._go(260)
        p.auto_contrast(page.panels)
        pump(2)
        p.shot("playback_ephys")
    finally:
        p.close()


def _eye(folder: Path, base: str, seconds: float, fps: float = 20) -> None:
    """Files of the behaviour camera, with the drawn eye of the simulated one. The points are where it was drawn."""
    from pyris.drivers.behaviour_camera.simulated import SimulatedBehaviourCamera
    from pyris.engine.behaviour import eyefile
    from pyris.engine.behaviour.settings import BEHAVIOUR
    camera = SimulatedBehaviourCamera({**BEHAVIOUR, "simulation": {**BEHAVIOUR["simulation"], "width": 480, "height": 360, "fps": fps}})
    camera.open()
    rng, parts, others = np.random.default_rng(1), ("pupil", "whisker_pad"), ("pupil_diameter", "pupil_long_axis", "pupil_short_axis", "pupil_angle")
    images, points = eyefile.EyeWriter(folder / f"{base}.eye"), eyefile.PointsWriter(folder / f"{base}_eye_points.csv", parts, others)
    pad = np.cumsum(rng.normal(0, 1, (int(seconds * fps), 2)), axis=0) * 0.4
    for n in range(int(seconds * fps)):
        ms, eye = 1000 * (n + 0.5) / fps, camera.truth(n)
        images.write(camera.draw(n), ms, ms)
        d = eye["diameter"] + rng.normal(0, 0.4)
        points.write(n, n, ms, ms, 20.0, np.array([(eye["x"], eye["y"], 0.98), (96 + pad[n, 0] % 12, 290 + pad[n, 1] % 9, 0.9)]), (d, d, d, 0))
    images.close()
    points.close()
    pulses = eyefile.PulseWriter(folder / f"{base}_eye_stim.csv")
    for t in np.arange(4, seconds - 1, 6):
        pulses.write("Laser 594", t, t + 1)
    pulses.close()
    tracking = {"images": int(seconds * fps), "parts": parts, "others": others, "pupil_points": [], "clicked": [], "settings": {"method": "pupil"}}
    (folder / f"{base}_eye.json").write_text(json.dumps({"program": "pyRIS behaviour camera", "started_by": "signal", "seconds": seconds, "image_size": [480, 360],
                                                         "saved": {"ending": "eye", "format": "eye", "region": None}, "tracking": tracking, "problems": []}))


def _photometry(folder: Path, base: str, seconds: float, rate: int = 1000) -> None:
    """Files of the auxiliary recorder with the fibre photometry: two lights in turn, and transients that only the second one shows."""
    from pyris.engine.auxrec.lvdfile import LvdWriter
    rng, before, names = np.random.default_rng(2), rate, ("405 nm", "561 nm")
    n = int((seconds + 2) * rate)
    w = LvdWriter(folder / f"{base}.lvd", rate, 1, datetime.datetime.now(), 10.0)
    w.write(np.zeros((n, 1)))
    w.close()
    about = {"pyris.samples_before_trigger": before, "pyris.samples_trigger_high": int(seconds * rate), "auxrec.channel0": "FiberPhotometry",
             "pyris.photometry.light0": names[0], "pyris.photometry.light0.control": 1, "pyris.photometry.light0.wavelength_nm": 405,
             "pyris.photometry.light1": names[1], "pyris.photometry.light1.control": 0, "pyris.photometry.light1.wavelength_nm": 561}
    (folder / f"{base}.ach").write_text("\n".join(f'{name} = "{value}"' for name, value in about.items()))
    activity, lines = 0.0, ["light,time_s,volts,dark_volts"]
    for k, at in enumerate(np.arange(0.005, n / rate - 0.03, 0.030)):
        activity = 0.985 * activity + (rng.random() < 0.012) * rng.uniform(0.04, 0.12)
        bleach, moves = np.exp(-at / 300), 1 + 0.02 * np.sin(at)
        for name, delay, volts in ((names[0], 0, 0.8), (names[1], 0.015, 1.6 * (1 + activity))):
            lines.append(f"{name},{at + delay:.6f},{volts * bleach * moves + rng.normal(0, 0.003):.6f},0.01")
    (folder / f"{base}_photometry.csv").write_text("\n".join(lines) + "\n")


def playback_camera(shots: Path) -> None:
    """The data viewer with made-up files of the behaviour camera: beside images of the microscope, and with fibre photometry instead of them."""
    from pyris.engine.playback import Region
    from pyris.engine.widfile import WidWriter
    rng, fps, seconds, folder = np.random.default_rng(3), 20, 24, WORK / "rig2-wf-1c"
    p = Program(folder, shots)
    page = p.w.playback
    try:
        _eye(folder, "S1-T8", seconds)
        y, x = np.mgrid[:200, :200]
        spot, light = np.exp(-((x - 90) ** 2 + (y - 105) ** 2) / 900.0), 3000 + 1500 * np.exp(-((x - 100) ** 2 + (y - 100) ** 2) / 9000.0)
        movie = WidWriter(folder / "S1-T8_ch525.wid")
        for t in np.arange(seconds * fps) / fps:
            movie.write((light * (1 + 0.05 * np.exp(-((t - 4) % 6) / 0.8) * (t > 4) * spot) + rng.normal(0, 40, light.shape)).astype(np.uint16))
        movie.close()
        (folder / "S1-T8_ch525.wii").write_text(f"FrameRate = {fps}\n")
        p.page("Playback", 1)
        until(lambda: page._rec is not None and page.cameras.cameras, "the made-up recording")
        page.keep.setCurrentIndex(0)
        page.regions[:] = [Region("R1", "circle", 90, 105, radius=22)]
        page._regions_changed()
        e = page.ephys
        e.channel.choose(["Camera Pupil diameter", "Camera Pupil x", "Camera Pupil y"])
        e._chosen("channels", e.channel.chosen)
        page._go(210)
        p.auto_contrast(page.panels)
        pump(2)
        p.shot("playback_camera")
        _eye(folder, "S1-T9", seconds)
        _photometry(folder, "S1-T9", seconds)
        page.refresh()
        page.table.selectRow(0)
        until(lambda: page._rec is not None and page._rec.base == "S1-T9" and page.cameras.cameras, "the recording without images")
        page._go(1000)
        pump(2)
        p.shot("playback_photometry")
    finally:
        p.close()


def playback_responses(shots: Path) -> None:
    """The mean response around each train of made-up TMS pulses, 2 s on and 8 s off, of two ROIs and four electrodes."""
    from pyris.engine.ephys.oefile import StreamWriter
    from pyris.engine.playback import Region
    from pyris.engine.widfile import WidWriter
    rng, rate, fps, seconds, trains = np.random.default_rng(5), 1000, 20, 125, np.arange(5, 125, 10.0)
    p = Program(WORK / "rig2-wf-1c", shots)
    page, folder = p.w.playback, WORK / "rig2-wf-1c"
    try:
        def since(t):  # s since the last train began
            return t - np.r_[-1e3, trains][np.searchsorted(trains, t, side="right")]
        s = since(np.arange(seconds * rate) / rate)
        evoked = -60 * np.exp(-((s - 0.12) / 0.05) ** 2) + 35 * np.exp(-((s - 0.35) / 0.12) ** 2)
        slow = np.stack([np.convolve(rng.normal(size=len(s)), np.ones(40) / 6, "same") * 12 for _ in range(4)], axis=1)
        w = StreamWriter(folder / "S1-T10", "LFP", rate, [{"name": f"CH{k + 1}", "units": "uV", "per_bit": 0.195} for k in range(4)], 0, "made up", "LFP", rise=0)
        w.write(((evoked[:, None] * [1, 0.7, 0.4, -0.3] + slow) / 0.195).round().astype(np.int16))
        w.close(len(s))
        on = (trains[:, None] + np.arange(20) / 10).ravel()
        (folder / "S1-T10_estim.csv").write_text("module,signal,on_s,off_s,shape,volts,current_ua\n" + "".join(f"tms,trigger,{t:.3f},{t + 0.001:.3f},ttl,,\n" for t in on))
        y, x = np.mgrid[:200, :200]
        a, b = (np.exp(-((x - i) ** 2 + (y - j) ** 2) / 700.0) for i, j in ((90, 105), (150, 50)))
        light, movie = 3000 + 1500 * np.exp(-((x - 100) ** 2 + (y - 100) ** 2) / 9000.0), WidWriter(folder / "S1-T10_ch525.wid")
        for t in since(np.arange(seconds * fps) / fps):
            up = (1 - np.exp(-t / 0.4)) * (np.exp(-(t - 2) / 1.2) if t > 2 else 1) if t < 20 else 0
            movie.write((light * (1 + 0.06 * up * rng.uniform(0.7, 1.3) * a - 0.03 * up * b + 0.004 * rng.normal()) + rng.normal(0, 40, light.shape)).astype(np.uint16))
        movie.close()
        (folder / "S1-T10_ch525.wii").write_text(f"FrameRate = {fps}\n")
        page.engine.cfg["display"]["responses"].update(on=True)
        p.page("Playback", 2)
        until(lambda: page._rec is not None and page._rec.base == "S1-T10" and page.ephys.names, "the made-up recording")
        page.responses.button.setChecked(True)
        page.keep.setCurrentIndex(0)
        page.regions[:] = [Region("R1", "circle", 90, 105, radius=16), Region("R2", "circle", 150, 50, radius=16)]
        page._regions_changed()
        page.ephys.channel.choose(list(page.ephys.names))
        page.ephys._chosen("channels", page.ephys.channel.chosen)
        page._go(130)
        p.auto_contrast(page.panels)
        until(lambda: page.responses.status.text().startswith("Mean of"), "the responses")
        pump(2)
        p.shot("playback_responses")
    finally:
        p.close()


def ephys_dbs(shots: Path) -> None:
    """xdaq-lfp: DBS at two places with frequencies of their own, and at a third one at the peak of theta, during a recording; then the rule for that."""
    from pyris.engine.config import load_config
    from pyris.engine.ephys.engine import EphysEngine
    from pyris.gui.ephys.window import EphysWindow
    cfg = load_config(ROOT / "rigs" / "xdaq-lfp" / "rig.yaml")
    cfg.update(_simulate=True, save_folder=str(WORK / "lfp"), records_folder=str(WORK / "lfp_records"),
               test_stack_id_folder=str(WORK / "lfp_ids"), _path=str(WORK / "xdaq-lfp" / "rig.yaml"))
    cfg["simulation"].update(first_s=5, high_s=30, period_s=40)
    w = EphysWindow(EphysEngine(cfg))
    w.show()
    try:
        until(lambda: w.engine.listening, "the electrodes")
        s = w.engine.stim
        s.use("dbs", True)
        s.change("dbs", sites=[
            {"electrode": "1-7", "back": "1-8", "current_ua": 80.0, "phase_us": 100.0, "inter_hz": 130.0, "train_on_s": 2.0, "train_off_s": 1.0, "trains": 3},
            {"electrode": "1-12", "current_ua": 40.0, "phase_us": 200.0, "gap_us": 100.0, "inter_hz": 5.0, "pulses_per_burst": 4, "intra_hz": 100.0,
             "start_delay_s": 2.0, "train_on_s": 6.0},
            {"electrode": "1-15", "start": "event", "current_ua": 50.0, "inter_hz": 100.0, "train_on_s": 0.05}])
        w.engine.apply({
            "event_detectors": [{"name": "Theta peak", "kind": "phase", "channel": cfg["channels"][2]["name"], "on": True, "learn_s": 1.0}],
            "closed_loop": {**cfg["closed_loop"], "on": True, "latency_ms": 3.0, "rules": [{  # a busy computer keeps its live view, too
                "name": "At the peak of theta", "on": True, "detector": "Theta peak", "spike_unit": 0, "output": "DBS 1-15", "delay_ms": 0.0, "width_ms": 10.0,
                "pulses": 1, "frequency_hz": 20.0, "amplitude": 0.0, "probability": 1.0, "wait_s": 0.5, "most": 0, "gate": "", "gate_above": 0.0,
                "recording_only": True}]}})
        s.arm("dbs")
        w.stim_views["dbs"].fill(2)
        w.rules.fill(0)
        w.show_page("Stim")
        until(lambda: w.engine.state == "recording", "the recording")
        pump(4)
        w.grab().save(str(shots / "ephys_dbs.png"))
        w.show_page("Ephys")
        w.parts.setCurrentIndex(w.part_names.index("Closed loop"))
        pump(1)
        w.stack.currentWidget().ensureWidgetVisible(w.rules.form)
        pump(1)
        w.grab().save(str(shots / "ephys_dbs_rule.png"))
    finally:
        w._may_close = True
        w.close()
        w.deleteLater()


def stim(shots: Path) -> None:
    """The Stim page of the auxiliary recorder: ECT and TMS in one experiment, the opto line not used; photoconversion; sound; tTIS and tDCS; then a module with the function generator. The lines are examples."""
    from pyris.engine.auxrec.engine import AuxRecEngine
    from pyris.engine.config import load_config
    from pyris.gui.auxrec.window import AuxRecWindow
    cfg = load_config(ROOT / "rigs" / "rig4-2p-aux" / "rig.yaml")
    cfg.update(_simulate=True, _path=str(WORK / "stim.yaml"), save_folder=str(WORK / "stim"), test_stack_id_folder=str(WORK / "stim_ids"))
    cfg["hardware"]["sound_out"] = "simulated"  # the setup itself has no sound card
    cfg["simulation"].update(first_s=60)
    w = AuxRecWindow(AuxRecEngine(cfg))
    w.show()
    try:
        s = w.engine.stim
        until(lambda: w.engine.listening and s.high is False, "the recorder")
        s.set_lines("ect", "aux", trigger="Dev2/port0/line8", eeg_off="Dev2/port0/line9")
        s.set_lines("tms", "aux", trigger="Dev2/port0/line10")
        s.add("ect")
        s.add("tms")
        s.change("ect", start_delay_s=2.0, pulse_ms=500.0)
        s.change("tms", start_delay_s=4.0, pulses_per_burst=3, inter_hz=5.0, train_on_s=2.0, train_off_s=1.0, trains=2)
        s.arm("ect")
        s.arm("tms")
        s.set_device("tms", channel="")
        w.show_page("Stim")
        w.stim_page.select("tms")
        pump(6)  # the top bar has its first numbers after a few seconds
        w.grab().save(str(shots / "stim_viewer.png"))
        w.stim_page.show_view("Settings")
        w.stim.select("tms")
        pump(1)
        w.grab().save(str(shots / "stim.png"))
        from pyris.gui.stim_timing import Requirements
        box = Requirements(s, "tms", 10.0, True, w)
        box.show()
        pump(0.5)
        box.grab().save(str(shots / "stim_timing.png"))
        box.close()
        w.show_page("Devices")
        pump(1)
        w.added_pages["Devices"].page.choices["stimulation"].select("opto")
        pump(0.5)
        w.grab().save(str(shots / "aux_devices.png"))
        w.show_page("Stim")
        for key in ("ect", "tms"):
            s.take_off(key)
        s.add("opto")
        s.set_lines("opto", "aux", trigger="Dev2/ao3", control="Dev2/port0/line11", mismatch="Dev2/port0/line12")
        s.change("opto", when="trials", trials=30, durations_s="1, 2", powers="25, 50, 100", share_with=1, share_mismatch=1, seed=1)
        s.arm("opto")
        w.stim.select("opto")
        w.stim.refresh()
        pump(1)
        w.grab().save(str(shots / "stim_opto_trials.png"))
        s.take_off("opto")
        s.add("photoconversion")
        s.set_lines("photoconversion", "aux", trigger="Dev2/port0/line7", galvo_x="Dev2/ao0", galvo_y="Dev2/ao1")
        s.change("photoconversion", when="running", cm_per_v=10.0, x1_v=-0.8, x2_v=0.8)  # the calibration and the places are examples
        s.arm("photoconversion")
        w.stim.select("photoconversion")
        w.stim.refresh()
        pump(1)
        w.grab().save(str(shots / "stim_photoconversion.png"))
        s.take_off("photoconversion")
        s.set_lines("sound", "aux", trigger="Dev4/ao14")
        s.change("sound", volts="0.17, 0.45, 0.23, 0.18", level_db=70.0, repeats=3, shuffle=1)  # the level is an example
        s.use("sound", True)
        s.arm("sound")
        w.sensory.show_view("Settings")
        w.sensory.settings_list.show_section("Sound")
        w.show_page("VR")
        w.sensory.sound.select("sound")
        w.sensory.sound.refresh()
        pump(1)
        w.grab().save(str(shots / "stim_sound.png"))
        s.change("sound", timed="trains", pulse_ms=50.0, pulses_per_burst=3, intra_hz=10.0, inter_hz=1.0, train_on_s=4.0, train_off_s=2.0, trains=4, shuffle=0)
        s.arm("sound")
        w.sensory.sound.refresh()
        pump(1)
        w.grab().save(str(shots / "stim_sound_trains.png"))
        s.take_off("sound")
        w.show_page("Stim")
        s.set_lines("photoconversion", "aux", galvo_x="", galvo_y="")
        s.set_lines("ttis", "aux", trigger="Dev2/ao0", pair2="Dev2/ao1", ma_per_v_1=1.0, ma_per_v_2=1.0, highest_ma=0.25)  # the stimulators and the limit are examples
        s.add("ttis")
        s.change("ttis", ma_1=0.125, ma_2=0.125, blocks=3)
        s.arm("ttis")
        w.stim.select("ttis")
        w.stim.refresh()
        pump(1)
        w.grab().save(str(shots / "stim_ttis.png"))
        s.take_off("ttis")
        s.set_lines("tdcs", "aux", trigger="Dev2/ao2", ma_per_v=0.1, highest_ma=0.25)
        s.add("tdcs")
        s.change("tdcs", ma=0.1, on_s=600.0, area_mm2=12.0)
        w.stim.select("tdcs")
        w.stim.refresh()
        pump(1)
        w.grab().save(str(shots / "stim_tdcs.png"))
        s.take_off("tdcs")
        s.set_lines("tdcs", "aux", trigger="")
        w.stim.new_module()
        key = w.stim.shown
        s.edit(key, "LED ramp", "analog", 0, 5)
        s.set_lines(key, "aux", trigger="Dev2/ao2")
        s.change(key, steps=[{"start_delay_s": 1.0, "shape": "ramp_up", "volts": 4.0, "pulse_ms": 500.0, "inter_hz": 2.0, "train_on_s": 1.5},
                             {"start_delay_s": 1.0, "shape": "raised_sine", "volts": 3.0, "pulse_ms": 100.0, "inter_hz": 10.0, "train_on_s": 2.0}])
        s.add(key)
        s.arm(key)
        w.stim._modules_changed(key)
        w.stim.generator.table.setCurrentCell(1, 0)
        pump(1)
        w.grab().save(str(shots / "stim_generator.png"))
    finally:
        w._may_close = True
        w.close()
        w.deleteLater()


def _imaging_of_main():
    """(engine of rig4-2p with three ROIs, what gives its data to other computers): as on Main, over the network of this computer."""
    from pyris.engine.config import load_config
    from pyris.engine.playback import Region
    from pyris.engine.triggers.link import Giver
    from pyris.engine.triggers.live import Hub
    from pyris.engine.twophoton.engine import TwoPhotonEngine
    cfg = load_config(ROOT / "rigs" / "rig4-2p" / "rig.yaml")
    folders = {k: str(WORK / "triggers_main" / k) for k in ("save_folder", "records_folder", "lost_frames_folder", "test_stack_id_folder")}
    cfg.update(_simulate=True, _path=str(WORK / "rig4-2p" / "rig.yaml"), min_free_disk_gb=0, **folders)
    e = TwoPhotonEngine(cfg)
    e.wait_ready()
    e.set_laser_shutter(True)
    e.set_power(15)
    for k in range(len(e.channels)):
        e.set_pmt(k, True)
    e.set_regions([Region(f"ROI {k + 1}", "circle", x, y, radius=9) for k, (x, y) in enumerate(((250, 130), (330, 220), (180, 300)))])
    e.start_live()
    hub = Hub()  # of its own, as in another program
    hub.offer(e)
    return e, Giver(0, place="Main", hub=hub)


def triggers(shots: Path) -> None:
    """The Stim page with TMS that waits for a lick, the window for a script, and the behaviour events. The lines are examples."""
    from pyris.engine.behaviour.engine import BehaviourEngine
    from pyris.engine.triggers.live import hub
    from pyris.engine.auxrec.engine import AuxRecEngine
    from pyris.engine.config import load_config
    from pyris.gui.auxrec.window import AuxRecWindow
    cfg = load_config(ROOT / "rigs" / "rig4-2p-aux" / "rig.yaml")
    for name in ("rig4-2p", "rig4-2p-aux"):  # their names say which setup it is
        (WORK / name).mkdir(parents=True, exist_ok=True)
    main, giver = _imaging_of_main()
    polls = QtCore.QTimer(interval=30)  # in place of its window
    polls.timeout.connect(main.poll)
    polls.start()
    cfg.update(_simulate=True, _path=str(WORK / "rig4-2p-aux" / "rig.yaml"), save_folder=str(WORK / "triggers"), test_stack_id_folder=str(WORK / "triggers_ids"))
    cfg["rig"]["training"] = True  # rig 4 itself does not show this page
    cfg["behaviour"] = {}  # the camera of this picture is the one above
    cfg["traces"]["from"] = f"127.0.0.1:{giver.port}"
    cfg["channels"].append({"name": "Lick", "input": "ai15", "values": "[0 5]", "key": "[off, on]", "description": "Lick detector at the spout"})
    cfg["simulation"].update(first_s=75, high_s=60)
    eye = load_config(ROOT / "rigs" / "behaviour-camera" / "rig.yaml")
    eye.update(_simulate=True, save_folder=str(WORK / "behaviour"), test_stack_id_folder=str(WORK / "behaviour_ids"))
    eye["tracking"].update(method="pupil", region=[150, 20, 450, 420])
    eye["tracking"]["pupil"]["pad"] = [20, 290, 160, 160]
    eye["training"]["labels_folder"] = str(WORK / "behaviour_labels")
    camera = BehaviourEngine(eye)
    camera.wait_ready()
    camera.listen()
    hub.offer(camera)
    w = AuxRecWindow(AuxRecEngine(cfg))
    w.show()
    try:
        s, v = w.engine.stim, w.engine.events
        until(lambda: w.engine.listening and s.high is False, "the recorder")
        s.set_lines("tms", "aux", trigger="Dev2/port0/line10")
        s.add("tms")
        s.change("tms", start_delay_s=0.0, pulses_per_burst=3, inter_hz=5.0, train_on_s=2.0, trains=1)
        s.set_trigger("tms", starts="trace", channel="Lick", level_v=2.0, gap_s=10.0, after_s=30.0, most=20)
        s.arm("tms")
        w.show_page("Stim")
        w.stim_page.show_view("Settings")
        w.stim.select("tms")
        pump(6)
        w.grab().save(str(shots / "stim_trigger.png"))
        w.show_page("Settings")
        w.settings.nav.setCurrentRow(next(i for i in range(w.settings.nav.count()) if w.settings.nav.item(i).text() == "Triggers"))
        pump(0.5)
        w.grab().save(str(shots / "settings_triggers.png"))
        w.show_page("Stim")
        s.disarm("tms")
        w.stim.refresh()
        fields = w.stim.trigger
        fields.starts.setCurrentIndex(fields.starts.findData("script"))
        fields.starts.activated.emit(fields.starts.currentIndex())
        window = fields.window_of_script
        window.edit.setPlainText("""SECONDS = 1.0  # so much of each trace


def trigger(Lick, Imaging_ROI_2_ch525, new, time_s):
    "A lick while the second cell is active."
    licks = Lick[-new:].max() > 2.0
    cell = Imaging_ROI_2_ch525
    active = cell[-1] > 1.02 * cell.mean()
    return licks and active and time_s[-1] > 0
""")
        pump(12)  # so much is tried
        window.try_btn.click()
        until(lambda: not window._trying, "the try", 60)
        pump(0.5)
        window.grab().save(str(shots / "trigger_script.png"))
        window.close()
        s.take_off("tms")
        for key, line, ms, t in (("puff", "Dev1/ctr0", 100.0, {"channel": "Perturbation", "level_v": 0.5, "gap_s": 5.0}), ("water_a", "Dev1/ctr1", 40.0, {"channel": "Lick", "gap_s": 2.0})):
            v.add(key)
            v.set_line(key, line)
            v.change(key, ms=ms)
            v.set_trigger(key, **t)
            v.arm(key)
        w.show_page("Training")
        w.training.views.setCurrentIndex(1)
        until(lambda: w.engine.state == "recording" and v.counts.get("puff", 0) > 1, "the events", 120)
        pump(0.5)
        w.grab().save(str(shots / "behaviour_events.png"))
    finally:
        w._may_close = True
        w.close()
        w.deleteLater()
        hub.withdraw(camera)
        polls.stop()
        giver.close()
        camera.shutdown()
        main.shutdown()


def vr(shots: Path) -> None:
    """rig4-2p-aux vr: gratings all around, both tunnels, patches on the walls and sparse noise."""
    from pyris.engine.config import load_config
    from pyris.engine.vr.engine import VREngine
    from pyris.gui.vr.window import VRWindow
    cfg = load_config(ROOT / "rigs" / "rig4-2p-aux" / "vr" / "rig.yaml")
    cfg.update(_simulate=True, stimulus="gratings", stimulus_file=str(WORK / "vr_stimulus.json"))
    cfg["gratings"].update(gap_s=[0.2, 0.2], stimulus_s=[60.0, 60.0])
    w = VRWindow(VREngine(cfg))
    w.show()
    try:
        until(w.rec_btn.isEnabled, "the devices")
        w.rec_btn.click()
        pump(3)
        w.setFocus()
        pump(0.2)
        w.grab().save(str(shots / "vr.png"))
        cfg["wall_patches"].update(gap_s=[0.2, 0.2], stimulus_s=[60.0, 60.0])
        for kind in ("tunnel_2d", "lfm", "wall_patches", "sparse_noise"):
            w.kind.setCurrentIndex(w.kind.findData(kind))
            w.rec_btn.click()
            pump(3.2)
            w.grab().save(str(shots / f"vr-{kind.replace('_', '-')}.png"))
    finally:
        w._may_close = True
        w.cfg["_path"] = str(WORK / "rig.yaml")  # no setting of this PC is touched
        w.close()
        w.deleteLater()


def behaviour(shots: Path) -> None:
    """behaviour-camera: a simulated eye during its second recording, followed without a network. And the window in which body parts are clicked."""
    from pyris.engine.behaviour.engine import BehaviourEngine
    from pyris.engine.config import load_config
    from pyris.gui.behaviour.window import BehaviourWindow
    cfg = load_config(ROOT / "rigs" / "behaviour-camera" / "rig.yaml")
    cfg.update(_simulate=True, save_folder=str(WORK / "behaviour"), test_stack_id_folder=str(WORK / "behaviour_ids"))
    cfg["simulation"].update(first_s=2, high_s=8, period_s=11)
    cfg["tracking"].update(method="pupil", region=[150, 20, 450, 420])
    cfg["tracking"]["pupil"]["pad"] = [20, 290, 160, 160]
    cfg["training"]["labels_folder"] = str(WORK / "behaviour_labels")
    w = BehaviourWindow(BehaviourEngine(cfg))
    w.show()
    try:
        until(lambda: len(w.engine.recordings) == 1 and w.engine.state == "recording" and w.engine.now["images"] > 200, "the recordings")
        w.folder_edit.setText("D:/RawData")  # shown only
        pump(0.3)
        w.grab().save(str(shots / "behaviour_camera.png"))
        w.add_btn.click()
        until(lambda: w.points_window.still is not None and w.points_window.still.image is not None, "a still image")
        for part, x, y in (("eye corner", 230, 226), ("fur", 150, 100)):
            w.points_window.place(part, x, y)
        pump(0.5)
        w.points_window.grab().save(str(shots / "behaviour_points.png"))
    finally:
        w._may_close = True
        w.cfg["_path"] = str(WORK / "rig.yaml")  # no setting of this PC is touched
        w.close()
        w.deleteLater()


def vrcontrol(shots: Path) -> None:
    """rig4-2p-aux vrcontrol: feedback with perturbations."""
    from pyris.engine.config import load_config
    from pyris.engine.vrcontrol.engine import VRControlEngine
    from pyris.gui.vrcontrol.window import VRControlWindow
    cfg = load_config(ROOT / "rigs" / "rig4-2p-aux" / "vrcontrol" / "rig.yaml")
    cfg.update(_simulate=True, vr_controller_file=str(WORK / "vr_controller.json"))
    cfg["perturbation"].update(on=True, mean_interval_s=2.0, range_s=0.0)
    w = VRControlWindow(VRControlEngine(cfg))
    w.show()
    try:
        until(w.rec_btn.isEnabled, "the devices")
        w.rec_btn.click()
        pump(5.5)
        w.setFocus()
        pump(0.2)
        w.grab().save(str(shots / "vrcontrol.png"))
    finally:
        w._may_close = True
        w.cfg["_path"] = str(WORK / "rig.yaml")  # no setting of this PC is touched
        w.close()
        w.deleteLater()


def twophoton(shots: Path) -> None:
    """rig2-2p: recording, z series with both channels in one image, opto stimulation, and a reference found again."""
    from pyris.engine.opto import make_sequence
    p = TwoPhoton(shots)
    try:
        w, e = p.w, p.engine
        p.live(2)
        p.regions_on_cells(5)
        for x, y, z in ((60, -40, 150), (-50, 45, 185), (0, 0, 150)):
            p.go(x=float(x), y=float(y), z_fine=float(z))
            if (x, y) != (0, 0):
                p.save_here()
        w.stage.zero.click()
        w.acq.duration.setValue(16)
        p.record(13)
        p.shot("twophoton_acquire")
        p.idle()
        reference = max((WORK / "rig2-2p" / "records" / "0").glob("*_rois.json"))
        p.page("Playback")
        until(lambda: w.playback._rec is not None and w.playback._rec.movies[0].n > 300, "the recording", 20)
        w.playback._go(400)
        pump(4)
        p.shot("twophoton_playback")

        # a z series with a series at each depth, power and gain following the depth
        p.page("Acquire")
        w.acq.set_type("time_z")
        w.acq._set_here("start")
        p.go(z_fine=230.0)
        w.acq._set_here("stop")
        w.acq.comp_power.setChecked(True)
        w.acq.step.setValue(10)
        w.acq.frames.setValue(20)
        w.acq.interval.setValue(0)
        w.acq.repeats.setValue(2)
        w.overlay_btn.click()
        p.shot("twophoton_z_series_settings")
        p.record(3)
        p.shot("twophoton_z_series")
        p.idle()
        w.overlay_btn.click()
        first = w.playback._rec.base
        p.page("Playback")
        until(lambda: w.playback._rec is not None and w.playback._rec.base != first, "the z series", 20)
        w.playback._go(60)
        pump(3)
        p.shot("twophoton_playback_z_series")
        p.page("Acquire")

        w.acq.set_type("time")
        w.acq.duration.setValue(60)
        p.go(z_fine=150.0)
        p.page("Stim")
        p.w.stim.select("opto")
        w.opto.live_btn.click()
        e.opto_plan.events = make_sequence([], 0, 1, times=[5, 12.5, 20, 31, 44], pulse_ms=15, freq_hz=20, n_pulses=20,
                                           power_mw=20)
        w.opto.refresh()
        pump(3)
        p.shot("twophoton_opto")
        w.opto.live_btn.click()
        p.idle()
        p.page("Optics")
        w.optics.show_view(1)
        p.shot("twophoton_light_path")
    finally:
        p.close()

    p = TwoPhoton(shots, tissue=(25, -18, 9, 0))
    try:
        w, e = p.w, p.engine
        p.live(1)
        w.locations.load(reference)
        w.place.more.setChecked(True)
        for button in (w.find.calibrate, w.find.measure):
            until(button.isEnabled, "the button")
            button.click()
            until(lambda: e.finder.busy or e.finder.error, "the start")
            until(lambda: not e.finder.busy, "the reference", 90)
            if e.finder.error:
                raise RuntimeError(e.finder.error)
        if e.finder.result is None or not e.finder.result.clear:
            raise RuntimeError("the reference was not found")
        pump(8)
        p.shot("twophoton_find_reference")
        w._stop()
        p.idle()
    finally:
        p.close()


def train_models(shots: Path) -> None:
    """The page Training of the window that belongs to no setup, with made-up numbers: nothing is trained here."""
    from pyris.engine.quests import networks, training
    from pyris.engine.quests.desk import Desk
    from pyris.gui.quests.window import TrainWindow
    import numpy as np

    from pyris.engine.quests import files
    from pyris.engine.quests.play import Play
    folder = WORK / "training"
    for game, people in (("spines", {"Anna": 61, "Bruno": 30}), ("cells", {"Anna": 48}), ("pose", {"Anna": 12})):
        for k, who in enumerate(who for who, n in people.items() for _ in range(n)):
            q = files.Question(game, "rig2-2p", f"S{k}", np.zeros((3, 9, 9), np.int16), name=files.name_for(f"S{k}", 0), um=(1.0, 1.0))
            files.write_answer(folder, q, Play(q).answer(who))
    first = WORK / "first.onnx"
    first.write_bytes(b"made up")
    for game, answers, results in (("spines", 84, ((61, 39, 14), (78, 22, 11))), ("cells", 48, ())):
        networks.put(folder, game, first, {"images": 0})
        for right, missed, wrong in results:
            networks.put(folder, game, first, {"answers": answers, "new": {"right": right, "missed": missed, "wrong": wrong}})
    networks.say(folder, "spines", state="done", better=True, words="It is used from now on", answers=84)
    networks.say(folder, "cells", state="training", done=0.4, answers=48, before=0, computer="another computer")
    work = training.Training(folder, kept=WORK / "training.json", python=lambda: None)
    w = TrainWindow("Anna", Desk(folder, networks_here=WORK / "copies", kept=WORK / "answers"), work)
    try:
        w.tabs.setCurrentIndex(1)
        w.show()
        until(lambda: work.looked and work.programs[1] == training.NOT_FOUND, "the shared folder")
        work._line("[14:02:11] Graphics card: made up")
        pump(1)
        w.grab().save(str(shots / "quests_training.png"))
    finally:
        w.close()


def any_folder(shots: Path) -> None:
    """The data viewer that belongs to no setup, with the recordings of two animals in folders of their own, and the button for it in the start window."""
    from pyris.engine.viewer import Viewer
    from pyris.gui.profile_dialog import ProfileDialog
    from pyris.gui.viewer_window import ViewerWindow
    dialog = ProfileDialog()
    dialog.show()
    pump(0.5)
    dialog.grab().save(str(shots / "start_user.png"))
    dialog.close()
    root = WORK / "recordings"
    p = TwoPhoton(shots)
    try:
        p.live(1)
        p.w.acq.duration.setValue(10)
        for animal in ("AB_261224_001", "AB_261224_002"):
            before = set((WORK / "rig2-2p" / "data").glob("*"))
            p.record(1)
            p.idle()
            (root / animal).mkdir(parents=True)
            for f in set((WORK / "rig2-2p" / "data").glob("*")) - before:
                shutil.copy(f, root / animal)
    finally:
        p.close()
    w = ViewerWindow("", Viewer("", WORK / "viewer"))
    try:
        w.resize(1920, 1080)
        w.show()
        pump(0.5)
        w.grab().save(str(shots / "viewer_no_folder.png"))
        w.playback.choose_folder(str(root))
        page = w.playback
        until(lambda: page.table.rowCount() == 2, "the recordings")
        page.table.selectRow(1)
        until(lambda: 0 in page._frames, "the images")
        m = page._rec.movies[0]
        for x, y in ((0.4, 0.4), (0.6, 0.5)):
            page._region_drawn("circle", x * m.width, y * m.height, x * m.width + 20, y * m.height)
        page.keep.setCurrentIndex(page.keep.count() - 1)
        until(lambda: page.trace_status._label.text().startswith("Mean raw"), "the traces", 60)
        pump(1)
        w.grab().save(str(shots / "viewer_any_folder.png"))
    finally:
        w.close()


def _own_quests(desk) -> None:
    """Three that a lab could have described itself, with the images of mice that come with pyRIS."""
    import tifffile

    from pyris.engine.quests import files, own
    folder = WORK / "images of mice"
    folder.mkdir()
    for e in files.look(desk.start_folder, "pose").values():
        tifffile.imwrite(folder / f"{e.name}.tif", files.read(e.file).image[0])
    for q in (own.Quest("choice-behaviour", "What does it do?", "What does the mouse do?", "Grooming: a paw is at the snout.", choices=("sits", "runs", "grooms"), images=str(folder)),
              own.Quest("pose-lever", "Where is the lever?", points=("lever", "right_paw"), images=str(folder)),
              own.Quest("cells-nuclei", "Nuclei in slices", object="nucleus", images=str(folder))):
        own.write(desk.folder, q, new=True)


def quests(shots: Path) -> None:
    """The games with the images that come with pyRIS and with cells of a recording made here, and the tools for outlines."""
    from pyris.engine.quests import networks, sources
    from pyris.gui.quests.own_dialog import OwnDialog
    real = sources.shared_folder, sources.KEPT, networks.COPIES, networks.MODELS
    sources.shared_folder, sources.KEPT = lambda: (WORK / "quests", False), WORK / "quest_answers"
    networks.COPIES, networks.MODELS = WORK / "quest_networks", WORK / "models"
    p = TwoPhoton(shots)
    try:
        w = p.w
        p.live(1)
        w.save_boxes["ch610"].click()  # the cells are active in the other one, and without a network only such cells are found
        w.acq.duration.setValue(20)
        p.record(1)
        p.idle()
        p.page("Quests")
        until(lambda: w.quests.page is not None, "the page")
        page = w.quests.page

        def shot(name):  # it is not there while another program on this computer records, which may be a second run of this one
            until(lambda: page.play is not None and page.board.isVisible(), f"an image for {page.game}", 180)
            p.shot(f"quests_{name}")
        _own_quests(page.desk)
        page.desk.shelf.look()
        until(lambda: len(page.start.buttons) > 5, "the quests of the lab")
        p.shot("quests_start")
        for game, name in (("spines", "spines"), ("cells", "cells"), ("pose", "body_parts")):
            page.options.folder.setText(str(WORK / "rig2-2p" / "data"))
            (page.options.of_mine if name == "cells" else page.options.of_all).setChecked(True)
            page.choose(game)
            shot(name)
            if name != "body_parts":
                page.tools.open_btn.click()
                shot(f"{name}_tools")
                page.tools.close_btn.click()
                while page.play.stage == "mark":
                    page.say(1)
                shot(f"{name}_end")
        page.options_btn.click()
        pump(0.5)
        p.shot("quests_options", page.options)
        page.options.hide()
        page.options.of_all.setChecked(True)
        page.choose("choice-behaviour")
        shot("own")
        form = OwnDialog(page, page.desk.shelf, page.desk.shelf.quests["choice-behaviour"])
        form.folder.setText("//nas/lab/images of mice")
        form.show()
        pump(0.5)
        p.shot("quests_new", form)
        form.close()
    finally:
        p.close()
        sources.shared_folder, sources.KEPT, networks.COPIES, networks.MODELS = real


def twophoton_viewer(shots: Path) -> None:
    """What the data viewer opens for a two-photon recording: its cells as ROIs, and a z series in 3D. Without networks: none comes with pyRIS."""
    p = TwoPhoton(shots)
    try:
        w = p.w
        view = w.playback
        p.live(1)
        w.acq.duration.setValue(20)
        p.record(1)
        p.idle()
        p.page("Playback")
        until(lambda: view._rec is not None and view._rec.movies[0].n > 300 and view.cells_btn.isEnabled(), "the recording", 20)
        view.cells_btn.click()
        view.cells_window.find_btn.click()
        until(lambda: view.cells_window.job.state == "idle", "the cells", 120)
        p.shot("twophoton_cells_window", view.cells_window)
        view.cells_window.close()
        p.shot("twophoton_cells_found")
        first = view._rec.base
        p.page("Acquire")
        w.acq.set_type("z")
        w.acq._set_here("start")
        p.go(z_fine=p.engine.position()["z_fine"] + 40)
        w.acq._set_here("stop")
        w.acq.step.setValue(2)
        w.acq.frames.setValue(8)
        p.record(1)
        p.idle()
        p.page("Playback")
        until(lambda: view._rec is not None and view._rec.base != first and view.stack_btn.isVisible() and view.stack_btn.isEnabled(), "the z series", 20)
        view.stack_btn.click()
        window = view.stack_window
        until(lambda: window.view._image is not None and window.job.state == "idle", "the z series in 3D", 120)
        pump(1)
        p.shot("twophoton_3d", window)
        window.close()
    finally:
        p.close()


def shutter(rig: dict) -> None:
    rig["shutters"] = [{"name": "LED shutter", "line": "port0/line7", "mode": "auto", "covers": ["led:0", "led:1"]}]


def triggered(rig: dict) -> None:
    """Opto stimulation is only possible with cameras that the board triggers (#52)."""
    rig["board"].update(frames_started_by="board", camera_exposure_in=["", ""], recording_trigger_line="")  # its line is that of the trigger


PROGRAMS = {"widefield": ("rig1-wf-2c", shutter, (acquire, brain_areas, playback, other_pages, modes, files_and_profiles)),
            "opto": ("rig1-wf-optostim", triggered, (opto_pages,)),
            "small": ("rig2-wf-1c", lambda rig: None, (small_rig,))}
WINDOWS = {f.__name__: f for f in (any_folder, auxrec, behaviour, hologram, stim, triggers, ephys, ephys_electrodes, ephys_page, ephys_dbs, playback_ephys, playback_camera, playback_responses, four_setups, manipulator, quests, train_models, twophoton, twophoton_fret, twophoton_one_beam, twophoton_holograms,
                                   twophoton_images, twophoton_locations, twophoton_power, twophoton_psf, twophoton_miniscope, twophoton_scan_head, twophoton_viewer, vr, vrcontrol)}
PARTS = (*PROGRAMS, *WINDOWS)


def main() -> None:
    global WORK
    from labstyle import apply_plot_style, apply_style
    from pyris.engine import journal
    from pyris.gui.actions import Actions
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("folder", nargs="?")
    a.add_argument("--parts", default="", help=", ".join(PARTS))
    a = a.parse_args()
    parts = a.parts.split(",") if a.parts else PARTS
    if set(parts) - set(PARTS):
        raise SystemExit(f"There are these parts: {', '.join(PARTS)}")
    if a.parts:
        WORK = WORK.with_name(f"_screenshots_{parts[0]}")
    docs = ROOT / "docs" / "screenshots"
    if getpass.getuser().lower() in str(ROOT).lower():
        print(f"The pictures show the path {ROOT} with your user name. For the pages in docs take them from a clone in another folder.")
    out = Path(a.folder).resolve() if a.folder else ROOT / "data" / "screenshots"
    from pyris.gui.base_window import free_memory_between_events
    app = QtWidgets.QApplication([])
    memory = free_memory_between_events()  # noqa: F841, as the program does it
    apply_style(app)
    apply_plot_style()
    shutil.rmtree(WORK, ignore_errors=True)  # of a run that was interrupted
    from pyris.engine.ephys import host
    own = host.own_settings  # of the ephys setups that are pages of other programs: their details and settings would go into the folders of this PC
    host.own_settings = lambda *setup: {**own(*setup), "records_folder": str(WORK / "page_records"), "_path": str(WORK / "page.yaml")}
    try:
        shots = WORK / "shots"
        shots.mkdir(parents=True)
        journal.start(folder=WORK / "logs")  # its end is in the picture of a report
        actions = Actions(QtWidgets.QApplication.instance())  # noqa: F841 (it lives as long as this name)
        for name, change, steps in (PROGRAMS[k] for k in parts if k in PROGRAMS):
            p = Program(WORK / name, shots, change)
            try:
                for part in steps:
                    print(part.__name__, flush=True)
                    part(p)
            finally:
                p.close()
        for name in parts:
            if name in WINDOWS:
                print(name, flush=True)
                WINDOWS[name](shots)
                for of_one in ("rig2-2p", "rig2-wf-1c", "page_records"):
                    shutil.rmtree(WORK / of_one, ignore_errors=True)  # each starts without the files of the one before
        # only now, when every picture was made
        out.mkdir(parents=True, exist_ok=True)
        new = {f.name for f in shots.glob("*.png")}
        for f in shots.glob("*.png"):
            shutil.copy(f, out / f.name)
        pages = [ROOT / "README.md", *(ROOT / "docs").glob("*.md")]
        shown = {name for f in pages for name in re.findall(r"\]\((?:docs/)?screenshots/(\w+\.png)\)", f.read_text(encoding="utf-8"))}
        for name in shown if not (a.folder or a.parts) else ():
            shutil.copy(shots / name, docs / name)
        print(len(new), "pictures in", out)
    finally:
        journal.stop()
        shutil.rmtree(WORK, ignore_errors=True)


if __name__ == "__main__":  # the camera and board processes import this file too
    main()
