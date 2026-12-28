"""The form in which a lab describes a quest of its own (engine/quests/own.py), and the question whether its code may run on this computer."""

from __future__ import annotations

import threading
from dataclasses import replace
from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE, icon, set_kind

from ...engine.quests import own, recipe, template
from .. import theme

LOOK_MS = 50
WIDE = 560  # pixels
PARTS = {"images": ("Reading the images", "Your code opens the files: any format, and it can choose the images"),
         "propose": ("Proposing answers", "Your code, or your network, says what is proposed before somebody answers"),
         "train": ("Training the network", "Your code learns from the answers, with any kind of network. Then it has to propose as well")}
KIND_TIPS = "Choose an answer: one of 2 to 9 for the whole image, for example asleep, awake\nPlace points: where something is, for example the paws\n" \
            "Outline objects: which of the outlines are right, and what is missing, for example nuclei\n" \
            "Place a template: a set of ROIs, for example a grid, is moved, turned and made larger as a whole until it fits"
PLACE_TITLE = "Mind the map"
TEMPLATE_TIP = "The ROIs that are placed. Drawings (.svg: each closed shape is a ROI with its name), templates made here (.yaml), tables (.csv: name, x, y, size, shape),\n" \
               "ROIs of ImageJ (.roi, .zip), label images (.tif, .png) or MATLAB (.mat: ROIs with the field indices)"


def _lines(edit: QtWidgets.QPlainTextEdit) -> tuple:
    return tuple(t for line in edit.toPlainText().splitlines() if (t := line.strip()))


