"""Devices page: one card per device with its address and status, and the log.
Also the stop-recording dialog (Scope Control dialog style)."""

from __future__ import annotations

import html

from PyQt6 import QtCore, QtWidgets

from . import theme

LEVEL_KIND = {"INFO": None, "WARN": "warning", "ERROR": "error"}


class _Card(QtWidgets.QFrame):
    def __init__(self, title, address):
        super().__init__(objectName="card")
        g = QtWidgets.QGridLayout(self)
        g.setContentsMargins(10, 8, 10, 8)
        g.setHorizontalSpacing(8)
        g.setVerticalSpacing(2)
        self.title = QtWidgets.QLabel(title)
        self.title.setProperty("role", "cardTitle")
        self.address = QtWidgets.QLabel(address)
        self.address.setProperty("role", "mono")
        self.address.setStyleSheet("")
        self.detail = QtWidgets.QLabel("")
        self.detail.setProperty("role", "secondary")
        self.detail.setWordWrap(True)
        self.status = QtWidgets.QLabel("")
        self.status.setTextFormat(QtCore.Qt.TextFormat.RichText)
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
        self.status.setText(theme.status_html(kind, word))
        self.detail.setText(detail)
        self.detail.setVisible(bool(detail))


class DevicesPage(QtWidgets.QWidget):
    def __init__(self, engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.cfg = engine.cfg
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        p = theme.Panel("Devices")
        p.setFixedWidth(440)
        v = theme.body_layout(p)
        v.setSpacing(8)
        hw = self.cfg["hardware"]
        b = self.cfg["board"]
        self.cards = {}

        def card(key, title, address):
            c = _Card(title, address)
            self.cards[key] = c
            v.addWidget(c)

        for i, cam in enumerate(self.cfg["cameras"]):
            addr = "simulated" if hw["camera"] == "simulated" else f"{cam.get('interface', '')}, serial {cam.get('serial', 0)}"
            card(f"cam{i}", f"Camera {i} · {cam['suffix']}", addr)
        card("board", "NI board", "simulated" if hw["board"] == "simulated" else b.get("device", "Dev1"))
        card("galvo", "Galvo scan head", f"{b.get('device', 'Dev1')}/{b.get('galvo_x', 'ao0')}, {b.get('galvo_y', 'ao1')}")
        laser_addr = "simulated" if hw["laser"] == "simulated" else (self.cfg["laser"].get("com_port") or "no COM port")
        card("laser", self.cfg["laser"].get("name", "Laser"), laser_addr)
        for j, led in enumerate(self.cfg["leds"]):
            card(f"led{j}", led["name"], led.get("do_line", ""))
        for sh in self.cfg.get("shutters") or []:
            card(f"sh:{sh['name']}", sh["name"], f"{sh.get('line', '')} · {sh.get('mode', 'auto')}")
        row = QtWidgets.QHBoxLayout()
        self.rescan = QtWidgets.QPushButton("Rescan")
        self.rescan.setToolTip("Read every device's status again")
        self.connect_btn = QtWidgets.QPushButton("Connect all")
        self.connect_btn.setProperty("kind", "primary")
        self.connect_btn.setToolTip("Connect devices that are not connected (laser). Cameras and the board are "
                                    "opened when the program starts; a change of their settings needs a restart.")
        self.connect_btn.setIcon(theme.icon("plug", theme.current().on_accent))
        row.addWidget(self.rescan)
        row.addWidget(self.connect_btn)
        row.addStretch(1)
        v.addLayout(row)
        sim = [k for k, val in hw.items() if val == "simulated"]
        if sim:
            note = QtWidgets.QLabel("Simulated: " + ", ".join(sim) + ". Change in Settings → General.")
            note.setProperty("role", "secondary")
            note.setWordWrap(True)
            v.addWidget(note)
        v.addStretch(1)
        lay.addWidget(p)

        p2 = theme.Panel("Log")
        v2 = theme.body_layout(p2)
        self.log = QtWidgets.QTextEdit()
        self.log.setReadOnly(True)
        self.log.setLineWrapMode(QtWidgets.QTextEdit.LineWrapMode.WidgetWidth)
        self.log.setFont(theme.mono_font(12))
        v2.addWidget(self.log)
        lay.addWidget(p2, 1)
        self._n = 0
        self.rescan.clicked.connect(self.update_status)
        self.connect_btn.clicked.connect(self._connect_all)
        theme.on_change(self._theme_changed)

    def _theme_changed(self, t):
        self.connect_btn.setIcon(theme.icon("plug", t.on_accent))
        for c in self.cards.values():
            c._last = None
        self.log.clear()
        self._n = 0
        self.update_log()
        self.update_status()

    def _connect_all(self):
        las = self.engine.laser
        if not las.connected:
            try:
                las.open()
                self.engine._msg(f"Laser connected: {las.status()['label']}")
            except Exception as error:
                self.engine._msg(f"Laser not connected: {error}", "ERROR")
        else:
            self.engine._msg("All devices already connected.")
        self.update_status()

    # ------------------------------------------------------------------ status
    def update_status(self):
        e = self.engine
        for i, info in enumerate(e.cam_info):
            c = self.cards.get(f"cam{i}")
            if c is None:
                continue
            busy = e.job is not None and i in e.job.get("cams", [])
            if info:
                c.set("accent" if busy else "ok", {"live": "Live", "record": "Recording", "calibration": "Calibrating"}
                      .get(e.job["kind"], "Busy") if busy else "Connected",
                      f"{info.get('model', '')}, external trigger from {self.cfg['board']['camera_trigger_lines'][i]}"
                      if i < len(self.cfg['board']['camera_trigger_lines']) else info.get("model", ""))
            elif e.state == "starting":
                c.set("idle", "Starting")
            else:
                c.set("error", "Not found")
        if e.board_ok:
            self.cards["board"].set("accent" if e.state in ("live", "recording", "calibrating") else "ok",
                                    "Running" if e.state in ("live", "recording", "calibrating") else "Connected",
                                    e.board_label)
            cal = e.calibration
            self.cards["galvo"].set("ok" if cal else "warning", "Calibrated" if cal else "Not calibrated",
                                    cal.summary() if cal else "Run Calibration before targeting stimulation.")
        else:
            for k in ("board", "galvo"):
                self.cards[k].set("idle" if e.state == "starting" else "error",
                                  "Starting" if e.state == "starting" else "Not found")
        ls = e.laser.status()
        if not ls["connected"]:
            self.cards["laser"].set("error", "Not found", getattr(e.laser, "message", "") or "")
        else:
            self.cards["laser"].set("warning" if ls["emission"] else "ok",
                                    "Emission on" if ls["emission"] else "Connected",
                                    f"{ls['label']}, {ls['power_mw']:.1f} mW (max {ls['max_mw']:.0f} mW)")
        try:
            light = e.light_state()
        except Exception:
            light = None
        for j in range(len(self.cfg["leds"])):
            c = self.cards.get(f"led{j}")
            if c is None:
                continue
            st = light["leds"][j] if light else {"status": "off", "blocked": False}
            word = {"off": "Off", "on": "On", "pulsed": "Pulsed"}.get(st["status"], st["status"])
            c.set("idle" if st["status"] == "off" else ("warning" if st["blocked"] else "ok"),
                  word + (" (blocked)" if st["blocked"] and st["status"] != "off" else ""),
                  "TTL from the board" if e.board_ok else "")
        for name, sh in ((light or {}).get("shutters") or {}).items():
            c = self.cards.get(f"sh:{name}")
            if c is not None:
                c.set("ok" if sh["open"] else "idle", "Open" if sh["open"] else "Closed",
                      "covers " + ", ".join(sh["covers"]))

    def update_log(self):
        log = self.engine.log
        if len(log) == self._n:
            return
        t = theme.current()
        lines = []
        for when, level, text in log[self._n:]:
            kind = LEVEL_KIND.get(level)
            lc = theme.color(kind) if kind else t.text2
            body = html.escape(text).replace("\n", "<br>")
            lines.append(f"<span style='color:{t.text2}'>{when}</span>&nbsp;&nbsp;"
                         f"<span style='color:{lc}'>{level}</span>{'&nbsp;' * (7 - len(level))}"
                         f"<span style='color:{t.text}'>{body}</span>")
        self._n = len(log)
        for line in lines:
            self.log.append(line)
        sb = self.log.verticalScrollBar()
        sb.setValue(sb.maximum())


class StopDialog(QtWidgets.QDialog):
    """'Stop recording?' with Keep recording (quiet) and Stop (danger)."""

    def __init__(self, frames_saved: int, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Stop recording")
        self.setModal(True)
        t = theme.current()
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(8)
        head = QtWidgets.QHBoxLayout()
        icon = QtWidgets.QLabel()
        icon.setPixmap(theme.icon("warning", t.warning).pixmap(18, 18))
        title = QtWidgets.QLabel("Stop recording?")
        title.setStyleSheet("font-weight: 600; font-size: 14px;")
        head.addWidget(icon)
        head.addWidget(title)
        head.addStretch(1)
        lay.addLayout(head)
        text = QtWidgets.QLabel(f"{frames_saved:,} frames per channel will be saved. This cannot be resumed.")
        text.setProperty("role", "secondary")
        lay.addWidget(text)
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        keep = QtWidgets.QPushButton("Keep recording")
        keep.setProperty("kind", "quiet")
        stop = QtWidgets.QPushButton("Stop")
        stop.setProperty("kind", "danger")
        stop.setIcon(theme.icon("stop", t.on_error))
        row.addWidget(keep)
        row.addWidget(stop)
        lay.addLayout(row)
        keep.clicked.connect(self.reject)
        stop.clicked.connect(self.accept)
        keep.setDefault(True)
        keep.setFocus()
