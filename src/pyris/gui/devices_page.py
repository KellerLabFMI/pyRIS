"""Devices page: every device with its address and status, and the log.
Also the stop-recording dialog."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import StatusDot, icon, set_kind

from ..drivers import is_simulated, kinds, untested
from ..engine.board import exposure_inputs
from ..engine.config import save_overrides
from ..engine.function_generator import LEAST_HZ, NAMES, TRAIN_S, Limits
from ..engine.optics import laser_label
from . import risk_dialog, theme
from .borders import SIDE, Borders
from .cooling_panel import CoolingPanel
from .firstuse_window import TryButton
from .log_panel import LogPanel


def where(cfg: dict, kind: str, address: str) -> str:
    """The address of a device as its card shows it, and that pyRIS has never run a real one."""
    if is_simulated(cfg, kind):
        return "simulated"
    return f"{address}, untested" if kind in untested(cfg) else address


class _Card(QtWidgets.QWidget):
    """One device: name, address, a detail line, and its status as a dot plus a word."""

    def __init__(self, title, address):
        super().__init__()
        g = QtWidgets.QGridLayout(self)
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(8)
        g.setVerticalSpacing(2)
        self.title = QtWidgets.QLabel(title)
        self.address = theme.label(address, "numbers")
        self.detail = theme.label("", "secondary", wrap=True)
        self.status = theme.StateDot("idle", "Not connected")
        g.addWidget(self.title, 0, 0)
        g.addWidget(self.address, 1, 0)
        g.addWidget(self.detail, 2, 0, 1, 2)
        g.addWidget(self.status, 0, 1, 2, 1, QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
        g.setColumnStretch(0, 1)
        self._last = None

    def set(self, kind, word, detail=""):
        key = (kind, word, detail)
        if key == self._last:
            return
        self._last = key
        self.status.set_status(kind, word)
        self.detail.setText(detail)
        self.detail.setVisible(bool(detail))


class CardsPage(QtWidgets.QWidget):
    """The page Devices of a program without test buttons for its outputs (virtual reality, VR controller): a card for each device, and the log."""

    def __init__(self, engine, cards):
        """cards: (key, kind of device, title, address) of each."""
        super().__init__()
        self.engine = engine
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        columns = Borders(SIDE, "columns")
        lay.addWidget(columns)
        p = theme.Panel("Devices")
        v = theme.body_layout(p)
        self.cards = {}
        for key, kind, title, address in cards:
            c = self.cards[key] = _Card(title, where(engine.cfg, kind, address))
            v.addWidget(c)
        self.connect_btn = QtWidgets.QPushButton("Connect all")
        self.connect_btn.setIcon(icon("plug"))
        self.connect_btn.setToolTip("Try again to connect what is not connected. Changed settings need a restart.")
        self.connect_btn.clicked.connect(engine.connect)
        self.try_btn = TryButton(engine)
        v.addLayout(theme.side_by_side((self.connect_btn, 0), (self.try_btn, 0), (QtWidgets.QWidget(), 1)))
        v.addStretch(1)
        columns.add(p, 520)
        p = theme.Panel("Log")
        self.log = QtWidgets.QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5000)
        set_kind(self.log, "log")
        theme.body_layout(p).addWidget(self.log)
        columns.add(p, share=1)
        self._n = 0

    def state(self, key: str) -> tuple:
        """(kind, word, detail) of this device now."""
        raise NotImplementedError

    def can_connect(self) -> bool:
        raise NotImplementedError

    def update_status(self):
        for key, c in self.cards.items():
            c.set(*self.state(key))
        self.connect_btn.setEnabled(self.can_connect())
        for when, level, text in self.engine.log[self._n:]:
            self.log.appendPlainText(f"{when}  {level:<5}  {text}")
            self._n += 1


class _TestRow:
    """One output: name, line, what it gives, and a button that switches it and shows what the board has set. Below them the numbers of the function
    generator, while one is chosen."""

    STAYS = "Steady"

    def __init__(self, out, grid, row, most, switch, changed, kept=None):
        """most: function_generator.Limits. switch(row): the button was pressed; changed(row): another wave, also while the output is on.
        kept: signal() of the last time."""
        self.out, self.key, self.kind, self.name = out, out["key"], out["kind"], out["name"]
        self.dot = StatusDot("idle", "Off")
        self.button = QtWidgets.QPushButton("Switch on")
        self.button.setAccessibleName(f"Switch {out['name']}")
        self.button.setFixedWidth(104)
        self.button.setToolTip("Tries this output by hand, while nothing runs. Watch the device: does the right one react?" if out["line"] else
                               "No line is entered for it in Settings")
        self.button.clicked.connect(lambda: switch(self))
        self.on = self._words = None
        self.has_line = bool(out["line"])
        self.shape = QtWidgets.QComboBox()
        self.shape.setAccessibleName(f"Signal of {out['name']}")
        self.shape.setToolTip(self._tip(out))
        self.shape.setEnabled(self.has_line)
        if self.kind != "galvo":
            self.shape.addItem({"pulse": "One pulse", "valve": "One opening", "sound": "One tone"}.get(self.kind, self.STAYS), None)
        for shape in most.shapes:
            self.shape.addItem(NAMES[shape], shape)
        if self.shape.count() == 1:  # nothing to choose
            self.shape.setEnabled(False)
        self.hz = self._box("Frequency", " Hz", 1.0, "Periods per second")
        self.width = self._box("Pulse length", " ms", 100.0, "How long the output is high in each period")
        self.amplitude = self._box("Amplitude", " V", 1.0, "The axis moves this far to either side of the offset")
        self.offset = self._box("Offset", " V", most.centre_v, "The middle of the movement. At first the centre of the calibration")
        self.numbers = QtWidgets.QWidget()
        fields = [theme.form_field(b.accessibleName().split(" of ")[0], b) for b in self._used()]
        for field in fields:
            field.setMaximumWidth(170)
        cells = theme.side_by_side(*fields, *[QtWidgets.QWidget() for _ in range(3 - len(fields))])  # all of one width
        cells.setContentsMargins(16, 0, 0, 4)
        self.numbers.setLayout(cells)
        self.numbers.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Fixed)
        self._changed = lambda: changed(self)
        self.shape.activated.connect(self._chosen)
        for b in self._used():
            b.editingFinished.connect(self._changed)
        self.title = QtWidgets.QLabel(out["name"])
        if out.get("risk"):
            self.title.setToolTip(out["risk"])
        grid.addWidget(self.title, row, 0)
        grid.addWidget(theme.label(out["line"] or "no line", "numbers"), row, 1)
        grid.addWidget(self.shape, row, 2)
        grid.addWidget(self.dot, row, 3)
        grid.addWidget(self.button, row, 4)
        grid.addWidget(self.numbers, row + 1, 0, 1, 5)
        self.limit(most)
        self.amplitude.setValue(min(1.0, most.room_v))
        self._start = self.signal()
        self._kept = kept
        self.restore()
        self._fields()

    def restore(self) -> None:
        """The signal of the last time, within the limits of now."""
        if self._kept and (k := self.shape.findData(self._kept.get("shape"))) >= 0:
            self.shape.setCurrentIndex(k)
            self.limit(self.most)
            for name, box in self._numbers().items():
                if name in self._kept:
                    box.setValue(float(self._kept[name]))

    def taken(self) -> None:
        """The user has changed it: what was kept counts no more."""
        self._kept = None

    def _numbers(self) -> dict:
        return {"hz": self.hz, **({"amplitude_v": self.amplitude, "offset_v": self.offset} if self.kind == "galvo" else {"width_ms": self.width})}

    def signal(self) -> dict | None:
        """What is chosen, to be kept. None: as at first."""
        now = {"shape": self.shape.currentData(), **{name: box.value() for name, box in self._numbers().items()}}
        return None if now == getattr(self, "_start", None) else now

    def _tip(self, out) -> str:
        if out["key"] in ("recording", "line:start"):
            return "Steady, or a function generator. Each pulse starts a recording in every program that listens"
        if self.kind == "pulse":
            return f"One pulse of 0.1 s, or a function generator for {TRAIN_S:g} s"
        if self.shape.isEnabled() is False or self.kind == "sound":
            return "This output has no function generator"
        return "The function generator: what the mirror or the piezo does" if self.kind == "galvo" else "Steady, or a function generator: the output goes on and off by itself"

    def _box(self, name, unit, value, tip):
        box = QtWidgets.QDoubleSpinBox()
        box.setDecimals(2)
        box.setSuffix(unit)
        box.setRange(-1e6, 1e6)  # until limit()
        box.setValue(value)
        box.setToolTip(tip)
        box.setAccessibleName(f"{name} of {self.name}")
        return box

    def _used(self) -> tuple:
        return (self.hz, self.amplitude, self.offset) if self.kind == "galvo" else (self.hz, self.width)

    def limit(self, most) -> None:
        """What may be entered. Whether the numbers fit together is told by the engine."""
        self.most = most
        self.hz.setRange(LEAST_HZ, most.highest_hz(self.shape.currentData() or (most.shapes or ("square",))[0]))
        self.width.setRange(most.shortest_ms, 1000 / LEAST_HZ)
        self.amplitude.setRange(0.01, max(0.01, (most.limit_v - most.lowest_v) / 2))
        self.offset.setRange(most.lowest_v, most.limit_v)

    def _fields(self) -> None:
        shape = self.shape.currentData()
        self.numbers.setVisible(shape is not None)
        self.width.parentWidget().setVisible(shape == "pulses") if self.kind != "galvo" else None
        self.limit(self.most)

    def _chosen(self) -> None:
        self._fields()
        self._changed()

    def wave(self) -> dict | None:
        """As the engine takes it. None: steady, or one pulse."""
        shape = self.shape.currentData()
        if shape is None:
            return None
        out = {"shape": shape, "hz": self.hz.value()}
        if shape == "pulses":
            out["width_ms"] = self.width.value()
        if self.kind == "galvo":
            out.update(amplitude_v=self.amplitude.value(), offset_v=self.offset.value())
        return out

    def show(self, on, enabled):
        self.button.setEnabled(enabled and self.has_line)
        words = {"shutter": ("Open", "Closed", "Close", "Open"), "galvo": ("Moving", "Still", "Stop", "Move"),
                 "pulse": ("On", "Off", "Give a pulse", "Give a pulse"), "valve": ("Open", "Closed", "Close", "Open once"),
                 "sound": ("On", "Off", "Stop", "Give a tone")}.get(self.kind, ("On", "Off", "Switch off", "Switch on"))
        if self.kind != "galvo" and self.shape.currentData() is not None:
            words = ("Running", words[1], "Stop", "Start")
        if (on, words) != (self.on, self._words):
            self.on, self._words = on, words
            self.dot.set_status("active" if on else "idle", words[0] if on else words[1])
            self.button.setText(words[2] if on else words[3])


class TestPanel(theme.Panel):
    """Switch every output by hand, or let the function generator do it, to check wiring and light sources while nothing is running."""

    __test__ = False  # not a test class for pytest
    HEADINGS = {"light": "Light sources", "shutter": "Shutters", "trigger": "Triggers and markers", "galvo": "Galvos", "pulse": "Pulse outputs", "scanner": "Scanner", "detector": "PMTs",
                "stim": "Stimulation", "sound": "Sound", "valve": "Valves", "own": "Own outputs"}
    WORDS = ("For checking wiring and light sources while nothing runs. An output stays on, or goes on and off with its function generator, until you switch it "
             "off, leave this tab or page, or start Live or a recording.")

    RISKY = ("For checking the wiring while nothing runs. These outputs can damage a device or give a stimulus: two warnings come before each is switched on. One at a "
             "time, for 1 minute at most, and off when you leave this tab or page, or start Live, listening or a recording.")

    OWN = "One that you have added asks twice, and ends after 1 minute."
    NOTHING = "No output to try yet. Add one below the table."

    def __init__(self, engine, title: str = "Test outputs", by_itself: bool = False):
        """by_itself: no window calls update_state()."""
        super().__init__(title)
        self.engine = engine
        self._sure: set = set()  # outputs whose warnings were confirmed since this page was opened
        self._timer = QtCore.QTimer(self, interval=200) if by_itself else None
        if by_itself:
            self._timer.timeout.connect(self.update_state)
        v = self.body_of = theme.body_layout(self)
        about = theme.label(self.WORDS, wrap=True)
        about.setMinimumHeight(2 * about.fontMetrics().lineSpacing())  # the page has to know its height, or the fields below are cut on a small screen
        self.off = QtWidgets.QPushButton("All off")
        self.off.setToolTip("Switches off every output of this panel at once")
        self.off.clicked.connect(self.all_off)
        v.addLayout(theme.side_by_side((about, 1), (self.off, 0)))  # above the outputs, so that it is in view however many there are
        self.about, self.rows, self.power, self._given = about, {}, None, {}  # _given: output -> the wave that the engine was told last
        self._clock = self._has_clock()
        self.status = theme.Status()
        self._keep = QtCore.QTimer(self, interval=1000, singleShot=True)  # the signals are kept in the profile a moment after the last change
        self._keep.timeout.connect(self._save_signals)
        self.outputs = QtWidgets.QWidget()
        v.addWidget(self.outputs)
        self._fill()
        v.addWidget(self.status)
        v.addStretch(1)
        self.update_state()

    def _fill(self) -> None:
        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(0, 1)
        grid.setContentsMargins(0, 0, 0, 0)
        self.outputs.setLayout(grid)
        self.rows, self.power, self._given = {}, None, {}
        try:
            outputs = self.engine.outputs()
        except ValueError as error:  # two outputs on one line: also told in the problem strip
            outputs = []
            self.status.set("error", str(error))
        risky = [bool(o.get("risk")) for o in outputs]
        words = self.RISKY if risky and all(risky) else f"{self.WORDS} {self.OWN}" if any(risky) else self.WORDS if outputs else self.NOTHING
        self.about.setText(words)
        self.about.setMinimumHeight((2 if words == self.WORDS else 3) * self.about.fontMetrics().lineSpacing())
        r = 0
        for kind, heading in self.HEADINGS.items():
            outs = [o for o in outputs if o["kind"] == kind]
            if not outs:
                continue
            grid.addWidget(theme.label(heading), r, 0, 1, 5)
            r += 1
            for o in outs:
                self.rows[o["key"]] = _TestRow(o, grid, r, self._limits(o["key"]), self._switch, self._wave_changed, (self.engine.cfg.get("test_signals") or {}).get(o["key"]))
                r += 2
                if o["key"] == "laser":
                    self.power = self._field(grid, r, "Laser power", 0, float(self.engine.laser.status()["max_mw"]), " mW",
                                             float((self.engine.cfg.get("test_signals") or {}).get("laser_mw") or self.engine.cfg["calibration"]["laser_power_mw"]),
                                             "Used when the laser is switched on here")
                    self.power.editingFinished.connect(self._keep.start)
                    r += 1

    def rebuild(self) -> None:
        """Outputs were added, removed, or have another line. Whoever changes them has switched all off."""
        self._save_signals()
        old, self.outputs = self.outputs, QtWidgets.QWidget()
        self.body_of.replaceWidget(old, self.outputs)
        old.hide()
        old.deleteLater()
        self._sure.clear()  # another line: the warnings count for it anew
        self._fill()
        self.off.show()
        self.update_state()

    def _save_signals(self) -> None:
        """What each function generator is set to, for this user on this setup. Nothing is on because of it after the next start."""
        self._keep.stop()
        cfg = self.engine.cfg
        now = {k: s for k, s in (cfg.get("test_signals") or {}).items() if k not in self.rows}
        now.update({key: s for key, row in self.rows.items() if (s := row.signal()) is not None})
        if self.power is not None and self.power.value() != float(cfg["calibration"]["laser_power_mw"]):
            now["laser_mw"] = self.power.value()
        if now == (cfg.get("test_signals") or {}):
            return
        try:
            save_overrides(cfg, {"test_signals": now})
            cfg["test_signals"] = now
        except (OSError, ValueError) as error:
            self.status.set("warning", f"The signals were not saved: {error}")

    def _has_clock(self) -> bool:
        return getattr(self.engine, "board_clock", True)

    def _limits(self, key):
        try:
            return self.engine.wave_limits(key)
        except ValueError:  # a laser whose shutter was not measured yet: told when it is to be switched
            return Limits()

    @staticmethod
    def _field(grid, row, name, lo, hi, unit, value, tip):
        box = QtWidgets.QDoubleSpinBox()
        box.setRange(lo, hi)
        box.setDecimals(2)
        box.setSuffix(unit)
        box.setValue(value)
        box.setToolTip(tip)
        box.setAccessibleName(name)
        grid.addWidget(theme.label(name), row, 0)
        grid.addWidget(box, row, 1, 1, 2)
        return box

    def _switch(self, row):
        self._set(row, not row.on)

    def _wave_changed(self, row):
        """Applies at once to an output that is on. One pulse is only given with the button."""
        row.taken()
        self._keep.start()
        wave = row.wave()
        if row.on and wave != self._given.get(row.key):
            self._set(row, wave is not None or row.kind != "pulse")

    def _set(self, row, on):
        wave, risky = row.wave() if on else None, bool(row.out.get("risk"))
        if on and risky and row.key not in self._sure:
            if not risk_dialog.confirmed(self, {**row.out, "name": row.title.text()}):
                return
            if not self.isVisible():  # the page was left meanwhile
                return
            self._sure.add(row.key)
        try:
            self.engine.set_output(row.key, on, self.power.value() if self.power else None, wave=wave, **({"sure": row.key in self._sure} if risky else {}))
            self._given[row.key] = wave
            self.status.clear()
        except Exception as error:
            self.status.set("error", str(error))

    def rename(self, names: dict) -> None:
        """key of an output -> what the user calls it (table of the page Channels)."""
        for key, row in self.rows.items():
            row.title.setText(names.get(key) or row.name)

    def showEvent(self, ev):
        super().showEvent(ev)
        if self._timer is not None:
            self._timer.start()
            self.update_state()

    def _left(self):
        if not self.isVisible():
            self._save_signals()
            self._sure.clear()
            if self._timer is not None:
                self._timer.stop()
            self.all_off()

    def hideEvent(self, ev):
        """Nothing stays lit behind the user's back, also when this panel goes back from its own window while another page is open."""
        super().hideEvent(ev)
        QtCore.QTimer.singleShot(0, self, self._left)  # on its way into another window it is hidden for a moment

    def all_off(self):
        """Lights, triggers and galvos; manual shutters stay as they are, unless a function generator moves them."""
        if self.engine.state != "idle" or not self.rows:
            return
        try:
            self.engine.tests_off()
            self.status.clear()
        except Exception as error:
            self.status.set("error", f"An output may still be on: {error}")

    def update_state(self):
        if not self.rows:
            self.off.hide()
            return
        if self._clock != self._has_clock():  # known once the board is open
            self._clock = self._has_clock()
            for key, row in self.rows.items():
                row.limit(self._limits(key))
                row.restore()
        ready = self.engine.state == "idle" and self.engine.board_ok
        any_on = False
        for o in self.engine.outputs():
            row = self.rows.get(o["key"])
            if row is not None:
                ok = ready and (o["key"] != "laser" or self.engine.laser.connected)
                row.show(bool(o["on"]), ok)
                any_on |= bool(o["on"]) and (row.kind != "shutter" or row.wave() is not None)
        if self.power is not None:
            self.power.setMaximum(float(self.engine.laser.status()["max_mw"]))  # less until the first checks of an untested laser are done
        self.off.setEnabled(ready and any_on)


