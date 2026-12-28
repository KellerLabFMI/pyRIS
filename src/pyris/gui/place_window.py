"""Auto ROIs of a widefield recording: a template of ROIs is laid on its mean image. Opened from the data viewer (engine: quests/auto_rois.py).

If a quest of the lab has taught a network where the template lies, that proposes the place. The user always sees it on the image and can move, turn and enlarge it. Only
"Use" makes ROIs of it; like drawn ones they are temporary. The recording is only read.
"""

from __future__ import annotations

import threading
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE, set_kind

from ..engine.quests import auto_rois, electrodes, look, placed_before, sources, template
from ..engine.quests.own_making import mean_of_movie
from . import theme
from .image_panel import transform
from .lay_window import LayWindow, Light


class Outlines(QtWidgets.QGraphicsPathItem):
    """All ROIs of a template, in its own units. Says which one is under the mouse."""

    def __init__(self):
        super().__init__()
        self.setAcceptHoverEvents(True)
        self._names, self._shapes = (), []

    def show_rois(self, rois: template.Template) -> None:
        path = QtGui.QPainterPath()
        self._names, self._shapes = rois.names, [QtGui.QPolygonF([QtCore.QPointF(x, y) for x, y in s]) for s in rois.shapes]
        for shape in self._shapes:
            path.addPolygon(shape)
            path.closeSubpath()
        self.setPath(path)

    def name_at(self, at: QtCore.QPointF) -> str:
        return next((n for n, s in zip(self._names, self._shapes) if s.containsPoint(at, QtCore.Qt.FillRule.OddEvenFill)), "")

    def shape(self):  # also inside of an outline
        path = QtGui.QPainterPath()
        path.addRect(self.path().boundingRect())
        return path

    def hoverMoveEvent(self, ev) -> None:
        self.setToolTip(self.name_at(ev.pos()))

BY_PROBE = "Only a proposal, by the electrodes: the probe often lies beside the midline. Drag it onto the vessel along the midline. Left and right cannot be told either"


