"""Inputs and outputs of the page Channels, each on a tab: a table with all of them and their boards, and beside it what tests them."""

from __future__ import annotations

from PySide6 import QtWidgets

from labstyle import SIZE

from ..drivers import catalogue
from . import tables, theme
from .borders import SIDE, UP, Borders

DEVICE_TIP = "The board with this line, by its name in NI MAX. It is changed in Settings, or in the start window with Change setup"
CHANGED = "They are changed in Settings, or in the start window with Change setup."
ELSEWHERE = "What an auxiliary recorder on another computer records is on the page Channels there."
INPUTS, OUTPUTS = range(2)  # the tabs


class LinesPanel(theme.Panel):
    """What cannot be changed here: names, lines and boards as they are in the settings."""

    def __init__(self, title: str, column: str, about: str, none: str = ""):
        """column: header of the lines. none: said in place of an empty table."""
        super().__init__(title)
        self.about, self.none = about, none
        self.words = theme.label(about, wrap=True)
        self.body.addWidget(self.words)
        self.table = QtWidgets.QTableWidget()
        self.table.setAccessibleName(title)
        tables.set_up(self.table, ("Name", column, "Device", "Description"), read_only=True)
        self.table.horizontalHeaderItem(2).setToolTip(DEVICE_TIP)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.body.addWidget(self.table, 1)

    def fill(self, lines: list) -> None:
        self.words.setText(self.about if lines else self.none)
        self.table.setRowCount(len(lines))
        for r, x in enumerate(lines):
            for c, text in enumerate((x.name, x.line or "not entered", x.device or "not entered", x.what)):
                item = QtWidgets.QTableWidgetItem(text)
                item.setToolTip(text)
                self.table.setItem(r, c, item)
        self.table.resizeColumnsToContents()


class InOut(QtWidgets.QWidget):
    """The two tabs."""

    OTHERS = 170  # px of the inputs that are not recorded, below the table of a recorder

    def __init__(self, engines, recorded: QtWidgets.QWidget | None = None, tests: QtWidgets.QWidget | None = None, width: int = 560):
        """engines: those that run in this window. recorded: the table of a recorder with what tests its inputs. tests: the panel that switches outputs by
        hand, width px wide. Without a recorder the outputs are open at first."""
        super().__init__()
        self._engines = engines  # until the tables are filled
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        if recorded is None:
            inputs = self.inputs = LinesPanel("Inputs", "Input", f"Signals that the devices of this program read. {CHANGED} {ELSEWHERE}",
                                              f"This program reads no inputs. {ELSEWHERE}")
        else:
            inputs = Borders(UP, "inputs")
            inputs.add(recorded, share=1)
            self.inputs = inputs.add(LinesPanel("Other inputs", "Input", f"Read by the devices and not recorded. {CHANGED}"), self.OTHERS)
            self.inputs.hide()
        self.outputs = LinesPanel("Outputs", "Output", f"Signals that the boards give. {CHANGED}", "No output is entered for this setup yet.")
        outputs = Borders(SIDE, "outputs")
        outputs.add(self.outputs, share=1)
        if tests is not None:
            outputs.add(tests, width)
        self.tabs, stack = QtWidgets.QTabBar(), QtWidgets.QStackedWidget()
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        for words, w in (("Inputs", inputs), ("Outputs", outputs)):
            self.tabs.addTab(words)
            stack.addWidget(w)
        self.tabs.currentChanged.connect(stack.setCurrentIndex)
        self.tabs.setCurrentIndex(OUTPUTS if recorded is None else INPUTS)
        self._recorded = recorded is not None
        lay.addWidget(self.tabs)
        lay.addWidget(stack, 1)

    def showEvent(self, ev) -> None:
        """What a device has for lines is in its driver, which is not loaded only to open the window."""
        super().showEvent(ev)
        if self._engines is not None:
            engines, self._engines = self._engines, None
            inputs, outputs = lines_of(*engines)
            self.inputs.fill(inputs)
            self.outputs.fill(outputs)
            self.inputs.setVisible(bool(inputs) or not self._recorded)


def lines_of(*programs) -> tuple[list, list]:
    """(inputs, outputs) of engines that run in one window."""
    inputs, outputs = [], []
    for engine in programs:
        try:
            switched = engine.outputs() if callable(getattr(engine, "outputs", None)) else ()  # that of the VR controller is its board
        except ValueError:  # two outputs on one line: told by the panel Test outputs
            switched = ()
        i, o = catalogue.in_and_out(engine.cfg, switched)
        inputs += i
        outputs += o
    return inputs, outputs
