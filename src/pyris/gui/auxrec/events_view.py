"""The view Behaviour events of the page Training: an air puff, water or an event of the user, each given when its trigger comes (engine/events/).

On the left the events that were added; the button with the name shows one, and is lit while it is armed. On the right the shown one: its line, how long it is
open, arming, and what starts it.

With only="puff" it is the view Air puff of the page Sensory stimuli (gui/sensory_page.py), and in the settings of the VR page (gui/vr/system.py) the air puff or a
reward: the same event with the same settings, without the list.
"""

from __future__ import annotations

from PySide6 import QtWidgets

from labstyle import SIZE, set_kind

from ...engine.events.settings import LAB, STARTS
from ...engine.licks.valves import line_tip
from ...engine.stim.base import Field
from .. import theme
from ..borders import SIDE, Borders
from ..detach import seen
from ..stim_generator import number_box
from ..triggers.fields import TriggerFields

INFO = "Each event has a line and a trigger of its own. Armed, it is given in every recording whenever its trigger comes, until it is disarmed.\n" \
       "The board times how long the line is open. What was given, and when, is in a file beside the recording.\n" \
       "Trials with rewards for licks are in the other view, Training with licks."
ONE_INFO = "Armed, it is given in every recording whenever its trigger comes, until it is disarmed.\n" \
           "It is the same one as on the page Training, view Behaviour events: what is set or armed here is so there too.\n" \
           "What is given for licks is on the page Training."
MS = Field("", "", " ms", hi=60000, decimals=1, empty="Not entered", tip="How long the line is high each time")
LONGEST = Field("", "", " ms", lo=0.1, hi=60000, decimals=1, tip="A longer opening is refused")


