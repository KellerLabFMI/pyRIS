"""The page Quests: short labelling games, whose answers train the networks of the lab (engine/quests/).

It opens with a button for each game (start.py), whenever somebody comes to it; a round that was begun goes on when its game is chosen again. Then one
question at a time: large pictures, and below them, in the same three columns, what is around, the question with its three
answers as arrow keys (keys.py), and the contrast (board.py). Who wants to can put outlines and places right as well: "Feeling adventurous?" above the
answers opens what is needed for it (`Tools`). Everything else opens with one small button (`Options`).

Nothing is made, read or started before somebody opens the page (place.py). While this computer records, it does nothing at all: no thread reads, no
process calculates (engine/quests/desk.py), nothing is drawn or answered, and the timer here only looks whether the recording has ended. Then the same
image goes on. Behind another page it only saves what was answered.
"""

from __future__ import annotations

import html
import time

import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE, icon, set_kind

from ...engine import users
from ...engine.quests import files, own, template
from ...engine.quests import play as p
from ...engine.quests.desk import RESTS, ROUND, Desk
from ...engine.quests.files import NO, UNSURE, YES, name_in_vr, person_name
from ...engine.quests.shapes import SPINE_SHAPES
from .. import tables, theme
from ..behaviour.marks import words_of
from ..detach import on_screen
from .board import ASK, Board
from .choices import Choices
from .confetti import Confetti
from .keyboard import BACK, SPACE
from .keys import ArrowKeys
from .shapes import WIDE, SpineShapes
from .start import Start
from .vr import InVr

Key = QtCore.Qt.Key
GAMES = {"spines": "Spine by me", "cells": "Ring any cells?", "pose": "Say cheese"}
ABOUT = {"spines": "Dendritic spines in z series of the two-photon microscope",
         "cells": "Cells in time series of the two-photon microscope",
         "pose": "Pupil, paws and other body parts of the mouse, from the behaviour cameras"}
ONE = {"spines": "spine", "cells": "cell", "pose": "body part"}
WHERE = {"snout": "its tip", "whiskers": "the middle of the pad from which they grow", "back": "its highest point", "tail_base": "where the tail begins",
         "tail_tip": "its end"}  # so that all people click the same place. Any other body part: its middle
DRAWING = "Draw around the cell in one stroke, with the left button held down. Or click corner by corner, and twice for the last one."
LEAST = 1100  # pixels: width of the game, if the window has them
LOW = 800  # pixels: in a page that is not as high, the gaps and the words take less room, so that the pictures stay large
NEW_S = 20.0  # so long somebody new to a quest sees what the keys do, and how large the shapes are
HELD_S = 0.35  # a key that is down for longer is held
NOTE_S = 0.4  # without an image, until the page says why: the next one is mostly there at once
MOVE, TURN, LARGER = 1 / 400, 0.5, 1.01  # a template with one press of a key: of the width of the image; degrees; times
TAKE_BACK = "The image before this one, to answer it again (Backspace)"


def title_of(game: str, quests: dict) -> str:
    """quests: those that the lab has described itself (engine/quests/own.py)."""
    return GAMES.get(game) or (quests[game].title if game in quests else game)


def about_of(game: str, quests: dict) -> str:
    return ABOUT.get(game) or (quests[game].about if game in quests else "")


class _Time(pg.AxisItem):
    """With the unit at each number, so that no line for a title is needed below."""
    unit = " s"

    def tickStrings(self, values, scale, spacing):
        return [words + self.unit for words in super().tickStrings(values, scale, spacing)]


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


class Options(QtWidgets.QFrame):
    """Who plays, whose images, and how far all setups are. It opens below its button, and closes with a click beside it."""

    changed = QtCore.Signal()

    def __init__(self, parent: QtWidgets.QWidget, user: str):
        super().__init__(parent, QtCore.Qt.WindowType.Popup)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(*4 * (SIZE["padding"],))
        lay.setSpacing(SIZE["gap"])
        self.who = QtWidgets.QLineEdit(user)
        self.who.setPlaceholderText("Your name")
        self.who.setToolTip("Stands in the names of your answers, so that they can be compared with those of others")
        self.who.editingFinished.connect(self.changed)
        lay.addWidget(theme.form_field("Who plays", self.who))
        self.of_all, self.of_mine = QtWidgets.QRadioButton("All setups of the lab, in turn"), QtWidgets.QRadioButton("A folder of my own")
        self.of_all.setChecked(True)
        self.of_mine.toggled.connect(self._where_changed)
        both = QtWidgets.QVBoxLayout()
        both.setSpacing(SIZE["gap"])
        for b in (self.of_all, self.of_mine):
            both.addWidget(b)
        lay.addWidget(theme.form_field("Images from", both))
        self.folder = theme.PathEdit()
        self.folder.setPlaceholderText("A folder with recordings")
        self.folder.editingFinished.connect(self.changed)
        self.folder_field = QtWidgets.QWidget()
        row = theme.folder_row(self.folder, self._choose_folder)
        row.setContentsMargins(0, 0, 0, 0)
        self.folder_field.setLayout(row)
        self.folder_field.hide()
        lay.addWidget(self.folder_field)
        self.shares = Scoreboard()
        lay.addWidget(self.shares, 1)
        self.network = theme.label("", wrap=True)
        lay.addWidget(self.network)
        self.change_btn = QtWidgets.QPushButton("Change this quest")
        self.change_btn.setIcon(theme.own_icon("pencil-simple"))
        self.change_btn.setToolTip("Its question, answers and images. The answers so far are kept")
        lay.addWidget(self.change_btn, 0, QtCore.Qt.AlignmentFlag.AlignLeft)

    @property
    def own_folder(self) -> str:
        return self.folder.text().strip().strip('"') if self.of_mine.isChecked() else ""

    def _where_changed(self, mine: bool) -> None:
        self.folder_field.setVisible(mine)
        self.changed.emit()

    def _choose_folder(self) -> None:
        path = QtWidgets.QFileDialog.getExistingDirectory(self.parentWidget(), "Folder with recordings", self.folder.text())
        if path:
            self.folder.setText(path)
            self.changed.emit()

    def open_below(self, button: QtWidgets.QWidget) -> None:
        self.adjustSize()  # what is shown differs between the quests
        size = QtCore.QSize(340, max(self.sizeHint().height(), self.heightForWidth(340)))
        at = QtCore.QRect(button.mapToGlobal(QtCore.QPoint(button.width() - size.width(), button.height())), size)
        self.setGeometry(on_screen(at, [button.screen().availableGeometry()]))
        self.show()


