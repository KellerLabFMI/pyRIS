"""The page Training: starts the training of the networks of Quests on this computer, and shows how far each one is and how good it is.

What happens is in engine/quests/training.py; this page shows it three times a second and passes on what is pressed.
"""

from __future__ import annotations

from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE

from ...engine.quests import parcel, training
from ...engine.quests.files import GAMES, like
from .. import tables, theme
from .page import about_of, title_of

LOOK_MS = 300
IMAGES = 10, 10_000  # least and most before a training
SHOWN = 3  # people named


class Results(QtWidgets.QTableWidget):
    """The networks of a game, the newest at the top."""

    HEADERS = ("Network of", "Images", "Found", "Wrong")

    def __init__(self):
        super().__init__()
        tables.set_up(self, self.HEADERS, self.HEADERS[1:], read_only=True)
        self.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.NoSelection)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.setToolTip("Found: how many of those in recordings that were kept out of the training. Wrong: marks where there is nothing.\n"
                        "The network at the top is the one that all setups use.")
        head = self.horizontalHeader()
        head.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        for c in range(1, len(self.HEADERS)):
            head.setSectionResizeMode(c, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self._rows = None

    @staticmethod
    def row(about: dict) -> tuple[str, str, str, str]:
        new = about.get("new")
        if not isinstance(new, dict):  # the first one
            return f"{about.get('at', '?')}, the first one", "–", "–", "–"
        right = new.get("right", 0)
        return str(about.get("at", "?")), f"{about.get('answers', 0)}", f"{right:g} of {right + new.get('missed', 0):g}", f"{new.get('wrong', 0):g}"

    def show_networks(self, found) -> None:
        rows = [self.row(about) for _, about in reversed(found)]
        if rows == self._rows:
            return
        self._rows = rows
        self.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, words in enumerate(row):
                self.setItem(r, c, QtWidgets.QTableWidgetItem(words))


class GamePanel(theme.Panel):
    """One game: its answers, its training, its networks."""

    def __init__(self, game: str, work: training.Training):
        super().__init__(title_of(game, {}) if game else "Quests of your own")
        self.game, self.work = game, work
        self.about = theme.label(about_of(game, {}), wrap=True)
        self.body.addWidget(self.about)
        self.answered = theme.label("", "", wrap=True)
        self.body.addWidget(self.answered)
        self.state = theme.Status()
        self.body.addWidget(self.state)
        self.bar = QtWidgets.QProgressBar()
        self.bar.setTextVisible(False)
        self.body.addWidget(self.bar)
        self.row = row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        self.train_btn = QtWidgets.QPushButton("Train now")
        self.train_btn.clicked.connect(lambda: work.train(self.game))
        self.first_btn = QtWidgets.QPushButton("Choose the first network")
        self.first_btn.setToolTip("Spines: a network of DeepD3 (.h5). It is put into the shared folder, and all further ones learn from there" if game == "spines" else
                                  "A network of Cellpose 3 (.onnx, with its .pth beside it). It is put into the shared folder, and all further ones learn from there")
        self.first_btn.clicked.connect(self._first)
        for b in (self.train_btn, self.first_btn):
            row.addWidget(b)
        row.addStretch(1)
        self.body.addLayout(row)
        self.results = Results()
        self.body.addWidget(self.results, 1)

    def _first(self) -> None:
        kinds = "Networks (*.h5 *.onnx)" if self.game == "spines" else "Networks (*.onnx)"
        file, _ = QtWidgets.QFileDialog.getOpenFileName(self, f"First network for {title_of(self.game, self.work.quests)}", "", kinds)
        if file:
            self.work.begin(self.game, file)

    def look(self) -> None:
        work, known = self.work, self.work.known.get(self.game)
        if known is None:  # its quest was just taken away
            return
        people = ", ".join(f"{who} {n}" for who, n in known.people.most_common(SHOWN))
        self.answered.setText((f"{known.answered} image{'s' * (known.answered != 1)} answered" + (f": {people}" if people else "")) if work.looked else "")
        part = work.part(self.game)
        self.bar.setValue(round(100 * (part or 0)))
        self.state.set(*self._words(part))
        why = work.why_not(self.game)
        self.train_btn.setEnabled(not why)
        self.train_btn.setToolTip(why or "With all answers so far. The new network is used only if it is clearly better than the one before")
        self.first_btn.setVisible(work.looked and work.needs_first(self.game))
        self.first_btn.setEnabled(not work.busy and not work.resting and work.missing is not None and not work.missing.get(like(self.game)))
        self.results.show_networks(known.networks)

    def _words(self, part) -> tuple[str, str]:
        """(status kind, words)"""
        work, told = self.work, self.work.known[self.game].told
        if work.resting:
            return "idle", training.RESTS
        if work.error:
            return "error", work.error
        if part is not None:
            if work.ending:
                return "busy", "The training is being ended"
            where = f" on {told['computer']}" if work.is_trained(self.game) and told.get("computer") not in (None, work.me) else ""
            return "busy", f"Training{where}: {100 * part:.0f} %" if part else f"Training{where}: preparing"
        if work.busy == "begin" and work.game == self.game:
            return "busy", "The first network is being put into the shared folder"
        if not work.looked:
            return "idle", ""
        if work.needs_first(self.game):
            return "warning", "There is no network yet that the training can begin with."
        missing = work.known[self.game].missing(work.enough)
        words = f"The next network is due after {missing} more image{'s' * (missing != 1)}." if missing else "There are enough new images for the next network."
        last = told.get("words", "")
        if told.get("state") == "failed":
            return "error", f"The last training failed: {last}\n{words}"
        return ("ok" if told.get("better") else "idle"), f"{last}{'' if last.endswith('.') or not last else '.'} {words}".strip()


class OwnPanel(GamePanel):
    """The same for the quests that the lab has described itself (engine/quests/own.py): the one that is chosen. Hidden as long as there is none."""

    def __init__(self, work: training.Training):
        super().__init__("", work)
        self.which = QtWidgets.QComboBox()
        self.which.setAccessibleName("Quest")
        self.which.activated.connect(self._chosen)
        self.body.insertWidget(0, self.which)
        self.label_btn = QtWidgets.QPushButton("Label a folder")
        self.label_btn.clicked.connect(self._label)
        self.row.insertWidget(self.row.count() - 1, self.label_btn)
        self.labelled = theme.Status()
        self.body.insertWidget(self.body.indexOf(self.results), self.labelled)
        self._quests: dict = {}
        self.hide()

    def _chosen(self, _i: int = 0) -> None:
        self.game = self.which.currentData() or ""
        self.about.setText(about_of(self.game, self._quests))
        self.look()

    def look(self) -> None:
        if self.work.quests != self._quests:
            self._quests = self.work.quests
            names = sorted(self._quests, key=lambda g: self._quests[g].title.lower())
            self.which.clear()
            for game in names:
                self.which.addItem(self._quests[game].title, game)
            self.which.setCurrentIndex(max(0, self.which.findData(self.game)) if names else -1)
            self.setVisible(bool(names))
            self._chosen()
        elif self.game:
            super().look()
            self._look_label()

    def _look_label(self) -> None:
        work = self.work
        why = work.why_no_label(self.game)
        self.label_btn.setVisible(like(self.game) == "choice")
        self.label_btn.setEnabled(not why)
        self.label_btn.setToolTip(why or "The network answers all images of a folder by itself, and you get a table (.csv)")
        game, *state = work.labelled
        if work.busy == "label" and work.game == self.game:
            state = "busy", work.says() or "Looking for the images"
        self.labelled.set(*(state if game == self.game else ("", "")))
        self.labelled.setVisible(game == self.game and bool(state[1]))

    def _label(self) -> None:
        from .label_dialog import LabelDialog
        game, found = self.game, self.work.known[self.game].networks
        if not found:
            return
        row = Results.row(found[-1][1])
        tested = f"In recordings that it never saw, it answered {row[2]} images as people did." if "of" in row[2] else "It is not known how good it is."
        box = LabelDialog(self, title_of(game, self._quests), tested)
        if box.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            self.work.label(game, box.folder, box.every, box.table)
        box.deleteLater()


class TrainingPage(QtWidgets.QWidget):
    def __init__(self, work: training.Training):
        super().__init__()
        self.work = work
        lay = QtWidgets.QVBoxLayout(self)
        gap = SIZE["gap"]
        lay.setContentsMargins(gap, gap, gap, gap)
        lay.setSpacing(gap)
        lay.addWidget(self._build_programs())
        lay.addWidget(self._build_zip())
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(gap)
        self.games = {game: GamePanel(game, work) for game in GAMES}
        for p in self.games.values():
            row.addWidget(p, 1)
        self.own = OwnPanel(work)
        row.addWidget(self.own, 1)
        lay.addLayout(row, 3)
        lay.addWidget(self._build_log(), 1)
        self._said, self._edited = 0, None
        self.timer = QtCore.QTimer(self, interval=LOOK_MS)
        self.timer.timeout.connect(self.look)
        self.look()

    def _build_programs(self):
        g = theme.TextPanel("This computer")
        self.programs = theme.Status()
        self.stop_btn = QtWidgets.QPushButton("Stop")
        self.stop_btn.setToolTip("Ends what is running. Nothing of it is used; the networks so far stay as they are")
        self.stop_btn.clicked.connect(self.work.stop)
        self.install_btn = QtWidgets.QPushButton("Install")
        self.install_btn.clicked.connect(self._install)
        self.copy_btn = theme.icon_button("copy", "Copy the command that installs them", self._copy)
        self.by_itself = QtWidgets.QCheckBox("Train by itself after enough new answers")
        self.by_itself.setChecked(self.work.by_itself)
        self.by_itself.setToolTip("While this window is open: as soon as so many new images of a game are answered as stands below")
        self.by_itself.clicked.connect(self.work.set_by_itself)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        row.addWidget(self.programs, 1)
        for w in (self.install_btn, self.copy_btn, self.by_itself, self.stop_btn):
            row.addWidget(w)
        g.body.addLayout(row)
        self.python = theme.PathEdit(self.work.kept.get("python", ""))
        self.python.setPlaceholderText("The one that is found by itself")
        self.python.setToolTip("Python of the environment for the training, or the folder of this environment. Empty: it is looked for in the usual places")
        self.python.editingFinished.connect(self._python_entered)
        self.python_field = theme.form_field("Python for the training", theme.folder_row(self.python, self._choose_python))
        folder = theme.PathEdit(str(self.work.folder or ""))
        folder.setReadOnly(True)
        folder.setToolTip("quest_folder in the lab's private settings")
        self.folder_field = theme.form_field("Shared folder" + (": a stand-in, only on this computer" if self.work.dummy else ""), folder)
        self.enough = QtWidgets.QSpinBox()
        self.enough.setRange(*IMAGES)
        self.enough.setSingleStep(10)
        self.enough.setKeyboardTracking(False)  # a number that is typed counts when it is complete
        self.enough.wheelEvent = lambda ev: ev.ignore()  # it counts for the whole lab: never changed in passing
        self.enough.setValue(self.work.enough)
        self.enough.setToolTip("After so many new answered images a training begins by itself; later a quarter more, if that is more. For all "
                               "games and computers of the lab. Train now does not wait for them")
        self.enough.valueChanged.connect(self.work.set_enough)
        self.enough_field = theme.form_field("New images before a training", self.enough)
        g.body.addLayout(theme.side_by_side((self.python_field, 2), (self.folder_field, 2), (self.enough_field, 1)))
        return g

    def _build_zip(self):
        g = theme.TextPanel("Train on another computer")
        g.setToolTip("For a lab without a graphics card. The answers go there as one zip, for example to a rented computer, and the networks come back as another one: docs/quests.md")
        self.zip = theme.Status()
        self.export_btn = QtWidgets.QPushButton("Export answers")
        self.export_btn.clicked.connect(lambda: self._export(parcel.ANSWERS))
        self.networks_btn = QtWidgets.QPushButton("Export networks")
        self.networks_btn.clicked.connect(lambda: self._export(parcel.NETWORKS))
        self.import_btn = QtWidgets.QPushButton("Import zip")
        self.import_btn.clicked.connect(self._import)
        self.colab_btn = QtWidgets.QPushButton("Open Colab")
        self.colab_btn.clicked.connect(self._colab)
        self.colab_btn.setToolTip("Google Colab lends a computer with a graphics card. Its page asks for the zip of Export answers, trains, and gives back the zip for Import zip")
        self._zip_tips = {self.export_btn: "All answered images with their answers, and the networks in use. Names of people, setups, recordings and folders are left out",
                          self.networks_btn: "The newest network of each quest",
                          self.import_btn: "Networks that were trained on another computer. They are checked first. Or, on that computer, the answers of a lab"}
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        row.addWidget(self.zip, 1)
        for w in (self.export_btn, self.colab_btn, self.networks_btn, self.import_btn):
            row.addWidget(w)
        g.body.addLayout(row)
        return g

    def _build_log(self):
        g = theme.Panel("What the training says")
        self.log = QtWidgets.QPlainTextEdit()
        self.log.setProperty("kind", "log")
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(training.LINES)
        self.log.setMinimumHeight(4 * self.log.fontMetrics().lineSpacing())
        g.body.addWidget(self.log)
        return g

    # ------------------------------------------------------------------ what is pressed
    def _choose_python(self) -> None:
        path = QtWidgets.QFileDialog.getExistingDirectory(self, "Folder of the environment for the training", self.python.text())
        if path:
            self.python.setText(path)
            self._python_entered()

    def _python_entered(self) -> None:
        if self.python.text().strip() != self.work.kept.get("python", ""):
            self.work.choose(self.python.text())
            self.python.setText(self.work.kept.get("python", ""))

    def _export(self, what: str) -> None:
        by_code = [q.title for g, q in self.work.quests.items() if "train" in q.does and (known := self.work.known.get(g)) and known.answered] if what == parcel.ANSWERS else []
        if by_code and not self._sure("Export answers", "The code of your lab goes into the zip as it is", "It is needed for the training of "
                                      f"{', '.join(by_code)}. Look for names and folders in quest.py first, if they are not to leave the lab.", "Export"):
            return
        name = "quests_answers.zip" if what == parcel.ANSWERS else "quests_networks.zip"
        file, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export", name, "Zip (*.zip)")
        if file and not file.lower().endswith(".zip"):
            file += ".zip"
            if Path(file).exists() and not self._sure("Export", f"Replace {Path(file).name}?", "There is a file of this name already.", "Replace", warn=True):
                return
        if file:
            self.work.export(what, file)

    def _colab(self) -> None:
        """Nothing is sent from here: the user chooses the zip on that page."""
        if self._sure("Open Colab", "Train on a computer of Google?", "The page opens in your browser and asks for the zip that Export answers has written. The images in it "
                      "then lie with Google. Ask your lab first if that is allowed.", "Open"):
            if not QtGui.QDesktopServices.openUrl(QtCore.QUrl(training.COLAB)):
                self.work.zip = "warning", f"No browser could be opened. The address is {training.COLAB}"

    def _import(self) -> None:
        file, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Import zip", "", "Zip (*.zip)")
        if file:
            self.work.peek(file)

    def _opened(self) -> None:
        """A zip was chosen, and it is known what is in it."""
        (file, about, doubts), self.work.opened = self.work.opened, None
        if about["what"] == parcel.ANSWERS:
            if self._sure("Import zip", f"Take over {parcel.in_words(about)}?", "They go into the folder for Quests of this computer, to train networks here. "
                          f"At the lab itself they are not needed.\n{self.work.folder}", "Import"):
                self.work.bring(file)
            return
        lines = []
        for game, g in about["games"].items():
            new, old = (self._found(g.get("about", {}).get(which)) for which in ("new", "old"))
            lines.append(f"{title_of(game, self.work.quests)}: found {new}, the one before {old}.{f' {doubts[game]}.' if doubts.get(game) else ''}")
        if self._sure("Import zip", "Use these networks on all setups?", "\n".join(lines), "Use them", warn=any(doubts.values())):
            self.work.bring(file, replace=any(doubts.values()))

    @staticmethod
    def _found(n) -> str:
        try:
            return f"{n['right']:g} of {n['right'] + n['missed']:g}"
        except (TypeError, KeyError, ValueError):
            return "unknown"

    def _sure(self, title: str, words: str, more: str, yes: str, warn: bool = False) -> bool:
        kind = QtWidgets.QMessageBox.Icon.Warning if warn else QtWidgets.QMessageBox.Icon.Question
        box = QtWidgets.QMessageBox(kind, title, words, parent=self)
        box.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        box.setInformativeText(more)
        go = box.addButton(yes, QtWidgets.QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(box.addButton("Cancel", QtWidgets.QMessageBox.ButtonRole.RejectRole))
        box.exec()
        return box.clickedButton() is go

    def _install(self) -> None:
        box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Question, "Install", "Install the programs for the training?", parent=self)
        box.setInformativeText(f"PyTorch, DeepLabCut and Cellpose from conda-forge into {training.PLACE}. About 3 GB are downloaded. "
                               "They take 9 GB on the disk, the cache of the installer more. It takes some minutes. pyRIS itself is not changed.")
        go = box.addButton("Install", QtWidgets.QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Cancel", QtWidgets.QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is go:
            self.work.install()

    def _copy(self) -> None:
        QtWidgets.QApplication.clipboard().setText(training.as_typed(training.install_command(training.find_installer() or "micromamba")))
        QtWidgets.QToolTip.showText(self.copy_btn.mapToGlobal(self.copy_btn.rect().bottomLeft()), "Copied", self.copy_btn)

    # ------------------------------------------------------------------ what is shown
    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        self.work.look_again()
        self._installer = training.find_installer()
        self.look()
        self.timer.start()

    def hideEvent(self, ev) -> None:
        super().hideEvent(ev)
        self.timer.stop()

    def look(self) -> None:
        work = self.work
        kind, words = work.programs
        if work.busy == "install":
            kind, words = "busy", "The programs for the training are being installed"
        self.programs.set(kind, words)
        lacks = work.busy != "install" and (words == training.NOT_FOUND or bool(work.missing and any(work.missing.values())))
        installer = getattr(self, "_installer", None)
        self.install_btn.setVisible(lacks)
        self.install_btn.setEnabled(bool(installer) and not work.busy and not work.resting)
        self.install_btn.setToolTip("From conda-forge: about 3 GB to download, 9 GB on the disk" if installer else
                                    "micromamba was not found on this computer. Install it first (docs/quests.md), then open this page again")
        self.copy_btn.setVisible(lacks)
        self.stop_btn.setEnabled(bool(work.busy) and not work.ending)
        self.by_itself.setChecked(work.by_itself)
        self.enough.setEnabled(work.folder is not None and not work.error)
        if self.enough.value() != work.enough:  # it was changed on another computer
            with QtCore.QSignalBlocker(self.enough):
                self.enough.setValue(work.enough)
        self.python.setEnabled(not work.busy)
        self.python.browse.setEnabled(not work.busy)
        for p in (*self.games.values(), self.own):
            p.look()
        self._look_zip()
        if new := min(work.said - self._said, len(work.lines)):
            self._said = work.said
            self.log.appendPlainText("\n".join(list(work.lines)[-new:]))

    def _look_zip(self) -> None:
        work = self.work
        self.zip.set(*(("busy", training.ZIPS[work.busy]) if work.busy in training.ZIPS else work.zip if work.zip[1] else
                       ("", "For a lab without a graphics card: the answers go to another computer or to Google Colab as a zip, and the networks come back as one.")))
        why = work.why_no_zip()
        none = {self.export_btn: "" if any(k.answered for k in work.known.values()) else "No image is answered yet: play Quests first",
                self.networks_btn: "" if any(k.networks for k in work.known.values()) else "There is no network yet"}
        for b, tip in self._zip_tips.items():
            b.setEnabled(not (why or none.get(b)))
            b.setToolTip(why or none.get(b) or tip)
        if work.opened is not None and self.isVisible():
            self.timer.stop()  # one question at a time
            self._opened()
            self.timer.start()
