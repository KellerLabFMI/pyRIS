"""Emission filter and illumination of each channel (engine/channel_light.py): the fields in the settings, and the yellow line beside the main buttons that stays
until this user has confirmed them. It holds up nothing: a recording starts all the same, and its files say that nobody has confirmed them."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from ..engine import channel_light
from ..engine.channel_light import NONE
from . import theme

NAME = "Filters"
# as a section of the Settings page. It has no fields: what is confirmed is saved at once
SECTION = (NAME, (), "The emission filter and the light of each channel, as they are on the microscope. They hold for everybody on this setup, and are written into every "
           "recording. Each user confirms them once, and again after a change.", [])
WARNING = "Filters not confirmed"


def _nm(tip: str, name: str, highest: int) -> QtWidgets.QDoubleSpinBox:
    box = QtWidgets.QDoubleSpinBox()
    box.setDecimals(1)
    box.setRange(0, highest)
    box.setSuffix(" nm")
    box.setToolTip(tip)
    box.setAccessibleName(name)
    theme.word_at_lowest(box, "Not entered")
    return box


class _Channel:
    """One row: filter, its width, no filter, light."""

    def __init__(self, suffix: str, of: dict):
        self.of = of
        self.filter = _nm("The middle of the band, as it is written on the filter: 525 of a 525/50", f"Emission filter of {suffix}", 2000)
        self.width = _nm("The width of the band: 50 of a 525/50. It may stay open", f"Width of the filter of {suffix}", 1000)
        self.none = QtWidgets.QCheckBox("No filter")
        self.none.setToolTip("There is no emission filter in front of this camera or detector")
        self.none.setAccessibleName(f"No filter for {suffix}")
        self.light = _nm("The middle of the light that reaches the sample", f"Illumination of {suffix}", 3000) if "light_nm" in of else None
        self.filter.setValue(0 if of["filter_nm"] in (None, NONE) else of["filter_nm"])
        self.width.setValue(of["width_nm"] or 0)
        self.none.setChecked(of["filter_nm"] == NONE)
        if self.light is not None:
            self.light.setValue(of["light_nm"] or 0)
        self.none.toggled.connect(self.lock)
        self.lock()

    def lock(self, *_) -> None:
        for box in (self.filter, self.width):
            box.setEnabled(not self.none.isChecked())

    def value(self) -> dict:
        none = self.none.isChecked()
        out = {**self.of, "filter_nm": NONE if none else self.filter.value() or None, "width_nm": None if none else self.width.value() or None}
        if self.light is not None:
            out["light_nm"] = self.light.value() or None
        return out


class FiltersPart(QtWidgets.QWidget):
    confirmed = QtCore.Signal()

    def __init__(self, engine):
        super().__init__()
        self.engine, self.cfg = engine, engine.cfg
        self.rows: dict[str, _Channel] = {}
        self._shown = None
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["padding"])
        self.table = QtWidgets.QWidget()
        lay.addWidget(self.table)
        self.laser = theme.label("", wrap=True)
        lay.addWidget(self.laser)
        self.laser.setHidden(not channel_light.by_laser(self.cfg))
        self.state = theme.Status()
        self.button = QtWidgets.QPushButton("Confirm filters")
        self.button.setToolTip("Saves these values for this setup, and that you have confirmed them")
        self.button.clicked.connect(self._confirm)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.state, 1)
        row.addWidget(self.button)
        lay.addLayout(row)
        self.load()

    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        self.refresh()

    def refresh(self) -> None:
        """Other channels are recorded now, or somebody has entered something else. What is being typed stays."""
        if channel_light.channels(self.cfg) != self._shown:
            self.load()
        self._say()

    def load(self) -> None:
        self._shown = channel_light.channels(self.cfg)
        new = QtWidgets.QWidget()
        grid = QtWidgets.QGridLayout(new)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(2 * SIZE["gap"])
        grid.setVerticalSpacing(SIZE["gap"])
        light = not channel_light.by_laser(self.cfg)
        for column, words in enumerate(("Channel", "Emission filter", "Width", "", *(("Illumination", "Light source") if light else ()))):
            grid.addWidget(theme.label(words), 0, column)
        self.rows = {}
        for r, (suffix, of) in enumerate(self._shown.items(), 1):
            row = self.rows[suffix] = _Channel(suffix, of)
            cells = [QtWidgets.QLabel(suffix), row.filter, row.width, row.none]
            if row.light is not None:
                cells += [row.light, theme.label(of["source"])]
            for column, w in enumerate(cells):
                grid.addWidget(w, r, column)
            for box in filter(None, (row.filter, row.width, row.light)):
                box.valueChanged.connect(self._say)
            row.none.toggled.connect(self._say)
        grid.setColumnStretch(len(cells) if self.rows else 0, 1)
        self.layout().replaceWidget(self.table, new)
        self.table.hide()
        self.table.deleteLater()
        self.table = new
        self._say()

    def _say(self, *_) -> None:
        if channel_light.by_laser(self.cfg):
            nm = getattr(self.engine, "wavelength_nm", 0)
            self.laser.setText(f"Illumination: the imaging laser, now {nm:g} nm. Its wavelength at the recording is written into every file."
                               if nm else "Illumination: the imaging laser. Its wavelength is not known now: enter it under Recording, or connect the laser.")
        if any(row.value() != row.of for row in self.rows.values()):
            self.state.set("warning", "Changed, not saved yet. Look at the microscope, then confirm.")
        elif channel_light.confirmed(self.cfg):
            self.state.set("ok", "You have confirmed these filters.")
        else:
            self.state.set("warning", "You have not confirmed these filters yet. Look at the microscope, then confirm.")

    def _confirm(self) -> None:
        try:
            channel_light.confirm(self.cfg, {suffix: row.value() for suffix, row in self.rows.items()})
        except (OSError, ValueError) as error:
            self.state.set("error", str(error))
            return
        self.engine._msg("The filters and the illumination were confirmed: " + "; ".join(
            f"{s} {', '.join(f'{k} {v}' for k, v in channel_light.for_file(self.cfg, s).items() if k != 'filters_confirmed')}" for s in self.rows) + ".")
        self.load()
        self.confirmed.emit()


class FiltersNotice(QtWidgets.QWidget):
    """Beside the main buttons, as long as this user has not confirmed the filters of the channels that are recorded now. refresh() once it is in the
    window: before, it would flash as a window of its own."""

    def __init__(self, cfg: dict, show_settings):
        super().__init__()
        self.cfg = cfg
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(SIZE["gap"])
        self.dot = theme.StateDot("warning", WARNING)
        self.button = QtWidgets.QPushButton("Check filters")
        self.button.setToolTip("Opens the emission filter and the illumination of each channel in the settings")
        self.button.clicked.connect(show_settings)
        row.addWidget(self.dot)
        row.addWidget(self.button)

    def refresh(self) -> None:
        try:
            self.setVisible(not channel_light.confirmed(self.cfg))
        except (LookupError, TypeError, ValueError):  # the channels cannot be used at the moment: the timing says why
            pass