TOOL = 28  # pixels: width of a tool; six of them stand beside three other buttons


class Tools(QtWidgets.QStackedWidget):
    """To put an outline right: closed one button, open some more in its place, so that nothing else moves. Most of it is done in the
    pictures (board.py): a click draws an outline from there, a drag moves it, and for cells the wheel shrinks and enlarges it."""

    opened = QtCore.Signal(bool)

    def __init__(self):
        super().__init__()
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Fixed)
        self.open_btn = QtWidgets.QPushButton("Feeling adventurous?")
        self.open_btn.clicked.connect(lambda: self.open(True))
        self.draw_btn = self._button("pencil-simple", "Draw")
        self.draw_btn.setToolTip("Draw a new outline by hand (B)")
        self.draw_btn.setCheckable(True)
        self.shrink_btn, self.enlarge_btn = self._button("minus", "Shrink"), self._button("plus", "Enlarge")
        self.reset_btn = self._button("rotate-left", "Reset")
        self.reset_btn.setToolTip("Reset: as it was proposed (Z)")
        self.remove_btn = self._button("trash", "Remove")
        self.close_btn = theme.icon_button("x", "Close: only yes, no and cannot tell (A)", lambda: self.open(False), own=False)
        self.close_btn.setFixedWidth(TOOL)
        self.turn_left_btn, self.turn_right_btn = self._button("rotate-left", "Turn left"), self._button("rotate-right", "Turn right")
        self.turn_left_btn.setToolTip("Turn it to the left (E, or Shift and the wheel)")
        self.turn_right_btn.setToolTip("Turn it to the right (R, or Shift and the wheel)")
        self.smaller_btn, self.larger_btn = self._button("minus", "Smaller"), self._button("plus", "Larger")
        self.smaller_btn.setToolTip("Make it smaller (C, minus, or the wheel)")
        self.larger_btn.setToolTip("Make it larger (V, plus, or the wheel)")
        self.mirror_btn, self.put_back_btn = self._button("flip-horizontal", "Mirror"), self._button("put-back", "Reset")
        self.mirror_btn.setToolTip("Mirror it, left to right: for an image that a camera has seen in a mirror (X)")
        self.put_back_btn.setToolTip("Reset: where it was at first (Z)")
        for buttons in ((self.open_btn,), (self.draw_btn, self.shrink_btn, self.enlarge_btn, self.reset_btn, self.remove_btn, self.close_btn),
                        (self.turn_left_btn, self.turn_right_btn, self.smaller_btn, self.larger_btn, self.mirror_btn, self.put_back_btn)):
            page = QtWidgets.QWidget()
            row = QtWidgets.QHBoxLayout(page)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(0)
            row.addStretch(1)
            for b in buttons:
                row.addWidget(b)
            row.addStretch(1)
            self.addWidget(page)
        self.suit("spines")

    @staticmethod
    def _button(icon: str, name: str) -> QtWidgets.QPushButton:
        """Without a word: there is no room for six of them. The picture of the keyboard has the words."""
        b = QtWidgets.QPushButton()
        b.setIcon(theme.own_icon(icon))
        b.setAccessibleName(name)
        b.setFixedWidth(TOOL)
        set_kind(b, "quiet")
        return b

    @property
    def is_open(self) -> bool:
        return self.currentIndex() == 1

    def open(self, on: bool) -> None:
        self.setCurrentIndex(int(on))
        self.opened.emit(on)

    def suit(self, game: str) -> None:
        """What this game needs. Body parts: nothing, a click puts them right anyway."""
        outlines, place = files.like(game) in ("spines", "cells"), files.like(game) == "place"
        if place or self.currentIndex() == 2:
            self.setCurrentIndex(2 if place else 0)
        outlines |= place
        if not outlines or self.parentWidget() is not None:  # without a parent it would be on the screen as a window
            self.setVisible(outlines)
        cells = files.like(game) == "cells"
        one = "object" if cells and game != "cells" else "cell" if cells else "spine"
        more = ", or the wheel" if cells else ""  # there it shows the other depths
        self.shrink_btn.setToolTip(f"Shrink the outline by a pixel (C, minus{more})")
        self.enlarge_btn.setToolTip(f"Enlarge the outline by a pixel, but not over another {one} (V, plus{more})")
        self.remove_btn.setToolTip(f"Remove it: this is no {one} (X)")
        self.open_btn.setToolTip("Put outlines right as well: draw, move, shrink, enlarge, remove (A)")

    def allow(self, can_change: bool, can_reset: bool) -> None:
        for b in (self.shrink_btn, self.enlarge_btn, self.remove_btn):
            b.setEnabled(can_change)
        self.reset_btn.setEnabled(can_reset)


