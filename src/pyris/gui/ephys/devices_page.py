"""The page Devices of an ephys setup: every device with its state and what is wired to it, its outputs by hand, and the log."""

from __future__ import annotations

from PySide6 import QtWidgets

from labstyle import icon

from ...drivers import catalogue, devices, expected, is_simulated
from ...engine.ephys import amplifier
from .. import theme
from ..borders import SIDE, Borders
from ..devices_page import TestPanel, _Card, where
from ..firstuse_window import TryButton
from ..log_panel import LogPanel


class OutputTests(TestPanel):
    WORDS = ("For checking the wiring while the board is not read: stop listening first. A line stays high, or goes up and down with its function "
             "generator, until you switch it off, leave this tab or page, or listen again. A pulse output gives one pulse of 0.1 s, or a train of 1 minute.")


class DevicesPage(QtWidgets.QWidget):
    def __init__(self, engine, connect):
        """connect(): looks again for what is missing."""
        super().__init__()
        self.engine, self.cards = engine, {}
        cfg = engine.cfg
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        columns = Borders(SIDE, "columns")
        lay.addWidget(columns)
        p = theme.TextPanel("Devices")
        v = theme.body_layout(p)
        v.setSpacing(8)
        kinds = catalogue.present(cfg)
        simulated = [catalogue.kind_name(k) for k in kinds if is_simulated(cfg, k)]
        for k in kinds:
            c = self.cards[k] = _Card(catalogue.kind_name(k), self._address(k))
            v.addWidget(c)
            v.addLayout(self._wires(k))
        self.connect_btn = QtWidgets.QPushButton("Connect all")
        self.connect_btn.setIcon(icon("plug"))
        self.connect_btn.setToolTip("Look again for what is not connected, for example after switching it on. Changed settings need a restart")
        self.connect_btn.clicked.connect(lambda: (connect(), self.update_status()))
        self.try_btn = TryButton(engine)
        v.addLayout(theme.side_by_side((self.connect_btn, 0), (self.try_btn, 0), (QtWidgets.QWidget(), 1)))
        v.addWidget(theme.label("The inputs of the channels are on the page Channels.", wrap=True))
        if simulated:
            v.addWidget(theme.label(f"Simulated: {', '.join(simulated)}. The lines are those of the setup, not used now.", wrap=True))
        v.addStretch(1)
        columns.add(p, 520)
        self.tests = OutputTests(engine)
        if self.tests.rows:
            columns.add(self.tests, 580)
        self.log = LogPanel(engine)
        columns.add(self.log, share=1)

    def _address(self, kind: str) -> str:
        cfg = self.engine.cfg
        name = expected(cfg, kind)
        return where(cfg, kind, devices()[name].name if name in devices() else name or "the first one that is found")

    def _wires(self, kind: str) -> QtWidgets.QGridLayout:
        """What is entered for the device. The inputs of the channels are on the page Channels."""
        grid = QtWidgets.QGridLayout()
        grid.setContentsMargins(16, 0, 0, 8)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(2)
        grid.setColumnStretch(0, 1)
        for row, place in enumerate(p for p in catalogue.places(self.engine.cfg) if p.kind == kind and p.path[0] != "channels"):
            value = place.value(self.engine.cfg)
            grid.addWidget(theme.label(place.label, wrap=True), row, 0)
            if value is None:
                shown = theme.label("not entered" if place.needed else "not used")
            else:
                shown = theme.label(dict(place.wire.options).get(value, f"{value:g}" if isinstance(value, float) else str(value)), "numbers")
            grid.addWidget(shown, row, 1)
        return grid

    def _state(self, kind: str) -> tuple[str, str, str]:
        """(kind of the dot, word, details)"""
        e = self.engine
        if kind == "amplifier":
            a = e.amplifier
            return ("ok", "Connected", f"{a.label}: {amplifier.words(a.told)}") if a.told else ("busy", "Connecting", "") if a.starting else \
                ("error", "No answer", f"{a.error}\nIt is looked for again every {a.AGAIN_S:g} s.")
        if kind == "manipulator":
            m = e.manipulator
            return ("ok", "Moved by pyRIS" if m.taken else "Moved by the hand control", m.label) if m.connected else \
                ("busy", "Connecting", "") if m.starting else ("error", "Not found", m.error)
        if kind in ("person_screen", "person_sound"):
            p = e.person
            return ("busy", "Connecting", "") if p.starting else ("error", "Not found", p.errors.get(kind) or p.problem) if kind in p.errors or p.ended else \
                ("active" if p.showing else "ok", "Running" if p.showing else "Connected", p.labels.get(kind, ""))
        if e.starting:
            return "busy", "Connecting", ""
        if e.device_error:
            return "error", "Not found", e.device_error  # it names the one of two boards that is missing
        about = "" if kind == "lines" else f"{e.label}, {e.rate:,.0f} Hz" + "".join(f"\n{h}" for h in e.about.get("headstages", ()))
        return ("active", "Running", about) if e.listening else ("ok", "Connected", about)

    def update_status(self) -> None:
        states = {k: self._state(k) for k in self.cards}
        for k, state in states.items():
            self.cards[k].set(*state)
        self.connect_btn.setEnabled(any(dot == "error" for k, (dot, *_) in states.items() if k != "amplifier"))
        self.tests.update_state()
