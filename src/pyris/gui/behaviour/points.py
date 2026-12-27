"""Body parts are clicked in still images, in a window beside the one of the behaviour camera.

What is clicked is followed at once by its look, and the same images train a network on another computer (engine/behaviour/labels.py, training.py).
Camera, recording and live tracking go on meanwhile: nothing here holds them up.
"""

from __future__ import annotations

import queue
import threading
import time
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE, icon, set_kind

from ...engine.behaviour import choose
from ...engine.behaviour.clicked import propose
from ...engine.behaviour.labels import COMMON, part_name
from .. import tables, theme
from ..image_panel import ImagePanel
from .marks import mark_icon, mark_of, words_of

NEAR = 10  # pixels of the screen: a click so close to a mark is a click on it
RECORDINGS = 8  # of those since the start in the menu


class Still:
    """One image in which body parts are clicked."""

    def __init__(self, file: str, image=None, points=None, saved: bool = False):
        self.file, self.image, self.saved = file, image, saved
        self.points = dict(points or {})  # {body part: (x, y)} in pixels, the middle of the first one is 0
        self.proposed: dict = {}  # the same for body parts that were not confirmed here
        self.not_here: set = set()  # of those, the ones that cannot be seen in this image


class Beside:
    """Something that takes a moment, in a thread of its own. Only the newest question gets its answer."""

    def __init__(self, name: str):
        self.name, self.busy = name, False
        self.halt = threading.Event()  # of the newest question
        self._number, self._one = 0, threading.Lock()
        self._answers: queue.Queue = queue.Queue()

    def ask(self, do, then) -> None:
        """do(halt) in the thread, then(what it gave) from poll()."""
        self.stop()
        self.busy, self.halt = True, threading.Event()
        threading.Thread(target=self._work, args=(self._number, self.halt, do, then), name=self.name, daemon=True).start()

    def stop(self) -> None:
        self.halt.set()
        self._number += 1
        self.busy = False

    def _work(self, number, halt, do, then):
        with self._one:
            if halt.is_set():
                return
            try:
                answer = then, do(halt)
            except Exception as error:
                answer = None, error
        self._answers.put((number, *answer))

    def poll(self) -> Exception | None:
        """In the thread of the window. Gives what went wrong."""
        while not self._answers.empty():
            number, then, answer = self._answers.get_nowait()
            if number != self._number:
                continue
            self.busy = False
            if then is None:
                return answer
            then(answer)
        return None