class EventsView(QtWidgets.QWidget):
    def __init__(self, engine, only: str = ""):
        """only: the key of one event of pyRIS, which is then shown alone."""
        super().__init__()
        self.only = only
        self.engine, self.events = engine, engine.events
        self.shown, self._refused, self._told = "", "", None
        self.keys: list[str] = []
        self.buttons, self.off_btns, self.states = {}, {}, {}
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        columns = Borders(SIDE, "events")
        lay.addWidget(columns)
        if not only:
            columns.add(self._build_list(), 300)
        columns.add(self._build_event(), share=1)
        self._list()
        self.select(self.keys[0] if self.keys else "")

    def _build_list(self) -> QtWidgets.QWidget:
        panel = theme.Panel("Events")
        panel.body.addLayout(theme.side_by_side((theme.label("Lit events are armed", wrap=True), 1), (theme.info_sign(INFO), 0)))
        self.grid = QtWidgets.QGridLayout()
        self.grid.setVerticalSpacing(4)
        self.grid.setColumnStretch(0, 1)
        panel.body.addLayout(self.grid)
        self.add_btn = QtWidgets.QPushButton("Add event")
        self.add_btn.setIcon(theme.own_icon("plus"))
        self.add_btn.setToolTip("Puts an event on the list, such as an air puff or a tone, or makes one of your own")
        self.add_menu = QtWidgets.QMenu(self.add_btn)
        self.add_menu.aboutToShow.connect(self._fill_menu)
        self.add_btn.setMenu(self.add_menu)
        panel.body.addWidget(self.add_btn)
        self.list_note = theme.Status()
        panel.body.addWidget(self.list_note)
        panel.body.addStretch(1)
        return panel

    def _build_event(self) -> QtWidgets.QWidget:
        """The one that is shown."""
        right = QtWidgets.QWidget()
        rows = QtWidgets.QVBoxLayout(right)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(SIZE["gap"])
        self.nothing = theme.Panel("No event")
        self.nothing.body.addWidget(theme.label("Press Add event at the left to begin.", "", wrap=True))
        rows.addWidget(self.nothing)
        self.panel = theme.Panel("Event")
        self.title = self.panel.layout().itemAt(0).widget()
        if self.only:
            self.panel.body.addLayout(theme.side_by_side((theme.label("Given by hand, and by its trigger while it is armed", wrap=True), 1), (theme.info_sign(ONE_INFO), 0)))
        self.name, self.line = QtWidgets.QLineEdit(), QtWidgets.QLineEdit()
        self.name.setMaxLength(30)
        self.name.setToolTip("What this event is called, here and in the files")
        self.line.setPlaceholderText("Not set")
        self.line.setToolTip(f"{line_tip(self.engine.cfg)}. Kept for this setup")
        self.ms, self.longest = number_box(MS), number_box(LONGEST)
        self.name.editingFinished.connect(lambda: self.name.text().strip() != self.events.name(self.shown) and self._edit())
        self.longest.valueChanged.connect(lambda _: self._edit())
        self.line.editingFinished.connect(lambda: self.line.text().strip() != self._wired()["line"] and self._do(self.events.set_line, self.shown, self.line.text()))
        self.ms.valueChanged.connect(lambda v: self._do(self.events.change, self.shown, ms=v))
        self.name_field, self.longest_field = theme.form_field("Name", self.name), theme.form_field("Longest that is allowed", self.longest)
        self.remove_btn = QtWidgets.QPushButton("Delete event…")
        self.remove_btn.setToolTip("Deletes this event and its settings. pyRIS asks first")
        self.remove_btn.clicked.connect(self._remove)
        self.panel.body.addLayout(theme.side_by_side((self.name_field, 2), (theme.form_field("Line", self.line), 2), (theme.form_field("Open for", self.ms), 1), (self.longest_field, 1), (self.remove_btn, 0)))
        self.status = theme.Status()
        self.give_btn, self.arm_btn, self.disarm_btn, self.stop_btn = (QtWidgets.QPushButton(t) for t in ("Give once", "Arm", "Disarm", "Stop all events"))
        set_kind(self.arm_btn, "primary")
        set_kind(self.stop_btn, "danger")
        self.give_btn.setToolTip("Now, by hand. In a recording it is written like the others")
        self.arm_btn.setToolTip("Give it in the next recordings, whenever its trigger comes")
        self.disarm_btn.setToolTip("It is not given in recordings any more. Its settings stay")
        self.stop_btn.setToolTip("All their lines low at once. The recording goes on")
        self.give_btn.clicked.connect(lambda: self._do(self.events.give, self.shown))
        self.arm_btn.clicked.connect(lambda: self._do(self._arm, self.shown))
        self.disarm_btn.clicked.connect(lambda: self._do(self.events.disarm, self.shown))
        self.stop_btn.clicked.connect(lambda: self._do(self.events.stop))
        self.panel.body.addLayout(theme.side_by_side((self.status, 1), (self.give_btn, 0), (self.arm_btn, 0), (self.disarm_btn, 0), (self.stop_btn, 0)))
        rows.addWidget(self.panel)
        self.trigger = TriggerFields(self.engine, lambda **values: self._do(self.events.set_trigger, self.shown, **values), self.engine.stim, title="Given when", starts=STARTS)
        rows.addWidget(self.trigger)
        self.late = theme.label("", wrap=True)
        rows.addWidget(self.late)
        rows.addStretch(1)
        return right

    # ------------------------------------------------------------------ the list
    def _list(self) -> None:
        if self.only:
            self.keys = [self.only]
            return
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            w.hide()
            w.deleteLater()
        self.keys = self.events.added()
        self.buttons, self.off_btns, self.states = {}, {}, {}
        for r, key in enumerate(self.keys):
            b = self.buttons[key] = QtWidgets.QPushButton()
            b.setToolTip("Shows the settings of this event at the right")
            b.clicked.connect(lambda _, k=key: self.select(k))
            off = self.off_btns[key] = theme.icon_button("x", f"Take {self.events.name(key)} off the list. Its settings and its line stay", lambda k=key: self._change_list(self.events.take_off, k), own=False)
            self.states[key] = theme.Status(short=True)
            self.grid.addWidget(b, 3 * r, 0)
            self.grid.addWidget(off, 3 * r, 1)
            self.grid.addWidget(self.states[key], 3 * r + 1, 0, 1, 2)
            self.grid.setRowMinimumHeight(3 * r + 2, SIZE["gap"])

    def _fill_menu(self) -> None:
        self.add_menu.clear()
        for key in self.events.keys():
            if key not in self.keys:
                self.add_menu.addAction(self.events.name(key), lambda k=key: self._change_list(self.events.add, k, show=k))
        if self.add_menu.actions():
            self.add_menu.addSeparator()
        self.add_menu.addAction("Make my own\u2026", self.new_event)

    def _change_list(self, what, *args, show: str = "") -> str:
        """Returns what the engine has answered, a key."""
        try:
            got = what(*args) or ""
            self.list_note.clear()
        except Exception as error:
            got = ""
            self.list_note.set("error", str(error))
        self._list()
        show = show or got
        self.select(show if show in self.keys else self.shown if self.shown in self.keys else self.keys[0] if self.keys else "")
        return got

    def new_event(self) -> None:
        if self._change_list(self.events.create):
            self.name.setFocus()
            self.name.selectAll()

    def _remove(self) -> None:
        box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Question, "Delete event", f"Delete {self.events.name(self.shown)} with its line?", parent=self)
        yes = box.addButton("Delete", QtWidgets.QMessageBox.ButtonRole.DestructiveRole)
        set_kind(yes, "danger")
        box.addButton("Cancel", QtWidgets.QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is yes:
            self._change_list(self.events.remove, self.shown)

    # ------------------------------------------------------------------ the shown one
    def select(self, key: str) -> None:
        """Nothing is armed or changed by looking at it."""
        self.shown, self._refused = key, ""
        self.refresh()

    def _wired(self) -> dict:
        return self.events.wired(self.shown)

    def _edit(self) -> None:
        self._do(self.events.edit, self.shown, self.name.text(), self.longest.value())

    def _arm(self, key: str) -> None:
        self.events.arm(key)
        self.events.add(key)  # whatever is armed is in the list of the page Training

    def _do(self, what, /, *args, **kw) -> None:
        try:
            what(*args, **kw)
            self._refused = ""
        except Exception as error:
            self._refused = str(error)
        self.refresh()

    # ------------------------------------------------------------------ display
    def refresh(self) -> None:
        e, key = self.events, self.shown
        for w in (self.panel, self.trigger, self.late):
            w.setVisible(bool(key))
        self.nothing.setVisible(not key)
        if key:
            s, wired, own = e.settings(key), self._wired(), key not in LAB
            free = key not in e.armed and not e.busy()
            self.title.setText(e.name(key))
            for w in (self.name_field, self.longest_field, self.remove_btn):
                w.setVisible(own)
            for box, value in ((self.ms, s["ms"]), (self.longest, wired["longest_ms"])):
                box.blockSignals(True)
                box.setValue(float(value))
                box.blockSignals(False)
            for edit, text in ((self.name, e.name(key)), (self.line, wired["line"])):
                if not edit.hasFocus() or self._refused == "":
                    edit.setText(text)
            for w in (self.name, self.line, self.ms, self.longest, self.remove_btn):
                w.setEnabled(free)
            self.trigger.show_trigger(s["trigger"], e.name(key), free)
        self.update_state(anew=True)

    def update_state(self, anew: bool = False, outside: bool = False) -> None:
        """Whatever changes by itself, or in the other view of the same events. Called about ten times per second. outside: one of its panels is in a window
        of its own."""
        if not anew and not outside and not seen(self):
            return
        if not anew and not self.only and self.keys != self.events.added():
            self._list()
            self.select(self.shown if self.shown in self.keys else self.keys[0] if self.keys else "")
            return
        e, key = self.events, self.shown
        busy = e.busy()
        now = (busy, tuple(sorted(e.armed)), *(tuple(c["name"] for c in e.traces(where)) for where in ("here", "link")), repr((e.settings(key), e.wired(key))) if key else "")
        if now != self._told and not anew:
            self._told = now
            self.refresh()
            return
        self._told = now
        for k, b in self.buttons.items():
            set_kind(b, "primary" if k in e.armed else "")
            b.setText(f"{e.name(k)}  \u203a" if k == key else e.name(k))
            self.states[k].set(*e.state(k))
            self.off_btns[k].setEnabled(not busy)
        if not self.only:
            self.add_btn.setEnabled(not busy)
        if not key:
            return
        armed, problems = key in e.armed, [] if key in e.armed else e.problems(key)
        if self._refused:
            self.status.set("error", self._refused)
        elif problems:
            self.status.set("warning", " ".join(problems))
        else:
            self.status.set(*e.state(key))
        self.give_btn.setEnabled(armed or not busy)
        self.arm_btn.setVisible(not armed)
        self.arm_btn.setEnabled(not busy and not problems)
        self.disarm_btn.setVisible(armed and not busy)
        self.stop_btn.setVisible(armed and busy)
        late = e.how_late(key)
        self.late.setText(f"Delay after its trigger. {late}." if late else "")
        self.late.setVisible(bool(late))
        self.trigger.look()
