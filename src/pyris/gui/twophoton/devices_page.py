"""Devices page of the two-photon setups: every device with its address and status, and the log."""

from __future__ import annotations

from PySide6 import QtWidgets

from labstyle import icon, set_kind

from ...drivers import is_simulated
from ...engine.twophoton.engine import NAMES
from ...engine.twophoton.settings import pmt_name
from .. import theme
from ..devices_page import _Card


class DevicesPage(QtWidgets.QWidget):
    def __init__(self, engine):
        super().__init__()
        self.engine, cfg = engine, engine.cfg
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        p = theme.Panel("Devices")
        p.setFixedWidth(520)
        v = theme.body_layout(p)
        v.setSpacing(8)
        sim = [k for k in engine.kinds if is_simulated(cfg, k)]
        where = {"scanner": cfg["scanner"]["device"], "digitizer": cfg["digitizer"]["resource"],
                 "detector": ", ".join(d["gain_line"] for d in cfg["detectors"]),
                 **{k: cfg[k]["com_port"] for k in ("imaging_laser", "power", "stage", "laser")}}
        self.cards = {}
        for k in engine.kinds:
            name = cfg[k]["name"] if k in ("imaging_laser", "laser") else NAMES[k]
            c = self.cards[k] = _Card(name, "simulated" if k in sim else where[k] or "address not entered")
            v.addWidget(c)
        self.connect_btn = QtWidgets.QPushButton("Connect all")
        self.connect_btn.setIcon(icon("plug"))
        self.connect_btn.setToolTip("Try again to connect what is not connected, for example after switching it on. Changed "
                                    "settings need a restart.")
        self.connect_btn.clicked.connect(self._connect_all)
        self.message = theme.Status()
        v.addLayout(theme.side_by_side((self.connect_btn, 0), (self.message, 1)))
        if sim:
            v.addWidget(theme.label("Simulated: " + ", ".join(NAMES[k].lower() for k in sim) + ". "
                                    + ("Chosen at the start of the program." if cfg.get("_simulate")
                                       else "Change in Settings, General."), wrap=True))
        v.addStretch(1)
        lay.addWidget(p)
        p2 = theme.Panel("Log")
        self.log = QtWidgets.QPlainTextEdit()
        self.log.setReadOnly(True)
        set_kind(self.log, "log")
        theme.body_layout(p2).addWidget(self.log)
        lay.addWidget(p2, 1)
        self._n = 0

    def _connect_all(self):
        try:
            self.engine.connect_devices()
            self.message.clear()
        except RuntimeError as error:
            self.message.set("error", str(error))
        self.update_status()

    def _detail(self, k) -> tuple[str, str, str]:
        """(kind, word, detail) of a connected device."""
        e, link = self.engine, self.engine.links.get(k)
        label = e.device_state(k)["label"]
        s = link.state if link else {}
        if k in ("scanner", "digitizer"):
            return ("active", "Running", label) if e.state in ("live", "recording") else ("ok", "Connected", label)
        if k == "imaging_laser":
            return ("ok" if s.get("ready") else "warning", s.get("text") or "Connected",
                    f"{label}, {s.get('wavelength_nm') or 0:g} nm, shutter {'open' if s.get('shutter') else 'closed'}")
        if k == "power":
            return "ok", "Connected", f"{label}, {s.get('percent', 0):.1f} %"
        if k == "detector":
            return "ok", "Connected", ", ".join(f"{pmt_name(e.cfg, i)} {'on' if on else 'off'} at {g:g} %" for i, (on, g) in
                                              enumerate(zip(s.get("on", []), s.get("gain", []))))
        if k == "laser":
            return ("warning" if s.get("emission") else "ok", "Emission on" if s.get("emission") else "Connected",
                    f"{label}, {s.get('power_mw', 0):.1f} mW (max {s.get('max_mw', 0):.0f} mW)")
        return "ok", "Connected", label

    def update_status(self):
        for k, c in self.cards.items():
            d = self.engine.device_state(k)
            if d["connected"] is None:
                c.set("idle", "Starting")
            elif d["connected"]:
                c.set(*self._detail(k))
            else:
                c.set("error", "Not found", d["error"])
        self.connect_btn.setEnabled(self.engine.state == "idle")

    def update_log(self):
        log = self.engine.log
        for when, level, text in log[self._n:]:
            self.log.appendPlainText(f"{when}  {level:<5}  {text}")
        if len(log) != self._n:
            self._n = len(log)
            self.log.verticalScrollBar().setValue(self.log.verticalScrollBar().maximum())
