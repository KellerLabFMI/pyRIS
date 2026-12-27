"""Which program is the main one, the imaging or the electrophysiology, and what the Record button of an imaging program does then.

Main and listener are the words in all windows: the main one starts every recording, takes the stack ID and gives the start trigger; a listener waits
for it and records along. The choice stands beside Record, so it is seen on every page, and on the page ephys. It is cfg["started_by"]: empty for the
imaging, or the name of the ephys setup.

  - The imaging is main: the boards of the page ephys wait for its start trigger, as the auxiliary recorder does.
  - A board on this computer is main: its recording begins, then that of the imaging, whose start trigger takes over (EphysEngine.start_first).
    With no channel ticked and no stimulation of the imaging program there is nothing else to run: only the board records, and Live can go on.
  - A board on the other computer is main: Record becomes Listen, and every recording that is started there starts the imaging (waiting.py).

Record waits for the boards of this program that are still connecting, or a recording would begin without them.
"""

from __future__ import annotations

import time

from PySide6 import QtWidgets

from labstyle import set_kind

from ...engine.ephys.host import called
from ...engine.ephys.waiting import Waiting
from ...engine.renamed import new_name
from .. import theme


MAIN = ("Main starts every recording: it takes the stack ID and gives the start trigger.\n"
        "A listener waits for it and records along, with the same stack ID.")


def roles(main: str, listeners) -> str:
    """The words of one choice."""
    *some, last = listeners
    return f"Main: {main}, listener{'s' * bool(some)}: {f'{', '.join(some)} and ' if some else ''}{last}"


