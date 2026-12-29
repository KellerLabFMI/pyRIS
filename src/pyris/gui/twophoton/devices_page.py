"""Devices page of the two-photon setups: every device with its address and status, and the log."""

from __future__ import annotations

from PySide6 import QtWidgets

from labstyle import icon

from ...drivers import is_simulated
from ...engine.twophoton.devices import shutter_words
from ...engine.twophoton.engine import NAMES
from ...engine.twophoton.settings import pmt_name
from .. import theme
from ..borders import SIDE, Borders
from ..devices_page import _Card, where
from ..firstuse_window import TryButton
from ..log_panel import LogPanel


class DevicesPage(QtWidgets.QWidget):
    def __init__(self, engine):
        super().__init__()
        self.engine, cfg = engine, engine.cfg
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        columns = Borders(SIDE, "columns")
        lay.addWidget(columns)
        p = theme.Panel("Devices")
        v = theme.body_layout(p)
        v.setSpacing(8)
        sim = [k for k in engine.kinds if is_simulated(cfg, k)]
        address = {"scanner": cfg["scanner"]["device"], "digitizer": f"system {cfg['alazar']['system']}, board {cfg['alazar']['board']}" if str(cfg["hardware"]["digitizer"]).startswith("alazar") else cfg["digitizer"]["resource"],
                   "detector": "set by hand" if engine.pmts_by_hand else ", ".join(d.get("com_port") or d["gain_line"] for d in cfg["detectors"]),
                   **{k: cfg[k]["com_port"] for k in ("imaging_laser", "power", "stage", "laser")},
                   "lifetime": cfg["lifetime"]["serial"] or "found by itself",
                   "pinhole": "wheel" if cfg["pinhole"]["library_folder"] else "set by hand",
                   "slm": f"screen {cfg['slm']['monitor']}" if cfg["slm"]["monitor"] else "found by itself"}
        self.cards = {}
        for k in engine.kinds:
            name = cfg[k]["name"] if k in ("imaging_laser", "laser") else NAMES[k]
            c = self.cards[k] = _Card(name, where(cfg, k, address[k] or "address not entered"))
            v.addWidget(c)
        self.connect_btn = QtWidgets.QPushButton("Connect all")
        self.connect_btn.setIcon(icon("plug"))
        self.connect_btn.setToolTip("Try again to connect what is not connected, for example after switching it on. Changed "
                                    "settings need a restart.")
        self.connect_btn.clicked.connect(self._connect_all)
        self.message = theme.Status()
        self.try_btn = TryButton(engine)
        v.addLayout(theme.side_by_side((self.connect_btn, 0), (self.try_btn, 0), (self.message, 1)))
        if sim:
            v.addWidget(theme.label("Simulated: " + ", ".join(NAMES[k] if k == "detector" else NAMES[k].lower() for k in sim) + ". "
                                    + ("Chosen at the start of the program." if cfg.get("_simulate")
                                       else "Change in Settings, General."), wrap=True))
        v.addStretch(1)
        columns.add(p, 520)
        self.log = LogPanel(engine)
        columns.add(self.log, share=1)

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
                    f"{label}, {s.get('wavelength_nm') or 0:g} nm, shutter {shutter_words(s)}")
        if k == "power":
            return "ok", "Connected", f"{label}, " + ("power not known" if e.percent is None else f"{s.get('percent', 0):.1f} %")
        if k == "detector" and e.pmts_by_hand:
            return "ok", "By hand", "Switched and set by hand: pyRIS cannot see whether they are on"
        if k == "detector":
            return "ok", "Connected", ", ".join(f"{pmt_name(e.cfg, i)} {'on' if on else 'off'} at {g:g} %" for i, (on, g) in
                                              enumerate(zip(s.get("on", []), s.get("gain", []))))
        if k == "pinhole":
            return "ok", "Connected", f"{label}, " + (f"{s['um']:g} µm" if s.get("um") else "size not known")
        if k == "slm":
            return ("active", "Pattern shown", label) if s.get("shown") == "pattern" else ("ok", "Connected", f"{label}, nothing is bent")
        if k == "laser":
            return ("warning" if s.get("emission") else "ok", "Emission on" if s.get("emission") else "Connected",
                    f"{label}, {s.get('power_mw', 0):.1f} mW (max {s.get('max_mw', 0):.0f} mW)")
        return "ok", "Connected", label

    def update_status(self):
        for k, c in self.cards.items():
            d = self.engine.device_state(k)
            if d["connected"] is None:
                c.set("busy", "Starting")
            elif d["connected"]:
                c.set(*self._detail(k))
            else:
                c.set("error", "Not found", d["error"])
        self.connect_btn.setEnabled(self.engine.state == "idle")