class OwnDialog(QtWidgets.QDialog):
    """`saved` is the quest, once it was written."""

    def __init__(self, parent, shelf: own.Shelf, quest: own.Quest | None = None):
        super().__init__(parent)
        self.shelf, self.quest, self.saved = shelf, quest, None
        self.setWindowTitle("Change this quest" if quest else "New quest")
        self.setMinimumWidth(WIDE)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setSpacing(SIZE["gap"])
        self.form = QtWidgets.QWidget()
        form = QtWidgets.QVBoxLayout(self.form)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(SIZE["gap"])
        lay.addWidget(self.form)
        self.name = QtWidgets.QLineEdit()
        self.name.setPlaceholderText("Asleep or awake?")
        self.kind = QtWidgets.QComboBox()
        for kind, words in own.KINDS.items():
            self.kind.addItem(words, kind)
        self.kind.setToolTip(KIND_TIPS if quest is None else "It stays as it is: the answers so far belong to it")
        self.kind.setEnabled(quest is None)
        form.addLayout(theme.side_by_side((theme.form_field("Name", self.name), 3), (theme.form_field("What people do", self.kind), 2)))
        self.question, self.help = QtWidgets.QLineEdit(), QtWidgets.QLineEdit()
        self.question.setToolTip("Stands above the answers. Empty: pyRIS words it")
        self.help.setToolTip("One or two lines below the question, so that all people answer alike")
        form.addWidget(theme.form_field("Question (optional)", self.question))
        form.addWidget(theme.form_field("What helps to answer it (optional)", self.help))
        self.answers, self.points = QtWidgets.QPlainTextEdit(), QtWidgets.QPlainTextEdit()
        self.answers.setPlaceholderText("asleep\nawake")
        self.points.setPlaceholderText("left paw\nright paw")
        for edit in (self.answers, self.points):
            edit.setTabChangesFocus(True)
            edit.setFixedHeight(6 * edit.fontMetrics().lineSpacing())
        self.object = QtWidgets.QLineEdit()
        self.object.setPlaceholderText("nucleus")
        self.size = QtWidgets.QSpinBox()
        self.size.setRange(0, 5000)
        self.size.setSuffix(" px")
        theme.word_at_lowest(self.size, "not known")
        self.size.setToolTip("How wide one is about in the images. A click then draws an outline as large, and the network looks for that size")
        cells = QtWidgets.QWidget()
        cells.setLayout(theme.side_by_side((theme.form_field("What one of them is called", self.object), 2), (theme.form_field("Its size, about", self.size), 1)))
        cells.layout().setContentsMargins(0, 0, 0, 0)
        cells.layout().setAlignment(QtCore.Qt.AlignmentFlag.AlignTop)
        self.rois: template.Template | None = quest.rois if quest else None  # place
        self._reads: list | None = None  # of the thread that reads its file: empty, or what came of it
        self.template = theme.PathEdit()
        self.template.setPlaceholderText("File with the ROIs")
        self.template.setAccessibleName("File with the ROIs")
        self.template.setToolTip(TEMPLATE_TIP)
        self.template.editingFinished.connect(self._read_template)
        self.template_state = theme.Status()
        of_template = QtWidgets.QVBoxLayout()
        of_template.setSpacing(SIZE["gap"])
        if quest is None:
            self.ready_btn, self.make_btn = QtWidgets.QPushButton("Ready-made"), QtWidgets.QPushButton("Make one")
            self.ready_btn.setToolTip(f"Templates that come with pyRIS, and those in the folder {recipe.FOLDER} of your private settings")
            self.make_btn.setToolTip("A grid, circles or rings, from a few numbers")
            self.make_btn.clicked.connect(self._make_template)
            menu = QtWidgets.QMenu(self.ready_btn)
            menu.aboutToShow.connect(lambda: self._list_ready(menu))
            self.ready_btn.setMenu(menu)
            row = theme.folder_row(self.template, self._choose_template)
            row.addWidget(self.ready_btn)
            row.addWidget(self.make_btn)
            of_template.addLayout(row)
            for b in (self.ready_btn, self.make_btn):
                b.setAutoDefault(False)
        elif quest.kind == "place":
            self.template_state.set("ok" if self.rois else "warning", f"{len(self.rois.names):,} ROIs. They stay as they are: the answers so far belong to them" if self.rois else
                                    f"{own.TEMPLATE} is missing in the folder of this quest")
        of_template.addWidget(self.template_state)
        self.long, self.pixel = QtWidgets.QDoubleSpinBox(), QtWidgets.QDoubleSpinBox()
        for box, unit in ((self.long, " mm"), (self.pixel, " µm")):
            box.setDecimals(3)
            box.setRange(0, 10_000)
            box.setSuffix(unit)
            theme.word_at_lowest(box, "not known")
        self.long.setToolTip("How long the longer side of the whole template is in reality. With both sizes it begins at its real size on the images")
        self.pixel.setToolTip("How large a pixel of the camera is on the brain. Leave it if the images have different sizes")
        self.long.setEnabled(quest is None)
        if self.rois:
            self.long.setValue(self.rois.mm)
        of_template.addLayout(theme.side_by_side(theme.form_field("Its longer side (optional)", self.long), theme.form_field("A pixel of the images (optional)", self.pixel)))
        self.of_kind = QtWidgets.QStackedWidget()
        self.of_kind.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Fixed)
        for w in (theme.form_field("Answers, one in each line", self.answers), theme.form_field("Points, one in each line", self.points), cells,
                  theme.form_field("Template", of_template)):
            self.of_kind.addWidget(w)
        self.kind.currentIndexChanged.connect(self.of_kind.setCurrentIndex)
        self.kind.currentIndexChanged.connect(self._kind_chosen)
        form.addWidget(self.of_kind)
        self.in_folder, self.of_cameras = QtWidgets.QRadioButton("A folder"), QtWidgets.QRadioButton("The behaviour cameras of all setups")
        self.of_widefield = QtWidgets.QRadioButton("Widefield recordings of all setups")
        self.of_widefield.setToolTip("One image of each recording, the mean of some of its frames. It is made when the recording has ended")
        self.in_folder.setChecked(True)
        self.in_folder.setToolTip("Images (.png, .jpg, .tif), videos or widefield recordings (.wid), also in folders within it. The images of one folder count as one recording,\n"
                                  "so give each animal or each day its own. The folder has to be reached from all computers")
        both = QtWidgets.QHBoxLayout()
        both.setSpacing(2 * SIZE["gap"])
        for b in (self.in_folder, self.of_cameras, self.of_widefield):
            both.addWidget(b)
        both.addStretch(1)
        form.addWidget(theme.form_field("Images from", both))
        self.folder = theme.PathEdit()
        self.folder.setPlaceholderText("Folder with images or videos")
        self.folder.setAccessibleName("Folder with images or videos")
        row = theme.folder_row(self.folder, self._choose_folder)
        self.folder_row = QtWidgets.QWidget()
        self.folder_row.setLayout(row)
        row.setContentsMargins(0, 0, 0, 0)
        form.addWidget(self.folder_row)
        self.in_folder.toggled.connect(self.folder_row.setEnabled)
        self.parts, code = {}, QtWidgets.QHBoxLayout()
        code.setSpacing(2 * SIZE["gap"])
        for part, (words, tip) in PARTS.items():
            b = self.parts[part] = QtWidgets.QCheckBox(words)
            b.setToolTip(tip)
            b.toggled.connect(self._part_toggled)
            code.addWidget(b)
        code.addStretch(1)
        form.addWidget(theme.form_field("Python code of your own for (optional; else pyRIS does it)", code))
        self.files = QtWidgets.QLineEdit("*.npy")
        self.files.setToolTip("Which files your code gets, for example *.npy or S*.h5")
        self.files_field = theme.form_field("Files that your code reads", self.files)
        form.addWidget(self.files_field)
        self.state = theme.Status()
        lay.addWidget(self.state)
        self.folder_btn = QtWidgets.QPushButton("Open its folder")
        self.folder_btn.setIcon(icon("folder-open"))
        self.folder_btn.setToolTip(f"There are {own.ABOUT}, which says all of this, and {own.CODE}, if it has code of its own")
        self.folder_btn.clicked.connect(self._open_folder)
        self.cancel_btn, self.save_btn = QtWidgets.QPushButton("Cancel"), QtWidgets.QPushButton("Save" if quest else "Create")
        set_kind(self.save_btn, "primary")
        self.cancel_btn.clicked.connect(self.reject)
        self.save_btn.clicked.connect(self._save)
        for b in (self.folder_btn, self.cancel_btn):
            b.setAutoDefault(False)
        lay.addLayout(theme.side_by_side((self.folder_btn, 0), (QtWidgets.QWidget(), 1), (self.cancel_btn, 0), (self.save_btn, 0)))
        self.timer = QtCore.QTimer(self, interval=LOOK_MS)
        self.timer.timeout.connect(self._look)
        self.folder_btn.setVisible(quest is not None)
        if quest is not None:
            self._fill(quest)
        self._part_toggled()

    def _fill(self, q: own.Quest) -> None:
        self.name.setText(q.title)
        self.kind.setCurrentIndex(self.kind.findData(q.kind))
        self.question.setText(q.question)
        self.help.setText(q.help)
        self.answers.setPlainText("\n".join(q.choices))
        self.points.setPlainText("\n".join(q.points))
        self.object.setText(q.object)
        self.size.setValue(round(q.size_px))
        self.pixel.setValue(q.px_um)
        cameras = q.images.lower() == own.CAMERAS
        wide = q.images.lower() == own.WIDEFIELD
        self.of_cameras.setChecked(cameras)
        self.of_widefield.setChecked(wide)
        self.folder.setText("" if cameras or wide else q.images)
        self.files.setText(q.files)
        for part, b in self.parts.items():
            b.setChecked(part in q.does)
            if q.code:
                b.setEnabled(False)
                b.setToolTip(f"As it stands in {own.CODE}: a function that is deleted there is done by pyRIS")

    def _kind_chosen(self, _index: int) -> None:
        """A name to begin with, as long as nobody has entered one."""
        if self.quest is None and self.name.text() in ("", PLACE_TITLE):
            self.name.setText(PLACE_TITLE if self.kind.currentData() == "place" else "")

    def _part_toggled(self, *_) -> None:
        if self.parts["train"].isChecked():
            self.parts["propose"].setChecked(True)
        if self.quest is None or not self.quest.code:
            self.parts["propose"].setEnabled(not self.parts["train"].isChecked())
        self.files_field.setVisible(self.parts["images"].isChecked())

    def _choose_folder(self) -> None:
        path = QtWidgets.QFileDialog.getExistingDirectory(self, "Folder with images or videos", self.folder.text())
        if path:
            self.folder.setText(path)

    def _choose_template(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "File with the ROIs", self.template.text(), f"ROIs ({' '.join('*' + e for e in template.ENDINGS)})")
        if path:
            self._take_template(path)

    def _list_ready(self, menu: QtWidgets.QMenu) -> None:
        menu.clear()
        for title, path in recipe.ready().items():
            menu.addAction(title, lambda path=path: self._take_template(path))

    def _take_template(self, path) -> None:
        self.template.setText(str(path))
        self._read_template()

    def _make_template(self) -> None:
        from .template_maker import TemplateMaker
        path = Path(self.template.text().strip().strip('"'))
        box = TemplateMaker(self, path if path.suffix.lower() == ".yaml" else None)
        if box.exec() and box.saved:
            self._take_template(box.saved)
        box.deleteLater()

    def _read_template(self) -> None:
        """In a thread: the file may be on a server."""
        path, got = self.template.text().strip().strip('"'), []
        self.rois, self._reads = None, got if path else None
        if not path:
            self.template_state.set("", "")
            return

        def read():
            try:
                got.append(template.read(path))
            except ValueError as error:
                got.append(str(error))
        threading.Thread(target=read, name="template of a quest", daemon=True).start()
        self.template_state.set("busy", "Reading the ROIs")
        self._look_at_template(got)

    def _look_at_template(self, got: list) -> None:
        if got is not self._reads:  # another file was chosen meanwhile
            return
        if not got:
            QtCore.QTimer.singleShot(LOOK_MS, self, lambda: self._look_at_template(got))
            return
        self._reads, one = None, got[0]
        if isinstance(one, str):
            self.template_state.set("warning", one)
            return
        self.rois, n = one, len(one.names)
        marks = f", and to lay it right: {', '.join(name for name, _ in one.marks)}" if one.marks else ""
        self.long.setValue(one.mm)
        self.template_state.set("ok", f"{n:,} ROI{'s' * (n != 1)}{marks}")

    def _open_folder(self) -> None:
        q = self.saved or self.quest
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(own.folder_of(self.shelf.folder, q.game))))

    # ------------------------------------------------------------------ what was entered
    def entered(self) -> own.Quest:
        """ValueError: what is missing."""
        kind = self.kind.currentData()
        images = own.CAMERAS if self.of_cameras.isChecked() else own.WIDEFIELD if self.of_widefield.isChecked() else self.folder.text().strip().strip('"')
        if self.in_folder.isChecked() and images and not Path(images).is_absolute():
            raise ValueError("The folder with the images needs its whole path")
        q = own.Quest(self.quest.game if self.quest else own.new_game(kind, self.name.text(), {*self.shelf.quests, *self.shelf.wrong}), self.name.text(), self.question.text(),
                      self.help.text(), images=images, files=self.files.text() if self.parts["images"].isChecked() else "*",
                      code=self.quest.code if self.quest else b"", template=self.quest.template if self.quest else b"")
        q = replace(q, **{"choice": {"choices": _lines(self.answers)}, "pose": {"points": _lines(self.points)},
                          "cells": {"object": self.object.text(), "size_px": float(self.size.value())}, "place": {"px_um": self.pixel.value()}}[kind])
        if kind == "place" and self.quest is None:
            if self.rois is None:
                raise ValueError("The ROIs are still being read" if self._reads is not None else "Which ROIs are placed? Choose a file with them")
            q = replace(q, template=template.to_bytes(replace(self.rois, mm=self.long.value())))
        return own.checked(q)

    def _save(self) -> None:
        if self.saved is not None:
            self.accept()
            return
        try:
            q = self.entered()
        except ValueError as error:
            self.state.set("warning", str(error))
            return
        if self.shelf.busy:  # it looks for quests just now
            QtCore.QTimer.singleShot(LOOK_MS, self, self._save)
            return
        if not self.shelf.save(q, new=self.quest is None, code=tuple(p for p, b in self.parts.items() if b.isChecked())):
            self.state.set("warning", "This computer records: save it when the recording has ended")
            return
        self.form.setEnabled(False)
        self.save_btn.setEnabled(False)
        self.state.set("busy", "Writing it into the shared folder")
        self.timer.start()

    def _look(self) -> None:
        if self.shelf.saved is None and not self.shelf.error:
            return
        self.timer.stop()
        self.save_btn.setEnabled(True)
        if self.shelf.error:
            self.form.setEnabled(True)
            self.state.set("error", f"It could not be saved: {self.shelf.error}")
            return
        self.saved = self.shelf.saved
        if not self.saved.code or self.quest is not None and self.quest.code:
            self.accept()
            return
        self.state.set("ok", f"Your quest is there. Its code begins with a template: change {own.CODE} in its folder. pyRIS asks before it runs on a computer.")
        self.folder_btn.setVisible(True)
        self.cancel_btn.hide()
        self.save_btn.setText("Done")