class PartsList(QtWidgets.QTableWidget):
    """The body parts of all images. The tick: it is followed live."""

    followed = QtCore.Signal(str, bool)
    rename = QtCore.Signal(str)
    delete = QtCore.Signal(str)
    HEADERS = ("Followed live", "Images", "")

    def __init__(self):
        super().__init__()
        tables.set_up(self, self.HEADERS, self.HEADERS[1:2], read_only=True)
        self.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.NoSelection)
        head = self.horizontalHeader()
        head.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        for c in (1, 2):
            head.setSectionResizeMode(c, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.boxes: dict[str, QtWidgets.QCheckBox] = {}
        self._rows = None

    def set_parts(self, rows: list[tuple]) -> bool:
        """rows: (body part, number of its mark, images, followed, whether the network does it). False if they are the same as before."""
        if rows == self._rows:
            return False
        self._rows, self.boxes = rows, {}
        self.setRowCount(0)
        self.setRowCount(len(rows))
        for r, (part, k, images, followed, by_network) in enumerate(rows):
            box = self.boxes[part] = QtWidgets.QCheckBox(words_of(part))
            box.setIcon(mark_icon(k))
            box.setChecked(followed or by_network)
            box.setEnabled(not by_network)
            box.setToolTip("The network follows it" if by_network else "Follow it live. Its places in the images stay in any case")
            box.toggled.connect(lambda on, part=part: self.followed.emit(part, on))
            count = QtWidgets.QTableWidgetItem(str(images))
            self.setItem(r, 1, count)
            for c, widgets, space in ((0, (box,), tables.SPACE + 3), (2, (
                    theme.icon_button("pencil", f"Rename {words_of(part)}, in all images", lambda part=part: self.rename.emit(part)),
                    theme.icon_button("trash", f"Delete {words_of(part)}, in all images", lambda part=part: self.delete.emit(part), own=False)), 0)):
                cell = QtWidgets.QWidget()
                lay = QtWidgets.QHBoxLayout(cell)
                lay.setContentsMargins(space, 0, 0, 0)
                lay.setSpacing(2)
                for w in widgets:
                    if c:
                        set_kind(w, "quiet")
                        w.setAutoDefault(False)
                    lay.addWidget(w)
                self.setCellWidget(r, c, cell)
        return True


class TrainingState(QtWidgets.QWidget):
    """How far the computer that trains is, and the button for its new network."""

    def __init__(self, engine, attempt):
        """attempt(do): does it, and shows what is wrong"""
        super().__init__()
        self.engine = engine
        self.status = theme.Status()
        self.use_btn = QtWidgets.QPushButton("Use the new network")
        self.use_btn.setAutoDefault(False)
        self.use_btn.setToolTip("It is copied to this computer and follows the body parts from then on. During a recording it waits until the end of it.")
        self.use_btn.clicked.connect(lambda: attempt(engine.fetch_network))
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        lay.addWidget(self.status)
        lay.addWidget(self.use_btn)
        self.refresh()

    def refresh(self) -> None:
        training, new = self.engine.training, self.engine.new_network()
        kind, words = training.state()
        if training.fetched is not None:
            kind, words = "ok", "The new network is used after this recording"
        elif new and kind == "ok":
            off = f", off by {new['off_px']:.1f} px (median)" if isinstance(new.get("off_px"), (int, float)) else ""
            words = f"New network: {len(new.get('parts', ()))} body parts, {new.get('images', 0)} images{off}"
        self.status.set(kind, words)
        self.use_btn.setVisible(bool(new) and training.fetched is None)


class PointsWindow(QtWidgets.QDialog):
    """camera: the ImagePanel with the live image, whose contrast is taken over."""
    ON_CAMERA = "Still image of the camera"

    def __init__(self, engine, camera: ImagePanel, parent=None):
        super().__init__(parent)
        self.engine, self.camera = engine, camera
        self.setWindowTitle("Body parts in still images")
        self.setWindowFlag(QtCore.Qt.WindowType.WindowMaximizeButtonHint)
        self.resize(1320, 820)
        self.stills: list[Still] = []
        self.at = -1
        self.menu: QtWidgets.QMenu | None = None
        self._marks: dict[str, pg.TargetItem] = {}
        self._version = 0  # of what is saved: proposals from before do not count
        self._asked = None  # (still, version) for which proposals were asked
        self._by_look, self._network_said = {}, engine.still
        self._look, self._choose = Beside("proposals"), Beside("choose images")
        lay = QtWidgets.QVBoxLayout(self)
        lay.setSpacing(SIZE["gap"])
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        row.addWidget(self._build_image(), 1)
        side = QtWidgets.QVBoxLayout()
        side.setSpacing(SIZE["gap"])
        for g, share in ((self._build_images(), 0), (self._build_parts(), 1), (self._build_training(), 0)):
            g.setFixedWidth(380)
            side.addWidget(g, share)
        row.addLayout(side)
        lay.addLayout(row, 1)
        foot = QtWidgets.QHBoxLayout()
        self.note = theme.Status()
        foot.addWidget(self.note, 1)
        close = QtWidgets.QPushButton("Close")
        close.setToolTip(theme.CLOSE)
        close.clicked.connect(self.close)
        foot.addWidget(close)
        lay.addLayout(foot)
        for b in self.findChildren(QtWidgets.QPushButton):
            b.setAutoDefault(False)
        self.next_btn.setDefault(True)  # Enter
        for key, step in ((QtCore.Qt.Key.Key_Left, -1), (QtCore.Qt.Key.Key_Right, 1)):
            QtGui.QShortcut(QtGui.QKeySequence(key), self, lambda step=step: self.go(self.at + step))
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._tick)
        self._read()

    # ------------------------------------------------------------------ parts of the window
    def _build_image(self):
        g = theme.Panel("Still image")
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        self.back_btn = theme.icon_button("arrow-left", "The image before (left arrow key)", lambda: self.go(self.at - 1))
        self.on_btn = theme.icon_button("arrow-right", "The next image, without saving proposals (right arrow key)", lambda: self.go(self.at + 1))
        self.which = QtWidgets.QLabel("")
        self.file = theme.ElidedLabel("")
        self.remove_btn = theme.icon_button("trash", "Remove this image", self.remove_image, own=False)
        for w in (self.back_btn, self.which, self.on_btn):
            row.addWidget(w)
        row.addWidget(self.file, 1)
        row.addWidget(self.remove_btn)
        g.body.addLayout(row)
        self.image = ImagePanel("", self.camera.sensor_size, vertical_lut=True, kind="bytes")
        self.image.detachable = False
        for w in (self.image.title, self.image.info):  # said above already
            w.hide()
        self.image.clicked.connect(self._clicked)
        self.image.vb.setCursor(QtCore.Qt.CursorShape.CrossCursor)
        self.image.color_chosen.connect(self.camera.color_chosen)  # one choice for both
        g.body.addWidget(self.image, 1)
        row = QtWidgets.QHBoxLayout()
        self.hint = theme.label("", wrap=True)
        row.addWidget(self.hint, 1)
        self.next_btn = QtWidgets.QPushButton("Save, next image")
        set_kind(self.next_btn, "primary")
        self.next_btn.setToolTip("All marks are right: the hollow ones are saved, too (Enter)")
        self.next_btn.clicked.connect(self.save_and_next)
        row.addWidget(self.next_btn)
        g.body.addLayout(row)
        return g

    def _build_images(self):
        g = theme.Panel("Images")
        note = theme.label("The more poses the images show, the surer the body parts are found.", wrap=True)
        g.body.addWidget(note)
        self.still_btn = QtWidgets.QPushButton("Another from the camera")
        self.still_btn.setIcon(icon("camera"))
        self.still_btn.setToolTip("The newest image, as a still image")
        self.still_btn.clicked.connect(self.take_still)
        self.from_btn = QtWidgets.QPushButton("From a recording")
        self.from_btn.setIcon(icon("folder-open"))
        self.from_btn.setToolTip("Images of a recording that differ as much as possible. A minute with much movement is enough")
        menu = QtWidgets.QMenu(self.from_btn)
        menu.aboutToShow.connect(self._list_recordings)
        self.from_btn.setMenu(menu)
        self.number = QtWidgets.QSpinBox()
        self.number.setRange(1, 200)
        self.number.setValue(int(self.engine.cfg["training"]["images"]))
        self.number.setSuffix(" images")
        self.number.setKeyboardTracking(False)
        self.number.setToolTip("So many are taken from a recording")
        self.number.valueChanged.connect(lambda n: self._try(self.engine.set_training, images=n))
        g.body.addWidget(self.still_btn)
        g.body.addLayout(theme.side_by_side((self.from_btn, 1), (self.number, 0)))
        return g

    def _build_parts(self):
        g = theme.Panel("Body parts")
        self.parts = PartsList()
        self.parts.setMinimumHeight(120)
        self.parts.followed.connect(lambda part, on: self._changed(self.engine.follow_part, part, on))
        self.parts.rename.connect(self.rename)
        self.parts.delete.connect(self.delete_part)
        g.body.addWidget(self.parts, 1)
        return g

    def _build_training(self):
        g = theme.Panel("Train a network with these images")
        self.folder = theme.PathEdit(str(self.engine.cfg["training"]["folder"]))
        self.folder.explain("The images and the finished network are exchanged through it")
        self.folder.setPlaceholderText("A folder on the NAS")
        self.folder.editingFinished.connect(self._folder_changed)
        g.body.addWidget(theme.form_field("Folder shared with the computer that trains", theme.folder_row(self.folder, self._choose_folder)))
        self.any_direction = QtWidgets.QCheckBox("The animal can face any direction")
        self.any_direction.setToolTip("For a camera under a transparent floor or above the animal: the network learns every angle. Off if the "
                                      "animal is always seen the same way round")
        self.any_direction.setChecked(bool(self.engine.cfg["training"]["any_direction"]))
        self.any_direction.toggled.connect(lambda on: self.engine.set_training(any_direction=on))
        g.body.addWidget(self.any_direction)
        self.training = TrainingState(self.engine, self._try)
        g.body.addWidget(self.training)
        self.send_btn = QtWidgets.QPushButton("Send for training")
        self._send_tip = ("All images with their body parts go to the shared folder. The computer with the graphics card, on which\n"
                          "tools/deeplabcut/training_computer.py runs, trains a network with them and puts it there. See docs/behaviour-camera.md.")
        self.send_btn.clicked.connect(self._send)
        g.body.addWidget(self.send_btn)
        return g

    # ------------------------------------------------------------------ small helpers
    def _try(self, do, *args, **kw) -> bool:
        try:
            do(*args, **kw)
        except (ValueError, RuntimeError, OSError) as error:
            self.note.set("warning", str(error))
            return False
        self.note.clear()
        return True

    def _changed(self, do, *args) -> bool:
        """Something in the folder with the images or in what is followed."""
        done = self._try(do, *args)
        self._version += 1
        self._show_parts()
        return done

    def _ask(self, title: str, words: str, yes: str) -> bool:
        box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Question, title, words, parent=self)
        go = box.addButton(yes, QtWidgets.QMessageBox.ButtonRole.DestructiveRole)
        set_kind(go, "danger")
        box.setDefaultButton(box.addButton("Cancel", QtWidgets.QMessageBox.ButtonRole.RejectRole))
        box.exec()
        return box.clickedButton() is go

    @property
    def still(self) -> Still | None:
        return self.stills[self.at] if 0 <= self.at < len(self.stills) else None

    def known(self) -> list[str]:
        """Body parts that were clicked in any image."""
        return list(dict.fromkeys(p for s in self.stills if s.saved for p in s.points))

    def number_of(self, part: str) -> int:
        """Of its mark: the same as in the window of the camera, if it is followed there."""
        order = list(dict.fromkeys([*self.engine.tracker.get("parts", ()), *self.known(), part]))
        return order.index(part)

    # ------------------------------------------------------------------ images
    def _read(self) -> None:
        """What was clicked before, and what of it does not wait here to be saved."""
        try:
            points = self.engine.labels.read()
        except (OSError, ValueError) as error:
            self.note.set("error", str(error))
            points = {}
        now, waiting = self.still, [s for s in self.stills if not s.saved]
        self.stills = [Still(file, None, at, True) for file, at in points.items()] + [s for s in waiting if s.file not in points]
        self.at = next((k for k, s in enumerate(self.stills) if now is not None and s.file == now.file), len(self.stills) - 1)
        self._version += 1

    def open_new(self) -> None:
        """Shows itself with a still image of now."""
        self._read()
        self.image.copy_contrast(self.camera)
        self.image.set_color(self.camera.color)
        self.show()
        self.raise_()
        self.activateWindow()
        self.timer.start(60)
        if not self.take_still():
            self.go(self.at)
        self._show_state()

    def take_still(self) -> bool:
        frame = self.engine.latest() if self.engine.listening else None
        if frame is None:
            self.note.set("warning", "The camera gives no image now. Take images from a recording.")
            return False
        if self.still is not None and not self.still.saved and self.still.file.startswith("still_"):
            self.stills.remove(self.still)  # nothing was clicked in it
        file = f"still_{time.strftime('%Y-%m-%d_%H%M%S')}"
        taken = {s.file for s in self.stills}
        file = next(f for f in (f"{file}{end}.png" for end in ("", *(f"_{k}" for k in range(2, 99)))) if f not in taken)
        self.stills.append(Still(file, frame.image.copy()))
        self.note.clear()
        self.go(len(self.stills) - 1)
        return True

    def go(self, at: int) -> None:
        if self.menu is not None:
            self.menu.close()
        self.at = min(max(at, 0), len(self.stills) - 1)
        s = self.still
        if s is not None and s.image is None:
            try:
                s.image = self.engine.labels.image(s.file)
            except (OSError, ValueError) as error:
                self.note.set("error", str(error))
        if s is not None and s.image is not None:
            h, w = s.image.shape
            if (w, h) != tuple(self.image.sensor_size):
                self.image.set_sensor_size(w, h)
            self.image.show_frame(s.image, (0, 0, w, h), 1)
        self.image.img.setVisible(s is not None and s.image is not None)
        self._show_parts()

    def remove_image(self) -> None:
        s = self.still
        if s is None:
            return
        n = len(s.points)
        if n and not self._ask("Remove image", f"Remove this image and its {n} marks?" if n > 1 else "Remove this image and its mark?", "Remove"):
            return
        if s.saved and not self._changed(self.engine.unlabel, s.file):
            return
        self.stills.remove(s)
        self.go(self.at)

    def _list_recordings(self) -> None:
        menu = self.from_btn.menu()
        menu.clear()
        word = self.engine.cfg["save"]["ending"]
        for r in list(reversed(self.engine.recordings))[:RECORDINGS]:
            files = [f for f in (Path(r["folder"]) / f"{r['base']}{end}" for end in (f"_{word}.avi", f".{word}", f"_few.{word}")) if f.is_file()]
            if files:
                menu.addAction(f"{r['base']}, {r['seconds']:.0f} s", lambda file=files[0]: self.take_from(file))
        menu.addSeparator()
        menu.addAction("Another file…", self._choose_file)

    def _choose_file(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Recording", str(self.engine.folder()), "Recordings of the behaviour camera (*.avi *.eye *.eyeR)")
        if path:
            self.take_from(path)

    def take_from(self, path) -> None:
        """Images that differ, from a recording."""
        if self.engine.being_written(path):
            self.note.set("warning", "This recording is not complete yet. Take its images when it has ended.")
            return
        n, known = self.number.value(), {s.file for s in self.stills}

        def there(images):
            if not images:
                self.note.set("warning", f"There are no other images in {Path(path).name}.")
                return
            first = len(self.stills)
            self.stills += [Still(file, image) for file, image in images]
            size, camera = images[0][1].shape[::-1], self.engine.camera
            if camera and size != (camera["width"], camera["height"]):
                self.note.set("warning", f"These images have {size[0]} x {size[1]} pixels, those of the camera {camera['width']} x {camera['height']}. They serve for a "
                                         "training, but body parts of the camera are not found by their look in them.")
            else:
                self.note.set("ok", f"{len(images)} images of {Path(path).name}")
            self.go(first)
        self.note.set("busy", f"Looking for {n} images that differ in {Path(path).name}")
        self._choose.ask(lambda halt: choose.from_recording(path, n, known, halt), there)

    # ------------------------------------------------------------------ marks
    def _clicked(self, x: float, y: float) -> None:
        if self.still is None or self.still.image is None:
            return
        part = self._mark_at(x, y)
        self.menu = menu = QtWidgets.QMenu(self)
        if part is not None:
            self._fill_menu_of(part, menu)
        else:
            self._fill_menu_of_names(menu, x - 0.5, y - 0.5)
        view = self.image.glw
        menu.popup(view.mapToGlobal(view.mapFromScene(self.image.vb.mapViewToScene(QtCore.QPointF(x, y)))) + QtCore.QPoint(4, 4))

    def _mark_at(self, x: float, y: float) -> str | None:
        px, py = self.image.vb.viewPixelSize()
        at = self.image.vb.mapViewToScene(QtCore.QPointF(x, y))
        far = {part: np.hypot((item.pos().x() - x) / px, (item.pos().y() - y) / py) for part, item in self._marks.items()}
        near = min(far, key=far.get, default=None)
        if near is not None and far[near] <= max(NEAR, self._marker_px() / 2):
            return near
        return next((part for part, item in self._marks.items() if item.label().sceneBoundingRect().contains(at)), None)

    def _fill_menu_of(self, part: str, menu) -> None:
        s = self.still
        if part in s.proposed:
            menu.addAction(icon("check"), f"{words_of(part).capitalize()} is here", lambda: self.place(part, *s.proposed[part]))
        menu.addAction(icon("x"), f"{words_of(part).capitalize()} cannot be seen in this image", lambda: self.not_here(part))
        if part in s.points:
            menu.addSeparator()
            menu.addAction(theme.own_icon("pencil"), f"Rename {words_of(part)}…", lambda: self.rename(part))

    def _fill_menu_of_names(self, menu, x: float, y: float) -> None:
        known = self.known()
        self.own_name = edit = QtWidgets.QLineEdit()
        edit.setPlaceholderText("Name of the body part")
        edit.setToolTip("Type a name of your own and press Enter. It is on the list from then on")
        edit.setMinimumWidth(200)

        def own():
            if edit.text().strip():
                menu.close()
                self.place(edit.text(), x, y)
        edit.returnPressed.connect(own)
        line = QtWidgets.QWidget()
        lay = QtWidgets.QHBoxLayout(line)
        lay.setContentsMargins(SIZE["gap"], 4, SIZE["gap"], 4)
        lay.addWidget(edit)
        action = QtWidgets.QWidgetAction(menu)
        action.setDefaultWidget(line)
        menu.addAction(action)
        for names in ([p for p in known if p not in self.still.points], [p for p in COMMON if p not in known]):
            if names:
                menu.addSeparator()
            for p in names:
                a = menu.addAction(words_of(p), lambda p=p: self.place(p, x, y))
                if p in known:
                    a.setIcon(mark_icon(self.number_of(p)))
        QtCore.QTimer.singleShot(0, edit.setFocus)

    def place(self, part: str, x: float, y: float) -> None:
        """A body part is here in this image: saved, and followed from now on."""
        s = self.still
        try:
            part = part_name(part)
        except ValueError as error:
            self.note.set("warning", str(error))
            return
        h, w = s.image.shape
        points = {**s.points, part: (min(max(x, 0.0), w - 1.0), min(max(y, 0.0), h - 1.0))}
        self._save(s, points)

    def _save(self, s: Still, points: dict) -> bool:
        done = self._try(self.engine.label, s.file, points, None if s.saved else s.image)
        if done:
            s.points, s.saved = points, True
            s.proposed = {p: at for p, at in s.proposed.items() if p not in points}
            self._version += 1
        QtCore.QTimer.singleShot(0, self._show_parts)  # not at once: a mark that was dragged is not taken away in its own signal
        return done

    def not_here(self, part: str) -> None:
        s = self.still
        s.proposed.pop(part, None)
        s.not_here.add(part)
        if part in s.points:
            self._save(s, {p: at for p, at in s.points.items() if p != part})
        self.show_marks()

    def save_and_next(self) -> None:
        s = self.still
        if s is None:
            return
        if s.proposed and not self._save(s, {**s.points, **s.proposed}):
            return
        if self.at == len(self.stills) - 1:
            n = sum(bool(s.points) for s in self.stills if s.saved)
            self.note.set("ok" if n else "warning", f"This was the last image. Body parts are saved in {n}." if n else "Click a body part in the image first.")
        else:
            self.go(self.at + 1)

    def rename(self, part: str) -> None:
        name, ok = QtWidgets.QInputDialog.getText(self, "Rename", f"New name of {words_of(part)}, in all images", text=words_of(part))
        if ok and self._changed(self.engine.rename_part, part, name):
            self._again()

    def delete_part(self, part: str) -> None:
        n = sum(part in s.points for s in self.stills if s.saved)
        if self._ask("Delete body part", f"Delete {words_of(part)} in {n} images?" if n > 1 else f"Delete {words_of(part)}?", "Delete") and \
                self._changed(self.engine.forget_part, part):
            self._again()

    def _again(self) -> None:
        """The folder has changed as a whole."""
        images = {s.file: s.image for s in self.stills}
        self._read()
        for s in self.stills:
            s.image = s.image if s.image is not None else images.get(s.file)
        self.go(self.at)

    # ------------------------------------------------------------------ training
    def _folder_changed(self) -> None:
        folder = self.folder.text().strip().strip('"')
        if folder != self.engine.cfg["training"]["folder"]:
            self._try(self.engine.set_training, folder=folder)

    def _choose_folder(self) -> None:
        path = QtWidgets.QFileDialog.getExistingDirectory(self, "Folder shared with the computer that trains", self.folder.text())
        if path:
            self.folder.setText(path)
            self._folder_changed()

    def _send(self) -> None:
        waiting = sum(not s.saved and not s.file.startswith("still_") for s in self.stills)
        if self._try(self.engine.train) and waiting:
            self.note.set("warning", f"{waiting} images without saved marks were not sent.")

    # ------------------------------------------------------------------ display
    def _show_parts(self) -> None:
        self._list_parts()
        self.show_marks()

    def _list_parts(self) -> bool:
        network = [p for p in self.engine.tracker.get("parts", ()) if p not in self.engine.tracker.get("clicked", ())] if self.engine.tracking_status == "ready" else []
        followed = self.engine.cfg["tracking"]["clicked"]
        return self.parts.set_parts([(p, self.number_of(p), sum(p in s.points for s in self.stills if s.saved), p in followed, p in network) for p in self.known()])

    def _marker_px(self) -> int:
        """A little larger than in the window of the camera, to take hold of them."""
        return int(self.engine.cfg["display"]["marker_px"]) + 2

    def show_marks(self) -> None:
        for item in self._marks.values():
            item.setLabel(None)
            self.image.vb.removeItem(item)
        self._marks = {}
        s, t = self.still, theme.current()
        self.which.setText(f"Image {self.at + 1} of {len(self.stills)}" if s else "No image")
        self.file.setText(f"{Path(s.file).stem}, {'saved' if s.saved else 'not saved yet'}" if s else "")
        self.back_btn.setEnabled(self.at > 0)
        self.on_btn.setEnabled(self.at < len(self.stills) - 1)
        for w in (self.remove_btn, self.next_btn):
            w.setEnabled(s is not None)
        if s is None:
            self.hint.setText("")
            return
        ground = pg.mkColor(t.window)
        ground.setAlpha(150)
        size = self._marker_px()
        for part, (x, y) in {**s.proposed, **s.points}.items():
            symbol, color = mark_of(self.number_of(part))
            sure, left = part in s.points, x > 0.8 * self.image.sensor_size[0]  # there the name has no room at the right
            item = pg.TargetItem((x + 0.5, y + 0.5), size=size, symbol=symbol, pen=pg.mkPen(t.window if sure else color, width=1 if sure else 2),
                                 brush=pg.mkBrush(color if sure else None), hoverPen=pg.mkPen(t.text, width=2), hoverBrush=pg.mkBrush(color if sure else None),
                                 label=words_of(part), labelOpts={"offset": ((-1 if left else 1) * (size // 2 + 3), 0), "anchor": (float(left), 0.5),
                                                                  "color": color, "fill": ground})
            item.sigPositionChangeFinished.connect(lambda _item, part=part, item=item: self.place(part, item.pos().x() - 0.5, item.pos().y() - 0.5))
            self.image.vb.addItem(item, ignoreBounds=True)
            self._marks[part] = item
        self.hint.setText("Hollow marks are proposals. Drag those that are wrong, and click those that cannot be seen. Enter saves the others." if s.proposed else
                          "Click a body part to name it. Drag a mark to move it, or click it to remove it." if s.points or self.known() else
                          "Click a body part in the image, then choose its name. From then on it is followed live.")

    def _propose(self) -> None:
        """Asks where the known body parts are in the image that is shown."""
        s = self.still
        if s is None or s.image is None or self._asked == (s, self._version):
            return
        self._asked, self._by_look = (s, self._version), {}
        if not set(self.known()) - set(s.points):
            self._show_proposed()
            return
        self.engine.look_in(s.file, s.image)
        labels = self.engine.labels
        self._look.ask(lambda _halt: propose(labels, s.file, s.image), self._found)

    def _found(self, by_look: dict) -> None:
        self._by_look = by_look
        self._show_proposed()

    def _show_proposed(self) -> None:
        """What a network says goes first, if it is sure."""
        s, (file, network) = self.still, self.engine.still
        self._network_said = self.engine.still
        least = float(self.engine.cfg["tracking"]["min_likelihood"])
        sure = {p: (x, y) for p, (x, y, likelihood) in network.items() if likelihood >= least} if file == s.file else {}
        proposed = {p: at for p, at in {**self._by_look, **sure}.items() if p in self.known() and p not in s.points and p not in s.not_here}
        if proposed != s.proposed:
            s.proposed = proposed
            self.show_marks()

    def _tick(self) -> None:
        if not self.isVisible():
            self.timer.stop()
            return
        for beside in (self._look, self._choose):
            if error := beside.poll():
                self.note.set("error", str(error))
        self._propose()
        if self.engine.still is not self._network_said and self.still is not None:
            self._show_proposed()
        if not any(item.moving for item in self._marks.values()) and self._list_parts():
            self.show_marks()  # what follows the body parts has changed, and with it the colours
        self._show_state()

    def _show_state(self) -> None:
        self.training.refresh()
        self.still_btn.setEnabled(self.engine.listening)
        self.from_btn.setEnabled(not self._choose.busy)
        saved = sum(bool(s.points) for s in self.stills if s.saved)
        why = "Enter the shared folder first." if self.engine.training.shared is None else \
            f"Click body parts in at least {self.engine.LEAST_IMAGES} images first. 20 or more are better." if saved < self.engine.LEAST_IMAGES else ""
        self.send_btn.setToolTip(why or self._send_tip)
        self.send_btn.setEnabled(not why)

    def keyPressEvent(self, ev) -> None:
        if ev.key() in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter) and isinstance(self.focusWidget(), (QtWidgets.QLineEdit, QtWidgets.QAbstractSpinBox)):
            return  # it ends an input here, and does not say that the marks are right
        super().keyPressEvent(ev)

    def done(self, result) -> None:
        self.timer.stop()
        self._choose.stop()
        super().done(result)