class DevicesPage(QtWidgets.QWidget):
    def __init__(self, engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.cfg = engine.cfg
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        columns = Borders(SIDE, "columns")
        lay.addWidget(columns)

        p = theme.Panel("Devices")
        v = theme.body_layout(p)
        v.setSpacing(8)
        sim = [k for k in kinds(self.cfg) if is_simulated(self.cfg, k) and (k != "laser" or engine.has_opto)]
        b = self.cfg["board"]
        self.cards = {}

        def card(key, title, address):
            c = _Card(title, address)
            self.cards[key] = c
            v.addWidget(c)

        for i in engine.installed:
            cam = self.cfg["cameras"][i]
            card(f"cam{i}", f"Camera {i} · {cam['suffix']}", where(self.cfg, "camera", f"serial {cam.get('serial') or 'not entered'}"))
        card("board", "Board", where(self.cfg, "board", b.get("device", "Dev1")))
        if engine.has_opto:
            card("galvo", "Galvo scan head",
                 f"{b.get('device', 'Dev1')}/{b.get('galvo_x', 'ao0')}, {b.get('galvo_y', 'ao1')}")
            card("laser", laser_label(self.cfg), where(self.cfg, "laser", self.cfg["laser"].get("com_port") or "port found by itself"))
        for k in engine.confocal.kinds if engine.confocal is not None else ():
            card(k, self.cfg[k]["name"], where(self.cfg, k, self.cfg[k].get("com_port") or self.cfg[k].get("analog_line") or "no address"))
        for j, led in enumerate(self.cfg["leds"]):
            card(f"led{j}", led["name"], "board of the Aux computer" if engine.leds_apart else led.get("do_line", ""))
        for sh in self.cfg.get("shutters") or []:
            card(f"sh:{sh['name']}", sh["name"], f"{sh.get('line', '')} · {sh.get('mode', 'auto')}")
        row = QtWidgets.QHBoxLayout()
        self.connect_btn = QtWidgets.QPushButton("Connect all")
        self.connect_btn.setToolTip("Try again to connect cameras, board and laser that are not connected, for "
                                    "example after switching one on. Changed settings need a restart.")
        self.connect_btn.setIcon(icon("plug"))
        row.addWidget(self.connect_btn)
        self.try_btn = TryButton(engine)
        row.addWidget(self.try_btn)
        row.addStretch(1)
        v.addLayout(row)
        if sim:
            v.addWidget(theme.label("Simulated: " + ", ".join(k.replace("_", " ") for k in sim) + ". " + ("Chosen at the start of the program." if self.cfg.get("_simulate")
                                                                             else "Change in Settings → General."), wrap=True))
        v.addStretch(1)
        columns.add(p, 440)

        self.tests = TestPanel(engine)
        middle = QtWidgets.QWidget()
        ml = QtWidgets.QVBoxLayout(middle)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(8)
        self.cooling = CoolingPanel(engine)
        ml.addWidget(self.cooling)
        ml.addWidget(self.tests, 1)
        ml.addStretch(0)  # takes the room while the tests are on the page Channels
        columns.add(middle, 500)

        self.log = LogPanel(engine)
        columns.add(self.log, share=1)
        self.connect_btn.clicked.connect(self._connect_all)

    def _connect_all(self):
        try:
            self.engine.connect_devices()
        except RuntimeError as error:
            self.tests.status.set("error", str(error))
        self.update_status()

    # ------------------------------------------------------------------ status
    def _timing(self, i: int) -> str:
        """What starts the frames of a camera, for its card."""
        b = self.cfg["board"]
        if self.engine.camera_timed:
            wired = exposure_inputs(self.cfg)[i]
            return ", runs at its own rate" + (f", exposure output on {wired}" if wired else "")
        return f", external trigger from {b['camera_trigger_lines'][i]}" if i < len(b["camera_trigger_lines"]) else ""

    def update_status(self):
        e = self.engine
        for i, info in enumerate(e.cam_info):
            c = self.cards.get(f"cam{i}")
            if c is None:
                continue
            shown = e.job is not None and i in e.job.get("shown", [])  # during a recording that does not save it
            busy = shown or e.job is not None and i in e.job.get("cams", [])
            if info:
                c.set("active" if busy else "ok", {"live": "Live", "record": "Recording", "calibration": "Calibrating"}
                      .get("live" if shown else e.job["kind"], "Busy") if busy else "Connected",
                      info.get("model", "") + self._timing(i))
            elif e.state == "starting":
                c.set("busy", "Starting")
            else:
                c.set("error", "Not found", e.cam_error.get(i, ""))
        if e.board_ok:
            self.cards["board"].set("active" if e.state in ("live", "recording", "calibrating") else "ok",
                                    "Running" if e.state in ("live", "recording", "calibrating") else "Connected",
                                    e.board_label)
            if "galvo" in self.cards:
                known, words = e.aim_known()
                self.cards["galvo"].set("ok" if known else "warning", "Calibrated" if known else "Not calibrated", words)
        else:
            for k in ("board", "galvo"):
                if k in self.cards:
                    self.cards[k].set("busy" if e.state == "starting" else "error",
                                      "Starting" if e.state == "starting" else "Not found",
                                      e.board_error if k == "board" else "")
        ls = e.laser.status()
        if "laser" not in self.cards:
            pass
        elif not ls["connected"]:
            self.cards["laser"].set("error", "Not found", getattr(e.laser, "message", "") or "")
        else:
            self.cards["laser"].set("warning" if ls["emission"] else "ok",
                                    "Emission on" if ls["emission"] else "Connected",
                                    f"{ls['label']}, {ls['power_mw']:.1f} mW (max {ls['max_mw']:.0f} mW)")
        for k, link in e.confocal.links.items() if e.confocal is not None else ():
            self.cards[k].set(*(("ok", "Connected", link.label) if link.connected else ("error", "Not connected", link.error) if link.answered
                                else ("busy", "Connecting", "")))
        try:
            light = e.light_state()
        except Exception:
            light = None
        for j in range(len(self.cfg["leds"])):
            c = self.cards.get(f"led{j}")
            if c is None:
                continue
            source = e.led_sources.get(j)
            if source is not None and not source.connected and e.state != "starting":
                c.set("error", "Source not set", "Its current source did not answer. See the log.")
                continue
            if e.leds_apart:
                problem, on = e.led_link.not_ready(), e.job is not None and any(x["led"] == j for x in e.channels)
                c.set("error" if problem and not on else "ok" if on else "idle", "Not ready" if problem and not on else "In use" if on else "Off",
                      problem or "Switched by the Aux computer")
                continue
            if source is None and not self.cfg["leds"][j].get("do_line"):
                c.set("idle", "Not switched", "No line of the board: it is switched by hand")
                continue
            st = light["leds"][j] if light else {"status": "off", "blocked": False}
            word = {"off": "Off", "on": "On", "pulsed": "Pulsed"}.get(st["status"], st["status"])
            c.set("idle" if st["status"] == "off" else ("warning" if st["blocked"] else "ok"),
                  word + (" (blocked)" if st["blocked"] and st["status"] != "off" else ""),
                  f"{source.label}, {source.words()}" if source is not None else
                  "TTL from the board" if e.board_ok else "")
        for name, sh in ((light or {}).get("shutters") or {}).items():
            c = self.cards.get(f"sh:{name}")
            if c is not None:
                c.set("ok" if sh["open"] else "idle", "Open" if sh["open"] else "Closed",
                      "Covers " + ", ".join("the opto laser" if c == "laser" else self.cfg["leds"][int(c.split(":")[1])]["name"] for c in sh["covers"]))


class StopDialog(QtWidgets.QDialog):
    """'Stop recording?' with Keep recording (quiet) and Stop (danger)."""

    def __init__(self, frames_saved: int, parent=None, running: str = "A recording is running. Stop it now?"):
        super().__init__(parent)
        self.setWindowTitle("Stop recording")
        self.setModal(True)
        lay = QtWidgets.QVBoxLayout(self)
        lay.addWidget(QtWidgets.QLabel(running))
        lay.addWidget(theme.label(f"{frames_saved:,} frames per channel will be saved. This cannot be resumed."))
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        keep = QtWidgets.QPushButton("Keep recording")
        set_kind(keep, "quiet")
        keep.setToolTip("Goes back. The recording goes on as if nothing had been pressed")
        stop = QtWidgets.QPushButton("Stop recording")
        set_kind(stop, "danger")
        stop.setIcon(icon("stop", "on_error"))
        stop.setToolTip("Ends the recording now. What was recorded so far is saved")
        row.addWidget(keep)
        row.addWidget(stop)
        lay.addLayout(row)
        keep.clicked.connect(self.reject)
        stop.clicked.connect(self.accept)
        keep.setDefault(True)
        keep.setFocus()
