"""The button "Reference and filter" of the Data viewer: a low-pass, high-pass, band-pass or ready-made filter for each kind of ePhys signal, a notch for the
hum of the mains, and the reference of the electrodes, as in the live view. Only for the view. What they do: engine/ephys/filters.py."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from ..engine.ephys.filters import MAINS_HZ, READY, Filter, settings
from ..engine.ephys.settings import REFERENCES, named
from . import theme
from .detach import on_screen

KINDS = {"none": "None", "lfp": "LFP", "spikes": "Spikes", "low": "Low-pass", "high": "High-pass", "band": "Band-pass"}
WIDTH = 170  # pixels, of the words on the button
FIXED = QtWidgets.QSizePolicy.Policy.Fixed


class _Row(QtCore.QObject):
    """The filter of one kind of signal, a line of the small window. Electrodes have a line for their reference above it."""

    changed = QtCore.Signal()

    def __init__(self, choice, words: str, rate: float, electrodes: dict, chosen: dict):
        """electrodes: names and channels, if they can have a reference."""
        super().__init__(choice)
        self.words, self.rate, self.electrodes, self.chosen = words, rate, electrodes, chosen
        self.reference, self.names = QtWidgets.QComboBox(), QtWidgets.QLineEdit()
        for key, name in REFERENCES.items():
            self.reference.addItem(name, key)
        self.reference.setToolTip("A mean is taken off all of these electrodes, before the filter. Headstage reference: each electrode against the reference "
                                  "input of its headstage, as it was recorded. That is a ground reference only if this input was connected to ground")
        self.reference.setAccessibleName(f"Reference of {words}")
        self.reference.activated.connect(self._reference_chosen)
        self.names.setToolTip("Electrodes, with commas between them. One alone is the reference itself")
        self.names.setAccessibleName(f"Electrodes in the reference of {words}")
        self.names.editingFinished.connect(self._names_entered)
        self.kind = theme.ShortCombo(21)
        for key, name in KINDS.items():
            self.kind.addItem(f"{name}, {READY[key][0]:g} to {READY[key][1]:g} Hz" if key in READY else name, key)
        self.kind.setAccessibleName(f"Filter of {words}")
        self.kind.activated.connect(self._kind_chosen)
        self.low_words, self.low, self.high_words, self.high = theme.label("from"), self._hz("low_hz", "from"), theme.label("to"), self._hz("high_hz", "to")
        self.notch = QtWidgets.QCheckBox(f"{MAINS_HZ:g} Hz notch")
        self.notch.setToolTip(f"Takes out the hum of the mains, about {MAINS_HZ - 1:g} to {MAINS_HZ + 1:g} Hz. Its overtones (100, 150 Hz and so on) stay")
        self.notch.clicked.connect(lambda on: self._set(notch=bool(on)))
        self.error = QtWidgets.QLabel()
        for w in (self.low_words, self.low, self.high_words, self.high, self.names):  # the others stay where they are
            policy = w.sizePolicy()
            policy.setRetainSizeWhenHidden(True)
            w.setSizePolicy(policy)
        self._show()

    def put_in(self, grid: QtWidgets.QGridLayout) -> None:
        at = grid.rowCount()
        grid.addWidget(theme.label(self.words), at, 0)
        if self.electrodes:
            grid.addWidget(theme.label("Reference"), at, 1)
            grid.addWidget(self.reference, at, 2, 1, 3)
            grid.addWidget(self.names, at, 5, 1, 3)
            at += 1
        for column, w in enumerate((theme.label("Filter"), self.kind, self.low_words, self.low, self.high_words, self.high, self.notch), 1):
            grid.addWidget(w, at, column)
        grid.addWidget(self.error, at + 1, 0, 1, grid.columnCount())

    def _hz(self, key: str, words: str) -> QtWidgets.QDoubleSpinBox:
        box = QtWidgets.QDoubleSpinBox()
        box.setDecimals(1)
        box.setRange(0.1, max(1.0, self.rate / 2))
        box.setSuffix(" Hz")
        box.setKeyboardTracking(False)
        box.setStepType(QtWidgets.QAbstractSpinBox.StepType.AdaptiveDecimalStepType)
        box.setAccessibleName(f"{self.words} {words}")
        box.valueChanged.connect(lambda hz: self._set(**{key: float(hz)}, kind="band" if self.chosen["kind"] in READY else self.chosen["kind"]))
        return box

    def _kind_chosen(self, _i) -> None:
        kind = self.kind.currentData()
        self._set(kind=kind, **(dict(zip(("low_hz", "high_hz"), READY[kind])) if kind in READY else {}))

    def _reference_chosen(self, _i) -> None:
        kind = self.reference.currentData()
        self._set(reference=kind if kind != "some" else next(iter(self.electrodes)))  # another one can be entered then

    def _names_entered(self) -> None:
        if self.names.text().strip() != self.chosen["reference"]:
            self._set(reference=self.names.text().strip())

    def _set(self, **what) -> None:
        self.chosen.update(what)
        self._show()
        self.changed.emit()

    def _show(self) -> None:
        c = self.chosen
        self.kind.setCurrentIndex(self.kind.findData(c["kind"]))
        for box, key in ((self.low, "low_hz"), (self.high, "high_hz")):
            box.blockSignals(True)
            box.setValue(c[key])
            box.blockSignals(False)
        low, high = c["kind"] not in ("none", "low"), c["kind"] not in ("none", "high")
        for w, on in ((self.low_words, low), (self.low, low), (self.high_words, high), (self.high, high)):
            w.setVisible(on)
        self.high_words.setText("to" if low else "up to")
        self.notch.setChecked(c["notch"])
        some = c["reference"].lower() not in REFERENCES
        self.reference.setCurrentIndex(self.reference.findData("some" if some else c["reference"].lower()))
        self.names.setText(c["reference"] if some else "")
        self.names.setVisible(some)
        self.filter, problem = None, ""
        try:
            f = Filter.of(c, self.rate, self.electrodes)
            self.filter = f if any(f) else None
        except ValueError as error:
            problem = f"{self.words} is drawn as it was recorded: {error}"
        self.problem = problem
        self.error.setText(problem)
        self.error.setVisible(bool(problem))
        unknown = some and any(n not in self.electrodes for n in named(c["reference"], []))
        theme.set_error(self.names, unknown)
        for box in (self.low, self.high):
            theme.set_error(box, bool(problem) and not unknown)


class FilterChoice(QtWidgets.QPushButton):
    changed = QtCore.Signal()

    def __init__(self, kept: dict):
        """kept: what was chosen for each kind of signal, in the settings of the user."""
        super().__init__()
        self.kept, self.rows = kept, {}
        self.setAccessibleName("Reference and filter")
        self.setSizePolicy(FIXED, FIXED)
        self.box = QtWidgets.QFrame(self, QtCore.Qt.WindowType.Popup)
        theme.set_kind(self.box, "bar")
        lay = QtWidgets.QVBoxLayout(self.box)
        lay.setContentsMargins(*4 * (SIZE["gap"],))
        lay.setSpacing(SIZE["gap"])
        self._place = QtWidgets.QVBoxLayout()
        lay.addLayout(self._place)
        lay.addWidget(theme.label("Only for the view: the files are not changed, and nothing is shifted in time."))
        self._lines = None
        self.clicked.connect(self._open)
        self._words()

    def set_groups(self, groups) -> None:
        """[(key, name of the signals, their sampling rate, electrodes that can be a reference), ...], those of the recording that can be filtered."""
        if self._lines is not None:
            self._place.removeWidget(self._lines)
            self._lines.deleteLater()
        for row in self.rows.values():
            row.deleteLater()
        self._lines, self.rows = QtWidgets.QWidget(), {}
        grid = QtWidgets.QGridLayout(self._lines)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(SIZE["gap"])
        for key, words, rate, electrodes in groups:
            row = self.rows[key] = _Row(self, words, rate, electrodes, settings(self.kept.get(key)))
            row.put_in(grid)
            row.changed.connect(lambda key=key, row=row: self._changed(key, row))
        self._place.addWidget(self._lines)
        self._words()

    def of(self, key: str) -> Filter | None:
        """None: as it was recorded."""
        return self.rows[key].filter if key in self.rows else None

    def problem(self, keys) -> str:
        return next((self.rows[k].problem for k in keys if k in self.rows and self.rows[k].problem), "")

    def _changed(self, key: str, row: _Row) -> None:
        self.kept[key] = dict(row.chosen)
        self._words()
        self.box.adjustSize()  # a message came or went
        self.changed.emit()

    def _words(self) -> None:
        on = {r.words: r.filter.words for r in self.rows.values() if r.filter}
        words = "; ".join(w if len(self.rows) == 1 else f"{name} {w}" for name, w in on.items()) or "Reference and filter"
        font = self.fontMetrics()
        if font.horizontalAdvance(words) > WIDTH:  # what is filtered, and the tooltip says how
            words = font.elidedText(", ".join(on), QtCore.Qt.TextElideMode.ElideRight, WIDTH)
        self.setText(words)
        self.setToolTip("Reference of the electrodes, and low-pass, high-pass, band-pass and notch for the ePhys signals. "
                        "Only for the view: the files are not changed."
                        + "".join(f"\n{name}: {w}" for name, w in on.items()))

    def _open(self) -> None:
        self.box.adjustSize()
        at = QtCore.QRect(self.mapToGlobal(QtCore.QPoint(0, self.height())), self.box.sizeHint())
        self.box.setGeometry(on_screen(at, [self.screen().availableGeometry()]))
        self.box.show()
