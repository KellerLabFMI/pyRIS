"""How the signals of the auxiliary recorder are drawn: cfg["display"] with seconds, live_traces and limits {name of the channel: {auto, low, high}}.
The files have the volts as measured, whatever is chosen here."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from .. import theme

ON_OFF = (-0.5, 5.5)  # volts, for a signal with a few levels
LIVE_TIP = "Draw the signals while they come in. Without it the computer has less to do; they are recorded all the same"


def limits_of(cfg: dict, channel: dict) -> dict:
    """auto, low, high. As long as nothing is chosen: a signal with a few levels has fixed limits, any other fills its plot."""
    usual = {"auto": channel.get("key") == "analog" or not channel.get("key"), "low": ON_OFF[0], "high": ON_OFF[1]}
    return {**usual, **(cfg["display"].get("limits", {}).get(channel["name"]) or {})}


def fixed(cfg: dict, channel: dict) -> tuple[float, float] | None:
    """The limits of its plot, None if they follow the signal."""
    x = limits_of(cfg, channel)
    return None if x["auto"] or not x["low"] < x["high"] else (float(x["low"]), float(x["high"]))


class LiveBox(QtWidgets.QCheckBox):
    """Live traces, wherever it stands: all of them say the same."""

    def __init__(self, cfg: dict, changed):
        super().__init__("Live traces")
        self.setToolTip(LIVE_TIP)
        self.setChecked(bool(cfg["display"].get("live_traces", True)))
        self.toggled.connect(changed)


class Limits(QtWidgets.QWidget):
    """One row for each signal: follow it, or two limits."""

    def __init__(self, cfg: dict):
        super().__init__()
        self.cfg, self.rows = cfg, {}
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        self._body = QtWidgets.QWidget()
        lay.addWidget(self._body)
        self.note = theme.Status()
        lay.addWidget(self.note)

    def show_channels(self, channels: list) -> None:
        """Again after they were changed."""
        self.rows = {}
        old, self._body = self._body, QtWidgets.QWidget()
        self.layout().replaceWidget(old, self._body)
        old.hide()
        old.deleteLater()
        grid = QtWidgets.QGridLayout(self._body)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(SIZE["padding"])
        grid.setVerticalSpacing(4)
        grid.setColumnStretch(0, 1)
        for k, words in enumerate(("Signal", "Autoscale", "Lower limit", "Upper limit")):
            grid.addWidget(theme.label(words), 0, k)
        for r, c in enumerate(channels, 1):
            name, x = c["name"], limits_of(self.cfg, c)
            auto = QtWidgets.QCheckBox()
            auto.setToolTip("The plot follows the smallest and the largest value that it shows")
            auto.setAccessibleName(f"{name}: autoscale")
            auto.setChecked(bool(x["auto"]))
            cells = [auto]
            for key, words in (("low", "lower limit"), ("high", "upper limit")):
                box = QtWidgets.QDoubleSpinBox()
                box.setRange(-100, 100)
                box.setDecimals(2)
                box.setSingleStep(0.5)
                box.setSuffix(" V")
                box.setValue(float(x[key]))
                box.setAccessibleName(f"{name}: {words}")
                box.setToolTip(f"{words.capitalize()} of the plot, in volts. Only the display changes")
                box.setEnabled(not auto.isChecked())
                cells.append(box)
            auto.toggled.connect(lambda _on, c=c: self._changed(c))
            for box in cells[1:]:
                box.valueChanged.connect(lambda _v, c=c: self._changed(c))
            grid.addWidget(theme.ElidedLabel(name), r, 0)
            for k, w in enumerate(cells, 1):
                grid.addWidget(w, r, k, QtCore.Qt.AlignmentFlag.AlignCenter if k == 1 else QtCore.Qt.AlignmentFlag(0))
            self.rows[name] = cells
        self._say()

    def _changed(self, channel: dict) -> None:
        auto, low, high = self.rows[channel["name"]]
        self.cfg["display"].setdefault("limits", {})[channel["name"]] = {"auto": auto.isChecked(), "low": low.value(), "high": high.value()}
        for box in (low, high):
            box.setEnabled(not auto.isChecked())
        self._say()

    def _say(self) -> None:
        wrong = [name for name, (auto, low, high) in self.rows.items() if not auto.isChecked() and low.value() >= high.value()]
        if wrong:
            self.note.set("warning", f"{', '.join(wrong)}: the lower limit is not below the upper one, so the plot follows the signal.")
        else:
            self.note.setText("Only the display changes. The files always have the volts as measured.")