class PlaceWindow(LayWindow):
    placed = QtCore.Signal(object)  # [Region] on the image of the first channel; empty: they are taken away

    def __init__(self, page):
        super().__init__(page, "Auto ROIs", "The template on the mean image of the recording",
                         "Drag: move. Then Shift and drag: turn and enlarge around the cross. Wheel: zoom. Arrow keys: one pixel. Space: outlines on and off")
        self.lies: np.ndarray | None = None  # from the units of the template to the pixels of the image
        self.rois: template.Template | None = None
        self._bare = False  # no electrodes were seen in this image
        self._probe = False  # some were
        self._instead = None  # what was chosen before the electrodes were seen and their template took its place
        self.named: template.Template | None = None  # the same with the names of the areas
        self.choice: auto_rois.Choice | None = None
        self._laid = False  # by the user or a network: another template goes to the same place of the brain
        self._before: list = []  # (where it lay, what was done), to take back
        self._earlier: list = []  # placed_before.Before, in which this template has a place
        self._carried = None  # where it was put by the vessels of an earlier recording
        self._last: dict = {}  # {(setup, template): where it was used last, for an image whose longer side is 1}
        self._ready, self._files, self._lab = auto_rois.ready(), [], []
        self._folder, self._looks = None, None  # the thread that looks for the quests of the lab
        self._touched = False  # by the user, so nothing is chosen or moved by itself any more
        self._picture: dict = {}
        self.image, self.outlines = pg.ImageItem(), Outlines()
        self.marks, self._words = pg.ScatterPlotItem(symbol="x", size=11), []
        self.vb.addItem(self.image)
        self.vb.addItem(self.outlines, ignoreBounds=True)
        self.vb.addItem(self.marks, ignoreBounds=True)
        right = self.side
        panel = theme.Panel("Template")
        body = theme.body_layout(panel)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        self.which = QtWidgets.QComboBox()
        self.which.setAccessibleName("Template of ROIs")
        self.which.setToolTip("The templates of your lab's quests, and those that come with pyRIS")
        self.which.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.which.activated.connect(lambda _i: self._chosen_by_hand())
        self.file_btn = QtWidgets.QPushButton("Open")
        self.file_btn.setToolTip("A template from a file: SVG drawing, CSV, MATLAB, ImageJ or label image")
        self.file_btn.clicked.connect(self._open_file)
        row.addWidget(self.which, 1)
        row.addWidget(self.file_btn)
        body.addLayout(row)
        self.find_btn = QtWidgets.QPushButton("Place automatically")
        self.find_btn.clicked.connect(lambda: self._find())
        body.addWidget(self.find_btn)
        self.areas_box = QtWidgets.QCheckBox("Area names")
        self.areas_box.setToolTip("Adds the area of the cortex to the name of each ROI. From the map of your lab (Allen Mouse Brain Common Coordinate Framework, for research only)")
        self.areas_box.setChecked(True)
        self.areas_box.setVisible(auto_rois.has_areas())
        self.areas_box.toggled.connect(lambda _on: self._name_areas())
        body.addWidget(self.areas_box)
        self._hand_tools(body, "Mirror it, left to right", "To the middle, not turned", self._reset)
        right.addWidget(panel)
        panel = theme.Panel("View")
        body = theme.body_layout(panel)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        self.show_box, self.vessels = QtWidgets.QCheckBox("Outlines"), QtWidgets.QCheckBox("Vessels")
        self.show_box.setToolTip("Space switches them off and on, to see what is below")
        self.show_box.setChecked(True)
        self.show_box.toggled.connect(self._show_outlines)
        self.vessels.setToolTip("Brings out hazy blood vessels: each place is compared with its surroundings. Off: the image as it is")
        self.vessels.toggled.connect(lambda _on: self._draw())
        row.addWidget(self.show_box)
        row.addWidget(self.vessels)
        row.addStretch(1)
        body.addLayout(row)
        self.lut = Light()
        self.lut.setAccessibleName("Contrast of the image")
        self.lut.changed.connect(lambda: self.image.image is not None and self.lut.paint(self.image))
        body.addWidget(self.lut)
        right.addWidget(panel)
        right.addStretch(1)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        self.use_btn, self.remove_btn = QtWidgets.QPushButton("Use"), QtWidgets.QPushButton("Remove")
        set_kind(self.use_btn, "primary")
        self.use_btn.setToolTip("Makes ROIs of it, in place of those that were placed before. Drawn ROIs stay")
        self.remove_btn.setToolTip("Takes the placed ROIs away again. Drawn ROIs stay")
        self.use_btn.clicked.connect(self._use)
        self.remove_btn.clicked.connect(self._remove)
        row.addStretch(1)
        row.addWidget(self.remove_btn)
        row.addWidget(self.use_btn)
        right.addLayout(row)
        QtGui.QShortcut(QtGui.QKeySequence(QtCore.Qt.Key.Key_Space), self, self.show_box.toggle).setContext(QtCore.Qt.ShortcutContext.WindowShortcut)
        self._list()

    # ------------------------------------------------------------------ the templates
    def open(self, rec) -> None:
        super().open(rec)
        self._look()

    def _look(self) -> None:
        """For the quests of the lab, in a thread of its own: a folder that does not answer holds nothing."""
        if self._looks is not None or self._busy():
            return
        found = self._looks = {}

        def run():
            try:
                found["folder"] = sources.shared_folder()[0]
                found["lab"] = auto_rois.of_lab(found["folder"]) if found["folder"] else []
            except Exception as error:
                found["error"] = error
            found["done"] = True
        threading.Thread(target=run, name="templates of the lab", daemon=True).start()

    def _tick(self) -> None:
        super()._tick()
        got = self._looks
        if got is None or not got.get("done") or self._work is not None or not self._images:
            return
        self._looks = None
        if "error" in got:
            self.said("warning", "The folder with your lab's quests cannot be reached, so only the templates of pyRIS are listed")
            return
        self._folder, self._lab = got["folder"], got["lab"]
        self._list()
        if not self._touched and self._lab and self._lab[0].trained:
            if self._instead is not None:
                self._instead = self._lab[0]
                return
            self._choose(self._lab[0])
            self._find()

    def _choices(self) -> list:
        return [*self._lab, *self._files, *self._ready]

    def _list(self) -> None:
        self.which.blockSignals(True)
        self.which.clear()
        for c in self._choices():
            self.which.addItem(c.title)
        titles = [c.title for c in self._choices()]
        if self.choice is not None and self.choice.title in titles:
            at = titles.index(self.choice.title)
            self.which.setCurrentIndex(at)
            self.choice = self._choices()[at]
        self.which.blockSignals(False)
        self._enable()

    def _chosen_by_hand(self) -> None:
        self._touched, self._instead = True, None
        choice = self._choices()[self.which.currentIndex()]
        if self._choose(choice) and self._can_find() and (not self._laid or choice.trained and (self._carried is not None or self._probe)):  # a network comes before what was only carried over
            self._find(asked=False)

    def _choose(self, choice) -> bool:
        try:
            rois = choice.rois()
        except (OSError, ValueError) as error:
            self.said("error", f"{choice.title} cannot be used: {error}")
            self._list()  # what was chosen before
            return False
        there = template.carried(self.lies - auto_rois.CORNER, self.rois, rois) if self._laid and self.lies is not None else None
        from_probe = self.choice is not None and self.choice.file == electrodes.PROBE
        self.choice, self.rois, self._before = choice, rois, []
        self._laid = there is not None or bool(self._images) and self._key() in self._last
        self.which.setCurrentIndex(self._choices().index(choice))
        self._name_areas()
        self._earlier = placed_before.of(self._setup(), self._rec.mouse, choice.title, rois) if self._rec is not None else []
        same = self._carried is not None and np.array_equal(self._carried, self.lies)
        self._carried = there + auto_rois.CORNER if same and there is not None else None
        for w in self._words:
            self.vb.removeItem(w)
        self._words = [pg.TextItem(name, anchor=(0.5, 1.4)) for name, _at in rois.marks]
        for w in self._words:
            self.vb.addItem(w, ignoreBounds=True)
        self.lies = self._first() if there is None else there + auto_rois.CORNER
        self._place()
        self._enable()
        if there is not None:
            self.said(*(("warning", BY_PROBE) if from_probe else ("ok", "At the same place of the brain as the template before")))
        elif self._images:
            self._by_hand()
        return True

    def _by_hand(self) -> None:
        self.said("idle", "Drag the template to its place" + (", or let the network place it" if self.choice.trained else ""))

    def _name_areas(self) -> None:
        """What the ROIs are called; where they are stays."""
        rois, can = self.rois, self.choice is not None and not self.choice.of_areas and template.on_brain(self.rois) is not None
        self.named = rois
        if can and self.areas_box.isVisibleTo(self) and self.areas_box.isChecked():
            try:
                self.named = template.with_areas(rois)
            except (OSError, ValueError) as error:
                self.said("warning", f"The names of the areas cannot be read: {error}")
        if self.choice is not None:
            self.areas_box.setEnabled(can)
            self.outlines.show_rois(self.named)

    def _open_file(self) -> None:
        name = QtWidgets.QFileDialog.getOpenFileName(self, "Template of ROIs", "", "Templates (" + " ".join(f"*{e}" for e in template.ENDINGS) + ")")[0]
        if name:
            self._touched, self._instead = True, None
            choice = auto_rois.Choice(Path(name).name, Path(name))
            self._files = [choice, *(c for c in self._files if c.file != choice.file)]
            self._list()
            if not self._choose(choice):
                self._files.remove(choice)
                self._list()

    # ------------------------------------------------------------------ the recording
    def _take(self, rec) -> None:
        self._stop()
        self._rec, self._images, self._picture, self._before, self.pin, self.lies = rec, {}, {}, [], None, None
        self._touched, self._laid, self._carried = False, False, None
        self.image.clear()
        self._place()
        self._read()

    def _read(self) -> None:
        rec = self._rec

        def do(work, stop):
            work["rec"] = rec

            def step(done, of):
                if stop():
                    raise auto_rois.Stopped("a recording has started")
                work["share"] = done / of
            image = mean_of_movie(rec.movies[0], step)
            ends = np.percentile(image, (0.5, 99.8))
            return image, look.on_scale(image[None], np.array([[ends[0], max(ends[1], ends[0] + 1)]]))[0], look.of_vessels(image)
        self._do("Reading the image", do, self._have_image)

    def _have_image(self, got) -> None:
        self._images = {0: got[0]}
        self._picture = {False: got[1], True: got[2]}
        h, w = got[0].shape
        self.pin = complex(w / 2, h / 2)
        self._draw()
        self.vb.autoRange(padding=0.02)
        before, self._instead = self._instead or self.choice, None
        self._choose(before if before in self._choices() else self._choices()[0])
        self._bare = self._probe = False
        if not self._lab:
            self._look()
        self._find(asked=False)

    def _key(self) -> tuple:
        return self._setup(), self.choice.title

    def _first(self) -> np.ndarray | None:
        """As it was used last on this setup, which is mostly near."""
        if not self._images:
            return None
        shape = self._images[0].shape
        last = self._last.get(self._key())
        return self.choice.start(shape) if last is None else last * (*[max(shape)] * 4, 1)

    def _find(self, asked: bool = True) -> None:
        """asked: by the button, so it also says that nothing was found. If not, and no template was chosen by hand, electrodes that are seen get the ROIs made for them."""
        if not self._images:
            self._read()
            return
        image, choice, folder, rois, earlier = self._images[0], self.choice, self._folder, self.rois, self._earlier
        if self._bare and not asked and not earlier and not choice.trained:
            return
        mirrored = self.lies is not None and bool(self.lies[4])
        probe = next((c for c in self._ready if c.file == electrodes.PROBE), None) if not asked and not self._touched else None
        on = electrodes.probe() if probe else rois
        first = probe is not None or choice.file == electrodes.PROBE

        def by_electrodes(work, stop):
            if not electrodes.fits(on) or self._bare:
                return None
            lies = electrodes.on(image, on, mirrored, stop, lambda share: work.__setitem__("share", share))
            self._bare = lies is None
            return lies

        def do(work, stop):
            """ROIs of the electrodes go on them. For all others the network comes first: it does not repeat an error that somebody made when placing it before, and a probe lies beside the midline in
            most animals, so what is placed from it is the last resort."""
            if first and (lies := by_electrodes(work, stop)) is not None:
                return electrodes, lies
            found = None
            if choice.trained:
                try:
                    found = auto_rois.find(image, choice, folder, stop)
                except RuntimeError:  # it cannot be used
                    if not earlier:
                        raise
                if found is not None and found.good:
                    return None, found
            for k, before in enumerate(earlier):
                lies = before.on(image, choice.title, rois, stop, lambda share, k=k: work.__setitem__("share", (k + share) / len(earlier)))
                if lies is not None:
                    return before, lies
            if not first and (lies := by_electrodes(work, stop)) is not None:
                return electrodes, lies
            return None, found

        def then(got):
            before, found = got
            if before is electrodes:
                self._probe = True
                if probe:
                    if not self._choose(probe):
                        return
                    self._instead = choice
                self._put(found)
                if self.choice.file == electrodes.PROBE:
                    self.said("ok", "The ROIs are on the electrodes that are seen. Left and right cannot be told from them: check it, and mirror it if needed")
                else:
                    self.said("warning", BY_PROBE)
            elif before is not None:
                self._put(found)
                self._carried = self.lies
                self.said("ok", ("The network is not sure, so it is at" if choice.trained else "At") + f" the same place as in {before.base}, by the blood vessels. Check it, and put it right by hand if needed")
            elif found is None and not earlier:
                if asked:
                    self.said("warning", "No electrodes are seen, and there is no network for this template yet. Place it by hand")
                elif not self._laid:
                    self._by_hand()
                else:
                    self.said("idle", "Where it was last on this setup. Check it")
            elif found is None:
                self.said("warning", "The blood vessels do not say clearly where it was in the earlier recordings, so nothing was moved. Place it by hand")
            elif found.good:
                self._put(found.placed)
                if self._probe:
                    self.said("warning", "Placed by the network, which is less exact under electrodes. Check it on the vessel along the midline, and drag it there if needed")
                else:
                    self.said("ok", "Placed by the network. Check it, and put it right by hand if needed")
            else:
                self.said("warning", "The network is not sure where it lies, so nothing was moved. Place it by hand")
        self._do("Placing the template", do, then)

    def _can_find(self) -> bool:
        return bool(self._earlier) or self.choice is not None and self.choice.trained or self.rois is not None and electrodes.fits(self.rois)

    # ------------------------------------------------------------------ by hand
    def _put(self, lies, again: str = "") -> None:
        if not (again and self._before and self._before[-1][1] == again):
            self._before.append((self.lies, again))
        self.lies, self._laid = np.asarray(lies, float), True
        self._place()
        self._enable()

    def _reset(self) -> None:
        self._touched = True
        self._put(self.choice.start(self._images[0].shape))
        self._laid = False

    def _take_back(self) -> None:
        if self._before and self._work is None:
            self.lies = self._before.pop()[0]
            self._place()
            self._enable()

    def _lies(self) -> np.ndarray:
        return self.lies

    def _lay(self, lies, again: str = "") -> None:
        self._touched = True
        self._put(lies, again)

    def _preview(self, lies) -> None:
        self.outlines.setTransform(transform(lies))
        at = [template.on_image(complex(*xy), lies) for _name, xy in self.rois.marks]
        self.marks.setData([z.real for z in at], [z.imag for z in at])
        for w, z in zip(self._words, at):
            w.setPos(z.real, z.imag)

    # ------------------------------------------------------------------ what is seen
    def _draw(self) -> None:
        if self._picture:
            picture = self._picture[self.vessels.isChecked()]
            self.lut.take(picture)
            self.image.setImage(picture, autoLevels=False)
            self.lut.paint(self.image)

    def _show_outlines(self, _on=None) -> None:
        on = self.lies is not None and self.show_box.isChecked()
        for item in (self.outlines, self.marks, *self._words):
            item.setVisible(on)

    def _place(self) -> None:
        self._show_outlines()
        self._put_mark()
        if self.lies is None:
            self.where.setText("")
            return
        pen = pg.mkPen(theme.current().accent, width=1)
        pen.setCosmetic(True)
        self.outlines.setPen(pen)
        self.marks.setPen(pg.mkPen(theme.current().accent, width=2))
        for w in self._words:
            w.setColor(theme.current().text)
            w.fill = pg.mkBrush(theme.current().window)  # to be read on a bright image too
        self._preview(self.lies)
        angle = np.degrees(np.arctan2(self.lies[1], self.lies[0]))
        self.where.setText(f"{angle:+.1f}°, {2 * np.hypot(*self.lies[:2]):.0f} px long" + (", mirrored" if self.lies[4] else ""))

    def _enable(self) -> None:
        ready = self._work is None and bool(self._images)
        named = self._rec is not None and bool(self._rec.mouse)
        self.find_btn.setEnabled(ready and self._can_find())
        ways = "By the network of your lab, else by the blood vessels to its place in an earlier recording of this subject, else by the electrodes of an EEG probe if they are seen. Check it afterwards" if self._can_find() else ""
        if not (self._earlier or self.choice is not None and self.choice.trained):
            ways = (ways and "By the electrodes of an EEG probe, if they are seen. ") + "There is no network for this template" + ("" if ways else ". Place it by hand") + (
                ": the next recording of this subject begins from where you place it" if named else ". The next recording can begin from where you place it only if the subject ID was entered when recording")
        self.find_btn.setToolTip(ways)
        for b in (self.which, self.file_btn, *self.tools.values()):
            b.setEnabled(ready)
        self.use_btn.setEnabled(ready and self.lies is not None)
        self.back_btn.setEnabled(ready and bool(self._before))
        self.remove_btn.setEnabled(self._work is None and self.page.has_placed)

    # ------------------------------------------------------------------ in use
    def _use(self) -> None:
        self._last[self._key()] = self.lies / (*[max(self._images[0].shape)] * 4, 1)
        self.placed.emit(auto_rois.regions(self.named, self.lies))
        if self._carried is None or not np.array_equal(self._carried, self.lies):  # else it is there already, from the recording before
            try:
                placed_before.keep(self._setup(), self._rec.mouse, self._rec.base, self._images[0], self.choice.title, self.rois, self.lies)
            except OSError as error:
                self.said("warning", f"In use, but its place could not be kept for the next recording of this subject: {error}")
        self._enable()

    def _remove(self) -> None:
        self.placed.emit([])
        self._enable()
