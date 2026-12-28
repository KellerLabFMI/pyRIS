"""Adding an output to the table of the page Channels, and the question before one is removed."""

from __future__ import annotations

from PySide6 import QtWidgets

from ..engine import line_edits
from . import theme
from .risk_dialog import RiskDialog


class OutputDialog(QtWidgets.QDialog):
    """Which output, what it is called, and where it leaves the board. It stays open until the engine has taken it."""

    ABOUT = ("A digital output is at 0 V, and at 5 V while it is on. It is low during recordings, unless a page of pyRIS uses it. Connect nothing before you have "
             "tried it in the panel Test outputs.")

    def __init__(self, parent, engines):
        super().__init__(parent)
        self.setWindowTitle("Add output")
        self.setModal(True)
        self.said = ""
        lay = QtWidgets.QVBoxLayout(self)
        about = theme.label(self.ABOUT, wrap=True)
        about.setMinimumWidth(440)
        lay.addWidget(about)
        self.which = QtWidgets.QComboBox()
        self.which.setToolTip("A new output with a name of your own, or one that pyRIS knows and that has no line yet")
        for engine in engines:
            for key, words, board in line_edits.addable(engine):
                several = words == "New output" and len([e for e in engines if line_edits.addable(e)]) > 1
                self.which.addItem(f"{words} of the {'stimulation' if line_edits.on_stim_board(engine) else 'imaging'} board" if several else words, (engine, key, words, board))
        self.name, self.line, self.board, self.what = (QtWidgets.QLineEdit() for _ in range(4))
        self.name.setMaxLength(30)
        self.line.setPlaceholderText("port0/line8")
        self.line.setToolTip("As it is called in NI MAX. An analog output (ao3) can only be added to the board of the stimulation: it goes from 0 to 5 V, "
                             "and its limits are changed on the page Stimulation")
        self.board.setPlaceholderText("Dev1")
        self.board.setToolTip("The board with this line, by its name in NI MAX")
        self.what.setPlaceholderText("What is connected")
        for words, field in (("Output", self.which), ("Name", self.name), ("Line", self.line), ("Device", self.board), ("Description", self.what)):
            field.setAccessibleName(words)
            lay.addWidget(theme.form_field(words, field))
        self.msg = theme.Status()
        lay.addWidget(self.msg)
        buttons = QtWidgets.QDialogButtonBox()
        self.go = buttons.addButton("Add", QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        self.go.setToolTip("Saves the output. Nothing is switched")
        buttons.addButton(QtWidgets.QDialogButtonBox.StandardButton.Cancel).setToolTip(theme.LEAVE)
        buttons.accepted.connect(self._add)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.which.currentIndexChanged.connect(self._chosen)
        self._chosen()

    def _chosen(self) -> None:
        _, key, words, board = self.which.currentData()
        self.name.setText("" if key == line_edits.NEW else words[:30])
        self.board.setText(board)

    def _add(self) -> None:
        engine, key, *_ = self.which.currentData()
        try:
            self.said = line_edits.add(engine, key, self.name.text(), self.line.text(), self.board.text(), self.what.text())
        except (ValueError, RuntimeError, OSError) as error:
            self.msg.set("error", str(error))
            return
        self.accept()


def sure_to_remove(parent, name: str, line: str) -> bool:
    where = f" ({line})" if line else ""
    return RiskDialog(parent, "Remove output", [f"Remove {name}{where}?", "Its line is free again, and nothing in pyRIS switches it any more. What is connected stays connected."],
                      "Remove", "Takes the output out of the settings", danger=True).exec() == QtWidgets.QDialog.DialogCode.Accepted