class QuestsPage(QtWidgets.QWidget):
    def __init__(self, user: str = "", desk: Desk | None = None, say=None):
        super().__init__()
        self.desk = desk or Desk(say=say or (lambda text, level="INFO": None))
        self.play: p.Play | None = None
        self.game, self.user = "spines", user
        self.done = 0  # images of this round
        self.counted = dict.fromkeys((YES, NO, UNSURE), 0)  # in this round
        self.over = False  # the round: its result is shown
        self.at_start = True  # no game is chosen yet
        self.resting = False  # this computer records
        self._low = None  # the page
        self._hidden_since = None  # T was pressed then
        self._suits = ""  # the game for which the question is arranged
        self._without = self._seen_at = time.monotonic()  # since when no image is shown; the last look at the clock
        self._used: tuple = ()  # whose images of which game are shown
        self._guided = ""  # the quest whose keys were shown or not
        self._guide_s = 0.0  # so long the keys and the sizes stay for somebody new
        self.options = Options(self, user)
        self.options.changed.connect(self._use)
        self.options.change_btn.clicked.connect(self._change_quest)
        self._before: p.Play | None = None  # choice: the image that was answered last
        self._laid: dict = {}  # place: {(quest, setup): (size of the image, where the template lay on the last one)}
        self._then = None  # that was shown when somebody went back to it
        self._shelved = -1  # which quests the start shows
        self.header = self._build_header()
        self.bar = QtWidgets.QProgressBar()
        self.bar.setRange(0, 100 * ROUND)
        self.bar.setTextVisible(False)
        self.ask = self._build_question()
        self.trace = self._build_trace()
        self.board = Board(self.ask, self.trace)
        for b in self.board.lut.findChildren(QtWidgets.QAbstractButton):
            b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)  # Space and the arrow keys stay with the page
        self.board.keyboard.clicked.connect(self._key_clicked)
        self.board.clicked.connect(self._clicked)
        self.board.drawn.connect(self._drawn)
        self.board.switches.changed.connect(self._show)
        self.vr = InVr(self)
        self.board.switches.to_headset.connect(self._headset)
        self.board.dragged.connect(lambda lines, pixels, number: self._put_right(lambda play: play.shift(lines, pixels, number)))
        self.board.laid.connect(self._lay)
        self.board.resized.connect(lambda steps: self._put_right(lambda play: play.resize(steps)))
        self.note = self._build_note()
        self.start = Start(GAMES, ABOUT)
        self.start.chosen.connect(self.choose)
        self.start.wanted.connect(self._new_quest)
        for w in (self.header, self.bar, self.board, self.note, self.vr.panel, self.start):
            w.setParent(self)
        self.confetti = Confetti(self)
        self._keys()
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self._tick)
        self._show()

    # ------------------------------------------------------------------ the parts of the page
    def _build_header(self):
        w = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(w)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(2 * SIZE["gap"])
        self.start_btn = QtWidgets.QPushButton("All quests")
        self.start_btn.setIcon(theme.own_icon("arrow-left"))
        self.start_btn.setToolTip("Back to the choice. A round that was begun goes on when you choose the same quest again")
        self.start_btn.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)  # the arrow keys are for the answers
        self.start_btn.clicked.connect(self.go_to_start)
        set_kind(self.start_btn, "quiet")
        row.addWidget(self.start_btn)
        self.name = QtWidgets.QLabel()
        row.addWidget(self.name)
        row.addStretch(1)
        self.state = theme.Status(short=True)
        row.addWidget(self.state)
        self.count = theme.label("", "numbers")
        row.addWidget(self.count)
        self.options_btn = QtWidgets.QPushButton("Options")
        self.options_btn.setIcon(icon("gear"))
        self.options_btn.setToolTip("Who plays, whose images, what is shown, and how far all setups are")
        self.options_btn.clicked.connect(self._open_options)
        self.options_btn.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        row.addWidget(self.options_btn)
        return w

    def _build_question(self):
        """In the middle, below the picture in the middle: the question, the three answers, and what is needed now and then."""
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        middle = QtCore.Qt.AlignmentFlag.AlignHCenter
        lay.addStretch(1)
        self.title, self.which = QtWidgets.QLabel(), theme.label("", "numbers")
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        row.addStretch(1)
        row.addWidget(self.title)
        row.addWidget(self.which)
        row.addStretch(1)
        lay.addLayout(row)
        self.help = theme.label("", wrap=True)
        self.help.setAlignment(QtCore.Qt.AlignmentFlag.AlignTop | middle)
        self.help.ensurePolished()
        usual = QtWidgets.QWidget()
        below = QtWidgets.QVBoxLayout(usual)
        below.setContentsMargins(0, 0, 0, 0)
        below.setSpacing(SIZE["gap"])
        below.addWidget(self.help)
        self.tools = Tools()  # where it stands depends on the game (_suit)
        self.tools.setParent(w)  # without one it would be a window of its own for a moment
        self.tools.opened.connect(self._tools_opened)
        self.tools.draw_btn.clicked.connect(self._draw)
        self.tools.shrink_btn.clicked.connect(lambda: self._put_right(lambda play: play.resize(-1)))
        self.tools.enlarge_btn.clicked.connect(lambda: self._put_right(lambda play: play.resize(1)))
        self.tools.reset_btn.clicked.connect(lambda: self._put_right(p.Play.as_proposed))
        self.tools.remove_btn.clicked.connect(lambda: self._put_right(p.Play.remove))
        for b, do in ((self.tools.turn_left_btn, lambda at: template.turned(at, -TURN)), (self.tools.turn_right_btn, lambda at: template.turned(at, TURN)),
                      (self.tools.smaller_btn, lambda at: template.turned(at, 0, 1 / LARGER)), (self.tools.larger_btn, lambda at: template.turned(at, 0, LARGER)),
                      (self.tools.mirror_btn, template.mirrored)):
            b.clicked.connect(lambda _on=False, b=b, do=do: self._lay_by(do, "" if b is self.tools.mirror_btn else b.accessibleName()))
        self.tools.put_back_btn.clicked.connect(self._lay_back)
        self._below = below
        self.answers = ArrowKeys()
        self.answers.said.connect(self.say)
        below.addWidget(self.answers)
        below.addStretch(1)
        self.shapes = SpineShapes()
        self.shapes.said.connect(self.say)
        self.either = QtWidgets.QStackedWidget()  # as high as the higher one: the pictures above keep their size when the shape is asked for
        self.either.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Fixed)
        self.choices = Choices()
        self.choices.chosen.connect(self.pick)
        for part in (usual, self.shapes, self.choices):
            self.either.addWidget(part)
        lay.addWidget(self.either)
        lay.addSpacing(SIZE["gap"])
        self.back_btn = QtWidgets.QPushButton("Take back")
        self.back_btn.setToolTip("What you did last in this image (Backspace)")
        self.back_btn.clicked.connect(self.back)
        self.hide_btn = QtWidgets.QPushButton("Hide marks")
        self.hide_btn.setCheckable(True)
        self.hide_btn.setToolTip("The pictures without anything on them: T, or as long as T is held down")
        self.hide_btn.toggled.connect(self._hide_marks)
        self.skip_btn = QtWidgets.QPushButton("Skip image")
        self.skip_btn.setToolTip("Leaves this image without an answer (Space)")
        self.skip_btn.clicked.connect(self.skip)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(0)
        row.addStretch(1)
        self._last_row = row
        for b in (self.back_btn, self.hide_btn, self.skip_btn):
            set_kind(b, "quiet")
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addStretch(1)
        for b in w.findChildren(QtWidgets.QPushButton):
            b.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)  # Space and the arrow keys stay with the page
        return w

    def _build_trace(self):
        """Cells: brightness of the one that is asked about."""
        w = pg.PlotWidget(axisItems={"bottom": _Time("bottom")})
        w.setBackground(None)
        w.setMinimumHeight(64)
        w.setMouseEnabled(x=False, y=False)
        w.setMenuEnabled(False)
        w.hideButtons()
        w.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        w.getPlotItem().getAxis("left").setWidth(48)
        w.getPlotItem().layout.setContentsMargins(0, SIZE["gap"], 0, 0)  # room for the topmost number
        for name in ("left", "bottom"):
            w.getPlotItem().getAxis(name).enableAutoSIPrefix(False)
        return w

    def _build_note(self):
        """In the middle, while there is no image: the result of a round, or why there is none."""
        g = theme.Panel("Quests")
        g.detachable = False
        self.note_title = g.findChild(QtWidgets.QLabel)
        self.why = theme.Status()
        g.body.addWidget(self.why)
        self.result = theme.label("", "", wrap=True)
        g.body.addWidget(self.result)
        self.best = theme.label("", wrap=True)
        g.body.addWidget(self.best)
        self.again_btn = QtWidgets.QPushButton("Play another round")
        self.again_btn.setToolTip("The next images of the same quest. Key: Enter")
        self.again_btn.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.again_btn.clicked.connect(self.another_round)
        g.body.addWidget(self.again_btn)
        g.hide()
        return g

    def _keys(self) -> None:
        self.shortcuts = {}  # {key: ...}
        for keys, do in (((Key.Key_Return, Key.Key_Enter), lambda: self.another_round() if self.over else self._pressed(YES)),
                         ((Key.Key_Right,), lambda: self._pressed(YES)), ((Key.Key_Left,), lambda: self._pressed(NO)),
                         ((Key.Key_Down,), lambda: self._pressed(UNSURE)), ((Key.Key_Backspace,), self.back), ((Key.Key_Space, Key.Key_S), self.skip),
                         ((Key.Key_H,), self.hide_btn.toggle), ((Key.Key_N,), self.board.turn_view),
                         *(((Key[f"Key_{k}"],), lambda k=k: self._digit(k)) for k in range(1, own.MOST_CHOICES + 1)),
                         ((Key.Key_A,), lambda: files.like(self.game) in ("spines", "cells") and self.tools.open(not self.tools.is_open)),
                         *((keys, lambda some=some: [b.click() for b in some if b.isVisible()]) for keys, *some in (
                             ((Key.Key_C, Key.Key_Minus), self.tools.shrink_btn, self.tools.smaller_btn), ((Key.Key_V, Key.Key_Plus), self.tools.enlarge_btn, self.tools.larger_btn),
                             ((Key.Key_B,), self.tools.draw_btn), ((Key.Key_Z,), self.tools.reset_btn, self.tools.put_back_btn), ((Key.Key_X,), self.tools.remove_btn, self.tools.mirror_btn))),
                         ((Key.Key_D,), lambda: self._pressed(UNSURE)), ((Key.Key_F,), self._none), ((Key.Key_T,), self._hide_key),
                         *(((QtCore.Qt.Modifier.SHIFT | key,), lambda by=by: self._shift(*by))
                           for key, by in ((Key.Key_Up, (-1, 0)), (Key.Key_Down, (1, 0)), (Key.Key_Left, (0, -1)), (Key.Key_Right, (0, 1)))),
                         *(((Key[f"Key_{shape.key}"],), lambda k=k: self._letter(k)) for k, shape in enumerate(SPINE_SHAPES)),
                         ((Key.Key_Escape,), self._stop_drawing), ((Key.Key_PageUp,), lambda: self.board.turn_depth(-1)),
                         ((Key.Key_PageDown,), lambda: self.board.turn_depth(1))):
            for key in keys:
                shortcut = QtGui.QShortcut(QtGui.QKeySequence(key), self, lambda do=do: self.desk.rests() or do())
                shortcut.setAutoRepeat(key not in (Key.Key_T, Key.Key_Space))  # held down they do it once
                shortcut.setContext(QtCore.Qt.ShortcutContext.WidgetWithChildrenShortcut)
                self.shortcuts[key] = shortcut
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)

    # ------------------------------------------------------------------ places: as large as the window allows, in the middle
    def minimumSizeHint(self) -> QtCore.QSize:
        return QtCore.QSize(760, 520)

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        self._place()

    def _make_room(self, low: bool) -> None:
        """All of this keeps its room, whatever is asked: nothing moves with the words."""
        if low == self._low:
            return
        self._low = low
        self.board.apart = SIZE["padding"] * (1 if low else 2)
        self.shapes.set_low(low)
        self.shapes.show_sizes(self._guide_s > 0 and not low)
        self.help.setFixedHeight((2 if low else 3) * self.help.fontMetrics().lineSpacing())  # lines

    def _place(self) -> None:
        w, h = self.width(), self.height()
        self._make_room(h < LOW)
        head = self.header.sizeHint().height()
        top = head + self.bar.sizeHint().height() + self.board.apart
        free = h - top
        wide = min(w, max(self.board.width_for(self.board.room_for(w, free)), LEAST))
        x = max(0, (w - wide) // 2)
        self.header.setGeometry(x, 0, wide, head)
        self.bar.setGeometry(x, head, wide, 4)
        self.board.setGeometry(x, top, wide, free)
        note = QtCore.QSize(min(480, w), self.note.heightForWidth(min(480, w)) if self.note.hasHeightForWidth() else self.note.sizeHint().height())
        self.note.setGeometry(QtCore.QRect(QtCore.QPoint((w - note.width()) // 2, max(top, (h - note.height()) // 3)), note))
        panel, wide = self.vr.panel, min(480, w)
        high = max(panel.sizeHint().height(), panel.heightForWidth(wide))
        panel.setGeometry((w - wide) // 2, max(top, (h - high) // 3), wide, high)
        self.start.setGeometry(0, head, w, h - 2 * head)  # in the middle of the page
        self.confetti.setGeometry(self.rect())

    # ------------------------------------------------------------------ which game, whose images
    @property
    def quests(self) -> dict:
        """Those that the lab has described itself."""
        return self.desk.shelf.quests

    @property
    def one(self) -> str:
        """What is marked in this game."""
        return ONE.get(self.game) or ("point" if files.like(self.game) == "pose" else self.quests[self.game].object if self.game in self.quests else "object")

    def _new_quest(self) -> None:
        self._describe(None)

    def _change_quest(self) -> None:
        self.options.hide()
        if self.game in self.quests:
            self._describe(self.quests[self.game])

    def _describe(self, quest) -> None:
        from .own_dialog import OwnDialog
        box = OwnDialog(self, self.desk.shelf, quest)
        box.exec()
        saved = box.saved
        box.deleteLater()
        self._show_quests()
        if quest is not None and saved is not None:
            self._put_back()  # its question may be another one now
            self.choose(saved.game)

    def _show_quests(self) -> None:
        """At the start: as they were found the last time."""
        shelf, resting = self.desk.shelf, self.desk.rests()
        now = shelf.times, resting, shelf.busy and not shelf.times
        if now != self._shelved:
            self._shelved = now
            self.start.show_own({g: (q.title, q.about) for g, q in shelf.quests.items()}, shelf.wrong, "No folder for Quests is entered" if shelf.folder is None else RESTS if resting else "")
            self._place()

    def choose(self, game: str) -> None:
        if game not in GAMES and game in self.quests and not self.desk.rests():
            from .own_dialog import code_may_run
            code_may_run(self, self.quests[game])
        self.at_start = False
        if game != self.game or self.over:  # otherwise the round goes on, with the same image
            self._put_back()
            self.game = game
            self._new_round()
        if self._guided != game:
            self._begin_guide()
        self._use()
        self.setFocus()

    def _headset(self, on: bool) -> None:
        """Into the headset with the image that is shown, or back to the screen with what is left of it."""
        if on:
            self._stop_drawing()
            self.board.set_play(None)
            self.vr.begin()
        else:
            self.vr.end()
        self._use()
        if not on and self.play is not None:
            self.board.set_play(self.play, self._rois)
        self._show()

    def go_to_start(self) -> None:
        self.vr.leave()
        self.at_start = True
        self.confetti.stop()
        self.desk.pause()
        self.start.say_begun(self.game, f"Goes on with image {self.done + 1} of {ROUND}" if (self.done or self.play is not None) and not self.over else "")
        self._stop_drawing()
        self._focus_start()
        self.desk.shelf.look()

    def _focus_start(self) -> None:
        self.start.buttons.get(self.game, self.start.buttons["spines"]).setFocus()

    def _use(self) -> None:
        if self.at_start:
            self._show()
            return
        who = self.options.who.text()
        now = self.game, person_name(who), self.options.own_folder, self.vr.wants_long
        if self.isVisible():
            self.desk.use(self.game, name_in_vr(who) if self.vr.on else who, *now[2:])
            if self._used != now:
                self._used = now
                self._put_back()
            elif self.play is not None:
                self.desk.holds(self.play.q)
        self._show()

    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        self._use()
        self.timer.start()
        if self.at_start:
            self.desk.shelf.look()
            self._focus_start()
        else:
            self.setFocus()

    def hideEvent(self, ev) -> None:
        super().hideEvent(ev)
        if self.vr.on and ev.spontaneous():  # who wears a headset does not look at the window
            return
        self.vr.leave()
        self.timer.stop()
        self.confetti.stop()
        self.desk.pause()
        if not ev.spontaneous():  # another page was opened, and not only the window made small
            self.go_to_start()

    def end(self) -> None:
        """The program closes."""
        self.timer.stop()
        self.vr.stop()
        self.board.close_3d()
        self.desk.close()

    # ------------------------------------------------------------------ the game
    def _set_play(self, play: p.Play | None) -> None:
        self.play = play
        self._without = time.monotonic()
        self.board.set_play(None if self.vr.on else play, self._rois)

    @property
    def _rois(self) -> template.Template | None:
        """place: what is placed. None: this computer does not have it."""
        return self.quests[self.game].rois if self.game in self.quests else None

    def _first_place(self, q) -> tuple:
        """place: where the template lies at first: as on the image before this one of the same setup, which is mostly near."""
        size, placed = self._laid.get((q.game, q.setup), ((), ()))
        if size == q.image.shape[1:]:
            return placed
        return self._rois.start(*q.image.shape[1:], q.um[1]) if self._rois is not None else ()

    def _put_back(self) -> None:
        """The image that is shown was not finished."""
        self._before = None
        if self._then is not None:
            self.desk.leave(self._then)
            self._then = None
        if self.play is not None:
            self.desk.leave(self.play.q)
            self._set_play(None)

    def _new_round(self) -> None:
        self.done, self.counted, self.over = 0, dict.fromkeys(self.counted, 0), False

    def another_round(self) -> None:
        if self.over:
            self._new_round()
            self._tick()
            self._show()

    def _rest(self, on: bool) -> None:
        self.resting = on
        self._stop_drawing()

    def _tick(self) -> None:
        rests = self.desk.rests()
        if rests != self.resting:
            self._rest(rests)
        if self.vr.on:
            self.vr.follow()
        if self.at_start:
            self._show_quests()
        if rests or self.at_start:
            return
        self._guide()
        if self.play is None and not self.over:
            q, self._then = self._then or self.desk.next(), None
            if q is not None and q.game == self.game:
                self.hide_btn.setChecked(False)
                self._set_play(p.Play(q, self.desk.needless(q), ask_shape=True, first=self._first_place(q) if q.like == "place" else ()))
                self._show()
                return
        self._show_state()

    def say(self, answer: int, shape: int = UNSURE) -> None:
        if self.play is not None and not (self.play.place and answer == YES and self._rois is None):
            if self.play.stage == p.MISSING and shape != UNSURE:
                self.play.name_shape(shape)  # of the spine that was clicked last
            else:
                self.play.say(answer, shape)
            self._went_on()

    def pick(self, answer: str) -> None:
        """choice: one of the answers, or none ("")."""
        if self.play is not None and self.play.choice:
            self.play.choose(answer)
            self._went_on()

    def _answers(self) -> tuple:
        """choice: those of this image."""
        q = self.play.q
        return q.choices or (self.quests[q.game].choices if q.game in self.quests else ())

    @property
    def _proposed(self) -> str:
        """choice: what the network says, if it is still one of the answers."""
        return self.play.q.proposed if self.play.q.proposed in self._answers() else ""

    def _digit(self, k: int) -> None:
        if self.play is not None and self.play.choice:
            if k <= len(names := self._answers()):
                self.choices.press(names[k - 1])
                self.pick(names[k - 1])
        elif k == 3:
            self.board.turn_view()

    def _pressed(self, answer: int, shape: int = UNSURE) -> None:
        """On the keyboard: the key on the screen shows that it was taken."""
        if self.play is not None and self.play.choice:
            if answer == UNSURE or answer == YES and self._proposed:
                self.choices.press(self._proposed if answer == YES else "")
                self.pick(self._proposed if answer == YES else "")
            return
        if self.asks_shape:
            self.shapes.press(answer, shape)
        else:
            self.answers.press(answer)
        self.say(answer, shape)

    def _letter(self, shape: int) -> None:
        """Q, W, E, R: the shape of a spine. Q is a yes in the other quests, too, and in place of the others a template is turned."""
        if self.asks_shape:
            if self.play.stage == p.MARK or self.play.corrected >= 0:
                self._pressed(YES, shape)
        elif shape >= 2 and self.play is not None and self.play.place:  # E, R
            (self.tools.turn_left_btn, self.tools.turn_right_btn)[shape - 2].click()
        elif shape == 1 and self.play is not None and self.play.place:  # W
            self.board.vessels.toggle()
        elif shape == 0 and self.play is not None and self.play.stage != p.MISSING:
            self._pressed(YES)

    @property
    def asks_shape(self) -> bool:
        return self.play is not None and self.play.q.game == "spines"

    def _none(self) -> None:
        """F: this is none, or none is missing."""
        self._pressed(YES if self.play is not None and self.play.stage == p.MISSING else NO)

    def _hide_key(self) -> None:
        """T: a short press hides or shows the marks; held down, it does so until it is let go."""
        self._hidden_since = time.monotonic()
        self.hide_btn.toggle()

    def keyReleaseEvent(self, ev) -> None:
        if ev.key() == Key.Key_T and not ev.isAutoRepeat() and self._hidden_since is not None:
            held, self._hidden_since = time.monotonic() - self._hidden_since > HELD_S, None
            if held:
                self.hide_btn.toggle()
            return
        super().keyReleaseEvent(ev)

    def back(self) -> None:
        if self.play is not None and self.play.back():
            self._went_on()
        elif self._goes_back:  # one answer ends an image, so there is no other way to put it right
            self._then, before, self._before = self.play.q, self._before, None
            answer = before.answer("")
            for k in self.counted:
                self.counted[k] -= int((answer.said == k).sum())
            self.done -= 1
            before.back()
            self._set_play(before)
            self._show()

    @property
    def _goes_back(self) -> bool:
        return self.play is not None and self.play.one and self._before is not None and self.done > 0

    def skip(self) -> None:
        """It may come again, but not at once."""
        if self.play is not None:
            self._set_play(None)
            self._tick()
            self._show()

    def _clicked(self, picture: int, y: float, x: float) -> None:
        if self.tools.is_open:
            self._put_right(lambda play: play.put(picture, y, x))
        elif self.play is not None and (self.play.pose or self.play.stage != p.MARK):  # while it is asked whether a mark is one, a click means nothing
            self.play.click(picture, y, x)
            self._went_on()

    def _hide_marks(self, on: bool) -> None:
        self.hide_btn.setText("Show marks" if on else "Hide marks")
        self.board.hide_marks(on)
        if self.play is not None:
            self._name_keys()

    # what each key does, and the sizes of the shapes: at first for somebody new to a quest, later only if they are asked for
    def _begin_guide(self) -> None:
        self._guided = self.game
        new = self.game not in users.last(users.LOCAL)["quests"].get(self.user, [])
        self._guide_s = NEW_S if new else 0.0
        self.shapes.show_sizes(new and not self._low)  # in a low window the pictures need the room
        self.board.show_keyboard(new)

    def _guide(self) -> None:
        """The time runs while an image is seen, and it does not end below the mouse: nothing moves away from a click."""
        now, before = time.monotonic(), self._seen_at
        self._seen_at = now
        if self._guide_s <= 0 or not self.board.isVisible():
            return
        self._guide_s = max(self._guide_s - min(now - before, 1.0), 0.0 if not (self.shapes.underMouse() or self.board.keyboard.underMouse()) else 0.1)
        if self._guide_s <= 0:
            self.shapes.show_sizes(False)
            self.board.show_keyboard(False)
            self._place()
            data = users.last(users.LOCAL)
            data["quests"][self.user] = sorted({*data["quests"].get(self.user, []), self.game})
            users.remember(users.LOCAL, data)

    def _key_clicked(self, key: str) -> None:
        """In the picture of the keyboard: the same as on the keyboard."""
        if self.desk.rests():
            return
        if key == "T":
            self.hide_btn.toggle()  # nobody lets go of it
        else:
            self.shortcuts[{BACK: Key.Key_Backspace, SPACE: Key.Key_Space}.get(key) or Key[f"Key_{key}"]].activated.emit()

    def _open_options(self) -> None:
        self.options.change_btn.setVisible(self.game in self.quests and not self.desk.rests())
        self.options.of_all.setText("As the quest says" if self.game in self.quests else "All setups of the lab, in turn")
        self.options.shares.setVisible(bool(self.desk.shares()))
        self.options.open_below(self.options_btn)

    def _name_keys(self) -> None:
        """What the keys do now, for the picture of the keyboard. The same keys do the same in each quest."""
        play, tools = self.play, self.tools.is_open
        if play.choice:
            proposed = self._proposed
            names = {BACK: "Take back" if self._goes_back else "", SPACE: "skip image", "D": "Can't tell", "Q": proposed, **{str(k): name for k, name in enumerate(self._answers()[:5], 1)}}
            self.board.keyboard.set_names({key: name for key, name in names.items() if name})
            return
        if play.place:
            names = {BACK: "Take back" if play.can_go_back or self._goes_back else "", SPACE: "skip image", "T": "Show it" if self.hide_btn.isChecked() else "Hide it", "D": "Can't tell", "W": "Vessels"}
            if self._rois is not None:
                names.update(Q="Fits", E="Turn left", R="Turn right", Z="Reset", X="Mirror", C="Smaller", V="Larger")
            self.board.keyboard.set_names({key: name for key, name in names.items() if name})
            return
        spines, missing = play.q.game == "spines", play.stage == p.MISSING
        *_words, no, unsure, yes = self._question()
        names = {BACK: "Take back" if play.can_go_back else "", SPACE: "skip image", "T": "Show marks" if self.hide_btn.isChecked() else "Hide marks",
                 "D": "Not sure" if missing else "Can't tell" if not play.pose else "Can't be seen", "F": "None missing" if missing else "None" if spines else "No" if no else "",
                 "Q": "Yes" if yes and not missing and (play.stage != p.CLICK or play.ellipse() is not None) else ""}
        if spines and (not missing or play.corrected >= 0):
            names.update((shape.key, shape.name) for shape in SPINE_SHAPES)
        if not play.pose:
            names["A"] = "Close" if tools else "Adjust"
        if tools:
            names.update(Z="Reset", X="Remove", C="Shrink", V="Enlarge", B="Draw")
        if self.board.switches.isVisibleTo(self.board):
            names["3"] = "Views" if self.board.in_3d else "3D"
        elif self.board.which.isVisibleTo(self.board.middle):
            names["3"] = "Only max." if self.board.which.kind == "sum" else "Together"
        self.board.keyboard.set_names({key: name for key, name in names.items() if name})

    # ------------------------------------------------------------------ the tools: they change a mark, and answer nothing
    def _put_right(self, do) -> None:
        if self.play is not None and self.tools.is_open and not self.resting:
            do(self.play)
            self._went_on()

    def _shift(self, lines: int, pixels: int) -> None:
        if self.play is not None and self.play.place:
            step = MOVE * self.play.q.image.shape[2]
            self._lay_by(lambda at: template.moved(at, pixels * step, lines * step), "move")
        else:
            self._put_right(lambda play: play.shift(lines, pixels, go_on=True))

    def _lay_by(self, do, again: str) -> None:
        """do: gives the new place of the template from the one it has."""
        if self.play is not None and self.play.placed:
            self._lay(do(self.play.placed), again)

    def _lay(self, placed, again: str = "") -> None:
        if self.play is not None and self.play.place and self._rois is not None and not self.resting:
            self.play.lay(placed, again)
            self._went_on()

    def _lay_back(self) -> None:
        if self.play is not None and self.play.place and not self.resting:
            self.play.as_proposed()
            self._went_on()

    def _tools_opened(self, on: bool) -> None:
        self.board.set_tools(on)
        self._stop_drawing()

    def _draw(self, on: bool) -> None:
        if on and self.play is not None:
            self.board.start_drawing()
            self._show()
        else:
            self._stop_drawing()

    def _stop_drawing(self) -> None:
        self.board.stop_drawing()
        self.tools.draw_btn.setChecked(False)
        self._show()

    def _drawn(self, mask, picture: int) -> None:
        self._stop_drawing()
        self._put_right(lambda play: play.draw(mask, picture))

    def _went_on(self) -> None:
        if self.play.stage == p.DONE:
            who = self.options.who.text()
            answer = self.play.answer(name_in_vr(who) if self.play.in_vr else self.desk.me)
            self.desk.give(self.play.q, answer)
            for k in self.counted:
                self.counted[k] += int((answer.said == k).sum())
            self.counted[YES] += len(answer.added)
            if len(answer.placed):
                self._laid[self.play.q.game, self.play.q.setup] = self.play.q.image.shape[1:], tuple(answer.placed.tolist())
            self.done += 1
            self.over = self.done >= ROUND
            self._before = self.play if self.play.one and not self.over else None
            if self.over and self.vr.on:  # nobody is at the screen to begin another one
                self._new_round()
            self._set_play(None)
            self._tick()  # the next one is mostly there already
        elif not self.vr.on:
            self.board.show_marks()
        self._show()
        if self.over and not self.resting:
            self.confetti.start(QtCore.QPoint(self.width() // 2, self.note.y()))

    # ------------------------------------------------------------------ words
    def _question(self) -> tuple[str, str, str, str, str]:
        """(question, what helps to answer it, and what the three arrow keys say: left, down, right)"""
        play, q = self.play, self.play.q
        title, *more = self._said_by_the_lab()
        if play.choice:
            helps = f"The network proposes: {self._proposed}." if self._proposed else ""
            return title or "What is it?", " ".join(filter(None, (*more, helps))), "", "Cannot tell", ""
        if play.place:
            if self._rois is None:
                return title or "Where does the template lie?", "This computer does not have the template of the quest: its answers were given elsewhere.", "", "Cannot tell", ""
            helps = "Drag it to its place. A drag at a corner turns it and changes its size. So does the wheel, with and without Shift."
            return title or "Does the template lie right?", " ".join(filter(None, (*more, "The network has placed it." if len(q.placed) else "", helps))), "", "Cannot tell", "It fits"
        if not play.pose:
            one, cells, tools = self.one, q.like == "cells", self.tools.is_open
            many = f"{'an' if one[:1].lower() in tuple('aeiou') else 'a'} {one}"
            if play.stage == p.MARK:
                sides = self.board.turn is not None
                on_it = q.game == "spines" and q.upright[list(play.asked)].any()  # no network has found it
                helps = ("Click: draws the outline from there. Drag: moves it. Wheel: shrinks and enlarges it. Then answer as always." if cells and tools else
                         "Its outline is drawn." if cells else
                         "Click it in the picture of one depth: the outline spreads from there. Drag: moves it." if tools and self.board.in_3d else
                         "Click it: the outline spreads from there. Drag: moves it." if tools and sides else
                         "Click it, in any of the depths: the outline spreads from there. Drag: moves it." if tools else
                         "A spine straight up or down, or only a bright swelling of the dendrite? Turn it to see." if on_it and self.board.in_3d else
                         "A spine straight up or down, or only a bright swelling of the dendrite? Look from the side, or press 3." if on_it and sides else
                         "It is between the four lines. Turn it to see whether it stands out. A swelling without a dendrite is not a spine." if self.board.in_3d else
                         "It is between the four lines. One that points straight up stands out from the side. A swelling without a dendrite is not a spine." if sides else
                         "It is between the four lines. A swelling of a thin process without a dendrite is not a spine.")
                title = "Is this a spine that points straight up or down?" if on_it else title or f"Is this {many}?"
                if any(more) and not tools:
                    helps = more[0]
                return title, (DRAWING if one == "cell" else DRAWING.replace("the cell", "it")) if self.board.drawing else helps, f"Not {many}", "Cannot tell", one.capitalize()
            more = " or only a dashed one" if (q.marks > len(q.places)).any() else ""  # those were not asked about
            helps = (f"Click each {one} that has no outline{more}." if cells else
                     "Click a spine without a mark, then choose its shape. Wheel: other depths.")
            if tools:
                helps += " One that has an outline can be put right or removed after a click on it."
            return f"Is {many} missing?", DRAWING if self.board.drawing else helps, "", "Not sure", "No"
        if play.pupil:
            more = max(0, p.EDGE - len(play.edge))
            if play.stage == p.MARK:
                return "Is this the edge of the pupil?", "If it is somewhere else, click the edge all around.", "No", "Cannot be seen", "Yes"
            return "Where is the edge of the pupil?", f"Click it all around, at least {more} more times." if more else "Say yes when the line lies on the edge, or click more.", \
                "", "Cannot be seen", "Yes, here"
        part = q.parts[play.at]
        name, at = f"the {words_of(part)}", WHERE.get(part, "its middle")
        if q.own:
            at = "it"
        side = f" {more[0]}" if any(more) else "" if q.own else " Left and right are those of the mouse." if part.startswith(("left_", "right_")) else ""
        many = part.endswith("s")  # whiskers
        if play.stage == p.MARK:
            return f"{'Are these' if many else 'Is this'} {name}?", f"If not, click {at}.{side}", "No", "Cannot be seen", "Yes"
        return f"Where {'are' if many else 'is'} {name}?", f"Click {at}, in one of the pictures.{side}", "", "Cannot be seen", ""

    def _said_by_the_lab(self) -> tuple[str, str]:
        """(question, what helps), if the lab has worded them. That of an image itself comes first."""
        quest = self.quests.get(self.play.q.game)
        return self.play.q.title or (quest.question if quest else ""), quest.help if quest else ""

    def _show(self) -> None:
        play = self.play
        self.start.setVisible(self.at_start)
        for w in (self.start_btn, self.name, self.count, self.bar):
            w.setVisible(not self.at_start)
        for shortcut in self.shortcuts.values():
            shortcut.setEnabled(not self.at_start and not self.vr.on)  # at the start the keys choose a button
        self.name.setText(f"<b>{html.escape(title_of(self.game, self.quests))}</b>")
        self.name.setToolTip(about_of(self.game, self.quests))
        self.board.setVisible(play is not None and not self.resting and not self.at_start and not self.vr.on)
        self.vr.panel.setVisible(self.vr.on and not self.at_start)
        if not self.over or self.resting:
            self.confetti.stop()
        if play is not None:
            title, helps, *answers = self._question()
            self.title.setText(f"<b>{html.escape(title)}</b>")
            asked = play.stage == p.MARK and not play.pose and not play.one and len(play.asks) > 1
            at_end = play.stage == p.MISSING and self.asks_shape
            new = play.corrected if at_end else -1
            shape = play.shape_of(new)
            self.shapes.ask(at_end, new >= 0, shape)
            self.which.setText(f"{play.at + 1} of {len(play.asks)}" if asked else f"The one you clicked: {SPINE_SHAPES[shape].name.lower() if shape >= 0 else 'which shape?'}" if new >= 0 else "")
            self.which.setVisible(asked or new >= 0)
            self.help.setText(helps)
            self.shapes.hint.setText(helps if self.tools.is_open or at_end else "")  # else how to answer is on the buttons
            self.title.setToolTip(helps)  # in a low window there is no room for it
            self._suit(play.q.game)
            self._name_keys()
            if play.choice:
                self.choices.ask(self._answers(), self._proposed)
                self.choices.help.setText(helps)
            self.either.setCurrentIndex(2 if play.choice else int(self.asks_shape))
            self.back_btn.setToolTip(TAKE_BACK if play.one and not play.can_go_back else "What you did last in this image (Backspace)")
            self.hide_btn.setVisible(not play.choice)
            self.tools.allow(play.corrected >= 0, 0 <= play.corrected < len(play.said) and play.is_changed(play.corrected))
            self.back_btn.setEnabled(play.can_go_back or self._goes_back)
            self.answers.set_answers(*answers)
            self.tools.put_back_btn.setEnabled(play.place and play.placed != play.first)
            self.answers.allow(YES, play.stage != p.CLICK or play.ellipse() is not None)
            self._show_trace()
        done, of = play.progress() if play is not None else (0, 1)
        self.bar.setValue(round(100 * (self.done + done / max(1, of))))
        self.count.setText(f"Image {min(self.done + 1, ROUND)} of {ROUND}")
        self._show_state()
        self._place()

    def _suit(self, game: str) -> None:
        """Spines have the drawings of the shapes, in place of the arrow keys, and the tools in the last row: there is no room above it."""
        spines, choice, policy = game == "spines", files.like(game) == "choice", QtWidgets.QSizePolicy.Policy
        self.tools.suit(game)
        if game == self._suits:
            return
        self._suits = game
        self._below.removeWidget(self.tools), self._last_row.removeWidget(self.tools)
        if spines:
            self._last_row.insertWidget(1, self.tools)
        else:
            self._below.insertWidget(1, self.tools)
        self.tools.setVisible(files.like(game) in ("spines", "cells", "place"))
        self.choices.setSizePolicy(policy.Preferred, policy.Preferred if choice else policy.Ignored)
        self.shapes.setSizePolicy(policy.Preferred, policy.Preferred if spines else policy.Ignored)  # as high as this one in the game of the spines only
        self.board.ask_width = WIDE if spines else ASK
        self.board.lay_out()

    def _show_trace(self) -> None:
        q, k = self.play.q, self.play.at
        on = self.play.stage == p.MARK and 0 <= k < len(q.traces)
        self.board.show_trace()
        if on:
            y = q.traces[k]
            x = [n / q.trace_hz for n in range(len(y))] if q.trace_hz > 0 else list(range(len(y)))
            self.trace.clear()
            self.trace.getPlotItem().getAxis("bottom").unit = " s" if q.trace_hz > 0 else ""
            self.trace.plot(x, y, pen=pg.mkPen(theme.current().accent, width=1))
            self.trace.setLabel("left", "ΔF/F")

    def _show_state(self) -> None:
        kind, words = ("idle", RESTS) if self.resting else self.desk.state()
        self.state.set(kind, words)
        self.state.setVisible(kind == "error" and self.play is not None and not self.resting and not self.at_start)
        self._show_note(kind, words)
        if not self.options.isVisible():
            return
        self.options.shares.set_shares(self.desk.shares())
        self.options.network.setText("\n".join(filter(None, () if self.at_start else (words, self.desk.proposed_by(), self._how_far()))))

    def _how_far(self) -> str:
        """Who has answered most, and when the next network comes."""
        people = self.desk.people()
        best = "Images answered: " + ", ".join(f"{who} {n}" for who, n in people.most_common(3)) if people else ""
        return "\n".join(filter(None, (best, self.desk.training)))

    def _show_note(self, kind: str, words: str) -> None:
        before = self.why.text(), self.note_title.text()
        on = not self.at_start and not self.vr.on and (self.resting or self.play is None and (self.over or time.monotonic() - self._without > NOTE_S))
        if on:
            over = self.over and not self.resting
            self.note_title.setText("Round finished" if over else title_of(self.game, self.quests))
            self.why.setVisible(not over)
            self.why.set(kind if kind != "ok" else "idle", words if kind != "ok" or self.desk.open_for_me() else
                         "You have answered all images. New ones come with the next recordings, or choose a folder of your own.")
            for w in (self.result, self.best, self.again_btn):
                w.setVisible(over)
            one, kind = self.one, files.like(self.game)
            yes, no, unsure = self.counted.values()
            self.result.setText(f"You answered {self.done} images, {unsure} of them with Cannot tell." if kind in ("choice", "place") else
                                f"You found {yes} {one}{'s' * (yes != 1)} in {self.done} images. "
                                + (f"{unsure} could not be seen." if kind == "pose" else f"{no} mark{'s were' if no != 1 else ' was'} wrong, {unsure} not clear."))
            self.best.setText(self._how_far())
        if on != self.note.isVisibleTo(self) or on and before != (self.why.text(), self.note_title.text()):
            self.note.setVisible(on)
            self._place()
