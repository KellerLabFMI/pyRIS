"""On the page Devices of the auxiliary computer: which stimulation devices and which behaviour cameras this setup has, and what is known about each.

With none of a kind, its page is not in the list at the left. The stimulation devices are kept in the profile of the user (cfg["stim"]["added"]), the cameras
for this computer (cfg["behaviour"], as in Program settings, Computers)."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, set_kind

from ..engine import streams
from ..engine.config import load_config, save_overrides
from ..engine.stim.own import PREFIX
from . import theme
from .stim_system import title
from .system import group

GIVES = {"opto": "Pulses for the laser", "tms": "One trigger per pulse, in bursts and trains", "ect": "One trigger for the shock generator, EEG relay off around it",
         "tdcs": "A steady voltage with ramps for the current stimulator", "ttis": "Two sines for two current stimulators", "dbs": "One trigger per pulse",
         "transcranial": "Triggers for a transcranial stimulator", "photoconversion": "Violet light at set times or at events", "patch": "Current or voltage through the pipette"}
KINDS = {"eye": ("Eye", "Pupil and eye movements"), "face": ("Face", "Face tracking"), "body": ("Full body", "Body tracking")}
NOT_THERE = "None is entered for this setup"


class Choice(QtWidgets.QWidget):
    """A table with a tick for each device, and below it what is known about the chosen one."""

    HEADERS = ("On", "Device", "What pyRIS gives")

    def __init__(self, words: str, note: str):
        super().__init__()
        self.boxes: dict[str, QtWidgets.QCheckBox] = {}
        self.names: dict[str, QtWidgets.QPushButton] = {}
        self.shown = ""
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        self.table = QtWidgets.QWidget()
        self.note = theme.Status()
        lay.addWidget(group(words, self.table, theme.label(note, wrap=True), self.note))
        self.below = QtWidgets.QVBoxLayout()
        lay.addLayout(self.below, 1)
        lay.addStretch(0)

    def fill(self, rows) -> None:
        """rows: (key, on, name, words, why it cannot be ticked)."""
        old = self.table.layout()
        if old is not None:
            while old.count():
                w = old.takeAt(0).widget()
                w.hide()
                w.deleteLater()
        grid = old or QtWidgets.QGridLayout(self.table)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(2 * SIZE["padding"])
        grid.setVerticalSpacing(4)
        grid.setColumnStretch(2, 1)
        for c, words in enumerate(self.HEADERS):
            grid.addWidget(theme.label(words), 0, c)
        self.boxes, self.names = {}, {}
        for r, (key, on, name, words, why) in enumerate(rows, 1):
            box = self.boxes[key] = QtWidgets.QCheckBox()
            box.setChecked(on)
            box.setEnabled(not why)
            box.setAccessibleName(name)
            box.setToolTip(why or "With the tick it has its place on its page")
            box.clicked.connect(lambda on, key=key: self._tick(key, on))
            button = self.names[key] = QtWidgets.QPushButton(name)
            button.setToolTip("Shows below what is known about it")
            button.setEnabled(not why)
            button.clicked.connect(lambda _on, key=key: self.select(key))
            grid.addWidget(box, r, 0)
            grid.addWidget(button, r, 1)
            grid.addWidget(theme.label(words), r, 2)
        self._mark()

    def _mark(self) -> None:
        for key, b in self.names.items():
            set_kind(b, "" if key == self.shown else "quiet")

    def _tick(self, key: str, on: bool) -> None:
        raise NotImplementedError

    def select(self, key: str) -> None:
        raise NotImplementedError


class StimChoice(Choice):
    changed = QtCore.Signal()

    def __init__(self, stim, channels):
        """stim: a StimControl. channels: gives those of the recorder."""
        super().__init__("Stimulation: what this setup has",
                         "On: it is shown on the page Stimulation. With none on, the page is not in the list at the left. The choice belongs to your profile.")
        self.stim, self.channels = stim, channels
        self.own_btn = QtWidgets.QPushButton("Make my own\u2026")
        self.own_btn.setIcon(theme.own_icon("plus"))
        self.own_btn.setToolTip("Another device: a name, a digital or analog output, and a function generator for its pulses")
        self.own_btn.clicked.connect(self._make_own)
        self.table.parentWidget().body.addWidget(self.own_btn, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        self.known = theme.Panel("")
        self.known_title = self.known.findChild(QtWidgets.QLabel)
        self.line, self.light = QtWidgets.QLineEdit(), QtWidgets.QLineEdit()
        self.line.setPlaceholderText("Not set, for example Dev1/ao3")
        self.line.setToolTip("The output of the board at which the device is. Its other lines are in the settings of the page Stimulation")
        self.line.editingFinished.connect(self._line_entered)
        self.channel = QtWidgets.QComboBox()
        self.channel.setToolTip("The channel of the auxiliary recorder that has a copy of these pulses")
        self.channel.activated.connect(lambda _: self._put(channel=self.channel.currentData()))
        self.light.setPlaceholderText("Not entered, for example 637 nm")
        self.light.setToolTip("Wavelength of the laser or LED. It is told in the viewer and in the files; pyRIS does not set it")
        self.light.editingFinished.connect(lambda: self.light.text().strip() != self.stim.device(self.shown)["light"] and self._put(light=self.light.text().strip()))
        self.mw = QtWidgets.QDoubleSpinBox()
        self.mw.setRange(0, 10000)
        self.mw.setDecimals(2)
        self.mw.setSuffix(" mW")
        self.mw.setKeyboardTracking(False)
        theme.word_at_lowest(self.mw, "Not entered")
        self.mw.setToolTip("What it is set to by hand. It is told in the viewer and in the files; pyRIS does not set it")
        self.mw.valueChanged.connect(lambda v: self._put(mw=v))
        b = self.known.body
        b.addLayout(theme.side_by_side(theme.form_field("Line of the pulses", self.line), theme.form_field("Recorded as", self.channel)))
        b.addLayout(theme.side_by_side(theme.form_field("Laser or LED", self.light), theme.form_field("Power", self.mw)))
        self.known.setMaximumWidth(720)
        self.below.addWidget(self.known)
        self.below.addStretch(1)
        self._rows = None
        self.refresh()

    def _keys(self) -> list[str]:
        """Without what the animal sees or hears: that is on the page VR."""
        return [k for k in self.stim.keys() if not self.stim.modules[k].sensory]

    def words(self) -> str:
        added = self.stim.added()
        return ", ".join(title(self.stim.modules[k]) for k in self._keys() if k in added)

    def state(self) -> tuple[str, str]:
        added = [k for k in self._keys() if k in self.stim.added()]
        if not added:
            return "idle", "None"
        unset = [k for k in added if self.stim.is_here(k) and "trigger" in self.stim.modules[k].signals and "trigger" not in self.stim.lines(k)]
        return ("warning", "Line not set") if unset else ("ok", "Entered")

    def refresh(self) -> None:
        s = self.stim
        rows = [(k, k in s.added(), title(s.modules[k]), GIVES.get(k, "Pulses made with the function generator" if k.startswith(PREFIX) else s.modules[k].about),
                 "Not while a recording runs" if s.busy() else "") for k in self._keys()]
        if rows != self._rows:
            self._rows = rows
            self.fill(rows)
            keys = [r[0] for r in rows]
            self.select(self.shown if self.shown in keys else next((r[0] for r in rows if r[1]), keys[0] if keys else ""))
        self.own_btn.setEnabled(not s.own_refused() and not s.busy())

    def select(self, key: str) -> None:
        self.shown = key
        self._mark()
        self.known.setVisible(bool(key))
        if not key:
            return
        s, d = self.stim, self.stim.device(key)
        self.known_title.setText(f"{title(s.modules[key])}: configuration")
        self.line.setText(s.lines(key).get("trigger", ""))
        self.line.setEnabled(s.is_here(key) and "trigger" in s.modules[key].signals)
        self.channel.clear()
        self.channel.addItem("Not recorded", "")
        for c in self.channels():
            self.channel.addItem(f"{c['name']}, input {c['input']}" if c.get("input") else c["name"], c["name"])
        self.channel.setCurrentIndex(max(0, self.channel.findData(d["channel"])))
        self.light.setText(str(d["light"]))
        self.mw.blockSignals(True)
        self.mw.setValue(float(d["mw"]))
        self.mw.blockSignals(False)

    def _do(self, what, /, *args, **kw) -> None:
        try:
            what(*args, **kw)
            self.note.clear()
        except Exception as error:
            self.note.set("error", str(error))
        self._rows = None
        self.refresh()
        self.changed.emit()

    def _tick(self, key: str, on: bool) -> None:
        self.shown = key
        self._do(self.stim.add if on else self.stim.take_off, key)
        if on and self.stim.uses(key):  # it is switched on in the viewer
            self._do(self.stim.use, key, False)

    def _put(self, **values) -> None:
        self._do(self.stim.set_device, self.shown, **values)

    def _line_entered(self) -> None:
        s, key, line = self.stim, self.shown, self.line.text().strip()
        if line != s.lines(key).get("trigger", ""):
            self._do(s.set_lines, key, s.place(key), **{**s.lines(key), "trigger": line}, **s.connected(key))

    def _make_own(self) -> None:
        before = set(self.stim.keys())
        self._do(self.stim.create)
        if new := set(self.stim.keys()) - before:
            self._tick(new.pop(), True)


class CameraChoice(Choice):
    HEADERS = ("On", "Camera", "Used for")

    def __init__(self, win, page):
        """win: the window of the auxiliary recorder. page: its page Behaviour cameras."""
        super().__init__("Behaviour cameras: what this setup has", "On: it has its own image on the page Behaviour cameras and its own file in each recording. With none on, "
                         "the page is not in the list at the left. A new choice counts when pyRIS is started again.")
        self.cfg, self.here = win.cfg, win.HERE
        self.guests = {str(g.cfg["_path"]): g for g in ([page.guest] if page.together is None else page.together.windows) if g is not None}
        self.cameras = {}  # kind, or name of the setup if there are several of a kind -> (name of the setup, Rig, its settings)
        self.others: list[str] = []
        known = streams.setups("behaviour")
        named = streams.named(self.cfg, "behaviour")
        own = streams.setup_of(self.cfg)
        for name in dict.fromkeys(n for one in (*named, own) if one for n in streams.members("behaviour", one, known) if n in known):
            try:
                cfg = load_config(known[name].path, session=False)
            except (OSError, ValueError) as error:
                self.note.set("error", f"{name}: {error}")
                continue
            ending = str(cfg["save"]["ending"])
            kind = next((k for k in KINDS if ending.lower().startswith(k)), name)
            self.cameras[name if kind in self.cameras else kind] = name, known[name], cfg
        self.panels = {}
        self.refresh()
        self.select(next(iter(self.cameras), ""))

    def _on(self, key: str) -> bool:
        """The name in the settings can be that of the setup that the camera is a part of."""
        name, rig, _ = self.cameras[key]
        named = streams.named(self.cfg, "behaviour")
        return any(named.get(n) for n in (name, rig.setup))

    def refresh(self) -> None:
        rows = [(k, k in self.cameras and self._on(k), words, use + (f", {self._model(k)}" if k in self.cameras and self._model(k) else ""), "" if k in self.cameras else NOT_THERE)
                for k, (words, use) in KINDS.items()]
        rows += [(k, self._on(k), str(cfg["rig"].get("called") or f"Camera {cfg['save']['ending']}"), self._model(k), "") for k, (_, _, cfg) in self.cameras.items() if k not in KINDS]
        if rows != getattr(self, "_rows", None):
            self._rows = rows
            self.fill(rows)

    def _model(self, key: str) -> str:
        return str(self.cameras[key][2]["rig"].get("camera") or "")

    def words(self) -> str:
        return ", ".join(KINDS[k][0] if k in KINDS else self.cameras[k][0] for k in self.cameras if self._on(k))

    def state(self) -> tuple[str, str]:
        on = [k for k in self.cameras if self._on(k)]
        if not on:
            return "idle", "None"
        if self.guests:
            return "ok", "Open"
        return ("warning", "Name in NI MAX missing") if any(not str(self.cameras[k][2]["camera"]["name"]).strip() for k in on) else ("warning", "Not open")

    def select(self, key: str) -> None:
        self.shown = key
        self._mark()
        for p in self.panels.values():
            p.hide()
        if not key:
            return
        if key not in self.panels:
            self.panels[key] = self._known(key)
            self.below.addWidget(self.panels[key], 1)
        self.panels[key].show()

    def _known(self, key: str) -> QtWidgets.QWidget:
        name, rig, cfg = self.cameras[key]
        guest = self.guests.get(str(rig.path))
        if guest is not None and guest.split:
            return guest.settings
        why = f"{rig.id} is not checked with its devices yet: {rig.folder}/TODO.md says what is missing." if not rig.ready else "It is not open now."
        panel = group(f"{KINDS[key][0] if key in KINDS else name}: configuration", theme.label(f"{why} Its settings can be changed here once it is open.", wrap=True))
        for words, value in (("Camera", self._model(key)), ("Name in NI MAX", str(cfg["camera"]["name"])), ("Word in the names of its files", str(cfg["save"]["ending"]))):
            panel.body.addLayout(theme.side_by_side((theme.label(words), 1), (theme.label(value or "Not entered", "numbers"), 0)))
        panel.setMaximumWidth(720)
        box = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(panel)
        lay.addStretch(1)
        return box

    def _tick(self, key: str, on: bool) -> None:
        name, rig, _ = self.cameras[key]
        old = dict(self.cfg.get("behaviour") or {})
        named = streams.named(self.cfg, "behaviour")
        new = {**old, rig.setup if rig.setup in named else name: self.here if on else None}
        self.cfg["behaviour"] = new
        try:
            save_overrides(self.cfg, {"behaviour": new})
            self.note.set("ok", "Saved. It counts when pyRIS is started again.")
        except (OSError, ValueError) as error:
            self.cfg["behaviour"] = old
            self.note.set("error", f"It could not be saved: {error}")
        self._rows = None
        self.refresh()
        self.select(key)
