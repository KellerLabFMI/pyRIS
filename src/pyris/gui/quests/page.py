"""The page Quests: short labelling games, whose answers train the networks of the lab (engine/quests/).

Nothing is made, read or started before somebody opens the page. While this computer records, it does nothing at all: no thread reads, no process
calculates (engine/quests/desk.py), and the timer here only looks whether the recording has ended.
"""

from __future__ import annotations

import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE, set_kind

from ...engine import helpers, profiles
from ...engine.quests import play as p
from ...engine.quests.desk import ROUND, Desk
from ...engine.quests.files import NO, UNSURE, YES
from .. import tables, theme
from ..behaviour.marks import words_of
from .board import KINDS, Board

Key = QtCore.Qt.Key
GAMES = {"spines": "Spine or not?", "cells": "Cell or not?", "pose": "Where is it?"}
ABOUT = {"spines": "Dendritic spines in z series of the two-photon microscope",
         "cells": "Cells in time series of the two-photon microscope",
         "pose": "Pupil, paws and other body parts of the mouse, from the behaviour cameras"}
ONE = {"spines": "spine", "cells": "cell"}


class QuestsPlace(QtWidgets.QWidget):
    """The place of the page in a window. The page itself is made when it is opened for the first time."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.page: QuestsPage | None = None
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)

    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        QtCore.QTimer.singleShot(0, self, self._look)

    def _look(self) -> None:
        if self.page is None and self.isVisible():
            self.page = QuestsPage(user_of(self.win.cfg), say=getattr(self.win.engine, "log", None))
            self.layout().addWidget(self.page)
            self.win.closed.connect(self.page.end)


def user_of(cfg: dict) -> str:
    return profiles.split(cfg.get("_profile") or "")[0]


class Scoreboard(QtWidgets.QTableWidget):
    """How many images of each setup were answered: all setups get their turn."""

    HEADERS = ("Setup", "Answered", "Images")

    def __init__(self):
        super().__init__()
        tables.set_up(self, self.HEADERS, self.HEADERS[1:], read_only=True)
        self.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.NoSelection)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        head = self.horizontalHeader()
        head.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        for c in (1, 2):
            head.setSectionResizeMode(c, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self._rows = None

    def set_shares(self, shares: dict) -> None:
        rows = [(setup, done, n) for setup, (done, n) in sorted(shares.items())]
        if rows == self._rows:
            return
        self._rows = rows
        self.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, value in enumerate(row):
                self.setItem(r, c, QtWidgets.QTableWidgetItem(f"{value:,}" if c else value))


class QuestsPage(QtWidgets.QWidget):
    def __init__(self, user: str = "", desk: Desk | None = None, say=None):
        super().__init__()
        self.desk = desk or Desk(say=say or (lambda text, level="INFO": None))
        self.play: p.Play | None = None
        self.game = "spines"
        self.done = 0  # images of this round
        self.counted = {YES: 0, NO: 0, UNSURE: 0}  # in this round
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        side = QtWidgets.QVBoxLayout()
        side.setSpacing(SIZE["gap"])
        for panel, share in ((self._build_games(user), 0), (self._build_round(), 0), (self._build_setups(), 1)):
            panel.setFixedWidth(330)
            side.addWidget(panel, share)
        lay.addLayout(side)
        lay.addWidget(self._build_question(), 1)
        self._keys()
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self._tick)
        self.games.setCurrentRow(0)

    # ------------------------------------------------------------------ the parts of the page
    def _build_games(self, user: str):
        g = theme.Panel("Quests")
        self.games = QtWidgets.QListWidget()
        set_kind(self.games, "sidelist")
        self.games.setAccessibleName("Games")
        self.games.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)  # the arrow keys are for the answers
        self.games.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for game, title in GAMES.items():
            item = QtWidgets.QListWidgetItem(title)
            item.setToolTip(ABOUT[game])
            self.games.addItem(item)
        self.games.setFixedHeight(sum(self.games.sizeHintForRow(k) for k in range(len(GAMES))) + 2 * self.games.frameWidth() + 2)
        self.games.currentRowChanged.connect(lambda k: self.choose(list(GAMES)[k]))
        g.body.addWidget(self.games)
        self.about = theme.label("", wrap=True)
        g.body.addWidget(self.about)
        self.who = QtWidgets.QLineEdit(user)
        self.who.setPlaceholderText("Your name")
        self.who.setToolTip("Stands in the names of your answers, so that they can be compared with those of others")
        self.who.editingFinished.connect(self._use)
        g.body.addWidget(theme.form_field("Who plays", self.who))
        self.where = QtWidgets.QComboBox()
        self.where.addItems(["All setups of the lab, in turn", "A folder of my own"])
        self.where.currentIndexChanged.connect(self._where_changed)
        g.body.addWidget(theme.form_field("Images from", self.where))
        self.folder = theme.PathEdit()
        self.folder.setPlaceholderText("A folder with recordings")
        self.folder.editingFinished.connect(self._use)
        self.folder_field = QtWidgets.QWidget()
        row = theme.folder_row(self.folder, self._choose_folder)
        row.setContentsMargins(0, 0, 0, 0)
        self.folder_field.setLayout(row)
        self.folder_field.hide()
        g.body.addWidget(self.folder_field)
        return g

    def _build_round(self):
        g = theme.Panel("This round")
        self.of_round = QtWidgets.QLabel("")
        g.body.addWidget(self.of_round)
        self.bar = QtWidgets.QProgressBar()
        self.bar.setRange(0, ROUND)
        self.bar.setTextVisible(False)
        g.body.addWidget(self.bar)
        self.score = theme.label("", wrap=True)
        g.body.addWidget(self.score)
        return g

    def _build_setups(self):
        g = theme.Panel("Images of all setups")
        self.shares = Scoreboard()
        g.body.addWidget(self.shares, 1)
        self.state = theme.Status()
        g.body.addWidget(self.state)
        self.network = theme.label("", wrap=True)
        g.body.addWidget(self.network)
        return g

    def _build_question(self):
        g = theme.Panel("Question")
        self.title = g.findChild(QtWidgets.QLabel)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        self.words = QtWidgets.QLabel("")
        self.words.setWordWrap(True)
        row.addWidget(self.words, 1)
        self.kind = QtWidgets.QComboBox()
        self.kind.setToolTip("The picture beside the maximum projection")
        self.kind.setAccessibleName(self.kind.toolTip())
        self.kind.currentIndexChanged.connect(lambda _k: self.board.show_other(self.kind.currentData()) if self.kind.currentData() else None)
        row.addWidget(self.kind)
        self.draw_btn = QtWidgets.QPushButton("Draw outline")
        self.draw_btn.setCheckable(True)
        self.draw_btn.setToolTip("Click corner by corner around the cell, and end with a double click. The right button takes the last corner back (D)")
        self.draw_btn.clicked.connect(self._draw)
        self.hide_btn = QtWidgets.QPushButton("Hide marks")
        self.hide_btn.setCheckable(True)
        self.hide_btn.setToolTip("The image without anything on it (H)")
        self.hide_btn.toggled.connect(lambda on: self.board.hide_marks(on))
        for b in (self.draw_btn, self.hide_btn):
            row.addWidget(b)
        g.body.addLayout(row)
        self.board = Board()
        self.board.clicked.connect(self._clicked)
        self.board.drawn.connect(self._drawn)
        self.empty = theme.Status()  # instead of the images
        self.empty.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Fixed)
        g.body.addWidget(self.empty)
        g.body.addWidget(self.board, 1)
        self.trace = pg.PlotWidget()  # cells: brightness of the one that is asked about
        self.trace.setFixedHeight(110)
        self.trace.setMouseEnabled(x=False, y=False)
        self.trace.setMenuEnabled(False)
        self.trace.hideButtons()
        self.trace.setLabel("bottom", "Time (s)")
        self.trace.getPlotItem().getAxis("left").setWidth(48)
        g.body.addWidget(self.trace)
        g.body.addLayout(self._build_answers())
        return g

    def _build_answers(self):
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        self.back_btn = QtWidgets.QPushButton("Back")
        self.back_btn.setToolTip("Takes back your last answer in this image (Backspace)")
        self.back_btn.clicked.connect(self.back)
        self.no_btn, self.unsure_btn, self.yes_btn = (QtWidgets.QPushButton() for _ in range(3))
        self.skip_btn = QtWidgets.QPushButton("Another image")
        self.skip_btn.setToolTip("Leaves this image without an answer (S)")
        self.skip_btn.clicked.connect(self.skip)
        for b, answer, arrow in ((self.no_btn, NO, "left"), (self.unsure_btn, UNSURE, "down"), (self.yes_btn, YES, "right")):
            b.setMinimumWidth(190)
            b.setIcon(theme.own_icon(f"arrow-{arrow}"))
            b.clicked.connect(lambda _on=False, answer=answer: self.say(answer))
        row.addWidget(self.back_btn)
        row.addStretch(1)
        for b in (self.no_btn, self.unsure_btn, self.yes_btn):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(self.skip_btn)
        return row

    def _keys(self) -> None:
        for keys, do in (((Key.Key_Right, Key.Key_Return, Key.Key_Enter), lambda: self.say(YES)), ((Key.Key_Left,), lambda: self.say(NO)),
                         ((Key.Key_Down,), lambda: self.say(UNSURE)), ((Key.Key_Backspace,), self.back), ((Key.Key_S,), self.skip),
                         ((Key.Key_H,), self.hide_btn_click), ((Key.Key_D,), lambda: self.draw_btn.isVisible() and self.draw_btn.click()),
                         ((Key.Key_Escape,), self._stop_drawing), ((Key.Key_PageUp,), lambda: self.board.turn_depth(-1)),
                         ((Key.Key_PageDown,), lambda: self.board.turn_depth(1))):
            for key in keys:
                shortcut = QtGui.QShortcut(QtGui.QKeySequence(key), self, do)
                shortcut.setContext(QtCore.Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)

    def hide_btn_click(self) -> None:
        self.hide_btn.toggle()

    # ------------------------------------------------------------------ which game, whose images
    def choose(self, game: str) -> None:
        self._put_back()
        self.game = game
        self.about.setText(ABOUT[game])
        self.done, self.counted = 0, dict.fromkeys(self.counted, 0)
        self._use()
        self.setFocus()

    def _where_changed(self, k: int) -> None:
        self.folder_field.setVisible(k == 1)
        self._use()

    def _choose_folder(self) -> None:
        path = QtWidgets.QFileDialog.getExistingDirectory(self, "Folder with recordings", self.folder.text())
        if path:
            self.folder.setText(path)
            self._use()

    def _use(self) -> None:
        own = self.folder.text().strip().strip('"') if self.where.currentIndex() == 1 else ""
        before = self.desk.game, self.desk.me, self.desk.own_folder
        if self.isVisible():
            self.desk.use(self.game, self.who.text(), own)
        if (self.desk.game, self.desk.me, self.desk.own_folder) != before:
            self._put_back()
        self._show()

    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        self._use()
        self.timer.start()
        self.setFocus()

    def hideEvent(self, ev) -> None:
        super().hideEvent(ev)
        self.timer.stop()

    def end(self) -> None:
        """The program closes."""
        self.timer.stop()
        self.desk.close()

    # ------------------------------------------------------------------ the game
    def _put_back(self) -> None:
        """The image that is shown was not finished."""
        if self.play is not None:
            self.desk.leave(self.play.q)
            self.play = None
            self.board.set_play(None)

    def _tick(self) -> None:
        if self.play is None and not helpers.recording():
            q = self.desk.next()
            if q is not None and q.game == self.game:
                self._open(q)
        self._show_state()

    def _open(self, q) -> None:
        if self.done >= ROUND:
            self.done, self.counted = 0, dict.fromkeys(self.counted, 0)
        self.play = p.Play(q)
        self.hide_btn.setChecked(False)
        self.board.set_play(self.play)
        self.kind.blockSignals(True)
        self.kind.clear()
        for k in q.kinds:
            if k != "max":
                self.kind.addItem(KINDS.get(k, k), k)
        self.kind.setCurrentIndex(max(0, self.kind.findData(self.board.other_kind)))
        self.kind.blockSignals(False)
        self._show()

    def say(self, answer: int) -> None:
        if self.play is None:
            return
        self.play.say(answer)
        self._went_on()

    def back(self) -> None:
        if self.play is not None and self.play.back():
            self._went_on()

    def skip(self) -> None:
        """It may come again, but not at once."""
        if self.play is not None:
            self.play = None
            self.board.set_play(None)
            self._tick()
            self._show()

    def _clicked(self, picture: int, y: float, x: float) -> None:
        if self.play is None or not self.play.pose and self.play.stage == p.MARK:
            return  # while it is asked whether a mark is one, a click means nothing
        self.play.click(picture, y, x)
        self._went_on()

    def _draw(self, on: bool) -> None:
        if on and self.play is not None:
            self.board.start_drawing()
        else:
            self._stop_drawing()

    def _stop_drawing(self) -> None:
        self.board.stop_drawing()
        self.draw_btn.setChecked(False)

    def _drawn(self, mask) -> None:
        self.draw_btn.setChecked(False)
        if self.play is not None:
            self.play.draw(mask)
            self._went_on()

    def _went_on(self) -> None:
        if self.play.stage == p.DONE:
            answer = self.play.answer(self.desk.me)
            self.desk.give(self.play.q, answer)
            for k in self.counted:
                self.counted[k] += int((answer.said == k).sum())
            self.counted[YES] += len(answer.added)
            self.done += 1
            self.play = None
            self.board.set_play(None)
            self._tick()  # the next one is mostly there already
        else:
            self.board.show_marks()
        self._show()

    # ------------------------------------------------------------------ words
    def _question(self) -> tuple[str, str, str, str]:
        """(question, and what the three buttons say)"""
        play, q = self.play, self.play.q
        if q.game != "pose":
            one = ONE[q.game]
            if play.stage == p.MARK:
                where = "between the four lines" if q.game == "spines" else "in the bright outline"
                return f"Is this a {one}? The one {where}, {play.at + 1} of {len(play.asks)}", f"No {one}", "Cannot tell", f"A {one}"
            how = "Click it in the image." if q.game == "spines" else "Click it, or draw its outline."
            return f"Is a {one} without a mark? {how}", "", "Cannot tell for all", "None is missing"
        what = "the edge of the pupil" if play.pupil else words_of(q.parts[play.at])
        if play.stage == p.MARK:
            return f"Is {what} here? Or click the right place", "No", "Cannot be seen", "Yes, here"
        if play.pupil:
            n = len(play.edge)
            more = f", at least {p.EDGE - n} more" if n < p.EDGE else ". Yes, when the line is on the edge"
            return f"Click the edge of the pupil, all around it: {n} clicks{more}", "", "Cannot be seen", "Yes, here"
        return f"Click: {what}", "", "Cannot be seen", ""

    def _show(self) -> None:
        play = self.play
        self.board.setVisible(play is not None)
        self.empty.setVisible(play is None)
        self.trace.setVisible(play is not None and self.game == "cells" and play.q.traces.size > 0)
        self.kind.setVisible(play is not None and self.kind.count() > 1)
        self.draw_btn.setVisible(play is not None and self.game == "cells")
        self.hide_btn.setVisible(play is not None)
        for b in (self.back_btn, self.no_btn, self.unsure_btn, self.yes_btn, self.skip_btn):
            b.setEnabled(play is not None)
        self.title.setText(GAMES[self.game])
        if play is None:
            self.words.setText("")
        else:
            question, *answers = self._question()
            self.words.setText(question)
            self.back_btn.setEnabled(bool(play._before))
            for b, words, key in zip((self.no_btn, self.unsure_btn, self.yes_btn), answers, ("arrow to the left", "arrow down", "arrow to the right, or Enter")):
                b.setText(words)
                b.setToolTip(f"Key: {key}")
                b.setVisible(bool(words))
            self.yes_btn.setEnabled(play.stage != p.CLICK or play.ellipse() is not None)
            self._show_trace()
        self.bar.setValue(self.done)
        self.of_round.setText(f"{self.done} of {ROUND} images answered")
        said = play.said if play is not None else []
        yes, no, unsure = (self.counted[k] + said.count(k) for k in (YES, NO, UNSURE))
        yes += len(play.added) if play is not None else 0
        one = ONE.get(self.game, "body part")
        self.score.setText(f"{yes} {one}{'s' * (yes != 1)}, {f'{no} not, ' if self.game != 'pose' else ''}{unsure} {'cannot be seen' if self.game == 'pose' else 'not clear'}")
        self._show_state()

    def _show_trace(self) -> None:
        q = self.play.q
        if self.trace.isHidden():
            return
        self.trace.clear()
        k = self.play.at
        if self.play.stage == p.MARK and 0 <= k < len(q.traces):
            y = q.traces[k]
            x = [n / q.trace_hz for n in range(len(y))] if q.trace_hz > 0 else list(range(len(y)))
            self.trace.plot(x, y, pen=pg.mkPen(theme.current().accent, width=1))
        self.trace.setLabel("left", "ΔF/F")

    def _show_state(self) -> None:
        kind, words = self.desk.state()
        self.state.set(kind, words)
        self.empty.set(kind if kind != "ok" else "idle", words if kind != "ok" or self.desk.open_for_me() else
                       "You have answered all images. New ones come with the next recordings, or choose a folder of your own.")
        self.shares.set_shares(self.desk.shares())
        network = self.desk.network
        self.network.setText(f"Proposals by the network of {network[1].get('at', '') or 'the lab'}" if network else "No network yet: the first labels train one")
        people = self.desk.people()
        if people:
            best = ", ".join(f"{who} {n}" for who, n in people.most_common(3))
            self.network.setText(f"{self.network.text()}\nImages answered: {best}")
