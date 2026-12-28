"""The page Training: starts the training of the networks of Quests on this computer, and shows how far each one is and how good it is.

What happens is in engine/quests/training.py; this page shows it three times a second and passes on what is pressed.
"""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from ...engine.quests import training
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
        row = QtWidgets.QHBoxLayout()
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


class TrainingPage(QtWidgets.QWidget):
    def __init__(self, work: training.Training):
        super().__init__()
        self.work = work
        lay = QtWidgets.QVBoxLayout(self)
        gap = SIZE["gap"]
        lay.setContentsMargins(gap, gap, gap, gap)
        lay.setSpacing(gap)
        lay.addWidget(self._build_programs())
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
        if new := min(work.said - self._said, len(work.lines)):
            self._said = work.said
            self.log.appendPlainText("\n".join(list(work.lines)[-new:]))
