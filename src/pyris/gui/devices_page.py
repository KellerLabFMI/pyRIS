"""Devices page: every device with its address and status, and the log.
Also the stop-recording dialog."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import StatusDot, icon, set_kind

from ..drivers import is_simulated, kinds, untested
from ..engine.board import SINE_MAX_HZ, exposure_inputs
from ..engine.optics import laser_label
from . import theme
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


class _TestRow:
    """One output: name, line, and a button that switches it and shows what the board has set."""

    def __init__(self, out, grid, row, switch):
        self.key, self.kind = out["key"], out["kind"]
        self.dot = StatusDot("idle", "Off")
        self.button = QtWidgets.QPushButton("Switch on")
        self.button.setAccessibleName(f"Switch {out['name']}")
        self.button.setFixedWidth(120)
        self.button.setToolTip("Tries this output by hand, while nothing runs. Watch the device: does the right one react?" if out["line"] else
                               "No line is entered for it in Settings")
        self.button.clicked.connect(lambda: switch(self))
        self.on = None
        self.has_line = bool(out["line"])
        grid.addWidget(QtWidgets.QLabel(out["name"]), row, 0)
        grid.addWidget(theme.label(out["line"] or "no line", "numbers"), row, 1)
        grid.addWidget(self.dot, row, 2)
        grid.addWidget(self.button, row, 3)

    def show(self, on, enabled):
        self.button.setEnabled(enabled and self.has_line)
        if on != self.on:
            self.on = on
            words = {"shutter": ("Open", "Closed", "Close", "Open"), "galvo": ("Moving", "Still", "Stop", "Move"),
                     "pulse": ("On", "Off", "Give a pulse", "Give a pulse")}.get(self.kind, ("On", "Off", "Switch off", "Switch on"))
            self.dot.set_status("active" if on else "idle", words[0] if on else words[1])
            self.button.setText(words[2] if on else words[3])


class TestPanel(theme.Panel):
    """Switch every output by hand, to check wiring and light sources while nothing is running."""

    __test__ = False  # not a test class for pytest
    HEADINGS = {"light": "Light sources", "shutter": "Shutters", "trigger": "Triggers and markers",
                "galvo": "Galvos (sine around the calibration centre)", "pulse": "Pulse outputs"}
    WORDS = ("For checking wiring and light sources while nothing runs. An output stays on until you switch it off, leave this page, or start Live or a "
             "recording.")

    def __init__(self, engine):
        super().__init__("Test outputs")
        self.engine = engine
        v = theme.body_layout(self)
        v.addWidget(theme.label(self.WORDS, wrap=True))
        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(0, 1)
        self.rows = {}
        self.power = self.amplitude = self.hz = None
        self._sine = None  # (amplitude, frequency) the board was told last
        self.status = theme.Status()
        try:
            outputs = engine.outputs()
        except ValueError as error:  # two outputs on one line: also told in the problem strip
            outputs = []
            self.status.set("error", str(error))
        r = 0
        for kind, heading in self.HEADINGS.items():
            outs = [o for o in outputs if o["kind"] == kind]
            if not outs:
                continue
            grid.addWidget(theme.label(heading), r, 0, 1, 4)
            r += 1
            for o in outs:
                self.rows[o["key"]] = _TestRow(o, grid, r, self._switch)
                r += 1
                if o["key"] == "laser":
                    self.power = self._field(grid, r, "Laser power", 0, float(engine.laser.status()["max_mw"]), " mW",
                                             float(engine.cfg["calibration"]["laser_power_mw"]),
                                             "Used when the laser is switched on here")
                    r += 1
            if kind == "galvo":
                c = engine.cfg["calibration"]
                room = float(engine.cfg["galvo"]["limit_v"]) - max(abs(float(x)) for x in c["center_v"])
                self.amplitude = self._field(grid, r, "Amplitude", 0.01, max(0.01, room), " V",
                                             min(float(c["half_range_v"]), room),
                                             "The axis moves this far to either side of the calibration centre")
                self.hz = self._field(grid, r + 1, "Frequency", 0.1, SINE_MAX_HZ, " Hz", 1.0, "Sines per second")
                for box in (self.amplitude, self.hz):
                    box.editingFinished.connect(self._sine_changed)
                r += 2
        v.addLayout(grid)
        v.addWidget(self.status)
        self.off = QtWidgets.QPushButton("All off")
        self.off.setToolTip("Switches off every output of this panel at once")
        self.off.clicked.connect(self.all_off)
        v.addLayout(theme.side_by_side((self.off, 0), (QtWidgets.QWidget(), 1)))
        v.addStretch(1)
        self.update_state()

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
        self._set(row.key, not row.on)

    def _sine_changed(self):
        """A new amplitude or frequency applies at once to an axis that is moving."""
        moving = [r.key for r in self.rows.values() if r.kind == "galvo" and r.on]
        if moving and self._sine != (self.amplitude.value(), self.hz.value()):
            self._set(moving[0], True)

    def _set(self, key, on):
        extra = {}
        if key.startswith("galvo:"):
            self._sine = (self.amplitude.value(), self.hz.value())
            extra = {"amplitude_v": self._sine[0], "hz": self._sine[1]}
        try:
            self.engine.set_output(key, on, self.power.value() if self.power else None, **extra)
            self.status.clear()
        except Exception as error:
            self.status.set("error", str(error))

    def hideEvent(self, ev):
        """Nothing stays lit behind the user's back, also when this panel goes back from its own window while another page is open."""
        super().hideEvent(ev)
        QtCore.QTimer.singleShot(0, self, lambda: self.isVisible() or self.all_off())  # on its way into another window it is hidden for a moment

    def all_off(self):
        """Lights, triggers and galvos; manual shutters stay as they are."""
        if self.engine.state != "idle" or not self.rows:
            return
        self.engine.tests_off()
        self.status.clear()

    def update_state(self):
        if not self.rows:
            return
        ready = self.engine.state == "idle" and self.engine.board_ok
        any_on = False
        for o in self.engine.outputs():
            row = self.rows.get(o["key"])
            if row is not None:
                ok = ready and (o["key"] != "laser" or self.engine.laser.connected)
                row.show(bool(o["on"]), ok)
                any_on |= bool(o["on"]) and row.kind != "shutter"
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
            card(f"led{j}", led["name"], "board of the Listener" if engine.leds_apart else led.get("do_line", ""))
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
                      problem or "Switched by the Listener")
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