def ask_to_end(parent, what: str, consequence: str = "") -> bool:
    box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Question, "Stop", f"{what} End it now?", parent=parent)
    box.setInformativeText(f"What was recorded so far is kept. {consequence}".strip())
    end = box.addButton("End recording", QtWidgets.QMessageBox.ButtonRole.DestructiveRole)
    set_kind(end, "danger")
    go_on = box.addButton("Go on recording", QtWidgets.QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(go_on)
    box.setEscapeButton(go_on)
    box.exec()
    return box.clickedButton() is end


class Starter(theme.ShortCombo):
    PATIENCE_S = 20.0  # longer Record does not wait for a board that is connecting: without it there are at least the images
    LETTERS = 32  # beside Record. The names of many boards end in an ellipsis; the list and the tooltip have them all

    def __init__(self, page):
        """page: the page ephys of an imaging program."""
        super().__init__(self.LETTERS)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Fixed)
        self._late = {}  # window of a board that is still connecting -> since when
        self.page, self.win, self.cfg, self.engine = page, page.win, page.win.cfg, page.win.engine
        self.waiting: Waiting | None = None
        self._second = []  # the same choice on the page ephys
        self.places = page.places
        self.cfg["started_by"] = new_name(self.cfg.get("started_by", ""))  # chosen when the ephys setup had another name
        self._as_choice(self)
        self.setVisible(bool(self.places))
        for g in self.page.guests:
            g.show_starter(self.another())
        self.engine.before_start = self._before_start

    @property
    def called(self) -> dict:
        return self.page.called

    def _names(self) -> list[tuple]:
        """(words, name of the ephys setup) of each choice."""
        out = [(roles("Imaging", self.called.values()), "")] if self.places else []
        for name, place in self.places.items():
            where = "" if place == self.win.HERE else " on the auxiliary computer"
            out.append((roles(self.called[name] + where, ["Imaging", *(words for other, words in self.called.items() if other != name)]), name))
        return out

    def show_names(self) -> None:
        """A board records something else."""
        for i, (words, _) in enumerate(self._names()):
            for box in (self, *self._second):
                box.setItemText(i, words)

    def _as_choice(self, box) -> None:
        box.setAccessibleName("Main and listener")
        box.help = (f"{MAIN}\nRecord starts them all, whichever is main. If it is on the auxiliary computer, press Record there and Listen here, and set "
                    "the same there.")
        for words, name in self._names():
            box.addItem(words, name)
        box.setCurrentIndex(max(0, box.findData(self.cfg.get("started_by", ""))))
        box.activated.connect(lambda i: self._chosen(i))

    def another(self) -> theme.ShortCombo:
        """The same choice in another place."""
        box = theme.ShortCombo(12)
        self._as_choice(box)
        self._second.append(box)
        return box

    def _chosen(self, i: int) -> None:
        for box in (self, *self._second):
            box.setCurrentIndex(i)
        self.cfg["started_by"] = self.itemData(i)
        self.end_waiting()
        self.win.starter_changed()

    # ------------------------------------------------------------------ who it is
    def _window(self, name: str):
        """Of this ephys setup, None if it is not open on this computer."""
        return dict(zip(self.page.names, self.page.guests)).get(name)

    @property
    def name(self) -> str:
        """The main setup, empty: the imaging."""
        name = self.cfg.get("started_by", "")
        return name if name in self.places else ""

    @property
    def elsewhere(self) -> bool:
        return bool(self.name) and self.places[self.name] != self.win.HERE

    def _before_start(self) -> None:
        """Called by the engine of the imaging, when nothing is left that it could refuse."""
        self.start_board(self.engine)

    def start_board(self, engine) -> None:
        """engine: of the imaging that is about to record, this one or another one of the setup (mixed_window.py)."""
        if self.name and not self.elsewhere:
            if (g := self._window(self.name)) is None:
                raise RuntimeError(f"{self.called[self.name]} is set as main, but {self.name} is not open on this computer. "
                                   "Choose Imaging as main beside Record, or open it.")
            if g.engine.host.begins(engine):
                g.engine.start_first()

    # ------------------------------------------------------------------ the buttons of the window
    def _only(self, images: bool) -> bool:
        """Nothing of the imaging program is wanted."""
        stim = self.engine.stim
        plays = any(self.engine.opto_plan.events if stim.own_page(k) else True for k in stim.chosen())  # opto is always chosen: does it have pulses?
        return not images and not plays and self._window(self.name) is not None

    @property
    def recording(self):
        """The window of a board that records alone."""
        return next((g for g in self.page.guests if g.engine.alone), None)

    def _connecting(self):
        """The window of a board of this program that will listen in a moment, or None."""
        now = time.monotonic()
        self._late = {g: self._late.get(g, now) for g in self.win.guests if getattr(g, "connecting", False)}
        return next((g for g, since in self._late.items() if now - since < self.PATIENCE_S), None)

    def show_record(self, words: str, images: bool, ready: bool) -> None:
        """On the Record button. words: if the imaging is main, images: a channel is ticked, ready: the imaging could start now."""
        late, tip = self._connecting(), ""
        if g := self.recording:
            words, ready = f"End {called(g.cfg)} recording", self.engine.state != "recording"
        elif self.elsewhere:
            words, ready = "Listen", ready and self.waiting is None
        elif self._only(images):
            words, ready = f"Record {self.called[self.name]} only", self._window(self.name).engine.state == "live"
        elif late is not None:
            ready, tip = False, f"{called(late.cfg)} is connecting. Record waits for it, so that no recording begins without it"
        self.win.rec_btn.setText(words)
        self.win.rec_btn.setEnabled(ready)
        if self.win.rec_btn.toolTip() != tip:
            self.win.rec_btn.setToolTip(tip)

    def record(self, images: bool) -> bool:
        """Record was pressed. False: the imaging is to start as usual."""
        if g := self.recording:
            g.engine.end_recording()
        elif self.elsewhere:
            self.waiting = self.waiting or Waiting(self.engine.read_leader)
        elif self._only(images):
            self._window(self.name).engine.record()
        else:
            return False
        return True

    def stop(self) -> bool:
        """Stop was pressed. True: it was for a board that records alone. While Live runs too, Stop ends only Live."""
        self.end_waiting()
        g = self.recording
        if g is None or self.engine.state != "idle":
            return False
        if ask_to_end(self.win, f"{called(g.cfg)} is recording."):
            g.engine.end_recording()
        return True

    @property
    def busy(self) -> bool:
        """There is something for Stop."""
        return self.waiting is not None or self.recording is not None

    # ------------------------------------------------------------------ while the imaging listens
    def end_waiting(self) -> None:
        if self.waiting is not None:
            self.waiting.end()
            self.waiting = None

    def state(self) -> tuple[str, str] | None:
        """For the top bar."""
        if self.waiting is None or self.engine.state == "recording":
            return None
        if self.waiting.error:
            return "error", f"The stack ID of {self.called[self.name]} cannot be read"
        if not self.waiting.ready:
            return "active", f"Listener: looks for the last stack ID of {self.called[self.name]}"
        return "active", f"Listener: waits until {self.called[self.name]} starts"

    def started(self) -> int | None:
        """The stack ID of a recording that the other computer has started just now."""
        stack = self.waiting.take() if self.waiting is not None else None
        if stack is not None and self.engine.state not in ("idle", "live"):
            self.win._problem(f"{self.called[self.name]} has started {self.cfg['file_prefix']}{stack}, but the imaging was busy "
                              f"({self.engine.state}): there are no images of it.")
            return None
        return stack

    def update_state(self) -> None:
        free = self.engine.state in ("idle", "live", "starting") and not self.busy
        for box in (self, *self._second):
            box.setEnabled(free)