def code_may_run(parent, quest: own.Quest) -> bool:
    """Asks, if nobody has allowed exactly this code on this computer yet."""
    if own.is_allowed(quest):
        return True
    box = QtWidgets.QDialog(parent)
    box.setWindowTitle("Code of this quest")
    box.resize(900, 640)
    lay = QtWidgets.QVBoxLayout(box)
    lay.setSpacing(SIZE["gap"])
    title = QtWidgets.QLabel()
    title.setTextFormat(QtCore.Qt.TextFormat.PlainText)
    title.setText(f"May the code of \"{quest.title}\" run on this computer?")
    lay.addWidget(title)
    lay.addWidget(theme.label("Somebody in the lab has written it. It can do all that you can do on this computer, also change and delete files: allow it only if you know "
                              "what it does or trust who wrote it. It runs beside pyRIS, never while this computer records. If it is changed, you are asked again.", wrap=True))
    text = QtWidgets.QPlainTextEdit(quest.code.decode("utf-8", "replace"))
    set_kind(text, "log")
    text.setReadOnly(True)
    text.setLineWrapMode(QtWidgets.QPlainTextEdit.LineWrapMode.NoWrap)
    text.setAccessibleName("The code")
    lay.addWidget(text, 1)
    allow, later = QtWidgets.QPushButton("Allow it here"), QtWidgets.QPushButton("Not now")
    later.setToolTip("The images that are there already can be answered. New ones are not made on this computer")
    allow.setAutoDefault(False)
    later.setDefault(True)
    allow.clicked.connect(box.accept)
    later.clicked.connect(box.reject)
    lay.addLayout(theme.side_by_side((QtWidgets.QWidget(), 1), (allow, 0), (later, 0)))
    later.setFocus()
    if box.exec() != QtWidgets.QDialog.DialogCode.Accepted:
        return False
    try:
        own.allow(quest)
    except OSError as error:
        QtWidgets.QMessageBox.warning(parent, "Code of this quest", f"This could not be kept on this computer: {error}")
        return False
    return True
