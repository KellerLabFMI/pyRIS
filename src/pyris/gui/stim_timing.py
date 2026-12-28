"""How exactly the shown module of the Stim page is timed: the step of its pulses, their delay, and what that needs (engine/stim/precision.py)."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, set_kind

from ..engine.stim.precision import in_words
from . import theme
from .limit_tip import LimitTip

KINDS = {True: "ok", False: "error", None: "idle"}


class Needs(QtWidgets.QDialog):
    """What something needs: each with a dot, and with what was found. use: words of the button, if it is asked before something is changed."""

    WIDTH = 640

    def __init__(self, title: str, words: str, use: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(self.WIDTH)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setSpacing(SIZE["gap"])
        lay.addWidget(theme.label(words, "", wrap=True))
        self.rows = theme.StatusList()
        lay.addWidget(self.rows)
        self.note = theme.label("Green: met. Red: not met, so pyRIS refuses it. Grey: for you to check.", wrap=True)
        lay.addWidget(self.note)
        self.tip = LimitTip("What to know at the limit, if the recording is to show each step")
        lay.addWidget(self.tip)
        self.failed = theme.Status()
        lay.addWidget(self.failed)
        self.use_btn, self.close_btn = QtWidgets.QPushButton(use), QtWidgets.QPushButton("Cancel" if use else "Close")
        self.use_btn.setToolTip("Works with this step from now on, although some points are not met or not checked")
        self.close_btn.setToolTip("Leaves the step as it was" if use else theme.CLOSE)
        set_kind(self.use_btn, "primary")
        self.use_btn.setVisible(bool(use))
        self.use_btn.clicked.connect(self.accept)
        self.close_btn.clicked.connect(self.reject)
        lay.addLayout(theme.side_by_side((QtWidgets.QWidget(), 1), (self.close_btn, 0), (self.use_btn, 0)))

    def show_needs(self, needs, tip=(), failed: str = "") -> None:
        self.failed.set("warning", failed)
        self.failed.setVisible(bool(failed))
        self.rows.set_rows([(KINDS[n.met], str(n)) for n in needs])
        self.tip.set(tip)
        self.resize(self.WIDTH, self.layout().heightForWidth(self.WIDTH))

    def agreed(self) -> bool:
        """Ask, and wait for the answer."""
        yes = self.exec() == QtWidgets.QDialog.DialogCode.Accepted
        self.deleteLater()
        return yes


class Requirements(Needs):
    """Of steps of this length. chosen: it is asked before the step is changed."""

    def __init__(self, stim, key: str, us: float, chosen: bool, parent=None):
        name, step = stim.modules[key].name, in_words(us)
        super().__init__(f"{name}: steps of {step}", f"Each pulse of {name} begins and ends on a step of {step}. This needs:", f"Use steps of {step}" if chosen else "", parent)
        self.stim, self.key, self.us = stim, key, us
        self.look()

    def look(self) -> None:
        """Ask the board, and show what is met."""
        try:
            self.stim.ask_board(self.key)
            failed = ""
        except Exception as error:
            failed = f"The board could not be asked: {error}"
        p = self.stim.precision(self.key, self.us)
        self.show_needs(p.needs, p.tip, failed)


class TimingBar(theme.Panel):
    """Below the module that is shown, whatever view it has."""
    changed = QtCore.Signal()

    def __init__(self, stim):
        super().__init__("Timing")
        self.stim, self.key, self._refused, self._shown = stim, "", "", None
        self.step = QtWidgets.QComboBox()
        self.step.setToolTip("How exactly pulses are timed. Smaller steps need a board that is fast enough")
        self.step.activated.connect(lambda _: self._chosen(self.step.currentData()))
        self.only = theme.label("", "")  # in its place where there is no choice
        self.delay = theme.label("", wrap=True)
        self.status = theme.Status()
        self.needs_btn = QtWidgets.QPushButton("Requirements and limits…")
        self.needs_btn.setToolTip("What steps of this length need, checked with the board, and what to know about recording them")
        self.needs_btn.clicked.connect(lambda: self.ask(self.stim.precision(self.key).step_us, chosen=False))
        self.words = theme.label("Steps of the pulses", "")
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(2 * SIZE["gap"])
        for w, stretch in ((self.words, 0), (self.step, 0), (self.only, 0), (self.delay, 3), (self.status, 2), (self.needs_btn, 0)):
            row.addWidget(w, stretch, QtCore.Qt.AlignmentFlag.AlignVCenter)
        self.body.addLayout(row)

    def _chosen(self, us: float) -> None:
        """A shorter step is asked about first, with all that it needs."""
        now = self.stim.precision(self.key).step_us
        if us == now or us < now and not self.ask(us, chosen=True):
            self.refresh(self.key)
            return
        try:
            self.stim.set_step(self.key, us)
            self._refused = ""
        except Exception as error:
            self._refused = str(error)
        self.changed.emit()

    def ask(self, us: float, chosen: bool) -> bool:
        yes = Requirements(self.stim, self.key, us, chosen, self).agreed()
        self.changed.emit()  # the board was asked
        return yes

    def look(self) -> None:
        """Called again and again: delays that are measured change by themselves, and what is met may change on another page."""
        if self.stim.is_here(self.key) and not self.step.view().isVisible() and self.stim.precision(self.key) != self._shown:
            self.refresh(self.key)

    def refresh(self, key: str) -> None:
        if key != self.key:
            self.key, self._refused = key, ""
        s = self.stim
        self.setVisible(s.is_here(key))
        if not s.is_here(key):
            return
        p, busy = s.precision(key), s.busy()
        self._shown = p
        self.step.clear()
        for us in p.choices:
            self.step.addItem(in_words(us), us)
        self.step.setCurrentIndex(self.step.findData(p.step_us))
        self.step.setVisible(bool(p.choices))
        self.step.setEnabled(not busy)
        self.step.setToolTip("Of the command. The pulses of the closed loop have finer steps anyway" if s.own_page(key) else
                             "Of all modules of this board. A new step disarms them")
        self.only.setText(in_words(p.step_us))
        self.only.setToolTip(p.limit)
        self.only.setVisible(not p.choices)
        event = "" if p.after_event == "" else f"Delay after an event: {p.after_event or 'not measured yet'}."
        self.delay.setText("\n".join(words for words in (f"Delay after the start trigger: {p.after_start}." if p.after_start else "", event, p.limit) if words))
        self.needs_btn.setVisible(bool(p.needs))
        self.needs_btn.setEnabled(not busy)
        unmet, unknown = p.refused(), sum(n.met is None for n in p.needs)
        if self._refused:
            self.status.set("error", self._refused)
        elif unmet:
            self.status.set("warning", f"{len(unmet)} requirement{'s are' if len(unmet) > 1 else ' is'} not met")
        elif p.needs:
            self.status.set("idle" if unknown else "ok", f"{unknown} of {len(p.needs)} requirements to be checked" if unknown else "All requirements are met")
        else:
            self.status.clear()
